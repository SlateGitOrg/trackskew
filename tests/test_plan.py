import pytest

from trackskew.plan import Version, load_default_plan, parse_plan


def test_version_ordering_is_numeric_not_textual():
    assert Version.parse("5.10.0") > Version.parse("5.9.3")
    assert Version.parse("5.3.1") > Version.parse("5.3.0")
    assert sorted(["5.10.0", "5.9.3", "5.2.1"], key=Version.parse) == ["5.2.1", "5.9.3", "5.10.0"]


def test_version_parse_accepts_two_parts_and_prefix_and_rejects_junk():
    assert Version.parse("v5.3") == Version(5, 3, 0)
    assert str(Version.parse("5.3.1")) == "5.3.1"
    for bad in ["5", "5.3.x", "five.3.0", "5.3.0-beta"]:
        with pytest.raises(ValueError):
            Version.parse(bad)


def test_property_since_applies_from_that_version_on():
    plan = load_default_plan()
    referrer = plan.events["product_view"].properties["referrer"]
    assert not referrer.active(Version.parse("5.2.1"))
    assert referrer.active(Version.parse("5.3.0"))
    assert referrer.active(Version.parse("5.10.0"))


def test_event_until_is_inclusive_and_since_is_inclusive():
    plan = load_default_plan()
    promo, banner = plan.events["promo_banner_tap"], plan.events["banner_tap"]
    assert promo.active(Version.parse("5.2.1")) and not promo.active(Version.parse("5.3.0"))
    assert banner.active(Version.parse("5.3.0")) and not banner.active(Version.parse("5.2.1"))


def test_default_plan_has_rules_and_funnel():
    plan = load_default_plan()
    assert [r.id for r in plan.rules] == [
        "purchase_precedence",
        "purchase_unique",
        "session_first_event",
    ]
    assert plan.rule("purchase_precedence").within_seconds == 1800
    assert plan.funnel[0] == "app_open" and plan.funnel[-1] == "purchase"


@pytest.mark.parametrize(
    "document",
    [
        {"events": {}},
        {"events": {"a": {"source": "mobile"}}},
        {"events": {"a": {"properties": {"p": {"type": "date"}}}}},
        {"events": {"a": {}}, "rules": [{"id": "r", "type": "first_event", "event": "zzz"}]},
        {"events": {"a": {}}, "rules": [{"id": "r", "type": "nonsense", "event": "a"}]},
        {"events": {"a": {}}, "funnel": ["a", "b"]},
        {
            "events": {"a": {"source": "client"}, "b": {"source": "client"}},
            "rules": [{"id": "r", "type": "precedence", "event": "a", "requires": "b", "key": "k"}],
        },
    ],
)
def test_invalid_plans_are_rejected(document):
    with pytest.raises(ValueError):
        parse_plan(document)


@pytest.mark.parametrize("bound", ["since", "until"])
@pytest.mark.parametrize("raw", ["a: {%s: 5.10}", "a: {properties: {p: {%s: 5.10}}}"])
def test_unquoted_versions_are_rejected_not_truncated(raw, bound):
    import yaml

    document = {"events": yaml.safe_load(raw % bound)}
    assert yaml.safe_load("v: 5.10")["v"] == 5.1  # the trap this guards against
    with pytest.raises(ValueError, match="quoted string"):
        parse_plan(document)


def test_quoted_two_part_version_keeps_its_trailing_zero():
    import yaml

    document = {"events": yaml.safe_load('a: {since: "5.10"}')}
    assert parse_plan(document).events["a"].since == Version(5, 10, 0)
