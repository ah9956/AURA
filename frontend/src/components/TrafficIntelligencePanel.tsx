import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  BarChart3,
  Construction,
  Gauge,
  Route,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react'
import type {
  DemandLevel,
  FixedAdaptiveComparison,
  PilotNetwork,
  PriorityRequestView,
  RouteAlternatives,
  SignalControlMode,
  TrafficIntelligence,
} from '../api/simulation'

interface TrafficIntelligencePanelProps {
  intelligence: TrafficIntelligence | null
  network: PilotNetwork | null
  routeAlternatives: RouteAlternatives | null
  isPilotActive: boolean
  actionPending: boolean
  actionError: string | null
  onControlModeChange: (mode: SignalControlMode) => Promise<void>
  onActivateIncident: (edgeId: string) => Promise<void>
  onClearIncident: (edgeId: string) => Promise<void>
  onRouteRequest: (fromEdge: string, toEdge: string) => Promise<RouteAlternatives>
  onCreatePriorityRequest: (
    requesterId: string,
    fromEdge: string,
    toEdge: string,
  ) => Promise<PriorityRequestView>
  onAuthorizePriorityRequest: (
    requestId: string,
    reviewedBy: string,
  ) => Promise<PriorityRequestView>
  onActivatePriorityRequest: (requestId: string) => Promise<PriorityRequestView>
  onCancelPriorityRequest: (requestId: string) => Promise<PriorityRequestView>
  onRunComparison: (demandLevel: DemandLevel) => Promise<FixedAdaptiveComparison>
  comparisonDemand: DemandLevel
}

function formatDuration(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const remaining = Math.round(seconds % 60)
  return minutes > 0
    ? `${minutes} min ${remaining} sec`
    : `${remaining} sec`
}

function routeLabel(index: number): string {
  return `Recommendation ${index + 1}`
}

function comparisonValue(value: number | null, unit: string): string {
  if (value === null) return 'Not available'
  const formatted =
    unit === 'vehicles' ? value.toFixed(0) : value.toFixed(unit === 'km/h' ? 1 : 2)
  return `${formatted} ${unit}`
}

function comparisonDifference(
  difference: number | null,
  percentage: number | null,
  unit: string,
): string {
  if (difference === null) return 'Not available'
  const sign = difference > 0 ? '+' : ''
  const formatted =
    unit === 'vehicles'
      ? difference.toFixed(0)
      : difference.toFixed(unit === 'km/h' ? 1 : 2)
  return `${sign}${formatted} ${unit}${
    percentage === null ? '' : ` · ${sign}${percentage.toFixed(1)}%`
  }`
}

function isRoadFeature(
  feature: PilotNetwork['features'][number],
): feature is Extract<PilotNetwork['features'][number], { properties: { kind: 'road' } }> {
  return feature.properties.kind === 'road'
}

