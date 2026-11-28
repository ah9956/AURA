from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class RoadRules:
    passenger_highways: frozenset[str]
    bus_only_highways: frozenset[str]
    excluded_service_subtypes: frozenset[str]
    bus_only_service_subtypes: frozenset[str]


DEFAULT_RULES = RoadRules(
    passenger_highways=frozenset(
        {
            "motorway",
            "motorway_link",
            "trunk",
            "trunk_link",
            "primary",
            "primary_link",
            "secondary",
            "secondary_link",
            "tertiary",
            "tertiary_link",
            "unclassified",
            "residential",
            "living_street",
            "service",
        }
    ),
    bus_only_highways=frozenset({"busway", "bus_guideway"}),
    excluded_service_subtypes=frozenset(
        {"driveway", "parking_aisle", "drive-through", "emergency_access"}
    ),
    bus_only_service_subtypes=frozenset({"bus"}),
)

_ACCESS_ALLOW = frozenset({"yes", "permissive", "designated"})
_ACCESS_DENY = frozenset(
    {
        "no",
        "private",
        "permit",
        "destination",
        "delivery",
        "customers",
        "agricultural",
        "forestry",
        "emergency",
        "psv",
    }
)
_PASSENGER_ACCESS_HIERARCHY = (
    "access",
    "vehicle",
    "motor_vehicle",
    "motorcar",
)
_BUS_ACCESS_HIERARCHY = ("access", "vehicle", "motor_vehicle", "psv", "bus")


@dataclass(frozen=True)
class RoadDecision:
    mode: str | None
    reason: str
    access_key: str | None = None
    access_value: str | None = None


def classify_road(
    tags: Mapping[str, str],
    rules: RoadRules = DEFAULT_RULES,
) -> RoadDecision:
    highway = tags.get("highway", "")
    service = tags.get("service", "")

    direction_issue = _direction_issue(tags)
    if direction_issue:
        return RoadDecision(None, direction_issue)

    if highway in rules.bus_only_highways or (
        highway == "service" and service in rules.bus_only_service_subtypes
    ):
        return _access_decision(
            tags,
            _BUS_ACCESS_HIERARCHY,
            "bus",
            default_reason="bus_access_unspecified",
        )

    if highway not in rules.passenger_highways:
        return RoadDecision(None, "non_motor_road_class")

    if highway == "service" and service in rules.excluded_service_subtypes:
        return RoadDecision(None, f"service_subtype_{service}")

    return _access_decision(
        tags,
        _PASSENGER_ACCESS_HIERARCHY,
        "passenger",
        default_reason="eligible_road_class_default",
    )


def _access_decision(
    tags: Mapping[str, str],
    hierarchy: tuple[str, ...],
    mode: str,
    *,
    default_reason: str,
) -> RoadDecision:
    conditional_keys = _relevant_conditional_keys(tags, hierarchy)
    if conditional_keys:
        return RoadDecision(
            None,
            "conditional_access_requires_review",
            access_key=",".join(conditional_keys),
        )

    effective_key = next(
        (key for key in reversed(hierarchy) if tags.get(key, "").strip()),
        None,
    )
    if effective_key is None:
        return RoadDecision(mode, default_reason)

    value = tags[effective_key].strip().lower()
    if value in _ACCESS_ALLOW:
        return RoadDecision(mode, f"explicit_{value}", effective_key, value)
    if value == "destination":
        return RoadDecision(None, "destination_access_not_through_routing", effective_key, value)
    if value == "permit":
        return RoadDecision(None, "permit_required", effective_key, value)
    if value in {"no", "private"}:
        return RoadDecision(None, f"explicit_{value}", effective_key, value)
    if value in _ACCESS_DENY:
        return RoadDecision(None, "restricted_access_value", effective_key, value)
    return RoadDecision(None, "unrecognized_access_value", effective_key, value)


def _relevant_conditional_keys(
    tags: Mapping[str, str],
    hierarchy: tuple[str, ...],
) -> tuple[str, ...]:
    prefixes = tuple(f"{key}:" for key in hierarchy)
    return tuple(
        sorted(
            key
            for key in tags
            if "conditional" in key.split(":")
            and (key in hierarchy or key.startswith(prefixes))
        )
    )


def _direction_issue(tags: Mapping[str, str]) -> str | None:
    if any(
        "conditional" in key.split(":")
        for key in tags
        if key == "oneway" or key.startswith("oneway:")
    ):
        return "conditional_direction_requires_review"

    oneway = tags.get("oneway", "").strip().lower()
    if oneway and oneway not in {"yes", "true", "1", "no", "false", "0", "-1"}:
        return "unrecognized_oneway_value"
    return None
