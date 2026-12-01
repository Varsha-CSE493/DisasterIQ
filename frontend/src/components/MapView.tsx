import { useEffect, useMemo, useState } from 'react'
import { MapContainer, CircleMarker, Polygon, Polyline, Popup, TileLayer, Tooltip, useMap } from 'react-leaflet'
import type { Feature, MapLayers } from '../lib/types'
import 'leaflet/dist/leaflet.css'

const ROAD_COLOURS: Record<string, string> = {
  open: '#2F7D5B',
  damaged: '#B4791C',
  flooded: '#12948A',
  blocked: '#B0473C',
}
const CLASS_COLOURS: Record<string, string> = {
  person: '#B4791C',
  car: '#0E7C74',
  truck: '#0E7C74',
  bus: '#0E7C74',
  motorcycle: '#0E7C74',
  bicycle: '#0E7C74',
  boat: '#12948A',
}
const PRIORITY_COLOURS: Record<string, string> = {
  critical: '#B0473C',
  high: '#C9553F',
  medium: '#D79A2B',
  low: '#12948A',
  uncertain: '#6B7C8E',
  monitor: '#8A99A8',
}

const LAYER_LABELS: { key: string; label: string }[] = [
  { key: 'detections', label: 'Detections' },
  { key: 'risk_zones', label: 'Risk zones' },
  { key: 'damage', label: 'Damage' },
  { key: 'roads', label: 'Roads' },
  { key: 'facilities', label: 'Facilities' },
  { key: 'resources', label: 'Resources' },
  { key: 'buildings', label: 'Buildings' },
  { key: 'affected', label: 'Flood extent' },
  { key: 'deployments', label: 'Proposed routes' },
]

function FitBounds({ bbox }: { bbox: number[] }) {
  const map = useMap()
  useEffect(() => {
    if (bbox?.length === 4) {
      map.fitBounds(
        [
          [bbox[1], bbox[0]],
          [bbox[3], bbox[2]],
        ],
        { padding: [18, 18], maxZoom: 16 },
      )
    }
  }, [bbox, map])
  return null
}

function toLatLngs(ring: number[][]): [number, number][] {
  return ring.map(([lon, lat]) => [lat, lon] as [number, number])
}

