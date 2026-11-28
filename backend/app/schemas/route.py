from enum import StrEnum

from pydantic import Field

from backend.app.schemas.common import AwareDatetime, ContractModel, GeoPoint


class RouteSource(StrEnum):
    SIMULATION = "simulation"
    EXTERNAL = "external"
    OPERATOR = "operator"


class Route(ContractModel):
    route_id: str = Field(min_length=1)
    waypoints: tuple[GeoPoint, ...] = Field(min_length=2)
    distance_m: float = Field(gt=0)
    estimated_duration_s: float = Field(gt=0)
    created_at: AwareDatetime
    source: RouteSource
    provenance: dict[str, str] = Field(default_factory=dict)
