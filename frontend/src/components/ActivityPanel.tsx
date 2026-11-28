import {
  ArrowDownRight,
  ArrowUpRight,
  CarFront,
  Check,
  Clock3,
  Play,
  Signal,
  Square,
} from 'lucide-react'
import type { SimulationMetrics } from '../api/simulation'
import type { SimulationActivity } from '../hooks/useSimulation'

interface ActivityPanelProps {
  events: SimulationActivity[]
  metrics: SimulationMetrics | null
  isRunning: boolean
}

function formatSimulationTime(seconds: number | null): string {
  if (seconds === null) return '—'
  const total = Math.floor(seconds)
  return `${Math.floor(total / 60)
    .toString()
    .padStart(2, '0')}:${(total % 60).toString().padStart(2, '0')}`
}

function ActivityIcon({ kind }: { kind: SimulationActivity['kind'] }) {
  switch (kind) {
    case 'start':
      return <Play size={14} />
    case 'stop':
      return <Square size={14} />
    case 'departure':
      return <ArrowUpRight size={14} />
    case 'arrival':
      return <ArrowDownRight size={14} />
    case 'signal':
      return <Signal size={14} />
  }
}

export function ActivityPanel({
  events,
  metrics,
  isRunning,
}: ActivityPanelProps) {
  const throughput =
    metrics && metrics.simulation_time > 0
      ? (metrics.arrived_vehicle_count / metrics.simulation_time) * 3600
      : null

  return (
    <div className="bottom-insights">
      <section className="activity-panel" aria-labelledby="activity-title">
        <div className="bottom-panel-heading">
          <div>
            <h2 id="activity-title">Simulation activity</h2>
            <p>Events from SUMO counters, signal phases, and control actions.</p>
          </div>
          <span className={`activity-run-state ${isRunning ? 'is-running' : ''}`}>
            <i />
            {isRunning ? 'In progress' : 'Stopped'}
          </span>
        </div>

        {events.length === 0 ? (
          <div className="activity-empty">
            <Clock3 size={15} />
            <span>
              Activity appears as vehicles depart or arrive, signals change phase,
              or a simulation starts and stops.
            </span>
          </div>
        ) : (
          <ol className="activity-list" aria-live="polite">
            {events.slice(0, 5).map((event) => (
              <li className={`activity-event activity-event--${event.kind}`} key={event.id}>
                <span className="activity-event-icon">
                  <ActivityIcon kind={event.kind} />
                </span>
                <span className="activity-event-label">{event.label}</span>
                <time className="activity-event-time">
                  {formatSimulationTime(event.simulationTime)}
                </time>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section
        className="performance-panel"
        id="analytics-summary"
        aria-labelledby="performance-title"
      >
        <div className="bottom-panel-heading">
          <div>
            <h2 id="performance-title">Run summary</h2>
            <p>{metrics ? 'Simulation metrics · not live observations' : 'Waiting for simulation telemetry'}</p>
          </div>
          <span className="performance-source">
            <CarFront size={14} /> SUMO
          </span>
        </div>
        {metrics ? (
          <div className="performance-metrics">
            <div>
              <span>Average speed</span>
              <strong>
                {metrics.average_speed_mps === null
                  ? '—'
                  : `${(metrics.average_speed_mps * 3.6).toFixed(1)} km/h`}
              </strong>
            </div>
            <div>
              <span>Average waiting</span>
              <strong>
                {metrics.average_waiting_time_s === null
                  ? '—'
                  : `${metrics.average_waiting_time_s.toFixed(1)} s`}
              </strong>
            </div>
            <div>
              <span>Throughput</span>
              <strong>
                {throughput === null
                  ? '—'
                  : `${throughput.toFixed(0)} veh/h`}
              </strong>
            </div>
          </div>
        ) : (
          <div className="performance-empty">
            Start a run to calculate speed, waiting time, and arrivals per simulated hour.
          </div>
        )}
        {metrics && (
          <p className="performance-footnote">
            <Check size={12} /> Throughput is arrived vehicles per simulated hour; no baseline comparison.
          </p>
        )}
      </section>
    </div>
  )
}
