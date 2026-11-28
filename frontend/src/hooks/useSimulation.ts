import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getInitialLiveSnapshot,
  getScenarios,
  getStatus,
  activateRoadIncident as activateRoadIncidentRequest,
  clearRoadIncident as clearRoadIncidentRequest,
  authorizePriorityRequest as authorizePriorityRequestRequest,
  activatePriorityRequest as activatePriorityRequestRequest,
  cancelPriorityRequest as cancelPriorityRequestRequest,
  createPriorityRequest as createPriorityRequestRequest,
  runFixedAdaptiveComparison as runFixedAdaptiveComparisonRequest,
  setSignalControlMode as setSignalControlModeRequest,
  startSimulation as startSimulationRequest,
  stopSimulation as stopSimulationRequest,
  createSimulationSocket,
  type DemandLevel,
  type FixedAdaptiveComparison,
  type PriorityRequestView,
  type SignalControlMode,
  type SimulationMetrics,
  type SimulationScenario,
  type SimulationStatus,
  type SimulationStreamMessage,
  type SimulationUpdate,
} from '../api/simulation'

type ServiceState = 'loading' | 'ready' | 'error'
type StreamState = 'idle' | 'connecting' | 'connected' | 'error'
type PendingAction = 'starting' | 'stopping' | null

export interface SimulationActivity {
  id: number
  kind: 'start' | 'stop' | 'departure' | 'arrival' | 'signal'
  label: string
  simulationTime: number | null
}

interface SimulationController {
  serviceState: ServiceState
  streamState: StreamState
  pendingAction: PendingAction
  intelligencePending: boolean
  scenarios: SimulationScenario[]
  status: SimulationStatus | null
  update: SimulationUpdate | null
  summaryMetrics: SimulationMetrics | null
  activity: SimulationActivity[]
  error: string | null
  start: (demandLevel: DemandLevel) => Promise<void>
  stop: () => Promise<void>
  setControlMode: (mode: SignalControlMode) => Promise<void>
  activateRoadIncident: (edgeId: string) => Promise<void>
  clearRoadIncident: (edgeId: string) => Promise<void>
  createPriorityRequest: (
    requesterId: string,
    fromEdge: string,
    toEdge: string,
  ) => Promise<PriorityRequestView>
  authorizePriorityRequest: (
    requestId: string,
    reviewedBy: string,
  ) => Promise<PriorityRequestView>
  activatePriorityRequest: (requestId: string) => Promise<PriorityRequestView>
  cancelPriorityRequest: (requestId: string) => Promise<PriorityRequestView>
  runComparison: (demandLevel: DemandLevel) => Promise<FixedAdaptiveComparison>
}

