import shutil
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from routing.route_recommendations import recommend_routes
from simulation.adaptive_signal_controller import AdaptiveSignalController
from simulation.config import default_sumo_config, discover_sumo_home
from simulation.congestion import CongestionLevel, classify_congestion
from simulation.incident_manager import IncidentManager, IncidentRequestError
from simulation.road_network import (
    NetworkEdge,
    NetworkLane,
    RoadNetwork,
    SignalPhaseDefinition,
    load_road_network,
)
from simulation.scenario_registry import PILOT_EXPERIMENT_ROOT
from simulation.sumo_manager import SumoManager
from backend.app.main import app
from backend.app.routers.simulation import get_simulation_manager


def _network() -> RoadNetwork:
    edges = {
        edge_id: NetworkEdge(
            edge_id=edge_id,
            lanes=(NetworkLane(f"{edge_id}_0", 10.0, 100.0),),
            length_m=100.0,
            speed_limit_mps=10.0,
            road_name=None,
        )
        for edge_id in ("a", "b", "c", "d")
    }
    return RoadNetwork(
        edges=edges,
        adjacency={
            "a": ("b", "c"),
            "b": ("d",),
            "c": ("d",),
            "d": (),
        },
        signal_programs={
            "210591146": {
                "0": (
                    SignalPhaseDefinition(30.0, "Grr"),
                    SignalPhaseDefinition(3.0, "yrr"),
                    SignalPhaseDefinition(1.0, "rrr"),
                )
            }
        },
        passenger_edges=frozenset(edges),
    )


def test_congestion_thresholds_classify_only_measured_traffic() -> None:
    assert (
        classify_congestion(
            speed_ratio=0.9,
            density_vehicles_per_km_lane=10,
            average_waiting_time_s=0,
            stopped_vehicle_count=0,
        )
        is CongestionLevel.FREE_FLOW
    )
    assert (
        classify_congestion(
            speed_ratio=0.7,
            density_vehicles_per_km_lane=10,
            average_waiting_time_s=0,
            stopped_vehicle_count=0,
        )
        is CongestionLevel.MODERATE
    )
    assert (
        classify_congestion(
            speed_ratio=0.7,
            density_vehicles_per_km_lane=45,
            average_waiting_time_s=0,
            stopped_vehicle_count=0,
        )
        is CongestionLevel.HEAVY
    )
    assert (
        classify_congestion(
            speed_ratio=0.8,
            density_vehicles_per_km_lane=10,
            average_waiting_time_s=60,
            stopped_vehicle_count=0,
        )
        is CongestionLevel.SEVERE
    )


def test_adaptive_signal_changes_green_duration_without_changing_phase_state() -> None:
    phases = [
        SignalPhaseDefinition(30.0, "Grr"),
        SignalPhaseDefinition(3.0, "yrr"),
        SignalPhaseDefinition(1.0, "rrr"),
    ]
    traffic_light = SimpleNamespace(
        getProgram=lambda _signal_id: "0",
        getPhase=lambda _signal_id: 0,
        getRedYellowGreenState=lambda _signal_id: "Grr",
        getControlledLinks=lambda _signal_id: (
            (("north_0", "north_out", ""),),
            (("east_0", "east_out", ""),),
            (("west_0", "west_out", ""),),
        ),
        setPhaseDuration=lambda _signal_id, duration: duration_calls.append(duration),
    )
    queue_by_lane = {"north_0": 8, "east_0": 2, "west_0": 0}
    lane = SimpleNamespace(
        getLastStepHaltingNumber=lambda lane_id: queue_by_lane[lane_id],
    )
    connection = SimpleNamespace(trafficlight=traffic_light, lane=lane)
    duration_calls: list[float] = []
    controller = AdaptiveSignalController()
    network = _network()

    controller.set_mode(connection, network, "adaptive", 0.0, 1.0)
    controller.after_step(connection, network, 1.0)
    controller.after_step(connection, network, 2.0)

    assert duration_calls == [42.0]
    assert traffic_light.getRedYellowGreenState("210591146") == "Grr"
    assert controller.last_decision is not None
    assert controller.last_decision.queue_vehicles == 8
    assert controller.last_decision.other_approach_queue_vehicles == 2
    assert "8 vehicles queued" in controller.last_decision.reason

    controller.set_mode(connection, network, "fixed_time", 2.0, 1.0)
    assert duration_calls[-1] == 29.0
    assert traffic_light.getRedYellowGreenState("210591146") == "Grr"


