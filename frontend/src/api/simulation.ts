export type DemandLevel = 'low' | 'medium' | 'high'
export type ScenarioId = 'synthetic' | 'islamabad_pilot'
export type SignalControlMode = 'fixed_time' | 'adaptive'
export type CongestionLevel = 'free_flow' | 'moderate' | 'heavy' | 'severe'

export interface SimulationScenario {
  scenario_id: ScenarioId
  name: string
  available: boolean
  demand_levels: DemandLevel[]
  default_demand_level: DemandLevel | null
}

export interface SimulationStatus {
  running: boolean
  simulation_time: number | null
  step_length: number
  gui: boolean
  network_projection: string | null
  scenario: ScenarioId
  demand_level: DemandLevel | null
}

export interface VehicleTelemetry {
  vehicle_id: string
  x: number
  y: number
  speed_mps: number
  road_id: string
  longitude: number | null
  latitude: number | null
  heading_degrees: number
  vehicle_type: string
  waiting_time_s: number
}

export interface TrafficLightTelemetry {
  traffic_light_id: string
  x: number
  y: number
  longitude: number | null
  latitude: number | null
  phase_index: number
  state: string
  program_id: string
  phase_duration_s: number
  next_switch_time_s: number
  phase_remaining_s: number
  controlled_links: [string, string, string][][]
}

export interface LaneQueue {
  lane_id: string
  halting_vehicle_count: number
}

export interface SimulationMetrics {
  source: 'simulation'
  simulation_time: number
  running_vehicle_count: number
  departed_vehicle_count: number
  arrived_vehicle_count: number
  average_speed_mps: number | null
  average_waiting_time_s: number | null
  total_waiting_time_s: number
  signal_approach_queued_vehicles: number
  signal_approach_queues: LaneQueue[]
}

export interface CongestionSegment {
  edge_id: string
  road_name: string | null
  level: CongestionLevel
  vehicle_count: number
  average_speed_mps: number
  average_waiting_time_s: number
  stopped_vehicle_count: number
  density_vehicles_per_km_lane: number
}

export interface SignalDecision {
  signal_id: string
  phase_index: number
  queue_vehicles: number
  other_approach_queue_vehicles: number
  green_duration_s: number
  simulation_time: number
  reason: string
}

export interface SimulationIncident {
  incident: {
    incident_id: string
    incident_type: string
    severity: 'low' | 'moderate' | 'high' | 'critical'
    status: 'reported' | 'confirmed' | 'resolved'
    location: { longitude: number; latitude: number }
    reported_at: string
    source: 'simulation' | 'camera' | 'external'
    source_id: string
    confidence: number
    provenance: Record<string, string>
  }
  edge_id: string
  speed_restriction_mps: number
  started_at_simulation_time: number
}

export interface TrafficIntelligence {
  source: 'simulation'
  available: boolean
  unavailable_reason: string | null
  simulation_time: number
  control_mode: SignalControlMode
  supported_signal_ids: string[]
  last_signal_decision: SignalDecision | null
  congestion_segments: CongestionSegment[]
  active_incidents: SimulationIncident[]
  priority_requests: PriorityRequestView[]
  priority_route_options: PriorityRouteOption[]
}

export interface RouteRecommendation {
  route_id: string
  edge_ids: string[]
  distance_m: number
  estimated_travel_time_s: number
  observed_edge_count: number
  status: 'calculated_not_driven'
}

export interface RouteAlternatives {
  source: 'simulation'
  simulation_time: number
  from_edge: string
  to_edge: string
  routes: RouteRecommendation[]
  methodology: string
}

export interface PriorityRequestRecord {
  request_id: string
  request_type: 'ambulance' | 'vip'
  requester_id: string
  authorization_status: 'pending' | 'approved' | 'denied' | 'revoked'
  requested_at: string
  reviewed_by: string | null
  reviewed_at: string | null
  priority_active: boolean
}

export interface PriorityRouteOption {
  from_edge: string
  to_edge: string
  edge_ids: string[]
  distance_m: number
  estimated_travel_time_s: number
  signal_id: string
}

