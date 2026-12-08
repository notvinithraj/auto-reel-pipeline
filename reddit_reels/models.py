"""Plain data objects shared by the pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Post:
    """A normalized Reddit submission."""

    id: str
    title: str
    body: str
    subreddit: str
    author: str
    score: int
    permalink: str
    url: str
    created_utc: float = 0.0

    @property
    def source_url(self) -> str:
        if self.permalink.startswith("http"):
            return self.permalink
        return f"https://www.reddit.com{self.permalink}"

    @property
    def clean_body(self) -> str:
        return " ".join(self.body.split())


@dataclass(frozen=True)
class Scene:
    """One beat of the video: what is spoken and what is shown."""

    narration: str
    on_screen: str = ""

    def __post_init__(self) -> None:
        if not self.on_screen:
            object.__setattr__(self, "on_screen", self.narration)


@dataclass
class VideoScript:
    """A short-form script derived from a Reddit post."""

    hook: str
    scenes: list[Scene]
    caption: str
    hashtags: list[str]
    source_post_id: str
    model: str = "offline"
    label: str = ""

    @property
    def narration(self) -> str:
        return " ".join(scene.narration for scene in self.scenes)

    @property
    def word_count(self) -> int:
        return len(self.narration.split())

    def instagram_caption(self, handle: str = "", max_chars: int = 2200) -> str:
        parts = [self.caption.strip()]
        if handle:
            parts.append(f"Follow {handle} for more.")
        if self.hashtags:
            parts.append(" ".join(self.hashtags))
        text = "\n\n".join(part for part in parts if part)
        if len(text) > max_chars:
            text = text[: max_chars - 1].rstrip() + "…"
        return text


@dataclass(frozen=True)
class CaptionChunk:
    """A caption card shown for ``duration`` seconds."""

    text: str
    duration: float


@dataclass(frozen=True)
class RenderResult:
    video_path: Path
    audio_path: Path
    duration: float
    width: int
    height: int
    chunk_count: int


@dataclass(frozen=True)
class UploadResult:
    uploaded: bool
    reason: str | None = None
    media_id: str | None = None
    permalink: str | None = None


@dataclass
class PipelineResult:
    post: Post
    script: VideoScript
    render: RenderResult
    upload: UploadResult | None
    work_dir: Path
    artifacts: dict[str, str] = field(default_factory=dict)
