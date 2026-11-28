from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from simulation.config import SumoConfig
from simulation.exceptions import SimulationAlreadyRunningError
from simulation.scenario_registry import build_sumo_config
from simulation.scenarios.islamabad_pilot.experiment import (
    DEFAULT_OUTPUT_ROOT,
    DEFAULT_CONFIG,
    PILOT_NETWORK,
    load_settings,
)
from simulation.scenarios.islamabad_pilot.metrics import collect_metrics

COMPARISON_OUTPUT_ROOT = DEFAULT_OUTPUT_ROOT.parent / "islamabad_pilot_comparisons"


class ComparisonError(RuntimeError):
    """Raised when a paired fixed/adaptive experiment cannot be completed."""


class ComparisonManager(Protocol):
    config: SumoConfig
    scenario_id: str
    demand_level: str | None
    is_running: bool

    def configure(
        self,
        config: SumoConfig,
        *,
        scenario_id: str,
        demand_level: str | None = None,
    ) -> None: ...

    def start(self, *, use_gui: bool = False) -> Any: ...

    def step(self, steps: int = 1) -> float: ...

    def stop(self) -> Any: ...

    def set_control_mode(self, mode: str) -> None: ...


def run_fixed_adaptive_comparison(
    manager: ComparisonManager,
    *,
    demand_level: str,
    output_root: Path = COMPARISON_OUTPUT_ROOT,
) -> dict[str, Any]:
    if demand_level not in {"low", "medium", "high"}:
        raise ComparisonError("demand_level must be low, medium, or high")
    if manager.is_running:
        raise SimulationAlreadyRunningError(
            "stop the live simulation before running the paired comparison"
        )

    settings = load_settings(DEFAULT_CONFIG)
    scenario_config = build_sumo_config("islamabad_pilot", demand_level)
    manifest_path = DEFAULT_OUTPUT_ROOT / demand_level / "demand-manifest.json"
    if not PILOT_NETWORK.is_file() or not manifest_path.is_file():
        raise ComparisonError(
            "the generated Islamabad pilot network and demand manifest are required"
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        simulation_seed = int(manifest["random_seed"])
        scheduled_vehicles = int(manifest["scheduled_vehicles"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ComparisonError(
            f"the {demand_level} demand manifest is invalid"
        ) from error

    run_id = uuid4().hex
    run_directory = output_root.resolve() / demand_level / run_id
    run_directory.mkdir(parents=True, exist_ok=False)
    original_config = manager.config
    original_scenario = manager.scenario_id
    original_demand = manager.demand_level
    run_results: dict[str, dict[str, Any]] = {}
    try:
        for mode in ("fixed_time", "adaptive"):
            config, paths = _write_run_config(
                scenario_config,
                run_directory / mode,
                simulation_seed=simulation_seed,
                queue_period_seconds=settings.queue_output_period_seconds,
            )
            manager.configure(
                config,
                scenario_id="islamabad_pilot",
                demand_level=demand_level,
            )
            manager.start(use_gui=False)
            if mode == "adaptive":
                manager.set_control_mode("adaptive")
            simulation_time = 0.0
            while simulation_time < settings.simulation_duration_seconds:
                simulation_time = manager.step(1)
            manager.stop()

            measured = collect_metrics(
                tripinfo_file=paths["tripinfo"],
                summary_file=paths["summary"],
                queue_file=paths["queues"],
                scheduled_vehicles=scheduled_vehicles,
                simulation_duration_seconds=settings.simulation_duration_seconds,
                step_length_seconds=settings.step_length_seconds,
            )
            if not measured["simulation_completed"]:
                raise ComparisonError(
                    f"{mode} run ended before the configured simulation duration"
                )
            run_results[mode] = {
                **measured,
                "simulation_duration_seconds": settings.simulation_duration_seconds,
                "simulation_seed": simulation_seed,
            }
    finally:
        try:
            manager.stop()
        finally:
            manager.configure(
                original_config,
                scenario_id=original_scenario,
                demand_level=original_demand,
            )

    fixed_time = run_results["fixed_time"]
    adaptive = run_results["adaptive"]
    result = {
        "run_id": run_id,
        "conditions": {
            "scenario": "islamabad_pilot",
            "demand_level": demand_level,
            "network": "Peshawar Morr pilot; derived conflict-checked signal program",
            "simulation_duration_seconds": settings.simulation_duration_seconds,
            "step_length_seconds": settings.step_length_seconds,
            "simulation_seed": simulation_seed,
            "scheduled_vehicles": scheduled_vehicles,
            "adaptive_signal_ids": ("210591146",),
            "traffic_is_synthetic": True,
        },
        "fixed_time": _run_response(fixed_time),
        "adaptive": _run_response(adaptive),
        "metrics": _metric_comparisons(fixed_time, adaptive),
        "methodology": (
            "Both runs used the same generated pilot network, the same saved "
            "medium/selected-demand route file, the same SUMO random seed, the "
            "same step length and duration, and separate output directories. "
            "Only the adaptive run enabled the queue-based controller for signal "
            "210591146. Metrics are measured from SUMO tripinfo, summary, and "
            "queue outputs; incomplete trips remain reported."
        ),
    }
    (run_directory / "comparison-results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return result


def _write_run_config(
    source: SumoConfig,
    run_directory: Path,
    *,
    simulation_seed: int,
    queue_period_seconds: int,
) -> tuple[SumoConfig, dict[str, Path]]:
    run_directory.mkdir(parents=True, exist_ok=False)
    source_root = ET.parse(source.config_file).getroot()
    source_input = source_root.find("./input")
    if source_input is None:
        raise ComparisonError("the SUMO configuration has no input section")
    source_routes = source_input.find("route-files")
    if source_routes is None or not source_routes.get("value"):
        raise ComparisonError("the SUMO configuration has no demand route file")
    route_files = []
    for route_name in source_routes.get("value", "").split(","):
        route_path = Path(route_name.strip())
        if not route_path.is_absolute():
            route_path = source.config_file.parent / route_path
        route_path = route_path.resolve()
        if not route_path.is_file():
            raise ComparisonError(f"demand route file is missing: {route_path}")
        route_files.append(str(route_path))

    root = ET.Element("configuration")
    input_node = ET.SubElement(root, "input")
    ET.SubElement(input_node, "net-file", value=str(source.network_file))
    ET.SubElement(input_node, "route-files", value=",".join(route_files))
    for section_name in ("time", "processing"):
        section = source_root.find(section_name)
        if section is not None:
            root.append(ET.fromstring(ET.tostring(section)))
    random_node = ET.SubElement(root, "random_number")
    ET.SubElement(random_node, "seed", value=str(simulation_seed))

    paths = {
        "tripinfo": run_directory / "tripinfo.xml",
        "summary": run_directory / "summary.xml",
        "queues": run_directory / "queues.xml",
    }
    output = ET.SubElement(root, "output")
    ET.SubElement(output, "tripinfo-output", value=paths["tripinfo"].name)
    ET.SubElement(output, "tripinfo-output.write-unfinished", value="true")
    ET.SubElement(output, "tripinfo-output.write-undeparted", value="true")
    ET.SubElement(output, "summary-output", value=paths["summary"].name)
    ET.SubElement(output, "queue-output", value=paths["queues"].name)
    ET.SubElement(
        output,
        "queue-output.period",
        value=str(queue_period_seconds),
    )
    report = ET.SubElement(root, "report")
    ET.SubElement(report, "no-step-log", value="true")
    ET.SubElement(report, "duration-log.disable", value="true")

    config_path = run_directory / "simulation.sumocfg"
    ET.ElementTree(root).write(
        config_path,
        encoding="utf-8",
        xml_declaration=True,
    )
    try:
        config = SumoConfig(
            config_file=config_path,
            step_length=source.step_length,
            sumo_home=source.sumo_home,
        )
    except ValueError as error:
        raise ComparisonError("could not create comparison SUMO configuration") from error
    return config, paths


def _run_response(metrics: dict[str, Any]) -> dict[str, Any]:
    return {
        key: metrics[key]
        for key in (
            "simulation_duration_seconds",
            "simulation_seed",
            "scheduled_vehicles",
            "departed_vehicles",
            "arrived_vehicles",
            "still_running_at_end",
            "not_departed_at_end",
            "vehicle_completion_status",
            "average_waiting_time_seconds",
            "average_travel_time_seconds",
            "average_speed_kmh",
            "average_queue_length_meters",
            "maximum_queue_length_meters",
        )
    }


def _metric_comparisons(
    fixed_time: dict[str, Any],
    adaptive: dict[str, Any],
) -> list[dict[str, Any]]:
    definitions = (
        ("average_waiting_time_seconds", "Average waiting time", "s"),
        ("average_travel_time_seconds", "Average travel time", "s"),
        ("average_speed_kmh", "Average speed", "km/h"),
        ("arrived_vehicles", "Arrived vehicles", "vehicles"),
        ("average_queue_length_meters", "Average queue length", "m"),
        ("maximum_queue_length_meters", "Maximum queue length", "m"),
    )
    comparisons: list[dict[str, Any]] = []
    for metric, label, unit in definitions:
        fixed_value = fixed_time[metric]
        adaptive_value = adaptive[metric]
        difference = (
            float(adaptive_value) - float(fixed_value)
            if fixed_value is not None and adaptive_value is not None
            else None
        )
        percent = (
            difference / float(fixed_value) * 100
            if difference is not None and float(fixed_value) != 0
            else None
        )
        comparisons.append(
            {
                "metric": metric,
                "label": label,
                "unit": unit,
                "fixed_time": fixed_value,
                "adaptive": adaptive_value,
                "absolute_difference": difference,
                "percent_difference": percent,
            }
        )
    return comparisons
