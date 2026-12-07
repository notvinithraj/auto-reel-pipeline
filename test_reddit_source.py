from __future__ import annotations

import pytest

from reddit_reels.config import RedditConfig
from reddit_reels.reddit_source import (
    RedditError,
    RedditSource,
    _is_usable,
    _to_post,
    load_sample_posts,
    pick_post,
)


class FakeSubreddit:
    display_name = "TestSub"


class FakeSubmission:
    id = "xyz789"
    title = "A perfectly reasonable title for a post"
    selftext = "Some body text with a [link](https://example.com) and *markdown*."
    subreddit = FakeSubreddit()
    author = "tester"
    score = 4321
    permalink = "/r/TestSub/comments/xyz789/"
    url = "https://reddit.com/xyz789"
    created_utc = 1700000000.0


def test_to_post_normalizes_fields():
    post = _to_post(FakeSubmission())
    assert post.id == "xyz789"
    assert post.subreddit == "TestSub"
    assert post.body == "Some body text with a link and markdown."
    assert post.source_url == "https://www.reddit.com/r/TestSub/comments/xyz789/"


def test_is_usable_filters_low_quality():
    post = _to_post(FakeSubmission())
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


def test_fetch_without_credentials_raises():
    source = RedditSource(RedditConfig())
    with pytest.raises(RedditError, match="credentials"):
        source.fetch_trending()
