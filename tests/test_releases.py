import numpy as np
import pandas as pd
import pytest
from scipy.stats import fisher_exact

from trackskew.releases import _version_order, build_cells, compare_releases, regressions
from trackskew.stats import benjamini_hochberg, bh_reject

P10 = [0.01, 0.04, 0.031, 0.005, 0.5, 0.02, 0.9, 0.0001, 0.25, 0.012]


def test_bh_matches_hand_computed_q_values():
    # sorted p: .0001 .005 .01 .012 .02 .031 .04 .25 .5 .9 -> q = min over j>=i of p_j * 10 / j
    expected = [0.03, 0.4 / 7, 0.31 / 6, 0.025, 5 / 9, 0.04, 0.9, 0.001, 0.3125, 0.03]
    np.testing.assert_allclose(benjamini_hochberg(P10), expected, rtol=1e-12)


def test_bh_rejects_exactly_the_hand_computed_set():
    # alpha 0.05: i/m * alpha = .005 .01 .015 .02 .025 .03 ...; largest i with p_(i) below is 5
    rejected = {i for i, flag in enumerate(bh_reject(P10, 0.05)) if flag}
    assert rejected == {0, 3, 5, 7, 9}
    assert {P10[i] for i in rejected} == {0.01, 0.005, 0.02, 0.0001, 0.012}


def test_bh_is_monotone_clipped_and_handles_empty_and_ties():
    assert benjamini_hochberg([]).size == 0
    q = benjamini_hochberg([0.5, 0.5, 0.5])
    assert (q == 0.5).all()
    assert benjamini_hochberg([0.9, 0.99]).max() <= 1.0


def _cells(rows):
    return pd.DataFrame(rows, columns=["check", "platform", "app_version", "n", "k"])


ORDER = {"android": ["5.9.3", "5.10.0"]}


def test_previous_version_is_ordered_numerically():
    ev = pd.DataFrame({"platform": ["android"] * 3, "app_version": ["5.10.0", "5.9.3", "5.10.0"]})
    assert _version_order(ev) == ORDER


def test_compare_flags_a_large_rise_and_reports_rates_and_fisher_p():
    cells = _cells([("x:m", "android", "5.9.3", 1000, 2), ("x:m", "android", "5.10.0", 1000, 80)])
    out = compare_releases(cells, ORDER)
    row = out.iloc[0]
    assert (row["prev_version"], row["prev_rate"], row["rate"]) == ("5.9.3", 0.002, 0.08)
    expected_p = fisher_exact([[80, 920], [2, 998]], alternative="greater")[1]
    assert row["p_value"] == pytest.approx(expected_p)
    assert bool(row["flagged"])


def test_compare_requires_both_significance_and_a_one_point_rise():
    tiny_rise = _cells(
        [("x:m", "android", "5.9.3", 200000, 0), ("x:m", "android", "5.10.0", 200000, 1000)]
    )
    assert not compare_releases(tiny_rise, ORDER)["flagged"].iloc[0]  # q ~ 0 but only 0.5 points
    noisy = _cells([("x:m", "android", "5.9.3", 100, 1), ("x:m", "android", "5.10.0", 100, 4)])
    assert not compare_releases(noisy, ORDER)["flagged"].iloc[0]  # 3 points but not significant


def test_a_falling_rate_is_never_flagged():
    cells = _cells([("x:m", "android", "5.9.3", 1000, 300), ("x:m", "android", "5.10.0", 1000, 0)])
    out = compare_releases(cells, ORDER)
    assert not out["flagged"].any() and out["p_value"].iloc[0] == 1.0


def test_cells_without_a_comparable_previous_version_are_skipped():
    cells = _cells(
        [
            ("a:m", "android", "5.9.3", 100, 1),
            ("a:m", "android", "5.10.0", 0, 0),  # nothing examined
            ("b:m", "android", "5.10.0", 100, 50),  # no cell for the previous version
        ]
    )
    assert compare_releases(cells, ORDER).empty


def test_bh_is_applied_across_all_tested_cells():
    rows = [("x:m", "android", "5.9.3", 1000, 0), ("x:m", "android", "5.10.0", 1000, 15)]
    for i in range(200):
        rows += [(f"n{i}:m", "android", "5.9.3", 100, 1), (f"n{i}:m", "android", "5.10.0", 100, 1)]
    out = compare_releases(_cells(rows), ORDER)
    solo = compare_releases(_cells(rows[:2]), ORDER)
    target = out[out["check"] == "x:m"].iloc[0]
    assert target["q_value"] > solo["q_value"].iloc[0]  # the family size is paid for


def test_planted_regressions_are_flagged_and_nothing_else(analysis):
    flagged = regressions(analysis.releases)
    got = set(zip(flagged["check"], flagged["platform"], flagged["app_version"], strict=True))
    assert got == {
        ("checkout_started.currency:missing_required", "android", "5.3.0"),
        ("add_to_cart:double_fire", "ios", "5.3.1"),
        ("promo_banner_tap:out_of_version", "android", "5.3.0"),
        ("promo_banner_tap:out_of_version", "ios", "5.3.0"),
    }


def test_background_noise_alone_flags_nothing(analysis):
    table = analysis.releases
    assert len(table) > 300  # a real multiple-comparison family
    noise_only = table[
        table["check"].str.endswith(":missing_required")
        & ~table["check"].eq("checkout_started.currency:missing_required")
    ]
    assert len(noise_only) > 50
    assert not noise_only["flagged"].any()
    assert noise_only["rate"].max() < 0.02


def test_regression_cells_are_the_cells_that_were_planted(analysis):
    table = analysis.releases.set_index(["check", "platform", "app_version"])
    cur = table.loc[("checkout_started.currency:missing_required", "android", "5.3.0")]
    assert cur["rate"] == 1.0 and cur["prev_version"] == "5.2.1"
    ios = table.loc[("add_to_cart:double_fire", "ios", "5.3.1")]
    assert ios["prev_rate"] == 0.0 and 0.26 < ios["rate"] < 0.32  # 0.4 / 1.4 of delivered events


def test_release_table_is_sorted_by_platform_version_check(analysis):
    t = analysis.releases
    keys = list(
        zip(
            t["platform"],
            t["app_version"].map(lambda v: tuple(int(x) for x in v.split("."))),
            t["check"],
            strict=True,
        )
    )
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)


def test_cells_cover_sequence_rules_and_unknown_events(analysis, events, plan):
    cells = build_cells(analysis.dedupe.events, analysis.violations, plan, analysis.rules)
    names = set(cells["check"])
    assert {
        "purchase_precedence",
        "purchase_unique",
        "session_first_event",
        "*:unknown_event",
    } <= names
    assert cells.loc[cells["check"] == "*:unknown_event", "k"].sum() == 0


def test_underflowed_q_value_prints_as_a_bound():
    from trackskew.report import format_q

    assert format_q(0.0) == "<1e-300"
    assert format_q(8.47e-146) == "8.47e-146"
