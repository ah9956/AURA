# Preparing an Islamabad OSM network for SUMO

## Long-term geographic scope

AURA's long-term target is the main urban Islamabad road network, not the
entire Islamabad Capital Territory. The intended coverage includes existing
and usable roads in northern E-12, E-11, E-10, E-9 and E-8; western I-12,
I-11, I-10, I-9 and I-8; the main F-, G- and H-series sectors; and relevant
E-/I-series connections and other major sector roads. Major corridors and
districts include Srinagar Highway (formerly Kashmir Highway), 7th, 8th and
9th Avenues, IJP Road, Margalla Road, Islamabad Expressway, Constitution
Avenue, Blue Area and their surrounding major connecting roads, Faizabad
Interchange, and important connections between Islamabad and Rawalpindi.
Include usable infrastructure only; do not assume every planned road or
sector is developed. Distant rural and agricultural areas, protected zones,
and unrelated peripheral settlements are outside the initial geographic
scope.

The provisional Stage 1 pilot boundary has been selected from the inspected
network: west 73.036, south 33.675, east 73.058, north 33.695 (WGS84
longitude/latitude). Other expansion boundaries remain undecided until their
OSM road geometry is inspected.

## Progressive implementation roadmap

1. **Stage 1 — Peshawar Morr pilot:** build the first real geographic SUMO
   network around connected Srinagar Highway and 9th Avenue roads, then scope
   an initial demand experiment to a small validated junction subset. The
   generated pilot currently contains a broader set of local junctions.
2. **Stage 2 — Northern and western expansion:** add usable roads around
   E-12 and I-12, Srinagar Highway and IJP Road connections, and relevant
   nearby sector roads.
3. **Stage 3 — Central Islamabad:** add the main E-, F-, G-, H- and I-series
   road network, 7th, 8th and 9th Avenue connections, Margalla Road, and
   important intersections and connecting roads.
4. **Stage 4 — Eastern and southern expansion:** add Constitution Avenue,
   Blue Area connections, Faizabad Interchange, and relevant Islamabad
   Expressway corridors.
5. **Stage 5 — Citywide network integration:** connect the previously
   developed road areas. Routing across the integrated network, citywide
   congestion analysis, adaptive signal simulation, incident handling, and
   emergency/VIP priority scenarios are future goals.

The intended geographic 3D digital twin should ultimately cover the main
urban scope, while detailed SUMO traffic simulation will be added
incrementally according to these stages. A road shown on the future map is
not necessarily included in a SUMO simulation. The only checked-in SUMO
network remains the synthetic local-coordinate test grid.

## Current source data and generated network

The following source files were supplied and are preserved unchanged:

- `data/osm/raw/pakistan-261125.osm.pbf`
- `data/osm/extracts/islamabad-initial.osm.pbf`
- `data/osm/extracts/islamabad-roads.osm.pbf`

The pipeline uses `islamabad-initial.osm.pbf` by default so access tags and
turn-restriction relations are available to the policy. It does not download
OSM data. The highway-filtered extract is retained as an inspection artifact,
not used as the pipeline source.

The full candidate in `data/generated/islamabad/` uses the full supplied
initial extract. It is preserved separately from the Stage 1 pilot in
`data/generated/pilot_a/`; the pilot uses the provisional WGS84 boundary above
and the same access policy, typemap, projection, and validator. Generated
files are ignored by Git and are not connected to the FastAPI simulation
endpoints, which still use the synthetic test network.

The verified candidate contains 61,924 non-internal edges, 25,761 junctions,
and 111 traffic-light junctions. Its passenger network has 61 weakly connected
components, including one largest component of 61,520 edges; the other 60
components are retained and reported rather than removed to make the network
appear more connected. All 1,823 selected one-way ways map to generated SUMO
edges with the expected direction, the one retained `no_u_turn` relation is
enforced, three geographically separated passenger routes are found, and
SUMO loads the network. The generation report records the actual projection
and boundary metadata; those values describe this build and are not an
approved AURA geographic boundary.

