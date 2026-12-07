from __future__ import annotations

import pytest

from reddit_reels.config import OpenAIConfig, TTSConfig
from reddit_reels.tts import TextToSpeech, TTSError, speakable


def test_speakable_rewrites_reddit_notation():
    assert speakable("Check r/AskReddit and u/someone") == "Check r slash AskReddit and u slash someone"
    assert speakable("**bold** _text_ #tag") == "bold text tag"


def test_espeak_produces_audio(tmp_path):
    tts = TextToSpeech(TTSConfig(provider="espeak"), OpenAIConfig())
    out = tmp_path / "scene.wav"
    tts.synthesize("This is a short sentence for testing.", out)
    assert out.exists() and out.stat().st_size > 1000
    clips = tts.synthesize_scenes(["One two three.", "Four five six."], tmp_path / "audio")
    assert [clip.path.name for clip in clips] == ["scene_00.wav", "scene_01.wav"]
    assert all(clip.duration > 0.2 for clip in clips)


def test_unknown_provider_rejected():
    tts = TextToSpeech(TTSConfig(provider="carrier-pigeon"), OpenAIConfig())
    with pytest.raises(TTSError, match="Unknown TTS_PROVIDER"):
        _ = tts.provider


def test_openai_provider_requires_key():
    tts = TextToSpeech(TTSConfig(provider="openai"), OpenAIConfig(api_key=None))
    with pytest.raises(TTSError, match="OPENAI_API_KEY"):
        _ = tts.provider


def test_falls_back_to_espeak_when_primary_provider_fails(tmp_path, monkeypatch):
    tts = TextToSpeech(TTSConfig(provider="gtts"), OpenAIConfig())
    monkeypatch.setattr(TextToSpeech, "_gtts_works", lambda self: True)

    def boom(self, text, out_path):
        raise RuntimeError("network down")

    monkeypatch.setattr(TextToSpeech, "_gtts", boom)
    clips = tts.synthesize_scenes(["Hello there."], tmp_path / "audio")
    assert clips[0].path.suffix == ".wav"
    assert clips[0].duration > 0.2
