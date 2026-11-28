from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


class RoadNetworkUnavailableError(RuntimeError):
    """Raised when a SUMO road network cannot be read for intelligence features."""


@dataclass(frozen=True)
class NetworkLane:
    lane_id: str
    speed_mps: float
    length_m: float
    passenger_allowed: bool = True


@dataclass(frozen=True)
class NetworkEdge:
    edge_id: str
    lanes: tuple[NetworkLane, ...]
    length_m: float
    speed_limit_mps: float
    road_name: str | None


@dataclass(frozen=True)
class SignalPhaseDefinition:
    duration_s: float
    state: str


@dataclass(frozen=True)
class SignalConnection:
    signal_id: str
    link_index: int
    from_edge: str
    to_edge: str
    from_lane: str
    to_lane: str


@dataclass(frozen=True)
class RoadNetwork:
    edges: dict[str, NetworkEdge]
    adjacency: dict[str, tuple[str, ...]]
    signal_programs: dict[str, dict[str, tuple[SignalPhaseDefinition, ...]]]
    passenger_edges: frozenset[str]
    signal_connections: tuple[SignalConnection, ...] = ()


@lru_cache(maxsize=4)
def load_road_network(network_file: str) -> RoadNetwork:
    edges: dict[str, NetworkEdge] = {}
    connections: set[tuple[str, str, int, int]] = set()
    signal_connections: set[SignalConnection] = set()
    signal_programs: dict[str, dict[str, tuple[SignalPhaseDefinition, ...]]] = {}

    try:
        for _, element in ET.iterparse(network_file, events=("end",)):
            if element.tag == "edge":
                edge_id = element.get("id")
                if edge_id and element.get("function") != "internal":
                    lanes = tuple(
                        NetworkLane(
                            lane_id=lane_id,
                            speed_mps=float(lane.get("speed", "0")),
                            length_m=float(lane.get("length", "0")),
                            passenger_allowed=_lane_allows_passenger(lane),
                        )
                        for lane in element.findall("lane")
                        if (lane_id := lane.get("id"))
                    )
                    if lanes:
                        edge_length = float(element.get("length", "0"))
                        if edge_length <= 0:
                            edge_length = max(lane.length_m for lane in lanes)
                        speeds = [lane.speed_mps for lane in lanes if lane.speed_mps > 0]
                        if edge_length > 0 and speeds:
                            edges[edge_id] = NetworkEdge(
                                edge_id=edge_id,
                                lanes=lanes,
                                length_m=edge_length,
                                speed_limit_mps=min(speeds),
                                road_name=element.get("name"),
                            )
                element.clear()
            elif element.tag == "connection":
                source = element.get("from")
                destination = element.get("to")
                if source and destination:
                    from_lane = int(element.get("fromLane", "0"))
                    to_lane = int(element.get("toLane", "0"))
                    connections.add(
                        (
                            source,
                            destination,
                            from_lane,
                            to_lane,
                        )
                    )
                    signal_id = element.get("tl")
                    link_index = element.get("linkIndex")
                    if signal_id is not None and link_index is not None:
                        signal_connections.add(
                            SignalConnection(
                                signal_id=signal_id,
                                link_index=int(link_index),
                                from_edge=source,
                                to_edge=destination,
                                from_lane=f"{source}_{from_lane}",
                                to_lane=f"{destination}_{to_lane}",
                            )
                        )
                element.clear()
            elif element.tag == "tlLogic":
                signal_id = element.get("id")
                program_id = element.get("programID")
                phases = tuple(
                    SignalPhaseDefinition(
                        duration_s=float(phase.attrib["duration"]),
                        state=phase.attrib["state"],
                    )
                    for phase in element.findall("phase")
                )
                if signal_id and program_id and phases:
                    signal_programs.setdefault(signal_id, {})[program_id] = phases
                element.clear()
    except (OSError, ET.ParseError, ValueError, KeyError) as error:
        raise RoadNetworkUnavailableError(
            f"could not parse SUMO network intelligence metadata: {network_file}"
        ) from error

    passenger_edges = frozenset(
        edge_id
        for edge_id, edge in edges.items()
        if any(lane.passenger_allowed for lane in edge.lanes)
    )
    adjacency: dict[str, set[str]] = {edge_id: set() for edge_id in passenger_edges}
    for source, destination, from_lane, to_lane in connections:
        if source not in passenger_edges or destination not in passenger_edges:
            continue
        source_lanes = edges[source].lanes
        destination_lanes = edges[destination].lanes
        if from_lane >= len(source_lanes) or to_lane >= len(destination_lanes):
            continue
        if source_lanes[from_lane].passenger_allowed and destination_lanes[
            to_lane
        ].passenger_allowed:
            adjacency[source].add(destination)

    if not edges:
        raise RoadNetworkUnavailableError(
            f"SUMO network contains no usable road edges: {network_file}"
        )

    return RoadNetwork(
        edges=edges,
        adjacency={
            edge_id: tuple(sorted(neighbors))
            for edge_id, neighbors in adjacency.items()
        },
        signal_programs=signal_programs,
        passenger_edges=passenger_edges,
        signal_connections=tuple(
            sorted(
                signal_connections,
                key=lambda item: (
                    item.signal_id,
                    item.link_index,
                    item.from_lane,
                    item.to_lane,
                ),
            )
        ),
    )


def network_path_key(network_file: Path) -> str:
    return str(network_file.resolve())


def _lane_allows_passenger(lane: ET.Element) -> bool:
    allowed = set(lane.get("allow", "").split())
    if allowed:
        return "passenger" in allowed or "all" in allowed
    disallowed = set(lane.get("disallow", "").split())
    return "passenger" not in disallowed and "all" not in disallowed
