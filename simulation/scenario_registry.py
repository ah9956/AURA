from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from simulation.config import PROJECT_ROOT, SYNTHETIC_CONFIG, SumoConfig
from simulation.exceptions import SumoConfigError

PILOT_EXPERIMENT_ROOT = (
    PROJECT_ROOT / "data" / "generated" / "islamabad_pilot_experiment"
)
PILOT_DEMAND_LEVELS = ("low", "medium", "high")


class ScenarioUnavailableError(RuntimeError):
    """Raised when a selected simulation scenario's input assets are unavailable."""


@dataclass(frozen=True)
class ScenarioInfo:
    scenario_id: str
    name: str
    available: bool
    demand_levels: tuple[str, ...]
    default_demand_level: str | None


def list_scenarios() -> tuple[ScenarioInfo, ...]:
    try:
        SumoConfig(config_file=SYNTHETIC_CONFIG)
    except SumoConfigError:
        synthetic_available = False
    else:
        synthetic_available = True

    available_pilot_levels = tuple(
        level
        for level in PILOT_DEMAND_LEVELS
        if _source_pilot_config(level) is not None
    )
    return (
        ScenarioInfo(
            scenario_id="synthetic",
            name="Synthetic grid",
            available=synthetic_available,
            demand_levels=(),
            default_demand_level=None,
        ),
        ScenarioInfo(
            scenario_id="islamabad_pilot",
            name="Islamabad Peshawar Morr pilot",
            available=bool(available_pilot_levels),
            demand_levels=available_pilot_levels,
            default_demand_level="medium",
        ),
    )


def build_sumo_config(
    scenario_id: str,
    demand_level: str | None = None,
    *,
    step_length: float = 1.0,
) -> SumoConfig:
    if scenario_id == "synthetic":
        if demand_level is not None:
            raise ScenarioUnavailableError(
                "demand_level is only valid for the islamabad_pilot scenario"
            )
        try:
            return SumoConfig(
                config_file=SYNTHETIC_CONFIG,
                step_length=step_length,
            )
        except SumoConfigError as error:
            raise ScenarioUnavailableError(
                "the synthetic scenario configuration is unavailable"
            ) from error

    if scenario_id != "islamabad_pilot":
        raise ScenarioUnavailableError(f"unknown simulation scenario: {scenario_id}")
    if demand_level not in PILOT_DEMAND_LEVELS:
        raise ScenarioUnavailableError(
            "islamabad_pilot requires demand_level low, medium, or high"
        )

    source_config = _source_pilot_config(demand_level)
    if source_config is None:
        raise ScenarioUnavailableError(
            f"the islamabad_pilot {demand_level} demand assets are unavailable"
        )
    return _create_isolated_pilot_config(source_config, demand_level)


def _source_pilot_config(demand_level: str) -> SumoConfig | None:
    config_path = (
        PILOT_EXPERIMENT_ROOT / demand_level / "simulation.sumocfg"
    )
    if not config_path.is_file():
        return None
    try:
        return SumoConfig(
            config_file=config_path,
            step_length=_configured_step_length(config_path),
        )
    except SumoConfigError:
        return None


def _configured_step_length(config_path: Path) -> float:
    try:
        root = ET.parse(config_path).getroot()
    except (OSError, ET.ParseError) as error:
        raise SumoConfigError(
            f"invalid SUMO XML configuration: {config_path}"
        ) from error
    value = root.find("./time/step-length")
    if value is None:
        return 1.0
    try:
        return float(value.attrib["value"])
    except (KeyError, ValueError) as error:
        raise SumoConfigError(
            f"invalid step-length in SUMO configuration: {config_path}"
        ) from error


def _create_isolated_pilot_config(
    source_config: SumoConfig,
    demand_level: str,
) -> SumoConfig:
    source_root = ET.parse(source_config.config_file).getroot()
    source_input = source_root.find("./input")
    if source_input is None:
        raise ScenarioUnavailableError(
            f"the {demand_level} demand configuration has no input section"
        )
    source_routes = source_input.find("route-files")
    if source_routes is None or not source_routes.get("value"):
        raise ScenarioUnavailableError(
            f"the {demand_level} demand configuration has no route file"
        )

    runtime_directory = PILOT_EXPERIMENT_ROOT / "api_runs" / demand_level
    runtime_config_path = runtime_directory / "simulation.sumocfg"
    try:
        runtime_directory.mkdir(parents=True, exist_ok=True)
        root = ET.Element("configuration")
        input_element = ET.SubElement(root, "input")
        ET.SubElement(
            input_element,
            "net-file",
            value=os.path.relpath(source_config.network_file, runtime_directory),
        )
        route_paths = _resolve_route_files(
            source_config.config_file, source_routes.attrib["value"]
        )
        ET.SubElement(
            input_element,
            "route-files",
            value=",".join(
                os.path.relpath(route_path, runtime_directory)
                for route_path in route_paths
            ),
        )

        for section_name in ("time", "processing"):
            source_section = source_root.find(section_name)
            if source_section is not None:
                root.append(ET.fromstring(ET.tostring(source_section)))

        ET.ElementTree(root).write(
            runtime_config_path,
            encoding="utf-8",
            xml_declaration=True,
        )
    except OSError as error:
        raise ScenarioUnavailableError(
            f"could not create isolated API configuration: {runtime_config_path}"
        ) from error

    try:
        return SumoConfig(
            config_file=runtime_config_path,
            step_length=source_config.step_length,
        )
    except SumoConfigError as error:
        raise ScenarioUnavailableError(
            f"the isolated {demand_level} SUMO configuration is invalid"
        ) from error


def _resolve_route_files(config_path: Path, value: str) -> tuple[Path, ...]:
    route_paths: list[Path] = []
    for route_name in value.split(","):
        route_path = Path(route_name.strip())
        if not route_path.is_absolute():
            route_path = config_path.parent / route_path
        route_path = route_path.resolve()
        if not route_path.is_file():
            raise ScenarioUnavailableError(
                f"SUMO route file does not exist: {route_path}"
            )
        route_paths.append(route_path)
    return tuple(route_paths)
