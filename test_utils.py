from __future__ import annotations

from reddit_reels.utils import media_duration, slugify, word_count


def test_slugify():
    assert slugify("Hello, World! 2024") == "hello-world-2024"
    assert slugify("???") == "post"
    assert len(slugify("a" * 100)) <= 40


def test_word_count():
    assert word_count("one two  three") == 3
    assert word_count("") == 0


def test_media_duration(tmp_path):
    import subprocess

    wav = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1.5", str(wav)],
        check=True,
    )
    assert abs(media_duration(wav) - 1.5) < 0.1
