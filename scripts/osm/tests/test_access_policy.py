import pytest

from scripts.osm.access_policy import (
    DEFAULT_RULES,
    RoadRules,
    classify_road,
)


@pytest.mark.parametrize(
    ("tags", "expected_mode", "expected_reason"),
    [
        ({"highway": "residential"}, "passenger", "eligible_road_class_default"),
        (
            {"highway": "service", "access": "permissive"},
            "passenger",
            "explicit_permissive",
        ),
        (
            {"highway": "primary", "access": "no", "motorcar": "yes"},
            "passenger",
            "explicit_yes",
        ),
        (
            {
                "highway": "residential",
                "access": "yes",
                "motor_vehicle": "no",
                "motorcar": "permissive",
            },
            "passenger",
            "explicit_permissive",
        ),
        (
            {"highway": "tertiary", "access": "yes", "motor_vehicle": "no"},
            None,
            "explicit_no",
        ),
        (
            {"highway": "primary", "access": "private"},
            None,
            "explicit_private",
        ),
        (
            {"highway": "residential", "access": "permit"},
            None,
            "permit_required",
        ),
        (
            {"highway": "residential", "access": "destination"},
            None,
            "destination_access_not_through_routing",
        ),
        (
            {"highway": "residential", "motorcar": "unexpected"},
            None,
            "unrecognized_access_value",
        ),
    ],
)
def test_passenger_access_hierarchy_and_values(
    tags: dict[str, str], expected_mode: str | None, expected_reason: str
) -> None:
    decision = classify_road(tags)

    assert decision.mode == expected_mode
    assert decision.reason == expected_reason


@pytest.mark.parametrize(
    "conditional_key",
    [
        "access:conditional",
        "vehicle:conditional",
        "motor_vehicle:conditional",
        "motorcar:conditional",
        "motor_vehicle:lanes:conditional",
    ],
)
def test_conditional_access_is_excluded_and_reportable(
    conditional_key: str,
) -> None:
    decision = classify_road(
        {
            "highway": "residential",
            "motorcar": "yes",
            conditional_key: "no @ (Mo-Fr 07:00-09:00)",
        }
    )

    assert decision.mode is None
    assert decision.reason == "conditional_access_requires_review"
    assert decision.access_key == conditional_key


@pytest.mark.parametrize("service", ["driveway", "parking_aisle"])
def test_private_car_access_service_subtypes_are_excluded(service: str) -> None:
    decision = classify_road({"highway": "service", "service": service, "access": "yes"})

    assert decision.mode is None
    assert decision.reason == f"service_subtype_{service}"


def test_pedestrian_infrastructure_is_excluded_even_with_motorcar_yes() -> None:
    decision = classify_road(
        {"highway": "footway", "motorcar": "yes", "access": "yes"}
    )

    assert decision.mode is None
    assert decision.reason == "non_motor_road_class"


@pytest.mark.parametrize(
    "tags",
    [
        {"highway": "busway"},
        {"highway": "bus_guideway"},
        {"highway": "service", "service": "bus"},
    ],
)
def test_bus_only_infrastructure_is_classified_separately(
    tags: dict[str, str],
) -> None:
    decision = classify_road(tags)

    assert decision.mode == "bus"


def test_road_selection_rules_are_configurable() -> None:
    rules = RoadRules(
        passenger_highways=frozenset({"residential"}),
        bus_only_highways=frozenset(),
        excluded_service_subtypes=frozenset(),
        bus_only_service_subtypes=frozenset(),
    )

    assert classify_road({"highway": "tertiary"}, rules).mode is None
    assert classify_road({"highway": "residential"}, rules).mode == "passenger"
    assert DEFAULT_RULES.passenger_highways != rules.passenger_highways


@pytest.mark.parametrize(
    ("tags", "expected_reason"),
    [
        (
            {"highway": "residential", "oneway:conditional": "yes @ (Mo-Fr)"},
            "conditional_direction_requires_review",
        ),
        (
            {"highway": "residential", "oneway": "reversible"},
            "unrecognized_oneway_value",
        ),
    ],
)
def test_unsupported_direction_rules_fail_closed(
    tags: dict[str, str], expected_reason: str
) -> None:
    decision = classify_road(tags)

    assert decision.mode is None
    assert decision.reason == expected_reason