export interface PriorityRequestView {
  request: PriorityRequestRecord
  workflow_status:
    | 'pending'
    | 'approved'
    | 'active'
    | 'released'
    | 'completed'
    | 'cancelled'
  from_edge: string
  to_edge: string
  route_edge_ids: string[]
  route_distance_m: number
  estimated_travel_time_s: number
  route_status: 'calculated_not_driven' | 'in_simulation'
  supported_signal_ids: string[]
  signal_priority_state:
    | 'not_approaching'
    | 'awaiting_protected_green'
    | 'green_extended'
    | 'released'
  vehicle_id: string | null
  current_edge: string | null
  route_progress: number
  message: string
}

export interface ComparisonRunResult {
  simulation_duration_seconds: number
  simulation_seed: number
  scheduled_vehicles: number
  departed_vehicles: number
  arrived_vehicles: number
  still_running_at_end: number
  not_departed_at_end: number
  vehicle_completion_status: 'all_arrived' | 'incomplete'
  average_waiting_time_seconds: number | null
  average_travel_time_seconds: number | null
  average_speed_kmh: number | null
  average_queue_length_meters: number | null
  maximum_queue_length_meters: number | null
}

export interface ComparisonMetric {
  metric:
    | 'average_waiting_time_seconds'
    | 'average_travel_time_seconds'
    | 'average_speed_kmh'
    | 'arrived_vehicles'
    | 'average_queue_length_meters'
    | 'maximum_queue_length_meters'
  label: string
  unit: string
  fixed_time: number | null
  adaptive: number | null
  absolute_difference: number | null
  percent_difference: number | null
}

export interface FixedAdaptiveComparison {
  source: 'simulation'
  run_id: string
  conditions: {
    scenario: 'islamabad_pilot'
    demand_level: DemandLevel
    network: string
    simulation_duration_seconds: number
    step_length_seconds: number
    simulation_seed: number
    scheduled_vehicles: number
    adaptive_signal_ids: string[]
    traffic_is_synthetic: true
  }
  fixed_time: ComparisonRunResult
  adaptive: ComparisonRunResult
  metrics: ComparisonMetric[]
  difference_definition: 'adaptive_minus_fixed_time'
  methodology: string
}

export interface SimulationUpdate {
  type: 'simulation_update'
  source: 'simulation'
  scenario: ScenarioId
  demand_level: DemandLevel | null
  simulation_time: number
  vehicles: VehicleTelemetry[]
  traffic_lights: TrafficLightTelemetry[]
  metrics: SimulationMetrics
  intelligence: TrafficIntelligence
}

interface VehiclesResponse {
  simulation_time: number
  vehicles: VehicleTelemetry[]
}

interface TrafficLightsResponse {
  simulation_time: number
  traffic_lights: TrafficLightTelemetry[]
}

interface TrafficIntelligenceResponse {
  source: 'simulation'
  available: boolean
  unavailable_reason: string | null
  simulation_time: number
  control_mode: SignalControlMode
  supported_signal_ids: string[]
  last_signal_decision: SignalDecision | null
  congestion_segments: CongestionSegment[]
  active_incidents: SimulationIncident[]
  priority_requests: PriorityRequestView[]
  priority_route_options: PriorityRouteOption[]
}

export interface ApiErrorMessage {
  type: 'error'
  detail: string
}

export type SimulationStreamMessage = SimulationUpdate | ApiErrorMessage

export type Wgs84Position = [longitude: number, latitude: number]

export interface RoadFeature {
  type: 'Feature'
  geometry: {
    type: 'LineString'
    coordinates: Wgs84Position[]
  }
  properties: {
    kind: 'road'
    edge_id: string
    osm_way_id: number | null
    road_name: string | null
    road_class: string | null
    lane_count: number
    speed_mps: number | null
    major: boolean
    geometry_source: string
  }
}

export interface BoundaryFeature {
  type: 'Feature'
  geometry: {
    type: 'Polygon'
    coordinates: Wgs84Position[][]
  }
  properties: {
    kind: 'pilot_boundary'
    name: string
  }
}

export interface PilotNetwork {
  type: 'FeatureCollection'
  metadata: {
    scenario: 'islamabad_pilot'
    geometry_source: string
    road_name_source: string | null
    network_projection: string
    boundary_wgs84: {
      west: number
      south: number
      east: number
      north: number
    }
    road_edge_count: number
    named_road_count: number
    named_major_road_count: number
    warnings: string[]
  }
  features: (RoadFeature | BoundaryFeature)[]
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    throw new Error(`Backend returned a non-JSON response (${response.status})`)
  }

  if (!response.ok) {
    const detail =
      typeof payload === 'object' &&
      payload !== null &&
      'detail' in payload &&
      typeof payload.detail === 'string'
        ? payload.detail
        : `Backend request failed (${response.status})`
    throw new Error(detail)
  }
  return payload as T
}