The report audits 17,741 input highway ways: 14,521 passenger-eligible ways,
115 bus-only ways, and 3,105 excluded ways. The main exclusion groups are
2,580 non-motor road classes, 375 parking aisles, 69 driveways, 39 explicitly
private ways, 25 explicitly `no` ways, 11 destination-only ways, 5
drive-through ways, and 1 way with an unrecognized one-way value. The report
contains the full per-category and per-reason counts, source hash, output
paths, network metadata, validation invariants, and warnings.

The build passed network loading, projection, passenger access, one-way,
turn-restriction, and three-route checks. `netconvert` nevertheless emitted
geometry warnings about sharp turns, junction shapes, ambiguous turnarounds,
intersecting left turns, and a short connection. It also removed 10
unmatched/free-floating public-transport stop references. These warnings are
retained in `generation-report.json`; they are not proof that the geometry is
correct and should be reviewed before interpreting the network or adding
demand.

### Stage 1 pilot A

The pilot is generated independently from the full candidate. The WGS84
selection boundary is west 73.036, south 33.675, east 73.058, north 33.695.
The source `islamabad-initial.osm.pbf` is read unchanged. `osmium extract`
uses `complete_ways` so OSM road ways retain their source geometry; SUMO's
`--keep-edges.in-geo-boundary` then selects edges intersecting the requested
area. It does not cut road edges at the rectangle. As a result, some retained
edge geometry and a signalized junction extend beyond the boundary; this is
recorded rather than hidden or corrected with invented road geometry.

Regenerate only the pilot outputs (requires the `osmium` command-line tool
and SUMO 1.18.0):

```bash
export SUMO_HOME="$(
  .venv/bin/python -c 'import sumo; print(sumo.SUMO_HOME)'
)"
.venv/bin/python scripts/osm/build_islamabad.py \
  --input data/osm/extracts/islamabad-initial.osm.pbf \
  --bbox 73.036,33.675,73.058,33.695 \
  --output-dir data/generated/pilot_a \
  --validation-report \
  --overwrite
```

`--overwrite` applies only to the named files under `data/generated/pilot_a/`;
it does not touch `data/generated/islamabad/` or the source PBFs. The output
directory contains the passenger and bus-only OSM extracts, SUMO network and
configuration, `generation-report.json`, and the standalone
`validation-report.json`. The generation report records the requested bounds,
the wider complete-way extract bounds, actual network geometry bounds,
access/one-way checks, routes, signals, components, warnings, and projection.

Current pilot results:

- The filtered extract contains 520 passenger-road ways, 34 bus-only busway
  ways, and 61 excluded highway ways: 47 non-motor road classes and 14
  restricted or unsuitable service ways. There were no conditional-access
  ways in this extract. The network contains 23 Agha Shahi (9th Avenue) ways
  and six Srinagar Highway ways by OSM name; no IJP Road-named way was
  selected in this crop.
- The SUMO network has 2,066 directed edges, 897 junctions, and nine traffic
  light junction IDs. Eight signal IDs are inside the requested rectangle;
  one additional signal is retained outside it because an intersecting edge
  is kept in full. All nine SUMO signal logics have controlled connections.
  The eight in-boundary IDs form four pairs less than 18 m apart: Jhelum Road
  (245438342, 83703355), Neelum Road / Service Road East G-9 (189146596,
  80274699), Chaman Road (210591146, 82768122), and Rohtas Road / Service
  Road South G-9 (189132858, 135586905). The extra ID 208466804 is on Service
  Road F-8/1 north of the boundary. SUMO node IDs and close coordinates are
  not proof of distinct physical signal installations. The 897-node network
  is broader than a minimal 3–5-junction experiment; demand should be scoped
  to a validated subset rather than assuming the whole crop is that small.
- All 124 selected one-way ways were represented by 296 network edges with
  no direction mismatch. No turn-restriction relation was retained in the
  pilot extract, so turn-restriction behavior is **not applicable and was not
  exercised** in this build. The source extract's retained restriction lies
  west of this pilot.
