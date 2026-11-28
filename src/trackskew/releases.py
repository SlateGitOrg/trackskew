"""Release-level regression detection: violation rate per (check, platform, version) against the
previous version on the same platform, one-sided Fisher exact tests, Benjamini-Hochberg control."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from scipy.stats import fisher_exact

from .plan import Plan, Version
from .rules import RuleResult
from .stats import benjamini_hochberg
from .validate import (
    ENUM_VIOLATION,
    MISSING_REQUIRED,
    OUT_OF_RANGE,
    OUT_OF_VERSION,
    TYPE_MISMATCH,
    UNKNOWN_EVENT,
)

DOUBLE_FIRE = "double_fire"
ALPHA = 0.01
MIN_RISE = 0.01

CELL_COLUMNS = ["check", "platform", "app_version", "n", "k"]
TABLE_COLUMNS = [
    "check",
    "platform",
    "app_version",
    "prev_version",
    "prev_rate",
    "rate",
    "prev_n",
    "n",
    "p_value",
    "q_value",
    "flagged",
]


@dataclass(frozen=True)
class Check:
    """A countable defect: ``code`` on ``event`` (and ``prop``) is the numerator."""

    label: str
    event: str | None
    prop: str
    code: str


def enumerate_checks(plan: Plan) -> list[Check]:
    """Every defect the plan can express. Includes checks that never fire: the multiple-testing
    family is everything that was looked at, not only what turned up."""
    checks = [Check(f"*:{UNKNOWN_EVENT}", None, "", UNKNOWN_EVENT)]
    for name, spec in plan.events.items():
        checks.append(Check(f"{name}:{OUT_OF_VERSION}", name, "", OUT_OF_VERSION))
        checks.append(Check(f"{name}:{DOUBLE_FIRE}", name, "", DOUBLE_FIRE))
        for prop, p in spec.properties.items():
            if p.since is not None or p.until is not None:
                checks.append(Check(f"{name}.{prop}:{OUT_OF_VERSION}", name, prop, OUT_OF_VERSION))
            if p.required:
                checks.append(
                    Check(f"{name}.{prop}:{MISSING_REQUIRED}", name, prop, MISSING_REQUIRED)
                )
            checks.append(Check(f"{name}.{prop}:{TYPE_MISMATCH}", name, prop, TYPE_MISMATCH))
            if p.enum is not None:
                checks.append(Check(f"{name}.{prop}:{ENUM_VIOLATION}", name, prop, ENUM_VIOLATION))
            if p.min is not None or p.max is not None:
                checks.append(Check(f"{name}.{prop}:{OUT_OF_RANGE}", name, prop, OUT_OF_RANGE))
    return checks


def build_cells(
    events: pd.DataFrame, violations: pd.DataFrame, plan: Plan, rules: RuleResult
) -> pd.DataFrame:
    """Counts per (check, platform, app_version): ``n`` things examined, ``k`` that failed.

    ``events`` has had exact retries removed and carries a ``double_fire`` flag; ``violations``
    is the output of ``validate_events`` on those events.
    """
    base = events[["event_id", "name", "platform", "app_version"]]
    doubles = events.loc[events["double_fire"], ["event_id"]].assign(code=DOUBLE_FIRE, prop="")
    found = pd.concat([violations[["event_id", "code", "prop"]], doubles], ignore_index=True)
    found = found.merge(base, on="event_id", how="inner")
    k_by = found.groupby(["name", "prop", "code", "platform", "app_version"]).size().to_dict()
    k_unknown = (
        found[found["code"] == UNKNOWN_EVENT].groupby(["platform", "app_version"]).size().to_dict()
    )
    n_event = base.groupby(["name", "platform", "app_version"]).size().to_dict()
    n_all = base.groupby(["platform", "app_version"]).size().to_dict()

    rows: list[tuple[str, str, str, int, int]] = []
    for check in enumerate_checks(plan):
        if check.event is None:
            for (platform, version), n in n_all.items():
                rows.append(
                    (check.label, platform, version, n, k_unknown.get((platform, version), 0))
                )
            continue
        for (name, platform, version), n in n_event.items():
            if name != check.event:
                continue
            k = k_by.get((name, check.prop, check.code, platform, version), 0)
            rows.append((check.label, platform, version, n, k))

    k_rule = (
        rules.violations.groupby(["rule", "platform", "app_version"]).size().to_dict()
        if len(rules.violations)
        else {}
    )
    for rule, platform, version, n in rules.totals.itertuples(index=False):
        rows.append((rule, platform, version, int(n), k_rule.get((rule, platform, version), 0)))
    return pd.DataFrame(rows, columns=CELL_COLUMNS)


def _version_order(events: pd.DataFrame) -> dict[str, list[str]]:
    """Versions seen per platform, oldest first by numeric comparison."""
    out: dict[str, list[str]] = {}
    for platform, versions in events.groupby("platform")["app_version"]:
        out[platform] = sorted(set(versions), key=Version.parse)
    return out


def compare_releases(
    cells: pd.DataFrame,
    version_order: dict[str, list[str]],
    alpha: float = ALPHA,
    min_rise: float = MIN_RISE,
) -> pd.DataFrame:
    """Compare every cell with the same check on the previous version of the same platform.

    One-sided Fisher exact test (is the rate higher?), Benjamini-Hochberg across every tested
    cell. A cell is flagged when q < ``alpha`` and the rate rose by at least ``min_rise``.
    Cells where either side has nothing to examine are not tested.
    """
    lookup = {(r.check, r.platform, r.app_version): (r.n, r.k) for r in cells.itertuples()}
    rows = []
    for r in cells.itertuples():
        versions = version_order.get(r.platform, [])
        pos = versions.index(r.app_version)
        if pos == 0:
            continue
        prev_version = versions[pos - 1]
        prev = lookup.get((r.check, r.platform, prev_version))
        if prev is None or prev[0] == 0 or r.n == 0:
            continue
        prev_n, prev_k = prev
        if r.k == 0:
            p_value = 1.0
        else:
            table = [[r.k, r.n - r.k], [prev_k, prev_n - prev_k]]
            p_value = float(fisher_exact(table, alternative="greater")[1])
        rows.append(
            (
                r.check,
                r.platform,
                r.app_version,
                prev_version,
                prev_k / prev_n,
                r.k / r.n,
                prev_n,
                r.n,
                p_value,
            )
        )
    table_df = pd.DataFrame(
        rows,
        columns=TABLE_COLUMNS[:9],
    )
    table_df["q_value"] = benjamini_hochberg(table_df["p_value"].to_numpy())
    table_df["flagged"] = (table_df["q_value"] < alpha) & (
        (table_df["rate"] - table_df["prev_rate"]) >= min_rise - 1e-12
    )
    table_df["_v"] = [Version.parse(v) for v in table_df["app_version"]]
    table_df = table_df.sort_values(["platform", "_v", "check"], kind="stable")
    return table_df.drop(columns="_v")[TABLE_COLUMNS].reset_index(drop=True)


def regressions(table: pd.DataFrame) -> pd.DataFrame:
    return table[table["flagged"]].reset_index(drop=True)


def analyze_releases(
    events: pd.DataFrame,
    violations: pd.DataFrame,
    plan: Plan,
    rules: RuleResult,
    alpha: float = ALPHA,
    min_rise: float = MIN_RISE,
) -> pd.DataFrame:
    cells = build_cells(events, violations, plan, rules)
    return compare_releases(cells, _version_order(events), alpha, min_rise)
