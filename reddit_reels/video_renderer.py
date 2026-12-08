"""Render a 9:16 MP4 with burned-in captions, timed to real TTS audio."""

from __future__ import annotations

import bisect
import hashlib
import logging
import math
import subprocess
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import VideoConfig
from .models import CaptionChunk, Post, RenderResult, VideoScript
from .tts import SpeechClip
from .utils import MediaError, media_duration, probe_streams

log = logging.getLogger(__name__)

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

PALETTES = (
    {"top": (34, 14, 60), "bottom": (92, 22, 104), "accent": (255, 92, 124)},
    {"top": (4, 32, 40), "bottom": (6, 84, 76), "accent": (58, 226, 182)},
    {"top": (8, 20, 54), "bottom": (24, 62, 132), "accent": (94, 162, 255)},
    {"top": (44, 8, 22), "bottom": (104, 24, 52), "accent": (255, 124, 92)},
    {"top": (8, 32, 20), "bottom": (28, 84, 48), "accent": (186, 232, 96)},
    {"top": (16, 16, 44), "bottom": (40, 46, 104), "accent": (255, 198, 84)},
)


_TRAILING_WORDS = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "for",
    "from", "with", "at", "by", "as",
}


class RenderError(RuntimeError):
    """Raised when the video cannot be rendered."""


def find_font(override: Path | None = None) -> Path:
    if override:
        if Path(override).exists():
            return Path(override)
        raise RenderError(f"VIDEO_FONT_PATH does not exist: {override}")
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return Path(candidate)
    raise RenderError(
        "No usable font found. Install fonts-dejavu-core or set VIDEO_FONT_PATH."
    )


def split_caption(text: str, max_words: int) -> list[str]:
    """Split caption text into short cards, breaking on punctuation."""
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    current: list[str] = []
    for word in words:
        current.append(word)
        if len(current) >= max_words or word.endswith((".", "!", "?", ",", ":", ";")):
            chunks.append(" ".join(current))
            current = []
    if current:
        if chunks and len(current) + len(chunks[-1].split()) <= max_words + 1:
            chunks[-1] = f"{chunks[-1]} {' '.join(current)}"
        else:
            chunks.append(" ".join(current))
    return chunks


def build_chunks(script: VideoScript, speech: Sequence[SpeechClip], config: VideoConfig) -> list[CaptionChunk]:
    """Distribute each scene's audio duration across its caption cards."""
    if len(script.scenes) != len(speech):
        raise RenderError("Scene count does not match speech clip count.")
    chunks: list[CaptionChunk] = []
    for scene, clip in zip(script.scenes, speech):
        cards = split_caption(scene.on_screen or scene.narration, config.words_per_chunk)
        if not cards:
            continue
        weights = [max(len(card), 4) for card in cards]
        total = sum(weights)
        for index, (card, weight) in enumerate(zip(cards, weights)):
            duration = clip.duration * weight / total
            if index == len(cards) - 1:
                duration += config.scene_gap
            chunks.append(CaptionChunk(text=card, duration=duration))
    if not chunks:
        raise RenderError("Script produced no caption cards.")
    last = chunks[-1]
    chunks[-1] = CaptionChunk(text=last.text, duration=last.duration + config.tail_padding)
    return chunks