export function useSimulation(): SimulationController {
  const [serviceState, setServiceState] = useState<ServiceState>('loading')
  const [streamState, setStreamState] = useState<StreamState>('idle')
  const [pendingAction, setPendingAction] = useState<PendingAction>(null)
  const [intelligencePending, setIntelligencePending] = useState(false)
  const [scenarios, setScenarios] = useState<SimulationScenario[]>([])
  const [status, setStatus] = useState<SimulationStatus | null>(null)
  const [update, setUpdate] = useState<SimulationUpdate | null>(null)
  const [summaryMetrics, setSummaryMetrics] =
    useState<SimulationMetrics | null>(null)
  const [activity, setActivity] = useState<SimulationActivity[]>([])
  const [error, setError] = useState<string | null>(null)
  const socketRef = useRef<WebSocket | null>(null)
  const activityIdRef = useRef(0)
  const lastMetricsRef = useRef<{ departed: number; arrived: number } | null>(null)
  const lastSignalPhasesRef = useRef<Map<string, string> | null>(null)
  const simulationTimeRef = useRef<number | null>(null)

  const recordActivity = useCallback(
    (
      kind: SimulationActivity['kind'],
      label: string,
      simulationTime = simulationTimeRef.current,
    ) => {
      const event: SimulationActivity = {
        id: activityIdRef.current++,
        kind,
        label,
        simulationTime,
      }
      setActivity((current) => [event, ...current].slice(0, 20))
    },
    [],
  )

  const resetActivityTracking = useCallback((snapshot: SimulationUpdate | null) => {
    lastMetricsRef.current = snapshot
      ? {
          departed: snapshot.metrics.departed_vehicle_count,
          arrived: snapshot.metrics.arrived_vehicle_count,
        }
      : { departed: 0, arrived: 0 }
    lastSignalPhasesRef.current = snapshot
      ? new Map(
          snapshot.traffic_lights.map((signal) => [
            signal.traffic_light_id,
            `${signal.program_id}:${signal.phase_index}`,
          ]),
        )
      : null
    simulationTimeRef.current = snapshot?.simulation_time ?? 0
  }, [])

  const closeSocket = useCallback(() => {
    const socket = socketRef.current
    if (!socket) return
    socket.close(1000, 'Simulation control changed')
    socketRef.current = null
  }, [])

  const connectSocket = useCallback(() => {
    if (
      socketRef.current?.readyState === WebSocket.OPEN ||
      socketRef.current?.readyState === WebSocket.CONNECTING
    ) {
      return
    }

    setStreamState('connecting')
    try {
      const socket = createSimulationSocket()
      socketRef.current = socket
      socket.onopen = () => {
        if (socketRef.current !== socket) return
        setStreamState('connected')
        setError(null)
      }
      socket.onmessage = (event: MessageEvent<string>) => {
        if (socketRef.current !== socket) return
        let message: SimulationStreamMessage
        try {
          message = JSON.parse(event.data) as SimulationStreamMessage
        } catch {
          setError('The simulation stream returned invalid JSON.')
          setStreamState('error')
          return
        }

        if (message.type === 'error') {
          setError(message.detail)
          setStreamState('error')
          return
        }

        const previousMetrics = lastMetricsRef.current
        if (previousMetrics) {
          const departures =
            message.metrics.departed_vehicle_count - previousMetrics.departed
          const arrivals =
            message.metrics.arrived_vehicle_count - previousMetrics.arrived
          if (departures > 0) {
            recordActivity(
              'departure',
              `${departures} vehicle${departures === 1 ? '' : 's'} departed`,
              message.simulation_time,
            )
          }
          if (arrivals > 0) {
            recordActivity(
              'arrival',
              `${arrivals} vehicle${arrivals === 1 ? '' : 's'} arrived`,
              message.simulation_time,
            )
          }
        }

        const currentSignalPhases = new Map(
          message.traffic_lights.map((signal) => [
            signal.traffic_light_id,
            `${signal.program_id}:${signal.phase_index}`,
          ]),
        )
        const previousSignalPhases = lastSignalPhasesRef.current
        if (previousSignalPhases) {
          for (const signal of message.traffic_lights) {
            const phase = currentSignalPhases.get(signal.traffic_light_id)
            if (
              phase &&
              previousSignalPhases.has(signal.traffic_light_id) &&
              previousSignalPhases.get(signal.traffic_light_id) !== phase
            ) {
              recordActivity(
                'signal',
                `Signal ${signal.traffic_light_id} changed to phase ${signal.phase_index + 1}`,
                message.simulation_time,
              )
            }
          }
        }
        lastMetricsRef.current = {
          departed: message.metrics.departed_vehicle_count,
          arrived: message.metrics.arrived_vehicle_count,
        }
        lastSignalPhasesRef.current = currentSignalPhases
        simulationTimeRef.current = message.simulation_time
        setUpdate(message)
        setSummaryMetrics(message.metrics)
        setStatus((current) =>
          current
            ? {
                ...current,
                simulation_time: message.simulation_time,
                scenario: message.scenario,
                demand_level: message.demand_level,
              }
            : current,
        )
      }
      socket.onerror = () => {
        if (socketRef.current !== socket) return
        setError('Could not connect to the live simulation stream.')
        setStreamState('error')
      }
      socket.onclose = () => {
        if (socketRef.current !== socket) return
        socketRef.current = null
        setStreamState('error')
        setError((current) => current ?? 'The simulation stream disconnected.')
      }
    } catch (socketError) {
      setStreamState('error')
      setError(
        socketError instanceof Error
          ? socketError.message
          : 'Could not open the simulation stream.',
      )
    }
  }, [recordActivity])

  useEffect(() => {
    let active = true
    Promise.all([getScenarios(), getStatus()])
      .then(async ([scenarioResponse, currentStatus]) => {
        if (!active) return
        setScenarios(scenarioResponse.scenarios)
        setStatus(currentStatus)
        setServiceState('ready')

        if (currentStatus.running && currentStatus.scenario === 'islamabad_pilot') {
          try {
            const initialSnapshot = await getInitialLiveSnapshot(currentStatus)
            if (active) {
              resetActivityTracking(initialSnapshot)
              setUpdate(initialSnapshot)
              setSummaryMetrics(initialSnapshot.metrics)
            }
          } catch (snapshotError) {
            if (active) {
              setError(
                snapshotError instanceof Error
                  ? snapshotError.message
                  : 'Could not load the initial simulation snapshot.',
              )
            }
          }
          if (active) connectSocket()
        }
      })
      .catch((loadError: unknown) => {
        if (!active) return
        setServiceState('error')
        setError(
          loadError instanceof Error
            ? loadError.message
            : 'Could not connect to the AURA simulation API.',
        )
      })

    return () => {
      active = false
      closeSocket()
    }
  }, [closeSocket, connectSocket, resetActivityTracking])

  const start = useCallback(
    async (demandLevel: DemandLevel) => {
      setPendingAction('starting')
      setError(null)
      setUpdate(null)
      setSummaryMetrics(null)
      try {
        const started = await startSimulationRequest(demandLevel)
        resetActivityTracking(null)
        setActivity([])
        recordActivity(
          'start',
          `Started ${demandLevel} demand simulation`,
          started.simulation_time,
        )
        setStatus(started)
        connectSocket()
      } catch (startError) {
        setError(
          startError instanceof Error
            ? startError.message
            : 'Could not start the simulation.',
        )
      } finally {
        setPendingAction(null)
      }
    },
    [connectSocket, recordActivity, resetActivityTracking],
  )

  const stop = useCallback(async () => {
    setPendingAction('stopping')
    setError(null)
    closeSocket()
    try {
      const stopped = await stopSimulationRequest()
      recordActivity('stop', 'Simulation stopped')
      setStatus(stopped)
      setUpdate(null)
      setStreamState('idle')
    } catch (stopError) {
      setError(
        stopError instanceof Error
          ? stopError.message
          : 'Could not stop the simulation.',
      )
    } finally {
      setPendingAction(null)
    }
  }, [closeSocket, recordActivity])

  const setControlMode = useCallback(
    async (mode: SignalControlMode) => {
      setIntelligencePending(true)
      setError(null)
      try {
        const intelligence = await setSignalControlModeRequest(mode)
        setUpdate((current) =>
          current ? { ...current, intelligence } : current,
        )
      } catch (actionError) {
        setError(
          actionError instanceof Error
            ? actionError.message
            : 'Could not change the signal-control mode.',
        )
      } finally {
        setIntelligencePending(false)
      }
    },
    [],
  )

  const activateRoadIncident = useCallback(async (edgeId: string) => {
    setIntelligencePending(true)
    setError(null)
    try {
      const incident = await activateRoadIncidentRequest(edgeId)
      setUpdate((current) =>
        current
          ? {
              ...current,
              intelligence: {
                ...current.intelligence,
                active_incidents: [
                  ...current.intelligence.active_incidents,
                  incident,
                ],
              },
            }
          : current,
      )
    } catch (actionError) {
      setError(
        actionError instanceof Error
          ? actionError.message
          : 'Could not apply the road obstruction.',
      )
    } finally {
      setIntelligencePending(false)
    }
  }, [])

  const clearRoadIncident = useCallback(async (edgeId: string) => {
    setIntelligencePending(true)
    setError(null)
    try {
      await clearRoadIncidentRequest(edgeId)
      setUpdate((current) =>
        current
          ? {
              ...current,
              intelligence: {
                ...current.intelligence,
                active_incidents:
                  current.intelligence.active_incidents.filter(
                    (incident) => incident.edge_id !== edgeId,
                  ),
              },
            }
          : current,
      )
    } catch (actionError) {
      setError(
        actionError instanceof Error
          ? actionError.message
          : 'Could not clear the road obstruction.',
      )
    } finally {
      setIntelligencePending(false)
    }
  }, [])

  const applyPriorityAction = useCallback(
    async (
      action: () => Promise<PriorityRequestView>,
      fallbackMessage: string,
    ) => {
      setIntelligencePending(true)
      setError(null)
      try {
        const request = await action()
        setUpdate((current) =>
          current
            ? {
                ...current,
                intelligence: {
                  ...current.intelligence,
                  priority_requests: [
                    ...current.intelligence.priority_requests.filter(
                      (existing) =>
                        existing.request.request_id !==
                        request.request.request_id,
                    ),
                    request,
                  ],
                },
              }
            : current,
        )
        return request
      } catch (actionError) {
        setError(
          actionError instanceof Error
            ? actionError.message
            : fallbackMessage,
        )
        throw actionError
      } finally {
        setIntelligencePending(false)
      }
    },
    [],
  )

  const createPriorityRequest = useCallback(
    (requesterId: string, fromEdge: string, toEdge: string) =>
      applyPriorityAction(
        () =>
          createPriorityRequestRequest(requesterId, fromEdge, toEdge),
        'Could not submit the simulated ambulance request.',
      ),
    [applyPriorityAction],
  )

  const authorizePriorityRequest = useCallback(
    (requestId: string, reviewedBy: string) =>
      applyPriorityAction(
        () => authorizePriorityRequestRequest(requestId, reviewedBy),
        'Could not record approval for the simulated request.',
      ),
    [applyPriorityAction],
  )

  const activatePriorityRequest = useCallback(
    (requestId: string) =>
      applyPriorityAction(
        () => activatePriorityRequestRequest(requestId),
        'Could not activate simulated ambulance priority.',
      ),
    [applyPriorityAction],
  )

  const cancelPriorityRequest = useCallback(
    (requestId: string) =>
      applyPriorityAction(
        () => cancelPriorityRequestRequest(requestId),
        'Could not release simulated ambulance priority.',
      ),
    [applyPriorityAction],
  )

  const runComparison = useCallback(async (demandLevel: DemandLevel) => {
    setIntelligencePending(true)
    setError(null)
    try {
      return await runFixedAdaptiveComparisonRequest(demandLevel)
    } catch (comparisonError) {
      setError(
        comparisonError instanceof Error
          ? comparisonError.message
          : 'Could not run the fixed-time versus adaptive comparison.',
      )
      throw comparisonError
    } finally {
      setIntelligencePending(false)
    }
  }, [])

  return {
    serviceState,
    streamState,
    pendingAction,
    intelligencePending,
    scenarios,
    status,
    update,
    summaryMetrics,
    activity,
    error,
    start,
    stop,
    setControlMode,
    activateRoadIncident,
    clearRoadIncident,
    createPriorityRequest,
    authorizePriorityRequest,
    activatePriorityRequest,
    cancelPriorityRequest,
    runComparison,
  }
}
