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


def test_edge_provider_synthesizes_with_configured_voice(tmp_path, monkeypatch):
    seen = {}

    def fake_edge(self, text, out_path):
        seen["voice"] = self.config.edge_voice
        out_path.write_bytes(b"fake-mp3")

    monkeypatch.setattr(TextToSpeech, "_edge", fake_edge)
    tts = TextToSpeech(TTSConfig(provider="edge", edge_voice="en-US-AriaNeural"), OpenAIConfig())
    assert tts.provider == "edge"
    out = tts.synthesize("Hello there.", tmp_path / "scene.mp3")
    assert out.read_bytes() == b"fake-mp3"
    assert seen["voice"] == "en-US-AriaNeural"


def test_auto_prefers_edge_over_gtts(monkeypatch):
    monkeypatch.setattr(TextToSpeech, "_edge_available", staticmethod(lambda: True))
    monkeypatch.setattr(TextToSpeech, "_gtts_works", lambda self: True)
    tts = TextToSpeech(TTSConfig(provider="auto"), OpenAIConfig())
    assert tts.provider == "edge"


def test_edge_failure_falls_back_to_gtts(tmp_path, monkeypatch):
    def boom(self, text, out_path):
        raise RuntimeError("edge unreachable")

    def fake_gtts(self, text, out_path):
        out_path.write_bytes(b"fake-mp3")

    monkeypatch.setattr(TextToSpeech, "_edge", boom)
    monkeypatch.setattr(TextToSpeech, "_gtts", fake_gtts)
    monkeypatch.setattr(TextToSpeech, "_gtts_works", lambda self: True)
    monkeypatch.setattr("reddit_reels.tts.media_duration", lambda path: 1.0)
    tts = TextToSpeech(TTSConfig(provider="edge"), OpenAIConfig())
    clips = tts.synthesize_scenes(["Hello there."], tmp_path / "audio")
    assert tts.provider == "gtts"
    assert clips[0].path.suffix == ".mp3"
