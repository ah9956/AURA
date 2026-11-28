import { useEffect, useMemo, useRef, useState } from 'react'
import * as Cesium from 'cesium'
import {
  AlertTriangle,
  Crosshair,
  Layers3,
  MapPinned,
} from 'lucide-react'
import type {
  CongestionLevel,
  PilotNetwork,
  RoadFeature,
  RouteRecommendation,
  TrafficIntelligence,
  TrafficLightTelemetry,
  VehicleTelemetry,
  Wgs84Position,
} from '../api/simulation'

function isRoadFeature(
  feature: PilotNetwork['features'][number],
): feature is RoadFeature {
  return feature.properties.kind === 'road'
}

function isBoundaryFeature(
  feature: PilotNetwork['features'][number],
): feature is Extract<PilotNetwork['features'][number], { properties: { kind: 'pilot_boundary' } }> {
  return feature.properties.kind === 'pilot_boundary'
}

function roadNamePriority(name: string): number {
  if (name === 'Agha Shahi (9th) Avenue') return 0
  if (name === 'سرینگر ہائی وے') return 1
  return 2
}

function displayRoadName(name: string): string {
  return name === 'سرینگر ہائی وے'
    ? `Srinagar Highway · ${name}`
    : name
}

interface MapViewProps {
  network: PilotNetwork | null
  networkLoading: boolean
  networkError: string | null
  vehicles: VehicleTelemetry[]
  trafficLights: TrafficLightTelemetry[]
  selectedVehicleId: string | null
  selectedSignalId: string | null
  intelligence: TrafficIntelligence | null
  routeRecommendations: RouteRecommendation[]
  onSelectVehicle: (vehicleId: string | null) => void
  onSelectSignal: (signalId: string | null) => void
}

type SignalAspect = 'green' | 'yellow' | 'red' | 'unknown'

const signalAspect = (state: string): SignalAspect => {
  if (state.includes('G') || state.includes('g')) {
    return 'green'
  }
  if (state.includes('Y') || state.includes('y')) {
    return 'yellow'
  }
  if (state && [...state].every((aspect) => aspect === 'r' || aspect === 'R')) {
    return 'red'
  }
  return 'unknown'
}

const pilotStateColor = (state: string): Cesium.Color => {
  const aspect = signalAspect(state)
  if (aspect === 'green') return Cesium.Color.fromCssColorString('#26966f')
  if (aspect === 'yellow') return Cesium.Color.fromCssColorString('#d28d17')
  if (aspect === 'red') return Cesium.Color.fromCssColorString('#d94b4b')
  return Cesium.Color.fromCssColorString('#81909a')
}

const vehicleHeadingEnd = (
  longitude: number,
  latitude: number,
  headingDegrees: number,
): Cesium.Cartesian3 => {
  const radius = 6_378_137
  const distance = 30
  const bearing = Cesium.Math.toRadians(headingDegrees)
  const lat1 = Cesium.Math.toRadians(latitude)
  const lon1 = Cesium.Math.toRadians(longitude)
  const angularDistance = distance / radius
  const lat2 = Math.asin(
    Math.sin(lat1) * Math.cos(angularDistance) +
      Math.cos(lat1) * Math.sin(angularDistance) * Math.cos(bearing),
  )
  const lon2 =
    lon1 +
    Math.atan2(
      Math.sin(bearing) * Math.sin(angularDistance) * Math.cos(lat1),
      Math.cos(angularDistance) - Math.sin(lat1) * Math.sin(lat2),
    )
  return Cesium.Cartesian3.fromRadians(lon2, lat2, 1)
}

