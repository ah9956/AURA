import {
  ArrowUpRight,
  CarFront,
  ChevronRight,
  CircleHelp,
  Clock3,
  TrafficCone,
} from 'lucide-react'
import type { ReactNode } from 'react'
import type {
  SimulationMetrics,
  TrafficLightTelemetry,
  VehicleTelemetry,
} from '../api/simulation'

interface LivePanelProps {
  metrics: SimulationMetrics | null
  vehicles: VehicleTelemetry[]
  trafficLights: TrafficLightTelemetry[]
  isLive: boolean
  streamState: 'idle' | 'connecting' | 'connected' | 'error'
  selectedVehicleId: string | null
  selectedSignalId: string | null
  onSelectVehicle: (vehicleId: string | null) => void
  onSelectSignal: (signalId: string | null) => void
}

function signalAspect(state: string): 'green' | 'yellow' | 'red' | 'unknown' {
  if (state.includes('G') || state.includes('g')) return 'green'
  if (state.includes('Y') || state.includes('y')) return 'yellow'
  if (state && [...state].every((aspect) => aspect === 'r' || aspect === 'R')) {
    return 'red'
  }
  return 'unknown'
}

function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  if (seconds < 60) return `${formatNumber(seconds, 1)} s`
  return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
}

function MetricTile({
  label,
  value,
  unit,
  icon,
  accent,
}: {
  label: string
  value: string
  unit?: string
  icon: ReactNode
  accent?: string
}) {
  return (
    <div className={`metric-tile ${accent ? `metric-tile--${accent}` : ''}`}>
      <div className="metric-tile-top">
        <span>{label}</span>
        <span className="metric-icon">{icon}</span>
      </div>
      <div className="metric-value">
        <strong>{value}</strong>
        {unit && <span>{unit}</span>}
      </div>
    </div>
  )
}

