# AURA

**AI Urban Response & Adaptation**  
**Predict. Navigate. Simulate. Optimize.**

AURA is an AI-powered urban traffic intelligence platform, initially focused on
Islamabad, Pakistan. Its current prototype combines a geographic pilot view,
SUMO traffic monitoring, live congestion classification, a bounded adaptive
signal experiment, reversible simulated road obstructions, and calculated
route recommendations. Prediction, emergency/VIP priority, and field signal
control are not implemented.

The project is being developed incrementally. Phases 1–5 provide backend
contracts, a SUMO/TraCI foundation, an OSM-to-SUMO pipeline, synthetic pilot
demand, and FastAPI control of both the synthetic grid and the Islamabad
Peshawar Morr pilot. Pilot traffic demand and signal timings are synthetic
experiments, not real-world observations. Phase 6 adds a Cesium-based pilot
digital twin connected to the simulation API; it does not display observed
traffic or control roadside equipment.

## Architecture

```text
frontend/          React, TypeScript, Vite, CesiumJS, Lucide React
backend/           FastAPI, Pydantic, SQLAlchemy, PostgreSQL, WebSockets
simulation/        SUMO and TraCI integration; all control remains simulation-only
scripts/osm/       OSM access policy, preprocessing, SUMO type map, and validation
data/osm/          Preserved source extracts and provenance
routing/           NetworkX-based route optimization
ai/                Traffic prediction and rule-based signal policy
computer_vision/   YOLO/OpenCV detection and object tracking
data/              Geographic and scenario inputs, with provenance
tests/             Shared contract, API, algorithm, and integration tests
docs/              Architecture, setup, and operational documentation
```

See [docs/architecture.md](docs/architecture.md) for component boundaries,
data flows, coordinate conventions, and safety requirements. For the SUMO
runtime and OSM-to-SUMO pipeline, see
[docs/simulation-setup.md](docs/simulation-setup.md) and
[docs/osm-to-sumo.md](docs/osm-to-sumo.md).

## Technology stack

- **Frontend:** React, TypeScript, Vite, CesiumJS, and Lucide React. Tailwind
  CSS and Recharts remain future options and are not currently used.
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, PostgreSQL, WebSockets.
- **Simulation:** SUMO and TraCI.
- **Routing and AI:** NetworkX, NumPy, Pandas, and initially rule-based signal
  policies.
- **Computer vision:** YOLO, OpenCV, and object tracking.

The architecture is developed phase by phase. Dependencies are added when
their features are implemented; the current frontend uses the listed Cesium
map and Lucide icon components.

## Development conventions

- Work one approved phase at a time; inspect existing code before making changes.
- Keep frontend, API, simulation, routing, AI, and vision responsibilities
  modular, and communicate through documented contracts.
- Validate API inputs and outputs with explicit Pydantic schemas. Use
  timezone-aware timestamps and WGS 84 longitude/latitude coordinates in API
  payloads.
- Identify every observation's source and provenance. Distinguish simulated
  values from camera or external observations; never label fabricated data as
  real.
- Keep all traffic-control actions inside simulation. A VIP or emergency
  priority request must be authorized before it can activate priority.
- Require signal transitions to pass through safe clearance states. Do not
  represent conflicting movements as green simultaneously.
- Keep credentials out of source control and frontend bundles. Use local
  environment files based on safe `.env.example` files.
- Add focused tests for important schema, safety, algorithm, and API behavior.
- Document component setup and run commands as components become runnable.

## Phase 1: foundation and contracts

The backend exposes `GET /api/health` and defines shared Pydantic contracts in
`backend/app/schemas/`.

## Phase 2: geographic and SUMO simulation foundation

The backend exposes simulation status, start, step, stop, vehicle, and
traffic-light endpoints. SUMO integration and telemetry live in `simulation/`,
outside FastAPI route handlers. The checked-in test network is a synthetic
local-coordinate grid with one generated signalized junction. The Islamabad
pilot is a separate OSM-derived scenario described below and is selected
explicitly; the synthetic grid remains the default.

## Phase 3: OSM-to-SUMO pipeline

The existing source PBFs in `data/osm/` are preserved. The pipeline uses
`data/osm/extracts/islamabad-initial.osm.pbf` by default, applies the
configurable road and passenger-access policy in `scripts/osm/`, then writes
filtered passenger and bus-only extracts, a SUMO network and configuration,
and a generation report to `data/generated/islamabad/`. Generated files are
ignored by Git. No additional OSM download was performed.

