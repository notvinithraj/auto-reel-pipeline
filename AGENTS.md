# AGENTS.md

Repository notes for future agent sessions.

## Layout
- `reddit_reels/` — package (config, models, reddit_source, script_writer, tts, video_renderer, instagram_uploader, pipeline, cli)
- `tests/` — pytest suite; renders real video and real espeak audio
- `data/sample_posts.json` — offline fixture used by `--offline`
- `output/`, `.sessions/`, `.env` — generated/local, git-ignored

## Commands
```bash
source .venv/bin/activate
python -m pytest                       # full suite (~30s, real ffmpeg renders)
python main.py doctor                  # dependency + config check
python main.py run --offline --seed 3  # end-to-end without credentials
```

## Conventions
- Python 3.10+ typing (`from __future__ import annotations`), dataclasses for data.
- moviepy is pinned to 1.x; its API uses `set_duration`/`set_audio`, not the 2.x `with_*` names.
- Audio timing is driven by real TTS clip durations (ffprobe), never estimated.
- Instagram publishing is double-gated: `--upload` and `IG_DRY_RUN=false`. Keep it that way.
- Secrets stay in `.env`; `AppConfig.public_summary()` must never expose them.
- `moviepy` closes clips after `write_videofile`, so the standalone audio track is extracted with ffmpeg.
