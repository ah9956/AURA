from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from backend.app.schemas.common import ContractModel
from backend.app.schemas.intelligence import TrafficIntelligenceResponse

SimulationScenarioId = Literal["synthetic", "islamabad_pilot"]
SimulationDemandLevel = Literal["low", "medium", "high"]


class SimulationStatusResponse(ContractModel):
    running: bool
    simulation_time: float | None
    step_length: float = Field(gt=0)
    gui: bool
    network_projection: str | None
    scenario: SimulationScenarioId = "synthetic"
    demand_level: SimulationDemandLevel | None = None


class SimulationStartRequest(ContractModel):
    use_gui: bool = False
    scenario: SimulationScenarioId = "synthetic"
    demand_level: SimulationDemandLevel | None = None

    @model_validator(mode="after")
    def validate_demand_level(self) -> SimulationStartRequest:
        if self.scenario == "islamabad_pilot" and self.demand_level is None:
            raise ValueError("islamabad_pilot requires a demand_level")
        if self.scenario == "synthetic" and self.demand_level is not None:
            raise ValueError("demand_level is only valid for islamabad_pilot")
        return self


class SimulationStepRequest(ContractModel):
    steps: int = Field(default=1, strict=True, gt=0, le=1000)


class SimulationStepResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    steps_advanced: int = Field(gt=0)
    simulation_time: float = Field(ge=0)


class SimulationVehicleResponse(ContractModel):
    vehicle_id: str
    x: float
    y: float
    speed_mps: float = Field(ge=0)
    road_id: str
    longitude: float | None = Field(default=None, ge=-180, le=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    heading_degrees: float = Field(ge=0, le=360)
    vehicle_type: str
    waiting_time_s: float = Field(ge=0)


class SimulationVehiclesResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    simulation_time: float = Field(ge=0)
    network_projection: str | None
    vehicles: tuple[SimulationVehicleResponse, ...]


class SimulationTrafficLightResponse(ContractModel):
    traffic_light_id: str
    x: float
    y: float
    longitude: float | None = Field(default=None, ge=-180, le=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    phase_index: int = Field(ge=0)
    state: str
    program_id: str
    phase_duration_s: float = Field(ge=0)
    next_switch_time_s: float = Field(ge=0)
    phase_remaining_s: float = Field(ge=0)
    controlled_links: tuple[tuple[tuple[str, str, str], ...], ...]


class SimulationTrafficLightsResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    simulation_time: float = Field(ge=0)
    traffic_lights: tuple[SimulationTrafficLightResponse, ...]


class SimulationLaneQueueResponse(ContractModel):
    lane_id: str
    halting_vehicle_count: int = Field(ge=0)


class SimulationMetricsResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    simulation_time: float = Field(ge=0)
    running_vehicle_count: int = Field(ge=0)
    departed_vehicle_count: int = Field(ge=0)
    arrived_vehicle_count: int = Field(ge=0)
    average_speed_mps: float | None = Field(default=None, ge=0)
    average_waiting_time_s: float | None = Field(default=None, ge=0)
    total_waiting_time_s: float = Field(ge=0)
    signal_approach_queued_vehicles: int = Field(ge=0)
    signal_approach_queues: tuple[SimulationLaneQueueResponse, ...]


class SimulationScenarioResponse(ContractModel):
    scenario_id: SimulationScenarioId
    name: str
    available: bool
    demand_levels: tuple[SimulationDemandLevel, ...]
    default_demand_level: SimulationDemandLevel | None


class SimulationScenariosResponse(ContractModel):
    scenarios: tuple[SimulationScenarioResponse, ...]


class SimulationUpdateMessage(ContractModel):
    type: Literal["simulation_update"] = "simulation_update"
    source: Literal["simulation"] = "simulation"
    scenario: SimulationScenarioId
    demand_level: SimulationDemandLevel | None
    simulation_time: float = Field(ge=0)
    vehicles: tuple[SimulationVehicleResponse, ...]
    traffic_lights: tuple[SimulationTrafficLightResponse, ...]
    metrics: SimulationMetricsResponse
    intelligence: TrafficIntelligenceResponse


class SimulationStreamErrorMessage(ContractModel):
    type: Literal["error"] = "error"
    detail: str
