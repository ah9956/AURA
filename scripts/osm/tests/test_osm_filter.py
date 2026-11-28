from pathlib import Path

import osmium
import pytest

from scripts.osm.access_policy import DEFAULT_RULES
from scripts.osm.osm_filter import OSMFilterError, filter_osm


_OSM_HEADER = '<osm version="0.6" generator="AURA test fixture">\n'
_OSM_NODES = "".join(
    f'<node id="{node_id}" lat="{33.6 + node_id / 10000}" lon="{73.0 + node_id / 10000}"/>\n'
    for node_id in range(1, 7)
)


def _write_fixture(path: Path, *, conditional_turn: bool = False) -> None:
    conditional = (
        '<tag k="restriction:conditional" v="no_u_turn @ (Mo-Fr 07:00-09:00)"/>'
        if conditional_turn
        else ""
    )
    path.write_text(
        _OSM_HEADER
        + _OSM_NODES
        + """
<way id="100"><nd ref="1"/><nd ref="2"/>
  <tag k="highway" v="residential"/><tag k="oneway" v="yes"/>
  <tag k="name" v="Fixture Road"/><tag k="lanes" v="2"/>
  <tag k="maxspeed" v="40"/>
</way>
<way id="101"><nd ref="2"/><nd ref="3"/>
  <tag k="highway" v="residential"/>
</way>
<way id="102"><nd ref="2"/><nd ref="4"/>
  <tag k="highway" v="service"/><tag k="access" v="private"/>
</way>
<way id="103"><nd ref="4"/><nd ref="5"/>
  <tag k="highway" v="busway"/>
</way>
<way id="104"><nd ref="5"/><nd ref="6"/>
  <tag k="highway" v="footway"/><tag k="motorcar" v="yes"/>
</way>
<relation id="200">
  <member type="way" ref="100" role="from"/>
  <member type="node" ref="2" role="via"/>
  <member type="way" ref="101" role="to"/>
  <tag k="type" v="restriction"/><tag k="restriction" v="no_left_turn"/>
  """
        + conditional
        + """
</relation>
</osm>
""",
        encoding="utf-8",
    )


class _Collector(osmium.SimpleHandler):
    def __init__(self) -> None:
        super().__init__()
        self.ways: dict[int, dict[str, str]] = {}
        self.restrictions: list[int] = []
        self.nodes: set[int] = set()

    def node(self, node) -> None:
        self.nodes.add(node.id)

    def way(self, way) -> None:
        self.ways[way.id] = dict(way.tags)

    def relation(self, relation) -> None:
        if relation.tags.get("type") == "restriction":
            self.restrictions.append(relation.id)


def test_filter_preserves_selected_road_tags_and_turn_relations(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.osm"
    passenger = tmp_path / "passenger.osm.pbf"
    bus = tmp_path / "bus.osm.pbf"
    _write_fixture(source)

    result = filter_osm(source, passenger, bus, DEFAULT_RULES)

    passenger_data = _Collector()
    passenger_data.apply_file(str(passenger))
    bus_data = _Collector()
    bus_data.apply_file(str(bus))

    assert set(passenger_data.ways) == {100, 101}
    assert passenger_data.ways[100]["oneway"] == "yes"
    assert passenger_data.ways[100]["name"] == "Fixture Road"
    assert passenger_data.ways[100]["maxspeed"] == "40"
    assert passenger_data.ways[100]["lanes"] == "2"
    assert passenger_data.restrictions == [200]
    assert {1, 2, 3} <= passenger_data.nodes
    assert set(bus_data.ways) == {103}
    assert 102 in result.excluded_way_ids
    assert 104 in result.excluded_way_ids
    assert result.turn_restrictions["passenger"][0]["restriction"] == "no_left_turn"
    assert result.oneway_ways[0]["direction"] == "yes"


def test_filter_fails_explicitly_for_conditional_turn_restrictions(
    tmp_path: Path,
) -> None:
    source = tmp_path / "conditional.osm"
    _write_fixture(source, conditional_turn=True)

    with pytest.raises(OSMFilterError, match="turn restriction is conditional"):
        filter_osm(
            source,
            tmp_path / "passenger.osm.pbf",
            tmp_path / "bus.osm.pbf",
            DEFAULT_RULES,
        )
