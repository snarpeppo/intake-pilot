"""Command-line entry point: ``intake``.

Commands:
    generate | ocr | extract | eval | demo-export | usage   (M0–M4)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from intake import __version__
from intake import paths
from intake.config import Settings

_PLANNED: dict[str, str] = {}

HELDOUT_DIR_DEFAULT = paths.REPO_ROOT.parent / "intake-pilot-heldout"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="intake",
        description="Document-intake pilot: OCR, validated LLM extraction, eval harness, demo export.",
    )
    parser.add_argument("--version", action="version", version=f"intake {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    generate = sub.add_parser("generate", help="Generate the deterministic synthetic dataset.")
    generate.add_argument("--seed", type=int, default=42)
    generate.add_argument("--split", choices=["dev", "heldout"], default="dev")
    generate.add_argument(
        "--lang", choices=["de", "en"], default="de", help="Document language of the dev dataset (default de)."
    )
    generate.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: repo root for dev, ../intake-pilot-heldout for heldout).",
    )

    ocr = sub.add_parser("ocr", help="Run OCR over a split (cached) and optionally measure CER.")
    ocr.add_argument("--split", choices=["eval", "tune", "heldout"], default="eval")
    ocr.add_argument("--measure", action="store_true", help="Compute CER vs reference_text (dev splits).")
    ocr.add_argument("--force", action="store_true", help="Ignore the OCR cache and recompute.")
    ocr.add_argument("--heldout-dir", type=Path, default=None, help="Held-out directory (for --split heldout).")
    ocr.add_argument("--lang", choices=["de", "en"], default="de", help="Dev dataset language (default de).")

    extract = sub.add_parser(
        "extract", help="Run the validated LLM extraction on one doc or a whole split."
    )
    extract.add_argument("--doc-id", default=None, help="Document id, e.g. eval-inv-001.")
    extract.add_argument("--split", choices=["eval", "tune", "all"], default=None)
    extract.add_argument("--no-cache", action="store_true", help="Bypass the LLM response cache.")
    extract.add_argument("--lang", choices=["de", "en"], default="de", help="Dev dataset language (default de).")

    ev = sub.add_parser(
        "eval", help="Evaluate the pipeline (and optional naive baseline) against a ground-truth JSONL."
    )
    ev.add_argument("--with-baseline", action="store_true", help="Also run the naive baseline.")
    ev.add_argument("--file", default=None, help="Ground-truth JSONL (default: evals/golden.dev.jsonl).")
    ev.add_argument("--offline", action="store_true", help="Recompute checks/metrics/gates from a saved report (no network).")
    ev.add_argument("--limit", type=int, default=None, help="First N documents only.")
    ev.add_argument("--no-cache", action="store_true", help="Bypass the LLM response cache.")
    ev.add_argument("--out", default=None, help="Report output path (default: evals/results/latest.json).")
    ev.add_argument("--report", default=None, help="Saved report for --offline (default: evals/results/latest*.json).")
    ev.add_argument("--lang", choices=["de", "en"], default="de", help="Dev dataset language (default de).")

    demo = sub.add_parser(
        "demo-export", help="Generate web/data/samples.json and sample images for the review UI."
    )
    demo.add_argument("--no-cache", action="store_true", help="Bypass the LLM response cache.")

    sub.add_parser("usage", help="Print OpenCode Go usage meters as JSON.")
    for name, milestone in _PLANNED.items():
        sub.add_parser(name, help=f"Planned for {milestone}.")
    return parser


def _cmd_generate(args: argparse.Namespace) -> int:
    from intake.generate.generator import generate_dev, generate_heldout

    if args.split == "dev":
        out_dir = (args.out or paths.REPO_ROOT).resolve()
        summary = generate_dev(args.seed, out_dir, lang=args.lang)
    else:
        if args.lang != "de":
            print("intake generate: --lang is supported for --split dev only", file=sys.stderr)
            return 2
        out_dir = (args.out or HELDOUT_DIR_DEFAULT).resolve()
        summary = generate_heldout(args.seed, out_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _cmd_ocr(args: argparse.Namespace) -> int:
    from intake.ocr.measure import cmd_ocr

    try:
        return cmd_ocr(
            args.split, measure=args.measure, force=args.force, heldout_dir=args.heldout_dir, lang=args.lang
        )
    except FileNotFoundError as exc:
        print(f"intake ocr: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"intake ocr: {exc}", file=sys.stderr)
        return 1


def _cmd_extract(args: argparse.Namespace) -> int:
    from intake.extract.run_cli import cmd_extract

    return cmd_extract(args.doc_id, args.split, no_cache=args.no_cache, lang=args.lang)


def _cmd_eval(args: argparse.Namespace) -> int:
    from evals.run import cmd_eval

    return cmd_eval(
        with_baseline=args.with_baseline,
        file=args.file,
        offline=args.offline,
        limit=args.limit,
        no_cache=args.no_cache,
        out=args.out,
        report=args.report,
        lang=args.lang,
    )


def _cmd_demo_export(args: argparse.Namespace) -> int:
    from intake.demo.export import cmd_demo_export

    try:
        return cmd_demo_export(no_cache=args.no_cache)
    except FileNotFoundError as exc:
        print(f"intake demo-export: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"intake demo-export: {exc}", file=sys.stderr)
        return 1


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
    if args.command == "generate":
        return _cmd_generate(args)
    if args.command == "ocr":
        return _cmd_ocr(args)
    if args.command == "extract":
        return _cmd_extract(args)
    if args.command == "eval":
        return _cmd_eval(args)
    if args.command == "demo-export":
        return _cmd_demo_export(args)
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