def test_adaptive_green_duration_is_bounded_and_uses_baseline_without_queues() -> None:
    from simulation.adaptive_signal_controller import _green_duration

    assert _green_duration(0, 0) == 30.0
    assert _green_duration(0, 1) == 10.0
    assert _green_duration(10, 10) == 50.0


def test_routes_use_live_speed_and_avoid_active_obstruction_edges() -> None:
    network = _network()
    routes = recommend_routes(
        network,
        from_edge="a",
        to_edge="d",
        observed_speeds={"b": 1.0, "c": 10.0},
        excluded_edges=set(),
        limit=2,
    )

    assert routes[0].edge_ids == ("a", "c", "d")
    assert routes[1].edge_ids == ("a", "b", "d")
    assert routes[0].observed_edge_count == 1

    avoiding_incident = recommend_routes(
        network,
        from_edge="a",
        to_edge="d",
        observed_speeds={},
        excluded_edges={"c"},
        limit=2,
    )
    assert len(avoiding_incident) == 1
    assert "c" not in avoiding_incident[0].edge_ids

    with pytest.raises(ValueError, match="no connected route"):
        recommend_routes(
            network,
            from_edge="a",
            to_edge="d",
            observed_speeds={},
            excluded_edges={"a"},
        )


def test_route_rejects_unknown_or_disconnected_edges() -> None:
    network = _network()
    with pytest.raises(ValueError, match="unknown SUMO origin"):
        recommend_routes(
            network,
            from_edge="unknown",
            to_edge="d",
            observed_speeds={},
            excluded_edges=set(),
        )

    network = RoadNetwork(
        edges=network.edges,
        adjacency={**network.adjacency, "a": ()},
        signal_programs=network.signal_programs,
        passenger_edges=network.passenger_edges,
    )
    with pytest.raises(ValueError, match="no connected route"):
        recommend_routes(
            network,
            from_edge="a",
            to_edge="d",
            observed_speeds={},
            excluded_edges=set(),
        )


def test_network_parser_excludes_restricted_lane_connections(tmp_path) -> None:
    network_file = tmp_path / "access.net.xml"
    network_file.write_text(
        """<net>
  <edge id="private"><lane id="private_0" speed="10" length="100" disallow="passenger"/></edge>
  <edge id="passenger"><lane id="passenger_0" speed="10" length="100"/></edge>
  <edge id="allowed"><lane id="allowed_0" speed="10" length="100" allow="passenger"/></edge>
  <edge id="bus-only"><lane id="bus-only_0" speed="10" length="100" allow="bus"/></edge>
  <connection from="private" to="passenger" fromLane="0" toLane="0"/>
  <connection from="allowed" to="passenger" fromLane="0" toLane="0"/>
  <connection from="bus-only" to="passenger" fromLane="0" toLane="0"/>
</net>
""",
        encoding="utf-8",
    )

    network = load_road_network(str(network_file))

    assert network.passenger_edges == frozenset({"passenger", "allowed"})
    assert network.adjacency["allowed"] == ("passenger",)
    with pytest.raises(ValueError, match="not accessible to passenger vehicles"):
        recommend_routes(
            network,
            from_edge="private",
            to_edge="passenger",
            observed_speeds={},
            excluded_edges=set(),
        )


