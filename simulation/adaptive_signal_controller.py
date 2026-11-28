from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from simulation.protocols import TraCIConnection
from simulation.road_network import RoadNetwork

ControlMode = Literal["fixed_time", "adaptive"]
ADAPTIVE_SIGNAL_IDS = ("210591146",)
MIN_GREEN_SECONDS = 10.0
MAX_GREEN_SECONDS = 50.0
BASE_GREEN_SECONDS = 30.0


@dataclass(frozen=True)
class AdaptiveSignalDecision:
    signal_id: str
    phase_index: int
    queue_vehicles: int
    other_approach_queue_vehicles: int
    green_duration_s: float
    simulation_time: float
    reason: str


@dataclass(frozen=True)
class PrioritySignalDecision:
    request_id: str
    signal_id: str
    phase_index: int
    remaining_green_s: float
    simulation_time: float
    reason: str


class AdaptiveSignalController:
    def __init__(self) -> None:
        self.mode: ControlMode = "fixed_time"
        self._phase_seen: dict[str, tuple[str, int]] = {}
        self._phase_started_at: dict[str, float] = {}
        self._overridden_phase: dict[str, int] = {}
        self._priority_request: tuple[str, int, str] | None = None
        self._priority_override: tuple[str, int, str, float, float] | None = None
        self.last_decision: AdaptiveSignalDecision | None = None
        self.last_priority_decision: PrioritySignalDecision | None = None

    def set_mode(
        self,
        connection: TraCIConnection,
        network: RoadNetwork,
        mode: ControlMode,
        simulation_time: float,
        step_length: float,
    ) -> None:
        if mode == self.mode:
            return
        if mode == "fixed_time":
            self._restore_current_green(
                connection,
                network,
                simulation_time=simulation_time,
                step_length=step_length,
            )
        self.mode = mode
        self._phase_seen.clear()

    def after_step(
        self,
        connection: TraCIConnection,
        network: RoadNetwork,
        simulation_time: float,
    ) -> None:
        if self.mode != "adaptive" and self._priority_request is None:
            return

        for signal_id in ADAPTIVE_SIGNAL_IDS:
            program_id = connection.trafficlight.getProgram(signal_id)
            phases = network.signal_programs.get(signal_id, {}).get(program_id)
            if phases is None:
                continue
            phase_index = connection.trafficlight.getPhase(signal_id)
            if not 0 <= phase_index < len(phases):
                continue

            phase_key = (program_id, phase_index)
            if self._phase_seen.get(signal_id) != phase_key:
                self._phase_seen[signal_id] = phase_key
                self._phase_started_at[signal_id] = simulation_time
                self._overridden_phase.pop(signal_id, None)
                if (
                    self._priority_override is not None
                    and self._priority_override[0] == signal_id
                ):
                    self._priority_override = None

            state = connection.trafficlight.getRedYellowGreenState(signal_id)
            controlled_links = connection.trafficlight.getControlledLinks(signal_id)
            if not _is_green_phase(state) or len(state) != len(controlled_links):
                continue

            priority = self._priority_request
            if (
                priority is not None
                and priority[0] == signal_id
                and priority[1] < len(state)
                and state[priority[1]] == "G"
            ):
                self._extend_priority_green(
                    connection,
                    signal_id=signal_id,
                    link_index=priority[1],
                    request_id=priority[2],
                    phase_index=phase_index,
                    simulation_time=simulation_time,
                )
                continue
            if self.mode != "adaptive":
                continue
            if self._overridden_phase.get(signal_id) == phase_index:
                continue

            lane_queues = {
                link[0]: connection.lane.getLastStepHaltingNumber(link[0])
                for link_group in controlled_links
                for link in link_group
                if link[0]
            }
            served_lanes = {
                link[0]
                for link_index, aspect in enumerate(state)
                if aspect in "Gg"
                for link in controlled_links[link_index]
                if link[0]
            }
            if not served_lanes:
                continue

            queue_vehicles = sum(lane_queues[lane_id] for lane_id in served_lanes)
            total_queue = sum(lane_queues.values())
            other_queue = max(0, total_queue - queue_vehicles)
            duration = _green_duration(queue_vehicles, total_queue)
            connection.trafficlight.setPhaseDuration(signal_id, duration)
            self._overridden_phase[signal_id] = phase_index

            if total_queue == 0:
                reason = "No signal approach queue was measured; using the 30-second baseline."
            else:
                reason = (
                    f"{queue_vehicles} vehicles queued on the active green approach "
                    f"versus {other_queue} on other approaches; allocating "
                    f"{duration:.1f} seconds within the 10–50 second bounds."
                )
            self.last_decision = AdaptiveSignalDecision(
                signal_id=signal_id,
                phase_index=phase_index,
                queue_vehicles=queue_vehicles,
                other_approach_queue_vehicles=other_queue,
                green_duration_s=duration,
                simulation_time=simulation_time,
                reason=reason,
            )

    def request_priority(
        self,
        *,
        request_id: str,
        signal_id: str,
        link_index: int,
    ) -> None:
        if signal_id not in ADAPTIVE_SIGNAL_IDS:
            raise ValueError(f"signal {signal_id} does not support priority")
        if link_index < 0:
            raise ValueError("priority movement index must not be negative")
        new_request = (signal_id, link_index, request_id)
        if self._priority_request != new_request:
            self.last_priority_decision = None
        self._priority_request = new_request

    def clear_priority(
        self,
        connection: TraCIConnection,
        network: RoadNetwork,
        *,
        simulation_time: float,
        step_length: float,
    ) -> None:
        request = self._priority_request
        override = self._priority_override
        self._priority_request = None
        self.last_priority_decision = None
        if request is None or override is None or override[2] != request[2]:
            return
        signal_id, phase_index, _, original_remaining, started_at = override
        program_id = connection.trafficlight.getProgram(signal_id)
        phases = network.signal_programs.get(signal_id, {}).get(program_id)
        if (
            phases is None
            or connection.trafficlight.getPhase(signal_id) != phase_index
            or not _is_green_phase(phases[phase_index].state)
        ):
            self._priority_override = None
            return
        elapsed = max(0.0, simulation_time - started_at)
        connection.trafficlight.setPhaseDuration(
            signal_id,
            max(step_length, original_remaining - elapsed),
        )
        self._priority_override = None

    def _extend_priority_green(
        self,
        connection: TraCIConnection,
        *,
        signal_id: str,
        link_index: int,
        request_id: str,
        phase_index: int,
        simulation_time: float,
    ) -> None:
        override = self._priority_override
        if (
            override is not None
            and override[:3] == (signal_id, phase_index, request_id)
        ):
            return
        remaining = max(
            0.0,
            connection.trafficlight.getNextSwitch(signal_id) - simulation_time,
        )
        if remaining < MAX_GREEN_SECONDS:
            self._priority_override = (
                signal_id,
                phase_index,
                request_id,
                remaining,
                simulation_time,
            )
            connection.trafficlight.setPhaseDuration(
                signal_id,
                MAX_GREEN_SECONDS,
            )
            remaining = MAX_GREEN_SECONDS
            reason = (
                f"Signal {signal_id} is showing the ambulance's protected green "
                f"movement; its remaining green was extended to {remaining:.1f} "
                "seconds. The phase state and clearance sequence were unchanged."
            )
        else:
            self._priority_override = (
                signal_id,
                phase_index,
                request_id,
                remaining,
                simulation_time,
            )
            reason = (
                f"Signal {signal_id} already has {remaining:.1f} seconds of "
                "protected green for the ambulance movement; no phase change "
                "was needed."
            )
        self.last_priority_decision = PrioritySignalDecision(
            request_id=request_id,
            signal_id=signal_id,
            phase_index=phase_index,
            remaining_green_s=remaining,
            simulation_time=simulation_time,
            reason=reason,
        )

    def _restore_current_green(
        self,
        connection: TraCIConnection,
        network: RoadNetwork,
        *,
        simulation_time: float,
        step_length: float,
    ) -> None:
        for signal_id, phase_index in tuple(self._overridden_phase.items()):
            if (
                self._priority_override is not None
                and self._priority_override[:2] == (signal_id, phase_index)
            ):
                continue
            program_id = connection.trafficlight.getProgram(signal_id)
            phases = network.signal_programs.get(signal_id, {}).get(program_id)
            if phases is None or connection.trafficlight.getPhase(signal_id) != phase_index:
                continue
            phase = phases[phase_index]
            if not _is_green_phase(phase.state):
                continue
            started_at = self._phase_started_at.get(signal_id, simulation_time)
            elapsed = max(0.0, simulation_time - started_at)
            remaining = max(step_length, phase.duration_s - elapsed)
            connection.trafficlight.setPhaseDuration(signal_id, remaining)
        self._overridden_phase.clear()


def _is_green_phase(state: str) -> bool:
    return any(aspect in "Gg" for aspect in state)


def _green_duration(queue_vehicles: int, total_queue: int) -> float:
    if total_queue <= 0:
        return BASE_GREEN_SECONDS
    share = min(1.0, max(0.0, queue_vehicles / total_queue))
    return MIN_GREEN_SECONDS + share * (MAX_GREEN_SECONDS - MIN_GREEN_SECONDS)