def _line_height(font: ImageFont.FreeTypeFont) -> int:
    bbox = font.getbbox("Ag")
    return int((bbox[3] - bbox[1]) * 1.28)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width or not current:
            if draw.textlength(word, font=font) > max_width:
                # Break a single oversized word by characters.
                piece = ""
                for char in word:
                    if draw.textlength(piece + char, font=font) <= max_width:
                        piece += char
                    else:
                        lines.append(piece)
                        piece = char
                current = piece
            else:
                current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _fit_caption(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_path: Path,
    max_width: int,
    max_height: int,
    max_size: int = 112,
    min_size: int = 52,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    for size in range(max_size, min_size - 1, -4):
        font = ImageFont.truetype(str(font_path), size)
        lines = _wrap(draw, text, font, max_width)
        if len(lines) * _line_height(font) <= max_height:
            return font, lines
    font = ImageFont.truetype(str(font_path), min_size)
    return font, _wrap(draw, text, font, max_width)


def _ellipsize(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    words = text.split()
    while words and draw.textlength(" ".join(words) + "…", font=font) > max_width:
        words.pop()
    while len(words) > 1 and words[-1].lower() in _TRAILING_WORDS:
        words.pop()
    return (" ".join(words).rstrip(".,;:") or text[:1]) + "…"


def _vertical_gradient(size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    width, height = size
    ramp = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    top_arr = np.array(top, dtype=np.float32)
    bottom_arr = np.array(bottom, dtype=np.float32)
    column = top_arr * (1 - ramp) + bottom_arr * ramp
    arr = np.repeat(column, width, axis=1)
    # A little deterministic grain hides 8-bit banding in the smooth gradient.
    grain = np.random.default_rng(1234).integers(-2, 3, size=(height, width, 1), dtype=np.int16)
    arr = np.clip(arr.astype(np.int16) + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(arr).convert("RGBA")


def _background(size: tuple[int, int], palette: dict[str, tuple[int, int, int]]) -> Image.Image:
    base = _vertical_gradient(size, palette["top"], palette["bottom"])
    width, height = size
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(glow)
    accent = (*palette["accent"], 32)
    draw.ellipse(
        [int(-width * 0.35), int(height * 0.05), int(width * 0.75), int(height * 0.62)],
        fill=accent,
    )
    draw.ellipse(
        [int(width * 0.45), int(height * 0.68), int(width * 1.35), int(height * 1.12)],
        fill=(*palette["accent"], 22),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=width // 6))
    return Image.alpha_composite(base, glow)


def render_card(
    config: VideoConfig,
    palette: dict[str, tuple[int, int, int]],
    background: Image.Image,
    *,
    subreddit_label: str,
    title: str,
    caption: str,
    progress: float,
    handle: str,
    font_path: Path,
    overlay_only: bool = False,
    highlight: int | None = None,
) -> Image.Image:
    """Draw one caption card. With overlay_only the result is a transparent RGBA layer."""
    width, height = config.width, config.height
    margin = 96
    content_width = width - margin * 2

    image = None if overlay_only else background.copy()
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # --- top pill: r/subreddit ---
    pill_font = ImageFont.truetype(str(font_path), 34)
    pill_text = subreddit_label
    pill_w = draw.textlength(pill_text, font=pill_font)
    pill_h = 62
    pill_x0 = (width - pill_w) / 2 - 26
    pill_x1 = (width + pill_w) / 2 + 26
    pill_y0 = 150
    draw.rounded_rectangle(
        [pill_x0, pill_y0, pill_x1, pill_y0 + pill_h],
        radius=pill_h // 2,
        fill=(255, 255, 255, 34),
        outline=(255, 255, 255, 60),
        width=2,
    )
    draw.text(
        (width / 2, pill_y0 + pill_h / 2),
        pill_text,
        font=pill_font,
        fill=(255, 255, 255, 235),
        anchor="mm",
    )

    # --- post title (max 2 lines) ---
    title_font = ImageFont.truetype(str(font_path), 40)
    title_lines = _wrap(draw, title, title_font, content_width)
    if len(title_lines) > 2:
        title_lines = title_lines[:2]
        title_lines[-1] = _ellipsize(draw, title_lines[-1] + " …", title_font, content_width)
    y = pill_y0 + pill_h + 42
    for line in title_lines:
        draw.text((width / 2, y), line, font=title_font, fill=(226, 228, 238, 210), anchor="ma")
        y += _line_height(title_font)

    # --- caption block ---
    caption_top = 580
    caption_height = 800
    font, lines = _fit_caption(draw, caption, font_path, content_width, caption_height)
    line_height = _line_height(font)
    block_height = len(lines) * line_height
    start_y = caption_top + (caption_height - block_height) / 2
    word_index = 0
    space_width = draw.textlength(" ", font=font)
    for index, line in enumerate(lines):
        line_y = start_y + index * line_height
        words = line.split()
        widths = [draw.textlength(word, font=font) for word in words]
        x = (width - (sum(widths) + space_width * max(len(words) - 1, 0))) / 2
        for word, word_width in zip(words, widths):
            active = highlight is not None and word_index == highlight
            fill = (*palette["accent"], 255) if active else (255, 255, 255, 255)
            draw.text((x + 4, line_y + 6), word, font=font, fill=(0, 0, 0, 130), anchor="la")
            draw.text((x, line_y), word, font=font, fill=fill, anchor="la")
            x += word_width + space_width
            word_index += 1

    # accent underline below the caption block
    bar_w = min(int(content_width * 0.32), 300)
    bar_y = int(start_y + block_height + 44)
    draw.rounded_rectangle(
        [(width - bar_w) / 2, bar_y, (width + bar_w) / 2, bar_y + 10],
        radius=5,
        fill=(*palette["accent"], 255),
    )

    # --- progress bar ---
    bar_x0, bar_x1 = margin, width - margin
    bar_y0 = height - 420
    draw.rounded_rectangle(
        [bar_x0, bar_y0, bar_x1, bar_y0 + 10],
        radius=5,
        fill=(255, 255, 255, 46),
    )
    fill_x1 = bar_x0 + (bar_x1 - bar_x0) * max(0.0, min(1.0, progress))
    if fill_x1 > bar_x0 + 6:
        draw.rounded_rectangle(
            [bar_x0, bar_y0, fill_x1, bar_y0 + 10],
            radius=5,
            fill=(*palette["accent"], 255),
        )

    # --- handle watermark ---
    handle_font = ImageFont.truetype(str(font_path), 30)
    draw.text(
        (width / 2, height - 366),
        handle,
        font=handle_font,
        fill=(255, 255, 255, 150),
        anchor="mm",
    )

    if overlay_only:
        return overlay
    return Image.alpha_composite(image, overlay).convert("RGB")


VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv"}


def pick_stock_clip(directory: Path | None, key: str) -> Path | None:
    """Pick a stable stock background clip from a folder, if the user dropped any in."""
    if not directory or not Path(directory).is_dir():
        return None
    files = sorted(p for p in Path(directory).iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    if not files:
        return None
    return files[_stable_index(key, len(files))]


class AnimatedBackground:
    """A background that moves: drifting gradient + glow orbs, or a darkened stock clip.

    Without stock footage it needs no downloads and no API keys: a gradient and a
    blurred glow layer are larger than the frame and slide past each other in
    opposite directions (parallax), so the background is always slowly moving.
    """

    PAD = 0.2  # extra canvas, as a fraction of the frame, available for drifting

    def __init__(
        self,
        size: tuple[int, int],
        palette: dict[str, tuple[int, int, int]],
        key: str,
        stock: object | None = None,
    ) -> None:
        self.width, self.height = size
        self.palette = palette
        self.stock = stock
        self.pad_x = int(self.width * self.PAD)
        self.pad_y = int(self.height * self.PAD)
        big = (self.width + 2 * self.pad_x, self.height + 2 * self.pad_y)
        self.phase = (_stable_index(key, 64) / 64.0) * math.tau

        if stock is not None:
            scale = max(self.width / stock.w, self.height / stock.h)
            # Crop a 9:16 window out of the source first, then resize it (PIL, not moviepy:
            # moviepy 1.x resize() breaks on Pillow >= 10).
            self.stock_crop = (
                min(int(round(self.width / scale)), stock.w),
                min(int(round(self.height / scale)), stock.h),
            )
            self.stock_clip = stock
            self.tint = np.array(palette["top"], dtype=np.float32)
            return

        self.base = np.asarray(
            _vertical_gradient(big, palette["top"], palette["bottom"]).convert("RGB"), dtype=np.uint8
        )
        rng = np.random.default_rng(int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big"))
        glow = Image.new("L", big, 0)
        draw = ImageDraw.Draw(glow)
        for _ in range(6):
            radius = int(rng.uniform(0.22, 0.42) * big[0])
            cx = int(rng.uniform(0.0, 1.0) * big[0])
            cy = int(rng.uniform(0.0, 1.0) * big[1])
            draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=int(rng.uniform(70, 130)))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=big[0] // 7))
        self.glow = np.asarray(glow, dtype=np.float32)[:, :, None] / 255.0
        self.accent = np.array(palette["accent"], dtype=np.float32)

    def frame(self, t: float) -> np.ndarray:
        """Return an RGB uint8 frame (height, width, 3) for time t."""
        w, h = self.width, self.height
        if self.stock is not None:
            clip = self.stock_clip
            raw = clip.get_frame(t % max(clip.duration, 0.1))
            cw, ch = self.stock_crop
            x0 = max((raw.shape[1] - cw) // 2, 0)
            y0 = max((raw.shape[0] - ch) // 2, 0)
            window = Image.fromarray(raw[y0 : y0 + ch, x0 : x0 + cw])
            raw = np.asarray(window.resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32)
            return np.clip(raw * 0.42 + self.tint * 0.30, 0, 255).astype(np.uint8)

        sx = (1 + math.sin(math.tau * t / 17.0 + self.phase)) / 2
        sy = (1 + math.sin(math.tau * t / 23.0 + self.phase * 1.7)) / 2
        bx, by = int(self.pad_x * sx), int(self.pad_y * sy)
        gx, gy = self.pad_x - bx, self.pad_y - by  # glow drifts the opposite way
        base = self.base[by : by + h, bx : bx + w].astype(np.float32)
        glow = self.glow[gy : gy + h, gx : gx + w]
        pulse = 0.85 + 0.15 * math.sin(math.tau * t / 5.0 + self.phase)
        return np.clip(base + glow * self.accent * (0.55 * pulse), 0, 255).astype(np.uint8)


class VideoRenderer:
    """Turns a script plus speech clips into a 9:16 MP4."""

    def __init__(self, config: VideoConfig) -> None:
        self.config = config

    def render(
        self,
        script: VideoScript,
        speech: Sequence[SpeechClip],
        out_path: Path,
        post: Post | None = None,
    ) -> RenderResult:
        from moviepy.editor import (
            AudioClip,
            AudioFileClip,
            VideoClip,
            VideoFileClip,
            concatenate_audioclips,
        )

        if not speech:
            raise RenderError("No speech clips to render.")
        font_path = find_font(self.config.font_path)
        chunks = build_chunks(script, speech, self.config)
        palette = PALETTES[_stable_index(script.source_post_id, len(PALETTES))]
        stock_path = pick_stock_clip(self.config.background_dir, script.source_post_id)
        stock = VideoFileClip(str(stock_path), audio=False) if stock_path else None
        if stock_path:
            log.info("Using stock background %s", stock_path.name)
        background = AnimatedBackground(
            (self.config.width, self.config.height), palette, script.source_post_id, stock
        )

        label = script.label or (f"r/{post.subreddit}" if post and post.subreddit else "reddit")
        if not script.label and post and post.score:
            label = f"{label}  ·  {_compact_number(post.score)}"
        title = (post.title if post else script.hook).strip()
        handle = self.config.handle

        log.info("Rendering %s caption cards at %sx%s", len(chunks), self.config.width, self.config.height)
        starts: list[float] = []
        elapsed = 0.0
        for chunk in chunks:
            starts.append(elapsed)
            elapsed += chunk.duration
        total = elapsed

        cache: dict[str, object] = {"key": None}

        def overlay_for(index: int, word: int) -> tuple[np.ndarray, np.ndarray]:
            if cache["key"] != (index, word):
                card = render_card(
                    self.config,
                    palette,
                    background,
                    subreddit_label=label,
                    title=title,
                    caption=chunks[index].text,
                    progress=(index + 1) / len(chunks),
                    handle=handle,
                    font_path=font_path,
                    overlay_only=True,
                    highlight=word,
                )
                arr = np.asarray(card)
                cache["rgb"] = arr[:, :, :3].astype(np.float32)
                cache["alpha"] = arr[:, :, 3:4].astype(np.float32) / 255.0
                cache["key"] = (index, word)
            return cache["rgb"], cache["alpha"]  # type: ignore[return-value]

        def make_frame(t: float) -> np.ndarray:
            index = min(max(bisect.bisect_right(starts, t) - 1, 0), len(chunks) - 1)
            word = active_word(chunks[index].text, t - starts[index], chunks[index].duration)
            rgb, alpha = overlay_for(index, word)
            frame = background.frame(t).astype(np.float32)
            return np.clip(frame * (1.0 - alpha) + rgb * alpha, 0, 255).astype(np.uint8)

        clips = [stock] if stock is not None else []
        video = VideoClip(make_frame, duration=total).set_fps(self.config.fps)

        audio_parts = []
        for index, clip in enumerate(speech):
            audio_parts.append(AudioFileClip(str(clip.path)))
            gap = self.config.scene_gap + (
                self.config.tail_padding if index == len(speech) - 1 else 0.0
            )
            if gap > 0:
                audio_parts.append(
                    AudioClip(_silence, duration=gap, fps=44100)
                )
        audio = concatenate_audioclips(audio_parts)
        video = video.set_audio(audio)
        video = video.fadein(0.35).fadeout(0.4)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Encoding %s (%.1fs, %s fps)", out_path.name, video.duration, self.config.fps)
        try:
            video.write_videofile(
                str(out_path),
                fps=self.config.fps,
                codec="libx264",
                audio_codec="aac",
                preset=self.config.preset,
                threads=4,
                logger=None,
                ffmpeg_params=[
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "-crf",
                    str(self.config.crf),
                ],
            )
        except Exception as exc:
            raise RenderError(f"ffmpeg encoding failed: {exc}") from exc
        finally:
            for clip in clips:
                clip.close()
            for part in audio_parts:
                part.close()

        try:
            duration = media_duration(out_path)
            streams = probe_streams(out_path)
        except MediaError as exc:
            raise RenderError(str(exc)) from exc
        video_stream = next((s for s in streams.get("streams", []) if s.get("codec_type") == "video"), {})
        if int(video_stream.get("width", 0)) != self.config.width or int(
            video_stream.get("height", 0)
        ) != self.config.height:
            raise RenderError(f"Rendered video has unexpected dimensions: {video_stream}")

        audio_path = out_path.with_suffix(".m4a")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(out_path), "-vn", "-c:a", "copy", str(audio_path)],
                check=True,
                capture_output=True,
            )
        except subprocess.CalledProcessError as exc:  # audio artifact is a convenience
            log.warning("Could not export standalone audio track: %s", exc.stderr.decode(errors="ignore"))

        return RenderResult(
            video_path=out_path,
            audio_path=audio_path,
            duration=duration,
            width=self.config.width,
            height=self.config.height,
            chunk_count=len(chunks),
        )


def active_word(text: str, local_t: float, duration: float) -> int:
    """Which word of a caption card is being spoken at ``local_t`` seconds into the card."""
    words = text.split()
    if len(words) <= 1 or duration <= 0:
        return 0
    weights = [len(word) + 1 for word in words]
    position = max(0.0, min(local_t / duration, 0.999)) * sum(weights)
    running = 0.0
    for index, weight in enumerate(weights):
        running += weight
        if position < running:
            return index
    return len(words) - 1


def _stable_index(key: str, modulo: int) -> int:
    """Python's hash() is salted per process; use a stable digest instead."""
    return hashlib.sha256(key.encode("utf-8")).digest()[0] % modulo


def _silence(t: float | np.ndarray) -> np.ndarray:
    """moviepy probes audio clips with a scalar t; frames are stereo like AudioFileClip."""
    frames = len(np.atleast_1d(t))
    return np.zeros((frames, 2), dtype=np.float32)


def _compact_number(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}m".replace(".0m", "m")
    if value >= 1_000:
        return f"{value / 1_000:.1f}k".replace(".0k", "k")
    return str(value)
