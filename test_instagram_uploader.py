from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from reddit_reels.config import InstagramConfig
from reddit_reels.instagram_uploader import InstagramError, InstagramUploader


class FakeMedia:
    pk = 123456
    code = "ReelAbc"


class FakeClient:
    def __init__(self) -> None:
        self.uploads: list[tuple[str, str]] = []
        self.logged_in = False
        self.dumped = False
        self.loaded = False

    def load_settings(self, path):
        self.loaded = True

    def login(self, username, password, verification_code=""):
        self.logged_in = (username, password, verification_code)
        return True

    def dump_settings(self, path):
        self.dumped = True
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("{}")

    def clip_upload(self, path, caption):
        self.uploads.append((path, caption))
        return FakeMedia()


def _make_video(path: Path, size: str = "360x640", duration: float = 4.0, audio: bool = True) -> Path:
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={size}:d={duration}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


@pytest.fixture
def reel(tmp_path):
    return _make_video(tmp_path / "reel.mp4")


def test_dry_run_never_touches_instagram(reel):
    def factory():
        raise AssertionError("client must not be created during dry-run")

    uploader = InstagramUploader(InstagramConfig(username="u", password="p", dry_run=True), factory)
    result = uploader.upload(reel, "caption")
    assert result.uploaded is False
    assert "dry-run" in (result.reason or "")


def test_upload_uses_client_and_returns_permalink(reel, tmp_path):
    client = FakeClient()
    config = InstagramConfig(
        username="user",
        password="pass",
        dry_run=False,
        session_file=tmp_path / "session.json",
    )
    result = InstagramUploader(config, lambda: client).upload(reel, "hello world")
    assert result.uploaded is True
    assert result.permalink == "https://www.instagram.com/reel/ReelAbc/"
    assert client.uploads == [(str(reel), "hello world")]
    assert client.logged_in == ("user", "pass", "")
    assert client.dumped is True


def test_upload_requires_credentials(reel):
    uploader = InstagramUploader(InstagramConfig(dry_run=False), lambda: FakeClient())
    with pytest.raises(InstagramError, match="IG_USERNAME"):
        uploader.upload(reel, "caption")


def test_rejects_horizontal_video(tmp_path):
    video = _make_video(tmp_path / "wide.mp4", size="640x360")
    uploader = InstagramUploader(InstagramConfig(dry_run=True), lambda: FakeClient())
    with pytest.raises(InstagramError, match="9:16"):
        uploader.upload(video, "caption")


def test_rejects_too_short_video(tmp_path):
    video = _make_video(tmp_path / "short.mp4", duration=1.5)
    uploader = InstagramUploader(InstagramConfig(dry_run=True), lambda: FakeClient())
    with pytest.raises(InstagramError, match="must be 3-90s"):
        uploader.upload(video, "caption")


def test_rejects_video_without_audio(tmp_path):
    video = _make_video(tmp_path / "silent.mp4", audio=False)
    uploader = InstagramUploader(InstagramConfig(dry_run=True), lambda: FakeClient())
    with pytest.raises(InstagramError, match="audio"):
        uploader.upload(video, "caption")


def test_rejects_missing_file(tmp_path):
    uploader = InstagramUploader(InstagramConfig(dry_run=True), lambda: FakeClient())
    with pytest.raises(InstagramError, match="not found"):
        uploader.upload(tmp_path / "nope.mp4", "caption")
