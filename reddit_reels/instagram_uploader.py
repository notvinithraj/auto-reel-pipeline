"""Publish a rendered reel to Instagram with instagrapi."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import InstagramConfig
from .models import UploadResult
from .utils import MediaError, media_duration, probe_streams

log = logging.getLogger(__name__)

MIN_REEL_SECONDS = 3.0
MAX_REEL_SECONDS = 90.0
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _new_instagrapi_client() -> Any:
    from instagrapi import Client

    return Client()


class InstagramError(RuntimeError):
    """Raised when an upload cannot be attempted or fails."""


class InstagramUploader:
    """Uploads Reels. Dry-run by default; real uploads need explicit opt-in."""

    def __init__(
        self,
        config: InstagramConfig,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.config = config
        self._client_factory = client_factory

    def upload(self, video_path: Path, caption: str) -> UploadResult:
        video_path = Path(video_path)
        self._validate(video_path)

        if self.config.dry_run:
            reason = "dry-run: video validated but not published (set IG_DRY_RUN=false and pass --upload)"
            log.info(reason)
            return UploadResult(uploaded=False, reason=reason)

        if not self.config.has_credentials:
            raise InstagramError("Set IG_USERNAME and IG_PASSWORD in .env to publish.")

        client = self._build_client()
        log.info("Uploading %s to Instagram as @%s", video_path.name, self.config.username)
        try:
            media = client.clip_upload(str(video_path), caption)
        except Exception as exc:
            raise InstagramError(f"Instagram upload failed: {exc}") from exc

        code = getattr(media, "code", None)
        permalink = f"https://www.instagram.com/reel/{code}/" if code else None
        log.info("Published reel %s (%s)", getattr(media, "pk", "?"), permalink)
        return UploadResult(
            uploaded=True,
            reason=None,
            media_id=str(getattr(media, "pk", "")) or None,
            permalink=permalink,
        )

    def _build_client(self) -> Any:
        client = (self._client_factory or _new_instagrapi_client)()
        client.delay_range = [1, 3]
        session = Path(self.config.session_file)
        if session.exists():
            try:
                client.load_settings(session)
                log.info("Loaded Instagram session from %s", session)
            except Exception as exc:  # noqa: BLE001 - a stale session file must not block login
                log.warning("Ignoring unreadable session file %s: %s", session, exc)
        try:
            client.login(
                self.config.username,
                self.config.password,
                verification_code=self.config.two_factor_code or "",
            )
        except Exception as exc:
            raise InstagramError(
                "Instagram login failed. Check IG_USERNAME/IG_PASSWORD, complete any "
                f"2FA challenge (IG_2FA_CODE), or delete {session} and retry. Error: {exc}"
            ) from exc
        session.parent.mkdir(parents=True, exist_ok=True)
        try:
            client.dump_settings(session)
        except Exception as exc:  # noqa: BLE001 - session caching is best-effort
            log.warning("Could not persist Instagram session: %s", exc)
        return client

    def _validate(self, video_path: Path) -> None:
        if not video_path.exists():
            raise InstagramError(f"Video not found: {video_path}")
        if video_path.suffix.lower() != ".mp4":
            raise InstagramError(f"Instagram requires an MP4 file, got {video_path.suffix}")
        size = video_path.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise InstagramError(
                f"Video is {size / 1024 / 1024:.0f} MB; Instagram Reels accept up to 100 MB."
            )
        try:
            duration = media_duration(video_path)
            streams = probe_streams(video_path)
        except MediaError as exc:
            raise InstagramError(str(exc)) from exc
        if not MIN_REEL_SECONDS <= duration <= MAX_REEL_SECONDS:
            raise InstagramError(
                f"Reel must be {MIN_REEL_SECONDS:.0f}-{MAX_REEL_SECONDS:.0f}s, got {duration:.1f}s."
            )
        video_stream = next(
            (s for s in streams.get("streams", []) if s.get("codec_type") == "video"), {}
        )
        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))
        if height and abs((width / height) - (9 / 16)) > 0.02:
            raise InstagramError(
                f"Reel must be 9:16 vertical, got {width}x{height} ({width / height:.3f})."
            )
        if not any(s.get("codec_type") == "audio" for s in streams.get("streams", [])):
            raise InstagramError("Video has no audio track; Instagram Reels require audio.")
        log.info("Video validated: %.1fs, %sx%s, %.1f MB", duration, width, height, size / 1024 / 1024)
