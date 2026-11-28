from __future__ import annotations

import asyncio
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from starlette.concurrency import run_in_threadpool

from backend.app.schemas.comparison import (
    ComparisonRequest,
    FixedAdaptiveComparisonResponse,
)
from backend.app.schemas.simulation import (
    SimulationLaneQueueResponse,
    SimulationMetricsResponse,
    SimulationScenarioResponse,
    SimulationScenariosResponse,
    SimulationStartRequest,
    SimulationStatusResponse,
    SimulationStepRequest,
    SimulationStepResponse,
    SimulationStreamErrorMessage,
    SimulationTrafficLightResponse,
    SimulationTrafficLightsResponse,
    SimulationUpdateMessage,
    SimulationVehicleResponse,
    SimulationVehiclesResponse,
)
from backend.app.schemas.common import GeoPoint
from backend.app.schemas.incident import Incident, IncidentSeverity, IncidentStatus
from backend.app.schemas.priority import (
    PriorityAuthorizationRequest,
    PriorityRequest,
    PriorityRequestCreate,
    PriorityRequestResponse,
    PriorityRequestType,
    PriorityRouteOptionResponse,
    PriorityStatus,
)
from backend.app.schemas.intelligence import (
    CongestionSegmentResponse,
    RouteAlternativesRequest,
    RouteAlternativesResponse,
    RouteRecommendationResponse,
    SignalControlModeRequest,
    SignalDecisionResponse,
    SimulationIncidentRequest,
    SimulationIncidentResponse,
    TrafficIntelligenceResponse,
)
from backend.app.schemas.traffic import ObservationSource
from simulation.config import default_sumo_config
from simulation.coordinate_converter import NetworkCoordinateConverter
from simulation.exceptions import (
    CoordinateConversionError,
    SimulationAlreadyRunningError,
    SimulationConnectionError,
    SimulationIntelligenceUnavailableError,
    SimulationError,
    SimulationNotRunningError,
    SumoNotInstalledError,
)
from simulation.network_geometry import (
    NetworkGeometryUnavailableError,
    get_pilot_network_geojson,
)
from simulation.scenario_registry import (
    ScenarioUnavailableError,
    build_sumo_config,
    list_scenarios,
)
from simulation.sumo_manager import SimulationMetrics, SumoManager, SimulationStatus
from simulation.incident_manager import ActiveRoadIncident, IncidentRequestError
from simulation.priority_manager import PriorityRequestError, PrioritySession
from simulation.scenarios.islamabad_pilot.comparison import ComparisonError
from routing.route_recommendations import RouteRecommendation

router = APIRouter(prefix="/api/simulation", tags=["simulation"])
_simulation_manager = SumoManager(default_sumo_config())


def get_simulation_manager() -> SumoManager:
    return _simulation_manager


@lru_cache(maxsize=8)
def _coordinate_converter(network_file: str) -> NetworkCoordinateConverter:
    return NetworkCoordinateConverter.from_network_file(Path(network_file))


def _status_response(manager: Any, result: SimulationStatus) -> SimulationStatusResponse:
    return SimulationStatusResponse(
        **asdict(result),
        scenario=getattr(manager, "scenario_id", "synthetic"),
        demand_level=getattr(manager, "demand_level", None),
    )


def _converter_for(
    manager: Any, network_projection: str | None
) -> NetworkCoordinateConverter | None:
    if not network_projection or network_projection == "!":
        return None
    try:
        return _coordinate_converter(str(manager.network_file))
    except CoordinateConversionError:
        raise
    except AttributeError:
        raise CoordinateConversionError(
            "network path is unavailable for geographic coordinate conversion"
        ) from None


def _vehicle_response(
    vehicle: Any,
    converter: NetworkCoordinateConverter | None,
) -> SimulationVehicleResponse:
    longitude = latitude = None
    if converter is not None:
        longitude, latitude = converter.network_xy_to_wgs84(
            x=vehicle.x,
            y=vehicle.y,
        )
    return SimulationVehicleResponse(
        vehicle_id=vehicle.vehicle_id,
        x=vehicle.x,
        y=vehicle.y,
        speed_mps=vehicle.speed_mps,
        road_id=vehicle.road_id,
        longitude=longitude,
        latitude=latitude,
        heading_degrees=vehicle.heading_degrees,
        vehicle_type=vehicle.vehicle_type,
        waiting_time_s=vehicle.waiting_time_s,
    )


