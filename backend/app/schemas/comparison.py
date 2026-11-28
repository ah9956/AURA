from typing import Literal

from pydantic import Field

from backend.app.schemas.common import ContractModel


class ComparisonRequest(ContractModel):
    demand_level: Literal["low", "medium", "high"]


class ComparisonConditions(ContractModel):
    scenario: Literal["islamabad_pilot"] = "islamabad_pilot"
    demand_level: Literal["low", "medium", "high"]
    network: str
    simulation_duration_seconds: float = Field(gt=0)
    step_length_seconds: float = Field(gt=0)
    simulation_seed: int
    scheduled_vehicles: int = Field(ge=0)
    adaptive_signal_ids: tuple[str, ...]
    traffic_is_synthetic: Literal[True] = True


class ComparisonRunResult(ContractModel):
    simulation_duration_seconds: float = Field(gt=0)
    simulation_seed: int
    scheduled_vehicles: int = Field(ge=0)
    departed_vehicles: int = Field(ge=0)
    arrived_vehicles: int = Field(ge=0)
    still_running_at_end: int = Field(ge=0)
    not_departed_at_end: int = Field(ge=0)
    vehicle_completion_status: Literal["all_arrived", "incomplete"]
    average_waiting_time_seconds: float | None = Field(default=None, ge=0)
    average_travel_time_seconds: float | None = Field(default=None, ge=0)
    average_speed_kmh: float | None = Field(default=None, ge=0)
    average_queue_length_meters: float | None = Field(default=None, ge=0)
    maximum_queue_length_meters: float | None = Field(default=None, ge=0)


class MetricComparison(ContractModel):
    metric: Literal[
        "average_waiting_time_seconds",
        "average_travel_time_seconds",
        "average_speed_kmh",
        "arrived_vehicles",
        "average_queue_length_meters",
        "maximum_queue_length_meters",
    ]
    label: str
    unit: str
    fixed_time: float | None
    adaptive: float | None
    absolute_difference: float | None
    percent_difference: float | None


class FixedAdaptiveComparisonResponse(ContractModel):
    source: Literal["simulation"] = "simulation"
    run_id: str
    conditions: ComparisonConditions
    fixed_time: ComparisonRunResult
    adaptive: ComparisonRunResult
    metrics: tuple[MetricComparison, ...]
    difference_definition: Literal["adaptive_minus_fixed_time"] = (
        "adaptive_minus_fixed_time"
    )
    methodology: str
