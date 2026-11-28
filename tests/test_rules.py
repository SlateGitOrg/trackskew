import pandas as pd

from trackskew.dedupe import dedupe
from trackskew.events import frame_from_records
from trackskew.rules import check_rules
from trackskew.sessions import build_sessions
from trackskew.skew import apply_offsets, estimate_offsets

from helpers import make_event


def _run(plan, records):
    sessions = build_sessions(apply_offsets(frame_from_records(records), None))
    return check_rules(sessions, plan)


def _purchase(eid, order, ts):
    return make_event(eid, "d", "purchase", None, ts, {"order_id": order}, source="server")


def _checkout(eid, order, ts):
    return make_event(eid, "d", "checkout_completed", ts, ts, {"order_id": order})


def test_precedence_accepts_checkout_within_thirty_minutes_before_purchase(plan):
    result = _run(plan, [_checkout("c", "o1", 100.0), _purchase("p", "o1", 1900.0)])
    assert result.violations[result.violations["rule"] == "purchase_precedence"].empty


def test_precedence_rejects_late_early_foreign_and_unkeyed_purchases(plan):
    records = [
        _checkout("c1", "o1", 100.0),
        _purchase("p-late", "o1", 1900.1),  # 1800.1 s after its checkout
        _purchase("p-nocheckout", "o2", 50.0),
        _checkout("c3", "o3", 500.0),
        _purchase("p-before", "o3", 400.0),  # checkout recorded after the purchase
        make_event("p-nokey", "d", "purchase", None, 60.0, {}, source="server"),
    ]
    got = _run(plan, records).violations
    got = got[got["rule"] == "purchase_precedence"]
    assert sorted(got["subject"]) == ["p-before", "p-late", "p-nocheckout", "p-nokey"]


def test_uniqueness_flags_only_repeats_of_an_order(plan):
    records = [
        _purchase("p1", "o1", 10.0),
        _purchase("p2", "o1", 20.0),
        _purchase("p3", "o2", 30.0),
    ]
    got = _run(plan, records).violations
    assert got[got["rule"] == "purchase_unique"]["subject"].tolist() == ["p2"]


def test_first_event_rule_flags_sessions_not_starting_with_app_open(plan):
    records = [
        make_event("a", "d1", "app_open", 0.0, 0.0),
        make_event("b", "d1", "product_view", 5.0, 5.0),
        make_event("c", "d2", "product_view", 0.0, 0.0),
    ]
    result = _run(plan, records)
    bad = result.violations[result.violations["rule"] == "session_first_event"]
    assert bad["subject"].tolist() == ["d2#0"]
    totals = result.totals[result.totals["rule"] == "session_first_event"]
    assert totals["n"].sum() == 2


def _fast_device_precedence_violations(events, plan, truth, corrected):
    clean = dedupe(events).clean
    offsets = estimate_offsets(clean) if corrected else None
    sessions = build_sessions(apply_offsets(clean, offsets))
    result = check_rules(sessions, plan)
    fast = {d for d, o in truth["clock_offsets_s"].items() if o == 7200}
    device = sessions.drop_duplicates("event_id").set_index("event_id")["device_id"]
    bad = result.violations[result.violations["rule"] == "purchase_precedence"]
    return int(device.loc[bad["subject"]].isin(fast).sum()), result


def test_precedence_violations_on_fast_devices_vanish_after_correction(events, plan, truth):
    before, raw = _fast_device_precedence_violations(events, plan, truth, corrected=False)
    after, fixed = _fast_device_precedence_violations(events, plan, truth, corrected=True)
    assert before > 50
    assert after == 0
    assert fixed.violations.empty  # nothing else is wrong in the corrected stream
    assert len(raw.violations) >= before


def test_totals_count_what_each_rule_examined(analysis):
    totals = analysis.rules.totals.groupby("rule")["n"].sum()
    purchases = int((analysis.sessions["name"] == "purchase").sum())
    assert totals["purchase_precedence"] == purchases == totals["purchase_unique"]
    assert totals["session_first_event"] == analysis.sessions["session_id"].nunique()
    assert isinstance(analysis.rules.violations, pd.DataFrame)
