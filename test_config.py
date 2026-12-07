from __future__ import annotations

import json

import pytest

from reddit_reels.config import AppConfig, ConfigError


def test_load_parses_env_values(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.setenv("REDDIT_SUBREDDITS", "r/AskReddit, tifu")
    monkeypatch.setenv("IG_DRY_RUN", "false")
    monkeypatch.setenv("REDDIT_MIN_SCORE", "42")
    monkeypatch.setenv("VIDEO_WIDTH", "720")
    monkeypatch.setenv("VIDEO_HEIGHT", "1280")

    config = AppConfig.load(env)
    assert config.reddit.subreddits == ("AskReddit", "tifu")
    assert config.instagram.dry_run is False
    assert config.reddit.min_score == 42
    assert (config.video.width, config.video.height) == (720, 1280)


def test_dry_run_defaults_to_true(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.delenv("IG_DRY_RUN", raising=False)
    assert AppConfig.load(env).instagram.dry_run is True


def test_public_summary_hides_secrets(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-super-secret")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "reddit-secret")
    monkeypatch.setenv("IG_PASSWORD", "ig-secret")

    summary = AppConfig.load(env).public_summary()
    dumped = json.dumps(summary)
    for secret in ("sk-super-secret", "reddit-secret", "ig-secret"):
        assert secret not in dumped
    assert summary["openai"]["enabled"] is True


def test_missing_env_file_raises(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        AppConfig.load(tmp_path / "missing.env")


def test_invalid_integer_raises(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.setenv("VIDEO_FPS", "not-a-number")
    with pytest.raises(ConfigError, match="VIDEO_FPS"):
        AppConfig.load(env)
