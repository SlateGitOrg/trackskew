"""Command line interface."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .dedupe import dedupe
from .events import read_events
from .generate import write_dataset
from .pipeline import analyze, funnel
from .plan import load_default_plan, load_plan
from .report import format_table, funnel_table, releases_table, skew_summary
from .skew import estimate_offsets


def _load(args: argparse.Namespace):
    try:
        plan = load_plan(args.plan) if args.plan else load_default_plan()
        return read_events(args.events), plan
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"error: {exc}") from exc


def cmd_generate(args: argparse.Namespace) -> int:
    paths = write_dataset(args.out, seed=args.seed, n_devices=args.devices, days=args.days)
    for label, path in paths.items():
        print(f"{label}: {path}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    events, plan = _load(args)
    result = analyze(events, plan)
    dd = result.dedupe
    print(f"events read: {len(events)}")
    print(f"exact retries dropped: {dd.retries_dropped}")
    print(f"double-fires flagged: {len(dd.double_fire_ids)}")
    print(f"events validated: {len(dd.events)}")
    print(f"violations: {len(result.violations)}")
    if len(result.violations):
        merged = result.violations.merge(dd.events[["event_id", "name"]], on="event_id")
        grouped = merged.groupby(["name", "prop", "code"]).size().reset_index(name="count")
        rows = [
            [r.name, r.prop or "-", r.code, str(r.count)]
            for r in grouped.sort_values(["name", "prop", "code"], kind="stable").itertuples()
        ]
        print()
        print(format_table(rows, ["event", "property", "code", "count"], "lllr"))
    return 0


def cmd_skew(args: argparse.Namespace) -> int:
    events, _ = _load(args)
    offsets = estimate_offsets(dedupe(events).clean)
    print(skew_summary(offsets))
    return 0


def cmd_releases(args: argparse.Namespace) -> int:
    events, plan = _load(args)
    table = analyze(events, plan).releases
    shown = table if args.all else table[table["flagged"]]
    print(f"cells tested: {len(table)}  flagged: {int(table['flagged'].sum())}")
    if len(shown):
        print()
        print(releases_table(shown))
    return 0


def cmd_funnel(args: argparse.Namespace) -> int:
    events, plan = _load(args)
    print(f"funnel on {'raw' if args.raw else 'corrected'} time (sessions reaching each step)")
    print()
    print(funnel_table(funnel(events, plan, corrected=not args.raw)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trackskew", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="write a synthetic event stream and its ground truth")
    gen.add_argument("--seed", type=int, default=13)
    gen.add_argument("--out", type=Path, default=Path(".tmp"))
    gen.add_argument("--devices", type=int, default=3000)
    gen.add_argument("--days", type=int, default=30)
    gen.set_defaults(func=cmd_generate)

    def with_events(name: str, help_text: str, plan_required: bool = True):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("events", type=Path, help="events JSONL file")
        p.add_argument("--plan", type=Path, required=plan_required, help="tracking plan YAML")
        return p

    p = with_events("validate", "validate events against the plan")
    p.set_defaults(func=cmd_validate)
    p = with_events("skew", "estimate per-device clock offsets", plan_required=False)
    p.set_defaults(func=cmd_skew)
    p = with_events("releases", "flag per-release regressions")
    p.add_argument("--all", action="store_true", help="show every tested cell, not only flagged")
    p.set_defaults(func=cmd_releases)
    p = with_events("funnel", "session funnel on raw or corrected time")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--raw", action="store_true", help="use client clocks as reported")
    group.add_argument("--corrected", action="store_true", help="correct skewed clocks (default)")
    p.set_defaults(func=cmd_funnel)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
