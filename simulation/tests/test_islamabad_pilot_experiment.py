import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from simulation.scenarios.islamabad_pilot.experiment import (
    ExperimentError,
    load_settings,
    prepare_fixed_time_network,
    prepare_scenario,
)
from simulation.scenarios.islamabad_pilot.metrics import MetricsError, collect_metrics


def _write_signal_network(path: Path) -> None:
    path.write_text(
        """<?xml version="1.0"?>
<net>
  <location projParameter="test-projection"/>
  <edge id="a" allow="passenger"><param key="name" value="Approach A"/></edge>
  <edge id="b" allow="passenger"><param key="name" value="Approach B"/></edge>
  <junction id="signal" type="traffic_light" x="10" y="20">
    <request index="0" foes="10"/>
    <request index="1" foes="01"/>
  </junction>
  <tlLogic id="signal" type="static" programID="0">
    <phase duration="41" state="Gg"/>
  </tlLogic>
  <connection from="a" to="b" fromLane="0" toLane="0" tl="signal" linkIndex="0" dir="s"/>
  <connection from="b" to="a" fromLane="0" toLane="0" tl="signal" linkIndex="1" dir="s"/>
</net>
""",
        encoding="utf-8",
    )


def _write_route_network(path: Path) -> None:
    path.write_text(
        """<?xml version="1.0"?>
<net>
  <edge id="a" allow="passenger"/>
  <edge id="b" allow="passenger"/>
  <edge id="c" allow="passenger"/>
  <edge id="d" allow="passenger"/>
</net>
""",
        encoding="utf-8",
    )


def test_experiment_config_defines_increasing_synthetic_demand() -> None:
    settings = load_settings()

    assert settings.vehicle_composition == {"passenger": 1.0}
    assert settings.simulation_duration_seconds > settings.demand_duration_seconds
    assert (
        settings.scenarios["low"].period_seconds
        > settings.scenarios["medium"].period_seconds
        > settings.scenarios["high"].period_seconds
    )


def test_fixed_time_copy_replaces_only_conflicting_signal_program(
    tmp_path: Path,
) -> None:
    source = tmp_path / "pilot.net.xml"
    output = tmp_path / "experiment.net.xml"
    _write_signal_network(source)
    original_bytes = source.read_bytes()

    inventory = prepare_fixed_time_network(source, output)

    assert source.read_bytes() == original_bytes
    assert inventory["programs_overridden_for_conflict_safety"] == 1
    signal = inventory["signals"][0]
    assert signal["source_program_id"] == "0"
    assert signal["simulation_program_id"] == "aura_phase4_fixed"
    assert signal["source_conflicting_phase_indexes"] == [0]
    assert signal["controlled_connections"][0]["incoming_lane"] == "a_0"
    assert signal["controlled_connections"][0]["outgoing_lane"] == "b_0"

    output_root = ET.parse(output).getroot()
    logic = output_root.find("tlLogic")
    assert logic is not None
    phases = logic.findall("phase")
    assert len(phases) == 6
    assert [phase.get("duration") for phase in phases] == ["30", "3", "1"] * 2
    assert [phase.get("state") for phase in phases] == [
        "Gr",
        "yr",
        "rr",
        "rG",
        "ry",
        "rr",
    ]


def test_fixed_time_network_refuses_to_overwrite_pilot(tmp_path: Path) -> None:
    source = tmp_path / "pilot.net.xml"
    _write_signal_network(source)

    with pytest.raises(ExperimentError, match="must not overwrite"):
        prepare_fixed_time_network(source, source)


