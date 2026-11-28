import shutil
from types import SimpleNamespace

import pytest

from backend.app.schemas.comparison import FixedAdaptiveComparisonResponse
from routing.route_recommendations import recommend_route_through_signal
from simulation.adaptive_signal_controller import AdaptiveSignalController
from simulation.config import default_sumo_config, discover_sumo_home
from simulation.priority_manager import PriorityManager, PriorityRequestError
from simulation.road_network import load_road_network
from simulation.scenarios.islamabad_pilot.comparison import (
    run_fixed_adaptive_comparison,
)
from simulation.scenarios.islamabad_pilot.experiment import (
    DEFAULT_OUTPUT_ROOT,
    PILOT_NETWORK,
)
from simulation.scenario_registry import build_sumo_config
from simulation.sumo_manager import SumoManager

PILOT_READY = (
    shutil.which("sumo") is not None
    and discover_sumo_home() is not None
    and PILOT_NETWORK.is_file()
    and (DEFAULT_OUTPUT_ROOT / "medium" / "demand-manifest.json").is_file()
)


@pytest.mark.skipif(
    not PILOT_READY,
    reason="SUMO and the generated pilot network are required",
)
def test_priority_route_requires_approval_and_inserts_on_supported_lane() -> None:
    network = load_road_network(str(PILOT_NETWORK))
    priority = PriorityManager()
    priority.initialize(network)
    option = priority.route_options[0]
    session = priority.create_request(
        network,
        requester_id="ambulance-demo",
        from_edge=option.recommendation.edge_ids[0],
        to_edge=option.recommendation.edge_ids[-1],
        observed_speeds={},
        excluded_edges=set(),
    )

    assert session.workflow_status == "pending"
    assert session.priority_active is False
    assert session.route.signal_id == "210591146"
    assert session.route.signal_to_edge in session.route.recommendation.edge_ids

    connection = SimpleNamespace(
        vehicletype=SimpleNamespace(
            getIDList=lambda: ["passenger"],
            copy=lambda *_args: None,
        ),
        route=SimpleNamespace(add=lambda *_args: None),
        vehicle=SimpleNamespace(add=lambda *_args, **_kwargs: None),
    )
    with pytest.raises(PriorityRequestError, match="approved request"):
        priority.activate_request(connection, network, session.request_id)

    priority.authorize_request(session.request_id, reviewed_by="Demo reviewer")
    added: dict[str, object] = {}
    connection.vehicle.add = lambda *args, **kwargs: added.update(
        args=args,
        kwargs=kwargs,
    )
    active = priority.activate_request(connection, network, session.request_id)
    expected_lane = next(
        index
        for index, lane in enumerate(
            network.edges[session.route.signal_from_edge].lanes
        )
        if lane.lane_id == session.route.signal_from_lane
    )

    assert active.workflow_status == "active"
    assert active.priority_active is True
    assert added["kwargs"]["departLane"] == str(expected_lane)


def test_priority_waits_for_matching_protected_green_and_restores_remaining_time() -> None:
    phase_duration_calls: list[float] = []
    phase_index = 0
    current_time = 10.0
    next_switch = 30.0
    light = SimpleNamespace(
        getProgram=lambda _signal_id: "0",
        getPhase=lambda _signal_id: phase_index,
        getRedYellowGreenState=lambda _signal_id: "Grr",
        getControlledLinks=lambda _signal_id: (
            (("north_0", "north_out", ""),),
            (("east_0", "east_out", ""),),
            (("west_0", "west_out", ""),),
        ),
        getNextSwitch=lambda _signal_id: next_switch,
        setPhaseDuration=lambda _signal_id, duration: (
            phase_duration_calls.append(duration)
        ),
    )
    network = SimpleNamespace(
        signal_programs={
            "210591146": {
                "0": (
                    SimpleNamespace(state="Grr", duration_s=30.0),
                    SimpleNamespace(state="yrr", duration_s=3.0),
                    SimpleNamespace(state="rrr", duration_s=1.0),
                )
            }
        }
    )
    connection = SimpleNamespace(trafficlight=light, lane=SimpleNamespace())
    controller = AdaptiveSignalController()

    controller.request_priority(
        request_id="request-1",
        signal_id="210591146",
        link_index=1,
    )
    controller.after_step(connection, network, current_time)
    assert phase_duration_calls == []

    controller.request_priority(
        request_id="request-1",
        signal_id="210591146",
        link_index=0,
    )
    controller.after_step(connection, network, current_time)
    assert phase_duration_calls == [50.0]
    assert light.getRedYellowGreenState("210591146") == "Grr"
    assert controller.last_priority_decision is not None

    controller.clear_priority(
        connection,
        network,
        simulation_time=15.0,
        step_length=1.0,
    )
    assert phase_duration_calls[-1] == 15.0


@pytest.mark.skipif(
    not PILOT_READY,
    reason="SUMO and the generated medium-demand pilot assets are required",
)
def test_fixed_adaptive_comparison_runs_paired_sumo_experiments(tmp_path) -> None:
    manager = SumoManager(default_sumo_config())
    result = run_fixed_adaptive_comparison(
        manager,
        demand_level="medium",
        output_root=tmp_path,
    )
    comparison = FixedAdaptiveComparisonResponse.model_validate(result)

    assert comparison.conditions.scenario == "islamabad_pilot"
    assert comparison.conditions.demand_level == "medium"
    assert comparison.conditions.simulation_seed == comparison.fixed_time.simulation_seed
    assert comparison.conditions.simulation_seed == comparison.adaptive.simulation_seed
    assert comparison.fixed_time.simulation_duration_seconds == 1800
    assert comparison.adaptive.simulation_duration_seconds == 1800
    assert comparison.fixed_time.scheduled_vehicles == comparison.adaptive.scheduled_vehicles
    assert comparison.conditions.adaptive_signal_ids == ("210591146",)
    assert len(comparison.metrics) == 6
    assert (tmp_path / "medium" / comparison.run_id / "comparison-results.json").is_file()
    assert manager.is_running is False


@pytest.mark.skipif(
    not PILOT_READY,
    reason="SUMO and the generated medium-demand pilot assets are required",
)
def test_live_ambulance_priority_uses_supported_green_and_releases() -> None:
    manager = SumoManager(default_sumo_config())
    manager.configure(
        build_sumo_config("islamabad_pilot", "medium"),
        scenario_id="islamabad_pilot",
        demand_level="medium",
    )
    manager.start(use_gui=False)
    try:
        option = manager._priority_manager.route_options[0]
        request = manager.create_priority_request(
            requester_id="ambulance-live-test",
            from_edge=option.recommendation.edge_ids[0],
            to_edge=option.recommendation.edge_ids[-1],
        )
        with pytest.raises(PriorityRequestError, match="approved request"):
            manager.activate_priority_request(request.request_id)

        manager.authorize_priority_request(
            request.request_id,
            reviewed_by="Automated integration test",
        )
        active = manager.activate_priority_request(request.request_id)
        assert active.vehicle_id is not None

        observed_green_extension = False
        for _ in range(240):
            manager.step(1)
            session = manager.get_priority_request(request.request_id)
            observed_green_extension |= (
                session.signal_priority_state == "green_extended"
            )
            if session.workflow_status in {"released", "completed"}:
                break

        session = manager.get_priority_request(request.request_id)
        assert observed_green_extension
        assert session.workflow_status in {"released", "completed"}
        assert session.signal_priority_state == "released"
        assert "signal priority has been released" in session.message
    finally:
        manager.stop()
