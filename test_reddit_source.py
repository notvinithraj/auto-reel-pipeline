from __future__ import annotations

import io
import urllib.error

import pytest

from reddit_reels import reddit_source
from reddit_reels.config import RedditConfig
from reddit_reels.reddit_source import (
    RedditError,
    RedditSource,
    _is_usable,
    _to_post,
    load_sample_posts,
    pick_post,
)

SAMPLE_DATA = {
    "id": "xyz789",
    "title": "A perfectly reasonable title for a post",
    "selftext": "Some body text with a [link](https://example.com) and *markdown*.",
    "subreddit": "TestSub",
    "author": "tester",
    "score": 4321,
    "permalink": "/r/TestSub/comments/xyz789/",
    "url": "https://reddit.com/xyz789",
    "created_utc": 1700000000.0,
}


def _listing(children: list[dict]) -> dict:
    return {"data": {"children": [{"data": child} for child in children]}}


def _stub_request(monkeypatch, payload, captured: dict | None = None):
    def fake(url: str, user_agent: str, timeout: float):
        if captured is not None:
            captured.update(url=url, user_agent=user_agent, timeout=timeout)
        return payload

    monkeypatch.setattr(reddit_source, "_request_json", fake)


def test_to_post_normalizes_fields():
    post = _to_post(SAMPLE_DATA)
    assert post.id == "xyz789"
    assert post.subreddit == "TestSub"
    assert post.body == "Some body text with a link and markdown."
    assert post.source_url == "https://www.reddit.com/r/TestSub/comments/xyz789/"


def test_is_usable_filters_low_quality():
    post = _to_post(SAMPLE_DATA)
    assert _is_usable(post, min_score=1000)
    assert not _is_usable(post, min_score=9999)


def test_sample_posts_load():
    posts = load_sample_posts()
    assert len(posts) == 5
    assert all(post.title and post.subreddit for post in posts)
    assert all(post.score > 1000 for post in posts)


def test_pick_post_is_deterministic():
    posts = load_sample_posts()
    assert pick_post(posts, seed=3).id == pick_post(posts, seed=3).id


def test_fetch_trending_parses_filters_and_sorts(monkeypatch):
    payload = _listing(
        [
            dict(SAMPLE_DATA, id="keep-low", score=1200),
            dict(SAMPLE_DATA, id="keep-high", score=9000),
            dict(SAMPLE_DATA, id="too-low", score=10),
            dict(SAMPLE_DATA, id="sticky", score=8000, stickied=True),
            dict(SAMPLE_DATA, id="nsfw", score=8000, over_18=True),
            dict(SAMPLE_DATA, id="short", title="Too short", score=8000),
        ]
    )
    captured: dict = {}
    _stub_request(monkeypatch, payload, captured)

    posts = RedditSource(RedditConfig(min_score=1000)).fetch_trending()

    assert [p.id for p in posts] == ["keep-high", "keep-low"]
    assert captured["url"].startswith("https://www.reddit.com/r/popular.json?")
    assert "raw_json=1" in captured["url"]


def test_fetch_trending_builds_multi_subreddit_url(monkeypatch):
    captured: dict = {}
    _stub_request(monkeypatch, _listing([SAMPLE_DATA]), captured)

    RedditSource(RedditConfig(min_score=1000)).fetch_trending(subreddits=["r/AskReddit", "tifu"])

    assert "/r/AskReddit+tifu/hot.json" in captured["url"]


def test_fetch_trending_respects_limit_and_caps_page_size(monkeypatch):
    payload = _listing([dict(SAMPLE_DATA, id=f"p{i}", score=5000 + i) for i in range(5)])
    captured: dict = {}
    _stub_request(monkeypatch, payload, captured)

    posts = RedditSource(RedditConfig(min_score=1000, fetch_limit=250)).fetch_trending(limit=2)

    assert len(posts) == 2
    assert "limit=100" in captured["url"]


def test_fetch_trending_raises_when_nothing_usable(monkeypatch):
    _stub_request(monkeypatch, _listing([dict(SAMPLE_DATA, id="low", score=1)]))
    with pytest.raises(RedditError, match="No usable posts"):
        RedditSource(RedditConfig(min_score=1000)).fetch_trending()


@pytest.mark.parametrize("code", [403, 429])
def test_http_errors_become_clear_messages(monkeypatch, code):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, code, "blocked", {"Retry-After": "30"}, io.BytesIO(b"")
        )

    monkeypatch.setattr(reddit_source.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RedditError, match=str(code)):
        RedditSource(RedditConfig()).fetch_trending()


def test_non_json_response_is_reported(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"<html>blocked</html>"

    monkeypatch.setattr(reddit_source.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(RedditError, match="non-JSON"):
        RedditSource(RedditConfig()).fetch_trending()


def test_fetch_by_url_appends_json_and_parses_listing(monkeypatch):
    captured: dict = {}
    _stub_request(monkeypatch, [_listing([SAMPLE_DATA])], captured)

    post = RedditSource(RedditConfig()).fetch_by_url(
        "https://www.reddit.com/r/TestSub/comments/xyz789/some-slug/"
    )

    assert post.id == "xyz789"
    assert captured["url"] == (
        "https://www.reddit.com/r/TestSub/comments/xyz789/some-slug.json?raw_json=1"
    )


def test_fetch_by_url_rejects_non_reddit_hosts():
    with pytest.raises(RedditError, match="Not a Reddit URL"):
        RedditSource(RedditConfig()).fetch_by_url("https://example.com/r/test/comments/1/")
