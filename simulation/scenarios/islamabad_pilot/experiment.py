from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from simulation.config import PROJECT_ROOT, discover_sumo_home
from simulation.scenarios.islamabad_pilot.metrics import collect_metrics

logger = logging.getLogger(__name__)
SCENARIO_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCENARIO_DIR / "demand.toml"
PILOT_NETWORK = PROJECT_ROOT / "data/generated/pilot_a/islamabad-passenger.net.xml"
DEFAULT_OUTPUT_ROOT = PROJECT_ROOT / "data/generated/islamabad_pilot_experiment"
SCENARIO_NAMES = ("low", "medium", "high")
GREEN_STATES = frozenset("Gg")


class ExperimentError(RuntimeError):
    """Raised when an Islamabad pilot experiment cannot be prepared or run."""


@dataclass(frozen=True)
class ScenarioSettings:
    name: str
    period_seconds: float


@dataclass(frozen=True)
class ExperimentSettings:
    demand_duration_seconds: int
    simulation_duration_seconds: int
    step_length_seconds: float
    minimum_trip_distance_m: float
    queue_output_period_seconds: int
    time_to_teleport_seconds: int
    seed: int
    vehicle_class: str
    vehicle_composition: dict[str, float]
    scenarios: dict[str, ScenarioSettings]