- The graph has eight weakly connected components: a 2,040-edge largest
  component and seven small fragments totalling 26 edges. The fragments are
  residential street ways near the crop boundary. Their nodes belong to the
  largest component in the full candidate network, so they are separated by
  the pilot selection, not identified as isolated source-network components.
  They are retained; no roads were removed to improve connectivity.
- SUMO loaded the network, projection and passenger-access checks passed, and
  `duarouter` routed three O-D pairs with endpoint separations of 2.45–2.85 km.
  Three pairs of signalized junctions 1.78–2.04 km apart each have two
  edge-disjoint passenger routes. These are topology checks, not traffic
  demand or capacity results.
- SUMO reports sharp turns on several residential ways, including Gali 90
  (radius 3.60 m), an unnamed residential way with a 4.09 m radius and
  108.63-degree segment angle, Gali 76 (8.86 m), and ways at the east edge of
  the selected area (5.55–5.63 m). It also reports four junction-shape
  offsets of 20.40–39.82 m and three connection-speed reductions. No
  turnaround-ambiguity warning was emitted for this pilot. Two source OSM
  signal tags had no controlled links and were not built as SUMO programs.
  Review these warnings in SUMO-GUI before treating geometry or timings as
  field-accurate.
- The SUMO `<location>` projection is WGS 84 / UTM zone 43N
  (`+proj=utm +zone=43 +datum=WGS84 +units=m +no_defs`). Although edges are
  selected by the approved rectangle, complete road-edge shapes span
  approximately 73.024729–73.065029°E and 33.662968–33.700077°N. The bounds
  are therefore a road-selection window, not a hard clip of all SUMO
  coordinates.

The pilot contains no `route`, `vehicle`, or traffic-demand file. Candidate
signal corridors for a first explicitly labelled experiment are Srinagar
Highway and Agha Shahi (9th Avenue), plus the connected local approaches
named above. IJP Road is not present by OSM way name in this crop; do not
include it in a pilot scenario unless the network boundary or source data is
revisited.

Realistic demand still needs sourced inputs: O-D matrices or sampled trip
origins/destinations, turn counts for each approach, time-of-day departure
profiles, vehicle mix (including motorcycles, buses, taxis and heavy
vehicles), and calibration observations. Signal phase plans and timings,
verified lane counts/speeds, route-choice behavior, and peak/off-peak periods
are also missing or incomplete. The Phase 4 synthetic scenarios are not
observed traffic; see [simulation-setup.md](simulation-setup.md) for their
assumptions, commands, and measured simulation outputs.

The source pilot network contains no routes, vehicles, or traffic demand. It
remains a separate geographic network artifact; the Phase 4 demand experiment
uses a derived copy. The Phase 5 API can select that derived network with a
low, medium, or high synthetic demand level; its isolated runtime config does
not overwrite the Phase 4 experiment outputs. The checked-in synthetic test
network remains the API default. No adaptive signal policy is implemented.

## 1. Prepare the extraction environment

Install the pipeline and its pinned SUMO binary in the virtual environment.
`osmium-tool` is a separate command-line prerequisite. On Ubuntu, if it is
missing, install it yourself with `sudo apt install osmium-tool`:

```bash
.venv/bin/python -m pip install -e "./backend[osm,sumo,test]"
. .venv/bin/activate
export SUMO_HOME="$(python -c 'import sumo; print(sumo.SUMO_HOME)')"
osmium --version
"$SUMO_HOME/bin/netconvert" --version
"$SUMO_HOME/bin/sumo" --version
```

SUMO 1.18.0 is available through the official `eclipse-sumo` wheel in the
`sumo` optional dependency. In this environment the Ubuntu system `netconvert`
aborts on a known assertion while importing the supplied OSM; the wheel's
release binary successfully generated and validated the network. Keep the
SUMO tools from one installation together by setting `SUMO_HOME` as shown.

