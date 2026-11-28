from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any


class MetricsError(RuntimeError):
    """Raised when SUMO output is missing required experiment measurements."""


def collect_metrics(
    *,
    tripinfo_file: Path,
    summary_file: Path,
    queue_file: Path,
    scheduled_vehicles: int,
    simulation_duration_seconds: float,
    step_length_seconds: float = 1.0,
) -> dict[str, Any]:
    tripinfo_root = ET.parse(tripinfo_file).getroot()
    summary_root = ET.parse(summary_file).getroot()
    queue_root = ET.parse(queue_file).getroot()

    summary_steps = summary_root.findall("step")
    if not summary_steps:
        raise MetricsError("SUMO summary output contains no simulation steps")
    final_step = max(summary_steps, key=lambda step: float(step.attrib["time"]))
    final_time = float(final_step.attrib["time"])
    if final_time + step_length_seconds < simulation_duration_seconds:
        raise MetricsError(
            "SUMO summary ended before the configured simulation duration "
            f"({final_time} plus one step is less than "
            f"{simulation_duration_seconds} seconds)"
        )

    try:
        departed = int(final_step.attrib["inserted"])
        arrived = int(final_step.attrib["arrived"])
        still_running = int(final_step.attrib["running"])
        teleport_count = int(final_step.attrib.get("teleports", "0"))
    except (KeyError, ValueError) as error:
        raise MetricsError("SUMO summary output lacks vehicle counts") from error

    arrived_tripinfo = [
        item
        for item in tripinfo_root.findall("tripinfo")
        if float(item.attrib.get("arrival", "-1")) >= 0
        and item.attrib.get("vaporized", "false").lower() != "true"
    ]
    durations = [float(item.attrib["duration"]) for item in arrived_tripinfo]
    waiting_times = [float(item.attrib["waitingTime"]) for item in arrived_tripinfo]
    route_lengths = [float(item.attrib["routeLength"]) for item in arrived_tripinfo]
    total_duration = sum(durations)
    average_speed = (
        sum(route_lengths) / total_duration if total_duration > 0 else None
    )

    queue_lengths_meters = [
        float(element.attrib["queueing_length"])
        for element in queue_root.iter()
        if "queueing_length" in element.attrib
    ]
    removed_reasons = Counter(
        reason
        for item in tripinfo_root.findall("tripinfo")
        if (reason := item.attrib.get("vaporized", "").strip().lower())
        and reason not in {"false", "0"}
    )
    not_departed = max(0, scheduled_vehicles - departed)

    return {
        "scheduled_vehicles": scheduled_vehicles,
        "departed_vehicles": departed,
        "arrived_vehicles": arrived,
        "still_running_at_end": still_running,
        "not_departed_at_end": not_departed,
        "sumo_teleport_count": teleport_count,
        "removed_vehicles": sum(removed_reasons.values()),
        "removed_vehicle_reasons": dict(sorted(removed_reasons.items())),
        "simulation_end_time_seconds": final_time,
        "simulation_completed": (
            final_time + step_length_seconds >= simulation_duration_seconds
        ),
        "all_scheduled_vehicles_arrived": (
            arrived == scheduled_vehicles and still_running == 0 and not_departed == 0
        ),
        "vehicle_completion_status": (
            "all_arrived"
            if arrived == scheduled_vehicles and still_running == 0 and not_departed == 0
            else "incomplete"
        ),
        "tripinfo_arrived_vehicle_count": len(arrived_tripinfo),
        "average_travel_time_seconds": _mean(durations),
        "average_waiting_time_seconds": _mean(waiting_times),
        "average_speed_mps": average_speed,
        "average_speed_kmh": average_speed * 3.6 if average_speed is not None else None,
        "queue_measurement_samples": len(queue_lengths_meters),
        "average_queue_length_meters": _mean(queue_lengths_meters),
        "maximum_queue_length_meters": max(queue_lengths_meters, default=None),
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None
