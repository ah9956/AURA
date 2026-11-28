from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import osmium

from scripts.osm.access_policy import RoadRules, classify_road


class OSMFilterError(RuntimeError):
    pass


@dataclass
class FilterResult:
    object_counts: Counter[str] = field(default_factory=Counter)
    highway_counts: Counter[str] = field(default_factory=Counter)
    decision_counts: Counter[str] = field(default_factory=Counter)
    excluded_highway_counts: Counter[str] = field(default_factory=Counter)
    excluded_by_reason_and_highway: dict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    conditional_access_keys: Counter[str] = field(default_factory=Counter)
    selected_highway_counts: dict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    metadata_counts: Counter[str] = field(default_factory=Counter)
    selected_way_ids: dict[str, set[int]] = field(
        default_factory=lambda: {"passenger": set(), "bus": set()}
    )
    selected_node_ids: dict[str, set[int]] = field(
        default_factory=lambda: {"passenger": set(), "bus": set()}
    )
    selected_relation_ids: dict[str, set[int]] = field(
        default_factory=lambda: {"passenger": set(), "bus": set()}
    )
    excluded_way_ids: set[int] = field(default_factory=set)
    turn_restrictions: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {"passenger": [], "bus": []}
    )
    oneway_ways: list[dict[str, Any]] = field(default_factory=list)
    bounds: dict[str, float] = field(default_factory=dict)
    traffic_signal_nodes: int = 0
    restriction_relations_in_input: int = 0
    restriction_relations_excluded: Counter[str] = field(default_factory=Counter)


class _Scanner(osmium.SimpleHandler):
    def __init__(self, rules: RoadRules) -> None:
        super().__init__()
        self.rules = rules
        self.result = FilterResult()

    def node(self, node: Any) -> None:
        self.result.object_counts["nodes"] += 1
        highway = node.tags.get("highway")
        if highway == "traffic_signals":
            self.result.traffic_signal_nodes += 1
        if node.location.valid():
            lon = node.location.lon
            lat = node.location.lat
            bounds = self.result.bounds
            bounds["west"] = min(bounds.get("west", lon), lon)
            bounds["south"] = min(bounds.get("south", lat), lat)
            bounds["east"] = max(bounds.get("east", lon), lon)
            bounds["north"] = max(bounds.get("north", lat), lat)

    def way(self, way: Any) -> None:
        self.result.object_counts["ways"] += 1
        highway = way.tags.get("highway")
        if not highway:
            return

        self.result.highway_counts[highway] += 1
        tags = dict(way.tags)
        decision = classify_road(tags, self.rules)
        self.result.decision_counts[decision.reason] += 1
        if decision.reason == "conditional_access_requires_review":
            for key in (decision.access_key or "").split(","):
                if key:
                    self.result.conditional_access_keys[key] += 1
        if decision.mode is None:
            self.result.excluded_way_ids.add(way.id)
            self.result.excluded_highway_counts[highway] += 1
            self.result.excluded_by_reason_and_highway[decision.reason][
                highway
            ] += 1
            return

        mode = decision.mode
        self.result.selected_way_ids[mode].add(way.id)
        self.result.selected_highway_counts[mode][highway] += 1
        for node in way.nodes:
            self.result.selected_node_ids[mode].add(node.ref)

        if mode == "passenger":
            for key in ("name", "ref", "maxspeed", "lanes", "oneway"):
                if key in tags:
                    self.result.metadata_counts[key] += 1
            if tags.get("oneway", "").lower() in {
                "yes",
                "true",
                "1",
                "-1",
            }:
                self.result.oneway_ways.append(
                    {
                        "way_id": way.id,
                        "direction": tags["oneway"].lower(),
                        "node_ids": [node.ref for node in way.nodes],
                    }
                )

    def relation(self, relation: Any) -> None:
        self.result.object_counts["relations"] += 1
        tags = dict(relation.tags)
        if tags.get("type") != "restriction":
            return

        self.result.restriction_relations_in_input += 1
        members = [
            {"type": member.type, "role": member.role, "ref": member.ref}
            for member in relation.members
        ]
        from_ways = [
            item["ref"]
            for item in members
            if item["type"] == "w" and item["role"] == "from"
        ]
        to_ways = [
            item["ref"]
            for item in members
            if item["type"] == "w" and item["role"] == "to"
        ]
        via_ways = [
            item["ref"]
            for item in members
            if item["type"] == "w" and item["role"] == "via"
        ]
        via_nodes = [
            item["ref"]
            for item in members
            if item["type"] == "n" and item["role"] == "via"
        ]
        for mode in ("passenger", "bus"):
            way_ids = self.result.selected_way_ids[mode]
            node_ids = self.result.selected_node_ids[mode]
            relevant = any(ref in way_ids for ref in from_ways + to_ways)
            complete = (
                bool(from_ways)
                and bool(to_ways)
                and all(ref in way_ids for ref in from_ways + to_ways + via_ways)
                and all(ref in node_ids for ref in via_nodes)
            )
            if not relevant:
                continue
            if not complete:
                self.result.restriction_relations_excluded[
                    f"{mode}:members_not_in_selected_network"
                ] += 1
                continue
            if tags.get("restriction:conditional"):
                raise OSMFilterError(
                    "a selected OSM turn restriction is conditional; "
                    "SUMO 1.18 cannot represent its time condition safely"
                )

            self.result.selected_relation_ids[mode].add(relation.id)
            self.result.turn_restrictions[mode].append(
                {
                    "relation_id": relation.id,
                    "restriction": tags.get("restriction"),
                    "except": tags.get("except"),
                    "from_way_ids": from_ways,
                    "to_way_ids": to_ways,
                    "via_node_ids": via_nodes,
                    "via_way_ids": via_ways,
                }
            )


def filter_osm(
    input_path: Path,
    passenger_output: Path,
    bus_output: Path,
    rules: RoadRules,
) -> FilterResult:
    scanner = _Scanner(rules)
    scanner.apply_file(str(input_path))
    result = scanner.result
    for mode in ("passenger", "bus"):
        _write_selection(
            input_path,
            passenger_output if mode == "passenger" else bus_output,
            result.selected_way_ids[mode],
            result.selected_node_ids[mode],
            result.selected_relation_ids[mode],
        )
    return result


def _write_selection(
    input_path: Path,
    output_path: Path,
    way_ids: set[int],
    node_ids: set[int],
    relation_ids: set[int],
) -> None:
    writer = osmium.SimpleWriter(str(output_path))

    class _SelectedWriter(osmium.SimpleHandler):
        def node(self, node: Any) -> None:
            if node.id in node_ids:
                writer.add(node)

        def way(self, way: Any) -> None:
            if way.id in way_ids:
                writer.add(way)

        def relation(self, relation: Any) -> None:
            if relation.id in relation_ids:
                writer.add(relation)

    try:
        _SelectedWriter().apply_file(str(input_path))
    finally:
        writer.close()
