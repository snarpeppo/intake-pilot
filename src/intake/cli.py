"""Command-line entry point: ``intake``.

Planned commands (see docs/SPEC.md):
    generate | ocr | extract | eval | demo-export | usage

At M0 only ``usage`` and ``--version`` are functional; the remaining commands
are registered as placeholders so the CLI surface is visible.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from intake import __version__
from intake.config import Settings

_PLANNED = {
    "generate": "M1",
    "ocr": "M1",
    "extract": "M2",
    "eval": "M3",
    "demo-export": "M4",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="intake",
        description="Document-intake pilot: OCR, validated LLM extraction, eval harness, demo export.",
    )
    parser.add_argument("--version", action="version", version=f"intake {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("usage", help="Print OpenCode Go usage meters as JSON.")
    for name, milestone in _PLANNED.items():
        sub.add_parser(name, help=f"Planned for {milestone}.")
    return parser


def _cmd_usage() -> int:
    from intake.llm.client import LLMError, OpenCodeGoClient

    settings = Settings()
    client = OpenCodeGoClient(
        api_key=settings.api_key,
        chat_url=settings.intake_chat_url,
        usage_url=settings.intake_usage_url,
        timeout_s=settings.intake_request_timeout_s,
    )
    try:
        with client:
            meters = client.usage()
    except LLMError as exc:
        print(f"intake usage: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(meters, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.command:
        parser.print_help()
        return 2
    if args.command == "usage":
        return _cmd_usage()
    milestone = _PLANNED.get(args.command, "a later milestone")
    print(
        f"intake {args.command}: not implemented in this milestone (planned: {milestone})",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