The first candidate network was built from the full supplied extract and
remains unchanged. A separate Stage 1 pilot build in `data/generated/pilot_a/`
uses the provisionally approved WGS84 bounds
73.036,33.675,73.058,33.695 (west,south,east,north). Both networks use WGS 84 /
UTM zone 43N metadata.
The validated build contains 61,924 non-internal edges, 25,761 junctions and
111 traffic-light junctions. Its graph has 61 weakly connected components;
the largest has 61,520 edges. All 1,823 selected one-way ways were represented
and their SUMO direction IDs matched the OSM direction. Three geographically
separated passenger routes were found, the network loaded in SUMO, the
passenger-access checks passed, and the retained `no_u_turn` relation was
verified as a forbidden turn. The generated network remains a local build
artifact and is not evidence of citywide coverage or observed traffic.

The pilot contains 2,066 directed road edges and 897 junctions; nine SUMO
traffic-light nodes are present, eight inside the selected boundary. Its
bounded network has eight weakly connected components: a 2,040-edge main
component and seven small boundary fragments (26 edges total). Those fragments
connect to the main component in the full candidate network, but are isolated
within this pilot crop. The pilot has 520 passenger-road OSM ways, 34
bus-only ways and 61 excluded ways. All 124 selected one-way ways were mapped
with matching direction; no turn-restriction relation was retained in this
area, so turn-restriction behavior was not exercised. OSM way-name matching
found 23 Agha Shahi (9th Avenue) ways and six Srinagar Highway ways in the
network; no IJP Road-named way was selected in this crop. See
[docs/osm-to-sumo.md](docs/osm-to-sumo.md) for route checks, signal locations,
geometry warnings and boundary details.

Regenerate the unchanged full candidate in the project virtual environment
(requires the `osmium` command-line tool):

```bash
.venv/bin/python -m pip install -e "./backend[osm,sumo,test]"
export SUMO_HOME="$(
  .venv/bin/python -c 'import sumo; print(sumo.SUMO_HOME)'
)"
.venv/bin/python scripts/osm/build_islamabad.py --overwrite
```

Regenerate the pilot separately; `--overwrite` only replaces files in the
specified pilot output directory:

```bash
.venv/bin/python scripts/osm/build_islamabad.py \
  --input data/osm/extracts/islamabad-initial.osm.pbf \
  --bbox 73.036,33.675,73.058,33.695 \
  --output-dir data/generated/pilot_a \
  --validation-report \
  --overwrite
```

The pilot boundary selects intersecting road edges; SUMO retains complete
edge geometry, so some geometry extends beyond the rectangle. The output is a
network-selection crop, not a geometrically clipped polygon or a
traffic-demand scenario. See [docs/osm-to-sumo.md](docs/osm-to-sumo.md) for
the exact bounds, validation results, limitations, and inspection commands.

## Phase 4: synthetic pilot traffic experiment

The separate `simulation/scenarios/islamabad_pilot/` experiment generates
seeded low-, medium-, and high-demand passenger-car routes and runs them on a
derived copy of the pilot network. The original pilot network/configuration
and the synthetic API scenario remain unchanged. SUMO's imported fixed-time
programs are retained when their movement groups are conflict-free; six
programs with simultaneous foe-conflict green indications (including
permissive `g` states) are replaced only in the experiment copy with assumed
30-second green, 3-second yellow, and 1-second all-red phases. These timings
are not calibrated to real Islamabad signals.

The demand is wholly synthetic: passenger cars only, random fringe-to-fringe
routes, and a 15-minute departure window followed by a 15-minute simulation
drain period. Exact vehicle counts and measured results are written to JSON
under the ignored `data/generated/islamabad_pilot_experiment/` directory.
The API can run each of those demand levels using isolated runtime
configurations; it does not overwrite the experiment's SUMO outputs. This
demand does not model observed traffic. See
[docs/simulation-setup.md](docs/simulation-setup.md) for setup, commands,
metric definitions, signal inventory, and limitations.

## Phase 5: FastAPI simulation integration

The existing API manager can select the synthetic grid or the generated
Islamabad pilot with `low`, `medium`, or `high` synthetic demand. It exposes
scenario discovery, status, stepping, stopping, live vehicle and signal
telemetry, and live metrics. Pilot positions are converted to WGS84 using the
network's projection and offset metadata; local synthetic-grid positions stay
in SUMO coordinates and are not represented as geographic values. The
WebSocket stream advances one simulation step per message. The API does not
implement database persistence, authorization, or pause/resume endpoints.
Phase 7 adds limited simulation-only traffic intelligence as described below.