def load_settings(path: Path = DEFAULT_CONFIG) -> ExperimentSettings:
    with path.open("rb") as settings_file:
        raw = tomllib.load(settings_file)
    try:
        simulation = raw["simulation"]
        scenarios = {
            name: ScenarioSettings(name, float(raw["scenarios"][name]["period_seconds"]))
            for name in SCENARIO_NAMES
        }
        settings = ExperimentSettings(
            demand_duration_seconds=int(simulation["demand_duration_seconds"]),
            simulation_duration_seconds=int(simulation["simulation_duration_seconds"]),
            step_length_seconds=float(simulation["step_length_seconds"]),
            minimum_trip_distance_m=float(simulation["minimum_trip_distance_m"]),
            queue_output_period_seconds=int(simulation["queue_output_period_seconds"]),
            time_to_teleport_seconds=int(simulation["time_to_teleport_seconds"]),
            seed=int(simulation["seed"]),
            vehicle_class=str(simulation["vehicle_class"]),
            vehicle_composition={
                str(vehicle_class): float(share)
                for vehicle_class, share in simulation["vehicle_composition"].items()
            },
            scenarios=scenarios,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ExperimentError(f"invalid experiment configuration: {error}") from error

    if (
        settings.demand_duration_seconds <= 0
        or settings.simulation_duration_seconds <= settings.demand_duration_seconds
        or settings.step_length_seconds <= 0
        or settings.minimum_trip_distance_m < 0
        or settings.queue_output_period_seconds <= 0
        or not settings.vehicle_class
        or any(scenario.period_seconds <= 0 for scenario in settings.scenarios.values())
        or not settings.vehicle_composition
        or any(share < 0 for share in settings.vehicle_composition.values())
        or abs(sum(settings.vehicle_composition.values()) - 1.0) > 1e-9
    ):
        raise ExperimentError("experiment settings contain invalid durations or demand")
    if settings.vehicle_class not in settings.vehicle_composition:
        raise ExperimentError("vehicle_class must appear in vehicle_composition")
    return settings


def prepare_fixed_time_network(
    source_network: Path,
    output_network: Path,
) -> dict[str, Any]:
    source = source_network.resolve()
    destination = output_network.resolve()
    if source == destination:
        raise ExperimentError("the experiment network must not overwrite its pilot input")
    if not source.is_file():
        raise ExperimentError(f"pilot network does not exist: {source}")

    tree = ET.parse(source)
    root = tree.getroot()
    junctions = {
        junction.get("id", ""): junction for junction in root.findall("junction")
    }
    connections_by_signal: dict[str, list[ET.Element]] = {}
    for connection in root.findall("connection"):
        signal_id = connection.get("tl")
        if signal_id is not None:
            connections_by_signal.setdefault(signal_id, []).append(connection)

    logic_ids = {logic.get("id", "") for logic in root.findall("tlLogic")}
    signal_junction_ids = {
        junction.get("id", "")
        for junction in root.findall("junction")
        if junction.get("type") == "traffic_light"
    }
    missing_logic = signal_junction_ids - logic_ids
    if missing_logic:
        raise ExperimentError(
            "traffic-light junctions lack SUMO programs: "
            + ", ".join(sorted(missing_logic))
        )

    inventory: list[dict[str, Any]] = []
    overridden = 0
    for logic in root.findall("tlLogic"):
        signal_id = logic.get("id", "")
        source_program_id = logic.get("programID")
        source_program_type = logic.get("type")
        requests = _request_matrix(junctions.get(signal_id), signal_id)
        connections = connections_by_signal.get(signal_id, [])
        link_indexes = sorted(
            {int(connection.attrib["linkIndex"]) for connection in connections}
        )
        if not link_indexes or link_indexes != sorted(requests):
            raise ExperimentError(
                f"signal {signal_id} has no verified request-to-link index mapping"
            )

        original_phases = [
            {
                "duration_seconds": float(phase.attrib["duration"]),
                "state": phase.attrib["state"],
            }
            for phase in logic.findall("phase")
        ]
        conflicting_phases = [
            index
            for index, phase in enumerate(original_phases)
            if _green_conflicts(phase["state"], requests)
        ]
        generated_groups: list[list[int]] = []
        if conflicting_phases:
            generated_groups = _movement_groups(link_indexes, requests)
            for phase in list(logic.findall("phase")):
                logic.remove(phase)
            logic.set("programID", "aura_phase4_fixed")
            logic.set("type", "static")
            logic.set("offset", "0")
            for group in generated_groups:
                green = _signal_state(link_indexes, group, "G")
                yellow = _signal_state(link_indexes, group, "y")
                all_red = "r" * (max(link_indexes) + 1)
                ET.SubElement(logic, "phase", duration="30", state=green)
                ET.SubElement(logic, "phase", duration="3", state=yellow)
                ET.SubElement(logic, "phase", duration="1", state=all_red)
            overridden += 1

        phases = [
            {"duration_seconds": float(phase.attrib["duration"]), "state": phase.attrib["state"]}
            for phase in logic.findall("phase")
        ]
        for index, phase in enumerate(phases):
            if len(phase["state"]) != max(link_indexes) + 1:
                raise ExperimentError(
                    f"signal {signal_id} phase {index} has an unexpected state width"
                )
            if _green_conflicts(phase["state"], requests):
                raise ExperimentError(
                    f"signal {signal_id} phase {index} still has conflicting greens"
                )

        edge_names = _edge_names(root)
        controlled_connections = [
            _connection_inventory(connection, edge_names) for connection in connections
        ]
        distinct_green_groups = {
            tuple(index for index, state in enumerate(phase["state"]) if state in GREEN_STATES)
            for phase in phases
            if any(state in GREEN_STATES for state in phase["state"])
        }
        adaptive_suitable = (
            len(link_indexes) >= 4
            and len(distinct_green_groups) >= 2
            and len({connection["from_edge"] for connection in controlled_connections}) >= 2
        )
        inventory.append(
            {
                "signal_id": signal_id,
                "junction_type": junctions[signal_id].get("type"),
                "junction_xy": {
                    "x": float(junctions[signal_id].attrib["x"]),
                    "y": float(junctions[signal_id].attrib["y"]),
                },
                "source_program_id": source_program_id,
                "source_program_type": source_program_type,
                "source_phases": original_phases,
                "source_conflicting_phase_indexes": conflicting_phases,
                "simulation_program_id": logic.get("programID"),
                "simulation_phases": phases,
                "simulation_green_groups": (
                    generated_groups
                    if generated_groups
                    else [list(group) for group in sorted(distinct_green_groups)]
                ),
                "program_overridden_for_safety": bool(conflicting_phases),
                "controlled_link_count": len(link_indexes),
                "controlled_connections": controlled_connections,
                "adaptive_experiment_candidate": adaptive_suitable,
            }
        )

    location = root.find("location")
    output_network.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output_network, encoding="utf-8", xml_declaration=True)
    return {
        "source_network": str(source),
        "experiment_network": str(destination),
        "network_projection": location.get("projParameter") if location is not None else None,
        "signal_count": len(inventory),
        "programs_overridden_for_conflict_safety": overridden,
        "fixed_time_assumptions": {
            "generated_green_seconds": 30,
            "generated_yellow_seconds": 3,
            "generated_all_red_seconds": 1,
            "generated_movements_use_protected_green": True,
            "note": "Assumed experimental timings; not calibrated to Islamabad installations.",
        },
        "signals": inventory,
    }