export function getScenarios(): Promise<{ scenarios: SimulationScenario[] }> {
  return requestJson('/api/simulation/scenarios')
}

export function getStatus(): Promise<SimulationStatus> {
  return requestJson('/api/simulation/status')
}

export function getInitialLiveSnapshot(
  status: SimulationStatus,
): Promise<SimulationUpdate> {
  return Promise.all([
    requestJson<VehiclesResponse>('/api/simulation/vehicles'),
    requestJson<TrafficLightsResponse>('/api/simulation/traffic-lights'),
    requestJson<SimulationMetrics>('/api/simulation/metrics'),
    requestJson<TrafficIntelligenceResponse>('/api/simulation/intelligence'),
  ]).then(([vehicles, signals, metrics, intelligence]) => ({
    type: 'simulation_update',
    source: 'simulation',
    scenario: status.scenario,
    demand_level: status.demand_level,
    simulation_time: metrics.simulation_time,
    vehicles: vehicles.vehicles,
    traffic_lights: signals.traffic_lights,
    metrics,
    intelligence,
  }))
}

export function getPilotNetwork(): Promise<PilotNetwork> {
  return requestJson('/api/simulation/network')
}

export function startSimulation(
  demandLevel: DemandLevel,
): Promise<SimulationStatus> {
  return requestJson('/api/simulation/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      scenario: 'islamabad_pilot',
      demand_level: demandLevel,
      use_gui: false,
    }),
  })
}

export function stopSimulation(): Promise<SimulationStatus> {
  return requestJson('/api/simulation/stop', { method: 'POST' })
}

export function setSignalControlMode(
  mode: SignalControlMode,
): Promise<TrafficIntelligence> {
  return requestJson('/api/simulation/intelligence/control-mode', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  })
}

export function activateRoadIncident(edgeId: string): Promise<SimulationIncident> {
  return requestJson('/api/simulation/intelligence/incidents', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ edge_id: edgeId }),
  })
}

export function clearRoadIncident(edgeId: string): Promise<SimulationIncident> {
  return requestJson(
    `/api/simulation/intelligence/incidents/${encodeURIComponent(edgeId)}`,
    { method: 'DELETE' },
  )
}

export function getRouteAlternatives(
  fromEdge: string,
  toEdge: string,
): Promise<RouteAlternatives> {
  return requestJson('/api/simulation/intelligence/routes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from_edge: fromEdge, to_edge: toEdge, limit: 2 }),
  })
}

export function createPriorityRequest(
  requesterId: string,
  fromEdge: string,
  toEdge: string,
): Promise<PriorityRequestView> {
  return requestJson('/api/simulation/intelligence/priority-requests', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      requester_id: requesterId,
      from_edge: fromEdge,
      to_edge: toEdge,
    }),
  })
}

export function authorizePriorityRequest(
  requestId: string,
  reviewedBy: string,
): Promise<PriorityRequestView> {
  return requestJson(
    `/api/simulation/intelligence/priority-requests/${encodeURIComponent(requestId)}/authorize`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reviewed_by: reviewedBy }),
    },
  )
}

export function activatePriorityRequest(
  requestId: string,
): Promise<PriorityRequestView> {
  return requestJson(
    `/api/simulation/intelligence/priority-requests/${encodeURIComponent(requestId)}/activate`,
    { method: 'POST' },
  )
}

export function cancelPriorityRequest(
  requestId: string,
): Promise<PriorityRequestView> {
  return requestJson(
    `/api/simulation/intelligence/priority-requests/${encodeURIComponent(requestId)}`,
    { method: 'DELETE' },
  )
}

export function runFixedAdaptiveComparison(
  demandLevel: DemandLevel,
): Promise<FixedAdaptiveComparison> {
  return requestJson('/api/simulation/comparison', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ demand_level: demandLevel }),
  })
}

export function createSimulationSocket(): WebSocket {
  const socketUrl = new URL(
    '/api/simulation/ws?interval_seconds=1',
    window.location.origin,
  )
  socketUrl.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return new WebSocket(socketUrl)
}
