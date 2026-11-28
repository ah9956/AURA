import xml.etree.ElementTree as ET

from scripts.osm.network_validation import (
    _edge_geometry_statistics,
    _edge_disjoint_route_count,
    _validate_signal_connections,
    _validate_oneway,
    _validate_turn_restrictions,
    _way_id,
)


class _Node:
    def __init__(self, node_id: str) -> None:
        self._node_id = node_id

    def getID(self) -> str:
        return self._node_id


class _Edge:
    def __init__(self, edge_id: str, from_id: str = "1", to_id: str = "2") -> None:
        self._edge_id = edge_id
        self._from_node = _Node(from_id)
        self._to_node = _Node(to_id)

    def getID(self) -> str:
        return self._edge_id

    def getFromNode(self) -> _Node:
        return self._from_node

    def getToNode(self) -> _Node:
        return self._to_node

    def getShape(self) -> list[tuple[float, float]]:
        return [(0.0, 0.0), (2.0, 2.0)]


class _CoordinateNetwork:
    def convertXY2LonLat(self, x: float, y: float) -> tuple[float, float]:
        return x, y


def test_way_id_maps_sumo_reverse_direction_edges_to_osm_way() -> None:
    assert _way_id("-123456#2") == 123456


def test_oneway_validation_accounts_for_direction_and_missing_ways() -> None:
    stats = _validate_oneway(
        [
            {"way_id": 100, "direction": "yes", "node_ids": [1, 2]},
            {"way_id": 200, "direction": "-1", "node_ids": [3, 4]},
            {"way_id": 300, "direction": "yes", "node_ids": [5, 6, 5]},
            {"way_id": 400, "direction": "yes", "node_ids": [7, 8]},
        ],
        {
            100: [_Edge("100#0")],
            200: [_Edge("-200#0")],
            300: [_Edge("-300#0")],
        },
    )

    assert stats == {
        "explicit_oneway_way_count": 4,
        "mapped_way_count": 3,
        "unmapped_way_count": 1,
        "representation_complete": False,
        "unmapped_scope_note": None,
        "tested_network_edge_count": 3,
        "direction_mismatch_edge_count": 1,
        "passed": False,
    }


def test_oneway_validation_allows_ways_outside_bounded_network() -> None:
    stats = _validate_oneway(
        [
            {"way_id": 100, "direction": "yes", "node_ids": [1, 2]},
            {"way_id": 200, "direction": "yes", "node_ids": [3, 4]},
        ],
        {100: [_Edge("100#0")]},
        allow_unmapped=True,
    )

    assert stats["passed"] is True
    assert stats["representation_complete"] is False
    assert stats["unmapped_scope_note"] is not None


def test_turn_restriction_maps_both_directions_of_a_way() -> None:
    stats = _validate_turn_restrictions(
        [
            {
                "relation_id": 10,
                "restriction": "no_u_turn",
                "except": None,
                "from_way_ids": [100],
                "to_way_ids": [100],
                "via_node_ids": [2],
                "via_way_ids": [],
            }
        ],
        {
            100: [
                _Edge("100", from_id="1", to_id="2"),
                _Edge("-100", from_id="2", to_id="1"),
            ]
        },
        set(),
    )

    assert stats["passed"] is True
    assert stats["results"] == [
        {
            "relation_id": 10,
            "restriction": "no_u_turn",
            "passed": True,
            "status": "forbidden_turn_absent",
        }
    ]


def test_no_retained_turn_restrictions_are_reported_as_not_applicable() -> None:
    stats = _validate_turn_restrictions([], {}, set())

    assert stats["status"] == "not_applicable_no_retained_restrictions"
    assert stats["passed"] is True


def test_signal_connections_are_reported_for_each_signalized_junction() -> None:
    root = ET.fromstring(
        """
        <net>
          <junction id="signal-1" type="traffic_light"/>
          <tlLogic id="signal-1"/>
          <connection from="edge-a" to="edge-b" tl="signal-1" linkIndex="0"/>
        </net>
        """
    )

    stats = _validate_signal_connections(root)

    assert stats["passed"] is True
    assert stats["signals"][0]["controlled_connection_count"] == 1
    assert stats["signals"][0]["controlled_link_indices"] == ["0"]


def test_alternative_route_validation_requires_edge_disjoint_paths() -> None:
    edge_ids = {"a", "b", "c", "d", "e", "f"}
    connections = {
        ("a", "c"),
        ("b", "d"),
        ("c", "e"),
        ("d", "e"),
        ("e", "f"),
    }

    assert _edge_disjoint_route_count(
        edge_ids,
        connections,
        {"a", "b"},
        {"f"},
    ) == 1


def test_alternative_route_validation_finds_two_disjoint_routes() -> None:
    edge_ids = {"a", "b", "c", "d", "e", "f"}
    connections = {
        ("a", "c"),
        ("b", "d"),
        ("c", "e"),
        ("d", "f"),
    }

    assert _edge_disjoint_route_count(
        edge_ids,
        connections,
        {"a", "b"},
        {"e", "f"},
    ) == 2


def test_edge_geometry_report_flags_shapes_extending_outside_bbox() -> None:
    stats = _edge_geometry_statistics(
        _CoordinateNetwork(),
        [_Edge("100")],
        (0.0, 0.0, 1.5, 1.5),
    )

    assert stats["edge_centers_outside_requested_bounds"] == 0
    assert stats["vertices_outside_requested_bounds"] == 1
    assert stats["observed_vertex_bounds_wgs84"] == {
        "west": 0.0,
        "south": 0.0,
        "east": 2.0,
        "north": 2.0,
    }
