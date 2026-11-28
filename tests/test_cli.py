import json

import pytest

from trackskew import cli
from trackskew.cli import main
from trackskew.plan import default_plan_text

from helpers import clean_text


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    out = tmp_path_factory.mktemp("data")
    assert main(["generate", "--seed", "13", "--out", str(out)]) == 0
    return out / "events.jsonl", out / "plan.yaml"


@pytest.fixture(scope="module")
def truth_file(files):
    return json.loads((files[0].parent / "events.truth.json").read_text())


@pytest.fixture(scope="module", autouse=True)
def cached_pipeline():
    """The pipeline over the 121k-event file is pure, so run it once per input for this module.
    Determinism of the pipeline itself is tested separately on a small stream."""
    real_analyze, real_funnel = cli.analyze, cli.funnel
    cache: dict = {}

    def key(name, events, *rest):
        return (name, len(events), events["event_id"].iloc[0], events["event_id"].iloc[-1], *rest)

    def analyze(events, plan):
        k = key("analyze", events)
        if k not in cache:
            cache[k] = real_analyze(events, plan)
        return cache[k]

    def funnel(events, plan, corrected=True):
        k = key("funnel", events, corrected)
        if k not in cache:
            cache[k] = real_funnel(events, plan, corrected=corrected)
        return cache[k]

    cli.analyze, cli.funnel = analyze, funnel
    yield
    cli.analyze, cli.funnel = real_analyze, real_funnel


def run(capsys, *args):
    assert main([str(a) for a in args]) == 0
    return clean_text(capsys.readouterr().out)


def test_generate_reports_the_files_it_wrote(tmp_path, capsys):
    text = run(
        capsys, "generate", "--seed", "2", "--devices", "30", "--days", "7", "--out", tmp_path
    )
    assert "events:" in text and (tmp_path / "events.jsonl").exists()


def test_validate_prints_counts_and_violation_table(files, truth_file, capsys):
    events, plan = files
    text = run(capsys, "validate", events, "--plan", plan)
    # Compared with the generator's own ground truth, not with counts pinned to one RNG stream.
    assert f"exact retries dropped: {truth_file['n_exact_retries']}" in text
    flagged = int(text.split("double-fires flagged: ")[1].split()[0])
    planted = len(truth_file["double_fire_event_ids"])
    assert 0.98 * planted <= flagged <= planted
    cells = [line.split() for line in text.splitlines()]
    rows = {tuple(c[:3]): int(c[3]) for c in cells if len(c) == 4 and c[3].isdigit()}
    assert rows[("checkout_started", "currency", "missing_required")] > 500
    assert rows[("promo_banner_tap", "-", "out_of_version")] > 100


def test_skew_summary_reports_corrected_devices(files, capsys):
    events, _ = files
    text = run(capsys, "skew", events)
    assert "corrected: 120" in text
    assert "+7200s 90" in text and "-900s 30" in text


def test_releases_lists_the_four_planted_regressions_sorted_and_repeatably(files, capsys):
    events, plan = files
    first = run(capsys, "releases", events, "--plan", plan)
    second = run(capsys, "releases", events, "--plan", plan)
    assert first == second
    assert "flagged: 4" in first
    rows = [line.split()[:3] for line in first.splitlines() if "5.3." in line]
    assert rows == [
        ["checkout_started.currency:missing_required", "android", "5.3.0"],
        ["promo_banner_tap:out_of_version", "android", "5.3.0"],
        ["promo_banner_tap:out_of_version", "ios", "5.3.0"],
        ["add_to_cart:double_fire", "ios", "5.3.1"],
    ]


def test_releases_all_shows_every_tested_cell(files, capsys):
    events, plan = files
    text = run(capsys, "releases", events, "--plan", plan, "--all")
    assert len(text.splitlines()) > 300


def test_funnel_raw_loses_purchases_that_corrected_time_recovers(files, capsys):
    events, plan = files
    raw = run(capsys, "funnel", events, "--plan", plan, "--raw")
    fixed = run(capsys, "funnel", events, "--plan", plan, "--corrected")

    def steps(text):
        return {line.split()[0]: int(line.split()[1]) for line in text.splitlines() if "%" in line}

    r, c = steps(raw), steps(fixed)
    assert r["purchase"] < c["purchase"] == c["checkout_completed"]
    assert r["app_open"] == c["app_open"]


def test_malformed_app_version_is_a_clean_error(tmp_path):
    line = {
        "event_id": "e1",
        "device_id": "d1",
        "platform": "ios",
        "app_version": "five.three",
        "name": "app_open",
        "source": "client",
        "client_ts": 1.0,
        "server_ts": 2.0,
        "props": {},
    }
    path = tmp_path / "bad.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    plan = tmp_path / "plan.yaml"
    plan.write_text(default_plan_text(), encoding="utf-8")
    for command in ("validate", "releases", "funnel"):
        with pytest.raises(SystemExit) as exc:
            main([command, str(path), "--plan", str(plan)])
        assert "malformed app_version" in str(exc.value)


def test_missing_file_is_a_clean_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["skew", str(tmp_path / "nope.jsonl")])
    assert "error" in str(exc.value)


def test_funnel_flags_are_mutually_exclusive(files):
    events, plan = files
    with pytest.raises(SystemExit):
        main(["funnel", str(events), "--plan", str(plan), "--raw", "--corrected"])
