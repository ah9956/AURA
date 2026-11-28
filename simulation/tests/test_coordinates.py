from pathlib import Path

import pytest

from simulation.coordinate_converter import (
    CoordinateConversionError,
    NetworkCoordinateConverter,
    utm43_to_wgs84,
    wgs84_to_utm43,
)


def test_wgs84_and_utm43_round_trip_for_islamabad_coordinates() -> None:
    longitude, latitude = 73.06, 33.69

    easting, northing = wgs84_to_utm43(
        longitude=longitude, latitude=latitude
    )
    converted_longitude, converted_latitude = utm43_to_wgs84(
        easting_m=easting, northing_m=northing
    )

    assert 100_000 < easting < 900_000
    assert 0 < northing < 10_000_000
    assert converted_longitude == pytest.approx(longitude, abs=1e-8)
    assert converted_latitude == pytest.approx(latitude, abs=1e-8)
    with pytest.raises(TypeError):
        wgs84_to_utm43(73.06, 33.69)


@pytest.mark.parametrize(
    ("longitude", "latitude"),
    [(181, 33), (73, 91), (float("nan"), 33), (73, float("inf"))],
)
def test_wgs84_conversion_rejects_invalid_coordinates(
    longitude: float, latitude: float
) -> None:
    with pytest.raises(CoordinateConversionError):
        wgs84_to_utm43(longitude=longitude, latitude=latitude)


def test_network_converter_uses_projection_and_net_offset(tmp_path: Path) -> None:
    network_file = tmp_path / "projected.net.xml"
    network_file.write_text(
        '<net><location netOffset="100,-50" '
        'projParameter="EPSG:3857" '
        'convBoundary="0,0,1,1" origBoundary="0,0,1,1"/></net>',
        encoding="utf-8",
    )
    converter = NetworkCoordinateConverter.from_network_file(network_file)

    x, y = converter.wgs84_to_network_xy(longitude=73.06, latitude=33.69)
    longitude, latitude = converter.network_xy_to_wgs84(x=x, y=y)

    assert converter.projection == "EPSG:3857"
    assert x > 8_000_000
    assert (x, y) != pytest.approx(
        wgs84_to_utm43(longitude=73.06, latitude=33.69)
    )
    assert longitude == pytest.approx(73.06, abs=1e-8)
    assert latitude == pytest.approx(33.69, abs=1e-8)


def test_network_converter_rejects_local_synthetic_network(tmp_path: Path) -> None:
    network_file = tmp_path / "local.net.xml"
    network_file.write_text(
        '<net><location netOffset="0,0" projParameter="!" '
        'convBoundary="0,0,200,200" origBoundary="0,0,200,200"/></net>',
        encoding="utf-8",
    )

    with pytest.raises(CoordinateConversionError, match="no geographic projection"):
        NetworkCoordinateConverter.from_network_file(network_file)
