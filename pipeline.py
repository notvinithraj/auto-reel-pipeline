"""End-to-end orchestration: Reddit -> script -> voice -> video -> Instagram."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .config import AppConfig
from .instagram_uploader import InstagramUploader
from .models import PipelineResult, Post, UploadResult
from .reddit_source import RedditError, RedditSource, load_sample_posts, pick_post
from .script_writer import ScriptWriter
from .tts import TextToSpeech
from .utils import slugify, write_json
from .video_renderer import VideoRenderer

log = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    """Raised when a pipeline stage fails."""


class ReelPipeline:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.reddit = RedditSource(config.reddit)
        self.writer = ScriptWriter(config.openai, target_seconds=config.video.target_seconds)
        self.tts = TextToSpeech(config.tts, config.openai)
        self.renderer = VideoRenderer(config.video)
        self.uploader = InstagramUploader(config.instagram)

    def run(
        self,
        *,
        offline: bool = False,
        subreddits: Sequence[str] | None = None,
        post_url: str | None = None,
        seed: int | None = None,
        upload: bool = False,
        out_dir: Path | None = None,
    ) -> PipelineResult:
        started = time.monotonic()
        post = self._resolve_post(offline=offline, subreddits=subreddits, post_url=post_url, seed=seed)
        work_dir = out_dir or self._work_dir(post)
        work_dir.mkdir(parents=True, exist_ok=True)
        log.info("Working directory: %s", work_dir)
        write_json(work_dir / "post.json", asdict(post))

        script = self.writer.write(post)
        write_json(work_dir / "script.json", asdict(script))
        log.info(
            "Script ready (%s words, %s scenes, model=%s)",
            script.word_count,
            len(script.scenes),
            script.model,
        )

        speech = self.tts.synthesize_scenes(
            [scene.narration for scene in script.scenes], work_dir / "audio"
        )
        log.info("Speech ready with provider %s (%.1fs total)", self.tts.provider, sum(s.duration for s in speech))

        render = self.renderer.render(script, speech, work_dir / "video.mp4", post)
        log.info("Video rendered: %s (%.1fs)", render.video_path, render.duration)

        caption = script.instagram_caption(self.config.video.handle)
        (work_dir / "caption.txt").write_text(caption + "\n", encoding="utf-8")

        if upload:
            upload_result = self.uploader.upload(render.video_path, caption)
        else:
            upload_result = UploadResult(uploaded=False, reason="not requested (pass --upload to publish)")
            log.info("Skipping Instagram upload (pass --upload to publish).")

        result = PipelineResult(
            post=post,
            script=script,
            render=render,
            upload=upload_result,
            work_dir=work_dir,
            artifacts={
                "post": str(work_dir / "post.json"),
                "script": str(work_dir / "script.json"),
                "video": str(render.video_path),
                "audio": str(render.audio_path),
                "caption": str(work_dir / "caption.txt"),
            },
        )
        elapsed = time.monotonic() - started
        write_json(
            work_dir / "manifest.json",
            {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "elapsed_seconds": round(elapsed, 2),
                "offline": offline,
                "config": self.config.public_summary(),
                "post": asdict(post),
                "script": asdict(script),
                "video": {
                    "path": str(render.video_path),
                    "duration": render.duration,
                    "width": render.width,
                    "height": render.height,
                    "caption_cards": render.chunk_count,
                },
                "upload": asdict(upload_result),
            },
        )
        log.info("Done in %.1fs", elapsed)
        return result

    def _resolve_post(
        self,
        *,
        offline: bool,
        subreddits: Sequence[str] | None,
        post_url: str | None,
        seed: int | None,
    ) -> Post:
        if offline:
            log.info("Offline mode: using bundled sample posts.")
            return pick_post(load_sample_posts(), seed=seed)
        if post_url:
            if not self.config.reddit.has_credentials:
                raise RedditError("--post-url needs REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET.")
            return self.reddit.fetch_by_url(post_url)
        if not self.config.reddit.has_credentials:
            log.warning("Reddit credentials missing; falling back to offline sample posts.")
            return pick_post(load_sample_posts(), seed=seed)
        return pick_post(self.reddit.fetch_trending(limit=10, subreddits=subreddits), seed=seed)

    def _work_dir(self, post: Post) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = self.config.output_dir / f"{stamp}-{slugify(post.title)}"
        candidate, suffix = base, 2
        while candidate.exists():
            candidate = base.with_name(f"{base.name}-{suffix}")
            suffix += 1
        return candidate