export function MapView({
  layers,
  height = 460,
  compact = false,
  initialLayers,
}: {
  layers: MapLayers | null
  height?: number
  compact?: boolean
  initialLayers?: string[]
}) {
  const [visible, setVisible] = useState<Record<string, boolean>>(
    () =>
      initialLayers?.reduce<Record<string, boolean>>((acc, key) => ({ ...acc, [key]: true }), {}) ?? {
        detections: true,
        risk_zones: true,
        roads: true,
        facilities: true,
        affected: true,
        buildings: false,
        damage: false,
        resources: false,
        deployments: true,
      },
  )

  const centre = useMemo<[number, number]>(() => {
    const scenarioCentre = layers?.scenario.center
    return scenarioCentre ? [scenarioCentre[0], scenarioCentre[1]] : [9.5002, 76.4112]
  }, [layers])

  if (!layers) {
    return (
      <div className="flex items-center justify-center rounded-xl border border-line bg-canvas text-sm text-ink-400" style={{ height }}>
        Map layers are loading…
      </div>
    )
  }

  const { layers: l, counts } = layers

  return (
    <div className="relative overflow-hidden rounded-xl border border-line" style={{ height }}>
      <MapContainer center={centre} zoom={14} scrollWheelZoom className="h-full w-full" attributionControl>
        {/* Keyless basemap: OSM's own raster tiles. CARTO's basemaps now serve an
            "API key required" watermark without a key, so they are not used. */}
        <TileLayer
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          maxZoom={19}
        />
        <FitBounds bbox={layers.scenario.bbox} />

        {visible.affected &&
          l.affected.features.map((feature: Feature, index: number) => {
            const geometry = feature.geometry
            const isFlood = feature.properties.layer === 'flood_extent'
            if (geometry.type === 'Polygon') {
              return (
                <Polygon
                  key={`affected-${index}`}
                  positions={toLatLngs(geometry.coordinates[0])}
                  pathOptions={{
                    color: isFlood ? '#12948A' : '#0E7C74',
                    weight: 1,
                    fillOpacity: isFlood ? 0.28 : 0.08,
                    dashArray: isFlood ? undefined : '4 4',
                  }}
                >
                  <Tooltip sticky>{feature.properties.name ?? 'Affected area'}</Tooltip>
                </Polygon>
              )
            }
            return null
          })}

        {visible.buildings &&
          l.buildings.features.map((feature: Feature, index: number) =>
            feature.geometry.type === 'Polygon' ? (
              <Polygon
                key={`b-${index}`}
                positions={toLatLngs(feature.geometry.coordinates[0])}
                pathOptions={{ color: '#8A99A8', weight: 1, fillColor: '#D3CDC2', fillOpacity: 0.5 }}
              >
                <Tooltip>{feature.properties.name}</Tooltip>
              </Polygon>
            ) : null,
          )}

        {visible.roads &&
          l.roads.features.map((feature: Feature, index) => {
            if (feature.geometry.type !== 'LineString') return null
            const status = String(feature.properties.status)
            return (
              <Polyline
                key={`r-${index}`}
                positions={toLatLngs(feature.geometry.coordinates)}
                pathOptions={{ color: ROAD_COLOURS[status] ?? '#8A99A8', weight: status === 'open' ? 3 : 4, opacity: 0.85 }}
              >
                <Tooltip sticky>
                  <strong>{feature.properties.name}</strong>
                  <br />
                  {status}
                  {feature.properties.depth_cm ? ` · ${Math.round(feature.properties.depth_cm)} cm` : ''}
                </Tooltip>
              </Polyline>
            )
          })}

        {visible.deployments &&
          l.deployments.features.map((feature: Feature, index) =>
            feature.geometry.type === 'LineString' ? (
              <Polyline
                key={`dep-${index}`}
                positions={toLatLngs(feature.geometry.coordinates)}
                pathOptions={{ color: PRIORITY_COLOURS[String(feature.properties.priority)] ?? '#0E7C74', weight: 3, dashArray: '6 5' }}
              >
                <Tooltip sticky>
                  {feature.properties.team} → {feature.properties.destination} ({feature.properties.status})
                </Tooltip>
              </Polyline>
            ) : null,
          )}

        {visible.detections &&
          l.detections.features.map((feature: Feature, index) =>
            feature.geometry.type === 'Point' ? (
              <CircleMarker
                key={`d-${index}`}
                center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]}
                radius={feature.properties.class_name === 'person' ? 5 : 4.5}
                pathOptions={{
                  color: '#ffffff',
                  weight: 1.4,
                  fillColor: CLASS_COLOURS[String(feature.properties.class_name)] ?? '#4A5B6E',
                  fillOpacity: 0.95,
                }}
              >
                <Tooltip>
                  {feature.properties.class_name} · {(feature.properties.confidence * 100).toFixed(0)}%
                  <br />± {Number(feature.properties.uncertainty_m).toFixed(1)} m
                </Tooltip>
              </CircleMarker>
            ) : null,
          )}

        {visible.damage &&
          l.damage.features.map((feature: Feature, index) =>
            feature.geometry.type === 'Point' ? (
              <CircleMarker
                key={`dmg-${index}`}
                center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]}
                radius={6}
                pathOptions={{ color: '#ffffff', weight: 1.5, fillColor: '#B4791C', fillOpacity: 0.85 }}
              >
                <Tooltip>
                  {feature.properties.severity_class?.toString().replace(/_/g, ' ')} ·{' '}
                  {(Number(feature.properties.confidence) * 100).toFixed(0)}%
                </Tooltip>
              </CircleMarker>
            ) : null,
          )}

        {visible.risk_zones &&
          l.risk_zones.features.map((feature: Feature, index) =>
            feature.geometry.type === 'Point' ? (
              <CircleMarker
                key={`rz-${index}`}
                center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]}
                radius={13}
                pathOptions={{
                  color: PRIORITY_COLOURS[String(feature.properties.priority)] ?? '#0E7C74',
                  weight: 2,
                  fillOpacity: 0.16,
                }}
              >
                <Popup>
                  <div className="space-y-1 text-xs">
                    <p className="font-semibold text-ink-900">{feature.properties.label}</p>
                    <p>
                      Priority: <strong>{feature.properties.priority}</strong> · score {feature.properties.score}
                    </p>
                    <p>{feature.properties.explanation}</p>
                  </div>
                </Popup>
              </CircleMarker>
            ) : null,
          )}

        {visible.facilities &&
          l.facilities.features.map((feature: Feature, index) =>
            feature.geometry.type === 'Point' ? (
              <CircleMarker
                key={`fac-${index}`}
                center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]}
                radius={7}
                pathOptions={{
                  color: '#ffffff',
                  weight: 2,
                  fillColor: feature.properties.facility_type === 'hospital' ? '#B0473C' : '#2F7D5B',
                  fillOpacity: 0.9,
                }}
              >
                <Tooltip>
                  {feature.properties.name} ({feature.properties.facility_type})
                </Tooltip>
              </CircleMarker>
            ) : null,
          )}

        {visible.resources &&
          l.resources.features.map((feature: Feature, index) =>
            feature.geometry.type === 'Point' ? (
              <CircleMarker
                key={`res-${index}`}
                center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]}
                radius={6}
                pathOptions={{ color: '#0F1B2A', weight: 1.5, fillColor: '#F7F5F0', fillOpacity: 0.95 }}
              >
                <Tooltip>
                  {feature.properties.name} · {feature.properties.status}
                </Tooltip>
              </CircleMarker>
            ) : null,
          )}
      </MapContainer>

      {!compact && (
        <div className="pointer-events-auto absolute right-3 top-3 max-h-[calc(100%-24px)] w-[168px] overflow-y-auto rounded-xl border border-line bg-white/95 p-2.5 shadow-card backdrop-blur">
          <p className="label mb-1.5">Layers</p>
          <div className="space-y-1">
            {LAYER_LABELS.map((layer) => (
              <label key={layer.key} className="flex cursor-pointer items-center gap-2 rounded-lg px-1 py-1 text-[11px] text-ink-600 hover:bg-canvas">
                <input
                  type="checkbox"
                  checked={Boolean(visible[layer.key])}
                  onChange={(event) => setVisible((prev) => ({ ...prev, [layer.key]: event.target.checked }))}
                  className="h-3 w-3 accent-teal-600"
                />
                <span className="flex-1">{layer.label}</span>
                <span className="text-ink-300">{counts[layer.key] ?? 0}</span>
              </label>
            ))}
          </div>
          <p className="label mb-1 mt-2.5">Road status</p>
          <div className="space-y-0.5">
            {Object.entries(ROAD_COLOURS).map(([status, colour]) => (
              <div key={status} className="flex items-center gap-2 text-[10px] text-ink-500">
                <span className="h-0.5 w-4 rounded" style={{ background: colour }} />
                {status}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 rounded-lg border border-line bg-white/95 px-2.5 py-1.5 text-[10px] font-medium text-ink-500 shadow-sm">
        {layers.scenario.is_demo ? 'Simulated exercise AOI' : 'Operational AOI'} · scale varies with zoom
      </div>
    </div>
  )
}