export function LivePanel({
  metrics,
  vehicles,
  trafficLights,
  isLive,
  streamState,
  selectedVehicleId,
  selectedSignalId,
  onSelectVehicle,
  onSelectSignal,
}: LivePanelProps) {
  const selectedVehicle = vehicles.find(
    (vehicle) => vehicle.vehicle_id === selectedVehicleId,
  )
  const selectedSignal = trafficLights.find(
    (signal) => signal.traffic_light_id === selectedSignalId,
  )
  const telemetryLabel = isLive
    ? 'Live'
    : streamState === 'error'
      ? 'Connection issue'
      : streamState === 'connecting'
        ? 'Connecting'
        : 'Waiting'

  return (
    <aside className="live-panel" id="live-insights" aria-label="Live telemetry">
      <div className="panel-heading live-panel-heading">
        <div>
          <span className="section-kicker">Live traffic intelligence</span>
          <h2>Network overview</h2>
        </div>
        <span
          className={`telemetry-live-mark ${isLive ? '' : 'telemetry-live-mark--idle'}`}
        >
          <i /> {telemetryLabel}
        </span>
      </div>

      {metrics ? (
        <>
          <div className="metric-grid">
            <MetricTile
              label="On network"
              value={formatNumber(metrics.running_vehicle_count)}
              unit="vehicles"
              icon={<CarFront size={15} />}
              accent="cyan"
            />
            <MetricTile
              label="Average speed"
              value={
                metrics.average_speed_mps === null
                  ? '—'
                  : formatNumber(metrics.average_speed_mps * 3.6, 1)
              }
              unit="km/h"
              icon={<ArrowUpRight size={15} />}
            />
            <MetricTile
              label="Departed"
              value={formatNumber(metrics.departed_vehicle_count)}
              icon={<ArrowUpRight size={15} />}
            />
            <MetricTile
              label="Arrived"
              value={formatNumber(metrics.arrived_vehicle_count)}
              icon={<CarFront size={15} />}
              accent="green"
            />
          </div>

          <div className="waiting-strip">
            <div className="waiting-strip-icon">
              <Clock3 size={15} />
            </div>
            <div>
              <span>Average waiting time</span>
              <small>Across active vehicles</small>
            </div>
            <strong>{formatDuration(metrics.average_waiting_time_s)}</strong>
          </div>
          <div className="queue-summary">
            <TrafficCone size={15} />
            <span>Vehicles queued at signal approaches</span>
            <strong>{formatNumber(metrics.signal_approach_queued_vehicles)}</strong>
          </div>
        </>
      ) : (
        <div className="telemetry-empty">
          <CircleHelp size={16} />
          <span>
            Start the pilot simulation to see vehicle counts, speed, waiting time, and arrivals.
          </span>
        </div>
      )}

      <section className="selection-section" aria-label="Selected map object">
        <div className="section-title-row">
          <span className="section-kicker">Selected object</span>
          {(selectedVehicle || selectedSignal) && (
            <button
              className="text-button"
              type="button"
              onClick={() => {
                onSelectVehicle(null)
                onSelectSignal(null)
              }}
            >
              Clear
            </button>
          )}
        </div>

        {selectedVehicle ? (
          <div className="object-detail">
            <div className="object-detail-heading">
              <span className="object-icon object-icon--vehicle">
                <CarFront size={16} />
              </span>
              <div>
                <strong>Vehicle {selectedVehicle.vehicle_id}</strong>
                <small>{selectedVehicle.vehicle_type}</small>
              </div>
            </div>
            <dl className="detail-grid">
              <div><dt>Speed</dt><dd>{formatNumber(selectedVehicle.speed_mps * 3.6)} km/h</dd></div>
              <div><dt>Heading</dt><dd>{formatNumber(selectedVehicle.heading_degrees)}°</dd></div>
              <div className="detail-grid-wide"><dt>Current edge</dt><dd>{selectedVehicle.road_id}</dd></div>
              <div className="detail-grid-wide"><dt>Position</dt><dd>{formatNumber(selectedVehicle.latitude, 5)}° N, {formatNumber(selectedVehicle.longitude, 5)}° E</dd></div>
            </dl>
          </div>
        ) : selectedSignal ? (
          <div className="object-detail">
            <div className="object-detail-heading">
              <span
                className={`object-icon signal-aspect--${signalAspect(selectedSignal.state)}`}
              >
                <TrafficCone size={16} />
              </span>
              <div>
                <strong>Signal {selectedSignal.traffic_light_id}</strong>
                <small>Program {selectedSignal.program_id}</small>
              </div>
              <span
                className={`signal-state-pill signal-state-pill--${signalAspect(selectedSignal.state)}`}
              >
                {signalAspect(selectedSignal.state)}
              </span>
            </div>
            <dl className="detail-grid">
              <div><dt>Phase</dt><dd>{selectedSignal.phase_index + 1}</dd></div>
              <div><dt>Remaining</dt><dd>{formatDuration(selectedSignal.phase_remaining_s)}</dd></div>
              <div className="detail-grid-wide"><dt>State string</dt><dd className="signal-state-string">{selectedSignal.state}</dd></div>
              <div className="detail-grid-wide">
                <dt>Controlled links</dt>
                <dd>
                  {selectedSignal.controlled_links.flat().map((link, index) => (
                    <span className="controlled-link" key={`${link[0]}-${link[1]}-${index}`}>
                      {link[0]} <ChevronRight size={11} /> {link[1]}
                    </span>
                  ))}
                </dd>
              </div>
            </dl>
          </div>
        ) : (
          <div className="selection-empty">
            <CircleHelp size={15} />
            <span>Select a vehicle or signal on the map for details.</span>
          </div>
        )}
      </section>

      <section className="signals-section" aria-label="Traffic signal list">
        <div className="section-title-row">
          <div className="section-title">
            <TrafficCone size={14} />
            <span className="section-kicker">Traffic signals</span>
          </div>
          <span className="signal-count">
            {trafficLights.length.toString().padStart(2, '0')}
          </span>
        </div>
        {trafficLights.length === 0 ? (
          <div className="signals-empty">
            <span className="empty-signal">—</span>
            <span>Signal states appear when the pilot simulation is running.</span>
          </div>
        ) : (
          <div className="signal-list">
            {trafficLights.map((signal) => {
              const aspect = signalAspect(signal.state)
              const selected = signal.traffic_light_id === selectedSignalId
              return (
                <button
                  type="button"
                  className={`signal-row ${selected ? 'signal-row--selected' : ''}`}
                  key={signal.traffic_light_id}
                  onClick={() => {
                    onSelectSignal(signal.traffic_light_id)
                    onSelectVehicle(null)
                  }}
                  aria-pressed={selected}
                >
                  <span className={`signal-lamp signal-lamp--${aspect}`} />
                  <span className="signal-row-id">{signal.traffic_light_id}</span>
                  <span className="signal-row-state">{signal.state}</span>
                  <span className="signal-row-time">
                    {formatDuration(signal.phase_remaining_s)}
                  </span>
                </button>
              )
            })}
          </div>
        )}
      </section>

      <div className="live-panel-footnote">
        <span className="legend-dot legend-dot--green" /> Green
        <span className="legend-dot legend-dot--yellow" /> Yellow
        <span className="legend-dot legend-dot--red" /> Red
        <span className="legend-dot legend-dot--unknown" /> Unknown
      </div>
    </aside>
  )
}
