import { useCallback, useEffect, useMemo, useState } from 'react'
import { Compass, Filter, Hospital, MapPin, Route as RouteIcon, ShieldCheck, Users } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { MapLayers, SpatialAnalysis } from '../lib/types'
import { MapView } from '../components/MapView'
import { Card, CardHeader, Empty, ErrorNotice, Loading, Notice, PriorityBadge, Stat } from '../components/ui'

const CLASSES = ['person', 'car', 'truck', 'bus', 'boat']

export function GeospatialPage() {
  const { scenario } = useApp()
  const [layers, setLayers] = useState<MapLayers | null>(null)
  const [analysis, setAnalysis] = useState<SpatialAnalysis | null>(null)
  const [selectedClasses, setSelectedClasses] = useState<string[]>([])
  const [minConfidence, setMinConfidence] = useState(0)
  const [source, setSource] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [route, setRoute] = useState<{ found: boolean; distance_km: number | null; eta_min: number | null; warnings: string[]; routing_note: string; path: number[][] } | null>(null)
  const [from, setFrom] = useState({ lat: '', lon: '' })
  const [to, setTo] = useState({ lat: '', lon: '' })

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [map, spatial] = await Promise.all([
        api.map(scenario.id, {
          classes: selectedClasses.join(','),
          min_confidence: minConfidence,
          source: source || undefined,
        }),
        api.spatial(scenario.id),
      ])
      setLayers(map)
      setAnalysis(spatial)
      if (spatial.clusters[0] && !to.lat) {
        setTo({ lat: spatial.clusters[0].lat.toFixed(6), lon: spatial.clusters[0].lon.toFixed(6) })
        setFrom({ lat: scenario.center_lat.toFixed(6), lon: scenario.center_lon.toFixed(6) })
      }
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load GIS layers')
    } finally {
      setLoading(false)
    }
  }, [scenario, selectedClasses, minConfidence, source, to.lat])

  useEffect(() => {
    load()
    // filters intentionally re-run the layer query
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario, selectedClasses, minConfidence, source])

  const computeRoute = async () => {
    if (!scenario) return
    try {
      const result = await api.route({
        scenario_id: scenario.id,
        from_lat: Number(from.lat),
        from_lon: Number(from.lon),
        to_lat: Number(to.lat),
        to_lon: Number(to.lon),
      })
      setRoute(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Route computation failed')
    }
  }

  const toggleClass = (cls: string) => {
    setSelectedClasses((prev) => (prev.includes(cls) ? prev.filter((c) => c !== cls) : [...prev, cls]))
  }

  const coverage = useMemo(() => {
    if (!layers) return null
    return layers.counts
  }, [layers])

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading && !layers) return <Loading label="Loading geospatial layers" />
  if (error && !layers) return <ErrorNotice message={error} onRetry={load} />

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Geospatial intelligence</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Detections, flood extent, road accessibility, facilities and proposed routes on one map. “Nearby” is never
            treated as “reachable”: routing excludes flooded and blocked segments.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Filter className="h-3.5 w-3.5 text-ink-400" />
          {CLASSES.map((cls) => (
            <button
              key={cls}
              type="button"
              onClick={() => toggleClass(cls)}
              className={`chip ${
                selectedClasses.length === 0 || selectedClasses.includes(cls)
                  ? 'border-teal-600/30 bg-teal-100 text-teal-600'
                  : 'border-line bg-white text-ink-400'
              }`}
              aria-pressed={selectedClasses.includes(cls)}
            >
              {cls}
            </button>
          ))}
        </div>
      </div>

      {error && <ErrorNotice message={error} onRetry={load} />}

      <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
        <Card className="p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-1">
            <p className="label">Disaster impact map</p>
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1.5 text-[11px] text-ink-500">
                min conf
                <input
                  type="range"
                  min={0}
                  max={0.9}
                  step={0.05}
                  value={minConfidence}
                  onChange={(event) => setMinConfidence(Number(event.target.value))}
                  className="w-24 accent-teal-600"
                />
                <span className="font-mono">{minConfidence.toFixed(2)}</span>
              </label>
              <select value={source} onChange={(event) => setSource(event.target.value)} className="input w-[150px] py-1 text-[11px]" aria-label="Filter by detection source">
                <option value="">All sources</option>
                <option value="model_inference">Model inference</option>
                <option value="reference_annotation">Reference labels</option>
              </select>
            </div>
          </div>
          <MapView layers={layers} height={540} />
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Layer inventory" subtitle="Features currently displayed" icon={<MapPin className="h-4 w-4" />} />
            <div className="card-pad grid grid-cols-2 gap-3">
              {coverage &&
                Object.entries(coverage).map(([key, value]) => (
                  <div key={key} className="flex items-center justify-between rounded-lg border border-line bg-canvas px-2.5 py-1.5">
                    <span className="text-[11px] capitalize text-ink-500">{key.replace(/_/g, ' ')}</span>
                    <span className="text-xs font-semibold text-ink-900">{value}</span>
                  </div>
                ))}
            </div>
          </Card>

          <Card>
            <CardHeader title="Spatial analysis" subtitle="Accessibility, facilities and exposure" icon={<Compass className="h-4 w-4" />} />
            <div className="card-pad space-y-3">
              {analysis ? (
                <>
                  <div className="grid grid-cols-2 gap-3">
                    <Stat label="Detected area" value={`${analysis.detection_area_km2} km²`} note="300 m grid cells" />
                    <Stat label="Clusters" value={analysis.clusters.length} />
                    <Stat label="Hospitals" value={analysis.facilities.hospitals} note="operational + limited" tone="danger" />
                    <Stat
                      label="Shelter headroom"
                      value={analysis.facilities.shelter_headroom}
                      note={`${analysis.facilities.shelter_occupancy}/${analysis.facilities.shelter_capacity} occupied`}
                      tone="emerald"
                    />
                  </div>
                  <div className="rounded-xl border border-line bg-canvas px-3 py-2">
                    <p className="label mb-1">Road network</p>
                    <div className="flex flex-wrap gap-2 text-[11px]">
                      <span className="text-emerald-600">{analysis.roads.open} open</span>
                      <span className="text-teal-600">{analysis.roads.flooded} flooded</span>
                      <span className="text-danger-600">{analysis.roads.blocked} blocked</span>
                      <span className="text-amber-600">{analysis.roads.damaged} damaged</span>
                    </div>
                  </div>
                  <p className="text-[10px] leading-relaxed text-ink-400">{analysis.method_note}</p>
                </>
              ) : (
                <Empty title="No analysis available" />
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="Route calculator" subtitle="Passable-network route with ETA" icon={<RouteIcon className="h-4 w-4" />} />
            <div className="card-pad space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <label className="text-[11px] text-ink-500">
                  From lat
                  <input className="input mt-1 py-1.5 text-xs" value={from.lat} onChange={(event) => setFrom({ ...from, lat: event.target.value })} />
                </label>
                <label className="text-[11px] text-ink-500">
                  From lon
                  <input className="input mt-1 py-1.5 text-xs" value={from.lon} onChange={(event) => setFrom({ ...from, lon: event.target.value })} />
                </label>
                <label className="text-[11px] text-ink-500">
                  To lat
                  <input className="input mt-1 py-1.5 text-xs" value={to.lat} onChange={(event) => setTo({ ...to, lat: event.target.value })} />
                </label>
                <label className="text-[11px] text-ink-500">
                  To lon
                  <input className="input mt-1 py-1.5 text-xs" value={to.lon} onChange={(event) => setTo({ ...to, lon: event.target.value })} />
                </label>
              </div>
              <button type="button" onClick={computeRoute} className="btn-ghost w-full btn-sm">
                Compute route
              </button>
              {route && (
                <div className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px]">
                  {route.found ? (
                    <>
                      <p className="font-medium text-ink-900">
                        {route.distance_km} km · ~{route.eta_min} min
                      </p>
                      <p className="text-ink-400">{route.path.length} network vertices</p>
                    </>
                  ) : (
                    <p className="text-danger-600">No passable route found.</p>
                  )}
                  {route.warnings.map((warning, index) => (
                    <p key={index} className="mt-1 text-amber-600">
                      {warning}
                    </p>
                  ))}
                  <p className="mt-1 text-ink-400">{route.routing_note}</p>
                </div>
              )}
            </div>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader
          title="Cluster-level intelligence"
          subtitle="Grouped detections with facility proximity, exposure and accessibility"
          icon={<Users className="h-4 w-4" />}
        />
        {!analysis || analysis.clusters.length === 0 ? (
          <Empty title="No clusters" hint="Georeference detections to enable spatial clustering." />
        ) : (
          <div className="table-wrap m-4">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Zone</th>
                  <th>Detections</th>
                  <th>People</th>
                  <th>Vehicles</th>
                  <th>Severity</th>
                  <th>Flood</th>
                  <th>Accessibility</th>
                  <th>Nearest hospital</th>
                  <th>Nearest shelter</th>
                  <th>Confidence</th>
                </tr>
              </thead>
              <tbody>
                {analysis.clusters.map((cluster) => (
                  <tr key={cluster.id}>
                    <td className="font-medium text-ink-900">{cluster.label}</td>
                    <td>{cluster.detection_count}</td>
                    <td>{cluster.people_detected}</td>
                    <td>{cluster.vehicles_detected}</td>
                    <td className="text-[11px] capitalize">{cluster.severity_class.replace(/_/g, ' ')}</td>
                    <td>{(cluster.flood_coverage * 100).toFixed(0)}%</td>
                    <td>
                      <span className={cluster.accessibility < 0.1 ? 'text-danger-600' : cluster.accessibility < 0.5 ? 'text-amber-600' : 'text-emerald-600'}>
                        {cluster.accessibility < 0.1 ? 'unreachable' : cluster.accessibility.toFixed(2)}
                      </span>
                    </td>
                    <td className="text-[11px]">
                      {cluster.nearest_hospital ? (
                        <span className="inline-flex items-center gap-1">
                          <Hospital className="h-3 w-3 text-danger-600" /> {cluster.nearest_hospital.name.split(' ').slice(0, 2).join(' ')} · {cluster.nearest_hospital.distance_km} km
                        </span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="text-[11px]">
                      {cluster.nearest_shelter ? `${cluster.nearest_shelter.name.split(' ').slice(0, 2).join(' ')} · ${cluster.nearest_shelter.distance_km} km` : '—'}
                    </td>
                    <td>{cluster.confidence.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="px-4 pb-4">
          <Notice tone="info">
            <ShieldCheck className="mr-1 inline h-3 w-3" />
            Population exposure is derived from scenario density metadata, never inferred from imagery.
          </Notice>
        </div>
      </Card>

      <div className="flex flex-wrap gap-2">
        {['critical', 'high', 'medium', 'low', 'uncertain'].map((priority) => (
          <span key={priority} className="flex items-center gap-1.5 text-[11px] text-ink-500">
            <PriorityBadge priority={priority} />
          </span>
        ))}
      </div>
    </div>
  )
}
