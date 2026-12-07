"""Fetch trending posts from Reddit, with an offline fixture fallback."""

from __future__ import annotations

import json
import logging
import random
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .config import RedditConfig
from .models import Post

log = logging.getLogger(__name__)

SAMPLE_POSTS_FILE = Path(__file__).resolve().parent.parent / "data" / "sample_posts.json"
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


def _to_post(submission: Any) -> Post:
    body = getattr(submission, "selftext", "") or ""
    return Post(
        id=str(submission.id),
        title=(submission.title or "").strip(),
        body=_clean_body(body),
        subreddit=str(getattr(submission.subreddit, "display_name", "") or ""),
        author=str(getattr(submission, "author", "") or "[deleted]"),
        score=int(getattr(submission, "score", 0) or 0),
        permalink=str(getattr(submission, "permalink", "") or ""),
        url=str(getattr(submission, "url", "") or ""),
        created_utc=float(getattr(submission, "created_utc", 0) or 0),
    )


def _is_usable(post: Post, min_score: int) -> bool:
    if post.score < min_score or len(post.title) < 15:
        return False
    if post.body.startswith("[removed]") or post.body.startswith("[deleted]"):
        return False
    return "http" not in post.title.lower()


class RedditSource:
    """Thin wrapper around praw with credential checks and clean errors."""

    def __init__(self, config: RedditConfig) -> None:
        self.config = config

    def _client(self) -> Any:
        if not self.config.has_credentials:
            raise RedditError(
                "Reddit credentials are missing. Set REDDIT_CLIENT_ID and "
                "REDDIT_CLIENT_SECRET in .env, or run with --offline."
            )
        import praw  # imported lazily so offline mode has no Reddit dependency cost

        kwargs: dict[str, Any] = {
            "client_id": self.config.client_id,
            "client_secret": self.config.client_secret,
            "user_agent": self.config.user_agent,
        }
        if self.config.username and self.config.password:
            kwargs.update(username=self.config.username, password=self.config.password)
        return praw.Reddit(**kwargs)

    def fetch_trending(
        self, limit: int = 10, subreddits: Iterable[str] | None = None
    ) -> list[Post]:
        """Return trending posts sorted by score, filtered for quality."""
        names = tuple(subreddits or self.config.subreddits)
        reddit = self._client()
        target = "+".join(names)
        log.info("Fetching hot posts from r/%s (limit=%s)", target, self.config.fetch_limit)
        try:
            listing = reddit.subreddit(target).hot(limit=self.config.fetch_limit)
            posts: list[Post] = []
            seen: set[str] = set()
            for submission in listing:
                if getattr(submission, "stickied", False) or getattr(submission, "over_18", False):
                    continue
                post = _to_post(submission)
                if post.id in seen or not _is_usable(post, self.config.min_score):
                    continue
                seen.add(post.id)
                posts.append(post)
        except Exception as exc:  # prawcore raises a variety of transport/auth errors
            raise RedditError(f"Reddit request failed: {exc}") from exc

        posts.sort(key=lambda p: p.score, reverse=True)
        if not posts:
            raise RedditError(
                f"No usable posts found in r/{target}. Try lowering REDDIT_MIN_SCORE."
            )
        return posts[:limit]

    def fetch_by_url(self, url: str) -> Post:
        reddit = self._client()
        try:
            submission = reddit.submission(url=url)
            _ = submission.title  # force the lazy fetch
        except Exception as exc:
            raise RedditError(f"Could not load {url}: {exc}") from exc
        return _to_post(submission)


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
