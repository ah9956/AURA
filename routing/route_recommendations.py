from __future__ import annotations

import heapq
from dataclasses import dataclass

from simulation.road_network import RoadNetwork, SignalConnection


@dataclass(frozen=True)
class RouteRecommendation:
    edge_ids: tuple[str, ...]
    distance_m: float
    estimated_travel_time_s: float
    observed_edge_count: int


@dataclass(frozen=True)
class SignalRouteRecommendation:
    recommendation: RouteRecommendation
    signal_id: str
    signal_from_edge: str
    signal_to_edge: str
    signal_from_lane: str
    signal_to_lane: str
    signal_link_index: int
    signal_route_index: int


def recommend_routes(
    network: RoadNetwork,
    *,
    from_edge: str,
    to_edge: str,
    observed_speeds: dict[str, float],
    excluded_edges: set[str],
    limit: int = 2,
) -> tuple[RouteRecommendation, ...]:
    if from_edge not in network.edges:
        raise ValueError(f"unknown SUMO origin edge: {from_edge}")
    if from_edge not in network.passenger_edges:
        raise ValueError(
            f"origin edge is not accessible to passenger vehicles: {from_edge}"
        )
    if to_edge not in network.edges:
        raise ValueError(f"unknown SUMO destination edge: {to_edge}")
    if to_edge not in network.passenger_edges:
        raise ValueError(
            f"destination edge is not accessible to passenger vehicles: {to_edge}"
        )
    if limit < 1 or limit > 3:
        raise ValueError("route limit must be between 1 and 3")

    blocked = excluded_edges
    first_path = _shortest_path(
        network,
        from_edge,
        to_edge,
        observed_speeds,
        blocked,
    )
    if first_path is None:
        raise ValueError("no connected route is available between the selected edges")

    paths = [first_path]
    if limit > 1:
        candidates = []
        for edge_id in first_path[1:-1]:
            alternative = _shortest_path(
                network,
                from_edge,
                to_edge,
                observed_speeds,
                blocked | {edge_id},
            )
            if alternative and alternative not in paths:
                candidates.append(alternative)
        if candidates:
            paths.append(
                min(
                    candidates,
                    key=lambda path: _path_cost(network, path, observed_speeds),
                )
            )

    return tuple(
        _recommendation(network, path, observed_speeds) for path in paths[:limit]
    )


def recommend_route_through_signal(
    network: RoadNetwork,
    *,
    from_edge: str,
    to_edge: str,
    signal_id: str,
    observed_speeds: dict[str, float],
    excluded_edges: set[str],
) -> SignalRouteRecommendation:
    _validate_endpoints(network, from_edge, to_edge)
    blocked = excluded_edges
    candidates: list[SignalRouteRecommendation] = []
    for movement in _protected_movements(network, signal_id):
        prefix = _shortest_path(
            network,
            from_edge,
            movement.from_edge,
            observed_speeds,
            blocked,
        )
        suffix = _shortest_path(
            network,
            movement.to_edge,
            to_edge,
            observed_speeds,
            blocked,
        )
        if prefix is None or suffix is None:
            continue
        path = (*prefix, *suffix)
        movement_index = next(
            (
                index
                for index in range(len(path) - 1)
                if path[index] == movement.from_edge
                and path[index + 1] == movement.to_edge
            ),
            None,
        )
        if movement_index is None:
            continue
        candidates.append(
            SignalRouteRecommendation(
                recommendation=_recommendation(network, path, observed_speeds),
                signal_id=signal_id,
                signal_from_edge=movement.from_edge,
                signal_to_edge=movement.to_edge,
                signal_from_lane=movement.from_lane,
                signal_to_lane=movement.to_lane,
                signal_link_index=movement.link_index,
                signal_route_index=movement_index,
            )
        )

    if not candidates:
        raise ValueError(
            f"no passenger-accessible route through supported signal {signal_id} "
            "is available between the selected edges"
        )
    return min(
        candidates,
        key=lambda route: (
            route.recommendation.estimated_travel_time_s,
            route.recommendation.distance_m,
            route.signal_link_index,
        ),
    )


