# AURA architecture

## Current scope

AURA is organized as a set of independently testable components. Phases 1 and
2 establish the Pydantic contracts, FastAPI health and simulation endpoints,
SUMO/TraCI lifecycle management, simulation telemetry, and coordinate
conversion. Phase 3 adds an offline OSM preprocessing pipeline and generates
a full Islamabad candidate network and a separate Peshawar Morr pilot network.
Phase 4 adds reproducible synthetic demand, Phase 5 exposes the existing
synthetic scenario and Islamabad pilot through the same simulation manager,
Phase 6 connects a Cesium frontend to live pilot telemetry, and Phase 7 adds
bounded simulation-only signal timing, congestion classification, reversible
speed obstructions, and passenger route recommendations. The pilot and demand
files are local, ignored build artifacts. There is no database connection,
camera pipeline, emergency/VIP priority, or fixed-versus-adaptive experiment
comparison.

## Geographic scope and expansion roadmap

The long-term geographic target is the **main urban road network of
Islamabad**, not the full Islamabad Capital Territory. It includes existing
and usable roads serving northern E-12, E-11, E-10, E-9 and E-8; western
I-12, I-11, I-10, I-9 and I-8; the main F-, G- and H-series sectors; and
relevant E-/I-series and other sector connections. It also includes Srinagar
Highway (formerly Kashmir Highway), 7th, 8th and 9th Avenues, IJP Road,
Margalla Road, Islamabad Expressway, Constitution Avenue, Blue Area and their
surrounding major connecting roads, Faizabad Interchange, and important
Islamabad–Rawalpindi connections. The scope must reflect infrastructure that
exists and is usable; planned sectors and roads are not presumed complete.
Distant rural or agricultural areas, protected zones, and unrelated
peripheral settlements are not part of the initial scope.

Geographic coverage and traffic simulation are separate layers. The planned
3D digital twin should support map coverage across the full intended urban
scope as verified geographic data becomes available. Detailed SUMO simulation
will expand progressively; visualizing a road in the map is not evidence that
the road is represented in a SUMO network. A Peshawar Morr pilot network has
been generated locally from the supplied OSM extract. The separate Phase 4
synthetic-demand experiment is now selectable through the API. Neither the
pilot nor its demand experiment covers all Islamabad. The only checked-in
network is still the synthetic, local-coordinate smoke-test grid, and it must
remain clearly labelled as synthetic.

The planned SUMO expansion is:

1. **Stage 1 — Peshawar Morr pilot:** network coverage around connected
   portions of Srinagar Highway, 9th Avenue, IJP Road and nearby roads. The
   pilot network is generated and has separate low-, medium-, and high-demand
   synthetic runs. Observed demand calibration remains future work; adaptive
   timing is currently limited to one topology-checked signal.
2. **Stage 2 — Northern and western expansion:** developed E-12 and I-12
   areas, Srinagar Highway and IJP Road connections, and relevant nearby
   sector roads.
3. **Stage 3 — Central Islamabad:** main E-, F-, G-, H- and I-series road
   network, 7th, 8th and 9th Avenue connections, Margalla Road, and important
   intersections and connectors.
4. **Stage 4 — Eastern and southern expansion:** Constitution Avenue, Blue
   Area connections, Faizabad Interchange, and relevant Islamabad Expressway
   corridors.
5. **Stage 5 — Citywide network integration:** connect the previously
   developed areas. Extending route recommendations, congestion analysis,
   adaptive signal simulation, and incident handling beyond the pilot, plus
   emergency/VIP priority scenarios, remain future capabilities.

The provisional Stage 1 pilot boundary is west 73.036, south 33.675, east
73.058, north 33.695 (WGS84). The full candidate in
`data/generated/islamabad/` remains unchanged; the pilot is generated
separately in `data/generated/pilot_a/`. Its bounding box selects intersecting
road edges, while retained SUMO edges keep their full OSM geometry and may
extend beyond the rectangle. The pilot has eight weakly connected components,
including seven small boundary fragments that reconnect in the full
candidate. The source pilot network has no retained turn-restriction relation
or embedded traffic demand; the separate Phase 4 experiment adds synthetic
routes without modifying that source network. The pilot and full candidate
reports record their own projection and network
metadata; neither output extent defines the project's long-term geographic
boundary. The pilot network itself has no routes or demand; Phase 4 generates
separate synthetic routes and results under the ignored
`data/generated/islamabad_pilot_experiment/`. Network assets remain
independently inspectable and provenance-tracked, with explicit CRS metadata
and a documented connection strategy before areas are merged into a larger
network.

## Components and ownership