def _request_matrix(junction: ET.Element | None, signal_id: str) -> dict[int, str]:
    if junction is None:
        raise ExperimentError(f"signal {signal_id} has no junction record")
    requests = {
        int(request.attrib["index"]): request.attrib["foes"]
        for request in junction.findall("request")
    }
    if not requests or sorted(requests) != list(range(len(requests))):
        raise ExperimentError(f"signal {signal_id} has an incomplete foe matrix")
    if any(len(foes) != len(requests) for foes in requests.values()):
        raise ExperimentError(f"signal {signal_id} has a malformed foe matrix")
    for first, foes in requests.items():
        for second in requests:
            first_conflicts = foes[-second - 1] == "1"
            second_conflicts = requests[second][-first - 1] == "1"
            if first_conflicts != second_conflicts:
                raise ExperimentError(f"signal {signal_id} has an asymmetric foe matrix")
    return requests


def _green_conflicts(state: str, requests: dict[int, str]) -> list[tuple[int, int]]:
    active = [index for index, value in enumerate(state) if value in GREEN_STATES]
    conflicts: list[tuple[int, int]] = []
    for position, first in enumerate(active):
        for second in active[position + 1 :]:
            if (
                first not in requests
                or second not in requests
                or requests[first][-second - 1] == "1"
            ):
                conflicts.append((first, second))
    return conflicts


def _movement_groups(
    link_indexes: list[int], requests: dict[int, str]
) -> list[list[int]]:
    conflicts = {
        index: {
            other
            for other in link_indexes
            if other != index and requests[index][-other - 1] == "1"
        }
        for index in link_indexes
    }
    order = sorted(link_indexes, key=lambda index: (-len(conflicts[index]), index))
    colors: dict[int, int] = {}
    for index in order:
        unavailable = {colors[other] for other in conflicts[index] if other in colors}
        color = 0
        while color in unavailable:
            color += 1
        colors[index] = color
    return [
        [index for index in link_indexes if colors[index] == color]
        for color in range(max(colors.values(), default=-1) + 1)
    ]


def _signal_state(link_indexes: list[int], green_indexes: list[int], value: str) -> str:
    state = ["r"] * (max(link_indexes) + 1)
    for index in green_indexes:
        state[index] = value
    return "".join(state)


def _edge_names(root: ET.Element) -> dict[str, str]:
    names: dict[str, str] = {}
    for edge in root.findall("edge"):
        name = next(
            (
                param.get("value", "")
                for param in edge.findall("param")
                if param.get("key") == "name"
            ),
            "",
        )
        names[edge.get("id", "")] = name
    return names


def _connection_inventory(
    connection: ET.Element, edge_names: dict[str, str]
) -> dict[str, Any]:
    from_edge = connection.attrib["from"]
    to_edge = connection.attrib["to"]
    from_lane = connection.attrib["fromLane"]
    to_lane = connection.attrib["toLane"]
    return {
        "link_index": int(connection.attrib["linkIndex"]),
        "from_edge": from_edge,
        "from_edge_name": edge_names.get(from_edge, ""),
        "incoming_lane": f"{from_edge}_{from_lane}",
        "to_edge": to_edge,
        "to_edge_name": edge_names.get(to_edge, ""),
        "outgoing_lane": f"{to_edge}_{to_lane}",
        "direction": connection.get("dir"),
        "original_connection_state": connection.get("state"),
    }


def _run_command(command: list[str], *, cwd: Path) -> str:
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    output = completed.stdout + completed.stderr
    if completed.returncode:
        raise ExperimentError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n{output}"
        )
    return output


