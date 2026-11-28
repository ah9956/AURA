import {
  AlertCircle,
  CheckCircle2,
  CircleStop,
  MapPin,
  Play,
  Radio,
  Shield,
} from 'lucide-react'
import type {
  DemandLevel,
  SimulationScenario,
  SimulationStatus,
} from '../api/simulation'

interface ControlPanelProps {
  serviceState: 'loading' | 'ready' | 'error'
  streamState: 'idle' | 'connecting' | 'connected' | 'error'
  pendingAction: 'starting' | 'stopping' | null
  scenarios: SimulationScenario[]
  status: SimulationStatus | null
  selectedDemand: DemandLevel
  error: string | null
  onDemandChange: (level: DemandLevel) => void
  onStart: () => void
  onStop: () => void
}

const DEMAND_DESCRIPTIONS: Record<DemandLevel, string> = {
  low: 'Low demand uses the experiment’s lower synthetic vehicle-arrival profile.',
  medium: 'Medium demand uses the experiment’s medium synthetic vehicle-arrival profile.',
  high: 'High demand uses the experiment’s higher synthetic vehicle-arrival profile.',
}

function formatSimulationTime(seconds: number | null): string {
  if (seconds === null) return '00:00'
  const total = Math.floor(seconds)
  return `${Math.floor(total / 60)
    .toString()
    .padStart(2, '0')}:${(total % 60).toString().padStart(2, '0')}`
}

export function ControlPanel({
  serviceState,
  streamState,
  pendingAction,
  scenarios,
  status,
  selectedDemand,
  error,
  onDemandChange,
  onStart,
  onStop,
}: ControlPanelProps) {
  const pilotScenario = scenarios.find(
    (scenario) => scenario.scenario_id === 'islamabad_pilot',
  )
  const isRunning = Boolean(status?.running)
  const isPilotRunning =
    isRunning && status?.scenario === 'islamabad_pilot'
  const isPilotAvailable = Boolean(pilotScenario?.available)
  const streamLabel = {
    idle: 'Disconnected',
    connecting: 'Connecting',
    connected: 'Connected',
    error: 'Connection error',
  }[streamState]

  return (
    <aside className="control-panel" aria-label="Simulation controls">
      <header className="panel-heading">
        <div>
          <span className="section-kicker">Simulation controls</span>
          <h2>Run a scenario</h2>
        </div>
        <span className={`service-mark service-mark--${serviceState}`} aria-hidden="true" />
      </header>

      <section className="pilot-card" aria-label="Selected pilot area">
        <div className="pilot-card-title">
          <span className="pilot-pin"><MapPin size={16} /></span>
          <span className="pilot-label">Islamabad pilot A</span>
        </div>
        <h3>Peshawar Morr</h3>
        <p>Srinagar Highway – 9th Avenue corridor</p>
        <div className="pilot-bounds">
          <span>33.675–33.695° N</span>
          <span>73.036–73.058° E</span>
        </div>
      </section>

      <div className="demand-control">
        <label htmlFor="demand-level">Demand scenario</label>
        <select
          id="demand-level"
          value={selectedDemand}
          onChange={(event) => {
            const value = event.target.value
            if (value === 'low' || value === 'medium' || value === 'high') {
              onDemandChange(value)
            }
          }}
          disabled={serviceState !== 'ready' || isRunning || pendingAction !== null}
        >
          {(['low', 'medium', 'high'] as const).map((level) => (
            <option
              key={level}
              value={level}
              disabled={
                pilotScenario !== undefined &&
                !pilotScenario.demand_levels.includes(level)
              }
            >
              {level.charAt(0).toUpperCase() + level.slice(1)} demand
            </option>
          ))}
        </select>
        <p>{DEMAND_DESCRIPTIONS[selectedDemand]}</p>
      </div>

      <div className="simulation-actions">
        <button
          className="button button--primary"
          type="button"
          onClick={onStart}
          disabled={
            serviceState !== 'ready' ||
            !isPilotAvailable ||
            isRunning ||
            pendingAction !== null
          }
        >
          {pendingAction === 'starting' ? (
            <span className="loading-ring loading-ring--small" />
          ) : (
            <Play size={16} />
          )}
          {pendingAction === 'starting' ? 'Starting simulation…' : 'Start simulation'}
        </button>
        <button
          className="button button--secondary"
          type="button"
          onClick={onStop}
          disabled={!isRunning || pendingAction !== null}
        >
          {pendingAction === 'stopping' ? (
            <span className="loading-ring loading-ring--small" />
          ) : (
            <CircleStop size={16} />
          )}
          {pendingAction === 'stopping' ? 'Stopping…' : 'Stop simulation'}
        </button>
      </div>

      {serviceState === 'loading' && (
        <div className="control-notice">
          <span className="loading-ring loading-ring--small" />
          Connecting to the simulation service…
        </div>
      )}
      {serviceState === 'error' && (
        <div className="control-notice control-notice--error" role="alert">
          <AlertCircle size={16} />
          Backend is unreachable. Start FastAPI to control the simulation.
        </div>
      )}
      {!isPilotAvailable && serviceState === 'ready' && (
        <div className="control-notice control-notice--error" role="alert">
          <AlertCircle size={16} />
          Pilot scenario files are not available on the backend.
        </div>
      )}
      {isRunning && !isPilotRunning && (
        <div className="control-notice control-notice--warning">
          <AlertCircle size={16} />
          Another scenario is active. Stop it before starting the Islamabad pilot.
        </div>
      )}
      {error && (
        <div className="control-notice control-notice--error" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}

      <section className="run-status" aria-label="Simulation status">
        <div className="run-status-title">
          <span className="section-kicker">Run status</span>
          <span className={`status-pill ${isPilotRunning ? 'status-pill--running' : ''}`}>
            <i />
            {isPilotRunning ? 'Running' : isRunning ? 'Other scenario running' : 'Stopped'}
          </span>
        </div>
        <div className="status-detail-row">
          <span>Simulation time</span>
          <strong>{formatSimulationTime(status?.simulation_time ?? null)}</strong>
        </div>
        <div className="status-detail-row">
          <span className="stream-label"><Radio size={14} /> Live stream</span>
          <span className={`connection-state connection-state--${streamState}`}>
            <i /> {streamLabel}
          </span>
        </div>
        {isPilotRunning && streamState === 'connected' ? (
          <div className="running-context">
            <CheckCircle2 size={16} />
            <span>
              Live simulation — vehicle positions update from SUMO. Displayed traffic is simulated.
            </span>
          </div>
        ) : isPilotRunning ? (
          <div className="control-notice control-notice--warning">
            <AlertCircle size={16} />
            Simulation is running, but live telemetry is not connected.
          </div>
        ) : (
          <div className="stopped-context">
            <Shield size={15} />
            <span>
              Pilot coverage is limited to this generated road network, not citywide live traffic.
            </span>
          </div>
        )}
      </section>
    </aside>
  )
}
