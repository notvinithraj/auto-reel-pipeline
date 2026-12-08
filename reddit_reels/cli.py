"""Command-line interface: ``run`` and ``doctor``."""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from importlib import metadata
from pathlib import Path

from . import __version__
from .config import AppConfig, ConfigError
from .custom_script import CustomScriptError
from .instagram_uploader import InstagramError
from .pipeline import PipelineError, ReelPipeline
from .reddit_source import RedditError
from .script_writer import ScriptError
from .tts import PROVIDERS, TTSError
from .utils import MediaError, which
from .video_renderer import RenderError, find_font

log = logging.getLogger("reddit_reels")

PACKAGES = ("openai", "moviepy", "instagrapi", "gTTS", "Pillow", "python-dotenv")
BINARIES = ("ffmpeg", "ffprobe", "espeak-ng")


def _common_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--env-file", default=None, help="Path to .env (default: ./.env)")
    parser.add_argument(
        "--log-level",
        default=None,
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Logging verbosity",
    )
    return parser


def build_parser() -> argparse.ArgumentParser:
    common = _common_parser()
    parser = argparse.ArgumentParser(
        prog="reddit-reels",
        description="Turn a trending Reddit post into a 9:16 video with narration, then optionally post it to Instagram.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", parents=[common], help="Build a video (and optionally upload it)")
    run.add_argument("--offline", action="store_true", help="Use bundled sample posts instead of Reddit")
    run.add_argument("--subreddits", default=None, help="Comma-separated subreddits, e.g. AskReddit,tifu")
    run.add_argument("--post-url", default=None, help="Build from a specific Reddit post URL")
    run.add_argument("--seed", type=int, default=None, help="Deterministic post selection")
    run.add_argument("--script", default=None, help="Path to a hand-written script JSON (skips Reddit)")
    run.add_argument("--out", default=None, help="Output directory for this run")
    run.add_argument(
        "--tts-provider",
        default=None,
        choices=PROVIDERS,
        help="Override TTS_PROVIDER for this run",
    )
    run.add_argument(
        "--upload",
        action="store_true",
        help="Publish to Instagram (still respects IG_DRY_RUN=true)",
    )

    sub.add_parser("doctor", parents=[common], help="Check dependencies and configuration")
    return parser


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def _config(args: argparse.Namespace) -> AppConfig:
    config = AppConfig.load(args.env_file)
    if args.log_level:
        config = replace(config, log_level=args.log_level)
    _setup_logging(config.log_level)
    return config


def cmd_run(args: argparse.Namespace) -> int:
    config = _config(args)
    if args.tts_provider:
        config = replace(config, tts=replace(config.tts, provider=args.tts_provider))
    subreddits = None
    if args.subreddits:
        subreddits = tuple(s.strip().removeprefix("r/") for s in args.subreddits.split(",") if s.strip())

    pipeline = ReelPipeline(config)
    result = pipeline.run(
        offline=args.offline,
        subreddits=subreddits,
        post_url=args.post_url,
        seed=args.seed,
        upload=args.upload,
        out_dir=Path(args.out).expanduser() if args.out else None,
        script_path=Path(args.script).expanduser() if args.script else None,
    )

    print()
    print(f"Video     : {result.render.video_path}")
    print(f"Duration  : {result.render.duration:.1f}s at {result.render.width}x{result.render.height}")
    print(f"Audio     : {result.render.audio_path}")
    print(f"Caption   : {result.work_dir / 'caption.txt'}")
    print(f"Manifest  : {result.work_dir / 'manifest.json'}")
    if result.upload and result.upload.uploaded:
        print(f"Instagram : {result.upload.permalink or result.upload.media_id}")
    elif result.upload:
        print(f"Instagram : skipped ({result.upload.reason})")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    config = _config(args)
    failures = 0

    def line(status: str, label: str, detail: str = "") -> None:
        nonlocal failures
        if status == "fail":
            failures += 1
        mark = {"ok": "✓", "warn": "!", "fail": "✗"}[status]
        print(f"  [{mark}] {label}" + (f" — {detail}" if detail else ""))

    print("reddit-reels doctor")
    print(f"  python {sys.version.split()[0]} ({sys.executable})")
    print("\nPython packages")
    for package in PACKAGES:
        try:
            line("ok", package, metadata.version(package))
        except metadata.PackageNotFoundError:
            line("fail", package, "not installed")

    print("\nSystem tools")
    for binary in BINARIES:
        path = which(binary)
        line("ok" if path else "fail", binary, path or "not found")
    try:
        font = find_font(config.video.font_path)
        line("ok", "font", str(font))
    except RenderError as exc:
        line("fail", "font", str(exc))

    print("\nConfiguration")
    user_agent = config.reddit.user_agent
    if "unknown" in user_agent:
        line("warn", "Reddit source", "public JSON · set REDDIT_USER_AGENT with your username")
    else:
        line("ok", "Reddit source", f"public JSON · UA: {user_agent}")
    line("ok" if config.openai.enabled else "warn", "OpenAI",
         config.openai.model if config.openai.enabled else "no OPENAI_API_KEY (template scripts)")
    line("ok", "TTS provider", config.tts.provider)
    line("ok" if config.instagram.has_credentials else "warn", "Instagram account",
         config.instagram.username or "missing (dry-run only)")
    line("ok" if config.instagram.dry_run else "warn", "Instagram dry-run",
         "true (nothing will be posted)" if config.instagram.dry_run else "false (uploads enabled)")

    print("\nOutput")
    try:
        config.output_dir.mkdir(parents=True, exist_ok=True)
        probe = config.output_dir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        line("ok", "output dir", str(config.output_dir))
    except OSError as exc:
        line("fail", "output dir", str(exc))

    print("\nResult:", "ready" if failures == 0 else f"{failures} blocking issue(s)")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run":
            return cmd_run(args)
        return cmd_doctor(args)
    except (ConfigError, RedditError, ScriptError, CustomScriptError, TTSError, RenderError, InstagramError, PipelineError, MediaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