| Component | Owns | Planned interfaces |
| --- | --- | --- |
| `frontend/` | Pilot map, simulation controls, live telemetry, traffic-intelligence controls, and map overlays | HTTP API and WebSocket client |
| `backend/` | API boundary, validation, single-manager orchestration, and event distribution | REST endpoints and WebSocket stream |
| `simulation/` | SUMO lifecycle, TraCI adapter, telemetry, bounded adaptive signal timing, congestion, incidents, and coordinate conversion | Backend simulation service; telemetry and interventions are simulation-sourced |
| `routing/` | Passenger-access-aware SUMO graph routes using measured speed costs where available | Route recommendation service; calculated routes are not driven by vehicles |
| `ai/` | Prediction and signal-policy decisions | Consumes time-series/traffic observations and returns typed predictions or proposals |
| `computer_vision/` | Camera-frame ingestion, YOLO detection, and object tracking | Produces observations with camera, model, and confidence provenance |
| `scripts/osm/` | Configurable OSM filtering, access policy, SUMO type map, and network validation | Produces passenger and bus-only OSM extracts, SUMO network, config, and report |
| `data/` | Geographic inputs, network assets, and scenario data | Versioned inputs with source, licensing, and coordinate metadata |
| `tests/` | Contract, component, and integration verification | Tests shared schemas and component boundaries |

Components communicate through backend-owned contracts rather than importing
each other's implementation details. The backend is the boundary for API
validation and, when implemented, authorization and persistence. Long-running
simulation, routing, prediction, and vision work should be behind service
interfaces so it can be tested independently and integrated without coupling
the UI to those runtimes.

## Planned data flow

1. The offline OSM pipeline filters a preserved PBF using configured highway
   classes and a conservative passenger-access policy. It separates bus-only
   roads, retains applicable turn-restriction relations and useful OSM tags,
   converts the filtered PBF to OSM XML for SUMO 1.18, then invokes
   `netconvert` with a project-owned passenger-car type map. It records
   network projection metadata, component statistics, traffic lights, access,
   one-way, turn-restriction, and route-validation results. It does not run
   from an API request.
2. The scenario registry selects either the checked-in synthetic grid or one
   of the generated Islamabad pilot demand levels. For the pilot, it creates
   an isolated API `.sumocfg` referencing the Phase 4 network and route files;
   output elements are intentionally omitted so API runs cannot overwrite the
   experiment's trip, summary, or queue reports.
3. The SUMO manager owns process lifecycle, scenario configuration, stepping,
    and per-run cumulative departure/arrival counts. It starts `sumo` (or
    `sumo-gui`) and opens a TraCI connection. SUMO's bundled `tools/traci` is
    located using `SUMO_HOME` or standard Linux installation paths.
4. The simulation API calls the manager; separate vehicle and traffic-light
    monitors query TraCI. FastAPI handlers validate requests and serialize
    telemetry but do not execute SUMO commands or duplicate monitor logic.
5. Vehicle telemetry always includes SUMO `x,y` and the network's
    `projParameter`. For projected networks, the API additionally reports
    WGS84 longitude/latitude using the network projection and `netOffset`.
    Networks without geographic projection metadata, such as the synthetic
    grid, have null geographic coordinates rather than fabricated values.
6. HTTP endpoints expose scenario discovery, status, start, step, stop,
    vehicles, traffic lights, metrics, and Phase 7 intelligence operations. The
    WebSocket at `/api/simulation/ws` advances one SUMO step per update and
    sends a simulation-sourced snapshot, including intelligence telemetry.
    The simulation remains step-driven; there are no separate pause/resume
    endpoints or competing frontend step loop.
7. The frontend fetches static pilot GeoJSON once from
    `/api/simulation/network`. It opens the WebSocket for live updates instead
    of polling `/step`; the socket advances the simulation. Cesium overlays
    actual WGS84 SUMO road geometry, live geographic vehicle positions, and
    traffic-light states. Phase 7 adds congestion, obstruction, and calculated
    route overlays. OpenStreetMap tiles are contextual imagery with visible
    attribution; they are not SUMO network geometry.
8. Congestion is computed from actual vehicle observations on occupied edges.
    Route recommendations use SUMO connectivity and passenger-accessible lanes,
    current average speed on occupied edges, and the SUMO speed limit elsewhere.
    Active obstruction edges are excluded when a connected alternative exists;
    recommendations do not reroute vehicles.
9. A road obstruction is implemented by reducing the maximum speed on every
    edge lane to 1 m/s and restoring the original lane speeds when cleared. It
    is a simulation speed restriction, not a lane or road closure.
10. Future camera and external adapters will produce `TrafficObservation`
   records with their own source and provenance. Those real-world observation
   sources are not implemented.
11. Adaptive signal actions are sent only to the simulation adapter. The
   prototype does not issue real-world controller commands.
12. Priority request contracts retain explicit authorization state, but no
   priority workflow is implemented. A future request must not activate until
   the backend has recorded approved status and reviewer metadata.