function styleRoadEntities(
  source: Cesium.GeoJsonDataSource,
  congestionByEdge: Map<string, CongestionLevel>,
  incidentEdges: Set<string>,
): void {
  const colors: Record<CongestionLevel, string> = {
    free_flow: '#26966f',
    moderate: '#d28d17',
    heavy: '#df7628',
    severe: '#d94b4b',
  }
  for (const entity of source.entities.values) {
    if (!entity.polyline) continue
    const properties = entity.properties
    const edgeId = properties?.edge_id?.getValue(
      Cesium.JulianDate.now(),
    ) as string | undefined
    if (!edgeId) continue
    const roadName = properties?.road_name?.getValue(
      Cesium.JulianDate.now(),
    ) as string | undefined
    const isMajor = Boolean(
      properties?.major?.getValue(Cesium.JulianDate.now()),
    )
    const level = congestionByEdge.get(edgeId)
    const color = incidentEdges.has(edgeId)
      ? '#d94b4b'
      : level
        ? colors[level]
        : roadName && isMajor
          ? '#147d83'
          : '#8da1a7'
    entity.polyline.material = new Cesium.ColorMaterialProperty(
      Cesium.Color.fromCssColorString(color).withAlpha(
        level || incidentEdges.has(edgeId) ? 0.96 : isMajor ? 0.96 : 0.58,
      ),
    )
    entity.polyline.width = new Cesium.ConstantProperty(
      incidentEdges.has(edgeId)
        ? 5
        : level
          ? 3.8
          : roadName && isMajor
            ? 3.2
            : 1.35,
    )
  }
}

interface NetworkFallbackProps {
  network: PilotNetwork
  vehicles: VehicleTelemetry[]
  trafficLights: TrafficLightTelemetry[]
  selectedVehicleId: string | null
  selectedSignalId: string | null
  intelligence: TrafficIntelligence | null
  routeRecommendations: RouteRecommendation[]
  onSelectVehicle: (vehicleId: string | null) => void
  onSelectSignal: (signalId: string | null) => void
}