For a future corridor, set `WEST`, `SOUTH`, `EAST`, and `NORTH` to its agreed
decimal-degree bounds. The order is west longitude, south latitude, east
longitude, north latitude:

```bash
read -r -p 'West longitude: ' WEST
read -r -p 'South latitude: ' SOUTH
read -r -p 'East longitude: ' EAST
read -r -p 'North latitude: ' NORTH
```

## 2. Obtain a small OpenStreetMap extract

This optional workflow is for a future, newly agreed extract only. It contacts
the OSM service and must not be run until the corridor and its WGS84 bounds
have been confirmed. It is not needed to regenerate the current candidate.

```bash
mkdir -p data/osm/islamabad-corridor
python "$SUMO_HOME/tools/osmGet.py" \
  --bbox "$WEST,$SOUTH,$EAST,$NORTH" \
  --output-dir data/osm/islamabad-corridor \
  --prefix islamabad-corridor
```

For a single bounding-box request, the helper writes
`data/osm/islamabad-corridor/islamabad-corridor_bbox.osm.xml`. Check the
downloaded file's size and attribution/license metadata before using it. Keep
the original extract unchanged so the network can be regenerated.

## 3. Run the reproducible preprocessing and network build

From the repository root, use the existing extract and project configuration:

```bash
export OSM_FILE="$PWD/data/osm/extracts/islamabad-initial.osm.pbf"
export NETWORK_DIR="$PWD/data/generated/islamabad"
export NETWORK_FILE="$NETWORK_DIR/islamabad-passenger.net.xml"
export SUMO_HOME="$(python -c 'import sumo; print(sumo.SUMO_HOME)')"
.venv/bin/python scripts/osm/build_islamabad.py \
  --input "$OSM_FILE" \
  --output-dir "$NETWORK_DIR" \
  --overwrite
```

The command writes passenger and bus-only PBFs, the network, a `.sumocfg`,
and `generation-report.json`. The input PBF remains unchanged. The generated
report for the current candidate has no failed validation invariants, but it
does contain the network-conversion warnings described above. To restrict a
future build to another agreed geographic area, supply explicit WGS84 bounds
in west,south,east,north order and use a different output directory:

```bash
.venv/bin/python scripts/osm/build_islamabad.py \
  --input data/osm/extracts/islamabad-initial.osm.pbf \
  --bbox "$WEST,$SOUTH,$EAST,$NORTH" \
  --output-dir data/generated/future-area \
  --validation-report
```

The pipeline applies the rules in `scripts/osm/islamabad-pipeline.toml` and
uses the project-owned `scripts/osm/islamabad-car.typ.xml`. It deliberately
does not pass `--geometry.remove`: retaining OSM way boundaries allows the
validator to map each selected way and verify its one-way direction. Direct
`netconvert` use bypasses AURA's access filter and is not the supported
generation path. For a bounded build, `osmium extract --strategy
complete_ways` keeps full OSM ways, and `netconvert
--keep-edges.in-geo-boundary` selects edges which intersect the supplied
rectangle. It does not truncate edge shapes at the boundary, so inspect the
actual edge geometry bounds in the report rather than treating the selection
rectangle as a hard coordinate clip.

Inspect the generated network's `<location>` element and the matching
`projection_validation` entry in the report:

```bash
grep -m 1 '<location ' "$NETWORK_FILE"
python -c 'import json; r=json.load(open("data/generated/islamabad/generation-report.json")); print(json.dumps(r["network_build"]["coordinate_system"], indent=2))'
```

The verified `projParameter` is `+proj=utm +zone=43 +datum=WGS84 +units=m
+no_defs` (WGS 84 / UTM Zone 43N, EPSG:32643). SUMO's `netOffset` is recorded
alongside it. AURA's coordinate converter reads the network metadata rather
than assuming every SUMO network uses UTM. Stop if the recorded projection
does not match the requested CRS.

### Access policy and preserved OSM metadata

