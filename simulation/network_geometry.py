from __future__ import annotations

import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any

from simulation.config import PROJECT_ROOT
from simulation.coordinate_converter import NetworkCoordinateConverter
from simulation.exceptions import CoordinateConversionError
from simulation.scenario_registry import PILOT_EXPERIMENT_ROOT

PILOT_NETWORK_FILE = (
    PILOT_EXPERIMENT_ROOT / "islamabad-passenger-fixed.net.xml"
)
PILOT_OSM_FILE = (
    PROJECT_ROOT
    / "data"
    / "generated"
    / "pilot_a"
    / "islamabad-passenger.osm.pbf"
)
PILOT_BOUNDS_WGS84 = {
    "west": 73.036,
    "south": 33.675,
    "east": 73.058,
    "north": 33.695,
}

_MAJOR_ROAD_CLASSES = {
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "trunk",
    "trunk_link",
}


class NetworkGeometryUnavailableError(RuntimeError):
    """Raised when the generated Islamabad network cannot be read."""


@lru_cache(maxsize=1)
def get_pilot_network_geojson() -> dict[str, Any]:
    if not PILOT_NETWORK_FILE.is_file():
        raise NetworkGeometryUnavailableError(
            "the generated Islamabad pilot simulation network is unavailable"
        )

    try:
        converter = NetworkCoordinateConverter.from_network_file(PILOT_NETWORK_FILE)
    except CoordinateConversionError as error:
        raise NetworkGeometryUnavailableError(
            "the pilot network does not have usable geographic projection metadata"
        ) from error

    way_names, name_warning = _load_way_names()
    features: list[dict[str, Any]] = []
    try:
        for _, edge in ET.iterparse(PILOT_NETWORK_FILE, events=("end",)):
            if edge.tag != "edge":
                continue
            if edge.get("function") == "internal":
                edge.clear()
                continue

            lanes = edge.findall("lane")
            shape = edge.get("shape")
            if not shape and lanes:
                shape = lanes[0].get("shape")
            edge_id = edge.get("id")
            if not edge_id or not shape:
                edge.clear()
                continue

            points = _parse_shape(shape)
            if len(points) < 2:
                edge.clear()
                continue
            coordinates = [
                list(converter.network_xy_to_wgs84(x=x, y=y))
                for x, y in points
            ]
            osm_way_id = _osm_way_id(edge_id)
            road_name = edge.get("name") or way_names.get(osm_way_id)
            road_class = (edge.get("type") or "").removeprefix("highway.")
            speed = lanes[0].get("speed") if lanes else None
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": coordinates,
                    },
                    "properties": {
                        "kind": "road",
                        "edge_id": edge_id,
                        "osm_way_id": osm_way_id,
                        "road_name": road_name,
                        "road_class": road_class or None,
                        "lane_count": len(lanes),
                        "speed_mps": float(speed) if speed is not None else None,
                        "major": road_class in _MAJOR_ROAD_CLASSES,
                        "geometry_source": (
                            "SUMO edge shape"
                            if edge.get("shape")
                            else "first SUMO lane shape"
                        ),
                    },
                }
            )
            edge.clear()
    except (OSError, ET.ParseError, ValueError) as error:
        raise NetworkGeometryUnavailableError(
            "could not parse pilot network road geometry"
        ) from error

    features.append(_boundary_feature())
    unique_names = {
        feature["properties"]["road_name"]
        for feature in features
        if feature["properties"].get("road_name")
    }
    major_names = {
        feature["properties"]["road_name"]
        for feature in features
        if feature["properties"].get("road_name")
        and feature["properties"].get("major")
    }
    warnings = [name_warning] if name_warning else []
    return {
        "type": "FeatureCollection",
        "metadata": {
            "scenario": "islamabad_pilot",
            "geometry_source": "SUMO pilot network lane/edge shapes",
            "road_name_source": (
                "OSM way name tags matched by OSM way ID"
                if way_names
                else None
            ),
            "network_projection": converter.projection,
            "boundary_wgs84": PILOT_BOUNDS_WGS84,
            "road_edge_count": len(features) - 1,
            "named_road_count": len(unique_names),
            "named_major_road_count": len(major_names),
            "warnings": warnings,
        },
        "features": features,
    }


def _load_way_names() -> tuple[dict[int, str], str | None]:
    if not PILOT_OSM_FILE.is_file():
        return {}, "OSM pilot extract is unavailable; road names are omitted."
    try:
        import osmium
    except ModuleNotFoundError as error:
        if error.name != "osmium":
            raise
        return {}, "Install the backend osm extra to load OSM road names."

    names: dict[int, str] = {}

    class WayNameHandler(osmium.SimpleHandler):
        def way(self, way) -> None:
            name = way.tags.get("name")
            if name and way.tags.get("highway"):
                names[way.id] = name

    try:
        WayNameHandler().apply_file(str(PILOT_OSM_FILE), locations=False)
    except (OSError, RuntimeError) as error:
        raise NetworkGeometryUnavailableError(
            "could not read OSM road-name metadata"
        ) from error
    return names, None


def _parse_shape(shape: str) -> tuple[tuple[float, float], ...]:
    coordinates = []
    for pair in shape.split():
        x_value, y_value = pair.split(",", maxsplit=1)
        coordinates.append((float(x_value), float(y_value)))
    return tuple(coordinates)


def _osm_way_id(edge_id: str) -> int | None:
    base_id = edge_id.split("#", maxsplit=1)[0].lstrip("-")
    return int(base_id) if base_id.isdecimal() else None


def _boundary_feature() -> dict[str, Any]:
    west = PILOT_BOUNDS_WGS84["west"]
    south = PILOT_BOUNDS_WGS84["south"]
    east = PILOT_BOUNDS_WGS84["east"]
    north = PILOT_BOUNDS_WGS84["north"]
    return {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]
            ],
        },
        "properties": {
            "kind": "pilot_boundary",
            "name": "Peshawar Morr pilot area",
        },
    }
