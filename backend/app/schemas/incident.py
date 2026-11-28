from enum import StrEnum

from pydantic import Field

from backend.app.schemas.common import AwareDatetime, ContractModel, GeoPoint
from backend.app.schemas.traffic import ObservationSource


class IncidentSeverity(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class IncidentStatus(StrEnum):
    REPORTED = "reported"
    CONFIRMED = "confirmed"
    RESOLVED = "resolved"


class Incident(ContractModel):
    incident_id: str = Field(min_length=1)
    incident_type: str = Field(min_length=1)
    severity: IncidentSeverity
    status: IncidentStatus
    location: GeoPoint
    reported_at: AwareDatetime
    source: ObservationSource
    source_id: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    provenance: dict[str, str] = Field(default_factory=dict)
