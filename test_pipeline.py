from __future__ import annotations

import json
from dataclasses import replace

from reddit_reels.config import AppConfig
from reddit_reels.pipeline import ReelPipeline
from reddit_reels.utils import probe_streams


def _test_config(output_dir) -> AppConfig:
    config = AppConfig.load()
    return replace(
        config,
        tts=replace(config.tts, provider="espeak"),
        video=replace(
            config.video,
            width=360,
            height=640,
            fps=12,
            preset="ultrafast",
            target_seconds=8,
            words_per_chunk=3,
            scene_gap=0.1,
            tail_padding=0.3,
        ),
        output_dir=output_dir,
    )


def test_pipeline_end_to_end_offline(tmp_path):
    pipeline = ReelPipeline(_test_config(tmp_path))
    result = pipeline.run(offline=True, seed=1, upload=False)

    assert result.post.id
    assert result.script.scenes
    assert result.render.video_path.exists()
    assert result.render.video_path.stat().st_size > 10_000
    assert result.upload is not None and result.upload.uploaded is False

    work_dir = result.work_dir
    for name in ("post.json", "script.json", "caption.txt", "manifest.json", "video.mp4"):
        assert (work_dir / name).exists(), name
    assert list((work_dir / "audio").glob("scene_*"))

    streams = probe_streams(result.render.video_path)["streams"]
    assert any(s["codec_type"] == "video" for s in streams)
    assert any(s["codec_type"] == "audio" for s in streams)

    manifest = json.loads((work_dir / "manifest.json").read_text())
    assert manifest["offline"] is True
    assert manifest["upload"]["uploaded"] is False
    assert manifest["config"]["openai"]["enabled"] in (True, False)
    assert manifest["video"]["width"] == 360

    caption = (work_dir / "caption.txt").read_text()
    assert "#" in caption
