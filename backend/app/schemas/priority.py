from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from backend.app.schemas.common import AwareDatetime, ContractModel


class PriorityRequestType(StrEnum):
    AMBULANCE = "ambulance"
    VIP = "vip"


class PriorityStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    REVOKED = "revoked"


class PriorityRequest(ContractModel):
    request_id: str = Field(min_length=1)
    request_type: PriorityRequestType
    requester_id: str = Field(min_length=1)
    authorization_status: PriorityStatus
    requested_at: AwareDatetime
    reviewed_by: str | None = None
    reviewed_at: AwareDatetime | None = None
    priority_active: bool = False

    @model_validator(mode="after")
    def validate_authorization(self) -> "PriorityRequest":
        if (self.reviewed_by is None) != (self.reviewed_at is None):
            raise ValueError("reviewer and review timestamp must be provided together")
        if self.authorization_status is PriorityStatus.APPROVED:
            if self.reviewed_by is None or self.reviewed_at is None:
                raise ValueError("approved requests require reviewer metadata")
        if self.priority_active and not self.can_activate_priority:
            raise ValueError("priority can only be active for an approved request")
        return self

    @property
    def can_activate_priority(self) -> bool:
        return (
            self.authorization_status is PriorityStatus.APPROVED
            and self.reviewed_by is not None
            and self.reviewed_at is not None
        )

    def activate_priority(self) -> "PriorityRequest":
        if not self.can_activate_priority:
            raise PermissionError("priority activation requires approved authorization")
        return type(self).model_validate(
            {**self.model_dump(), "priority_active": True}
        )


class PriorityRequestCreate(ContractModel):
    requester_id: str = Field(min_length=1)
    from_edge: str = Field(min_length=1)
    to_edge: str = Field(min_length=1)


class PriorityAuthorizationRequest(ContractModel):
    reviewed_by: str = Field(min_length=1)


class PriorityRouteOptionResponse(ContractModel):
    from_edge: str
    to_edge: str
    edge_ids: tuple[str, ...] = Field(min_length=2)
    distance_m: float = Field(gt=0)
    estimated_travel_time_s: float = Field(gt=0)
    signal_id: str


class PriorityRequestResponse(ContractModel):
    request: PriorityRequest
    workflow_status: Literal[
        "pending",
        "approved",
        "active",
        "released",
        "completed",
        "cancelled",
    ]
    from_edge: str
    to_edge: str
    route_edge_ids: tuple[str, ...] = Field(min_length=2)
    route_distance_m: float = Field(gt=0)
    estimated_travel_time_s: float = Field(gt=0)
    route_status: Literal["calculated_not_driven", "in_simulation"]
    supported_signal_ids: tuple[str, ...]
    signal_priority_state: Literal[
        "not_approaching",
        "awaiting_protected_green",
        "green_extended",
        "released",
    ]
    vehicle_id: str | None = None
    current_edge: str | None = None
    route_progress: float = Field(ge=0, le=1)
    message: str
