import shutil
import math
import subprocess
from pathlib import Path

import pytest

from simulation.config import default_sumo_config, discover_sumo_home
from simulation.exceptions import (
    SimulationAlreadyRunningError,
    SimulationConnectionError,
)
from simulation.sumo_manager import SumoManager


SUMO_AVAILABLE = shutil.which("sumo") is not None and discover_sumo_home() is not None

pytestmark = pytest.mark.skipif(
    not SUMO_AVAILABLE,
    reason="SUMO and its bundled TraCI tools are required for the integration smoke test",
)


def test_sumo_lifecycle_vehicle_and_traffic_light_monitoring() -> None:
    manager = SumoManager(default_sumo_config(step_length=0.5))
    another_manager = SumoManager(default_sumo_config())

    try:
        started = manager.start()
        assert started.running
        assert started.simulation_time == 0
        assert started.gui is False
        assert started.network_projection == "!"

        with pytest.raises(SimulationAlreadyRunningError):
            manager.start()
        with pytest.raises(SimulationAlreadyRunningError):
            another_manager.start()

        simulation_time = manager.step(4)
        assert simulation_time == pytest.approx(2.0)

        vehicles = manager.get_vehicles()
        assert vehicles
        assert all(vehicle.vehicle_id for vehicle in vehicles)
        assert all(math.isfinite(vehicle.x) for vehicle in vehicles)
        assert all(math.isfinite(vehicle.y) for vehicle in vehicles)
        assert all(vehicle.speed_mps >= 0 for vehicle in vehicles)
        assert all(vehicle.road_id for vehicle in vehicles)

        traffic_lights = manager.get_traffic_lights()
        assert len(traffic_lights) == 1
        assert traffic_lights[0].traffic_light_id == "B1"
        assert traffic_lights[0].state
        assert traffic_lights[0].controlled_links
    finally:
        stopped = manager.stop()

    assert not stopped.running
    assert not manager.is_running


def test_sumo_startup_failure_reaps_child_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_config = default_sumo_config()
    shutil.copyfile(source_config.network_file, tmp_path / "synthetic.net.xml")
    (tmp_path / "invalid.rou.xml").write_text("<routes>", encoding="utf-8")
    config_file = tmp_path / "invalid.sumocfg"
    config_file.write_text(
        '<configuration><input><net-file value="synthetic.net.xml"/>'
        '<route-files value="invalid.rou.xml"/></input></configuration>',
        encoding="utf-8",
    )
    manager = SumoManager(type(source_config)(config_file=config_file))

    processes: list[subprocess.Popen[bytes]] = []
    real_popen = subprocess.Popen

    def track_process(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr("simulation.sumo_manager.subprocess.Popen", track_process)

    with pytest.raises(SimulationConnectionError):
        manager.start()

    assert len(processes) == 1
    assert processes[0].poll() is not None
    assert not manager.is_running
