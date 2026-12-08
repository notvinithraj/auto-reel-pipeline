from __future__ import annotations

import json

import pytest

from reddit_reels.custom_script import CustomScriptError, load_script_file
from reddit_reels.video_renderer import active_word


def test_load_script_file_builds_post_and_script(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({
        "title": "Honey never spoils",
        "label": "DID YOU KNOW?",
        "hook": "Honey never spoils.",
        "scenes": [{"narration": "Honey never spoils."}, {"narration": "Really.", "on_screen": "REALLY"}],
        "caption": "Wild.",
        "hashtags": ["facts", "#funfacts"],
    }))
    post, script = load_script_file(path)
    assert post.title == "Honey never spoils" and post.subreddit == ""
    assert script.label == "DID YOU KNOW?" and script.model == "hand-written"
    assert script.scenes[0].on_screen == "Honey never spoils."  # defaults to the narration
    assert script.scenes[1].on_screen == "REALLY"
    assert script.hashtags == ["#facts", "#funfacts"]
    assert script.source_post_id == post.id


def test_load_script_file_rejects_bad_input(tmp_path):
    with pytest.raises(CustomScriptError):
        load_script_file(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(CustomScriptError):
        load_script_file(bad)
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"scenes": []}))
    with pytest.raises(CustomScriptError):
        load_script_file(empty)


def test_bundled_scripts_are_valid():
    from pathlib import Path

    files = sorted((Path(__file__).parent / "scripts").glob("*.json"))
    assert files
    for path in files:
        _, script = load_script_file(path)
        assert 40 <= script.word_count <= 110


def test_active_word_advances_through_the_card():
    text = "one two three four"
    picks = [active_word(text, t, 4.0) for t in (0.0, 1.3, 2.6, 3.9)]
    assert picks[0] == 0 and picks[-1] == 3
    assert picks == sorted(picks)
    assert active_word("solo", 1.0, 2.0) == 0
