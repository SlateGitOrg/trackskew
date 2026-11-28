import json

from trackskew.events import read_events
from trackskew.generate import generate, write_dataset


def test_same_seed_gives_identical_records_and_other_seed_differs():
    a = generate(seed=5, n_devices=60, days=14)
    b = generate(seed=5, n_devices=60, days=14)
    c = generate(seed=6, n_devices=60, days=14)
    assert a.records == b.records and a.truth == b.truth
    assert a.records != c.records


def test_default_dataset_has_the_documented_size_and_composition(events, truth):
    assert 110_000 <= len(events) <= 135_000
    assert events["device_id"].nunique() >= 2900
    assert set(events["platform"]) == {"android", "ios"}
    assert set(events["app_version"]) == {"5.2.0", "5.2.1", "5.3.0", "5.3.1"}
    assert len(truth["clock_offsets_s"]) == 120  # 3% fast + 1% slow of 3000
    assert len(truth["offline_batch_devices"]) >= 250
    assert truth["synthetic"] is True


def test_planted_sessions_never_merge_on_rebuild(analysis):
    """Each planted session has exactly one app_open, so rebuilt sessions match them one to one
    only if consecutive sessions are always further apart than the inactivity gap."""
    opens = (analysis.dedupe.clean["name"] == "app_open").sum()
    assert analysis.sessions["session_id"].nunique() == opens


def test_server_events_carry_no_client_clock(events):
    server = events[events["source"] == "server"]
    assert set(server["name"]) == {"purchase"} and server["client_ts"].isna().all()
    assert events.loc[events["source"] == "client", "client_ts"].notna().all()


def test_banner_rename_is_planted_in_530_only(events):
    banner = events[events["name"].isin(["promo_banner_tap", "banner_tap"])]
    v530 = banner[banner["app_version"] == "5.3.0"]
    old_share = (v530["name"] == "promo_banner_tap").mean()
    assert 0.12 < old_share < 0.28
    assert (banner[banner["app_version"] == "5.3.1"]["name"] == "banner_tap").all()
    assert (
        banner[banner["app_version"].isin(["5.2.0", "5.2.1"])]["name"] == "promo_banner_tap"
    ).all()


def test_write_dataset_round_trips_through_jsonl(tmp_path):
    paths = write_dataset(tmp_path, seed=3, n_devices=40, days=10)
    frame = read_events(paths["events"])
    truth = json.loads(paths["truth"].read_text())
    assert len(frame) == truth["n_records"]
    assert paths["plan"].read_text().startswith("# Tracking plan")


def test_pipeline_output_is_identical_across_runs():
    from trackskew.events import frame_from_records
    from trackskew.pipeline import analyze
    from trackskew.plan import load_default_plan
    from trackskew.report import releases_table

    events = frame_from_records(generate(seed=4, n_devices=150, days=30).records)
    plan = load_default_plan()
    first = analyze(events, plan).releases
    second = analyze(events, plan).releases
    assert releases_table(first) == releases_table(second)
