from __future__ import annotations

import pytest

from reddit_reels.config import AppConfig, ConfigError
from reddit_reels.script_writer import (
    ScriptError,
    ScriptWriter,
    _coerce_script,
    _system_prompt,
    fallback_script,
)


def test_fallback_script_starts_with_hook(sample_post):
    script = fallback_script(sample_post, target_seconds=30)
    assert script.scenes[0].narration == script.hook
    assert "MadeMeSmile" in script.hook
    assert len(script.scenes) >= 3
    assert 10 <= script.word_count <= 90
    assert all(tag.startswith("#") for tag in script.hashtags)
    assert script.model == "offline-template"


def test_fallback_respects_short_target(sample_post):
    script = fallback_script(sample_post, target_seconds=8)
    assert script.word_count < 35


def test_writer_without_key_uses_template(sample_post):
    writer = ScriptWriter(AppConfig.load().openai)
    script = writer.write(sample_post)
    assert script.model == "offline-template"


def test_coerce_script_normalizes_payload(sample_post):
    payload = {
        "hook": "You will not believe this",
        "scenes": [
            {"narration": "First thing happened.", "on_screen": "First thing"},
            {"narration": "Second thing happened.", "on_screen": ""},
        ],
        "caption": "A caption.",
        "hashtags": ["reddit", "#Viral", "bad tag!"],
    }
    script = _coerce_script(payload, sample_post, "gpt-4o-mini", target_seconds=30)
    assert [scene.narration for scene in script.scenes] == [
        "First thing happened.",
        "Second thing happened.",
    ]
    # empty on_screen falls back to narration
    assert script.scenes[1].on_screen == "Second thing happened."
    assert script.hashtags == ["#reddit", "#Viral", "#badtag"]
    assert script.caption == "A caption."


def test_coerce_script_trims_overlong_narration(sample_post):
    long_scene = {"narration": "word " * 40, "on_screen": "long"}
    payload = {
        "hook": "hook",
        "scenes": [long_scene for _ in range(6)],
        "caption": "c",
        "hashtags": ["#a"],
    }
    script = _coerce_script(payload, sample_post, "m", target_seconds=30)
    assert script.word_count <= int(30 * 3.2)


def test_coerce_script_rejects_empty(sample_post):
    with pytest.raises(ScriptError):
        _coerce_script({"scenes": []}, sample_post, "m")


def test_system_prompt_scales_with_target():
    prompt = _system_prompt(30)
    assert "30-second" in prompt
    assert "67-80 words" in prompt
    assert "5 to 6 scenes" in prompt


def test_config_rejects_bad_video_size(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.delenv("VIDEO_WIDTH", raising=False)
    monkeypatch.delenv("VIDEO_HEIGHT", raising=False)
    monkeypatch.setenv("VIDEO_WIDTH", "1081")
    monkeypatch.setenv("VIDEO_HEIGHT", "1920")
    with pytest.raises(ConfigError):
        AppConfig.load(env)