def test_demand_preparation_uses_seeded_passenger_routes_and_multiple_approaches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sumo_home = tmp_path / "sumo"
    tools = sumo_home / "tools"
    (tools / "traci").mkdir(parents=True)
    (tools / "traci" / "__init__.py").write_text("", encoding="utf-8")
    (tools / "randomTrips.py").write_text(
        """import json
import sys
from pathlib import Path

arguments = sys.argv[1:]
route_file = Path(arguments[arguments.index("--route-file") + 1])
route_file.write_text(
    '<routes><vType id="passenger" vClass="passenger" />'
    '<vehicle id="0" type="passenger" depart="1"><route edges="a b" /></vehicle>'
    '<vehicle id="1" type="passenger" depart="2"><route edges="c d" /></vehicle>'
    '</routes>',
    encoding="utf-8",
)
(Path(__file__).parent / "invocation.json").write_text(json.dumps(arguments))
print("mocked route generation")
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("SUMO_HOME", str(sumo_home))

    network = tmp_path / "pilot.net.xml"
    _write_route_network(network)
    output_root = tmp_path / "generated"
    config_path, manifest = prepare_scenario(
        "low",
        settings=load_settings(),
        output_root=output_root,
        pilot_network=network,
    )

    arguments = json.loads((tools / "invocation.json").read_text(encoding="utf-8"))
    assert arguments[arguments.index("--period") + 1] == "15.0"
    assert arguments[arguments.index("--seed") + 1] == "41024"
    assert arguments[arguments.index("--vehicle-class") + 1] == "passenger"
    assert "--random-depart" in arguments
    assert "--validate" in arguments
    assert manifest["scheduled_vehicles"] == 2
    assert manifest["unique_origin_edges"] == 2
    assert manifest["unique_destination_edges"] == 2
    assert config_path.is_file()
    config = ET.parse(config_path).getroot()
    net_file = config.find("./input/net-file")
    route_files = config.find("./input/route-files")
    assert net_file is not None
    assert route_files is not None
    assert net_file.get("value") == (
        "../islamabad-passenger-fixed.net.xml"
    )
    assert route_files.get("value") == "demand.rou.xml"


def test_metrics_separate_arrivals_running_vehicles_and_queue_samples(
    tmp_path: Path,
) -> None:
    tripinfo = tmp_path / "tripinfo.xml"
    tripinfo.write_text(
        """<tripinfos>
  <tripinfo id="arrived" arrival="100" duration="100" waitingTime="10" routeLength="1000"/>
  <tripinfo id="unfinished" arrival="-1" duration="0" waitingTime="0" routeLength="0" vaporized="end"/>
</tripinfos>
""",
        encoding="utf-8",
    )
    summary = tmp_path / "summary.xml"
    summary.write_text(
        '<summary><step time="1800" inserted="2" arrived="1" running="1" '
        'teleports="0"/></summary>',
        encoding="utf-8",
    )
    queue = tmp_path / "queues.xml"
    queue.write_text(
        '<data><lane queueing_length="0"/><lane queueing_length="2"/></data>',
        encoding="utf-8",
    )

    metrics = collect_metrics(
        tripinfo_file=tripinfo,
        summary_file=summary,
        queue_file=queue,
        scheduled_vehicles=3,
        simulation_duration_seconds=1800,
    )

    assert metrics["scheduled_vehicles"] == 3
    assert metrics["simulation_completed"] is True
    assert metrics["departed_vehicles"] == 2
    assert metrics["arrived_vehicles"] == 1
    assert metrics["still_running_at_end"] == 1
    assert metrics["not_departed_at_end"] == 1
    assert metrics["sumo_teleport_count"] == 0
    assert metrics["removed_vehicles"] == 1
    assert metrics["removed_vehicle_reasons"] == {"end": 1}
    assert metrics["all_scheduled_vehicles_arrived"] is False
    assert metrics["average_travel_time_seconds"] == 100
    assert metrics["average_waiting_time_seconds"] == 10
    assert metrics["average_speed_mps"] == 10
    assert metrics["average_queue_length_meters"] == 1
    assert metrics["maximum_queue_length_meters"] == 2
    assert metrics["vehicle_completion_status"] == "incomplete"


def test_metrics_reject_simulation_that_did_not_reach_configured_end(
    tmp_path: Path,
) -> None:
    tripinfo = tmp_path / "tripinfo.xml"
    tripinfo.write_text("<tripinfos/>", encoding="utf-8")
    summary = tmp_path / "summary.xml"
    summary.write_text(
        '<summary><step time="100" inserted="0" arrived="0" running="0"/></summary>',
        encoding="utf-8",
    )
    queue = tmp_path / "queues.xml"
    queue.write_text("<data/>", encoding="utf-8")

    with pytest.raises(MetricsError, match="ended before the configured"):
        collect_metrics(
            tripinfo_file=tripinfo,
            summary_file=summary,
            queue_file=queue,
            scheduled_vehicles=0,
            simulation_duration_seconds=1800,
        )
