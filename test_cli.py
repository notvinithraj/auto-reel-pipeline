from __future__ import annotations

from reddit_reels.cli import build_parser, main


def test_parser_accepts_run_flags():
    args = build_parser().parse_args(["run", "--offline", "--seed", "3", "--upload"])
    assert args.command == "run"
    assert args.offline is True
    assert args.seed == 3
    assert args.upload is True


def test_doctor_exits_zero(capsys):
    assert main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "reddit-reels doctor" in output
    assert "ffmpeg" in output