def _write_sumo_config(
    config_path: Path,
    *,
    network_name: str,
    route_name: str,
    settings: ExperimentSettings,
) -> None:
    root = ET.Element("configuration")
    input_node = ET.SubElement(root, "input")
    ET.SubElement(input_node, "net-file", value=network_name)
    ET.SubElement(input_node, "route-files", value=route_name)
    time_node = ET.SubElement(root, "time")
    ET.SubElement(time_node, "begin", value="0")
    ET.SubElement(time_node, "end", value=str(settings.simulation_duration_seconds))
    ET.SubElement(time_node, "step-length", value=str(settings.step_length_seconds))
    processing = ET.SubElement(root, "processing")
    ET.SubElement(
        processing,
        "time-to-teleport",
        value=str(settings.time_to_teleport_seconds),
    )
    ET.SubElement(processing, "time-to-teleport.disconnected", value="-1")
    output = ET.SubElement(root, "output")
    ET.SubElement(output, "tripinfo-output", value="tripinfo.xml")
    ET.SubElement(output, "tripinfo-output.write-unfinished", value="true")
    ET.SubElement(output, "tripinfo-output.write-undeparted", value="true")
    ET.SubElement(output, "summary-output", value="summary.xml")
    ET.SubElement(output, "queue-output", value="queues.xml")
    ET.SubElement(
        output,
        "queue-output.period",
        value=str(settings.queue_output_period_seconds),
    )
    report = ET.SubElement(root, "report")
    ET.SubElement(report, "no-step-log", value="true")
    ET.SubElement(report, "duration-log.disable", value="true")
    ET.ElementTree(root).write(config_path, encoding="utf-8", xml_declaration=True)


def prepare_scenario(
    scenario_name: str,
    *,
    settings: ExperimentSettings,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    pilot_network: Path = PILOT_NETWORK,
) -> tuple[Path, dict[str, Any]]:
    if scenario_name not in settings.scenarios:
        raise ExperimentError(f"unknown demand scenario: {scenario_name}")
    sumo_home = discover_sumo_home()
    if sumo_home is None:
        raise ExperimentError("SUMO tools unavailable; set SUMO_HOME and install SUMO")
    random_trips = sumo_home / "tools" / "randomTrips.py"
    if not random_trips.is_file():
        raise ExperimentError(f"SUMO randomTrips.py was not found: {random_trips}")

    output_root = output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    network_path = output_root / "islamabad-passenger-fixed.net.xml"
    inventory_path = output_root / "signal-inventory.json"
    inventory = prepare_fixed_time_network(pilot_network, network_path)
    _write_json(inventory_path, inventory)

    scenario_dir = output_root / scenario_name
    scenario_dir.mkdir(parents=True, exist_ok=True)
    route_file = scenario_dir / "demand.rou.xml"
    scenario = settings.scenarios[scenario_name]
    scenario_seed = settings.seed + SCENARIO_NAMES.index(scenario_name)
    command = [
        sys.executable,
        str(random_trips),
        "--net-file",
        str(network_path),
        "--route-file",
        str(route_file),
        "--begin",
        "0",
        "--end",
        str(settings.demand_duration_seconds),
        "--period",
        str(scenario.period_seconds),
        "--seed",
        str(scenario_seed),
        "--vehicle-class",
        settings.vehicle_class,
        "--fringe-factor",
        "max",
        "--min-distance",
        str(settings.minimum_trip_distance_m),
        "--random-depart",
        "--validate",
        "--maxtries",
        "1000",
    ]
    command_output = _run_command(command, cwd=scenario_dir)
    route_stats = _validate_routes(route_file, network_path, settings.vehicle_class)
    if route_stats["scheduled_vehicles"] == 0:
        raise ExperimentError(f"scenario {scenario_name} generated no vehicles")
    if route_stats["unique_origin_edges"] < 2 or route_stats["unique_destination_edges"] < 2:
        raise ExperimentError(
            f"scenario {scenario_name} did not cover multiple entry and exit approaches"
        )

    config_path = scenario_dir / "simulation.sumocfg"
    _write_sumo_config(
        config_path,
        network_name="../islamabad-passenger-fixed.net.xml",
        route_name="demand.rou.xml",
        settings=settings,
    )
    manifest = {
        "scenario": scenario_name,
        "traffic_is_synthetic": True,
        "vehicle_class": settings.vehicle_class,
        "vehicle_composition": settings.vehicle_composition,
        "demand_period_seconds": scenario.period_seconds,
        "demand_window_seconds": settings.demand_duration_seconds,
        "simulation_duration_seconds": settings.simulation_duration_seconds,
        "random_seed": scenario_seed,
        "minimum_trip_distance_m": settings.minimum_trip_distance_m,
        **route_stats,
    }
    _write_json(scenario_dir / "demand-manifest.json", manifest)
    (scenario_dir / "randomTrips.log").write_text(command_output, encoding="utf-8")
    return config_path, manifest


