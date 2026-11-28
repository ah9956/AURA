from __future__ import annotations

import itertools
import math
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any


_OSM_EDGE_ID = re.compile(r"^(-?\d+)(?:#|$)")


def validate_network(
    network_file: Path,
    config_file: Path,
    output_dir: Path,
    sumo_home: Path,
    *,
    excluded_way_ids: set[int],
    bus_way_ids: set[int],
    oneway_ways: list[dict[str, Any]],
    turn_restrictions: list[dict[str, Any]],
    expected_projection: str,
    minimum_route_separation_m: float,
    bounds_wgs84: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    sumo_binary = _tool("sumo", sumo_home)
    duarouter_binary = _tool("duarouter", sumo_home)
    tools_path = sumo_home / "tools"
    if tools_path.is_dir():
        sys.path.insert(0, str(tools_path))
    try:
        import sumolib
    except ImportError as error:
        raise RuntimeError(
            f"SUMO Python tools were not found under {tools_path}"
        ) from error

    network = sumolib.net.readNet(str(network_file), withInternal=False)
    edges = [
        edge
        for edge in network.getEdges()
        if not edge.getID().startswith(":")
    ]
    edge_way_ids: dict[int, list[Any]] = defaultdict(list)
    edge_by_id = {edge.getID(): edge for edge in edges}
    for edge in edges:
        way_id = _way_id(edge.getID())
        if way_id is not None:
            edge_way_ids[way_id].append(edge)

    passenger_edges = [edge for edge in edges if edge.allows("passenger")]
    non_passenger_edge_ids = [
        edge.getID() for edge in edges if not edge.allows("passenger")
    ]
    excluded_way_ids_in_network = sorted(set(edge_way_ids) & excluded_way_ids)
    bus_way_ids_in_network = sorted(set(edge_way_ids) & bus_way_ids)

    xml_root = ET.parse(network_file).getroot()
    location = xml_root.find("location")
    junctions = [
        junction
        for junction in xml_root.findall("junction")
        if not junction.get("id", "").startswith(":")
    ]
    junction_types = Counter(junction.get("type", "unknown") for junction in junctions)
    connections = {
        (connection.get("from", ""), connection.get("to", ""))
        for connection in xml_root.findall("connection")
    }
    actual_projection = location.get("projParameter") if location is not None else None
    projection_stats = {
        "expected": expected_projection,
        "actual": actual_projection,
        "passed": actual_projection == expected_projection,
    }

    component_stats = _component_statistics(passenger_edges, network)
    oneway_stats = _validate_oneway(
        oneway_ways,
        edge_way_ids,
        allow_unmapped=bounds_wgs84 is not None,
    )
    restriction_stats = _validate_turn_restrictions(
        turn_restrictions, edge_way_ids, connections
    )
    signal_connection_stats = _validate_signal_connections(
        xml_root,
        network,
        bounds_wgs84,
    )
    route_stats, route_warnings = _validate_routes(
        network,
        passenger_edges,
        duarouter_binary,
        network_file,
        output_dir,
        minimum_route_separation_m,
        bounds_wgs84,
    )
    alternative_route_stats = (
        _validate_alternative_routes(
            network,
            passenger_edges,
            connections,
            minimum_route_separation_m,
            bounds_wgs84,
        )
        if bounds_wgs84 is not None
        else {
            "status": "not_requested_for_unbounded_network",
            "tested_signal_pair_count": 0,
            "pairs": [],
            "passed": True,
        }
    )
    load_result = subprocess.run(
        [
            sumo_binary,
            "--configuration-file",
            str(config_file),
            "--end",
            "1",
            "--no-step-log",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    load_warnings = _warning_lines(load_result.stdout + load_result.stderr)
    if load_result.returncode:
        load_warnings.append(
            f"SUMO network load exited with status {load_result.returncode}"
        )

    edge_types = Counter(edge.getType() for edge in edges)
    network_stats = {
        "edge_count": len(edges),
        "passenger_allowed_edge_count": len(passenger_edges),
        "edge_geometry": _edge_geometry_statistics(
            network,
            edges,
            bounds_wgs84,
        ),
        "edge_type_counts": dict(sorted(edge_types.items())),
        "junction_count": len(junctions),
        "junction_type_counts": dict(sorted(junction_types.items())),
        "traffic_light_junction_count": junction_types.get("traffic_light", 0),
        "traffic_light_logic_count": len(xml_root.findall("tlLogic")),
        "traffic_light_connections": signal_connection_stats,
        "location_metadata": dict(location.attrib) if location is not None else {},
        "connectivity": component_stats,
    }
    invariants = {
        "sumo_load_passed": load_result.returncode == 0,
        "projection_matches_requested": projection_stats["passed"],
        "all_network_edges_allow_passenger": not non_passenger_edge_ids,
        "excluded_ways_absent_from_network": not excluded_way_ids_in_network,
        "bus_only_ways_absent_from_car_network": not bus_way_ids_in_network,
        "oneway_validation_passed": oneway_stats["passed"],
        "turn_restriction_validation_passed": restriction_stats["passed"],
        "passenger_route_validation_passed": route_stats["passed"],
    }
    if bounds_wgs84 is not None:
        invariants["pilot_signal_connections_passed"] = signal_connection_stats[
            "passed"
        ]
        invariants["pilot_alternative_routes_passed"] = alternative_route_stats[
            "passed"
        ]
    warnings = load_warnings + route_warnings
    if not projection_stats["passed"]:
        warnings.append(
            "network projection metadata does not match the requested projection"
        )
    if non_passenger_edge_ids:
        warnings.append(
            f"{len(non_passenger_edge_ids)} network edges do not allow passenger vehicles"
        )
    if excluded_way_ids_in_network:
        warnings.append(
            f"{len(excluded_way_ids_in_network)} policy-excluded OSM ways appeared in the car network"
        )
    if bus_way_ids_in_network:
        warnings.append(
            f"{len(bus_way_ids_in_network)} bus-only OSM ways appeared in the car network"
        )
    if not oneway_stats["passed"]:
        warnings.append("one-way direction validation did not pass")
    if oneway_stats["unmapped_way_count"]:
        warnings.append(
            f"{oneway_stats['unmapped_way_count']} selected one-way OSM ways "
            "were not represented in the SUMO network"
        )
    if oneway_stats["direction_mismatch_edge_count"]:
        warnings.append(
            f"{oneway_stats['direction_mismatch_edge_count']} network edges "
            "conflict with their OSM one-way direction"
        )
    if not restriction_stats["passed"]:
        warnings.append("one or more OSM turn restrictions could not be verified")
    if bounds_wgs84 is not None and not alternative_route_stats["passed"]:
        warnings.append(
            "no pair of geographically separated signalized junctions has "
            "two edge-disjoint passenger routes"
        )
    if bounds_wgs84 is not None and not signal_connection_stats["passed"]:
        warnings.append(
            "one or more pilot traffic-light junctions lack controlled connections"
        )
    if (
        bounds_wgs84 is not None
        and network_stats["edge_geometry"]["vertices_outside_requested_bounds"] > 0
    ):
        warnings.append(
            "retained road-edge geometry extends beyond the requested bounding box; "
            "SUMO keeps complete edges which intersect the boundary"
        )
    if not route_stats["passed"]:
        warnings.append("fewer than three separated passenger routes were verified")

    return {
        "sumo_load": {
            "passed": load_result.returncode == 0,
            "return_code": load_result.returncode,
        },
        "projection_validation": projection_stats,
        "network": network_stats,
        "access_validation": {
            "all_network_edges_allow_passenger": not non_passenger_edge_ids,
            "non_passenger_edge_count": len(non_passenger_edge_ids),
            "excluded_ways_in_network": excluded_way_ids_in_network,
            "bus_only_ways_in_car_network": bus_way_ids_in_network,
            "passed": (
                not non_passenger_edge_ids
                and not excluded_way_ids_in_network
                and not bus_way_ids_in_network
            ),
        },
        "oneway_validation": oneway_stats,
        "turn_restriction_validation": restriction_stats,
        "traffic_light_connection_validation": signal_connection_stats,
        "passenger_route_validation": route_stats,
        "alternative_route_validation": alternative_route_stats,
        "warnings": warnings,
        "passed": all(invariants.values()),
        "invariants": invariants,
    }


def _tool(name: str, sumo_home: Path) -> str:
    candidates = (sumo_home / "bin" / name, sumo_home / name)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    from shutil import which

    binary = which(name)
    if binary is None:
        raise RuntimeError(f"required SUMO tool '{name}' is not installed")
    return binary


def _way_id(edge_id: str) -> int | None:
    match = _OSM_EDGE_ID.match(edge_id)
    return abs(int(match.group(1))) if match else None


def _component_statistics(edges: list[Any], network: Any) -> dict[str, Any]:
    parents: dict[str, str] = {}

    def find(node: str) -> str:
        parents.setdefault(node, node)
        if parents[node] != node:
            parents[node] = find(parents[node])
        return parents[node]

    def union(first: str, second: str) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    for edge in edges:
        union(edge.getFromNode().getID(), edge.getToNode().getID())

    groups: dict[str, list[Any]] = defaultdict(list)
    for edge in edges:
        groups[find(edge.getFromNode().getID())].append(edge)

    summaries = []
    for component_edges in groups.values():
        positions = [
            (point[0], point[1])
            for edge in component_edges
            for point in edge.getShape()
        ]
        if positions:
            bounds = {
                "min_x": min(point[0] for point in positions),
                "min_y": min(point[1] for point in positions),
                "max_x": max(point[0] for point in positions),
                "max_y": max(point[1] for point in positions),
            }
        else:
            bounds = None
        node_ids = {
            node.getID()
            for edge in component_edges
            for node in (edge.getFromNode(), edge.getToNode())
        }
        geographic_bounds = None
        if bounds is not None:
            geographic_corners = [
                network.convertXY2LonLat(bounds["min_x"], bounds["min_y"]),
                network.convertXY2LonLat(bounds["min_x"], bounds["max_y"]),
                network.convertXY2LonLat(bounds["max_x"], bounds["min_y"]),
                network.convertXY2LonLat(bounds["max_x"], bounds["max_y"]),
            ]
            geographic_bounds = {
                "west": min(point[0] for point in geographic_corners),
                "south": min(point[1] for point in geographic_corners),
                "east": max(point[0] for point in geographic_corners),
                "north": max(point[1] for point in geographic_corners),
            }
        summaries.append(
            {
                "edge_count": len(component_edges),
                "node_count": len(node_ids),
                "bounds_m": bounds,
                "bounds_wgs84": geographic_bounds,
            }
        )
    summaries.sort(key=lambda item: item["edge_count"], reverse=True)
    return {
        "definition": "weakly connected components of passenger-allowed edges",
        "component_count": len(summaries),
        "largest_component_edge_count": summaries[0]["edge_count"] if summaries else 0,
        "disconnected_component_count": max(0, len(summaries) - 1),
        "isolated_single_edge_component_count": sum(
            item["edge_count"] == 1 for item in summaries
        ),
        "largest_components": summaries[:20],
        "all_components": summaries,
    }


def _validate_oneway(
    oneway_ways: list[dict[str, Any]],
    edge_way_ids: dict[int, list[Any]],
    *,
    allow_unmapped: bool = False,
) -> dict[str, Any]:
    tested_edges = 0
    mismatched_edges = 0
    unmapped_ways = 0

    for way in oneway_ways:
        way_id = way["way_id"]
        way_edges = edge_way_ids.get(way_id, [])
        if not way_edges:
            unmapped_ways += 1
            continue
        expected_reverse = way["direction"] == "-1"
        for edge in way_edges:
            tested_edges += 1
            if edge.getID().startswith("-") != expected_reverse:
                mismatched_edges += 1

    representation_complete = unmapped_ways == 0
    return {
        "explicit_oneway_way_count": len(oneway_ways),
        "mapped_way_count": len(oneway_ways) - unmapped_ways,
        "unmapped_way_count": unmapped_ways,
        "representation_complete": representation_complete,
        "unmapped_scope_note": (
            "ways without retained edges may be outside the geographic boundary"
            if allow_unmapped and unmapped_ways
            else None
        ),
        "tested_network_edge_count": tested_edges,
        "direction_mismatch_edge_count": mismatched_edges,
        "passed": bool(oneway_ways)
        and (representation_complete or allow_unmapped)
        and tested_edges > 0
        and mismatched_edges == 0,
    }


def _validate_turn_restrictions(
    restrictions: list[dict[str, Any]],
    edge_way_ids: dict[int, list[Any]],
    connections: set[tuple[str, str]],
) -> dict[str, Any]:
    if not restrictions:
        return {
            "input_relation_count": 0,
            "results": [],
            "status": "not_applicable_no_retained_restrictions",
            "passed": True,
        }

    results = []
    for relation in restrictions:
        restriction = relation.get("restriction") or ""
        exceptions = {
            part.strip()
            for part in (relation.get("except") or "").split(";")
            if part.strip()
        }
        item: dict[str, Any] = {
            "relation_id": relation["relation_id"],
            "restriction": restriction,
        }
        if "motorcar" in exceptions:
            item["status"] = "excepts_motorcar_as_tagged_in_osm"
            results.append(item)
            continue
        via_nodes = relation["via_node_ids"]
        if len(via_nodes) != 1 or relation["via_way_ids"]:
            item["status"] = "unsupported_via_geometry"
            results.append(item)
            continue

        via_id = str(via_nodes[0])
        from_edges = [
            edge
            for way_id in relation["from_way_ids"]
            for edge in edge_way_ids.get(way_id, [])
            if edge.getToNode().getID() == via_id
        ]
        to_edges = [
            edge
            for way_id in relation["to_way_ids"]
            for edge in edge_way_ids.get(way_id, [])
            if edge.getFromNode().getID() == via_id
        ]
        if not from_edges or not to_edges:
            item["status"] = "relation_edges_not_mapped"
            results.append(item)
            continue

        pairs = {
            (from_edge.getID(), to_edge.getID())
            for from_edge in from_edges
            for to_edge in to_edges
        }
        present = pairs & connections
        if restriction.startswith("no_"):
            passed = not present
            item["status"] = (
                "forbidden_turn_absent" if passed else "forbidden_turn_is_connected"
            )
        elif restriction.startswith("only_"):
            outgoing = {
                (from_edge.getID(), to_edge_id)
                for from_edge in from_edges
                for from_id, to_edge_id in connections
                if from_id == from_edge.getID()
            }
            passed = bool(present) and outgoing <= pairs
            item["status"] = (
                "only_turn_enforced" if passed else "only_turn_not_enforced"
            )
        else:
            passed = False
            item["status"] = "unknown_restriction_value"
        item["passed"] = passed
        results.append(item)

    status_ok = all(
        item.get("passed", item["status"] == "excepts_motorcar_as_tagged_in_osm")
        for item in results
    )
    return {
        "input_relation_count": len(restrictions),
        "results": results,
        "status": "validated",
        "passed": status_ok and bool(restrictions),
    }


def _validate_signal_connections(
    network_root: ET.Element,
    network: Any | None = None,
    bounds_wgs84: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    node_by_id = (
        {node.getID(): node for node in network.getNodes()}
        if network is not None
        else {}
    )
    signal_logics = {
        logic.get("id", "")
        for logic in network_root.findall("tlLogic")
        if logic.get("id")
    }
    signal_junctions = {
        junction.get("id", "")
        for junction in network_root.findall("junction")
        if junction.get("type") == "traffic_light" and junction.get("id")
    }
    connections_by_signal: dict[str, list[ET.Element]] = defaultdict(list)
    for connection in network_root.findall("connection"):
        signal_id = connection.get("tl")
        if signal_id in signal_logics:
            connections_by_signal[signal_id].append(connection)

    details = []
    for signal_id in sorted(signal_logics):
        connections = connections_by_signal[signal_id]
        item = {
            "signal_id": signal_id,
            "controlled_connection_count": len(connections),
            "controlled_link_indices": sorted(
                {
                    connection.get("linkIndex", "")
                    for connection in connections
                    if connection.get("linkIndex") is not None
                }
            ),
            "incoming_edge_count": len(
                {connection.get("from", "") for connection in connections}
            ),
            "outgoing_edge_count": len(
                {connection.get("to", "") for connection in connections}
            ),
        }
        if signal_id in node_by_id:
            node = node_by_id[signal_id]
            longitude, latitude = network.convertXY2LonLat(*node.getCoord())
            item["position_wgs84"] = {
                "longitude": longitude,
                "latitude": latitude,
            }
            if bounds_wgs84 is not None:
                west, south, east, north = bounds_wgs84
                item["inside_requested_boundary"] = (
                    west <= longitude <= east and south <= latitude <= north
                )
        details.append(item)

    missing_junctions = sorted(signal_logics - signal_junctions)
    missing_connections = sorted(
        signal_id
        for signal_id in signal_logics
        if not connections_by_signal[signal_id]
    )
    unexpected_logic_absence = sorted(signal_junctions - signal_logics)
    applicable = bool(signal_logics or signal_junctions)
    return {
        "status": "validated" if applicable else "not_applicable_no_signals",
        "signal_logic_count": len(signal_logics),
        "signal_junction_count": len(signal_junctions),
        "signals": details,
        "logic_without_signal_junction": missing_junctions,
        "signals_without_controlled_connections": missing_connections,
        "signal_junctions_without_logic": unexpected_logic_absence,
        "passed": (
            not applicable
            or (
                not missing_junctions
                and not missing_connections
                and not unexpected_logic_absence
            )
        ),
    }


def _edge_geometry_statistics(
    network: Any,
    edges: list[Any],
    bounds_wgs84: tuple[float, float, float, float] | None,
) -> dict[str, Any]:
    longitudes = []
    latitudes = []
    outside_vertices = 0
    outside_centers = 0
    vertex_count = 0
    for edge in edges:
        shape = edge.getShape()
        if not shape:
            continue
        center_x = sum(point[0] for point in shape) / len(shape)
        center_y = sum(point[1] for point in shape) / len(shape)
        center_lon, center_lat = network.convertXY2LonLat(center_x, center_y)
        if bounds_wgs84 is not None and not _point_in_bounds(
            center_lon, center_lat, bounds_wgs84
        ):
            outside_centers += 1
        for x, y in shape:
            longitude, latitude = network.convertXY2LonLat(x, y)
            longitudes.append(longitude)
            latitudes.append(latitude)
            vertex_count += 1
            if bounds_wgs84 is not None and not _point_in_bounds(
                longitude, latitude, bounds_wgs84
            ):
                outside_vertices += 1
    bounds = None
    if longitudes:
        bounds = {
            "west": min(longitudes),
            "south": min(latitudes),
            "east": max(longitudes),
            "north": max(latitudes),
        }
    return {
        "observed_vertex_bounds_wgs84": bounds,
        "shape_vertex_count": vertex_count,
        "edge_centers_outside_requested_bounds": outside_centers,
        "vertices_outside_requested_bounds": outside_vertices,
    }


def _point_in_bounds(
    longitude: float,
    latitude: float,
    bounds_wgs84: tuple[float, float, float, float],
) -> bool:
    west, south, east, north = bounds_wgs84
    return west <= longitude <= east and south <= latitude <= north


def _validate_alternative_routes(
    network: Any,
    passenger_edges: list[Any],
    connections: set[tuple[str, str]],
    minimum_separation_m: float,
    bounds_wgs84: tuple[float, float, float, float],
) -> dict[str, Any]:
    scoped_edges = [
        edge
        for edge in passenger_edges
        if _edge_center_in_bounds(network, edge, bounds_wgs84)
    ]
    edge_ids = {edge.getID() for edge in scoped_edges}
    incoming: dict[str, set[str]] = defaultdict(set)
    outgoing: dict[str, set[str]] = defaultdict(set)
    for edge in scoped_edges:
        outgoing[edge.getFromNode().getID()].add(edge.getID())
        incoming[edge.getToNode().getID()].add(edge.getID())

    signals = []
    for node in network.getNodes():
        if node.getType() != "traffic_light":
            continue
        x, y = node.getCoord()
        longitude, latitude = network.convertXY2LonLat(x, y)
        west, south, east, north = bounds_wgs84
        if not (west <= longitude <= east and south <= latitude <= north):
            continue
        signals.append((node.getID(), (x, y)))

    candidates = []
    for (first_id, first_xy), (second_id, second_xy) in itertools.combinations(
        signals, 2
    ):
        separation = math.dist(first_xy, second_xy)
        if separation < minimum_separation_m:
            continue
        candidates.append((separation, first_id, second_id))
    candidates.sort(reverse=True)

    tested_pairs = 0
    passed_pairs = []
    for separation, origin, destination in candidates:
        starts = outgoing.get(origin, set())
        targets = incoming.get(destination, set())
        if not starts or not targets:
            continue
        tested_pairs += 1
        route_count = _edge_disjoint_route_count(
            edge_ids,
            connections,
            starts,
            targets,
        )
        if route_count >= 2:
            passed_pairs.append(
                {
                    "origin_signal_id": origin,
                    "destination_signal_id": destination,
                    "straight_line_separation_m": round(separation, 2),
                    "edge_disjoint_route_count": route_count,
                    "disjointness": "directed SUMO road edges",
                }
            )
            if len(passed_pairs) == 3:
                break

    return {
        "status": "validated" if tested_pairs else "not_applicable_no_signal_pairs",
        "minimum_separation_m": minimum_separation_m,
        "tested_signal_pair_count": tested_pairs,
        "pairs": passed_pairs,
        "passed": bool(passed_pairs),
    }


def _edge_disjoint_route_count(
    edge_ids: set[str],
    connections: set[tuple[str, str]],
    start_edges: set[str],
    target_edges: set[str],
) -> int:
    source = ("source",)
    sink = ("sink",)
    residual: dict[tuple[str, ...], dict[tuple[str, ...], int]] = defaultdict(
        lambda: defaultdict(int)
    )
    adjacency: dict[tuple[str, ...], list[tuple[str, ...]]] = defaultdict(list)

    def add_arc(
        start: tuple[str, ...],
        end: tuple[str, ...],
        capacity: int,
    ) -> None:
        if end not in residual[start]:
            adjacency[start].append(end)
            adjacency[end].append(start)
        residual[start][end] += capacity
        residual[end].setdefault(start, 0)

    for edge_id in edge_ids:
        edge_in = ("in", edge_id)
        edge_out = ("out", edge_id)
        add_arc(edge_in, edge_out, 1)
    for from_edge, to_edge in connections:
        if from_edge in edge_ids and to_edge in edge_ids:
            add_arc(("out", from_edge), ("in", to_edge), 1)
    for edge_id in start_edges & edge_ids:
        add_arc(source, ("in", edge_id), 1)
    for edge_id in target_edges & edge_ids:
        add_arc(("out", edge_id), sink, 1)

    flow = 0
    while flow < 2:
        parents: dict[tuple[str, ...], tuple[str, ...] | None] = {
            source: None
        }
        queue = deque([source])
        while queue and sink not in parents:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if (
                    neighbor not in parents
                    and residual[current][neighbor] > 0
                ):
                    parents[neighbor] = current
                    queue.append(neighbor)
        if sink not in parents:
            break
        current = sink
        while parents[current] is not None:
            previous = parents[current]
            residual[previous][current] -= 1
            residual[current][previous] += 1
            current = previous
        flow += 1
    return flow


def _edge_center_in_bounds(
    network: Any,
    edge: Any,
    bounds_wgs84: tuple[float, float, float, float],
) -> bool:
    shape = edge.getShape()
    if not shape:
        return False
    x = sum(point[0] for point in shape) / len(shape)
    y = sum(point[1] for point in shape) / len(shape)
    longitude, latitude = network.convertXY2LonLat(x, y)
    west, south, east, north = bounds_wgs84
    return west <= longitude <= east and south <= latitude <= north


def _validate_routes(
    network: Any,
    passenger_edges: list[Any],
    duarouter_binary: str,
    network_file: Path,
    output_dir: Path,
    minimum_separation_m: float,
    bounds_wgs84: tuple[float, float, float, float] | None,
) -> tuple[dict[str, Any], list[str]]:
    if not passenger_edges:
        return {"route_count": 0, "routes": [], "passed": False}, [
            "SUMO network contains no passenger-allowed edges"
        ]

    scoped_edges = [
        edge
        for edge in passenger_edges
        if bounds_wgs84 is None or _edge_center_in_bounds(network, edge, bounds_wgs84)
    ]
    shapes = {
        edge.getID(): edge.getShape()
        for edge in scoped_edges
        if edge.getShape()
    }
    centers = {
        edge_id: (
            sum(point[0] for point in shape) / len(shape),
            sum(point[1] for point in shape) / len(shape),
        )
        for edge_id, shape in shapes.items()
    }
    if not centers:
        return {"route_count": 0, "routes": [], "passed": False}, [
            "SUMO network has no edge geometry for spatial route selection"
        ]

    min_x = min(point[0] for point in centers.values())
    max_x = max(point[0] for point in centers.values())
    min_y = min(point[1] for point in centers.values())
    max_y = max(point[1] for point in centers.values())
    mid_x = (min_x + max_x) / 2
    mid_y = (min_y + max_y) / 2
    targets = [
        (min_x, min_y),
        (min_x, max_y),
        (max_x, min_y),
        (max_x, max_y),
        (min_x, mid_y),
        (max_x, mid_y),
        (mid_x, min_y),
        (mid_x, max_y),
    ]
    by_id = {edge.getID(): edge for edge in scoped_edges}
    anchors = []
    for target in targets:
        nearest = min(
            centers,
            key=lambda edge_id: math.dist(centers[edge_id], target),
        )
        if nearest not in anchors:
            anchors.append(nearest)

    candidates = []
    for first_id, second_id in itertools.combinations(anchors, 2):
        separation = math.dist(centers[first_id], centers[second_id])
        if separation >= minimum_separation_m:
            candidates.append((separation, first_id, second_id))
    candidates.sort(reverse=True)

    selected = []
    for separation, from_id, to_id in candidates:
        result = network.getShortestPath(
            by_id[from_id], by_id[to_id], vClass="passenger"
        )
        if result is None or not result[0]:
            continue
        selected.append(
            {
                "from_edge": from_id,
                "to_edge": to_id,
                "straight_line_separation_m": round(separation, 2),
                "path_edge_count": len(result[0]),
                "path_length_m": round(
                    sum(edge.getLength() for edge in result[0]), 2
                ),
            }
        )
        if len(selected) == 3:
            break

    if len(selected) < 3:
        return {
            "minimum_separation_m": minimum_separation_m,
            "route_count": len(selected),
            "routes": selected,
            "passed": False,
        }, [
            f"only {len(selected)} passenger routes found with at least "
            f"{minimum_separation_m:g} m endpoint separation"
        ]

    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="aura-route-check-", dir=output_dir) as td:
        trips_file = Path(td) / "route-validation.trips.xml"
        routes_file = Path(td) / "route-validation.rou.xml"
        trips = ET.Element("routes")
        ET.SubElement(
            trips,
            "vType",
            {"id": "aura-passenger", "vClass": "passenger"},
        )
        for index, route in enumerate(selected):
            ET.SubElement(
                trips,
                "trip",
                {
                    "id": f"validation-{index}",
                    "depart": str(index),
                    "from": route["from_edge"],
                    "to": route["to_edge"],
                    "type": "aura-passenger",
                },
            )
        ET.ElementTree(trips).write(
            trips_file, encoding="utf-8", xml_declaration=True
        )
        routed = subprocess.run(
            [
                duarouter_binary,
                "--net-file",
                str(network_file),
                "--route-files",
                str(trips_file),
                "--output-file",
                str(routes_file),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        warnings.extend(_warning_lines(routed.stdout + routed.stderr))
        route_count = 0
        if routes_file.is_file():
            route_root = ET.parse(routes_file).getroot()
            route_count = len(route_root.findall("vehicle"))
        for route in selected:
            route["duarouter_passed"] = routed.returncode == 0
        passed = routed.returncode == 0 and route_count == len(selected)
        return {
            "minimum_separation_m": minimum_separation_m,
            "route_count": route_count,
            "expected_route_count": len(selected),
            "routes": selected,
            "duarouter_return_code": routed.returncode,
            "passed": passed,
        }, warnings


def _warning_lines(output: str) -> list[str]:
    return [
        line.strip()
        for line in output.splitlines()
        if re.search(r"\b(warning|error)\b", line, re.IGNORECASE)
    ]