## Phase 6: Islamabad digital twin and control room

The React frontend in `frontend/` connects to the FastAPI simulation API.
Cesium displays the generated pilot network as GeoJSON in WGS84, with
OpenStreetMap tiles for geographic context. Road geometry is fetched once from
`GET /api/simulation/network`; SUMO vehicle positions and traffic-light states
are read from the existing telemetry contracts and streamed over the
simulation WebSocket. The UI can start or stop the `islamabad_pilot` scenario
with low, medium, or high synthetic passenger-car demand, and reports live
counts, speed, waiting time, signal state, and simulation time.

This is a simulation-only prototype. The map shows a pilot crop, the demand is
synthetic, map imagery requires network access, and no camera observations,
database persistence, or roadside controller is connected. Cesium requires
WebGL; browsers where its 3D context cannot
initialize display the same real SUMO geometry and live positions in an
interactive vector fallback.

## Phase 7: simulation traffic intelligence

The pilot simulation can classify congestion from occupied SUMO edges, adjust
the current green duration at topology-checked signal `210591146`, apply and
clear a simulation-only 1 m/s speed restriction on a selected edge, and
calculate passenger-accessible route recommendations using live speeds where
available. Adaptive timing is bounded to 10–50 seconds (30 seconds when no
queue is measured); the controller does not rewrite yellow or all-red phases.
Congestion omits unoccupied edges. An obstruction is a speed restriction, not a
road closure, and clearing restores each lane's prior speed.

Route alternatives are recommendations only: AURA does not reroute vehicles.
Only signal `210591146` is adaptively controlled; its conflict-free phase
program and timing assumptions are simulation topology checks, not physical
safety validation. Emergency/VIP priority and fixed-versus-adaptive experiment
comparison remain unimplemented. All telemetry and interventions are
simulation data and do not control Islamabad's real roads or signals.

Run the API from the repository root in one terminal:

```bash
.venv/bin/python -m uvicorn backend.app.main:app --reload \
  --host 127.0.0.1 --port 8000
```

In another terminal, install the locked frontend dependencies if needed and
start Vite:

```bash
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1
```

Open `http://127.0.0.1:5173`. Select a demand profile and choose **Start
simulation**. Use **Stop active run** to end it. Vite proxies `/api` HTTP and
WebSocket traffic to the backend at `127.0.0.1:8000`.

The simulation endpoint set includes:

```text
GET  /api/simulation/scenarios
GET  /api/simulation/status
GET  /api/simulation/network
POST /api/simulation/start
POST /api/simulation/stop
GET  /api/simulation/vehicles
GET  /api/simulation/traffic-lights
GET  /api/simulation/metrics
GET  /api/simulation/intelligence
POST /api/simulation/intelligence/control-mode
POST /api/simulation/intelligence/incidents
DELETE /api/simulation/intelligence/incidents/{edge_id}
POST /api/simulation/intelligence/routes
WS   /api/simulation/ws?interval_seconds=1
```

For example, the same pilot start request can be sent directly to FastAPI:

```bash
curl --fail -X POST http://127.0.0.1:8000/api/simulation/start \
  -H 'Content-Type: application/json' \
  -d '{"scenario":"islamabad_pilot","demand_level":"medium","use_gui":false}'
curl --fail -X POST http://127.0.0.1:8000/api/simulation/stop
```

The frontend opens the WebSocket at the same origin and uses it as the sole
step-advancing live stream; it does not run a competing polling or `/step`
loop. Its same-origin socket URL is
`ws://127.0.0.1:5173/api/simulation/ws?interval_seconds=1` in development
(FastAPI directly serves `ws://127.0.0.1:8000/api/simulation/ws?interval_seconds=1`).
The network endpoint returns the static GeoJSON road geometry and pilot
boundary. Its road names are joined from OSM way identifiers when the local
PBF and optional PyOsmium dependency are available. The basemap is contextual
OSM imagery and is attributed in the map. Vehicles without geographic
coordinates are omitted rather than positioned artificially.

Build and lint the frontend with:

```bash
npm --prefix frontend run build
npm --prefix frontend run lint
```

Run backend and simulation tests with:

```bash
.venv/bin/python -m pytest -c backend/pyproject.toml
```

Run the API from the repository root (SUMO and its bundled TraCI tools must be
installed and discoverable):

```bash
. .venv/bin/activate
python -m uvicorn backend.app.main:app --reload
```

In another terminal, discover scenarios and start the medium-demand pilot:

