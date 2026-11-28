from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from routing.route_recommendations import (
    SignalRouteRecommendation,
    build_priority_route_options,
    recommend_route_through_signal,
)
from simulation.adaptive_signal_controller import AdaptiveSignalController
from simulation.protocols import TraCIConnection
from simulation.road_network import RoadNetwork

SUPPORTED_PRIORITY_SIGNAL_IDS = ("210591146",)
AMBULANCE_VEHICLE_TYPE = "aura_ambulance"
PRIORITY_APPROACH_DISTANCE_M = 200.0

PriorityWorkflowStatus = Literal[
    "pending",
    "approved",
    "active",
    "released",
    "completed",
    "cancelled",
]
SignalPriorityState = Literal[
    "not_approaching",
    "awaiting_protected_green",
    "green_extended",
    "released",
]


class PriorityRequestError(ValueError):
    """Raised when a simulated priority request cannot be changed."""


@dataclass
class PrioritySession:
    request_id: str
    request_type: Literal["ambulance"]
    requester_id: str
    authorization_status: Literal["pending", "approved", "revoked"]
    requested_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    priority_active: bool
    workflow_status: PriorityWorkflowStatus
    from_edge: str
    to_edge: str
    route: SignalRouteRecommendation
    vehicle_id: str | None = None
    current_edge: str | None = None
    route_progress: float = 0.0
    signal_priority_state: SignalPriorityState = "not_approaching"
    message: str = "Request is awaiting explicit operator approval."


