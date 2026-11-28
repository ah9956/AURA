from __future__ import annotations

import math
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from simulation.exceptions import SumoConfigError, SumoNotInstalledError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_CONFIG = (
    PROJECT_ROOT / "simulation" / "scenarios" / "synthetic" / "synthetic.sumocfg"
)


def discover_sumo_home() -> Path | None:
    candidates: list[Path] = []
    configured_home = os.environ.get("SUMO_HOME")
    if configured_home:
        candidates.append(Path(configured_home).expanduser())
    candidates.extend((Path("/usr/share/sumo"), Path("/usr/local/share/sumo")))

    for candidate in candidates:
        if (candidate / "tools" / "traci" / "__init__.py").is_file():
            return candidate.resolve()
    return None


def load_traci(sumo_home: Path | None = None):
    home = sumo_home or discover_sumo_home()
    if home is None or not (home / "tools" / "traci" / "__init__.py").is_file():
        raise SumoNotInstalledError(
            "SUMO Python tools were not found; set SUMO_HOME to the SUMO installation"
        )

    tools_path = str(home / "tools")
    if tools_path not in sys.path:
        sys.path.insert(0, tools_path)

    try:
        import traci
    except ModuleNotFoundError as error:
        if error.name != "traci":
            raise
        raise SumoNotInstalledError(
            f"TraCI was not found in SUMO tools directory: {tools_path}"
        ) from error
    return traci


@dataclass(frozen=True)
class SumoConfig:
    config_file: Path
    step_length: float = 1.0
    sumo_home: Path | None = None

    def __post_init__(self) -> None:
        config_file = Path(self.config_file).expanduser().resolve()
        object.__setattr__(self, "config_file", config_file)
        if self.sumo_home is not None:
            object.__setattr__(
                self, "sumo_home", Path(self.sumo_home).expanduser().resolve()
            )

        if (
            isinstance(self.step_length, bool)
            or not isinstance(self.step_length, (int, float))
            or not math.isfinite(self.step_length)
            or self.step_length <= 0
        ):
            raise SumoConfigError("step_length must be a finite positive number")
        if config_file.suffix.lower() != ".sumocfg":
            raise SumoConfigError("configuration file must use the .sumocfg extension")
        if not config_file.is_file():
            raise SumoConfigError(
                f"SUMO configuration file does not exist: {config_file}"
            )

        try:
            root = ET.parse(config_file).getroot()
        except (OSError, ET.ParseError) as error:
            raise SumoConfigError(f"invalid SUMO XML configuration: {error}") from error

        net_file = root.find("./input/net-file")
        if net_file is None or not net_file.get("value"):
            raise SumoConfigError("SUMO configuration must specify input/net-file")
        network_path = Path(net_file.attrib["value"])
        if not network_path.is_absolute():
            network_path = config_file.parent / network_path
        if not network_path.is_file():
            raise SumoConfigError(
                f"SUMO network file does not exist: {network_path}"
            )

        route_files = root.find("./input/route-files")
        if route_files is not None and route_files.get("value"):
            for route_name in route_files.attrib["value"].split(","):
                route_path = Path(route_name.strip())
                if not route_path.is_absolute():
                    route_path = config_file.parent / route_path
                if not route_path.is_file():
                    raise SumoConfigError(f"SUMO route file does not exist: {route_path}")

    @property
    def network_file(self) -> Path:
        root = ET.parse(self.config_file).getroot()
        net_file = root.find("./input/net-file")
        if net_file is None or not net_file.get("value"):
            raise SumoConfigError("SUMO configuration must specify input/net-file")
        network_path = Path(net_file.attrib["value"])
        if not network_path.is_absolute():
            network_path = self.config_file.parent / network_path
        return network_path.resolve()

    @property
    def network_projection(self) -> str | None:
        root = ET.parse(self.network_file).getroot()
        location = root.find("./location")
        if location is None:
            return None
        return location.get("projParameter")

    def resolve_binary(self, use_gui: bool = False) -> str:
        binary_name = "sumo-gui" if use_gui else "sumo"
        binary = shutil.which(binary_name)
        if binary is not None:
            return binary

        home = self.sumo_home or discover_sumo_home()
        if home is not None:
            bundled_binary = home / "bin" / binary_name
            if bundled_binary.is_file() and os.access(bundled_binary, os.X_OK):
                return str(bundled_binary)
        raise SumoNotInstalledError(
            f"{binary_name} is not installed or is not available via PATH or SUMO_HOME"
        )


def default_sumo_config(step_length: float = 1.0) -> SumoConfig:
    return SumoConfig(config_file=SYNTHETIC_CONFIG, step_length=step_length)
