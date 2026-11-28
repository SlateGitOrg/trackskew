"""The full QA pipeline in one call."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .dedupe import DedupeResult, dedupe
from .funnel import funnel_counts
from .plan import Plan
from .releases import analyze_releases
from .rules import RuleResult, check_rules
from .sessions import build_sessions
from .skew import apply_offsets, estimate_offsets
from .validate import validate_events


@dataclass(frozen=True)
class Analysis:
    dedupe: DedupeResult
    violations: pd.DataFrame
    offsets: pd.DataFrame
    sessions: pd.DataFrame  # corrected time
    rules: RuleResult
    releases: pd.DataFrame


def analyze(events: pd.DataFrame, plan: Plan) -> Analysis:
    dd = dedupe(events)
    violations = validate_events(dd.events, plan)
    clean = dd.clean
    offsets = estimate_offsets(clean)
    sessions = build_sessions(apply_offsets(clean, offsets))
    rules = check_rules(sessions, plan)
    releases = analyze_releases(dd.events, violations, plan, rules)
    return Analysis(dd, violations, offsets, sessions, rules, releases)


def funnel(events: pd.DataFrame, plan: Plan, corrected: bool = True) -> pd.DataFrame:
    """Funnel on corrected or raw time, after retries and double-fires are removed."""
    clean = dedupe(events).clean
    offsets = estimate_offsets(clean) if corrected else None
    sessions = build_sessions(apply_offsets(clean, offsets))
    return funnel_counts(sessions, plan.funnel)
