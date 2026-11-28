from enum import StrEnum

from pydantic import Field

from backend.app.schemas.common import AwareDatetime, ContractModel, GeoPoint


class ObservationSource(StrEnum):
    SIMULATION = "simulation"
    CAMERA = "camera"
    EXTERNAL = "external"


class VehicleType(StrEnum):
    UNKNOWN = "unknown"
    CAR = "car"
    BUS = "bus"
    TRUCK = "truck"
    MOTORCYCLE = "motorcycle"
    BICYCLE = "bicycle"
    PEDESTRIAN = "pedestrian"
    EMERGENCY = "emergency"


class VehicleState(ContractModel):
    vehicle_id: str = Field(min_length=1)
    vehicle_type: VehicleType
    position: GeoPoint
    speed_mps: float = Field(ge=0)
    heading_degrees: float = Field(ge=0, lt=360)


class TrafficObservation(ContractModel):
    observation_id: str = Field(min_length=1)
    source: ObservationSource
    source_id: str = Field(min_length=1)
    observed_at: AwareDatetime
    confidence: float = Field(ge=0, le=1)
    provenance: dict[str, str] = Field(default_factory=dict)
    location: GeoPoint
    vehicles: tuple[VehicleState, ...] = ()
