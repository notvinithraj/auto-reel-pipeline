"""Small helpers shared across modules."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


class MediaError(RuntimeError):
    """Raised when a media tool (ffmpeg/ffprobe/espeak) fails."""


def which(binary: str) -> str | None:
    return shutil.which(binary)


def slugify(text: str, max_length: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:max_length].rstrip("-")) or "post"


def media_duration(path: Path) -> float:
    """Return the duration of a media file in seconds using ffprobe."""
    ffprobe = which("ffprobe")
    if not ffprobe:
        raise MediaError("ffprobe not found. Install ffmpeg (apt-get install ffmpeg).")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise MediaError(f"ffprobe failed for {path}: {result.stderr.strip()}")
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise MediaError(f"ffprobe returned no duration for {path}") from exc


def probe_streams(path: Path) -> dict[str, Any]:
    """Return ffprobe JSON metadata (streams + format) for a media file."""
    ffprobe = which("ffprobe")
    if not ffprobe:
        raise MediaError("ffprobe not found. Install ffmpeg (apt-get install ffmpeg).")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,duration",
            "-show_entries",
            "format=duration,size",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise MediaError(f"ffprobe failed for {path}: {result.stderr.strip()}")
    return json.loads(result.stdout or "{}")


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def word_count(text: str) -> int:
    return len(text.split())
