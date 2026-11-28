import importlib.util
import shutil

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers.simulation import get_simulation_manager
from simulation.config import default_sumo_config, discover_sumo_home
from simulation.exceptions import (
    SimulationAlreadyRunningError,
    SimulationConnectionError,
    SimulationNotRunningError,
)
from simulation.network_geometry import PILOT_NETWORK_FILE, PILOT_OSM_FILE
from simulation.scenario_registry import PILOT_EXPERIMENT_ROOT
from simulation.sumo_manager import (
    LaneQueueTelemetry,
    SimulationMetrics,
    SimulationIntelligence,
    SimulationStatus,
    SumoManager,
)
from simulation.traffic_light_monitor import TrafficLightTelemetry
from simulation.vehicle_monitor import VehicleTelemetry

SUMO_AVAILABLE = shutil.which("sumo") is not None and discover_sumo_home() is not None


def test_simulation_status_and_step_error_without_running_process() -> None:
    manager = SumoManager(default_sumo_config())
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    try:
        client = TestClient(app)
        status_response = client.get("/api/simulation/status")
        step_response = client.post(
            "/api/simulation/step", json={"steps": 1}
        )
        vehicles_response = client.get("/api/simulation/vehicles")
        metrics_response = client.get("/api/simulation/metrics")
    finally:
        app.dependency_overrides.clear()

    assert status_response.status_code == 200
    assert status_response.json()["running"] is False
    assert status_response.json()["network_projection"] == "!"
    assert step_response.status_code == 409
    assert vehicles_response.status_code == 409
    assert metrics_response.status_code == 409


def test_simulation_status_maps_connection_error_to_service_unavailable() -> None:
    class DisconnectedManager:
        def get_status(self):
            raise SimulationConnectionError("TraCI connection lost")

    app.dependency_overrides[get_simulation_manager] = (
        lambda: DisconnectedManager()
    )
    try:
        response = TestClient(app).get("/api/simulation/status")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "TraCI connection lost"