def test_incident_speed_restriction_is_restored_and_duplicate_is_rejected() -> None:
    class FakeLane:
        def __init__(self) -> None:
            self.speeds = {"a_0": 13.9}

        def getMaxSpeed(self, lane_id: str) -> float:
            return self.speeds[lane_id]

        def setMaxSpeed(self, lane_id: str, speed: float) -> None:
            self.speeds[lane_id] = speed

    lane = FakeLane()
    manager = IncidentManager()
    network = _network()
    active = manager.activate(
        SimpleNamespace(lane=lane),
        network.edges,
        "a",
        12.0,
    )

    assert lane.speeds["a_0"] == 1.0
    assert active.started_at_simulation_time == 12.0
    with pytest.raises(IncidentRequestError, match="already active"):
        manager.activate(SimpleNamespace(lane=lane), network.edges, "a", 13.0)

    manager.clear(SimpleNamespace(lane=lane), "a")
    assert lane.speeds["a_0"] == 13.9
    assert manager.active_incidents == ()


SUMO_PILOT_READY = (
    shutil.which("sumo") is not None
    and discover_sumo_home() is not None
    and (PILOT_EXPERIMENT_ROOT / "medium" / "simulation.sumocfg").is_file()
)


@pytest.mark.skipif(
    not SUMO_PILOT_READY,
    reason="SUMO and the generated medium-demand pilot assets are required",
)
def test_live_pilot_api_applies_adaptive_control_incidents_and_routes() -> None:
    manager = SumoManager(default_sumo_config())
    app.dependency_overrides[get_simulation_manager] = lambda: manager
    client = TestClient(app)
    try:
        started = client.post(
            "/api/simulation/start",
            json={
                "scenario": "islamabad_pilot",
                "demand_level": "medium",
                "use_gui": False,
            },
        )
        assert started.status_code == 200
        with client.websocket_connect(
            "/api/simulation/ws?interval_seconds=0.001"
        ) as websocket:
            live_message = websocket.receive_json()
            assert live_message["intelligence"]["available"] is True
            assert live_message["intelligence"]["control_mode"] == "fixed_time"

            mode_response = client.post(
                "/api/simulation/intelligence/control-mode",
                json={"mode": "adaptive"},
            )
            assert mode_response.status_code == 200
            assert mode_response.json()["control_mode"] == "adaptive"

            decision = None
            vehicles = live_message["vehicles"]
            for _ in range(120):
                live_message = websocket.receive_json()
                vehicles = [
                    vehicle
                    for vehicle in live_message["vehicles"]
                    if vehicle["road_id"] in manager._road_network.edges
                ]
                decision = (
                    decision
                    or live_message["intelligence"]["last_signal_decision"]
                )
                if decision is not None and vehicles:
                    break
            assert decision is not None
            assert decision["signal_id"] == "210591146"
            assert 10 <= decision["green_duration_s"] <= 50

            assert vehicles
            vehicle = vehicles[0]
            vehicle_id = vehicle["vehicle_id"]
            route_edges = manager._connection.vehicle.getRoute(vehicle_id)
            route_response = client.post(
                "/api/simulation/intelligence/routes",
                json={
                    "from_edge": vehicle["road_id"],
                    "to_edge": route_edges[-1],
                },
            )
            assert route_response.status_code == 200
            assert route_response.json()["routes"]
            assert (
                route_response.json()["routes"][0]["status"]
                == "calculated_not_driven"
            )

            incident_edge = vehicle["road_id"]
            incident_response = client.post(
                "/api/simulation/intelligence/incidents",
                json={"edge_id": incident_edge},
            )
            assert incident_response.status_code == 201
            assert incident_response.json()["incident"]["source"] == "simulation"
            assert incident_response.json()["incident"]["status"] == "confirmed"
            lane_ids = manager._road_network.edges[incident_edge].lanes
            assert manager._connection.lane.getMaxSpeed(lane_ids[0].lane_id) == 1.0
            next_update = websocket.receive_json()
            assert next_update["intelligence"]["active_incidents"][0]["edge_id"] == incident_edge

            clear_response = client.delete(
                f"/api/simulation/intelligence/incidents/{incident_edge}"
            )
            assert clear_response.status_code == 200
            assert clear_response.json()["incident"]["status"] == "resolved"
            assert manager._connection.lane.getMaxSpeed(lane_ids[0].lane_id) == pytest.approx(
                lane_ids[0].speed_mps
            )

        stopped = client.post("/api/simulation/stop")
        assert stopped.status_code == 200
    finally:
        manager.stop()
        app.dependency_overrides.clear()
