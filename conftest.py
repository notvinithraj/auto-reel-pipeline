from __future__ import annotations

import os

import pytest

from reddit_reels.models import Post, Scene, VideoScript


@pytest.fixture
def sample_post() -> Post:
    return Post(
        id="abc123",
        title="My neighbour built a treehouse and the whole street got involved",
        body=(
            "It started as a few planks on a Saturday. By Sunday there were eleven people, "
            "two ladders, and a petition to make it official. The council said no. "
            "Then the neighbour painted it bright yellow and everyone stopped complaining. "
            "Now it has a bookshelf and a tiny flag."
        ),
        subreddit="MadeMeSmile",
        author="treehouse_tony",
        score=12500,
        permalink="/r/MadeMeSmile/comments/abc123/",
        url="https://www.reddit.com/r/MadeMeSmile/comments/abc123/",
    )


@pytest.fixture
def short_script() -> VideoScript:
    return VideoScript(
        hook="Wait until you see this.",
        scenes=[
            Scene(narration="It started as a few planks on a Saturday.", on_screen="It started small"),
            Scene(narration="By Sunday eleven people had joined in.", on_screen="Then everyone joined"),
            Scene(narration="The council said no, so they painted it yellow.", on_screen="So they painted it"),
        ],
        caption="A street came together to build something silly.",
        hashtags=["#reddit", "#storytime"],
        source_post_id="abc123",
        model="test",
    )


@pytest.fixture(autouse=True)
def _restore_environment():
    """AppConfig.load() runs load_dotenv, which mutates os.environ."""
    snapshot = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(snapshot)