def test_simulation_start_returns_service_unavailable_without_sumo(
    monkeypatch,
) -> None:
    manager = SumoManager(default_sumo_config())
    monkeypatch.setattr("simulation.config.shutil.which", lambda _: None)
    monkeypatch.setattr("simulation.config.discover_sumo_home", lambda: None)
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    try:
        response = TestClient(app).post(
            "/api/simulation/start", json={"use_gui": False}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert "sumo is not installed" in response.json()["detail"]


def test_simulation_start_maps_duplicate_start_to_conflict() -> None:
    class AlreadyRunningManager:
        def configure(self, *_args: object, **_kwargs: object) -> None:
            _ = (_args, _kwargs)
            raise SimulationAlreadyRunningError("simulation already running")

    app.dependency_overrides[get_simulation_manager] = (
        lambda: AlreadyRunningManager()
    )
    try:
        response = TestClient(app).post(
            "/api/simulation/start", json={"use_gui": False}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "simulation already running"


def test_scenario_list_and_start_validation() -> None:
    client = TestClient(app)
    scenarios = client.get("/api/simulation/scenarios")
    missing_demand_level = client.post(
        "/api/simulation/start",
        json={"scenario": "islamabad_pilot", "use_gui": False},
    )
    synthetic_with_demand = client.post(
        "/api/simulation/start",
        json={"scenario": "synthetic", "demand_level": "low"},
    )

    assert scenarios.status_code == 200
    available = {item["scenario_id"]: item for item in scenarios.json()["scenarios"]}
    assert available["synthetic"]["available"] is True
    assert "low" in available["islamabad_pilot"]["demand_levels"]
    assert missing_demand_level.status_code == 422
    assert synthetic_with_demand.status_code == 422


@pytest.mark.skipif(
    not PILOT_NETWORK_FILE.is_file(),
    reason="generated Phase 4 pilot network is required for geometry API test",
)
def test_pilot_network_endpoint_returns_geographic_sumo_geometry() -> None:
    response = TestClient(app).get("/api/simulation/network")

    assert response.status_code == 200
    data = response.json()
    metadata = data["metadata"]
    roads = [
        feature
        for feature in data["features"]
        if feature["properties"]["kind"] == "road"
    ]
    boundary = data["features"][-1]
    assert metadata["geometry_source"] == "SUMO pilot network lane/edge shapes"
    assert metadata["road_edge_count"] == 2066
    assert metadata["boundary_wgs84"] == {
        "west": 73.036,
        "south": 33.675,
        "east": 73.058,
        "north": 33.695,
    }
    assert roads
    assert roads[0]["geometry"]["type"] == "LineString"
    longitude, latitude = roads[0]["geometry"]["coordinates"][0]
    assert 73 <= longitude <= 74
    assert 33 <= latitude <= 34
    assert boundary["properties"]["kind"] == "pilot_boundary"
    if PILOT_OSM_FILE.is_file() and importlib.util.find_spec("osmium"):
        assert metadata["named_road_count"] > 0
        assert metadata["named_major_road_count"] > 0


def test_unavailable_pilot_scenario_returns_service_unavailable(
    tmp_path, monkeypatch
) -> None:
    manager = SumoManager(default_sumo_config())
    monkeypatch.setattr("simulation.scenario_registry.PILOT_EXPERIMENT_ROOT", tmp_path)
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    try:
        response = TestClient(app).post(
            "/api/simulation/start",
            json={
                "scenario": "islamabad_pilot",
                "demand_level": "low",
                "use_gui": False,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert "assets are unavailable" in response.json()["detail"]


def test_websocket_streams_simulation_updates() -> None:
    class StreamingManager:
        scenario_id = "synthetic"
        demand_level = None

        def __init__(self):
            self.simulation_time = 0.0

        def step(self, steps=1):
            self.simulation_time += steps * 0.5
            return self.simulation_time

        def get_status(self):
            return SimulationStatus(
                running=True,
                simulation_time=self.simulation_time,
                step_length=0.5,
                gui=False,
                network_projection="!",
            )

        def get_vehicles(self):
            return (
                VehicleTelemetry(
                    vehicle_id="car-1",
                    x=12.0,
                    y=15.0,
                    speed_mps=7.5,
                    road_id="edge-1",
                    heading_degrees=90.0,
                    vehicle_type="passenger",
                    waiting_time_s=0.0,
                ),
            )

        def get_traffic_lights(self):
            return (
                TrafficLightTelemetry(
                    traffic_light_id="signal-1",
                    x=12.0,
                    y=15.0,
                    phase_index=0,
                    state="Gr",
                    program_id="0",
                    phase_duration_s=30.0,
                    next_switch_time_s=30.5,
                    phase_remaining_s=30.0,
                    controlled_links=((("in_0", "out_0", ""),),),
                ),
            )

        def get_metrics(self):
            return SimulationMetrics(
                running_vehicle_count=1,
                departed_vehicle_count=1,
                arrived_vehicle_count=0,
                average_speed_mps=7.5,
                average_waiting_time_s=0.0,
                total_waiting_time_s=0.0,
                signal_approach_queued_vehicles=0,
                signal_approach_queues=(
                    LaneQueueTelemetry("in_0", 0),
                ),
            )

        def get_traffic_intelligence(self):
            return SimulationIntelligence(
                available=False,
                unavailable_reason="Traffic-intelligence controls are available for the Islamabad pilot scenario only.",
                control_mode="fixed_time",
                supported_signal_ids=(),
                congestion_segments=(),
                last_signal_decision=None,
                active_incidents=(),
            )

    app.dependency_overrides[get_simulation_manager] = lambda: StreamingManager()
    try:
        with TestClient(app).websocket_connect(
            "/api/simulation/ws?interval_seconds=0.01"
        ) as websocket:
            message = websocket.receive_json()
    finally:
        app.dependency_overrides.clear()

    assert message["type"] == "simulation_update"
    assert message["source"] == "simulation"
    assert message["simulation_time"] == 0.5
    assert message["vehicles"][0]["vehicle_type"] == "passenger"
    assert message["traffic_lights"][0]["phase_remaining_s"] == 30.0
    assert message["metrics"]["running_vehicle_count"] == 1
    assert message["intelligence"]["available"] is False


def test_websocket_reports_a_stopped_simulation() -> None:
    class StoppedManager:
        def step(self, _steps=1):
            _ = _steps
            raise SimulationNotRunningError("no SUMO simulation is running")

    app.dependency_overrides[get_simulation_manager] = lambda: StoppedManager()
    try:
        with TestClient(app).websocket_connect("/api/simulation/ws") as websocket:
            message = websocket.receive_json()
    finally:
        app.dependency_overrides.clear()

    assert message == {
        "type": "error",
        "detail": "no SUMO simulation is running",
    }


@pytest.mark.skipif(
    not SUMO_AVAILABLE, reason="SUMO tools are required for API smoke test"
)
def test_simulation_api_controls_and_reads_synthetic_scenario() -> None:
    manager = SumoManager(default_sumo_config(step_length=0.5))
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    client = TestClient(app)
    try:
        start = client.post("/api/simulation/start", json={"use_gui": False})
        duplicate_start = client.post(
            "/api/simulation/start", json={"use_gui": False}
        )
        step = client.post("/api/simulation/step", json={"steps": 4})
        vehicles = client.get("/api/simulation/vehicles")
        traffic_lights = client.get("/api/simulation/traffic-lights")
        metrics = client.get("/api/simulation/metrics")
        stop = client.post("/api/simulation/stop")
    finally:
        manager.stop()
        app.dependency_overrides.clear()

    assert start.status_code == 200
    assert start.json()["running"] is True
    assert start.json()["scenario"] == "synthetic"
    assert duplicate_start.status_code == 409
    assert step.status_code == 200
    assert step.json()["simulation_time"] == pytest.approx(2.0)
    assert vehicles.status_code == 200
    assert vehicles.json()["source"] == "simulation"
    assert vehicles.json()["vehicles"]
    assert "vehicle_type" in vehicles.json()["vehicles"][0]
    assert traffic_lights.status_code == 200
    assert traffic_lights.json()["traffic_lights"][0]["traffic_light_id"] == "B1"
    assert "phase_remaining_s" in traffic_lights.json()["traffic_lights"][0]
    assert metrics.status_code == 200
    assert metrics.json()["running_vehicle_count"] >= 0
    assert stop.status_code == 200
    assert stop.json()["running"] is False


@pytest.mark.skipif(
    not SUMO_AVAILABLE
    or not (PILOT_EXPERIMENT_ROOT / "low" / "simulation.sumocfg").is_file(),
    reason="SUMO tools and generated Phase 4 pilot assets are required",
)
def test_simulation_api_runs_islamabad_pilot_without_overwriting_experiment_outputs() -> None:
    manager = SumoManager(default_sumo_config())
    output_files = tuple(
        path
        for path in (
            PILOT_EXPERIMENT_ROOT / "low" / "tripinfo.xml",
            PILOT_EXPERIMENT_ROOT / "low" / "summary.xml",
            PILOT_EXPERIMENT_ROOT / "low" / "queues.xml",
        )
        if path.is_file()
    )
    original_outputs = {path: path.read_bytes() for path in output_files}
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    client = TestClient(app)
    try:
        start = client.post(
            "/api/simulation/start",
            json={
                "scenario": "islamabad_pilot",
                "demand_level": "low",
                "use_gui": False,
            },
        )
        step = client.post("/api/simulation/step", json={"steps": 120})
        vehicles = client.get("/api/simulation/vehicles")
        traffic_lights = client.get("/api/simulation/traffic-lights")
        metrics = client.get("/api/simulation/metrics")
        stop = client.post("/api/simulation/stop")
    finally:
        manager.stop()
        app.dependency_overrides.clear()

    assert start.status_code == 200
    assert start.json()["scenario"] == "islamabad_pilot"
    assert start.json()["demand_level"] == "low"
    assert step.status_code == 200
    assert vehicles.status_code == 200
    assert vehicles.json()["vehicles"]
    assert traffic_lights.status_code == 200
    assert traffic_lights.json()["traffic_lights"]
    assert metrics.status_code == 200
    assert metrics.json()["departed_vehicle_count"] >= 0
    assert (
        metrics.json()["departed_vehicle_count"]
        >= metrics.json()["running_vehicle_count"]
    )
    assert metrics.json()["average_speed_mps"] is not None
    vehicle = vehicles.json()["vehicles"][0]
    assert 73 <= vehicle["longitude"] <= 74
    assert 33 <= vehicle["latitude"] <= 34
    assert vehicle["vehicle_type"]
    signal = traffic_lights.json()["traffic_lights"][0]
    assert 73 <= signal["longitude"] <= 74
    assert 33 <= signal["latitude"] <= 34
    assert stop.status_code == 200
    assert all(path.read_bytes() == contents for path, contents in original_outputs.items())
