"""Command-line entry point. Thin: parse args, call the library, print."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .parser import DEFAULT_HUGE_THRESHOLD, RISK_FLAGS, DiffParseError, parse_diff
from .report import render_json, render_markdown, render_text

EXIT_OK = 0
EXIT_RISK = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diffglean",
        description=(
            "Read a unified diff (a file, or stdin from `git diff`) and "
            "print a plain-English review summary: files grouped by kind, "
            "biggest hunks, and the changes worth a second look."))
    parser.add_argument(
        "diff_file", nargs="?", default="-",
        help="diff file to read, or '-' / omitted for stdin")
    parser.add_argument("--version", action="version",
                        version=f"diffglean {__version__}")
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true",
                     help="machine-readable JSON output")
    fmt.add_argument("--markdown", action="store_true",
                     help="Markdown table, sized for a PR comment")
    parser.add_argument(
        "--top", type=int, default=5, metavar="N",
        help="how many of the biggest hunks to list (default 5, 0 hides them)")
    parser.add_argument(
        "--huge-threshold", type=int, default=DEFAULT_HUGE_THRESHOLD,
        metavar="LINES",
        help=f"lines changed in one file before it is flagged huge "
             f"(default {DEFAULT_HUGE_THRESHOLD})")
    parser.add_argument(
        "--fail-on", action="append", default=[], metavar="FLAG",
        help="exit 1 when this risk flag fires; repeat or comma-separate. "
             f"Flags: {', '.join(RISK_FLAGS)}, or 'any'")
    parser.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the summary to FILE instead of stdout")
    parser.add_argument(
        "--force", action="store_true",
        help="overwrite --output file if it already exists")
    return parser


def _read_input(name: str) -> str:
    if name == "-":
        if sys.stdin.isatty():
            raise DiffParseError(
                "nothing on stdin. Pipe a diff in "
                "(`git diff | diffglean`) or pass a diff file.")
        return sys.stdin.read()
    path = Path(name)
    if not path.is_file():
        raise DiffParseError(f"no such file: {name}")
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise DiffParseError(f"could not read {name}: {exc.strerror or exc}") from exc


def _write_output(path: Path, content: str, force: bool) -> None:
    if path.exists() and not force:
        raise DiffParseError(
            f"{path} already exists; pass --force to overwrite it")
    # Temp file in the same directory + rename, so a crash mid-write
    # cannot leave a half-written summary behind.
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent or "."),
                                    prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except OSError as exc:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise DiffParseError(
            f"could not write {path}: {exc.strerror or exc}") from exc


def _parse_fail_on(values: list[str]) -> set[str]:
    flags: set[str] = set()
    for value in values:
        for flag in value.split(","):
            flag = flag.strip()
            if not flag:
                continue
            if flag == "any":
                flags.update(RISK_FLAGS)
            elif flag in RISK_FLAGS:
                flags.add(flag)
            else:
                raise DiffParseError(
                    f"unknown --fail-on flag {flag!r}; "
                    f"choose from: {', '.join(RISK_FLAGS)}, any")
    return flags


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    try:
        if args.top < 0:
            raise DiffParseError("--top cannot be negative")
        if args.huge_threshold < 1:
            raise DiffParseError("--huge-threshold must be at least 1")
        fail_on = _parse_fail_on(args.fail_on)
        summary = parse_diff(_read_input(args.diff_file),
                             huge_threshold=args.huge_threshold)

        if args.json:
            output = render_json(summary, top=args.top)
        elif args.markdown:
            output = render_markdown(summary, top=args.top)
        else:
            output = render_text(summary, top=args.top)

        if args.output:
            _write_output(Path(args.output), output, force=args.force)
        else:
            sys.stdout.write(output)
    except DiffParseError as exc:
        print(f"diffglean: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:
        return EXIT_OK

    fired = {risk.flag for risk in summary.risks()} & fail_on
    if fired:
        print(f"diffglean: failing on risk flag(s): {', '.join(sorted(fired))}",
              file=sys.stderr)
        return EXIT_RISK
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