function NetworkFallback({
  network,
  vehicles,
  trafficLights,
  selectedVehicleId,
  selectedSignalId,
  intelligence,
  routeRecommendations,
  onSelectVehicle,
  onSelectSignal,
}: NetworkFallbackProps) {
  const projection = useMemo(() => {
    const roads = network.features.filter(isRoadFeature)
    const boundary = network.features.find(isBoundaryFeature)
    const coordinates = roads.flatMap((road) => road.geometry.coordinates)
    if (boundary) coordinates.push(...boundary.geometry.coordinates.flat())

    const west = Math.min(...coordinates.map(([longitude]) => longitude))
    const south = Math.min(...coordinates.map(([, latitude]) => latitude))
    const east = Math.max(...coordinates.map(([longitude]) => longitude))
    const north = Math.max(...coordinates.map(([, latitude]) => latitude))
    const longitudeScale = Math.cos(((south + north) / 2) * (Math.PI / 180))
    const mapWidth = (east - west) * longitudeScale
    const mapHeight = north - south
    const scale = Math.min(920 / mapWidth, 720 / mapHeight)
    const contentWidth = mapWidth * scale
    const contentHeight = mapHeight * scale
    const offsetX = (1000 - contentWidth) / 2
    const offsetY = (800 - contentHeight) / 2
    const project = ([longitude, latitude]: Wgs84Position): [number, number] => [
      offsetX + (longitude - west) * longitudeScale * scale,
      offsetY + (north - latitude) * scale,
    ]

    const roadLabels = new Map<string, { feature: RoadFeature; score: number }>()
    for (const road of roads) {
      if (!road.properties.major || !road.properties.road_name) continue
      const previous = roadLabels.get(road.properties.road_name)
      const score = road.geometry.coordinates.length
      if (!previous || score > previous.score) {
        roadLabels.set(road.properties.road_name, { feature: road, score })
      }
    }

    return {
      roads,
      boundary,
      project,
      labels: [...roadLabels.entries()]
        .sort(
          ([left], [right]) =>
            roadNamePriority(left) - roadNamePriority(right) ||
            left.localeCompare(right),
        )
        .slice(0, 7)
        .map(([name, value]) => ({
          name: displayRoadName(name),
          position: value.feature.geometry.coordinates[
            Math.floor(value.feature.geometry.coordinates.length / 2)
          ],
        })),
    }
  }, [network])

  const boundaryCoordinates = projection.boundary?.geometry.coordinates[0] ?? []
  const congestionByEdge = new Map(
    (intelligence?.congestion_segments ?? []).map((segment) => [
      segment.edge_id,
      segment.level,
    ]),
  )
  const incidentEdges = new Set(
    (intelligence?.active_incidents ?? []).map((incident) => incident.edge_id),
  )
  const routeEdges = new Set(
    routeRecommendations.flatMap((route) => route.edge_ids),
  )
  const priorityRequests = (intelligence?.priority_requests ?? []).filter(
    (request) => request.workflow_status === 'active',
  )
  const priorityRouteEdges = new Set(
    priorityRequests.flatMap((request) => request.route_edge_ids),
  )

  return (
    <div className="network-fallback" aria-label="Pilot road network vector map">
      <svg
        className="network-fallback-svg"
        viewBox="0 0 1000 800"
        role="img"
        aria-label="Actual SUMO pilot roads plotted from WGS84 network geometry"
      >
        <defs>
          <pattern id="map-grid" width="50" height="50" patternUnits="userSpaceOnUse">
            <path
              d="M 50 0 L 0 0 0 50"
              fill="none"
              stroke="#68828a"
              strokeOpacity=".09"
              strokeWidth="1"
            />
          </pattern>
        </defs>
        <rect width="1000" height="800" fill="#edf2f1" />
        <rect width="1000" height="800" fill="url(#map-grid)" />
        {projection.roads.map((road) => (
          <polyline
            key={road.properties.edge_id}
            className={[
              'fallback-road',
              road.properties.major && road.properties.road_name
                ? 'fallback-road--major'
                : '',
              congestionByEdge.has(road.properties.edge_id)
                ? `fallback-road--${congestionByEdge.get(road.properties.edge_id)}`
                : '',
              incidentEdges.has(road.properties.edge_id)
                ? 'fallback-road--incident'
                : '',
              routeEdges.has(road.properties.edge_id)
                ? 'fallback-road--route'
                : '',
              priorityRouteEdges.has(road.properties.edge_id)
                ? 'fallback-road--priority'
                : '',
            ]
              .filter(Boolean)
              .join(' ')}
            data-edge-id={road.properties.edge_id}
            points={road.geometry.coordinates
              .map((coordinate) => projection.project(coordinate).join(','))
              .join(' ')}
          />
        ))}
        {boundaryCoordinates.length > 0 && (
          <polygon
            className="fallback-boundary"
            points={boundaryCoordinates
              .map((coordinate) => projection.project(coordinate).join(','))
              .join(' ')}
          />
        )}
        {projection.labels.map(({ name, position }) => {
          const [x, y] = projection.project(position)
          return (
            <text className="fallback-road-label" key={name} x={x} y={y}>
              {name}
            </text>
          )
        })}
        {trafficLights.map((signal) => {
          if (signal.longitude === null || signal.latitude === null) return null
          const [x, y] = projection.project([signal.longitude, signal.latitude])
          const aspect = signalAspect(signal.state)
          return (
            <g
              className={`fallback-signal fallback-signal--${aspect} ${
                selectedSignalId === signal.traffic_light_id ? 'is-selected' : ''
              }`}
              key={signal.traffic_light_id}
              role="button"
              tabIndex={0}
              aria-label={`Select signal ${signal.traffic_light_id}`}
              onClick={() => {
                onSelectSignal(signal.traffic_light_id)
                onSelectVehicle(null)
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  onSelectSignal(signal.traffic_light_id)
                  onSelectVehicle(null)
                }
              }}
            >
              <circle cx={x} cy={y} r="11" />
              <circle className="fallback-marker-core" cx={x} cy={y} r="4" />
            </g>
          )
        })}
        {vehicles.map((vehicle) => {
          if (vehicle.longitude === null || vehicle.latitude === null) return null
          const [x, y] = projection.project([vehicle.longitude, vehicle.latitude])
          const heading = (vehicle.heading_degrees * Math.PI) / 180
          const endX = x + Math.sin(heading) * 17
          const endY = y - Math.cos(heading) * 17
          return (
            <g
              className={`fallback-vehicle ${
                selectedVehicleId === vehicle.vehicle_id ? 'is-selected' : ''
              } ${
                vehicle.vehicle_id.startsWith('aura-ambulance-')
                  ? 'fallback-vehicle--ambulance'
                  : ''
              }`}
              key={vehicle.vehicle_id}
              role="button"
              tabIndex={0}
              aria-label={`Select vehicle ${vehicle.vehicle_id}`}
              onClick={() => {
                onSelectVehicle(vehicle.vehicle_id)
                onSelectSignal(null)
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  onSelectVehicle(vehicle.vehicle_id)
                  onSelectSignal(null)
                }
              }}
            >
              <line x1={x} y1={y} x2={endX} y2={endY} />
              <circle cx={x} cy={y} r="5" />
            </g>
          )
        })}
      </svg>
    </div>
  )
}

