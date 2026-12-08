"""Load a hand-written script (JSON) instead of generating one from a Reddit post."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .models import Post, Scene, VideoScript


class CustomScriptError(RuntimeError):
    """Raised when a script file is missing or malformed."""


def load_script_file(path: Path) -> tuple[Post, VideoScript]:
    """Read ``path`` and return a stand-in Post plus the VideoScript it describes.

    Expected JSON::

        {"title": str, "label": str, "hook": str,
         "scenes": [{"narration": str, "on_screen": str (optional)}],
         "caption": str, "hashtags": [str]}
    """
    path = Path(path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CustomScriptError(f"Cannot read script file {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CustomScriptError(f"{path} is not valid JSON: {exc}") from exc

    raw_scenes = payload.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise CustomScriptError(f"{path} needs a non-empty 'scenes' list.")
    scenes: list[Scene] = []
    for item in raw_scenes:
        narration = " ".join(str(item.get("narration", "")).split()) if isinstance(item, dict) else ""
        if not narration:
            raise CustomScriptError(f"{path}: every scene needs a 'narration'.")
        on_screen = " ".join(str(item.get("on_screen", "")).split())
        scenes.append(Scene(narration=narration, on_screen=on_screen))

    title = " ".join(str(payload.get("title") or payload.get("hook") or scenes[0].narration).split())
    hook = " ".join(str(payload.get("hook") or title).split())
    tags = []
    for tag in payload.get("hashtags") or []:
        tag = "#" + str(tag).strip().lstrip("#").replace(" ", "")
        if len(tag) > 1 and tag not in tags:
            tags.append(tag)

    key = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    post = Post(
        id=f"custom-{key}",
        title=title,
        body="",
        subreddit="",
        author="",
        score=0,
        permalink="",
        url="",
    )
    script = VideoScript(
        hook=hook,
        scenes=scenes,
        caption=" ".join(str(payload.get("caption", "")).split()) or title,
        hashtags=tags,
        source_post_id=post.id,
        model="hand-written",
        label=" ".join(str(payload.get("label", "")).split()),
    )
    return post, script
