import { useEffect, useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  BrainCircuit,
  Globe2,
  Radio,
} from 'lucide-react'
import {
  getPilotNetwork,
  getRouteAlternatives,
  type DemandLevel,
  type PilotNetwork,
  type RouteAlternatives,
} from './api/simulation'
import { ActivityPanel } from './components/ActivityPanel'
import { ControlPanel } from './components/ControlPanel'
import { LivePanel } from './components/LivePanel'
import { MapView } from './components/MapView'
import { TrafficIntelligencePanel } from './components/TrafficIntelligencePanel'
import { useSimulation } from './hooks/useSimulation'
import './App.css'

function App() {
  const simulation = useSimulation()
  const [network, setNetwork] = useState<PilotNetwork | null>(null)
  const [networkLoading, setNetworkLoading] = useState(true)
  const [networkError, setNetworkError] = useState<string | null>(null)
  const [selectedDemand, setSelectedDemand] = useState<DemandLevel>('low')
  const [selectedVehicleId, setSelectedVehicleId] = useState<string | null>(null)
  const [selectedSignalId, setSelectedSignalId] = useState<string | null>(null)
  const [routeAlternatives, setRouteAlternatives] =
    useState<RouteAlternatives | null>(null)
  const [activeSection, setActiveSection] = useState('operations')

  useEffect(() => {
    let active = true
    getPilotNetwork()
      .then((pilotNetwork) => {
        if (active) setNetwork(pilotNetwork)
      })
      .catch((error: unknown) => {
        if (active) {
          setNetworkError(
            error instanceof Error
              ? error.message
              : 'Could not load the Islamabad SUMO network.',
          )
        }
      })
      .finally(() => {
        if (active) setNetworkLoading(false)
      })

    return () => {
      active = false
    }
  }, [])

  const systemOnline = simulation.serviceState === 'ready'
  const isPilotActive =
    simulation.status?.running === true &&
    simulation.status.scenario === 'islamabad_pilot'
  const simulationLive =
    isPilotActive &&
    simulation.streamState === 'connected'
  const vehicles = simulation.update?.vehicles ?? []
  const trafficLights = simulation.update?.traffic_lights ?? []
  const metrics = simulation.update?.metrics ?? null
  const intelligence = simulation.update?.intelligence ?? null
  const activeDemand = isPilotActive
    ? simulation.status?.demand_level ?? null
    : null
  const displayedDemand = activeDemand ?? selectedDemand
  const activeSelectedVehicleId =
    selectedVehicleId &&
    vehicles.some(
      (vehicle) =>
        vehicle.vehicle_id === selectedVehicleId &&
        vehicle.longitude !== null &&
        vehicle.latitude !== null,
    )
      ? selectedVehicleId
      : null
  const unlocatedVehicleCount = vehicles.filter(
    (vehicle) => vehicle.longitude === null || vehicle.latitude === null,
  ).length

  return (
    <div className="aura-shell">
      <header className="topbar">
        <a className="brand-lockup" href="#command-control" aria-label="AURA command control">
          <span className="brand-symbol" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <span className="brand-wordmark">AURA</span>
          <span className="brand-divider" />
          <span className="brand-subtitle">AI Urban Response &amp; Adaptation</span>
        </a>

        <nav className="top-navigation" aria-label="Primary navigation">
          <a
            className={`top-navigation-link ${activeSection === 'operations' ? 'top-navigation-link--active' : ''}`}
            href="#command-control"
            onClick={() => setActiveSection('operations')}
          >
            <Activity size={14} /> Operations
          </a>
          <a
            className={`top-navigation-link ${activeSection === 'digital-twin' ? 'top-navigation-link--active' : ''}`}
            href="#map-view"
            onClick={() => setActiveSection('digital-twin')}
          >
            <Globe2 size={14} /> Digital Twin
          </a>
          <a
            className={`top-navigation-link ${activeSection === 'analytics' ? 'top-navigation-link--active' : ''}`}
            href="#analytics-summary"
            onClick={() => setActiveSection('analytics')}
          >
            <ArrowUpRight size={14} /> Analytics
          </a>
          <a
            className={`top-navigation-link ${activeSection === 'traffic-intelligence' ? 'top-navigation-link--active' : ''}`}
            href="#traffic-intelligence"
            onClick={() => setActiveSection('traffic-intelligence')}
          >
            <BrainCircuit size={14} /> Intelligence
          </a>
        </nav>

        <div className="topbar-right">
          <span className={`system-indicator ${systemOnline ? 'system-indicator--online' : ''}`}>
            <i />
            {systemOnline ? (simulationLive ? 'Simulation live' : 'System ready') : 'API offline'}
          </span>
        </div>
      </header>

      <main className="control-room" id="command-control">
        <div className="page-intro">
          <div className="page-intro-copy">
            <span className="intro-eyebrow">AI Urban Response &amp; Adaptation</span>
            <h1>Intelligent traffic operations for Islamabad</h1>
            <p>
              Monitor simulated traffic, understand congestion, and explore smarter urban traffic management.
            </p>
          </div>
          <div className="page-intro-right">
            <span className={`system-indicator ${systemOnline ? 'system-indicator--online' : ''}`}>
              <i />
              {systemOnline ? 'Backend connected' : 'Backend disconnected'}
            </span>
            <span className="intro-divider" />
            <span className="coordinate-label">WGS 84 coordinates</span>
          </div>
        </div>

        <div className="dashboard-grid">
          <div id="control-panel">
            <ControlPanel
              serviceState={simulation.serviceState}
              streamState={simulation.streamState}
              pendingAction={simulation.pendingAction}
              scenarios={simulation.scenarios}
              status={simulation.status}
              selectedDemand={displayedDemand}
              error={simulation.error}
              onDemandChange={setSelectedDemand}
              onStart={() => {
                setSelectedVehicleId(null)
                setSelectedSignalId(null)
                setRouteAlternatives(null)
                void simulation.start(displayedDemand)
              }}
              onStop={() => {
                setSelectedVehicleId(null)
                setSelectedSignalId(null)
                setSelectedDemand(displayedDemand)
                setRouteAlternatives(null)
                void simulation.stop()
              }}
            />
          </div>

          <section className="map-column" id="map-view">
            <div className="map-heading-row">
              <div>
                <span className="section-kicker">Digital twin</span>
                <h2>Islamabad traffic network</h2>
              </div>
              <div className="map-heading-meta">
                <span className="map-heading-chip">
                  <i /> SUMO pilot network
                </span>
                <span className="map-heading-chip map-heading-chip--muted">
                  Pilot boundary
                </span>
              </div>
            </div>

            <MapView
              network={network}
              networkLoading={networkLoading}
              networkError={networkError}
              vehicles={vehicles}
              trafficLights={trafficLights}
              selectedVehicleId={activeSelectedVehicleId}
              selectedSignalId={selectedSignalId}
              intelligence={intelligence}
              routeRecommendations={routeAlternatives?.routes ?? []}
              onSelectVehicle={setSelectedVehicleId}
              onSelectSignal={setSelectedSignalId}
            />

            <div className="map-footer">
              <span>
                <i className="footer-status-dot" />
                {network
                  ? `${network.metadata.road_edge_count.toLocaleString()} simulated road edges`
                  : 'Pilot network'}
              </span>
              <span>
                {network
                  ? `${network.metadata.named_major_road_count} named major roads`
                  : 'Road labels'}
              </span>
              {unlocatedVehicleCount > 0 && (
                <span className="map-footer-warning">
                  {unlocatedVehicleCount} vehicles without map coordinates
                </span>
              )}
              <span className="map-footer-spacer" />
              <span className="map-source">
                <Radio size={12} />
                {trafficLights.length > 0
                  ? 'Live data from SUMO / TraCI'
                  : 'SUMO / TraCI telemetry'}
              </span>
            </div>
          </section>

          <LivePanel
            metrics={metrics}
            vehicles={vehicles}
            trafficLights={trafficLights}
            isLive={simulationLive}
            streamState={simulation.streamState}
            selectedVehicleId={activeSelectedVehicleId}
            selectedSignalId={selectedSignalId}
            onSelectVehicle={setSelectedVehicleId}
            onSelectSignal={setSelectedSignalId}
          />
        </div>
        <ActivityPanel
          events={simulation.activity}
          metrics={simulation.summaryMetrics}
          isRunning={isPilotActive}
        />
        <TrafficIntelligencePanel
          intelligence={intelligence}
          network={network}
          routeAlternatives={routeAlternatives}
          isPilotActive={isPilotActive}
          actionPending={simulation.intelligencePending}
          actionError={simulation.error}
          onControlModeChange={simulation.setControlMode}
          onActivateIncident={simulation.activateRoadIncident}
          onClearIncident={simulation.clearRoadIncident}
          onCreatePriorityRequest={simulation.createPriorityRequest}
          onAuthorizePriorityRequest={simulation.authorizePriorityRequest}
          onActivatePriorityRequest={simulation.activatePriorityRequest}
          onCancelPriorityRequest={simulation.cancelPriorityRequest}
          onRunComparison={simulation.runComparison}
          comparisonDemand={displayedDemand}
          onRouteRequest={async (fromEdge, toEdge) => {
            const result = await getRouteAlternatives(fromEdge, toEdge)
            setRouteAlternatives(result)
            return result
          }}
        />
      </main>
      <footer className="app-footer">
        <span>AURA · AI Urban Response &amp; Adaptation</span>
        <span>Prototype · Not connected to roadside controllers</span>
        <span>Map context © OpenStreetMap · SUMO simulation network</span>
      </footer>
    </div>
  )
}

export default App