The exact persistence and messaging technologies beyond PostgreSQL and
WebSockets remain to be selected when those integrations are implemented.
The current simulation manager is process-local and intended for a single
FastAPI worker; multi-worker lifecycle coordination is not implemented.

## Shared contracts

The schemas are in `backend/app/schemas/`:

- `TrafficObservation` identifies its source (`simulation`, `camera`, or
  `external`), source record, timezone-aware observation time, confidence in
  the range 0–1, provenance metadata, location, and vehicle states.
- `VehicleState` carries a vehicle identifier, geographic position, speed,
  heading, and type.
- `Incident` carries its category, severity, status, location, report time,
  source, confidence, and provenance.
- `Route` carries geographic waypoints, distance, estimated duration,
  creation time, source, and provenance.
- `PriorityRequest` records request type and authorization status. Approval
  requires reviewer and review-time metadata; inactive/unapproved requests
  cannot be activated.
- `SignalState` describes a junction's single active movement and aspect.
  Modeling only one movement per state is deliberately conservative: it
  prevents simultaneous green indications without assuming an unverified
  compatibility matrix. A transition validator requires green → yellow →
  all-red → green, and callers must supply the required yellow and all-red
  clearances. Those durations must come from the applicable signal-safety
  configuration; this phase does not invent timing values.

Schemas reject unknown fields and use immutable model instances. Timestamps
must include a timezone.

## Geographic coordinates

API `GeoPoint` values use WGS 84 longitude and latitude in decimal degrees
(EPSG:4326), with longitude first and latitude second. Validate longitude in
`[-180, 180]` and latitude in `[-90, 90]`.

SUMO road networks use projected planar coordinates in meters, not API
longitude/latitude degrees. For Islamabad, use WGS 84 / UTM zone 43N
(EPSG:32643) for geographic projections in the Islamabad region. The
`wgs84_to_utm43` and `utm43_to_wgs84` helpers use pyproj with explicit
longitude/latitude axis order. For a SUMO network, use
`NetworkCoordinateConverter.from_network_file()` to read the actual
`<location projParameter>` and `netOffset` metadata. The generated candidate
network records `+proj=utm +zone=43 +datum=WGS84 +units=m +no_defs`; the
pipeline verifies that this matches the configured projection. SUMO's
coordinates are not assumed to be UTM; a network with `projParameter="!"` or
`"-"` has no reversible geographic projection and cannot be converted to
WGS84 with that helper. Do not pass projected values as API longitude/latitude
or mix projection zones.

## Safety and provenance invariants

- Traffic observations require an enumerated source, source ID, aware
  timestamp, confidence, and provenance map.
- Priority activation requires approved authorization status and recorded
  reviewer metadata. A request payload is not itself proof of authorization;
  future API handlers must control who can set approval fields.
- Adaptive timing currently supports only SUMO signal `210591146`, selected
  because its derived movement groups were checked for conflicting greens.
  The controller adjusts only the current green duration (10–50 seconds, with
  a 30-second baseline when no queue is measured); it does not rewrite yellow
  or all-red phases. These are simulation assumptions, not physical signal
  safety validation.
- Simulation actions remain simulation-only. No real-world signal control
  interface is part of the prototype.
- Signal monitoring reads TLS phase, state, program, duration, and controlled
  links. The adaptive controller is limited to the supported signal above;
  other signals retain their fixed SUMO programs.
- Sample and generated values must be labelled as simulated and must not be
  described as current real-world traffic.

## Phase boundaries

The SUMO integration and synthetic network are implemented and covered by
offline tests. The OSM pipeline has generated a full candidate and a separate
pilot from the supplied extract; their filtered PBFs, SUMO networks,
configurations, and reports are under ignored `data/generated/` and are not
checked-in assets. The pilot uses provisional bounds
73.036,33.675,73.058,33.695; it has 2,066 edges, 897 junctions, nine signal
nodes (one outside the requested rectangle), and eight weakly connected
components. Its validation confirms passenger access, 124 one-way ways, three
routed O-D pairs, alternative paths between signals, and SUMO loading. The
pilot has no retained turn restriction, and complete edge geometries extend
beyond the selection rectangle.

Phase 7 adds live congestion classification, bounded adaptive timing at one
signal, reversible lane-speed obstructions, and route recommendations. The
congestion thresholds are documented in `simulation-setup.md`; unoccupied
edges have no inferred level. The adaptive controller uses measured queue
counts at the start of each green phase and leaves clearance phases unchanged.
Routes honor passenger access and are recommendations, not actual vehicle
rerouting. Emergency/VIP priority, fixed-versus-adaptive experiment comparison,
prediction, computer vision, database persistence, and operational
authentication remain future work. The map still covers only this pilot and
uses OSM imagery for context; where WebGL cannot initialize, the UI renders the
same network and telemetry in a WGS84 vector fallback.
