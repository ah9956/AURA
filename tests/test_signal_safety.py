from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from backend.app.schemas import SignalAspect, SignalState, validate_signal_transition


START = datetime(2026, 1, 1, tzinfo=UTC)
YELLOW_CLEARANCE = timedelta(seconds=3)
ALL_RED_CLEARANCE = timedelta(seconds=1)


def signal(aspect: SignalAspect, movement: str | None, seconds: float) -> SignalState:
    return SignalState(
        junction_id="junction-1",
        movement_id=movement,
        aspect=aspect,
        entered_at=START + timedelta(seconds=seconds),
    )


def test_signal_requires_movement_for_green_and_all_red_for_red() -> None:
    with pytest.raises(ValidationError):
        signal(SignalAspect.GREEN, None, 0)
    with pytest.raises(ValidationError):
        signal(SignalAspect.RED, "north-through", 0)


def test_signal_transition_requires_yellow_and_all_red_clearances() -> None:
    green = signal(SignalAspect.GREEN, "north-through", 0)
    yellow = signal(SignalAspect.YELLOW, "north-through", 10)
    all_red = signal(SignalAspect.RED, None, 13)
    next_green = signal(SignalAspect.GREEN, "east-through", 14)

    validate_signal_transition(
        green,
        yellow,
        minimum_yellow=YELLOW_CLEARANCE,
        minimum_all_red=ALL_RED_CLEARANCE,
    )
    validate_signal_transition(
        yellow,
        all_red,
        minimum_yellow=YELLOW_CLEARANCE,
        minimum_all_red=ALL_RED_CLEARANCE,
    )
    validate_signal_transition(
        all_red,
        next_green,
        minimum_yellow=YELLOW_CLEARANCE,
        minimum_all_red=ALL_RED_CLEARANCE,
    )


def test_signal_rejects_direct_green_switch_and_short_clearance() -> None:
    green = signal(SignalAspect.GREEN, "north-through", 0)
    conflicting_green = signal(SignalAspect.GREEN, "east-through", 10)
    yellow = signal(SignalAspect.YELLOW, "north-through", 10)
    too_soon_all_red = signal(SignalAspect.RED, None, 12)
    all_red = signal(SignalAspect.RED, None, 13)
    too_soon_green = signal(SignalAspect.GREEN, "east-through", 13.5)

    with pytest.raises(ValueError, match="unsafe signal transition"):
        validate_signal_transition(
            green,
            conflicting_green,
            minimum_yellow=YELLOW_CLEARANCE,
            minimum_all_red=ALL_RED_CLEARANCE,
        )
    with pytest.raises(ValueError, match="unsafe signal transition"):
        validate_signal_transition(
            yellow,
            too_soon_all_red,
            minimum_yellow=YELLOW_CLEARANCE,
            minimum_all_red=ALL_RED_CLEARANCE,
        )
    with pytest.raises(ValueError, match="unsafe signal transition"):
        validate_signal_transition(
            all_red,
            too_soon_green,
            minimum_yellow=YELLOW_CLEARANCE,
            minimum_all_red=ALL_RED_CLEARANCE,
        )