def _traffic_light_response(
    traffic_light: Any,
    converter: NetworkCoordinateConverter | None,
) -> SimulationTrafficLightResponse:
    longitude = latitude = None
    if converter is not None:
        longitude, latitude = converter.network_xy_to_wgs84(
            x=traffic_light.x,
            y=traffic_light.y,
        )
    return SimulationTrafficLightResponse(
        traffic_light_id=traffic_light.traffic_light_id,
        x=traffic_light.x,
        y=traffic_light.y,
        longitude=longitude,
        latitude=latitude,
        phase_index=traffic_light.phase_index,
        state=traffic_light.state,
        program_id=traffic_light.program_id,
        phase_duration_s=traffic_light.phase_duration_s,
        next_switch_time_s=traffic_light.next_switch_time_s,
        phase_remaining_s=traffic_light.phase_remaining_s,
        controlled_links=traffic_light.controlled_links,
    )


def _metrics_response(
    metrics: SimulationMetrics,
    simulation_time: float,
) -> SimulationMetricsResponse:
    return SimulationMetricsResponse(
        simulation_time=simulation_time,
        running_vehicle_count=metrics.running_vehicle_count,
        departed_vehicle_count=metrics.departed_vehicle_count,
        arrived_vehicle_count=metrics.arrived_vehicle_count,
        average_speed_mps=metrics.average_speed_mps,
        average_waiting_time_s=metrics.average_waiting_time_s,
        total_waiting_time_s=metrics.total_waiting_time_s,
        signal_approach_queued_vehicles=metrics.signal_approach_queued_vehicles,
        signal_approach_queues=tuple(
            SimulationLaneQueueResponse(
                lane_id=queue.lane_id,
                halting_vehicle_count=queue.halting_vehicle_count,
            )
            for queue in metrics.signal_approach_queues
        ),
    )


