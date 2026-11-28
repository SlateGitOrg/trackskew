"""End-to-end demo on the seeded synthetic stream: skew, release regressions, funnel.

Run from the repository root:  python scripts/demo.py
"""

from __future__ import annotations

import json
from pathlib import Path

from trackskew.dedupe import dedupe
from trackskew.events import read_events
from trackskew.generate import write_dataset
from trackskew.pipeline import analyze, funnel
from trackskew.plan import load_plan
from trackskew.releases import regressions
from trackskew.report import funnel_table, releases_table, skew_summary
from trackskew.rules import check_rules
from trackskew.sessions import build_sessions
from trackskew.skew import apply_offsets

OUT = Path(".tmp/demo")


def main() -> None:
    paths = write_dataset(OUT, seed=13)
    events = read_events(paths["events"])
    plan = load_plan(paths["plan"])
    truth = json.loads(paths["truth"].read_text())
    print(f"synthetic stream: {len(events)} events, seed {truth['seed']}")

    result = analyze(events, plan)
    dd = result.dedupe
    print(f"exact retries dropped: {dd.retries_dropped}")
    print(f"double-fires flagged: {len(dd.double_fire_ids)}")
    print(f"schema violations: {len(result.violations)}")

    print("\n== Clock skew ==")
    print(skew_summary(result.offsets))
    est = result.offsets.set_index("device_id")["offset_s"]
    errors = [abs(est[d] - o) for d, o in truth["clock_offsets_s"].items()]
    print(f"\nlargest error against the {len(errors)} planted offsets: {max(errors):.2f}s")

    print("\n== Release regressions (one-sided Fisher, BH, q < 0.01, rise >= 1 point) ==")
    table = result.releases
    print(f"cells tested: {len(table)}\n")
    print(releases_table(regressions(table)))

    print("\n== Funnel, sessions reaching each step ==")
    print(funnel_table(funnel(events, plan, corrected=False), funnel(events, plan, corrected=True)))
    print(f"\nsessions rebuilt: {result.sessions['session_id'].nunique()}")
    print(f"precedence violations after correction: {len(result.rules.violations)}")
    raw = raw_precedence_violations(events, plan)
    print(f"precedence violations before correction: {raw}")


def raw_precedence_violations(events, plan) -> int:
    sessions = build_sessions(apply_offsets(dedupe(events).clean, None))
    violations = check_rules(sessions, plan).violations
    return int((violations["rule"] == "purchase_precedence").sum())


if __name__ == "__main__":
    main()
