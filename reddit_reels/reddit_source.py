"""Fetch trending posts from Reddit's public JSON endpoints (no OAuth, no API keys)."""

from __future__ import annotations

import json
import logging
import random
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .config import RedditConfig
from .models import Post

log = logging.getLogger(__name__)

SAMPLE_POSTS_FILE = Path(__file__).resolve().parent.parent / "data" / "sample_posts.json"
PUBLIC_BASE = "https://www.reddit.com"
_URL_RE = re.compile(r"https?://\S+")


class RedditError(RuntimeError):
    """Raised when posts cannot be fetched from Reddit."""


def _clean_body(text: str, limit: int = 1200) -> str:
    text = text.replace("\r", "\n")
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)  # markdown links -> label
    text = _URL_RE.sub("", text)
    text = re.sub(r"[*_`>#]+", "", text)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def _to_post(data: dict[str, Any]) -> Post:
    body = data.get("selftext") or ""
    return Post(
        id=str(data.get("id") or ""),
        title=(data.get("title") or "").strip(),
        body=_clean_body(body),
        subreddit=str(data.get("subreddit") or ""),
        author=str(data.get("author") or "[deleted]"),
        score=int(data.get("score") or 0),
        permalink=str(data.get("permalink") or ""),
        url=str(data.get("url") or ""),
        created_utc=float(data.get("created_utc") or 0),
    )


def _is_usable(post: Post, min_score: int) -> bool:
    if post.score < min_score or len(post.title) < 15:
        return False
    if post.body.startswith("[removed]") or post.body.startswith("[deleted]"):
        return False
    return "http" not in post.title.lower()


def _request_json(url: str, user_agent: str, timeout: float) -> Any:
    request = urllib.request.Request(
        url, headers={"User-Agent": user_agent, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry = exc.headers.get("Retry-After") if exc.headers else None
            wait = f" Retry after {retry}s." if retry else ""
            raise RedditError(
                f"Reddit rate-limited the request (HTTP 429).{wait} Wait a minute, or use --offline."
            ) from exc
        if exc.code in (401, 403):
            raise RedditError(
                f"Reddit refused the request (HTTP {exc.code}). Its public JSON endpoints often "
                "block cloud/datacenter IPs and generic user agents. Set a descriptive "
                "REDDIT_USER_AGENT, try another network, or use --offline."
            ) from exc
        raise RedditError(f"Reddit request failed (HTTP {exc.code}: {exc.reason}).") from exc
    except urllib.error.URLError as exc:
        raise RedditError(f"Could not reach Reddit: {exc.reason}. Use --offline to keep working.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RedditError(
            "Reddit returned a non-JSON response, which usually means an HTML block page. "
            "Try --offline or a different network."
        ) from exc


def _listing_url(target: str, fetch_limit: int) -> str:
    query = urllib.parse.urlencode({"limit": max(1, min(fetch_limit, 100)), "raw_json": 1})
    path = "/r/popular.json" if target.lower() == "popular" else f"/r/{target}/hot.json"
    return f"{PUBLIC_BASE}{path}?{query}"


def _post_json_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    host = parsed.netloc.lower()
    if host != "reddit.com" and not host.endswith(".reddit.com"):
        raise RedditError(f"Not a Reddit URL: {url}")
    path = parsed.path.rstrip("/")
    if not path.endswith(".json"):
        path += ".json"
    return urllib.parse.urlunparse(parsed._replace(path=path, query="raw_json=1", fragment=""))


class RedditSource:
    """Read Reddit listings from the public JSON endpoints."""

    def __init__(self, config: RedditConfig) -> None:
        self.config = config

    def _target(self, subreddits: Iterable[str] | None) -> str:
        names = [
            name.strip().removeprefix("r/").strip("/")
            for name in (subreddits or self.config.subreddits)
            if name and name.strip()
        ]
        return "+".join(names) or "popular"

    def fetch_trending(
        self, limit: int = 10, subreddits: Iterable[str] | None = None
    ) -> list[Post]:
        """Return hot posts sorted by score, filtered for quality."""
        target = self._target(subreddits)
        url = _listing_url(target, self.config.fetch_limit)
        log.info("Fetching hot posts from r/%s", target)
        payload = _request_json(url, self.config.user_agent, self.config.timeout)

        children = (payload.get("data") or {}).get("children") or []
        posts: list[Post] = []
        seen: set[str] = set()
        for child in children:
            data = child.get("data") or {}
            if data.get("stickied") or data.get("over_18"):
                continue
            post = _to_post(data)
            if not post.id or post.id in seen or not _is_usable(post, self.config.min_score):
                continue
            seen.add(post.id)
            posts.append(post)

        posts.sort(key=lambda p: p.score, reverse=True)
        if not posts:
            raise RedditError(
                f"No usable posts found in r/{target}. "
                "Try lowering REDDIT_MIN_SCORE or use --offline."
            )
        return posts[:limit]

    def fetch_by_url(self, url: str) -> Post:
        json_url = _post_json_url(url)
        payload = _request_json(json_url, self.config.user_agent, self.config.timeout)
        if isinstance(payload, list):
            payload = payload[0] if payload else {}
        children = (payload.get("data") or {}).get("children") or []
        if not children:
            raise RedditError(f"No post data returned for {url}")
        return _to_post(children[0].get("data") or {})


def load_sample_posts(path: Path | str = SAMPLE_POSTS_FILE) -> list[Post]:
    """Load the bundled offline fixture."""
    fixture = Path(path)
    if not fixture.exists():
        raise RedditError(f"Offline fixture not found: {fixture}")
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    return [
        Post(
            id=str(item["id"]),
            title=item["title"],
            body=_clean_body(item.get("body", "")),
            subreddit=item.get("subreddit", "popular"),
            author=item.get("author", "unknown"),
            score=int(item.get("score", 0)),
            permalink=item.get("permalink", f"/r/popular/comments/{item['id']}/"),
            url=item.get("url", ""),
            created_utc=float(item.get("created_utc", 0)),
        )
        for item in payload
    ]


def pick_post(posts: list[Post], seed: int | None = None) -> Post:
    if not posts:
        raise RedditError("No posts available to pick from.")
    return random.Random(seed).choice(posts) if seed is not None else random.choice(posts)