The preprocessing policy is in `scripts/osm/access_policy.py` and the
project-specific road-class lists are in
`scripts/osm/islamabad-pipeline.toml`. Passenger access uses the most-specific
available tag in this order (highest priority first): `motorcar`,
`motor_vehicle`, `vehicle`, then `access`. `yes`, `permissive`, and
`designated` allow ordinary passenger routing. `no`, `private`, `permit`,
`destination`, and other restricted values are excluded; destination-only
and permit roads are not treated as through-routes. Unknown values fail
closed.

Relevant conditional access and conditional one-way tags are explicitly
excluded pending time-aware rule support. A selected conditional turn
restriction stops network generation rather than being silently dropped.
Public `service` roads are eligible unless restricted, while `driveway`,
`parking_aisle`, `drive-through`, and `emergency_access` subtypes are excluded.
`busway`, `bus_guideway`, and `service=bus` ways are written to a separate
bus-only PBF and are not included in the passenger-car network. This phase
does not generate a bus SUMO network or grant priority access to restricted
roads.

The filter carries names, speed limits, lane counts, one-way tags, access
tags, and supported turn-restriction relations into its outputs. OSM
`oneway` direction and retained turn restrictions are checked against the
generated SUMO network. The SUMO typemap enables passenger vehicles on
eligible roads. When source speed or lane data is missing, type-map values
are estimates/defaults, not measured road attributes; consult the report and
`scripts/osm/islamabad-car.typ.xml` to distinguish those assumptions.

## 4. Inspect the network and identify real infrastructure

Open the converted network in SUMO-GUI:

```bash
"$SUMO_HOME/bin/sumo-gui" --net-file "$NETWORK_FILE"
```

List junction, road, and traffic-light identifiers from the generated SUMO
network rather than guessing them:

```bash
grep -o '<junction id="[^"]*"' "$NETWORK_FILE" | sort -u
grep -o '<edge id="[^"]*"' "$NETWORK_FILE" | sort -u
grep -o '<tlLogic id="[^"]*"' "$NETWORK_FILE" | sort -u
```

Review the selected area and confirm it contains roughly 3–5 connected
intersections. Compare signalized junctions with the OSM source tags and
inspect the resulting links in SUMO-GUI. Do not mark an intersection as
signalized merely because it is a junction; do not infer real signal IDs from
the synthetic test network.

## 5. Generate explicitly synthetic test demand

SUMO's `randomTrips.py` can create reproducible demand for a simulation. This
is generated scenario input—not observed traffic and not a claim about actual
traffic volumes:

```bash
export ROUTE_FILE="$NETWORK_DIR/islamabad-synthetic-demand.rou.xml"
python "$SUMO_HOME/tools/randomTrips.py" \
  --net-file "$NETWORK_FILE" \
  --route-file "$ROUTE_FILE" \
  --begin 0 \
  --end 600 \
  --period 3 \
  --seed 42
```

Review generated routes for reachability and ensure this demand is labelled
synthetic in experiment output.

## 6. Create a SUMO configuration and run the network

Create a configuration referencing the converted network and generated route
file:

```bash
export SUMO_CONFIG="$NETWORK_DIR/islamabad-synthetic-demand.sumocfg"
cat > "$SUMO_CONFIG" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <input>
    <net-file value="$NETWORK_FILE"/>
    <route-files value="$ROUTE_FILE"/>
  </input>
  <time>
    <begin value="0"/>
    <end value="600"/>
  </time>
</configuration>
EOF
```

Run headless:

```bash
"$SUMO_HOME/bin/sumo" --configuration-file "$SUMO_CONFIG" --no-step-log
```

Or inspect the same scenario manually:

```bash
"$SUMO_HOME/bin/sumo-gui" --configuration-file "$SUMO_CONFIG"
```

To make this a supported AURA scenario, retain its OSM source and licensing
notes, verify its network projection metadata, add tests, and configure the
simulation manager to use this named scenario. The Phase 2 API intentionally
starts only the checked-in synthetic scenario; it does not accept arbitrary
paths from HTTP requests.
