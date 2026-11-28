from dataclasses import dataclass

from simulation.protocols import TraCIConnection


@dataclass(frozen=True)
class TrafficLightTelemetry:
    traffic_light_id: str
    x: float
    y: float
    phase_index: int
    state: str
    program_id: str
    phase_duration_s: float
    next_switch_time_s: float
    phase_remaining_s: float
    controlled_links: tuple[tuple[tuple[str, str, str], ...], ...]


class TrafficLightMonitor:
    def __init__(self, connection: TraCIConnection) -> None:
        self._connection = connection

    def get_traffic_light_ids(self) -> tuple[str, ...]:
        return tuple(self._connection.trafficlight.getIDList())

    def get_traffic_lights(self) -> tuple[TrafficLightTelemetry, ...]:
        traffic_lights = self._connection.trafficlight
        simulation_time = self._connection.simulation.getTime()
        return tuple(
            TrafficLightTelemetry(
                traffic_light_id=traffic_light_id,
                x=self._connection.junction.getPosition(traffic_light_id)[0],
                y=self._connection.junction.getPosition(traffic_light_id)[1],
                phase_index=traffic_lights.getPhase(traffic_light_id),
                state=traffic_lights.getRedYellowGreenState(traffic_light_id),
                program_id=traffic_lights.getProgram(traffic_light_id),
                phase_duration_s=traffic_lights.getPhaseDuration(traffic_light_id),
                next_switch_time_s=traffic_lights.getNextSwitch(traffic_light_id),
                phase_remaining_s=max(
                    0.0,
                    traffic_lights.getNextSwitch(traffic_light_id) - simulation_time,
                ),
                controlled_links=tuple(
                    tuple(tuple(link) for link in link_group)
                    for link_group in traffic_lights.getControlledLinks(
                        traffic_light_id
                    )
                ),
            )
            for traffic_light_id in self.get_traffic_light_ids()
        )
