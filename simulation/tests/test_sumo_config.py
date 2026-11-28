from pathlib import Path

import pytest

from simulation.config import SumoConfig, default_sumo_config, load_traci
from simulation.exceptions import SumoConfigError, SumoNotInstalledError


def test_synthetic_sumo_configuration_and_network_are_valid() -> None:
    config = default_sumo_config(step_length=0.25)

    assert config.config_file.is_file()
    assert config.network_file.is_file()
    assert config.network_projection == "!"
    assert config.step_length == 0.25


@pytest.mark.parametrize("step_length", [0, -1, float("inf"), float("nan")])
def test_sumo_configuration_rejects_invalid_step_length(step_length: float) -> None:
    with pytest.raises(SumoConfigError, match="step_length"):
        SumoConfig(
            config_file=default_sumo_config().config_file,
            step_length=step_length,
        )


def test_sumo_configuration_rejects_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(SumoConfigError, match="does not exist"):
        SumoConfig(config_file=tmp_path / "missing.sumocfg")


def test_sumo_configuration_rejects_missing_network_reference(
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "invalid.sumocfg"
    config_file.write_text(
        '<configuration><input><net-file value="missing.net.xml"/>'
        "</input></configuration>",
        encoding="utf-8",
    )

    with pytest.raises(SumoConfigError, match="network file does not exist"):
        SumoConfig(config_file=config_file)


def test_missing_sumo_binary_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    config = default_sumo_config()
    monkeypatch.setattr("simulation.config.shutil.which", lambda _: None)
    monkeypatch.setattr("simulation.config.discover_sumo_home", lambda: None)

    with pytest.raises(SumoNotInstalledError, match="sumo is not installed"):
        config.resolve_binary()


def test_missing_sumo_gui_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    config = default_sumo_config()
    monkeypatch.setattr(
        "simulation.config.shutil.which",
        lambda name: "/usr/bin/sumo" if name == "sumo" else None,
    )
    monkeypatch.setattr("simulation.config.discover_sumo_home", lambda: None)

    with pytest.raises(SumoNotInstalledError, match="sumo-gui is not installed"):
        config.resolve_binary(use_gui=True)


def test_sumo_binary_can_be_resolved_from_sumo_home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binary = tmp_path / "bin" / "sumo"
    binary.parent.mkdir()
    binary.touch()
    binary.chmod(0o755)
    config = default_sumo_config()
    monkeypatch.setattr("simulation.config.shutil.which", lambda _: None)
    monkeypatch.setattr("simulation.config.discover_sumo_home", lambda: tmp_path)

    assert config.resolve_binary() == str(binary)


def test_missing_sumo_python_tools_are_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("simulation.config.discover_sumo_home", lambda: None)

    with pytest.raises(SumoNotInstalledError, match="Python tools were not found"):
        load_traci()
