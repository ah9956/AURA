from __future__ import annotations

import logging
import socket
import subprocess
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from simulation.config import SumoConfig, load_traci
from simulation.exceptions import (
    SimulationAlreadyRunningError,
    SimulationConnectionError,
    SimulationIntelligenceUnavailableError,
    SimulationNotRunningError,
)
from simulation.adaptive_signal_controller import (
    ADAPTIVE_SIGNAL_IDS,
    AdaptiveSignalDecision,
    AdaptiveSignalController,
    ControlMode,
)
from simulation.congestion import CongestionSegment, measure_congestion
from simulation.incident_manager import (
    ActiveRoadIncident,
    IncidentManager,
    IncidentRequestError,
)
from simulation.protocols import TraCIConnection
from simulation.road_network import (
    RoadNetwork,
    RoadNetworkUnavailableError,
    load_road_network,
    network_path_key,
)
from routing.route_recommendations import (
    RouteRecommendation,
    SignalRouteRecommendation,
    recommend_routes,
)
from simulation.priority_manager import PriorityManager, PriorityRequestError, PrioritySession
from simulation.traffic_light_monitor import (
    TrafficLightMonitor,
    TrafficLightTelemetry,
)
from simulation.vehicle_monitor import VehicleMonitor, VehicleTelemetry

logger = logging.getLogger(__name__)
_LIFECYCLE_LOCK = threading.RLock()
_ACTIVE_MANAGER: SumoManager | None = None


@dataclass(frozen=True)
class SimulationStatus:
    running: bool
    simulation_time: float | None
    step_length: float
    gui: bool
    network_projection: str | None


@dataclass(frozen=True)
class LaneQueueTelemetry:
    lane_id: str
    halting_vehicle_count: int


@dataclass(frozen=True)
class SimulationMetrics:
    running_vehicle_count: int
    departed_vehicle_count: int
    arrived_vehicle_count: int
    average_speed_mps: float | None
    average_waiting_time_s: float | None
    total_waiting_time_s: float
    signal_approach_queued_vehicles: int
    signal_approach_queues: tuple[LaneQueueTelemetry, ...]


@dataclass(frozen=True)
class SimulationIntelligence:
    available: bool
    unavailable_reason: str | None
    control_mode: ControlMode
    supported_signal_ids: tuple[str, ...]
    congestion_segments: tuple[CongestionSegment, ...]
    last_signal_decision: AdaptiveSignalDecision | None
    active_incidents: tuple[ActiveRoadIncident, ...]
    priority_requests: tuple[PrioritySession, ...] = ()
    priority_route_options: tuple[SignalRouteRecommendation, ...] = ()


