import numpy as np

from trackskew.dedupe import dedupe
from trackskew.events import frame_from_records
from trackskew.skew import apply_offsets, estimate_offsets

from helpers import make_event


def _device(device, offset, n=40, offline_every=0, seed=0):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        true_t = 1_000_000.0 + 100 * i
        delay = 0.3 + rng.exponential(0.5)
        if offline_every and i % offline_every:
            delay += 4 * 3600
        out.append(make_event(f"{device}-{i}", device, "app_open", true_t + offset, true_t + delay))
    return out


def test_offset_recovered_for_fast_slow_and_correct_clocks():
    ev = frame_from_records(_device("fast", 7200.0) + _device("slow", -900.0) + _device("ok", 0.0))
    offsets = estimate_offsets(ev).set_index("device_id")
    assert abs(offsets.loc["fast", "offset_s"] - 7200) < 5
    assert abs(offsets.loc["slow", "offset_s"] + 900) < 5
    assert abs(offsets.loc["ok", "offset_s"]) < 5
    assert list(offsets["corrected"]) == [True, False, True]  # sorted: fast, ok, slow


def test_offline_batches_do_not_look_like_skew():
    # 3 of 4 events arrive 4 hours late; the median difference is about -4 h, the p95 is not.
    ev = frame_from_records(_device("late", 0.0, n=40, offline_every=4))
    row = estimate_offsets(ev).iloc[0]
    assert abs(row["offset_s"]) < 60 and not row["corrected"] and row["applied_s"] == 0.0
    diffs = ev["client_ts"] - ev["server_ts"]
    assert abs(diffs.median()) > 3600


def test_offline_batches_on_a_fast_clock_still_give_the_true_offset():
    ev = frame_from_records(_device("both", 7200.0, n=40, offline_every=3))
    assert abs(estimate_offsets(ev).iloc[0]["offset_s"] - 7200) < 5


def test_devices_with_too_few_events_get_no_estimate():
    ev = frame_from_records(_device("few", 7200.0, n=3))
    row = estimate_offsets(ev).iloc[0]
    assert np.isnan(row["offset_s"]) and not row["corrected"] and row["applied_s"] == 0.0


def test_server_events_do_not_enter_the_estimate_and_keep_server_time():
    records = _device("d", 7200.0, n=20)
    records.append(make_event("srv", "d", "purchase", None, 1_000_050.0, source="server"))
    ev = frame_from_records(records)
    offsets = estimate_offsets(ev)
    assert offsets.iloc[0]["n_events"] == 20
    timed = apply_offsets(ev, offsets).set_index("event_id")
    assert timed.loc["srv", "ts"] == 1_000_050.0
    assert abs(timed.loc["d-0", "ts"] - 1_000_000.0) < 5


def test_raw_view_leaves_client_clocks_untouched():
    ev = frame_from_records(_device("d", 7200.0, n=10))
    raw = apply_offsets(ev, None)
    assert (raw["ts"] == raw["client_ts"]).all()


def test_planted_offsets_are_recovered_within_five_seconds(events, truth):
    clean = dedupe(events).clean
    offsets = estimate_offsets(clean).set_index("device_id")
    planted = truth["clock_offsets_s"]
    assert sum(v == 7200 for v in planted.values()) == 90
    assert sum(v == -900 for v in planted.values()) == 30
    for device, true_offset in planted.items():
        assert abs(offsets.loc[device, "offset_s"] - true_offset) <= 5, device
        assert offsets.loc[device, "corrected"]


def test_offline_devices_with_correct_clocks_are_not_corrected(events, truth):
    offsets = estimate_offsets(dedupe(events).clean).set_index("device_id")
    offline = [d for d in truth["offline_batch_devices"] if d not in truth["clock_offsets_s"]]
    assert len(offline) > 200
    sub = offsets.loc[offline]
    assert (sub["offset_s"].abs() < 60).all()
    assert not sub["corrected"].any()


def test_only_planted_devices_are_corrected(events, truth):
    offsets = estimate_offsets(dedupe(events).clean)
    corrected = set(offsets.loc[offsets["corrected"], "device_id"])
    assert corrected == set(truth["clock_offsets_s"])
