"""Environment-driven configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REDDIT_USER_AGENT = "reddit-reels/1.0 (by /u/unknown)"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = _env(name)
    if not raw:
        return default
    items = tuple(item.strip().removeprefix("r/") for item in raw.split(",") if item.strip())
    return items or default


def _resolve_path(value: str | None, default: Path) -> Path:
    path = Path(value).expanduser() if value else default
    return path if path.is_absolute() else (PROJECT_ROOT / path)


@dataclass(frozen=True)
class RedditConfig:
    user_agent: str = DEFAULT_REDDIT_USER_AGENT
    subreddits: tuple[str, ...] = ("popular",)
    min_score: int = 500
    fetch_limit: int = 100
    timeout: float = 15.0


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: str | None = None
    model: str = "gpt-4o-mini"
    base_url: str | None = None
    tts_model: str = "gpt-4o-mini-tts"
    tts_voice: str = "alloy"
    timeout: float = 90.0

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class TTSConfig:
    provider: str = "auto"  # auto | openai | edge | gtts | espeak
    language: str = "en"
    edge_voice: str = "en-US-AndrewNeural"
    edge_rate: str = "+0%"
    espeak_voice: str = "en-us"
    espeak_rate: int = 165
    espeak_amplitude: int = 180


@dataclass(frozen=True)
class VideoConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    target_seconds: float = 30.0
    words_per_chunk: int = 4
    handle: str = "@reddit.reels"
    font_path: Path | None = None
    scene_gap: float = 0.18
    tail_padding: float = 0.6
    preset: str = "medium"
    crf: int = 20
    background_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.width % 2 or self.height % 2:
            raise ConfigError("Video width and height must be even numbers.")
        if not 0 < self.fps <= 60:
            raise ConfigError("VIDEO_FPS must be between 1 and 60.")


@dataclass(frozen=True)
class InstagramConfig:
    username: str | None = None
    password: str | None = None
    dry_run: bool = True
    session_file: Path = field(default_factory=lambda: PROJECT_ROOT / ".sessions" / "instagram.json")
    two_factor_code: str | None = None

    @property
    def has_credentials(self) -> bool:
        return bool(self.username and self.password)


@dataclass(frozen=True)
class AppConfig:
    reddit: RedditConfig
    openai: OpenAIConfig
    tts: TTSConfig
    video: VideoConfig
    instagram: InstagramConfig
    output_dir: Path
    log_level: str = "INFO"

    @classmethod
    def load(cls, env_file: str | Path | None = None) -> AppConfig:
        env_path = Path(env_file) if env_file else DEFAULT_ENV_FILE
        if env_path.exists():
            load_dotenv(env_path, override=False)
        elif env_file:
            raise ConfigError(f"Env file not found: {env_path}")

        font_path = _env("VIDEO_FONT_PATH")
        video = VideoConfig(
            width=_env_int("VIDEO_WIDTH", 1080),
            height=_env_int("VIDEO_HEIGHT", 1920),
            fps=_env_int("VIDEO_FPS", 30),
            target_seconds=float(_env("VIDEO_TARGET_SECONDS", "30")),
            words_per_chunk=_env_int("VIDEO_WORDS_PER_CHUNK", 4),
            handle=_env("VIDEO_HANDLE", "@reddit.reels") or "@reddit.reels",
            font_path=_resolve_path(font_path, Path()) if font_path else None,
            scene_gap=float(_env("VIDEO_SCENE_GAP", "0.18")),
            tail_padding=float(_env("VIDEO_TAIL_PADDING", "0.6")),
            preset=_env("VIDEO_PRESET", "medium") or "medium",
            crf=_env_int("VIDEO_CRF", 20),
            background_dir=_resolve_path(
                _env("VIDEO_BACKGROUND_DIR"), PROJECT_ROOT / "assets" / "backgrounds"
            ),
        )

        return cls(
            reddit=RedditConfig(
                user_agent=_env("REDDIT_USER_AGENT", DEFAULT_REDDIT_USER_AGENT)
                or DEFAULT_REDDIT_USER_AGENT,
                subreddits=_env_list("REDDIT_SUBREDDITS", ("popular",)),
                min_score=_env_int("REDDIT_MIN_SCORE", 500),
                fetch_limit=_env_int("REDDIT_FETCH_LIMIT", 100),
                timeout=_env_float("REDDIT_TIMEOUT", 15.0),
            ),
            openai=OpenAIConfig(
                api_key=_env("OPENAI_API_KEY"),
                model=_env("OPENAI_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
                base_url=_env("OPENAI_BASE_URL"),
                tts_model=_env("OPENAI_TTS_MODEL", "gpt-4o-mini-tts") or "gpt-4o-mini-tts",
                tts_voice=_env("OPENAI_TTS_VOICE", "alloy") or "alloy",
                timeout=float(_env("OPENAI_TIMEOUT", "90")),
            ),
            tts=TTSConfig(
                provider=(_env("TTS_PROVIDER", "auto") or "auto").lower(),
                language=_env("TTS_LANGUAGE", "en") or "en",
                edge_voice=_env("TTS_EDGE_VOICE", "en-US-AndrewNeural") or "en-US-AndrewNeural",
                edge_rate=_env("TTS_EDGE_RATE", "+0%") or "+0%",
                espeak_voice=_env("TTS_ESPEAK_VOICE", "en-us") or "en-us",
                espeak_rate=_env_int("TTS_ESPEAK_RATE", 165),
                espeak_amplitude=_env_int("TTS_ESPEAK_AMPLITUDE", 180),
            ),
            video=video,
            instagram=InstagramConfig(
                username=_env("IG_USERNAME"),
                password=_env("IG_PASSWORD"),
                dry_run=_env_bool("IG_DRY_RUN", True),
                session_file=_resolve_path(
                    _env("IG_SESSION_FILE"), PROJECT_ROOT / ".sessions" / "instagram.json"
                ),
                two_factor_code=_env("IG_2FA_CODE"),
            ),
            output_dir=_resolve_path(_env("OUTPUT_DIR"), PROJECT_ROOT / "output"),
            log_level=(_env("LOG_LEVEL", "INFO") or "INFO").upper(),
        )

    def public_summary(self) -> dict[str, object]:
        """Config snapshot safe to write into artifacts (no secrets)."""
        return {
            "reddit": {
                "subreddits": list(self.reddit.subreddits),
                "min_score": self.reddit.min_score,
                "source": "public-json",
            },
            "openai": {"model": self.openai.model, "enabled": self.openai.enabled},
            "tts": {"provider": self.tts.provider, "language": self.tts.language},
            "video": {
                "width": self.video.width,
                "height": self.video.height,
                "fps": self.video.fps,
                "target_seconds": self.video.target_seconds,
                "handle": self.video.handle,
            },
            "instagram": {
                "username": self.instagram.username,
                "dry_run": self.instagram.dry_run,
                "credentials": self.instagram.has_credentials,
            },
            "output_dir": str(self.output_dir),
        }