def _validate_routes(
    route_file: Path, network_file: Path, vehicle_class: str
) -> dict[str, Any]:
    routes = ET.parse(route_file).getroot()
    network = ET.parse(network_file).getroot()
    edges = {
        edge.get("id", ""): edge
        for edge in network.findall("edge")
        if not edge.get("function")
    }
    vehicles = routes.findall("vehicle")
    origin_edges: set[str] = set()
    destination_edges: set[str] = set()
    total_route_edges = 0
    for vehicle in vehicles:
        if vehicle.get("type") != vehicle_class:
            raise ExperimentError(
                f"vehicle {vehicle.get('id')} has unexpected type {vehicle.get('type')}"
            )
        route = vehicle.find("route")
        if route is None or not route.get("edges"):
            raise ExperimentError(f"vehicle {vehicle.get('id')} has no routed path")
        route_edges = route.attrib["edges"].split()
        for edge_id in route_edges:
            edge = edges.get(edge_id)
            if edge is None:
                raise ExperimentError(f"route references missing network edge {edge_id}")
            allowed = edge.get("allow", "").split()
            disallowed = edge.get("disallow", "").split()
            if (allowed and vehicle_class not in allowed) or vehicle_class in disallowed:
                raise ExperimentError(
                    f"route for {vehicle.get('id')} uses edge {edge_id} "
                    f"which does not allow {vehicle_class}"
                )
        origin_edges.add(route_edges[0])
        destination_edges.add(route_edges[-1])
        total_route_edges += len(route_edges)
    return {
        "scheduled_vehicles": len(vehicles),
        "unique_origin_edges": len(origin_edges),
        "unique_destination_edges": len(destination_edges),
        "total_routed_edges": total_route_edges,
    }


def run_scenario(
    scenario_name: str,
    *,
    settings: ExperimentSettings,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    pilot_network: Path = PILOT_NETWORK,
) -> dict[str, Any]:
    config_path, manifest = prepare_scenario(
        scenario_name,
        settings=settings,
        output_root=output_root,
        pilot_network=pilot_network,
    )
    sumo_binary = shutil.which("sumo")
    if sumo_binary is None:
        raise ExperimentError("sumo binary is not on PATH")
    scenario_dir = config_path.parent
    command = [
        sumo_binary,
        "--configuration-file",
        str(config_path),
        "--seed",
        str(manifest["random_seed"]),
        "--no-step-log",
        "--duration-log.disable",
    ]
    started = time.monotonic()
    process_output = _run_command(command, cwd=scenario_dir)
    wall_clock = time.monotonic() - started
    (scenario_dir / "sumo.log").write_text(process_output, encoding="utf-8")

    metrics = collect_metrics(
        tripinfo_file=scenario_dir / "tripinfo.xml",
        summary_file=scenario_dir / "summary.xml",
        queue_file=scenario_dir / "queues.xml",
        scheduled_vehicles=manifest["scheduled_vehicles"],
        simulation_duration_seconds=settings.simulation_duration_seconds,
        step_length_seconds=settings.step_length_seconds,
    )
    if metrics["departed_vehicles"] == 0 or metrics["arrived_vehicles"] == 0:
        raise ExperimentError(
            f"scenario {scenario_name} completed without verified vehicle activity"
        )
    result = {
        **manifest,
        **metrics,
        "simulation_seed": manifest["random_seed"],
        "time_to_teleport_seconds": settings.time_to_teleport_seconds,
        "wall_clock_seconds": wall_clock,
        "valid_passenger_routes": True,
        "run_output_warnings": [
            line for line in process_output.splitlines() if "warning" in line.lower()
        ],
    }
    _write_json(scenario_dir / "results.json", result)
    return result


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument(
        "--scenario",
        choices=(*SCENARIO_NAMES, "all"),
        required=True,
        help="demand level to generate and simulate",
    )
    args = parser.parse_args(argv)
    settings = load_settings(args.config)
    scenario_names = SCENARIO_NAMES if args.scenario == "all" else (args.scenario,)
    for scenario_name in scenario_names:
        result = run_scenario(
            scenario_name,
            settings=settings,
            output_root=args.output_root,
        )
        print(
            f"{scenario_name}: scheduled={result['scheduled_vehicles']} "
            f"departed={result['departed_vehicles']} arrived={result['arrived_vehicles']} "
            f"running={result['still_running_at_end']} "
            f"vehicle_completion={result['vehicle_completion_status']} "
            f"results={args.output_root / scenario_name / 'results.json'}"
        )
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        raise SystemExit(main())
    except ExperimentError as error:
        logger.error("%s", error)
        raise SystemExit(1) from error