class SumoManager:
    def __init__(self, config: SumoConfig) -> None:
        self.config = config
        self._connection: TraCIConnection | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._traci: Any | None = None
        self._label: str | None = None
        self._gui = False
        self.scenario_id = "synthetic"
        self.demand_level: str | None = None
        self._departed_vehicle_count = 0
        self._arrived_vehicle_count = 0
        self._road_network: RoadNetwork | None = None
        self._signal_controller = AdaptiveSignalController()
        self._incident_manager = IncidentManager()
        self._priority_manager = PriorityManager()

    @property
    def is_running(self) -> bool:
        return (
            self._connection is not None
            and self._process is not None
            and self._process.poll() is None
        )

    @property
    def network_file(self) -> Path:
        return self.config.network_file

    def configure(
        self,
        config: SumoConfig,
        *,
        scenario_id: str,
        demand_level: str | None = None,
    ) -> None:
        with _LIFECYCLE_LOCK:
            if self.is_running:
                raise SimulationAlreadyRunningError(
                    "stop the running simulation before selecting another scenario"
                )
            if self._connection is not None or self._process is not None:
                self.stop()
            self.config = config
            self.scenario_id = scenario_id
            self.demand_level = demand_level
            self._departed_vehicle_count = 0
            self._arrived_vehicle_count = 0
            self._road_network = None
            self._signal_controller = AdaptiveSignalController()
            self._incident_manager = IncidentManager()
            self._priority_manager = PriorityManager()

    def start(self, *, use_gui: bool = False) -> SimulationStatus:
        global _ACTIVE_MANAGER
        with _LIFECYCLE_LOCK:
            if self.is_running:
                raise SimulationAlreadyRunningError(
                    "this SUMO manager already has a running simulation"
                )
            if self._connection is not None or self._process is not None:
                self.stop()
            if _ACTIVE_MANAGER is not None and _ACTIVE_MANAGER.is_running:
                raise SimulationAlreadyRunningError(
                    "another SUMO simulation is already running in this process"
                )

            binary = self.config.resolve_binary(use_gui=use_gui)
            traci = load_traci(self.config.sumo_home)
            port = _find_free_port()
            label = f"aura-{uuid.uuid4().hex}"
            self._departed_vehicle_count = 0
            self._arrived_vehicle_count = 0
            command = [
                binary,
                "--configuration-file",
                str(self.config.config_file),
                "--step-length",
                str(self.config.step_length),
                "--remote-port",
                str(port),
                "--no-step-log",
                "--duration-log.disable",
            ]
            process: subprocess.Popen[bytes] | None = None
            connection: TraCIConnection | None = None
            try:
                process = subprocess.Popen(
                    command,
                    cwd=self.config.config_file.parent,
                )
                connection = traci.connect(
                    port=port,
                    numRetries=50,
                    host="localhost",
                    proc=process,
                    waitBetweenRetries=0.1,
                    label=label,
                )
            except (
                OSError,
                traci.exceptions.TraCIException,
                traci.exceptions.FatalTraCIError,
            ) as error:
                _cleanup_failed_start(connection, process)
                raise SimulationConnectionError(
                    "could not start SUMO or establish the TraCI connection"
                ) from error

            self._traci = traci
            self._process = process
            self._connection = connection
            self._label = label
            self._gui = use_gui
            _ACTIVE_MANAGER = self
            if self.scenario_id == "islamabad_pilot":
                try:
                    self._road_network = load_road_network(
                        network_path_key(self.network_file)
                    )
                    self._priority_manager.initialize(self._road_network)
                except RoadNetworkUnavailableError as error:
                    self.stop()
                    raise SimulationConnectionError(
                        "could not load road metadata for the Islamabad traffic-intelligence features"
                    ) from error
            logger.info("Started SUMO simulation from %s", self.config.config_file)
            try:
                return self.get_status()
            except SimulationConnectionError:
                self.stop()
                raise

    def stop(self) -> SimulationStatus:
        global _ACTIVE_MANAGER
        with _LIFECYCLE_LOCK:
            try:
                if self._connection is not None or self._process is not None:
                    self._close_process(self._connection, self._process)
            finally:
                self._connection = None
                self._process = None
                self._traci = None
                self._label = None
                self._road_network = None
                self._signal_controller = AdaptiveSignalController()
                self._incident_manager = IncidentManager()
                self._priority_manager = PriorityManager()
                if _ACTIVE_MANAGER is self:
                    _ACTIVE_MANAGER = None
            logger.info("Stopped SUMO simulation")
            return self.get_status()

    def step(self, steps: int = 1) -> float:
        if isinstance(steps, bool) or not isinstance(steps, int) or steps < 1:
            raise ValueError("steps must be a positive integer")
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            try:
                for _ in range(steps):
                    connection.simulationStep()
                    self._departed_vehicle_count += (
                        connection.simulation.getDepartedNumber()
                    )
                    self._arrived_vehicle_count += (
                        connection.simulation.getArrivedNumber()
                    )
                    if self._road_network is not None:
                        self._priority_manager.update_before_signal_step(
                            connection,
                            self._signal_controller,
                            self._road_network,
                            connection.simulation.getTime(),
                            self.config.step_length,
                        )
                        self._signal_controller.after_step(
                            connection,
                            self._road_network,
                            connection.simulation.getTime(),
                        )
                        self._priority_manager.record_signal_decision(
                            self._signal_controller
                        )
                return connection.simulation.getTime()
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while advancing the simulation"
                ) from error

    def get_status(self) -> SimulationStatus:
        with _LIFECYCLE_LOCK:
            running = self.is_running
            simulation_time = None
            if running and self._connection is not None:
                try:
                    simulation_time = self._connection.simulation.getTime()
                except (
                    OSError,
                    self._traci.exceptions.TraCIException,
                    self._traci.exceptions.FatalTraCIError,
                ) as error:
                    self.stop()
                    raise SimulationConnectionError(
                        "could not read simulation time from TraCI"
                    ) from error
            return SimulationStatus(
                running=running,
                simulation_time=simulation_time,
                step_length=self.config.step_length,
                gui=self._gui if running else False,
                network_projection=self.config.network_projection,
            )

    def get_vehicles(self) -> tuple[VehicleTelemetry, ...]:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            try:
                return VehicleMonitor(connection).get_vehicles()
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while reading vehicle telemetry"
                ) from error

    def get_traffic_lights(self) -> tuple[TrafficLightTelemetry, ...]:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            try:
                return TrafficLightMonitor(connection).get_traffic_lights()
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while reading traffic-light telemetry"
                ) from error

    def get_metrics(self) -> SimulationMetrics:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            try:
                vehicles = VehicleMonitor(connection).get_vehicles()
                traffic_lights = TrafficLightMonitor(connection).get_traffic_lights()
                lane_ids = sorted(
                    {
                        link[0]
                        for traffic_light in traffic_lights
                        for link_group in traffic_light.controlled_links
                        for link in link_group
                        if link[0]
                    }
                )
                queues = tuple(
                    LaneQueueTelemetry(
                        lane_id=lane_id,
                        halting_vehicle_count=connection.lane.getLastStepHaltingNumber(
                            lane_id
                        ),
                    )
                    for lane_id in lane_ids
                )
                average_speed = (
                    sum(vehicle.speed_mps for vehicle in vehicles) / len(vehicles)
                    if vehicles
                    else None
                )
                average_waiting = (
                    sum(vehicle.waiting_time_s for vehicle in vehicles) / len(vehicles)
                    if vehicles
                    else None
                )
                return SimulationMetrics(
                    running_vehicle_count=len(vehicles),
                    departed_vehicle_count=self._departed_vehicle_count,
                    arrived_vehicle_count=self._arrived_vehicle_count,
                    average_speed_mps=average_speed,
                    average_waiting_time_s=average_waiting,
                    total_waiting_time_s=sum(
                        vehicle.waiting_time_s for vehicle in vehicles
                    ),
                    signal_approach_queued_vehicles=sum(
                        queue.halting_vehicle_count for queue in queues
                    ),
                    signal_approach_queues=queues,
                )
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while reading live simulation metrics"
                ) from error

    def get_traffic_intelligence(self) -> SimulationIntelligence:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            if self._road_network is None:
                return SimulationIntelligence(
                    available=False,
                    unavailable_reason=(
                        "Traffic-intelligence controls are available for the "
                        "Islamabad pilot scenario only."
                    ),
                    control_mode="fixed_time",
                    supported_signal_ids=(),
                    congestion_segments=(),
                    last_signal_decision=None,
                    active_incidents=(),
                    priority_requests=(),
                    priority_route_options=(),
                )
            try:
                vehicles = VehicleMonitor(connection).get_vehicles()
                return SimulationIntelligence(
                    available=True,
                    unavailable_reason=None,
                    control_mode=self._signal_controller.mode,
                    supported_signal_ids=ADAPTIVE_SIGNAL_IDS,
                    congestion_segments=measure_congestion(
                        vehicles,
                        self._road_network.edges,
                    ),
                    last_signal_decision=self._signal_controller.last_decision,
                    active_incidents=self._incident_manager.active_incidents,
                    priority_requests=self._priority_manager.sessions,
                    priority_route_options=self._priority_manager.route_options,
                )
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while reading traffic-intelligence telemetry"
                ) from error

    def set_control_mode(self, mode: ControlMode) -> None:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            network = self._require_intelligence_network()
            try:
                self._signal_controller.set_mode(
                    connection,
                    network,
                    mode,
                    connection.simulation.getTime(),
                    self.config.step_length,
                )
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while changing the signal-control mode"
                ) from error

    def activate_road_incident(self, edge_id: str) -> ActiveRoadIncident:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            network = self._require_intelligence_network()
            try:
                if edge_id not in network.passenger_edges:
                    raise IncidentRequestError(
                        f"road edge is not accessible to passenger vehicles: {edge_id}"
                    )
                return self._incident_manager.activate(
                    connection,
                    network.edges,
                    edge_id,
                    connection.simulation.getTime(),
                )
            except IncidentRequestError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while applying the road obstruction"
                ) from error

    def clear_road_incident(self, edge_id: str) -> ActiveRoadIncident:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            self._require_intelligence_network()
            try:
                return self._incident_manager.clear(connection, edge_id)
            except IncidentRequestError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while clearing the road obstruction"
                ) from error

    def get_route_recommendations(
        self,
        from_edge: str,
        to_edge: str,
        *,
        limit: int = 2,
    ) -> tuple[RouteRecommendation, ...]:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            network = self._require_intelligence_network()
            try:
                vehicles = VehicleMonitor(connection).get_vehicles()
                speeds: dict[str, list[float]] = {}
                for vehicle in vehicles:
                    speeds.setdefault(vehicle.road_id, []).append(vehicle.speed_mps)
                observed_speeds = {
                    edge_id: sum(edge_speeds) / len(edge_speeds)
                    for edge_id, edge_speeds in speeds.items()
                }
                excluded_edges = {
                    incident.edge_id
                    for incident in self._incident_manager.active_incidents
                }
                return recommend_routes(
                    network,
                    from_edge=from_edge,
                    to_edge=to_edge,
                    observed_speeds=observed_speeds,
                    excluded_edges=excluded_edges,
                    limit=limit,
                )
            except ValueError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while calculating route recommendations"
                ) from error

    def create_priority_request(
        self,
        *,
        requester_id: str,
        from_edge: str,
        to_edge: str,
    ) -> PrioritySession:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            network = self._require_intelligence_network()
            try:
                vehicles = VehicleMonitor(connection).get_vehicles()
                speeds: dict[str, list[float]] = {}
                for vehicle in vehicles:
                    speeds.setdefault(vehicle.road_id, []).append(vehicle.speed_mps)
                observed_speeds = {
                    edge_id: sum(edge_speeds) / len(edge_speeds)
                    for edge_id, edge_speeds in speeds.items()
                }
                excluded_edges = {
                    incident.edge_id
                    for incident in self._incident_manager.active_incidents
                }
                return self._priority_manager.create_request(
                    network,
                    requester_id=requester_id,
                    from_edge=from_edge,
                    to_edge=to_edge,
                    observed_speeds=observed_speeds,
                    excluded_edges=excluded_edges,
                )
            except PriorityRequestError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while creating a simulated priority request"
                ) from error

    def get_priority_request(self, request_id: str) -> PrioritySession:
        with _LIFECYCLE_LOCK:
            self._require_connection()
            try:
                return self._priority_manager.get_request(request_id)
            except PriorityRequestError:
                raise

    def authorize_priority_request(
        self,
        request_id: str,
        *,
        reviewed_by: str,
    ) -> PrioritySession:
        with _LIFECYCLE_LOCK:
            self._require_connection()
            try:
                return self._priority_manager.authorize_request(
                    request_id,
                    reviewed_by=reviewed_by,
                )
            except PriorityRequestError:
                raise

    def activate_priority_request(self, request_id: str) -> PrioritySession:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            try:
                return self._priority_manager.activate_request(
                    connection,
                    self._require_intelligence_network(),
                    request_id,
                )
            except PriorityRequestError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while inserting the simulated ambulance"
                ) from error

    def cancel_priority_request(self, request_id: str) -> PrioritySession:
        with _LIFECYCLE_LOCK:
            connection = self._require_connection()
            network = self._require_intelligence_network()
            try:
                return self._priority_manager.cancel_request(
                    connection,
                    self._signal_controller,
                    network,
                    request_id,
                    simulation_time=connection.simulation.getTime(),
                    step_length=self.config.step_length,
                )
            except PriorityRequestError:
                raise
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                self.stop()
                raise SimulationConnectionError(
                    "TraCI failed while releasing simulated priority"
                ) from error

    def run_fixed_adaptive_comparison(
        self,
        demand_level: str,
    ) -> dict[str, Any]:
        from simulation.scenarios.islamabad_pilot.comparison import (
            run_fixed_adaptive_comparison,
        )

        with _LIFECYCLE_LOCK:
            return run_fixed_adaptive_comparison(
                self,
                demand_level=demand_level,
            )

    def _require_connection(self) -> TraCIConnection:
        if not self.is_running or self._connection is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        return self._connection

    def _require_intelligence_network(self) -> RoadNetwork:
        if self._road_network is None:
            raise SimulationIntelligenceUnavailableError(
                "Traffic-intelligence controls are available for the Islamabad pilot scenario only."
            )
        return self._road_network

    def _close_process(
        self,
        connection: TraCIConnection | None,
        process: subprocess.Popen[bytes] | None,
    ) -> None:
        close_error: Exception | None = None
        if connection is not None:
            try:
                connection.close(wait=False)
            except (
                OSError,
                self._traci.exceptions.TraCIException,
                self._traci.exceptions.FatalTraCIError,
            ) as error:
                close_error = error

        if process is not None and process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

        if close_error is not None:
            raise SimulationConnectionError(
                "TraCI connection failed while closing the SUMO process"
            ) from close_error


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _cleanup_failed_start(
    connection: TraCIConnection | None,
    process: subprocess.Popen[bytes] | None,
) -> None:
    if connection is not None:
        try:
            connection.close(wait=False)
        except OSError:
            logger.exception("Failed to close TraCI after startup failure")
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
