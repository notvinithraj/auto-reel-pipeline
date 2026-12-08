"""Text-to-speech with interchangeable providers: OpenAI, edge-tts, gTTS, espeak-ng."""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .config import OpenAIConfig, TTSConfig
from .utils import MediaError, media_duration, which

log = logging.getLogger(__name__)

PROVIDERS = ("openai", "edge", "gtts", "espeak")


class TTSError(RuntimeError):
    """Raised when speech cannot be synthesized."""


@dataclass(frozen=True)
class SpeechClip:
    path: Path
    duration: float


def speakable(text: str) -> str:
    """Remove markup that TTS engines read out literally."""
    text = re.sub(r"\br/(\w+)", r"r slash \1", text)
    text = re.sub(r"\bu/(\w+)", r"u slash \1", text)
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


class TextToSpeech:
    def __init__(self, config: TTSConfig, openai_config: OpenAIConfig) -> None:
        self.config = config
        self.openai_config = openai_config
        self._provider: str | None = None

    @property
    def provider(self) -> str:
        if self._provider is None:
            self._provider = self._resolve_provider()
        return self._provider

    def _resolve_provider(self) -> str:
        requested = self.config.provider
        if requested not in ("auto", *PROVIDERS):
            raise TTSError(
                f"Unknown TTS_PROVIDER={requested!r}. Choose auto, openai, edge, gtts or espeak."
            )

        if requested == "openai":
            if not self.openai_config.enabled:
                raise TTSError("TTS_PROVIDER=openai requires OPENAI_API_KEY.")
            return "openai"
        if requested == "edge":
            if not self._edge_available():
                raise TTSError("TTS_PROVIDER=edge requires the edge-tts package (pip install edge-tts).")
            return "edge"
        if requested == "gtts":
            if not self._gtts_works():
                raise TTSError("TTS_PROVIDER=gtts is unavailable (no network or gTTS missing).")
            return "gtts"
        if requested == "espeak":
            if not which("espeak-ng"):
                raise TTSError("TTS_PROVIDER=espeak requires espeak-ng (apt-get install espeak-ng).")
            return "espeak"

        # auto
        if self.openai_config.enabled:
            return "openai"
        if self._edge_available():
            return "edge"
        if self._gtts_works():
            return "gtts"
        if which("espeak-ng"):
            return "espeak"
        raise TTSError("No TTS provider available. Run pip install edge-tts or install espeak-ng.")

    @staticmethod
    def _edge_available() -> bool:
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            return False
        return True

    def _gtts_works(self) -> bool:
        try:
            from gtts import gTTS
        except ImportError:
            return False
        try:
            with tempfile.TemporaryDirectory() as tmp:
                gTTS(text="hello", lang=self.config.language).save(str(Path(tmp) / "probe.mp3"))
            return True
        except Exception as exc:  # noqa: BLE001 - network failures are expected here
            log.debug("gTTS probe failed: %s", exc)
            return False

    def synthesize(self, text: str, out_path: Path) -> Path:
        text = speakable(text)
        if not text:
            raise TTSError("Cannot synthesize empty text.")
        provider = self.provider
        out_path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Synthesizing %s chars with %s -> %s", len(text), provider, out_path.name)
        try:
            if provider == "openai":
                self._openai(text, out_path)
            elif provider == "edge":
                self._edge(text, out_path)
            elif provider == "gtts":
                self._gtts(text, out_path)
            else:
                self._espeak(text, out_path)
        except Exception as exc:
            raise TTSError(f"{provider} synthesis failed: {exc}") from exc
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise TTSError(f"{provider} produced no audio at {out_path}")
        return out_path

    def synthesize_scenes(self, texts: Sequence[str], out_dir: Path) -> list[SpeechClip]:
        try:
            return self._synthesize_all(texts, out_dir)
        except TTSError as first_error:
            error = first_error
            failed = self.provider
            for fallback in PROVIDERS[PROVIDERS.index(failed) + 1 :]:
                if fallback == "openai" or not self._can_fall_back_to(fallback):
                    continue
                log.warning("%s synthesis failed (%s); falling back to %s.", failed, error, fallback)
                self._provider = fallback
                try:
                    return self._synthesize_all(texts, out_dir)
                except TTSError as exc:
                    error, failed = exc, fallback
            raise error

    def _can_fall_back_to(self, provider: str) -> bool:
        if provider == "edge":
            return self._edge_available()
        if provider == "gtts":
            return self._gtts_works()
        return bool(which("espeak-ng"))

    def _synthesize_all(self, texts: Sequence[str], out_dir: Path) -> list[SpeechClip]:
        ext = {"openai": ".mp3", "edge": ".mp3", "gtts": ".mp3", "espeak": ".wav"}[self.provider]
        clips: list[SpeechClip] = []
        for index, text in enumerate(texts):
            path = out_dir / f"scene_{index:02d}{ext}"
            self.synthesize(text, path)
            try:
                duration = media_duration(path)
            except MediaError as exc:
                raise TTSError(str(exc)) from exc
            clips.append(SpeechClip(path=path, duration=duration))
        return clips

    def _openai(self, text: str, out_path: Path) -> None:
        from openai import OpenAI

        client = OpenAI(
            api_key=self.openai_config.api_key,
            base_url=self.openai_config.base_url,
            timeout=self.openai_config.timeout,
        )
        response = client.audio.speech.create(
            model=self.openai_config.tts_model,
            voice=self.openai_config.tts_voice,
            input=text,
            response_format="mp3",
        )
        response.write_to_file(str(out_path))

    def _edge(self, text: str, out_path: Path) -> None:
        import asyncio

        import edge_tts

        async def _run() -> None:
            communicate = edge_tts.Communicate(
                text, self.config.edge_voice, rate=self.config.edge_rate
            )
            await communicate.save(str(out_path))

        asyncio.run(_run())

    def _gtts(self, text: str, out_path: Path) -> None:
        from gtts import gTTS

        gTTS(text=text, lang=self.config.language, slow=False).save(str(out_path))

    def _espeak(self, text: str, out_path: Path) -> None:
        result = subprocess.run(
            [
                "espeak-ng",
                "-v",
                self.config.espeak_voice,
                "-s",
                str(self.config.espeak_rate),
                "-a",
                str(self.config.espeak_amplitude),
                "-w",
                str(out_path),
                text,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise TTSError(result.stderr.strip() or "espeak-ng exited non-zero")