def build_priority_route_options(
    network: RoadNetwork,
    *,
    signal_id: str,
    limit: int = 6,
    minimum_distance_m: float = 400.0,
) -> tuple[SignalRouteRecommendation, ...]:
    candidates: dict[tuple[str, ...], SignalRouteRecommendation] = {}
    seen_movements: set[tuple[str, str]] = set()
    for movement in _protected_movements(network, signal_id):
        movement_key = (movement.from_edge, movement.to_edge)
        if movement_key in seen_movements:
            continue
        seen_movements.add(movement_key)
        distances, previous = _shortest_paths(
            network,
            movement.to_edge,
            {},
            set(),
        )
        movement_candidates: list[SignalRouteRecommendation] = []
        for destination in distances:
            suffix = _restore_path(previous, movement.to_edge, destination)
            path = (movement.from_edge, *suffix)
            recommendation = _recommendation(network, path, {})
            if recommendation.distance_m < minimum_distance_m:
                continue
            movement_candidates.append(
                SignalRouteRecommendation(
                    recommendation=recommendation,
                    signal_id=signal_id,
                    signal_from_edge=movement.from_edge,
                    signal_to_edge=movement.to_edge,
                    signal_from_lane=movement.from_lane,
                    signal_to_lane=movement.to_lane,
                    signal_link_index=movement.link_index,
                    signal_route_index=0,
                )
            )
        if movement_candidates:
            best_for_movement = min(
                movement_candidates,
                key=lambda route: (
                    abs(route.recommendation.distance_m - 800.0),
                    route.recommendation.estimated_travel_time_s,
                ),
            )
            candidates.setdefault(
                best_for_movement.recommendation.edge_ids,
                best_for_movement,
            )

    return tuple(
        sorted(
            candidates.values(),
            key=lambda route: (
                route.recommendation.estimated_travel_time_s,
                route.recommendation.distance_m,
            ),
        )[:limit]
    )


def _shortest_path(
    network: RoadNetwork,
    start: str,
    destination: str,
    observed_speeds: dict[str, float],
    blocked: set[str],
) -> tuple[str, ...] | None:
    distances, previous = _shortest_paths(
        network,
        start,
        observed_speeds,
        blocked,
    )
    if destination not in distances:
        return None
    return _restore_path(previous, start, destination)


def _shortest_paths(
    network: RoadNetwork,
    start: str,
    observed_speeds: dict[str, float],
    blocked: set[str],
) -> tuple[dict[str, float], dict[str, str]]:
    if start not in network.edges or start in blocked:
        return {}, {}

    distances = {start: _edge_cost(network, start, observed_speeds)}
    previous: dict[str, str] = {}
    queue = [(distances[start], start)]
    while queue:
        distance, edge_id = heapq.heappop(queue)
        if distance != distances.get(edge_id):
            continue
        for neighbor in network.adjacency[edge_id]:
            if neighbor in blocked:
                continue
            candidate_distance = distance + _edge_cost(
                network,
                neighbor,
                observed_speeds,
            )
            if candidate_distance < distances.get(neighbor, float("inf")):
                distances[neighbor] = candidate_distance
                previous[neighbor] = edge_id
                heapq.heappush(queue, (candidate_distance, neighbor))
    return distances, previous


def _restore_path(
    previous: dict[str, str],
    start: str,
    destination: str,
) -> tuple[str, ...]:
    path = [destination]
    while path[-1] != start:
        path.append(previous[path[-1]])
    return tuple(reversed(path))


def _validate_endpoints(network: RoadNetwork, from_edge: str, to_edge: str) -> None:
    if from_edge not in network.edges:
        raise ValueError(f"unknown SUMO origin edge: {from_edge}")
    if from_edge not in network.passenger_edges:
        raise ValueError(
            f"origin edge is not accessible to passenger vehicles: {from_edge}"
        )
    if to_edge not in network.edges:
        raise ValueError(f"unknown SUMO destination edge: {to_edge}")
    if to_edge not in network.passenger_edges:
        raise ValueError(
            f"destination edge is not accessible to passenger vehicles: {to_edge}"
        )


def _protected_movements(
    network: RoadNetwork,
    signal_id: str,
) -> tuple[SignalConnection, ...]:
    programs = network.signal_programs.get(signal_id, {})
    return tuple(
        movement
        for movement in network.signal_connections
        if movement.signal_id == signal_id
        and any(
            movement.link_index < len(phase.state)
            and phase.state[movement.link_index] == "G"
            for phases in programs.values()
            for phase in phases
        )
    )


def _edge_cost(
    network: RoadNetwork,
    edge_id: str,
    observed_speeds: dict[str, float],
) -> float:
    edge = network.edges[edge_id]
    speed = observed_speeds.get(edge_id, edge.speed_limit_mps)
    return edge.length_m / max(0.1, speed)


def _path_cost(
    network: RoadNetwork,
    path: tuple[str, ...],
    observed_speeds: dict[str, float],
) -> float:
    return sum(_edge_cost(network, edge_id, observed_speeds) for edge_id in path)


def _recommendation(
    network: RoadNetwork,
    path: tuple[str, ...],
    observed_speeds: dict[str, float],
) -> RouteRecommendation:
    return RouteRecommendation(
        edge_ids=path,
        distance_m=sum(network.edges[edge_id].length_m for edge_id in path),
        estimated_travel_time_s=_path_cost(network, path, observed_speeds),
        observed_edge_count=sum(edge_id in observed_speeds for edge_id in path),
    )