export function TrafficIntelligencePanel({
  intelligence,
  network,
  routeAlternatives,
  isPilotActive,
  actionPending,
  actionError,
  comparisonDemand,
  onControlModeChange,
  onActivateIncident,
  onClearIncident,
  onRouteRequest,
  onCreatePriorityRequest,
  onAuthorizePriorityRequest,
  onActivatePriorityRequest,
  onCancelPriorityRequest,
  onRunComparison,
}: TrafficIntelligencePanelProps) {
  const [incidentEdgeId, setIncidentEdgeId] = useState('')
  const [fromEdge, setFromEdge] = useState('')
  const [toEdge, setToEdge] = useState('')
  const [routePending, setRoutePending] = useState(false)
  const [routeError, setRouteError] = useState<string | null>(null)
  const [priorityFromEdge, setPriorityFromEdge] = useState('')
  const [priorityToEdge, setPriorityToEdge] = useState('')
  const [reviewedBy, setReviewedBy] = useState('Demo operator')
  const [priorityPending, setPriorityPending] = useState(false)
  const [priorityError, setPriorityError] = useState<string | null>(null)
  const [comparison, setComparison] = useState<FixedAdaptiveComparison | null>(null)
  const [comparisonPending, setComparisonPending] = useState(false)
  const [comparisonError, setComparisonError] = useState<string | null>(null)

  const roads = useMemo(
    () =>
      (network?.features ?? [])
        .filter(isRoadFeature)
        .map((feature) => ({
          edgeId: feature.properties.edge_id,
          roadName: feature.properties.road_name,
          major: feature.properties.major,
        }))
        .sort(
          (left, right) =>
            Number(right.major) - Number(left.major) ||
            (left.roadName ?? left.edgeId).localeCompare(
              right.roadName ?? right.edgeId,
            ) ||
            left.edgeId.localeCompare(right.edgeId),
        ),
    [network],
  )

  const selectedIncidentEdgeId =
    incidentEdgeId ||
    intelligence?.congestion_segments[0]?.edge_id ||
    roads[0]?.edgeId ||
    ''
  const selectedFromEdge =
    fromEdge || intelligence?.congestion_segments[0]?.edge_id || roads[0]?.edgeId || ''
  const selectedToEdge = toEdge || roads[roads.length - 1]?.edgeId || ''
  const selectedPriorityFromEdge =
    priorityFromEdge || intelligence?.priority_route_options[0]?.from_edge ||
    roads[0]?.edgeId || ''
  const selectedPriorityToEdge =
    priorityToEdge || intelligence?.priority_route_options[0]?.to_edge ||
    roads[roads.length - 1]?.edgeId || ''

  const activeIncident = intelligence?.active_incidents.find(
    (incident) => incident.edge_id === selectedIncidentEdgeId,
  )
  const levelCounts = {
    moderate:
      intelligence?.congestion_segments.filter(
        (segment) => segment.level === 'moderate',
      ).length ?? 0,
    heavy:
      intelligence?.congestion_segments.filter(
        (segment) => segment.level === 'heavy',
      ).length ?? 0,
    severe:
      intelligence?.congestion_segments.filter(
        (segment) => segment.level === 'severe',
      ).length ?? 0,
  }
  const canOperate = isPilotActive && intelligence?.available === true
  const priorityRequests = intelligence?.priority_requests ?? []
  const openPriorityRequest = [...priorityRequests]
    .reverse()
    .find((request) =>
      ['pending', 'approved', 'active'].includes(request.workflow_status),
    )
  const currentPriorityRequest =
    openPriorityRequest ?? priorityRequests[priorityRequests.length - 1] ?? null

  const submitRoute = async () => {
    setRoutePending(true)
    setRouteError(null)
    try {
      await onRouteRequest(selectedFromEdge, selectedToEdge)
    } catch (error) {
      setRouteError(
        error instanceof Error ? error.message : 'Could not calculate a route.',
      )
    } finally {
      setRoutePending(false)
    }
  }

  const submitPriorityRequest = async () => {
    setPriorityPending(true)
    setPriorityError(null)
    try {
      await onCreatePriorityRequest(
        'ambulance-demo',
        selectedPriorityFromEdge,
        selectedPriorityToEdge,
      )
    } catch (error) {
      setPriorityError(
        error instanceof Error
          ? error.message
          : 'Could not submit the simulated ambulance request.',
      )
    } finally {
      setPriorityPending(false)
    }
  }

  const runComparison = async () => {
    setComparisonPending(true)
    setComparisonError(null)
    try {
      const result = await onRunComparison(comparisonDemand)
      setComparison(result)
    } catch (error) {
      setComparisonError(
        error instanceof Error
          ? error.message
          : 'Could not run the paired SUMO experiments.',
      )
    } finally {
      setComparisonPending(false)
    }
  }

  return (
    <section
      className="intelligence-panel"
      id="traffic-intelligence"
      aria-labelledby="traffic-intelligence-title"
    >
      <header className="intelligence-heading">
        <div>
          <span className="section-kicker">Simulation-only decision support</span>
          <h2 id="traffic-intelligence-title">Traffic intelligence</h2>
          <p>
            Explore live SUMO conditions and test bounded interventions on the
            Peshawar Morr pilot network.
          </p>
        </div>
        <span className={`intelligence-status ${canOperate ? 'is-available' : ''}`}>
          <i />
          {canOperate ? 'Pilot controls available' : 'Start the Islamabad pilot'}
        </span>
      </header>

      {intelligence?.unavailable_reason && (
        <div className="intelligence-notice">
          <AlertTriangle size={15} />
          <span>{intelligence.unavailable_reason}</span>
        </div>
      )}
      {actionError && (
        <div className="intelligence-notice intelligence-notice--error" role="alert">
          <AlertTriangle size={15} />
          <span>{actionError}</span>
        </div>
      )}

      <div className="intelligence-grid">
        <section className="intelligence-card" aria-labelledby="signal-policy-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon"><SlidersHorizontal size={16} /></span>
            <div>
              <h3 id="signal-policy-title">Signal timing</h3>
              <p>One topology-checked pilot signal</p>
            </div>
          </div>
          <div className="mode-selector" role="group" aria-label="Signal control mode">
            {(['fixed_time', 'adaptive'] as const).map((mode) => (
              <button
                className={intelligence?.control_mode === mode ? 'is-selected' : ''}
                disabled={!canOperate || actionPending}
                key={mode}
                onClick={() => void onControlModeChange(mode)}
                type="button"
              >
                {mode === 'fixed_time' ? 'Fixed-time' : 'Adaptive'}
              </button>
            ))}
          </div>
          <p className="intelligence-explanation">
            Adaptive mode measures queues on signal approaches and allocates
            10–50 seconds of green. The existing yellow and all-red phases are
            left unchanged.
          </p>
          {intelligence?.last_signal_decision && (
            <div className="decision-summary">
              <strong>
                Signal {intelligence.last_signal_decision.signal_id} · phase{' '}
                {intelligence.last_signal_decision.phase_index + 1}
              </strong>
              <span>{intelligence.last_signal_decision.reason}</span>
            </div>
          )}
          <p className="safety-caveat">
            SUMO timing assumptions only; this does not validate physical signal
            safety or control roadside equipment.
          </p>
        </section>

        <section className="intelligence-card" aria-labelledby="congestion-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon"><Gauge size={16} /></span>
            <div>
              <h3 id="congestion-title">Observed congestion</h3>
              <p>Classified from vehicles currently on each SUMO edge</p>
            </div>
          </div>
          <div className="congestion-counts">
            {(['moderate', 'heavy', 'severe'] as const).map((level) => (
              <div className={`congestion-count congestion-count--${level}`} key={level}>
                <strong>{levelCounts[level]}</strong>
                <span>{level}</span>
              </div>
            ))}
          </div>
          {intelligence?.congestion_segments.length ? (
            <ul className="congestion-list">
              {intelligence.congestion_segments.slice(0, 5).map((segment) => (
                <li key={segment.edge_id}>
                  <span className={`congestion-dot congestion-dot--${segment.level}`} />
                  <span className="congestion-road">
                    <strong>{segment.road_name ?? segment.edge_id}</strong>
                    <small>{segment.edge_id}</small>
                  </span>
                  <span className="congestion-speed">
                    {(segment.average_speed_mps * 3.6).toFixed(0)} km/h
                    <small>{segment.stopped_vehicle_count} stopped</small>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="intelligence-empty">
              Congestion appears when SUMO vehicles enter the pilot roads.
            </p>
          )}
          <p className="threshold-note">
            Thresholds use speed versus SUMO edge limit, density, waiting time,
            and stopped vehicles. Unoccupied roads are not classified.
          </p>
        </section>

        <section className="intelligence-card" aria-labelledby="incident-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon intelligence-icon--warning">
              <Construction size={16} />
            </span>
            <div>
              <h3 id="incident-title">Road obstruction test</h3>
              <p>A reversible SUMO lane-speed restriction</p>
            </div>
          </div>
          <label className="intelligence-label" htmlFor="incident-edge">
            Observed road segment
          </label>
          <select
            id="incident-edge"
            className="intelligence-select"
            value={selectedIncidentEdgeId}
            onChange={(event) => setIncidentEdgeId(event.target.value)}
            disabled={!roads.length || actionPending}
          >
            {roads.map((road) => (
              <option key={road.edgeId} value={road.edgeId}>
                {road.roadName ? `${road.roadName} · ` : ''}{road.edgeId}
              </option>
            ))}
          </select>
          {activeIncident ? (
            <button
              className="button button--secondary intelligence-action"
              disabled={!canOperate || actionPending}
              onClick={() => void onClearIncident(activeIncident.edge_id)}
              type="button"
            >
              Clear obstruction
            </button>
          ) : (
            <button
              className="button button--primary intelligence-action"
              disabled={!canOperate || !selectedIncidentEdgeId || actionPending}
              onClick={() => void onActivateIncident(selectedIncidentEdgeId)}
              type="button"
            >
              Apply obstruction
            </button>
          )}
          <p className="intelligence-explanation">
            Applies a 1 m/s maximum speed on every lane of the selected edge;
            clearing restores its original SUMO lane speeds.
          </p>
          {intelligence?.active_incidents.map((incident) => (
            <div className="active-incident" key={incident.incident.incident_id}>
              <span className="incident-marker" />
              <span>
                Active on <strong>{incident.edge_id}</strong> · simulated
                obstruction
              </span>
              <button
                type="button"
                onClick={() => {
                  setIncidentEdgeId(incident.edge_id)
                  void onClearIncident(incident.edge_id)
                }}
                disabled={actionPending}
              >
                Clear
              </button>
            </div>
          ))}
        </section>

        <section className="intelligence-card" aria-labelledby="routing-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon"><Route size={16} /></span>
            <div>
              <h3 id="routing-title">Route recommendations</h3>
              <p>Calculated from connected SUMO edges</p>
            </div>
          </div>
          <div className="route-selectors">
            <label>
              From edge
              <select
                className="intelligence-select"
                value={selectedFromEdge}
                onChange={(event) => setFromEdge(event.target.value)}
                disabled={!roads.length || routePending}
              >
                {roads.map((road) => (
                  <option key={road.edgeId} value={road.edgeId}>
                    {road.roadName ? `${road.roadName} · ` : ''}{road.edgeId}
                  </option>
                ))}
              </select>
            </label>
            <label>
              To edge
              <select
                className="intelligence-select"
                value={selectedToEdge}
                onChange={(event) => setToEdge(event.target.value)}
                disabled={!roads.length || routePending}
              >
                {roads.map((road) => (
                  <option key={road.edgeId} value={road.edgeId}>
                    {road.roadName ? `${road.roadName} · ` : ''}{road.edgeId}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <button
            className="button button--secondary intelligence-action"
            disabled={!canOperate || !selectedFromEdge || !selectedToEdge || routePending}
            onClick={() => void submitRoute()}
            type="button"
          >
            {routePending ? 'Calculating…' : 'Calculate alternatives'}
          </button>
          {routeError && (
            <p className="intelligence-inline-error" role="alert">{routeError}</p>
          )}
          {routeAlternatives?.routes.length ? (
            <ul className="route-result-list">
              {routeAlternatives.routes.map((route, index) => (
                <li key={route.route_id}>
                  <span className={`route-swatch route-swatch--${index}`} />
                  <span className="route-result-name">
                    <strong>{routeLabel(index)}</strong>
                    <small>
                      {route.edge_ids.length} connected road edges ·{' '}
                      {route.observed_edge_count} with live vehicle speeds
                    </small>
                  </span>
                  <span className="route-result-metrics">
                    {formatDuration(route.estimated_travel_time_s)}
                    <small>{(route.distance_m / 1000).toFixed(1)} km</small>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="intelligence-empty">
              Choose two connected edges to calculate a recommendation. No
              vehicle is rerouted by this result.
            </p>
          )}
          {routeAlternatives && (
            <p className="threshold-note">{routeAlternatives.methodology}</p>
          )}
        </section>
      </div>

      <div className="intelligence-grid intelligence-grid--phase-eight">
        <section className="intelligence-card" aria-labelledby="priority-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon"><ShieldCheck size={16} /></span>
            <div>
              <h3 id="priority-title">Ambulance priority · simulation only</h3>
              <p>One passenger-accessible route through the supported signal</p>
            </div>
          </div>
          <div className="route-selectors">
            <label>
              Origin edge
              <select
                className="intelligence-select"
                value={selectedPriorityFromEdge}
                onChange={(event) => setPriorityFromEdge(event.target.value)}
                disabled={!roads.length || priorityPending || Boolean(openPriorityRequest)}
              >
                {roads.map((road) => (
                  <option key={road.edgeId} value={road.edgeId}>
                    {road.roadName ? `${road.roadName} · ` : ''}{road.edgeId}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Destination edge
              <select
                className="intelligence-select"
                value={selectedPriorityToEdge}
                onChange={(event) => setPriorityToEdge(event.target.value)}
                disabled={!roads.length || priorityPending || Boolean(openPriorityRequest)}
              >
                {roads.map((road) => (
                  <option key={road.edgeId} value={road.edgeId}>
                    {road.roadName ? `${road.roadName} · ` : ''}{road.edgeId}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!openPriorityRequest && (
            <button
              className="button button--secondary intelligence-action"
              disabled={
                !canOperate ||
                priorityPending ||
                !selectedPriorityFromEdge ||
                !selectedPriorityToEdge
              }
              onClick={() => void submitPriorityRequest()}
              type="button"
            >
              {priorityPending ? 'Calculating protected route…' : 'Request ambulance priority'}
            </button>
          )}
          {priorityError && (
            <p className="intelligence-inline-error" role="alert">{priorityError}</p>
          )}
          <p className="safety-caveat">
            Demo approval metadata is not identity-verified authorization. The inserted
            vehicle keeps passenger access and only waits for an existing protected green.
          </p>
          {currentPriorityRequest && (
            <div className="priority-request">
              <div className="priority-request-heading">
                <strong>
                  {currentPriorityRequest.request.request_id} ·{' '}
                  {currentPriorityRequest.workflow_status}
                </strong>
                <span>{Math.round(currentPriorityRequest.route_progress * 100)}% route progress</span>
              </div>
              <p>{currentPriorityRequest.message}</p>
              <div className="priority-route-summary">
                <span>
                  {currentPriorityRequest.route_edge_ids.length} connected edges ·{' '}
                  {(currentPriorityRequest.route_distance_m / 1000).toFixed(2)} km
                </span>
                <span>
                  Signal {currentPriorityRequest.supported_signal_ids.join(', ')} ·{' '}
                  {currentPriorityRequest.signal_priority_state.replaceAll('_', ' ')}
                </span>
              </div>
              <div className="priority-progress" aria-label="Ambulance route progress">
                <span style={{ width: `${currentPriorityRequest.route_progress * 100}%` }} />
              </div>
              <small className="priority-route-status">
                {currentPriorityRequest.workflow_status === 'completed'
                  ? 'SUMO confirmed arrival.'
                  : currentPriorityRequest.route_status === 'in_simulation'
                    ? 'Route loaded into SUMO; completion is not yet confirmed.'
                    : 'Calculated route recommendation; not driven.'}
              </small>
              {currentPriorityRequest.workflow_status === 'pending' && (
                <label className="intelligence-label priority-reviewer">
                  Demo reviewer label
                  <input
                    className="intelligence-select"
                    value={reviewedBy}
                    onChange={(event) => setReviewedBy(event.target.value)}
                    disabled={priorityPending}
                  />
                </label>
              )}
              <div className="priority-actions">
                {currentPriorityRequest.workflow_status === 'pending' && (
                  <button
                    className="button button--primary"
                    disabled={priorityPending || !reviewedBy.trim()}
                    onClick={async () => {
                      setPriorityPending(true)
                      setPriorityError(null)
                      try {
                        await onAuthorizePriorityRequest(
                          currentPriorityRequest.request.request_id,
                          reviewedBy,
                        )
                      } catch (error) {
                        setPriorityError(
                          error instanceof Error ? error.message : 'Approval failed.',
                        )
                      } finally {
                        setPriorityPending(false)
                      }
                    }}
                    type="button"
                  >
                    Record demo approval
                  </button>
                )}
                {currentPriorityRequest.workflow_status === 'approved' && (
                  <button
                    className="button button--primary"
                    disabled={!canOperate || priorityPending}
                    onClick={async () => {
                      setPriorityPending(true)
                      setPriorityError(null)
                      try {
                        await onActivatePriorityRequest(
                          currentPriorityRequest.request.request_id,
                        )
                      } catch (error) {
                        setPriorityError(
                          error instanceof Error ? error.message : 'Activation failed.',
                        )
                      } finally {
                        setPriorityPending(false)
                      }
                    }}
                    type="button"
                  >
                    Insert simulated ambulance
                  </button>
                )}
                {['pending', 'approved', 'active'].includes(
                  currentPriorityRequest.workflow_status,
                ) && (
                  <button
                    className="button button--secondary"
                    disabled={priorityPending}
                    onClick={async () => {
                      setPriorityPending(true)
                      setPriorityError(null)
                      try {
                        await onCancelPriorityRequest(
                          currentPriorityRequest.request.request_id,
                        )
                      } catch (error) {
                        setPriorityError(
                          error instanceof Error ? error.message : 'Release failed.',
                        )
                      } finally {
                        setPriorityPending(false)
                      }
                    }}
                    type="button"
                  >
                    {currentPriorityRequest.workflow_status === 'active'
                      ? 'Cancel and release'
                      : 'Cancel request'}
                  </button>
                )}
              </div>
            </div>
          )}
          {priorityRequests.length === 0 && (
            <p className="intelligence-empty">
              Submit a request while the pilot is running. It cannot activate before
              explicit demo approval.
            </p>
          )}
        </section>

        <section className="intelligence-card comparison-card" aria-labelledby="comparison-title">
          <div className="intelligence-card-heading">
            <span className="intelligence-icon"><BarChart3 size={16} /></span>
            <div>
              <h3 id="comparison-title">Fixed-time vs adaptive</h3>
              <p>Paired SUMO experiments with shared demand conditions</p>
            </div>
          </div>
          <p className="intelligence-explanation">
            Stops are required before the comparison. Two actual simulation runs use
            the same network, generated demand, seed and 30-minute duration; only one
            enables adaptation at the single supported signal.
          </p>
          <button
            className="button button--secondary intelligence-action"
            disabled={isPilotActive || comparisonPending || actionPending}
            onClick={() => void runComparison()}
            type="button"
          >
            {comparisonPending
              ? 'Running two SUMO experiments…'
              : `Run ${comparisonDemand} demand comparison`}
          </button>
          {comparisonError && (
            <p className="intelligence-inline-error" role="alert">{comparisonError}</p>
          )}
          {comparison && (
            <div className="comparison-results">
              <div className="comparison-conditions">
                <strong>Run {comparison.run_id.slice(0, 8)}</strong>
                <span>
                  {comparison.conditions.demand_level} demand · seed{' '}
                  {comparison.conditions.simulation_seed} ·{' '}
                  {comparison.conditions.simulation_duration_seconds / 60} min ·{' '}
                  {comparison.conditions.scheduled_vehicles} scheduled
                </span>
                <span>
                  Fixed-time: {comparison.fixed_time.vehicle_completion_status}; adaptive:{' '}
                  {comparison.adaptive.vehicle_completion_status}
                </span>
              </div>
              <div className="comparison-table-wrap">
                <table className="comparison-table">
                  <thead>
                    <tr>
                      <th>Measured metric</th>
                      <th>Fixed-time</th>
                      <th>Adaptive</th>
                      <th>Adaptive − fixed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.metrics.map((metric) => (
                      <tr key={metric.metric}>
                        <th scope="row">{metric.label}</th>
                        <td>{comparisonValue(metric.fixed_time, metric.unit)}</td>
                        <td>{comparisonValue(metric.adaptive, metric.unit)}</td>
                        <td>
                          {comparisonDifference(
                            metric.absolute_difference,
                            metric.percent_difference,
                            metric.unit,
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="threshold-note">{comparison.methodology}</p>
            </div>
          )}
        </section>
      </div>
    </section>
  )
}
