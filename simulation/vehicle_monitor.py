from dataclasses import dataclass

from simulation.protocols import TraCIConnection


@dataclass(frozen=True)
class VehicleTelemetry:
    vehicle_id: str
    x: float
    y: float
    speed_mps: float
    road_id: str
    heading_degrees: float
    vehicle_type: str
    waiting_time_s: float


class VehicleMonitor:
    def __init__(self, connection: TraCIConnection) -> None:
        self._connection = connection

    def get_vehicle_ids(self) -> tuple[str, ...]:
        return tuple(self._connection.vehicle.getIDList())

    def get_vehicles(self) -> tuple[VehicleTelemetry, ...]:
        vehicles = []
        for vehicle_id in self.get_vehicle_ids():
            x, y = self._connection.vehicle.getPosition(vehicle_id)
            vehicles.append(
                VehicleTelemetry(
                    vehicle_id=vehicle_id,
                    x=x,
                    y=y,
                    speed_mps=self._connection.vehicle.getSpeed(vehicle_id),
                    road_id=self._connection.vehicle.getRoadID(vehicle_id),
                    heading_degrees=self._connection.vehicle.getAngle(vehicle_id),
                    vehicle_type=self._connection.vehicle.getTypeID(vehicle_id),
                    waiting_time_s=self._connection.vehicle.getWaitingTime(vehicle_id),
                )
            )
        return tuple(vehicles)
