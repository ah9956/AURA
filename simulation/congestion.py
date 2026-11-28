from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from simulation.road_network import NetworkEdge
from simulation.vehicle_monitor import VehicleTelemetry


class CongestionLevel(StrEnum):
    FREE_FLOW = "free_flow"
    MODERATE = "moderate"
    HEAVY = "heavy"
    SEVERE = "severe"


@dataclass(frozen=True)
class CongestionSegment:
    edge_id: str
    road_name: str | None
    level: CongestionLevel
    vehicle_count: int
    average_speed_mps: float
    average_waiting_time_s: float
    stopped_vehicle_count: int
    density_vehicles_per_km_lane: float


def measure_congestion(
    vehicles: tuple[VehicleTelemetry, ...],
    edges: dict[str, NetworkEdge],
) -> tuple[CongestionSegment, ...]:
    by_edge: dict[str, list[VehicleTelemetry]] = {}
    for vehicle in vehicles:
        if vehicle.road_id in edges:
            by_edge.setdefault(vehicle.road_id, []).append(vehicle)

    segments: list[CongestionSegment] = []
    for edge_id, edge_vehicles in by_edge.items():
        edge = edges[edge_id]
        vehicle_count = len(edge_vehicles)
        average_speed = sum(vehicle.speed_mps for vehicle in edge_vehicles) / vehicle_count
        average_waiting = (
            sum(vehicle.waiting_time_s for vehicle in edge_vehicles) / vehicle_count
        )
        stopped_count = sum(vehicle.speed_mps <= 0.1 for vehicle in edge_vehicles)
        density = vehicle_count / (edge.length_m / 1000 * len(edge.lanes))
        speed_ratio = average_speed / edge.speed_limit_mps
        level = classify_congestion(
            speed_ratio=speed_ratio,
            density_vehicles_per_km_lane=density,
            average_waiting_time_s=average_waiting,
            stopped_vehicle_count=stopped_count,
        )
        segments.append(
            CongestionSegment(
                edge_id=edge_id,
                road_name=edge.road_name,
                level=level,
                vehicle_count=vehicle_count,
                average_speed_mps=average_speed,
                average_waiting_time_s=average_waiting,
                stopped_vehicle_count=stopped_count,
                density_vehicles_per_km_lane=density,
            )
        )

    rank = {
        CongestionLevel.SEVERE: 0,
        CongestionLevel.HEAVY: 1,
        CongestionLevel.MODERATE: 2,
        CongestionLevel.FREE_FLOW: 3,
    }
    return tuple(
        sorted(
            segments,
            key=lambda segment: (
                rank[segment.level],
                -segment.stopped_vehicle_count,
                -segment.average_waiting_time_s,
                segment.average_speed_mps,
            ),
        )
    )


def classify_congestion(
    *,
    speed_ratio: float,
    density_vehicles_per_km_lane: float,
    average_waiting_time_s: float,
    stopped_vehicle_count: int,
) -> CongestionLevel:
    if (
        speed_ratio < 0.25
        or density_vehicles_per_km_lane >= 80
        or average_waiting_time_s >= 60
        or stopped_vehicle_count >= 10
    ):
        return CongestionLevel.SEVERE
    if (
        speed_ratio < 0.5
        or density_vehicles_per_km_lane >= 40
        or average_waiting_time_s >= 30
        or stopped_vehicle_count >= 5
    ):
        return CongestionLevel.HEAVY
    if (
        speed_ratio < 0.75
        or density_vehicles_per_km_lane >= 20
        or average_waiting_time_s >= 10
        or stopped_vehicle_count >= 2
    ):
        return CongestionLevel.MODERATE
    return CongestionLevel.FREE_FLOW
