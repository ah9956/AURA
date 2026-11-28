from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from numbers import Real
from pathlib import Path

from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError

from simulation.exceptions import CoordinateConversionError

WGS84_CRS = "EPSG:4326"
ISLAMABAD_UTM_CRS = "EPSG:32643"

_WGS84_TO_UTM43 = Transformer.from_crs(
    WGS84_CRS, ISLAMABAD_UTM_CRS, always_xy=True
)
_UTM43_TO_WGS84 = Transformer.from_crs(
    ISLAMABAD_UTM_CRS, WGS84_CRS, always_xy=True
)


@dataclass(frozen=True)
class NetworkCoordinateConverter:
    """Convert geographic coordinates using a SUMO network's own CRS and offset."""

    _to_network: Transformer
    _to_wgs84: Transformer
    _offset_x: float
    _offset_y: float
    projection: str

    @classmethod
    def from_network_file(cls, network_file: Path) -> NetworkCoordinateConverter:
        try:
            root = ET.parse(network_file).getroot()
        except (OSError, ET.ParseError) as error:
            raise CoordinateConversionError(
                f"could not read SUMO network metadata: {network_file}"
            ) from error

        location = root.find("./location")
        if location is None:
            raise CoordinateConversionError(
                "SUMO network does not contain a location projection element"
            )
        projection = location.get("projParameter")
        if not projection or projection == "!":
            raise CoordinateConversionError(
                "SUMO network has no geographic projection metadata"
            )

        offset_values = location.get("netOffset", "0,0").split(",")
        if len(offset_values) != 2:
            raise CoordinateConversionError("SUMO netOffset must contain x,y values")
        try:
            offset_x, offset_y = (float(value) for value in offset_values)
            network_crs = CRS.from_user_input(projection)
            to_network = Transformer.from_crs(
                WGS84_CRS, network_crs, always_xy=True
            )
            to_wgs84 = Transformer.from_crs(
                network_crs, WGS84_CRS, always_xy=True
            )
        except (ValueError, ProjError) as error:
            raise CoordinateConversionError(
                f"invalid SUMO projection metadata: {projection}"
            ) from error

        if not math.isfinite(offset_x) or not math.isfinite(offset_y):
            raise CoordinateConversionError("SUMO netOffset values must be finite")
        return cls(
            _to_network=to_network,
            _to_wgs84=to_wgs84,
            _offset_x=offset_x,
            _offset_y=offset_y,
            projection=projection,
        )

    def wgs84_to_network_xy(
        self, *, longitude: float, latitude: float
    ) -> tuple[float, float]:
        _validate_wgs84(longitude, latitude)
        try:
            x, y = self._to_network.transform(longitude, latitude, errcheck=True)
        except ProjError as error:
            raise CoordinateConversionError(
                "could not project WGS84 coordinates into the SUMO network CRS"
            ) from error
        x += self._offset_x
        y += self._offset_y
        _validate_finite(x, y)
        return x, y

    def network_xy_to_wgs84(
        self, *, x: float, y: float
    ) -> tuple[float, float]:
        _validate_finite(x, y)
        try:
            longitude, latitude = self._to_wgs84.transform(
                x - self._offset_x, y - self._offset_y, errcheck=True
            )
        except ProjError as error:
            raise CoordinateConversionError(
                "could not convert SUMO network coordinates to WGS84"
            ) from error
        _validate_wgs84(longitude, latitude)
        return longitude, latitude


def wgs84_to_utm43(
    *, longitude: float, latitude: float
) -> tuple[float, float]:
    """Return UTM Zone 43N easting,northing for WGS84 longitude,latitude."""
    _validate_wgs84(longitude, latitude)
    try:
        easting, northing = _WGS84_TO_UTM43.transform(
            longitude, latitude, errcheck=True
        )
    except ProjError as error:
        raise CoordinateConversionError(
            "could not project WGS84 coordinates to UTM Zone 43N"
        ) from error
    _validate_finite(easting, northing)
    return easting, northing


def utm43_to_wgs84(*, easting_m: float, northing_m: float) -> tuple[float, float]:
    """Return WGS84 longitude,latitude from UTM Zone 43N easting,northing."""
    _validate_finite(easting_m, northing_m)
    try:
        longitude, latitude = _UTM43_TO_WGS84.transform(
            easting_m, northing_m, errcheck=True
        )
    except ProjError as error:
        raise CoordinateConversionError(
            "could not convert UTM Zone 43N coordinates to WGS84"
        ) from error
    _validate_wgs84(longitude, latitude)
    return longitude, latitude


def _validate_wgs84(longitude: float, latitude: float) -> None:
    _validate_finite(longitude, latitude)
    if not -180 <= longitude <= 180:
        raise CoordinateConversionError("longitude must be between -180 and 180")
    if not -90 <= latitude <= 90:
        raise CoordinateConversionError("latitude must be between -90 and 90")


def _validate_finite(x: float, y: float) -> None:
    if (
        isinstance(x, bool)
        or isinstance(y, bool)
        or not isinstance(x, Real)
        or not isinstance(y, Real)
    ):
        raise CoordinateConversionError("coordinates must be finite numbers")
    try:
        finite = math.isfinite(float(x)) and math.isfinite(float(y))
    except (OverflowError, ValueError) as error:
        raise CoordinateConversionError(
            "coordinates must be finite numbers"
        ) from error
    if not finite:
        raise CoordinateConversionError("coordinates must be finite numbers")
