from __future__ import annotations

import pytest

from reddit_reels.config import OpenAIConfig, TTSConfig, VideoConfig
from reddit_reels.models import VideoScript
from reddit_reels.tts import TextToSpeech
from reddit_reels.utils import probe_streams
from reddit_reels.video_renderer import (
    RenderError,
    VideoRenderer,
    build_chunks,
    split_caption,
)


@pytest.fixture
def speech(tmp_path):
    tts = TextToSpeech(TTSConfig(provider="espeak"), OpenAIConfig())
    return tts.synthesize_scenes(
        [
            "It started with one plank.",
            "Then the whole street joined in.",
            "The council said no anyway.",
        ],
        tmp_path / "audio",
    )


def test_split_caption_breaks_on_punctuation():
    assert split_caption("One two, three four five six", 4) == ["One two,", "three four five six"]
    assert split_caption("Hello world", 4) == ["Hello world"]
    assert split_caption("", 4) == []


def test_build_chunks_matches_audio_timeline(short_script, speech):
    config = VideoConfig(words_per_chunk=3, scene_gap=0.2, tail_padding=0.5)
    script = VideoScript(
        hook=short_script.hook,
        scenes=short_script.scenes[:2],
        caption=short_script.caption,
        hashtags=short_script.hashtags,
        source_post_id=short_script.source_post_id,
    )
    speech = speech[:2]
    chunks = build_chunks(script, speech, config)
    expected = sum(clip.duration for clip in speech) + config.scene_gap * 2 + config.tail_padding
    assert sum(chunk.duration for chunk in chunks) == pytest.approx(expected, abs=1e-6)
    assert all(chunk.duration > 0 for chunk in chunks)


def test_build_chunks_rejects_mismatch(short_script, speech):
    with pytest.raises(RenderError):
        build_chunks(short_script, speech[:2], VideoConfig())


def test_render_produces_vertical_mp4(short_script, speech, tmp_path):
    config = VideoConfig(
        width=360,
        height=640,
        fps=12,
        words_per_chunk=3,
        preset="ultrafast",
        scene_gap=0.1,
        tail_padding=0.3,
    )
    out = tmp_path / "video.mp4"
    result = VideoRenderer(config).render(short_script, speech, out)
    assert result.video_path.exists() and result.video_path.stat().st_size > 10_000
    assert (result.width, result.height) == (360, 640)
    assert result.duration > 1.0
    assert result.chunk_count >= 3
    assert result.audio_path.exists()

    streams = probe_streams(out)["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")
    audio = next(s for s in streams if s["codec_type"] == "audio")
    assert (video["width"], video["height"]) == (360, 640)
    assert video["codec_name"] == "h264"
    assert audio["codec_name"] == "aac"


def test_render_without_speech_raises(short_script, tmp_path):
    with pytest.raises(RenderError):
        VideoRenderer(VideoConfig()).render(short_script, [], tmp_path / "x.mp4")


def test_animated_background_moves_over_time():
    import numpy as np

    from reddit_reels.video_renderer import PALETTES, AnimatedBackground

    background = AnimatedBackground((180, 320), PALETTES[0], "post-1")
    first, later = background.frame(0.0), background.frame(6.0)
    assert first.shape == (320, 180, 3) and first.dtype == np.uint8
    assert not np.array_equal(first, later)


def test_pick_stock_clip_ignores_missing_or_empty_dirs(tmp_path):
    from reddit_reels.video_renderer import pick_stock_clip

    assert pick_stock_clip(None, "x") is None
    assert pick_stock_clip(tmp_path / "nope", "x") is None
    assert pick_stock_clip(tmp_path, "x") is None
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("hi")
    assert pick_stock_clip(tmp_path, "x").name == "a.mp4"
