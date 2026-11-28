from datetime import timedelta
from enum import StrEnum

from pydantic import Field, model_validator

from backend.app.schemas.common import AwareDatetime, ContractModel


class SignalAspect(StrEnum):
    RED = "red"
    YELLOW = "yellow"
    GREEN = "green"


class SignalState(ContractModel):
    junction_id: str = Field(min_length=1)
    movement_id: str | None = None
    aspect: SignalAspect
    entered_at: AwareDatetime

    @model_validator(mode="after")
    def validate_movement(self) -> "SignalState":
        if self.aspect is SignalAspect.RED and self.movement_id is not None:
            raise ValueError("red state represents the junction's all-red phase")
        if self.aspect is not SignalAspect.RED and not self.movement_id:
            raise ValueError("yellow and green states require a movement identifier")
        return self


def validate_signal_transition(
    previous: SignalState,
    next_state: SignalState,
    *,
    minimum_yellow: timedelta,
    minimum_all_red: timedelta,
) -> None:
    if minimum_yellow < timedelta(0) or minimum_all_red < timedelta(0):
        raise ValueError("clearance durations cannot be negative")
    if previous.junction_id != next_state.junction_id:
        raise ValueError("signal transition must stay at the same junction")
    if next_state.entered_at < previous.entered_at:
        raise ValueError("signal transition timestamp cannot move backwards")

    same_state = (
        previous.aspect is next_state.aspect
        and previous.movement_id == next_state.movement_id
    )
    if same_state:
        if next_state.entered_at != previous.entered_at:
            raise ValueError("unchanged signal state must retain its entered_at time")
        return

    if next_state.entered_at <= previous.entered_at:
        raise ValueError("a signal transition must have a later timestamp")

    elapsed = next_state.entered_at - previous.entered_at
    if (
        previous.aspect is SignalAspect.GREEN
        and next_state.aspect is SignalAspect.YELLOW
        and previous.movement_id == next_state.movement_id
    ):
        return
    if (
        previous.aspect is SignalAspect.YELLOW
        and next_state.aspect is SignalAspect.RED
        and elapsed >= minimum_yellow
    ):
        return
    if (
        previous.aspect is SignalAspect.RED
        and next_state.aspect is SignalAspect.GREEN
        and elapsed >= minimum_all_red
    ):
        return

    raise ValueError("unsafe signal transition")
