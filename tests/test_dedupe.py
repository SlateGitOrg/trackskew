from trackskew.dedupe import dedupe
from trackskew.events import frame_from_records
from trackskew.sessions import build_sessions
from trackskew.skew import apply_offsets, estimate_offsets

from helpers import make_event


def _frame(*records):
    return frame_from_records(records)


def test_exact_retry_is_dropped_and_first_delivery_kept():
    ev = _frame(
        make_event("a", "d1", "app_open", 10.0, 11.0, {"launch_type": "cold"}),
        make_event("a", "d1", "app_open", 10.0, 25.0, {"launch_type": "cold"}),
        make_event("b", "d1", "product_view", 20.0, 21.0, {"product_id": "p"}),
    )
    result = dedupe(ev)
    assert result.retries_dropped == 1
    assert sorted(result.events["event_id"]) == ["a", "b"]
    assert result.events.set_index("event_id").loc["a", "server_ts"] == 11.0


def test_double_fire_flags_second_event_within_one_second_only():
    props = {"product_id": "p", "price": 1.0, "quantity": 1}
    ev = _frame(
        make_event("a", "d1", "add_to_cart", 100.0, 101.0, props),
        make_event("b", "d1", "add_to_cart", 100.2, 101.2, props),  # 0.2 s later: double-fire
        make_event("c", "d1", "add_to_cart", 105.0, 106.0, props),  # 4.8 s later: a new tap
        make_event("d", "d2", "add_to_cart", 100.1, 101.0, props),  # other device: not a repeat
        make_event(
            "e", "d1", "add_to_cart", 105.3, 106.3, {**props, "quantity": 2}
        ),  # different props
    )
    assert dedupe(ev).double_fire_ids == {"b"}


def test_double_fire_uses_device_clock_so_skew_does_not_matter():
    props = {"product_id": "p"}
    ev = _frame(
        make_event("a", "d1", "add_to_cart", 7300.0, 100.0, props),
        make_event("b", "d1", "add_to_cart", 7300.4, 100.5, props),
    )
    assert dedupe(ev).double_fire_ids == {"b"}


def test_planted_double_fires_recovered_with_high_recall_and_no_false_alarms(events, truth):
    flagged = dedupe(events).double_fire_ids
    planted = set(truth["double_fire_event_ids"])
    assert len(planted) > 500
    assert len(flagged & planted) / len(planted) >= 0.98
    assert flagged <= planted  # nothing else is flagged


def test_no_double_fires_flagged_on_52x(events):
    dd = dedupe(events).events
    flagged = dd[dd["double_fire"]]
    assert not flagged["app_version"].str.startswith("5.2").any()
    assert set(flagged["platform"]) == {"ios"} and set(flagged["app_version"]) == {"5.3.1"}


def test_retries_in_dataset_are_all_removed(events, truth):
    dd = dedupe(events)
    assert dd.retries_dropped == truth["n_exact_retries"]
    assert dd.events["event_id"].is_unique


def test_add_to_cart_per_session_on_ios_531_inflated_before_dedupe_and_restored_after(events):
    dd = dedupe(events)

    def per_session(frame):
        sessions = build_sessions(apply_offsets(frame, estimate_offsets(frame)))
        firsts = sessions[sessions["position"] == 0].set_index("session_id")
        carts = sessions[sessions["name"] == "add_to_cart"].groupby("session_id").size()
        firsts["carts"] = carts.reindex(firsts.index).fillna(0)
        ios = firsts[firsts["platform"] == "ios"]
        return ios.groupby("app_version")["carts"].mean()

    before, after = per_session(dd.events), per_session(dd.clean)
    assert before["5.3.1"] >= 1.3 * before["5.3.0"]
    assert abs(after["5.3.1"] / after["5.3.0"] - 1) <= 0.05


def test_pipeline_double_fire_counts_match_dedupe(analysis):
    assert len(analysis.dedupe.double_fire_ids) == len(analysis.dedupe.events) - len(
        analysis.dedupe.clean
    )