def _incident_response(
    manager: Any,
    incident: ActiveRoadIncident,
    *,
    status_value: IncidentStatus = IncidentStatus.CONFIRMED,
) -> SimulationIncidentResponse:
    try:
        feature = next(
            feature
            for feature in get_pilot_network_geojson()["features"]
            if feature.get("properties", {}).get("edge_id") == incident.edge_id
        )
    except StopIteration as error:
        raise NetworkGeometryUnavailableError(
            f"SUMO road geometry is unavailable for edge {incident.edge_id}"
        ) from error
    coordinates = feature["geometry"]["coordinates"]
    longitude, latitude = coordinates[len(coordinates) // 2]
    return SimulationIncidentResponse(
        incident=Incident(
            incident_id=incident.incident_id,
            incident_type="road_obstruction",
            severity=IncidentSeverity.HIGH,
            status=status_value,
            location=GeoPoint(longitude=longitude, latitude=latitude),
            reported_at=incident.reported_at,
            source=ObservationSource.SIMULATION,
            source_id=incident.edge_id,
            confidence=1.0,
            provenance={
                "scenario": getattr(manager, "scenario_id", "islamabad_pilot"),
                "simulation_time_s": str(incident.started_at_simulation_time),
                "restriction": (
                    f"all lanes on the edge are limited to "
                    f"{incident.speed_limit_mps} m/s"
                ),
            },
        ),
        edge_id=incident.edge_id,
        speed_restriction_mps=incident.speed_limit_mps,
        started_at_simulation_time=incident.started_at_simulation_time,
    )


def _priority_request_response(session: PrioritySession) -> PriorityRequestResponse:
    request = PriorityRequest(
        request_id=session.request_id,
        request_type=PriorityRequestType.AMBULANCE,
        requester_id=session.requester_id,
        authorization_status=PriorityStatus(session.authorization_status),
        requested_at=session.requested_at,
        reviewed_by=session.reviewed_by,
        reviewed_at=session.reviewed_at,
        priority_active=session.priority_active,
    )
    route = session.route.recommendation
    return PriorityRequestResponse(
        request=request,
        workflow_status=session.workflow_status,
        from_edge=session.from_edge,
        to_edge=session.to_edge,
        route_edge_ids=route.edge_ids,
        route_distance_m=route.distance_m,
        estimated_travel_time_s=route.estimated_travel_time_s,
        route_status=(
            "in_simulation" if session.vehicle_id is not None else "calculated_not_driven"
        ),
        supported_signal_ids=(session.route.signal_id,),
        signal_priority_state=session.signal_priority_state,
        vehicle_id=session.vehicle_id,
        current_edge=session.current_edge,
        route_progress=session.route_progress,
        message=session.message,
    )


def _intelligence_response(
    manager: Any,
    simulation_time: float,
) -> TrafficIntelligenceResponse:
    intelligence = manager.get_traffic_intelligence()
    decision = intelligence.last_signal_decision
    return TrafficIntelligenceResponse(
        available=intelligence.available,
        unavailable_reason=intelligence.unavailable_reason,
        simulation_time=simulation_time,
        control_mode=intelligence.control_mode,
        supported_signal_ids=intelligence.supported_signal_ids,
        last_signal_decision=(
            SignalDecisionResponse(**asdict(decision)) if decision else None
        ),
        congestion_segments=tuple(
            CongestionSegmentResponse(
                edge_id=segment.edge_id,
                road_name=segment.road_name,
                level=segment.level,
                vehicle_count=segment.vehicle_count,
                average_speed_mps=segment.average_speed_mps,
                average_waiting_time_s=segment.average_waiting_time_s,
                stopped_vehicle_count=segment.stopped_vehicle_count,
                density_vehicles_per_km_lane=segment.density_vehicles_per_km_lane,
            )
            for segment in intelligence.congestion_segments
        ),
        active_incidents=tuple(
            _incident_response(manager, incident)
            for incident in intelligence.active_incidents
        ),
        priority_requests=tuple(
            _priority_request_response(session)
            for session in intelligence.priority_requests
        ),
        priority_route_options=tuple(
            PriorityRouteOptionResponse(
                from_edge=option.recommendation.edge_ids[0],
                to_edge=option.recommendation.edge_ids[-1],
                edge_ids=option.recommendation.edge_ids,
                distance_m=option.recommendation.distance_m,
                estimated_travel_time_s=(
                    option.recommendation.estimated_travel_time_s
                ),
                signal_id=option.signal_id,
            )
            for option in intelligence.priority_route_options
        ),
    )


def _route_alternatives_response(
    manager: Any,
    request: RouteAlternativesRequest,
) -> RouteAlternativesResponse:
    status_result = manager.get_status()
    if not status_result.running or status_result.simulation_time is None:
        raise SimulationNotRunningError("no SUMO simulation is running")
    routes: tuple[RouteRecommendation, ...] = manager.get_route_recommendations(
        request.from_edge,
        request.to_edge,
        limit=request.limit,
    )
    return RouteAlternativesResponse(
        simulation_time=status_result.simulation_time,
        from_edge=request.from_edge,
        to_edge=request.to_edge,
        routes=tuple(
            RouteRecommendationResponse(
                route_id=f"recommendation-{index + 1}",
                edge_ids=route.edge_ids,
                distance_m=route.distance_m,
                estimated_travel_time_s=route.estimated_travel_time_s,
                observed_edge_count=route.observed_edge_count,
            )
            for index, route in enumerate(routes)
        ),
        methodology=(
            "Calculated on the SUMO road graph using live average speeds on "
            "occupied edges and SUMO speed limits elsewhere. Active obstruction "
            "edges are avoided where a connected alternative exists. These are "
            "recommendations; vehicles are not rerouted."
        ),
    )


def _live_update(manager: Any) -> SimulationUpdateMessage:
    current_status = manager.get_status()
    if not current_status.running or current_status.simulation_time is None:
        raise SimulationNotRunningError("no SUMO simulation is running")
    converter = _converter_for(manager, current_status.network_projection)
    vehicles = manager.get_vehicles()
    traffic_lights = manager.get_traffic_lights()
    metrics = manager.get_metrics()
    return SimulationUpdateMessage(
        scenario=getattr(manager, "scenario_id", "synthetic"),
        demand_level=getattr(manager, "demand_level", None),
        simulation_time=current_status.simulation_time,
        vehicles=tuple(_vehicle_response(vehicle, converter) for vehicle in vehicles),
        traffic_lights=tuple(
            _traffic_light_response(traffic_light, converter)
            for traffic_light in traffic_lights
        ),
        metrics=_metrics_response(metrics, current_status.simulation_time),
        intelligence=_intelligence_response(manager, current_status.simulation_time),
    )


@router.get("/scenarios", response_model=SimulationScenariosResponse)
def get_scenarios() -> SimulationScenariosResponse:
    return SimulationScenariosResponse(
        scenarios=tuple(
            SimulationScenarioResponse(**asdict(scenario))
            for scenario in list_scenarios()
        )
    )


@router.get("/network")
def get_network_geometry() -> dict[str, Any]:
    try:
        return get_pilot_network_geojson()
    except NetworkGeometryUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/status", response_model=SimulationStatusResponse)
def get_status(
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationStatusResponse:
    try:
        result = manager.get_status()
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return _status_response(manager, result)


@router.post(
    "/start",
    response_model=SimulationStatusResponse,
    status_code=status.HTTP_200_OK,
)
def start_simulation(
    request: SimulationStartRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationStatusResponse:
    try:
        config = build_sumo_config(
            request.scenario,
            request.demand_level,
            step_length=(
                getattr(getattr(manager, "config", None), "step_length", 1.0)
                if request.scenario == "synthetic"
                else 1.0
            ),
        )
        manager.configure(
            config,
            scenario_id=request.scenario,
            demand_level=request.demand_level,
        )
        result = manager.start(use_gui=request.use_gui)
    except SimulationAlreadyRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (ScenarioUnavailableError, SumoNotInstalledError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return _status_response(manager, result)


@router.post("/step", response_model=SimulationStepResponse)
def step_simulation(
    request: SimulationStepRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationStepResponse:
    try:
        simulation_time = manager.step(request.steps)
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return SimulationStepResponse(
        steps_advanced=request.steps,
        simulation_time=simulation_time,
    )


@router.post("/stop", response_model=SimulationStatusResponse)
def stop_simulation(
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationStatusResponse:
    try:
        result = manager.stop()
    except SimulationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return _status_response(manager, result)


@router.get("/vehicles", response_model=SimulationVehiclesResponse)
def get_vehicles(
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationVehiclesResponse:
    try:
        current_status = manager.get_status()
        if not current_status.running or current_status.simulation_time is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        converter = _converter_for(manager, current_status.network_projection)
        vehicles = manager.get_vehicles()
        vehicle_responses = tuple(
            _vehicle_response(vehicle, converter) for vehicle in vehicles
        )
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (SimulationConnectionError, CoordinateConversionError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return SimulationVehiclesResponse(
        simulation_time=current_status.simulation_time,
        network_projection=current_status.network_projection,
        vehicles=vehicle_responses,
    )


@router.get("/traffic-lights", response_model=SimulationTrafficLightsResponse)
def get_traffic_lights(
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationTrafficLightsResponse:
    try:
        current_status = manager.get_status()
        if not current_status.running or current_status.simulation_time is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        converter = _converter_for(manager, current_status.network_projection)
        traffic_lights = manager.get_traffic_lights()
        traffic_light_responses = tuple(
            _traffic_light_response(traffic_light, converter)
            for traffic_light in traffic_lights
        )
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (SimulationConnectionError, CoordinateConversionError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return SimulationTrafficLightsResponse(
        simulation_time=current_status.simulation_time,
        traffic_lights=traffic_light_responses,
    )


@router.get("/metrics", response_model=SimulationMetricsResponse)
def get_metrics(
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationMetricsResponse:
    try:
        current_status = manager.get_status()
        if not current_status.running or current_status.simulation_time is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        metrics = manager.get_metrics()
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return _metrics_response(metrics, current_status.simulation_time)


@router.get("/intelligence", response_model=TrafficIntelligenceResponse)
def get_traffic_intelligence(
    manager: SumoManager = Depends(get_simulation_manager),
) -> TrafficIntelligenceResponse:
    try:
        current_status = manager.get_status()
        if not current_status.running or current_status.simulation_time is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        return _intelligence_response(manager, current_status.simulation_time)
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/control-mode",
    response_model=TrafficIntelligenceResponse,
)
def set_signal_control_mode(
    request: SignalControlModeRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> TrafficIntelligenceResponse:
    try:
        manager.set_control_mode(request.mode)
        status_result = manager.get_status()
        if status_result.simulation_time is None:
            raise SimulationNotRunningError("no SUMO simulation is running")
        return _intelligence_response(manager, status_result.simulation_time)
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/incidents",
    response_model=SimulationIncidentResponse,
    status_code=status.HTTP_201_CREATED,
)
def activate_road_incident(
    request: SimulationIncidentRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationIncidentResponse:
    try:
        incident = manager.activate_road_incident(request.edge_id)
        return _incident_response(manager, incident)
    except IncidentRequestError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except NetworkGeometryUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.delete(
    "/intelligence/incidents/{edge_id}",
    response_model=SimulationIncidentResponse,
)
def clear_road_incident(
    edge_id: str,
    manager: SumoManager = Depends(get_simulation_manager),
) -> SimulationIncidentResponse:
    try:
        incident = manager.clear_road_incident(edge_id)
        return _incident_response(
            manager,
            incident,
            status_value=IncidentStatus.RESOLVED,
        )
    except IncidentRequestError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except NetworkGeometryUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/routes",
    response_model=RouteAlternativesResponse,
)
def get_route_alternatives(
    request: RouteAlternativesRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> RouteAlternativesResponse:
    try:
        return _route_alternatives_response(manager, request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/priority-requests",
    response_model=PriorityRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_priority_request(
    request: PriorityRequestCreate,
    manager: SumoManager = Depends(get_simulation_manager),
) -> PriorityRequestResponse:
    try:
        session = manager.create_priority_request(
            requester_id=request.requester_id,
            from_edge=request.from_edge,
            to_edge=request.to_edge,
        )
        return _priority_request_response(session)
    except PriorityRequestError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/priority-requests/{request_id}/authorize",
    response_model=PriorityRequestResponse,
)
def authorize_priority_request(
    request_id: str,
    request: PriorityAuthorizationRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> PriorityRequestResponse:
    try:
        session = manager.authorize_priority_request(
            request_id,
            reviewed_by=request.reviewed_by,
        )
        return _priority_request_response(session)
    except PriorityRequestError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/intelligence/priority-requests/{request_id}/activate",
    response_model=PriorityRequestResponse,
)
def activate_priority_request(
    request_id: str,
    manager: SumoManager = Depends(get_simulation_manager),
) -> PriorityRequestResponse:
    try:
        pending = manager.get_priority_request(request_id)
        PriorityRequest(
            request_id=pending.request_id,
            request_type=PriorityRequestType.AMBULANCE,
            requester_id=pending.requester_id,
            authorization_status=PriorityStatus(pending.authorization_status),
            requested_at=pending.requested_at,
            reviewed_by=pending.reviewed_by,
            reviewed_at=pending.reviewed_at,
            priority_active=pending.priority_active,
        ).activate_priority()
        return _priority_request_response(
            manager.activate_priority_request(request_id)
        )
    except PermissionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except PriorityRequestError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.delete(
    "/intelligence/priority-requests/{request_id}",
    response_model=PriorityRequestResponse,
)
def cancel_priority_request(
    request_id: str,
    manager: SumoManager = Depends(get_simulation_manager),
) -> PriorityRequestResponse:
    try:
        return _priority_request_response(
            manager.cancel_priority_request(request_id)
        )
    except PriorityRequestError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except SimulationNotRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationIntelligenceUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/comparison",
    response_model=FixedAdaptiveComparisonResponse,
)
def run_fixed_adaptive_comparison(
    request: ComparisonRequest,
    manager: SumoManager = Depends(get_simulation_manager),
) -> FixedAdaptiveComparisonResponse:
    try:
        return FixedAdaptiveComparisonResponse.model_validate(
            manager.run_fixed_adaptive_comparison(request.demand_level)
        )
    except SimulationAlreadyRunningError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ComparisonError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except SimulationConnectionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.websocket("/ws")
async def simulation_websocket(
    websocket: WebSocket,
    interval_seconds: float = Query(default=1.0, gt=0, le=10),
    manager: SumoManager = Depends(get_simulation_manager),
) -> None:
    await websocket.accept()
    try:
        while True:
            await run_in_threadpool(manager.step, 1)
            update = await run_in_threadpool(_live_update, manager)
            await websocket.send_json(update.model_dump(mode="json"))
            await asyncio.sleep(interval_seconds)
    except WebSocketDisconnect:
        return
    except (
        SimulationNotRunningError,
        SimulationConnectionError,
        CoordinateConversionError,
    ) as error:
        try:
            await websocket.send_json(
                SimulationStreamErrorMessage(detail=str(error)).model_dump(mode="json")
            )
            await websocket.close(code=1011)
        except WebSocketDisconnect:
            return
