"""Sequence rules from the plan: precedence, uniqueness, first event in a session."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .plan import Plan, Rule

VIOLATION_COLUMNS = ["rule", "subject", "platform", "app_version"]
TOTAL_COLUMNS = ["rule", "platform", "app_version", "n"]


@dataclass(frozen=True)
class RuleResult:
    violations: pd.DataFrame  # rule, subject (event_id or session_id), platform, app_version
    totals: pd.DataFrame  # rule, platform, app_version, n (things the rule was checked on)


def _key_value(props: dict, key: str):
    value = props.get(key)
    return None if value is None else str(value)


def check_precedence(sessions: pd.DataFrame, rule: Rule) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Each ``rule.event`` needs a prior ``rule.requires`` event with the same ``rule.key`` value
    no more than ``within_seconds`` earlier, compared on corrected time."""
    gated = sessions[sessions["name"] == rule.event].copy()
    gated["k"] = [_key_value(p, rule.key) for p in gated["props"]]
    required = sessions[sessions["name"] == rule.requires].copy()
    required["k"] = [_key_value(p, rule.key) for p in required["props"]]
    required = required.dropna(subset=["k"])[["k", "ts"]].rename(columns={"ts": "req_ts"})
    joined = gated.dropna(subset=["k"]).merge(required, on="k", how="inner")
    lag = joined["ts"] - joined["req_ts"]
    satisfied = set(joined.loc[(lag >= 0) & (lag <= rule.within_seconds), "event_id"])
    bad = gated[~gated["event_id"].isin(satisfied)]
    return _violations(rule, bad, "event_id"), _totals(rule, gated)


def check_uniqueness(sessions: pd.DataFrame, rule: Rule) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``rule.event`` may occur once per ``rule.key`` value; later occurrences are violations."""
    subject = sessions[sessions["name"] == rule.event].copy()
    subject["k"] = [_key_value(p, rule.key) for p in subject["props"]]
    ordered = subject.sort_values(["ts", "event_id"], kind="stable")
    repeat = ordered["k"].notna() & ordered.duplicated("k", keep="first")
    return _violations(rule, ordered[repeat], "event_id"), _totals(rule, subject)


def check_first_event(sessions: pd.DataFrame, rule: Rule) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The first event of every session must be ``rule.event``."""
    firsts = sessions[sessions["position"] == 0]
    bad = firsts[firsts["name"] != rule.event]
    return _violations(rule, bad, "session_id"), _totals(rule, firsts)


def _violations(rule: Rule, rows: pd.DataFrame, subject_col: str) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "rule": rule.id,
            "subject": rows[subject_col].to_numpy(),
            "platform": rows["platform"].to_numpy(),
            "app_version": rows["app_version"].to_numpy(),
        }
    )
    return out[VIOLATION_COLUMNS]


def _totals(rule: Rule, rows: pd.DataFrame) -> pd.DataFrame:
    counts = rows.groupby(["platform", "app_version"]).size().rename("n").reset_index()
    counts.insert(0, "rule", rule.id)
    return counts[TOTAL_COLUMNS]


_CHECKS = {
    "precedence": check_precedence,
    "uniqueness": check_uniqueness,
    "first_event": check_first_event,
}


def check_rules(sessions: pd.DataFrame, plan: Plan) -> RuleResult:
    """Run every plan rule over events that already carry ``ts``, ``session_id``, ``position``."""
    violations, totals = [], []
    for rule in plan.rules:
        v, t = _CHECKS[rule.type](sessions, rule)
        violations.append(v)
        totals.append(t)
    if not violations:
        return RuleResult(
            pd.DataFrame(columns=VIOLATION_COLUMNS), pd.DataFrame(columns=TOTAL_COLUMNS)
        )
    return RuleResult(
        pd.concat(violations, ignore_index=True).sort_values(VIOLATION_COLUMNS, kind="stable"),
        pd.concat(totals, ignore_index=True),
    )
