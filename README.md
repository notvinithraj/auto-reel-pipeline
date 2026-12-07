# Reddit → Reels

Turns a trending Reddit post into a ~30-second vertical video and, if you want, publishes it to Instagram.

The pipeline:

```
Reddit (public JSON)  →  script (OpenAI)  →  voice (OpenAI TTS / gTTS / espeak)  →  video (moviepy + Pillow)  →  Instagram (instagrapi)
```

Every stage has a safe offline path, so the whole thing runs end to end without any credentials:

| Stage | Live | Offline |
| --- | --- | --- |
| Reddit | public JSON hot listing, filtered by score | `data/sample_posts.json` (`--offline`) |
| Script | OpenAI chat completion returning JSON | deterministic template script |
| Voice | OpenAI TTS (`gpt-4o-mini-tts`) | gTTS if the network allows it, otherwise `espeak-ng` |
| Video | always local | always local |
| Instagram | `instagrapi` upload | validation only (dry-run) |

## Requirements

- Python 3.10+
- `ffmpeg` / `ffprobe` on `PATH`
- `espeak-ng` (offline TTS fallback)
- A font (DejaVu Sans Bold is installed by `fonts-dejavu-core`)
- Optional: OpenAI API key, Instagram account

## Install

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg espeak-ng fonts-dejavu-core

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # runtime deps + pytest
# or: pip install -e .               # installs the `reddit-reels` command
```

## Configure

```bash
cp .env.example .env
```

`.env` is git-ignored. Fill in only what you need.

| Variable | Default | Purpose |
| --- | --- | --- |
| `REDDIT_USER_AGENT` | `reddit-reels/1.0 (by /u/unknown)` | Reddit blocks generic agents; include your username |
| `REDDIT_SUBREDDITS` | `popular` | Comma-separated list, e.g. `AskReddit,tifu` |
| `REDDIT_MIN_SCORE` | `500` | Minimum upvotes to consider a post |
| `REDDIT_TIMEOUT` | `15` | Per-request timeout in seconds |
| `OPENAI_API_KEY` | — | Enables AI scripts and OpenAI TTS |
| `OPENAI_MODEL` | `gpt-4o-mini` | Script model |
| `OPENAI_TTS_MODEL` / `OPENAI_TTS_VOICE` | `gpt-4o-mini-tts` / `alloy` | Voice model and voice |
| `TTS_PROVIDER` | `auto` | `auto`, `openai`, `gtts`, or `espeak` |
| `VIDEO_WIDTH` / `VIDEO_HEIGHT` | `1080` / `1920` | Must stay 9:16 for Reels |
| `VIDEO_TARGET_SECONDS` | `30` | Script word budget and pacing target |
| `VIDEO_HANDLE` | `@reddit.reels` | Watermark shown in the video |
| `IG_USERNAME` / `IG_PASSWORD` | — | Instagram account |
| `IG_DRY_RUN` | `true` | `true` blocks every upload |
| `IG_SESSION_FILE` | `.sessions/instagram.json` | Cached instagrapi session |
| `OUTPUT_DIR` | `output` | Where runs are written |

## Usage

```bash
# Check dependencies, fonts, ffmpeg, and configuration
python main.py doctor

# Build a video from the bundled sample posts (no credentials needed)
python main.py run --offline

# Build from a trending Reddit post
python main.py run --subreddits AskReddit,tifu --seed 7

# Build from one specific post
python main.py run --post-url "https://www.reddit.com/r/AskReddit/comments/..."

# Force a voice provider for one run
python main.py run --offline --tts-provider espeak

# Publish (requires IG_DRY_RUN=false and credentials)
IG_DRY_RUN=false python main.py run --upload
```

Reddit is read through its public JSON endpoints, so no API key or OAuth app is needed. `--offline` skips the network entirely.

`--upload` alone is not enough to publish: `IG_DRY_RUN=true` still forces a validated dry run. Both switches must allow it.

## Output

Each run writes a self-contained folder:

```
output/20261207-001007-<post-slug>/
├── post.json        # normalized Reddit post
├── script.json      # hook, scenes, caption, hashtags
├── audio/           # one TTS clip per scene
├── video.mp4        # 1080x1920, H.264 + AAC, faststart
├── video.m4a        # extracted audio track
├── caption.txt      # ready-to-post Instagram caption
└── manifest.json    # timings, config snapshot, upload result
```

Caption cards are timed to the real duration of each TTS clip, so the text stays in sync with the voice. The video length is whatever the narration plus scene gaps comes to — usually 28–32 s for the default target.

## How it works

| Module | Responsibility |
| --- | --- |
| `reddit_source.py` | public JSON client, filtering, offline fixture |
| `script_writer.py` | OpenAI JSON script with validation, template fallback |
| `tts.py` | OpenAI / gTTS / espeak-ng synthesis, duration probing |
| `video_renderer.py` | Pillow frame design, caption chunking, moviepy encoding |
| `instagram_uploader.py` | Reel validation, session reuse, `clip_upload` |
| `pipeline.py` | stage orchestration and artifact writing |
| `cli.py` | `run` and `doctor` commands |

## Tests

```bash
python -m pytest
```

The suite renders real video with real ffmpeg and real espeak audio; only the Instagram client is faked, because publishing is an external side effect.

## Troubleshooting

- **`ffprobe not found`** — install `ffmpeg`.
- **`No usable font found`** — install `fonts-dejavu-core` or set `VIDEO_FONT_PATH`.
- **Reddit 403 / 429** — public JSON endpoints block many cloud/datacenter IPs and generic user agents. Set a descriptive `REDDIT_USER_AGENT`, wait out 429s, or use `--offline`.
- **gTTS fails** — it needs outbound access to Google Translate. `auto` falls back to `espeak-ng`.
- **Instagram login challenge** — complete 2FA and set `IG_2FA_CODE`, or delete `.sessions/instagram.json` and retry from the same IP.
- **Video rejected by Instagram** — the uploader checks 3–90 s, 9:16, MP4, audio track, and the 100 MB limit before uploading.

## Please use responsibly

- Keep `IG_DRY_RUN=true` until you have reviewed a render.
- Reddit content belongs to its authors. Credit the source, and only republish text you have the right to use.
- Automating Instagram can violate its terms of service and may get accounts restricted. Use an account you can afford to lose, and respect rate limits.

.
