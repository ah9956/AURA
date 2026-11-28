from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from simulation.protocols import TraCIConnection
from simulation.road_network import NetworkEdge

INCIDENT_SPEED_LIMIT_MPS = 1.0


class IncidentRequestError(ValueError):
    """Raised when a requested road obstruction cannot be applied."""


@dataclass(frozen=True)
class ActiveRoadIncident:
    incident_id: str
    edge_id: str
    reported_at: datetime
    started_at_simulation_time: float
    speed_limit_mps: float
    original_lane_speeds: tuple[tuple[str, float], ...]


class IncidentManager:
    def __init__(self) -> None:
        self._active: dict[str, ActiveRoadIncident] = {}

    @property
    def active_incidents(self) -> tuple[ActiveRoadIncident, ...]:
        return tuple(self._active.values())

    def activate(
        self,
        connection: TraCIConnection,
        edges: dict[str, NetworkEdge],
        edge_id: str,
        simulation_time: float,
    ) -> ActiveRoadIncident:
        if edge_id not in edges:
            raise IncidentRequestError(f"unknown SUMO road edge: {edge_id}")
        if edge_id in self._active:
            raise IncidentRequestError(f"road obstruction is already active on {edge_id}")

        edge = edges[edge_id]
        original_speeds = tuple(
            (lane.lane_id, connection.lane.getMaxSpeed(lane.lane_id))
            for lane in edge.lanes
        )
        for lane_id, _ in original_speeds:
            connection.lane.setMaxSpeed(lane_id, INCIDENT_SPEED_LIMIT_MPS)

        incident = ActiveRoadIncident(
            incident_id=f"sim-{uuid4().hex}",
            edge_id=edge_id,
            reported_at=datetime.now(UTC),
            started_at_simulation_time=simulation_time,
            speed_limit_mps=INCIDENT_SPEED_LIMIT_MPS,
            original_lane_speeds=original_speeds,
        )
        self._active[edge_id] = incident
        return incident

    def clear(
        self,
        connection: TraCIConnection,
        edge_id: str,
    ) -> ActiveRoadIncident:
        incident = self._active.get(edge_id)
        if incident is None:
            raise IncidentRequestError(f"no active road obstruction on {edge_id}")
        for lane_id, speed_mps in incident.original_lane_speeds:
            connection.lane.setMaxSpeed(lane_id, speed_mps)
        del self._active[edge_id]
        return incident
