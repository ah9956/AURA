from typing import Literal

from pydantic import Field

from backend.app.schemas.common import ContractModel
from backend.app.schemas.incident import Incident
from backend.app.schemas.priority import (
    PriorityRequestResponse,
    PriorityRouteOptionResponse,
)
from simulation.adaptive_signal_controller import ControlMode
from simulation.congestion import CongestionLevel


class SignalControlModeRequest(ContractModel):
    mode: ControlMode


class SignalDecisionResponse(ContractModel):
    signal_id: str
    phase_index: int = Field(ge=0)
    queue_vehicles: int = Field(ge=0)
    other_approach_queue_vehicles: int = Field(ge=0)
    green_duration_s: float = Field(gt=0)
    simulation_time: float = Field(ge=0)
    reason: str


class CongestionSegmentResponse(ContractModel):
    edge_id: str
    road_name: str | None
    level: CongestionLevel
    vehicle_count: int = Field(ge=1)
    average_speed_mps: float = Field(ge=0)
    average_waiting_time_s: float = Field(ge=0)
    stopped_vehicle_count: int = Field(ge=0)
    density_vehicles_per_km_lane: float = Field(ge=0)


class SimulationIncidentRequest(ContractModel):
    edge_id: str = Field(min_length=1)


class SimulationIncidentResponse(ContractModel):
    incident: Incident
    edge_id: str
    speed_restriction_mps: float = Field(gt=0)
    started_at_simulation_time: float = Field(ge=0)


class RouteAlternativesRequest(ContractModel):
    from_edge: str = Field(min_length=1)
    to_edge: str = Field(min_length=1)
    limit: int = Field(default=2, ge=1, le=3)


class RouteRecommendationResponse(ContractModel):
    route_id: str
    edge_ids: tuple[str, ...] = Field(min_length=1)
    distance_m: float = Field(gt=0)
    estimated_travel_time_s: float = Field(gt=0)
    observed_edge_count: int = Field(ge=0)
    status: Literal["calculated_not_driven"] = "calculated_not_driven"


class RouteAlternativesResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    simulation_time: float = Field(ge=0)
    from_edge: str
    to_edge: str
    routes: tuple[RouteRecommendationResponse, ...]
    methodology: str


class TrafficIntelligenceResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    available: bool
    unavailable_reason: str | None = None
    simulation_time: float = Field(ge=0)
    control_mode: ControlMode
    supported_signal_ids: tuple[str, ...]
    last_signal_decision: SignalDecisionResponse | None = None
    congestion_segments: tuple[CongestionSegmentResponse, ...]
    active_incidents: tuple[SimulationIncidentResponse, ...]
    priority_requests: tuple[PriorityRequestResponse, ...] = ()
    priority_route_options: tuple[PriorityRouteOptionResponse, ...] = ()
