import xml.etree.ElementTree as ET

import pytest

import simulation.scenario_registry as registry
from simulation.exceptions import SumoConfigError


def _write_pilot_config(directory) -> bytes:
    directory.mkdir(parents=True)
    (directory / "pilot.net.xml").write_text(
        '<net><location projParameter="!" netOffset="0,0" '
        'convBoundary="0,0,1,1" origBoundary="0,0,1,1"/></net>',
        encoding="utf-8",
    )
    (directory / "demand.rou.xml").write_text("<routes/>", encoding="utf-8")
    config_path = directory / "simulation.sumocfg"
    config_path.write_text(
        """<configuration>
          <input><net-file value="pilot.net.xml"/>
            <route-files value="demand.rou.xml"/></input>
          <time><begin value="0"/><end value="120"/>
            <step-length value="0.5"/></time>
          <processing><time-to-teleport value="-1"/></processing>
          <output><tripinfo-output value="tripinfo.xml"/></output>
        </configuration>""",
        encoding="utf-8",
    )
    return config_path.read_bytes()


def test_pilot_api_config_is_isolated_from_phase_four_outputs(
    tmp_path, monkeypatch
) -> None:
    source_directory = tmp_path / "medium"
    original_config = _write_pilot_config(source_directory)
    monkeypatch.setattr(registry, "PILOT_EXPERIMENT_ROOT", tmp_path)

    config = registry.build_sumo_config("islamabad_pilot", "medium")
    root = ET.parse(config.config_file).getroot()

    assert config.config_file != source_directory / "simulation.sumocfg"
    assert config.step_length == 0.5
    assert config.network_file == source_directory / "pilot.net.xml"
    assert (config.config_file.parent / root.find("./input/route-files").get("value")).resolve() == (
        source_directory / "demand.rou.xml"
    )
    assert root.find("output") is None
    assert (source_directory / "simulation.sumocfg").read_bytes() == original_config


def test_missing_pilot_scenario_assets_are_reported_as_unavailable(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(registry, "PILOT_EXPERIMENT_ROOT", tmp_path)

    scenarios = {item.scenario_id: item for item in registry.list_scenarios()}

    assert scenarios["synthetic"].available
    assert scenarios["islamabad_pilot"].available is False
    with pytest.raises(registry.ScenarioUnavailableError, match="assets are unavailable"):
        registry.build_sumo_config("islamabad_pilot", "low")


def test_malformed_step_length_is_rejected(tmp_path) -> None:
    config_path = tmp_path / "bad.sumocfg"
    config_path.write_text(
        '<configuration><time><step-length value="invalid"/></time></configuration>',
        encoding="utf-8",
    )

    with pytest.raises(SumoConfigError, match="invalid step-length"):
        registry._configured_step_length(config_path)
