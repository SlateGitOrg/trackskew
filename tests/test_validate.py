import pandas as pd

from trackskew.events import frame_from_records
from trackskew.validate import validate_event, validate_events

from helpers import make_event


def _fixture():
    return frame_from_records(
        [
            make_event(
                "ok",
                "d",
                "product_view",
                1,
                1,
                {"product_id": "p1", "price": 10.0, "referrer": "feed"},
            ),
            make_event("e2", "d", "checkout_started", 2, 2, {"cart_value": 10.0, "item_count": 1}),
            make_event(
                "e3",
                "d",
                "add_to_cart",
                3,
                3,
                {"product_id": "p1", "price": "10", "quantity": 1},
                version="5.2.1",
            ),
            make_event("e4", "d", "app_open", 4, 4, {"launch_type": "hot"}),
            make_event("e5", "d", "promo_banner_tap", 5, 5, {"banner_id": "b1"}),
            make_event("e6", "d", "mystery_event", 6, 6, {}, version="5.3.1"),
        ]
    )


def test_hand_fixture_yields_exactly_the_expected_codes(plan):
    got = validate_events(_fixture(), plan)
    expected = pd.DataFrame(
        [
            ("e2", "missing_required", "currency"),
            ("e3", "type_mismatch", "price"),
            ("e4", "enum_violation", "launch_type"),
            ("e5", "out_of_version", ""),
            ("e6", "unknown_event", ""),
        ],
        columns=["event_id", "code", "prop"],
    )
    pd.testing.assert_frame_equal(got, expected)


def test_property_sent_before_its_since_version_is_out_of_version(plan):
    props = {"product_id": "p", "price": 1.0, "referrer": "feed"}
    assert validate_event(plan, "product_view", "5.2.1", props) == [("out_of_version", "referrer")]
    assert validate_event(plan, "product_view", "5.3.0", props) == []


def test_required_property_added_in_a_later_version_is_not_required_before(plan):
    props = {"product_id": "p", "price": 1.0}
    assert validate_event(plan, "product_view", "5.2.1", props) == []
    assert validate_event(plan, "product_view", "5.3.0", props) == [
        ("missing_required", "referrer")
    ]


def test_range_and_boolean_handling(plan):
    base = {"product_id": "p", "price": 9999.0}
    assert validate_event(plan, "add_to_cart", "5.2.0", {**base, "quantity": 1}) == [
        ("out_of_range", "price")
    ]
    # a boolean is not an integer, and a whole float is accepted as an integer
    assert validate_event(
        plan, "add_to_cart", "5.2.0", {"product_id": "p", "price": 1.0, "quantity": True}
    ) == [("type_mismatch", "quantity")]
    assert (
        validate_event(
            plan, "add_to_cart", "5.2.0", {"product_id": "p", "price": 1.0, "quantity": 2.0}
        )
        == []
    )


def test_null_value_counts_as_missing(plan):
    got = validate_event(plan, "app_open", "5.3.0", {"launch_type": None})
    assert got == [("missing_required", "launch_type")]
