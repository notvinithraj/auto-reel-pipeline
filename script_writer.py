"""Write a ~30 second vertical-video script with the OpenAI API."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from .config import OpenAIConfig
from .models import Post, Scene, VideoScript

log = logging.getLogger(__name__)

def _system_prompt(target_seconds: float) -> str:
    words = round(target_seconds * 2.5)
    low, high = max(20, words - 8), words + 5
    scene_low = max(3, round(target_seconds / 6))
    scene_high = max(scene_low + 1, round(target_seconds / 5))
    return f"""You write punchy scripts for {target_seconds:.0f}-second vertical videos (Instagram Reels / TikTok).
Rules:
- Spoken narration must total {low}-{high} words, written for the ear: short sentences, no emojis, no hashtags, no URLs.
- Open with a hook that creates curiosity in under 12 words.
- {scene_low} to {scene_high} scenes. Each scene has "narration" (what the voice says) and "on_screen" (max 6 words, big caption text).
- Stay faithful to the source post. Do not invent facts, names, or numbers.
- The caption is a 1-2 sentence Instagram caption. Hashtags are 8-12 relevant tags, each starting with #.
Return only JSON with this shape:
{{"hook": str, "scenes": [{{"narration": str, "on_screen": str}}], "caption": str, "hashtags": [str]}}
"""


class ScriptError(RuntimeError):
    """Raised when a script cannot be produced."""


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9'’-]+", text)


def _normalize_hashtags(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    tags: list[str] = []
    for item in raw:
        tag = re.sub(r"[^A-Za-z0-9_]", "", str(item).strip().lstrip("#"))
        if tag and f"#{tag}" not in tags:
            tags.append(f"#{tag}")
    return tags[:12]


def _coerce_script(payload: dict[str, Any], post: Post, model: str, target_seconds: float = 30.0) -> VideoScript:
    max_words = max(35, int(target_seconds * 3.2))
    raw_scenes = payload.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ScriptError("OpenAI response had no scenes.")
    scenes: list[Scene] = []
    for item in raw_scenes:
        if not isinstance(item, dict):
            continue
        narration = " ".join(str(item.get("narration", "")).split())
        on_screen = " ".join(str(item.get("on_screen", "")).split())
        if narration:
            scenes.append(Scene(narration=narration, on_screen=on_screen))
    if not scenes:
        raise ScriptError("OpenAI response had no usable scenes.")

    hook = " ".join(str(payload.get("hook", "")).split()) or scenes[0].narration
    caption = " ".join(str(payload.get("caption", "")).split())
    hashtags = _normalize_hashtags(payload.get("hashtags"))

    script = VideoScript(
        hook=hook,
        scenes=scenes,
        caption=caption or f"{post.title}",
        hashtags=hashtags or _default_hashtags(post),
        source_post_id=post.id,
        model=model,
    )
    words = script.word_count
    if words > max_words:
        log.warning("Script is %s words (target <=%s); trimming trailing scenes.", words, max_words)
        while len(script.scenes) > 1 and script.word_count > max_words:
            script.scenes.pop()
    return script


def _default_hashtags(post: Post) -> list[str]:
    base = ["#reddit", "#redditstories", "#storytime", "#reels", "#viral"]
    if post.subreddit:
        base.append("#" + re.sub(r"[^A-Za-z0-9_]", "", post.subreddit))
    return base[:10]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [part.strip() for part in parts if part.strip()]


_TRAILING_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "for",
    "from", "with", "at", "by", "as", "what",
}


def _short(text: str, limit: int) -> str:
    """Pick a short on-screen phrase that ends at a clause boundary when possible."""
    clause = re.split(r"[,;:]|\s+(?:and|but|because|so)\s+", text.strip(), maxsplit=1)[0]
    words = _words(clause if len(_words(clause)) >= 3 else text)[:limit]
    while len(words) > 2 and words[-1].lower() in _TRAILING_STOPWORDS:
        words.pop()
    return " ".join(words).strip("'\"")


def fallback_script(post: Post, target_seconds: float = 30.0) -> VideoScript:
    """Deterministic, API-free script used offline or when OpenAI is unavailable."""
    body = post.clean_body
    sentences = _sentences(body)
    hook = (
        f"Wait until you hear what happened in r/{post.subreddit}."
        if post.subreddit
        else "Wait until you hear how this one ended."
    )

    beats: list[str] = []
    for sentence in sentences:
        if len(_words(sentence)) >= 4:
            beats.append(sentence if sentence.endswith((".", "!", "?")) else sentence + ".")
    if not beats:
        beats = [post.title.rstrip(".") + "."]

    # ~2.5 spoken words per second, minus the hook.
    budget = int(target_seconds * 2.5)
    used = len(_words(hook))
    selected: list[str] = []
    for beat in beats:
        words = len(_words(beat))
        if used + words > budget and selected:
            break
        selected.append(beat)
        used += words

    scenes: list[Scene] = [Scene(narration=hook, on_screen=_short(hook, 5))]
    scenes.extend(Scene(narration=beat, on_screen=_short(beat, 5)) for beat in selected)
    if len(scenes) < 3 or used < target_seconds * 2.0:
        scenes.append(Scene(narration="Follow for more stories like this one.", on_screen="Follow for more"))

    return VideoScript(
        hook=hook,
        scenes=scenes,
        caption=post.title.strip(),
        hashtags=_default_hashtags(post),
        source_post_id=post.id,
        model="offline-template",
    )


class ScriptWriter:
    """Generates a VideoScript from a Reddit post."""

    def __init__(self, config: OpenAIConfig, target_seconds: float = 30.0) -> None:
        self.config = config
        self.target_seconds = target_seconds

    def write(self, post: Post) -> VideoScript:
        if not self.config.enabled:
            log.warning("OPENAI_API_KEY not set; using the offline script template.")
            return fallback_script(post, self.target_seconds)
        try:
            payload = self._request(post)
            return _coerce_script(payload, post, self.config.model, self.target_seconds)
        except Exception as exc:  # noqa: BLE001 - any API failure must fall back to the template
            log.error("OpenAI script generation failed (%s); falling back to template.", exc)
            return fallback_script(post, self.target_seconds)

    def _request(self, post: Post) -> dict[str, Any]:
        from openai import OpenAI

        client = OpenAI(
            api_key=self.config.api_key,
            base_url=self.config.base_url,
            timeout=self.config.timeout,
        )
        body = post.clean_body[:1500] or "(the post is title-only)"
        user_prompt = (
            f"Subreddit: r/{post.subreddit}\n"
            f"Upvotes: {post.score}\n"
            f"Title: {post.title}\n"
            f"Body: {body}\n\n"
            f"Write the 30-second script now."
        )
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": _system_prompt(self.target_seconds)},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.8,
        }
        try:
            response = client.chat.completions.create(
                response_format={"type": "json_object"}, **kwargs
            )
        except Exception:  # noqa: BLE001 - retry without response_format on any API error
            # Some OpenAI-compatible endpoints reject response_format.
            response = client.chat.completions.create(**kwargs)
        content = response.choices[0].message.content or ""
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if not match:
                raise ScriptError("OpenAI did not return JSON.") from exc
            return json.loads(match.group(0))