class PriorityManager:
    def __init__(self) -> None:
        self._sessions: dict[str, PrioritySession] = {}
        self._active_request_id: str | None = None
        self._route_options: tuple[SignalRouteRecommendation, ...] = ()

    @property
    def route_options(self) -> tuple[SignalRouteRecommendation, ...]:
        return self._route_options

    @property
    def sessions(self) -> tuple[PrioritySession, ...]:
        return tuple(self._sessions.values())

    def get_request(self, request_id: str) -> PrioritySession:
        return self._get_session(request_id)

    def initialize(self, network: RoadNetwork) -> None:
        self._route_options = tuple(
            option
            for signal_id in SUPPORTED_PRIORITY_SIGNAL_IDS
            for option in build_priority_route_options(
                network,
                signal_id=signal_id,
            )
        )

    def create_request(
        self,
        network: RoadNetwork,
        *,
        requester_id: str,
        from_edge: str,
        to_edge: str,
        observed_speeds: dict[str, float],
        excluded_edges: set[str],
    ) -> PrioritySession:
        if self._active_request_id is not None:
            current = self._sessions[self._active_request_id]
            if current.workflow_status in {"pending", "approved", "active"}:
                raise PriorityRequestError(
                    "resolve the existing ambulance request before creating another"
                )
            self._active_request_id = None
        if not requester_id.strip():
            raise PriorityRequestError("requester_id must not be empty")

        route = self._find_supported_route(
            network,
            from_edge=from_edge,
            to_edge=to_edge,
            observed_speeds=observed_speeds,
            excluded_edges=excluded_edges,
        )
        request_id = f"priority-{uuid4().hex[:12]}"
        session = PrioritySession(
            request_id=request_id,
            request_type="ambulance",
            requester_id=requester_id,
            authorization_status="pending",
            requested_at=datetime.now(UTC),
            reviewed_by=None,
            reviewed_at=None,
            priority_active=False,
            workflow_status="pending",
            from_edge=from_edge,
            to_edge=to_edge,
            route=route,
        )
        self._sessions[request_id] = session
        self._active_request_id = request_id
        return session

    def authorize_request(
        self,
        request_id: str,
        *,
        reviewed_by: str,
    ) -> PrioritySession:
        session = self._get_session(request_id)
        if session.workflow_status != "pending":
            raise PriorityRequestError("only a pending request can be approved")
        if not reviewed_by.strip():
            raise PriorityRequestError("reviewed_by must not be empty")
        session.authorization_status = "approved"
        session.reviewed_by = reviewed_by
        session.reviewed_at = datetime.now(UTC)
        session.workflow_status = "approved"
        session.message = (
            "Approved for the SUMO demonstration; reviewer identity is not verified."
        )
        return session

    def activate_request(
        self,
        connection: TraCIConnection,
        network: RoadNetwork,
        request_id: str,
    ) -> PrioritySession:
        session = self._get_session(request_id)
        if session.workflow_status != "approved":
            raise PriorityRequestError(
                "ambulance priority requires an approved request and reviewer metadata"
            )
        if not session.reviewed_by or not session.reviewed_at:
            raise PriorityRequestError(
                "ambulance priority requires reviewer metadata"
            )
        if "passenger" not in connection.vehicletype.getIDList():
            raise PriorityRequestError(
                "the passenger vehicle type required for the simulated ambulance is unavailable"
            )

        vehicle_id = f"aura-ambulance-{uuid4().hex[:10]}"
        route_id = f"{vehicle_id}-route"
        if AMBULANCE_VEHICLE_TYPE not in connection.vehicletype.getIDList():
            connection.vehicletype.copy("passenger", AMBULANCE_VEHICLE_TYPE)
        connection.route.add(
            route_id,
            session.route.recommendation.edge_ids,
        )
        depart_lane = "best"
        if session.route.signal_route_index == 0:
            incoming_lanes = network.edges[session.route.signal_from_edge].lanes
            depart_lane = str(
                next(
                    (
                        index
                        for index, lane in enumerate(incoming_lanes)
                        if lane.lane_id == session.route.signal_from_lane
                    ),
                    -1,
                )
            )
            if depart_lane == "-1":
                raise PriorityRequestError(
                    "the supported signal approach lane is missing from the SUMO network"
                )
        connection.vehicle.add(
            vehicle_id,
            route_id,
            AMBULANCE_VEHICLE_TYPE,
            depart="now",
            departLane=depart_lane,
            departPos="base",
            departSpeed="0",
        )
        session.vehicle_id = vehicle_id
        session.priority_active = True
        session.workflow_status = "active"
        session.message = (
            "Simulated ambulance inserted on a passenger-accessible route; "
            "signal priority waits for its protected green movement."
        )
        session.signal_priority_state = "not_approaching"
        return session

    def cancel_request(
        self,
        connection: TraCIConnection,
        controller: AdaptiveSignalController,
        network: RoadNetwork,
        request_id: str,
        *,
        simulation_time: float,
        step_length: float,
    ) -> PrioritySession:
        session = self._get_session(request_id)
        if session.workflow_status in {"cancelled", "completed", "released"}:
            return session
        if session.priority_active:
            controller.clear_priority(
                connection,
                network,
                simulation_time=simulation_time,
                step_length=step_length,
            )
        session.priority_active = False
        session.authorization_status = "revoked"
        session.workflow_status = "cancelled"
        session.signal_priority_state = "released"
        session.message = (
            "Priority was cancelled and any signal extension was released; "
            "the simulated ambulance continues on its route."
        )
        if self._active_request_id == request_id:
            self._active_request_id = None
        return session

    def update_before_signal_step(
        self,
        connection: TraCIConnection,
        controller: AdaptiveSignalController,
        network: RoadNetwork,
        simulation_time: float,
        step_length: float,
    ) -> None:
        if self._active_request_id is None:
            return
        session = self._sessions[self._active_request_id]
        if not session.priority_active or session.vehicle_id is None:
            return

        if session.vehicle_id in connection.simulation.getArrivedIDList():
            self._finish_request(
                session,
                connection,
                controller,
                network,
                simulation_time,
                step_length,
                completed=True,
            )
            return
        if session.vehicle_id not in connection.vehicle.getIDList():
            session.message = "Simulated ambulance is waiting to enter the network."
            return

        route_index = connection.vehicle.getRouteIndex(session.vehicle_id)
        if route_index > session.route.signal_route_index:
            self._finish_request(
                session,
                connection,
                controller,
                network,
                simulation_time,
                step_length,
                completed=False,
            )
            return

        route = connection.vehicle.getRoute(session.vehicle_id)
        session.current_edge = connection.vehicle.getRoadID(session.vehicle_id)
        session.route_progress = self._route_progress(
            connection,
            network,
            session.vehicle_id,
            route,
            route_index,
        )
        if route_index != session.route.signal_route_index:
            session.signal_priority_state = "not_approaching"
            session.message = (
                "Simulated ambulance is following its calculated route toward "
                f"signal {session.route.signal_id}."
            )
            return

        lane_id = connection.vehicle.getLaneID(session.vehicle_id)
        lane_remaining_m = max(
            0.0,
            connection.lane.getLength(lane_id)
            - connection.vehicle.getLanePosition(session.vehicle_id),
        )
        if lane_remaining_m > PRIORITY_APPROACH_DISTANCE_M:
            session.signal_priority_state = "not_approaching"
            session.message = (
                f"Simulated ambulance is {lane_remaining_m:.0f} m from "
                f"signal {session.route.signal_id}; priority is not yet requested."
            )
            return

        if (
            lane_id.startswith(":")
            and session.signal_priority_state
            in {"awaiting_protected_green", "green_extended"}
        ):
            session.message = (
                "The ambulance is traversing the junction; retaining its request "
                "for the previously verified protected movement."
            )
            return

        movement = next(
            (
                movement
                for movement in network.signal_connections
                if movement.signal_id == session.route.signal_id
                and movement.from_edge == session.route.signal_from_edge
                and movement.to_edge == session.route.signal_to_edge
                and movement.from_lane == lane_id
                and route_index + 1 < len(route)
                and route[route_index + 1] == movement.to_edge
            ),
            None,
        )
        if movement is None:
            session.signal_priority_state = "awaiting_protected_green"
            session.message = (
                "The ambulance approach has no verified controlled movement; "
                "signal priority is not applied."
            )
            controller.clear_priority(
                connection,
                network,
                simulation_time=simulation_time,
                step_length=step_length,
            )
            return

        controller.request_priority(
            request_id=session.request_id,
            signal_id=movement.signal_id,
            link_index=movement.link_index,
        )
        session.signal_priority_state = "awaiting_protected_green"
        session.message = (
            f"Waiting for the protected green movement at signal "
            f"{movement.signal_id}; no phase is skipped."
        )

    def record_signal_decision(
        self,
        controller: AdaptiveSignalController,
    ) -> None:
        if self._active_request_id is None:
            return
        session = self._sessions[self._active_request_id]
        decision = controller.last_priority_decision
        if (
            session.priority_active
            and decision is not None
            and decision.request_id == session.request_id
        ):
            session.signal_priority_state = "green_extended"
            session.message = decision.reason

    def _find_supported_route(
        self,
        network: RoadNetwork,
        *,
        from_edge: str,
        to_edge: str,
        observed_speeds: dict[str, float],
        excluded_edges: set[str],
    ) -> SignalRouteRecommendation:
        failures: list[str] = []
        for signal_id in SUPPORTED_PRIORITY_SIGNAL_IDS:
            try:
                return recommend_route_through_signal(
                    network,
                    from_edge=from_edge,
                    to_edge=to_edge,
                    signal_id=signal_id,
                    observed_speeds=observed_speeds,
                    excluded_edges=excluded_edges,
                )
            except ValueError as error:
                failures.append(str(error))
        raise PriorityRequestError(
            failures[-1]
            if failures
            else "no supported signal has a protected route movement"
        )

    def _finish_request(
        self,
        session: PrioritySession,
        connection: TraCIConnection,
        controller: AdaptiveSignalController,
        network: RoadNetwork,
        simulation_time: float,
        step_length: float,
        *,
        completed: bool,
    ) -> None:
        controller.clear_priority(
            connection,
            network,
            simulation_time=simulation_time,
            step_length=step_length,
        )
        session.priority_active = False
        session.signal_priority_state = "released"
        if completed:
            session.workflow_status = "completed"
            session.route_progress = 1.0
            session.message = (
                "Simulated ambulance arrived; signal priority has been released."
            )
        else:
            session.workflow_status = "released"
            session.message = (
                f"Simulated ambulance passed signal {session.route.signal_id}; "
                "signal priority has been released."
            )
        if self._active_request_id == session.request_id:
            self._active_request_id = None

    def _get_session(self, request_id: str) -> PrioritySession:
        try:
            return self._sessions[request_id]
        except KeyError as error:
            raise PriorityRequestError(
                f"unknown priority request: {request_id}"
            ) from error

    @staticmethod
    def _route_progress(
        connection: TraCIConnection,
        network: RoadNetwork,
        vehicle_id: str,
        route: tuple[str, ...],
        route_index: int,
    ) -> float:
        if not route or route_index < 0:
            return 0.0
        total_distance = sum(
            network.edges[edge_id].length_m
            for edge_id in route
            if edge_id in network.edges
        )
        if total_distance <= 0:
            return 0.0
        travelled_distance = sum(
            network.edges[edge_id].length_m
            for edge_id in route[:route_index]
            if edge_id in network.edges
        )
        travelled_distance += min(
            network.edges[route[route_index]].length_m,
            max(0.0, connection.vehicle.getLanePosition(vehicle_id)),
        )
        return min(1.0, travelled_distance / total_distance)
