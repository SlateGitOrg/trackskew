from trackskew.events import frame_from_records
from trackskew.funnel import funnel_counts
from trackskew.sessions import build_sessions, summarize_sessions
from trackskew.skew import apply_offsets

from helpers import make_event


def _sessions(records):
    return build_sessions(apply_offsets(frame_from_records(records), None))


def test_inactivity_gap_of_exactly_thirty_minutes_stays_in_the_session():
    s = _sessions(
        [
            make_event("a", "d", "app_open", 0.0, 0.0),
            make_event("b", "d", "product_view", 1800.0, 1800.0),
            make_event("c", "d", "product_view", 3600.5, 3600.5),
        ]
    )
    assert s["session_id"].tolist() == ["d#0", "d#0", "d#1"]
    assert s["position"].tolist() == [0, 1, 0]


def test_sessions_are_per_device():
    s = _sessions(
        [
            make_event("a", "d1", "app_open", 0.0, 0.0),
            make_event("b", "d2", "app_open", 1.0, 1.0),
        ]
    )
    assert sorted(s["session_id"]) == ["d1#0", "d2#0"]


def test_server_events_interleave_by_server_time():
    s = _sessions(
        [
            make_event("c1", "d", "checkout_completed", 100.0, 101.0),
            make_event("p", "d", "purchase", None, 104.0, source="server"),
            make_event("c2", "d", "product_view", 110.0, 111.0),
        ]
    )
    assert s["name"].tolist() == ["checkout_completed", "purchase", "product_view"]


def test_correction_moves_client_events_next_to_the_server_event_they_caused():
    ev = frame_from_records(
        [
            make_event("o", "d", "app_open", 7200.0, 0.5),
            make_event("c", "d", "checkout_completed", 7230.0, 30.5),
            make_event("p", "d", "purchase", None, 34.0, source="server"),
        ]
    )
    import pandas as pd

    offsets = pd.DataFrame({"device_id": ["d"], "applied_s": [7199.7]})
    raw = build_sessions(apply_offsets(ev, None))
    fixed = build_sessions(apply_offsets(ev, offsets))
    assert raw["session_id"].nunique() == 2 and raw["name"].iloc[0] == "purchase"
    assert fixed["session_id"].nunique() == 1
    assert fixed["name"].tolist() == ["app_open", "checkout_completed", "purchase"]


def test_summary_takes_platform_and_version_from_first_event():
    s = _sessions(
        [
            make_event("a", "d", "app_open", 0.0, 0.0, platform="ios", version="5.3.1"),
            make_event("b", "d", "product_view", 5.0, 5.0, platform="ios", version="5.3.1"),
        ]
    )
    row = summarize_sessions(s).iloc[0]
    assert (row["platform"], row["app_version"], row["n_events"], row["first_event"]) == (
        "ios",
        "5.3.1",
        2,
        "app_open",
    )


def test_funnel_requires_steps_in_order_within_a_session():
    s = _sessions(
        [
            make_event("a1", "d1", "app_open", 0.0, 0.0),
            make_event("a2", "d1", "product_view", 5.0, 5.0),
            make_event("a3", "d1", "add_to_cart", 9.0, 9.0),
            make_event("b1", "d2", "app_open", 0.0, 0.0),
            make_event("b2", "d2", "add_to_cart", 4.0, 4.0),  # no product_view before it
            make_event("c1", "d3", "product_view", 0.0, 0.0),
        ]
    )
    out = funnel_counts(s, ["app_open", "product_view", "add_to_cart"])
    assert out["sessions"].tolist() == [2, 1, 1]
    assert out["of_first"].tolist() == [1.0, 0.5, 0.5]
