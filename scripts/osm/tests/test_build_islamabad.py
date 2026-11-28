from pathlib import Path

import pytest

from scripts.osm.build_islamabad import (
    _build_netconvert_command,
    _parse_bbox,
)


PILOT_BOUNDS = (73.036, 33.675, 73.058, 33.695)


def test_pilot_bbox_is_parsed_in_wgs84_west_south_east_north_order() -> None:
    assert _parse_bbox("73.036,33.675,73.058,33.695") == PILOT_BOUNDS


@pytest.mark.parametrize(
    "value",
    [
        "73.058,33.675,73.036,33.695",
        "73.036,33.695,73.058,33.675",
        "181,33.675,73.058,33.695",
        "73.036,33.675,73.058",
    ],
)
def test_invalid_pilot_bboxes_are_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        _parse_bbox(value)


def test_bounded_build_passes_exact_bbox_to_netconvert() -> None:
    command = _build_netconvert_command(
        "netconvert",
        Path("/tmp/passenger.osm"),
        Path("/tmp/pilot.net.xml"),
        {
            "projection": "+proj=utm +zone=43 +datum=WGS84 +units=m +no_defs",
            "left_hand_traffic": True,
        },
        PILOT_BOUNDS,
    )

    boundary_index = command.index("--keep-edges.in-geo-boundary")
    assert command[boundary_index + 1] == "73.036,33.675,73.058,33.695"
    assert command[-1] == "--lefthand"


def test_unbounded_build_does_not_apply_geographic_edge_filter() -> None:
    command = _build_netconvert_command(
        "netconvert",
        Path("/tmp/passenger.osm"),
        Path("/tmp/full.net.xml"),
        {
            "projection": "+proj=utm +zone=43 +datum=WGS84 +units=m +no_defs",
            "left_hand_traffic": True,
        },
        None,
    )

    assert "--keep-edges.in-geo-boundary" not in command