export function MapView({
  network,
  networkLoading,
  networkError,
  vehicles,
  trafficLights,
  selectedVehicleId,
  selectedSignalId,
  intelligence,
  routeRecommendations,
  onSelectVehicle,
  onSelectSignal,
}: MapViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const viewerRef = useRef<Cesium.Viewer | null>(null)
  const networkSourceRef = useRef<Cesium.GeoJsonDataSource | null>(null)
  const vehicleEntitiesRef = useRef(new Map<string, Cesium.Entity>())
  const headingEntitiesRef = useRef(new Map<string, Cesium.Entity>())
  const signalEntitiesRef = useRef(new Map<string, Cesium.Entity>())
  const [mapError, setMapError] = useState<string | null>(null)
  const [viewerReady, setViewerReady] = useState(false)
  const [networkSourceReady, setNetworkSourceReady] = useState(false)
  const roadFeatures = useMemo(
    () =>
      new Map(
        (network?.features.filter(isRoadFeature) ?? []).map((feature) => [
          feature.properties.edge_id,
          feature,
        ]),
      ),
    [network],
  )
  const hasActivePriorityRequest = (intelligence?.priority_requests ?? []).some(
    (request) => request.workflow_status === 'active',
  )

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    let cancelled = false
    let viewer: Cesium.Viewer | null = null
    let clickHandler: Cesium.ScreenSpaceEventHandler | null = null
    const vehicleEntities = vehicleEntitiesRef.current
    const headingEntities = headingEntitiesRef.current
    const signalEntities = signalEntitiesRef.current

    const initializeViewer = () => {
      if (cancelled) return
      try {
        viewer = new Cesium.Viewer(container, {
          animation: false,
          baseLayer: false,
          baseLayerPicker: false,
          geocoder: false,
          homeButton: false,
          infoBox: false,
          navigationHelpButton: false,
          scene3DOnly: true,
          sceneModePicker: false,
          selectionIndicator: false,
          timeline: false,
          terrainProvider: new Cesium.EllipsoidTerrainProvider(),
          requestRenderMode: true,
          maximumRenderTimeChange: Number.POSITIVE_INFINITY,
        })
        viewer.imageryLayers.addImageryProvider(
          new Cesium.UrlTemplateImageryProvider({
            url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
            credit: new Cesium.Credit('© OpenStreetMap contributors'),
            maximumLevel: 19,
          }),
        )
        viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString('#edf2f1')
        viewer.scene.globe.enableLighting = true
        viewer.scene.screenSpaceCameraController.minimumZoomDistance = 70
        viewer.scene.screenSpaceCameraController.maximumZoomDistance = 50_000
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(73.047, 33.685, 6_500),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-55),
            roll: 0,
          },
          duration: 0,
        })

        clickHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas)
        clickHandler.setInputAction(
          (movement: Cesium.ScreenSpaceEventHandler.PositionedEvent) => {
            const picked = viewer?.scene.pick(movement.position)
            const entity =
              picked?.id instanceof Cesium.Entity ? picked.id : undefined
            const id = entity?.id
            if (typeof id !== 'string') return
            if (id.startsWith('vehicle:')) {
              onSelectVehicle(id.slice('vehicle:'.length))
              onSelectSignal(null)
            } else if (id.startsWith('signal:')) {
              onSelectSignal(id.slice('signal:'.length))
              onSelectVehicle(null)
            } else {
              onSelectVehicle(null)
              onSelectSignal(null)
            }
          },
          Cesium.ScreenSpaceEventType.LEFT_CLICK,
        )
        viewerRef.current = viewer
        setViewerReady(true)
      } catch (error) {
        setMapError(
          error instanceof Error ? error.message : 'Could not initialize the 3D map.',
        )
      }
    }

    const frame = requestAnimationFrame(initializeViewer)
    return () => {
      cancelled = true
      cancelAnimationFrame(frame)
      if (clickHandler && !clickHandler.isDestroyed()) {
        clickHandler.destroy()
      }
      if (viewer) {
        if (networkSourceRef.current) {
          viewer.dataSources.remove(networkSourceRef.current, true)
          networkSourceRef.current = null
        }
        vehicleEntities.clear()
        headingEntities.clear()
        signalEntities.clear()
        viewer.destroy()
      }
      viewerRef.current = null
    }
  }, [onSelectSignal, onSelectVehicle])

  useEffect(() => {
    const viewer = viewerRef.current
    if (!viewer || !viewerReady || !network) return

    let active = true
    let source: Cesium.GeoJsonDataSource | null = null
    Cesium.GeoJsonDataSource.load(network, { clampToGround: true })
      .then(async (loadedSource) => {
        if (!active) {
          return
        }
        source = loadedSource
        await viewer.dataSources.add(loadedSource)
        networkSourceRef.current = loadedSource
        setNetworkSourceReady(true)

        const roadLabels = new Map<string, { feature: RoadFeature; score: number }>()
        for (const feature of network.features) {
          if (
            !isRoadFeature(feature) ||
            !feature.properties.major ||
            !feature.properties.road_name
          ) {
            continue
          }
          const score = feature.geometry.coordinates.length
          const previous = roadLabels.get(feature.properties.road_name)
          if (!previous || score > previous.score) {
            roadLabels.set(feature.properties.road_name, { feature, score })
          }
        }

        for (const entity of loadedSource.entities.values) {
          const properties = entity.properties
          const kind = properties?.kind?.getValue(Cesium.JulianDate.now())
          if (kind === 'pilot_boundary' && entity.polygon) {
            entity.polygon.material = new Cesium.ColorMaterialProperty(
              Cesium.Color.fromCssColorString('#147d83').withAlpha(0.035),
            )
            entity.polygon.outline = new Cesium.ConstantProperty(true)
            entity.polygon.outlineColor = new Cesium.ConstantProperty(
              Cesium.Color.fromCssColorString('#147d83').withAlpha(0.86),
            )
            entity.polygon.outlineWidth = new Cesium.ConstantProperty(2)
            continue
          }
          if (!entity.polyline) continue
          const roadName = properties?.road_name?.getValue(
            Cesium.JulianDate.now(),
          ) as string | undefined
          const isMajor = Boolean(
            properties?.major?.getValue(Cesium.JulianDate.now()),
          )
          entity.polyline.material = new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString(
              roadName && isMajor ? '#147d83' : '#8da1a7',
            ).withAlpha(roadName && isMajor ? 0.96 : 0.58),
          )
          entity.polyline.width = new Cesium.ConstantProperty(
            roadName && isMajor ? 3.2 : 1.35,
          )
          entity.polyline.clampToGround = new Cesium.ConstantProperty(true)
        }

        const prioritizedRoadLabels = [...roadLabels.entries()]
          .sort(
            ([left], [right]) =>
              roadNamePriority(left) - roadNamePriority(right) ||
              left.localeCompare(right),
          )
          .slice(0, 10)
        for (const [roadName, item] of prioritizedRoadLabels) {
          const coordinates = item.feature.geometry.coordinates
          const position = coordinates[Math.floor(coordinates.length / 2)]
          viewer.entities.add({
            id: `road-label:${roadName}`,
            position: Cesium.Cartesian3.fromDegrees(position[0], position[1], 5),
            label: {
              text: displayRoadName(roadName),
              font: '600 12px Inter, sans-serif',
              fillColor: Cesium.Color.fromCssColorString('#173a47'),
              outlineColor: Cesium.Color.fromCssColorString('#ffffff'),
              outlineWidth: 3,
              style: Cesium.LabelStyle.FILL_AND_OUTLINE,
              showBackground: true,
              backgroundColor: Cesium.Color.fromCssColorString(
                '#ffffff',
              ).withAlpha(0.88),
              backgroundPadding: new Cesium.Cartesian2(7, 4),
              pixelOffset: new Cesium.Cartesian2(0, -12),
              distanceDisplayCondition: new Cesium.DistanceDisplayCondition(
                0,
                11_000,
              ),
              disableDepthTestDistance: 12_000,
            },
          })
        }

        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(73.047, 33.685, 6_500),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-55),
            roll: 0,
          },
          duration: 1.1,
        })
        viewer.scene.requestRender()
      })
      .catch((error: unknown) => {
        if (active) {
          setMapError(
            error instanceof Error
              ? error.message
              : 'Could not load the pilot road network.',
          )
        }
      })

    return () => {
      active = false
      if (source && networkSourceRef.current === source) {
        viewer.dataSources.remove(source, true)
        networkSourceRef.current = null
        setNetworkSourceReady(false)
      }
      for (const entity of viewer.entities.values) {
        if (entity.id.startsWith('road-label:')) viewer.entities.remove(entity)
      }
    }
  }, [network, viewerReady])

  useEffect(() => {
    const viewer = viewerRef.current
    const source = networkSourceRef.current
    if (!viewer || !source || !networkSourceReady) return

    const congestionByEdge = new Map(
      (intelligence?.congestion_segments ?? []).map((segment) => [
        segment.edge_id,
        segment.level,
      ]),
    )
    const incidentEdges = new Set(
      (intelligence?.active_incidents ?? []).map((incident) => incident.edge_id),
    )
    styleRoadEntities(source, congestionByEdge, incidentEdges)

    for (const entity of [...viewer.entities.values]) {
      if (typeof entity.id === 'string' && entity.id.startsWith('route:')) {
        viewer.entities.remove(entity)
      }
    }
    const routeColors = ['#2874b8', '#b8790e', '#147d83']
    routeRecommendations.forEach((route, routeIndex) => {
      const positions = route.edge_ids.flatMap((edgeId) =>
        (roadFeatures.get(edgeId)?.geometry.coordinates ?? []).map(
          ([longitude, latitude]) =>
            Cesium.Cartesian3.fromDegrees(longitude, latitude, 6),
        ),
      )
      if (positions.length < 2) return
      viewer.entities.add({
        id: `route:${route.route_id}`,
        polyline: {
          positions,
          width: 5,
          material: Cesium.Color.fromCssColorString(
            routeColors[routeIndex % routeColors.length],
          ),
          clampToGround: true,
        },
      })
    })
    const activePriorityRequests = (
      intelligence?.priority_requests ?? []
    ).filter((request) => request.workflow_status === 'active')
    activePriorityRequests.forEach((request) => {
      const positions = request.route_edge_ids.flatMap((edgeId) =>
        (roadFeatures.get(edgeId)?.geometry.coordinates ?? []).map(
          ([longitude, latitude]) =>
            Cesium.Cartesian3.fromDegrees(longitude, latitude, 7),
        ),
      )
      if (positions.length < 2) return
      viewer.entities.add({
        id: `route:priority:${request.request.request_id}`,
        polyline: {
          positions,
          width: 7,
          material: new Cesium.PolylineDashMaterialProperty({
            color: Cesium.Color.fromCssColorString('#c54b45'),
            dashLength: 12,
          }),
          clampToGround: true,
        },
      })
    })
    viewer.scene.requestRender()
  }, [
    intelligence,
    networkSourceReady,
    roadFeatures,
    routeRecommendations,
  ])

  useEffect(() => {
    const viewer = viewerRef.current
    if (!viewer) return

    const visibleVehicleIds = new Set<string>()
    for (const vehicle of vehicles) {
      if (vehicle.longitude === null || vehicle.latitude === null) continue
      visibleVehicleIds.add(vehicle.vehicle_id)
      const entityId = `vehicle:${vehicle.vehicle_id}`
      const position = Cesium.Cartesian3.fromDegrees(
        vehicle.longitude,
        vehicle.latitude,
        3,
      )
      const selected = vehicle.vehicle_id === selectedVehicleId
      const isAmbulance = vehicle.vehicle_id.startsWith('aura-ambulance-')
      const vehicleColor = isAmbulance ? '#c54b45' : '#147d83'
      let entity = vehicleEntitiesRef.current.get(vehicle.vehicle_id)
      if (!entity) {
        entity = viewer.entities.add({
          id: entityId,
          position,
          point: {
            pixelSize: selected ? 11 : 8,
            color: Cesium.Color.fromCssColorString(
              selected ? '#2874b8' : vehicleColor,
            ),
            outlineColor: Cesium.Color.fromCssColorString('#ffffff'),
            outlineWidth: 2,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: 2_000,
          },
          properties: new Cesium.PropertyBag({
            kind: 'vehicle',
            vehicleId: vehicle.vehicle_id,
          }),
        })
        vehicleEntitiesRef.current.set(vehicle.vehicle_id, entity)
      } else {
        entity.position = new Cesium.ConstantPositionProperty(position)
        if (entity.point) {
          entity.point.pixelSize = new Cesium.ConstantProperty(selected ? 11 : 8)
          entity.point.color = new Cesium.ConstantProperty(
            Cesium.Color.fromCssColorString(
              selected ? '#2874b8' : vehicleColor,
            ),
          )
        }
      }

      const headingId = `vehicle-heading:${vehicle.vehicle_id}`
      const headingPosition = vehicleHeadingEnd(
        vehicle.longitude,
        vehicle.latitude,
        vehicle.heading_degrees,
      )
      let heading = headingEntitiesRef.current.get(vehicle.vehicle_id)
      if (!heading) {
        heading = viewer.entities.add({
          id: headingId,
          polyline: {
            positions: [position, headingPosition],
            width: 3,
            material: Cesium.Color.fromCssColorString(vehicleColor).withAlpha(
              selected ? 0.95 : 0.7,
            ),
            clampToGround: true,
          },
          properties: new Cesium.PropertyBag({
            kind: 'vehicle_heading',
            vehicleId: vehicle.vehicle_id,
          }),
        })
        headingEntitiesRef.current.set(vehicle.vehicle_id, heading)
      } else {
        if (heading.polyline) {
          heading.polyline.positions = new Cesium.ConstantProperty([
            position,
            headingPosition,
          ])
          heading.polyline.material = new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString(vehicleColor).withAlpha(
              selected ? 0.95 : 0.7,
            ),
          )
        }
      }
    }

    for (const [vehicleId, entity] of vehicleEntitiesRef.current) {
      if (visibleVehicleIds.has(vehicleId)) continue
      viewer.entities.remove(entity)
      vehicleEntitiesRef.current.delete(vehicleId)
      const heading = headingEntitiesRef.current.get(vehicleId)
      if (heading) viewer.entities.remove(heading)
      headingEntitiesRef.current.delete(vehicleId)
    }

    const visibleSignalIds = new Set<string>()
    for (const signal of trafficLights) {
      if (signal.longitude === null || signal.latitude === null) continue
      visibleSignalIds.add(signal.traffic_light_id)
      const selected = signal.traffic_light_id === selectedSignalId
      const color = pilotStateColor(signal.state)
      const entityId = `signal:${signal.traffic_light_id}`
      const position = Cesium.Cartesian3.fromDegrees(
        signal.longitude,
        signal.latitude,
        4,
      )
      let entity = signalEntitiesRef.current.get(signal.traffic_light_id)
      if (!entity) {
        entity = viewer.entities.add({
          id: entityId,
          position,
          point: {
            pixelSize: selected ? 15 : 12,
            color,
            outlineColor: Cesium.Color.fromCssColorString('#ffffff'),
            outlineWidth: 3,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: 5_000,
          },
          label: {
            text: signal.traffic_light_id,
            font: '600 10px Inter, sans-serif',
            fillColor: Cesium.Color.fromCssColorString('#173a47'),
            outlineColor: Cesium.Color.fromCssColorString('#ffffff'),
            outlineWidth: 3,
            style: Cesium.LabelStyle.FILL_AND_OUTLINE,
            pixelOffset: new Cesium.Cartesian2(0, -17),
            distanceDisplayCondition: new Cesium.DistanceDisplayCondition(
              0,
              8_000,
            ),
            disableDepthTestDistance: 5_000,
          },
          properties: new Cesium.PropertyBag({
            kind: 'signal',
            signalId: signal.traffic_light_id,
          }),
        })
        signalEntitiesRef.current.set(signal.traffic_light_id, entity)
      } else {
        entity.position = new Cesium.ConstantPositionProperty(position)
        if (entity.point) {
          entity.point.pixelSize = new Cesium.ConstantProperty(selected ? 15 : 12)
          entity.point.color = new Cesium.ConstantProperty(color)
        }
      }
    }

    for (const [signalId, entity] of signalEntitiesRef.current) {
      if (visibleSignalIds.has(signalId)) continue
      viewer.entities.remove(entity)
      signalEntitiesRef.current.delete(signalId)
    }

    viewer.scene.requestRender()
  }, [
    selectedSignalId,
    selectedVehicleId,
    trafficLights,
    vehicles,
  ])

  const recenter = () => {
    const viewer = viewerRef.current
    if (!viewer) return
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(73.047, 33.685, 6_500),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-55),
        roll: 0,
      },
      duration: 0.8,
    })
  }

  const namedMajorRoads = network
    ? [
        ...new Set(
          network.features
            .filter(
              (feature): feature is RoadFeature =>
                isRoadFeature(feature) &&
                feature.properties.major &&
                Boolean(feature.properties.road_name),
            )
            .map((feature) => feature.properties.road_name)
            .filter((name): name is string => name !== null),
        ),
      ]
        .sort(
          (left, right) =>
            roadNamePriority(left) - roadNamePriority(right) ||
            left.localeCompare(right),
        )
        .slice(0, 5)
        .map(displayRoadName)
    : []

  return (
    <section className="map-panel" aria-label="Islamabad digital twin map">
      <div
        className={`map-canvas ${mapError ? 'map-canvas--hidden' : ''}`}
        ref={containerRef}
      />
      {mapError && network && (
        <NetworkFallback
          network={network}
          vehicles={vehicles}
          trafficLights={trafficLights}
          selectedVehicleId={selectedVehicleId}
          selectedSignalId={selectedSignalId}
          intelligence={intelligence}
          routeRecommendations={routeRecommendations}
          onSelectVehicle={onSelectVehicle}
          onSelectSignal={onSelectSignal}
        />
      )}
      <div className="map-topline">
        <div className="map-location">
          <span className="map-location-icon">
            <MapPinned size={15} />
          </span>
          <span>
            <strong>Islamabad</strong>
            <small>Peshawar Morr · pilot area</small>
          </span>
        </div>
        {viewerReady && (
          <button
            className="map-icon-button"
            type="button"
            aria-label="Recenter map on pilot area"
            onClick={recenter}
          >
            <Crosshair size={16} />
          </button>
        )}
      </div>

      {networkLoading && (
        <div className="map-message">
          <span className="loading-ring" />
          <span>Loading verified SUMO road geometry…</span>
        </div>
      )}
      {mapError && network && (
        <div className="map-mode-badge" title={mapError}>
          2D map · 3D view unavailable
        </div>
      )}
      {!network && (networkError || mapError) && (
        <div className="map-error">
          <AlertTriangle size={16} />
          <span>{mapError ?? networkError}</span>
        </div>
      )}

      <div className="map-toolbar">
        <span className="map-layer-label">
          <Layers3 size={13} /> SUMO geometry and telemetry
        </span>
        <span className="map-coordinate">WGS 84 · UTM 43N</span>
      </div>

      <div className="map-legend">
        <span><i className="legend-road" /> SUMO roads</span>
        <span><i className="legend-major" /> Named major road</span>
        <span><i className="legend-boundary" /> Pilot boundary</span>
        <span><i className="legend-vehicle" /> Simulated vehicle</span>
        <span><i className="legend-signal" /> Traffic signal</span>
        <span><i className="legend-congestion" /> Congestion</span>
        <span><i className="legend-incident" /> Simulated obstruction</span>
        <span><i className="legend-route" /> Recommended route</span>
        {hasActivePriorityRequest && (
          <span><i className="legend-priority-route" /> Active simulated ambulance</span>
        )}
      </div>

      {namedMajorRoads.length > 0 && (
        <div className="map-road-tags" aria-label="Named major roads in pilot">
          {namedMajorRoads.map((name) => (
            <span key={name}>{name}</span>
          ))}
        </div>
      )}

      {network?.metadata.warnings.map((warning) => (
        <div className="map-warning" key={warning}>
          <AlertTriangle size={13} /> {warning}
        </div>
      ))}
    </section>
  )
}