```bash
curl --fail http://127.0.0.1:8000/api/simulation/scenarios
curl --fail -X POST http://127.0.0.1:8000/api/simulation/start \
  -H 'Content-Type: application/json' \
  -d '{"scenario":"islamabad_pilot","demand_level":"medium","use_gui":false}'
curl --fail -X POST http://127.0.0.1:8000/api/simulation/step \
  -H 'Content-Type: application/json' -d '{"steps":1}'
curl --fail http://127.0.0.1:8000/api/simulation/vehicles
curl --fail http://127.0.0.1:8000/api/simulation/traffic-lights
curl --fail http://127.0.0.1:8000/api/simulation/metrics
curl --fail -X POST http://127.0.0.1:8000/api/simulation/stop
```

The same start endpoint accepts `scenario: "synthetic"` (the default, with no
demand level) or `scenario: "islamabad_pilot"` with an explicit demand level.
The WebSocket endpoint is `ws://127.0.0.1:8000/api/simulation/ws`; it streams
`simulation_update` messages containing simulation time, vehicles,
traffic-light states, and metrics while advancing the simulation. See
[docs/simulation-setup.md](docs/simulation-setup.md) for the full endpoint
contract, example message fields, metric semantics, and known limitations.

### Geographic scope and roadmap

The long-term target is the **main urban Islamabad road network**, not the
entire Islamabad Capital Territory. Intended coverage includes developed and
usable roads serving northern sectors E-12, E-11, E-10, E-9 and E-8; western
sectors I-12, I-11, I-10, I-9 and I-8; the main F-, G- and H-series sectors;
relevant E- and I-series connections; and the major roads linking these areas.
The scope also includes Srinagar Highway (formerly Kashmir Highway), 7th,
8th and 9th Avenues, IJP Road, Margalla Road, Islamabad Expressway,
Constitution Avenue, Blue Area and their surrounding major connecting roads,
Faizabad Interchange, and important connections between Islamabad and
Rawalpindi. Coverage is limited to existing and usable road infrastructure;
it does not assume every planned sector or road is developed. Distant rural
and agricultural areas, protected zones and unrelated peripheral settlements
are outside the initial target.

The implementation roadmap is:

1. **Stage 1 — Peshawar Morr pilot:** a first real geographic SUMO network
   around connected portions of Srinagar Highway, 9th Avenue, IJP Road and
   nearby roads. The network and synthetic demand experiment exist and can be
   selected through the API; observed-demand calibration remains future work.
   Phase 7 adaptive timing is limited to one topology-checked signal.
2. **Stage 2 — Northern and western expansion:** developed roads around E-12
   and I-12, Srinagar Highway and IJP Road connections, and relevant nearby
   sector roads.
3. **Stage 3 — Central Islamabad:** main E-, F-, G-, H- and I-series sector
   roads, 7th, 8th and 9th Avenue connections, Margalla Road, and important
   junctions and connectors.
4. **Stage 4 — Eastern and southern expansion:** Constitution Avenue, Blue
   Area connections, Faizabad Interchange and relevant Islamabad Expressway
   corridors.
5. **Stage 5 — Citywide network integration:** connect the developed areas.
   The current prototype's routing, congestion, adaptive signal and obstruction
   features apply only to the limited pilot simulation; emergency/VIP priority
   remains future work.

The geographic 3D digital twin currently displays the Stage 1 Peshawar Morr
pilot, not the full main urban Islamabad scope. The SUMO simulation is a
separate, more detailed layer that will expand stage by stage; a road shown as
context on the map does not mean that it is represented in the SUMO network.
The pilot uses a local OSM-derived network and synthetic demand only; it has no
real-world traffic observations and does not represent all of Islamabad.
Future-stage bounds remain undecided. No additional OSM download has been made.

### Setup

Python 3.11 or newer and SUMO are required. From the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e "./backend[osm,test,sumo]"
```

See [docs/simulation-setup.md](docs/simulation-setup.md) for SUMO installation,
verification, and test instructions.

### Run the API

```bash
python -m uvicorn backend.app.main:app --reload
```

Check `http://127.0.0.1:8000/api/health`. To run the synthetic simulation,
call the simulation API endpoints as described in
[docs/simulation-setup.md](docs/simulation-setup.md).

Run all backend and simulation tests from the repository root:

```bash
python -m pytest -c backend/pyproject.toml
```

`backend/.env.example` contains no credentials. PostgreSQL and frontend
integration are not required yet. OSM network generation uses the supplied
extracts and does not download data.
