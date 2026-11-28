from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from backend.app.schemas import (
    GeoPoint,
    Incident,
    IncidentSeverity,
    IncidentStatus,
    ObservationSource,
    PriorityRequest,
    PriorityRequestType,
    PriorityStatus,
    Route,
    RouteSource,
    TrafficObservation,
    VehicleState,
    VehicleType,
)


def test_geographic_coordinates_are_longitude_then_latitude() -> None:
    point = GeoPoint(longitude=73.06, latitude=33.69)

    assert point.longitude == 73.06
    assert point.latitude == 33.69
    with pytest.raises(ValidationError):
        GeoPoint(longitude=181, latitude=33.69)
    with pytest.raises(ValidationError):
        GeoPoint(longitude=73.06, latitude=-91)


def test_traffic_observation_requires_source_time_and_bounded_confidence() -> None:
    observation = TrafficObservation(
        observation_id="obs-1",
        source=ObservationSource.CAMERA,
        source_id="camera-17",
        observed_at=datetime(2026, 1, 1, tzinfo=UTC),
        confidence=0.92,
        provenance={"model": "detector-v1"},
        location=GeoPoint(longitude=73.06, latitude=33.69),
        vehicles=(
            VehicleState(
                vehicle_id="vehicle-1",
                vehicle_type=VehicleType.CAR,
                position=GeoPoint(longitude=73.06, latitude=33.69),
                speed_mps=8.5,
                heading_degrees=180,
            ),
        ),
    )

    assert observation.source is ObservationSource.CAMERA
    assert observation.vehicles[0].vehicle_id == "vehicle-1"
    with pytest.raises(ValidationError):
        TrafficObservation(
            observation_id="obs-2",
            source=ObservationSource.SIMULATION,
            source_id="sumo-run-1",
            observed_at=datetime(2026, 1, 1, tzinfo=UTC),
            confidence=1.1,
            location=GeoPoint(longitude=73.06, latitude=33.69),
        )
    with pytest.raises(ValidationError):
        TrafficObservation(
            observation_id="obs-3",
            source=ObservationSource.SIMULATION,
            source_id="sumo-run-1",
            observed_at=datetime(2026, 1, 1),
            confidence=1,
            location=GeoPoint(longitude=73.06, latitude=33.69),
        )


def test_incident_and_route_contracts_validate_provenance_and_geometry() -> None:
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    point = GeoPoint(longitude=73.06, latitude=33.69)
    incident = Incident(
        incident_id="incident-1",
        incident_type="road closure",
        severity=IncidentSeverity.HIGH,
        status=IncidentStatus.REPORTED,
        location=point,
        reported_at=timestamp,
        source=ObservationSource.EXTERNAL,
        source_id="provider-record-42",
        confidence=0.8,
        provenance={"provider": "city-feed"},
    )
    route = Route(
        route_id="route-1",
        waypoints=(point, GeoPoint(longitude=73.1, latitude=33.7)),
        distance_m=5200,
        estimated_duration_s=900,
        created_at=timestamp,
        source=RouteSource.SIMULATION,
        provenance={"scenario": "demo"},
    )

    assert incident.source_id == "provider-record-42"
    assert len(route.waypoints) == 2
    with pytest.raises(ValidationError):
        Route(
            route_id="route-2",
            waypoints=(point,),
            distance_m=0,
            estimated_duration_s=900,
            created_at=timestamp,
            source=RouteSource.OPERATOR,
        )


def test_priority_activation_requires_approval_and_reviewer_metadata() -> None:
    pending = PriorityRequest(
        request_id="priority-1",
        request_type=PriorityRequestType.VIP,
        requester_id="operator-1",
        authorization_status=PriorityStatus.PENDING,
        requested_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    assert not pending.can_activate_priority
    with pytest.raises(PermissionError):
        pending.activate_priority()
    with pytest.raises(ValidationError):
        PriorityRequest(
            request_id="priority-2",
            request_type=PriorityRequestType.VIP,
            requester_id="operator-1",
            authorization_status=PriorityStatus.PENDING,
            requested_at=datetime(2026, 1, 1, tzinfo=UTC),
            priority_active=True,
        )

    approved = PriorityRequest(
        request_id="priority-3",
        request_type=PriorityRequestType.VIP,
        requester_id="operator-1",
        authorization_status=PriorityStatus.APPROVED,
        requested_at=datetime(2026, 1, 1, tzinfo=UTC),
        reviewed_by="authorized-reviewer",
        reviewed_at=datetime(2026, 1, 1, 0, 1, tzinfo=UTC),
    )
    assert approved.activate_priority().priority_active

    with pytest.raises(ValidationError):
        PriorityRequest(
            request_id="priority-4",
            request_type=PriorityRequestType.VIP,
            requester_id="operator-1",
            authorization_status=PriorityStatus.APPROVED,
            requested_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
