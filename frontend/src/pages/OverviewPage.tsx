import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Building2,
  Clock,
  MapPin,
  RefreshCw,
  Route as RouteIcon,
  Users,
} from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { MapLayers, Overview } from '../lib/types'
import { Card, CardHeader, Empty, ErrorNotice, Loading, Notice, PriorityBadge, Progress, Stat, formatDateTime, formatNumber } from '../components/ui'
import { DonutChart, MiniBarChart, MiniLineChart } from '../components/charts'
import { MapView } from '../components/MapView'

export function OverviewPage() {
  const { scenario } = useApp()
  const [data, setData] = useState<Overview | null>(null)
  const [layers, setLayers] = useState<MapLayers | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    setError('')
    try {
      const [overview, map] = await Promise.all([api.overview(scenario.id), api.map(scenario.id)])
      setData(overview)
      setLayers(map)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the dashboard')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  if (!scenario) return <Empty title="No scenario selected" hint="Choose a disaster scenario from the top bar." />
  if (loading && !data) return <Loading label="Loading operational dashboard" />
  if (error) return <ErrorNotice message={error} onRetry={load} />
  if (!data) return null

  const { kpis, charts, agents, processing } = data
  const severeCount = charts.damage_distribution.find((d) => d.key === 'severe_suspected_damage')?.count ?? 0

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="font-display text-xl font-semibold text-ink-900">{scenario.name}</h1>
            {scenario.is_demo && (
              <span className="chip border-amber-600/30 bg-amber-100 text-amber-600">simulated exercise</span>
            )}
          </div>
          <p className="mt-1 text-xs text-ink-500">
            {scenario.region} · {scenario.disaster_type} · {scenario.data_classification.replace(/_/g, ' ')} · started{' '}
            {formatDateTime(scenario.started_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/mission-control" className="btn-primary btn-sm">
            Guided demo <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
          <button type="button" onClick={load} className="btn-ghost btn-sm" disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </button>
        </div>
      </div>

      {data.data_quality_alerts.length > 0 && (
        <div className="space-y-2">
          {data.data_quality_alerts.slice(0, 3).map((alert, index) => (
            <Notice key={index} tone={alert.level === 'warning' ? 'warning' : 'info'}>
              {alert.text}
            </Notice>
          ))}
        </div>
      )}

      <Card className="card-pad">
        <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Affected area" value={`${formatNumber(kpis.affected_area_km2, 1)} km²`} note="Scenario extent" tone="teal" />
          <Stat label="People detected" value={formatNumber(kpis.people_detected)} note="Imagery lower bound" tone="amber" />
          <Stat label="Vehicles detected" value={formatNumber(kpis.vehicles_detected)} note="Cars, trucks, boats" />
          <Stat label="Buildings assessed" value={formatNumber(kpis.buildings_assessed)} note={`${kpis.buildings_total} in GIS layer`} />
          <Stat label="Damaged infrastructure" value={formatNumber(kpis.damaged_infrastructure)} note={`${severeCount} severe`} tone="danger" />
          <Stat label="High-priority zones" value={formatNumber(kpis.high_priority_locations)} note="Critical + high" tone="danger" />
        </div>
        <div className="mt-5 grid grid-cols-2 gap-4 border-t border-line pt-4 sm:grid-cols-4">
          <Stat label="Georeferenced" value={`${Math.round(kpis.georef_coverage * 100)}%`} note={`${kpis.georeferenced_detections} of ${kpis.detections_total}`} />
          <Stat label="Rescue resources" value={`${kpis.resources_available}/${kpis.resources_total}`} note="Available / total" tone="emerald" />
          <Stat label="Media assets" value={formatNumber(kpis.media_assets)} note="Ingested and validated" />
          <div>
            <p className="label">Processing</p>
            <p className="mt-1.5 flex items-center gap-2 text-sm text-ink-700">
              <span className={`h-1.5 w-1.5 rounded-full ${processing.running ? 'bg-teal-500' : 'bg-emerald-600'}`} />
              {processing.running > 0 ? `${processing.running} running` : 'Idle'}
              <span className="text-ink-300">·</span>
              {processing.queued} queued
            </p>
            {processing.latest_job && (
              <div className="mt-1.5">
                <Progress value={processing.latest_job.progress} />
                <p className="mt-1 truncate text-[10px] text-ink-400">{processing.latest_job.message}</p>
              </div>
            )}
          </div>
        </div>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[1.55fr_1fr]">
        <Card>
          <CardHeader
            title="Geographical risk picture"
            subtitle="Detections, flood extent, road status and proposed routes on one map"
            icon={<MapPin className="h-4 w-4" />}
            action={
              <Link to="/geospatial" className="btn-ghost btn-sm">
                Open GIS
              </Link>
            }
          />
          <div className="p-3">
            <MapView layers={layers} height={352} compact />
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Damage category distribution" subtitle="Current assessment classes" icon={<Building2 className="h-4 w-4" />} />
            <div className="card-pad pt-3">
              <DonutChart
                data={charts.damage_distribution}
                colours={['#B0473C', '#D79A2B', '#B4791C', '#6B7C8E', '#2F7D5B']}
              />
            </div>
          </Card>

          <Card>
            <CardHeader title="AI agent execution" subtitle="Multi-agent coordination status" icon={<Activity className="h-4 w-4" />} />
            <div className="card-pad space-y-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-ink-500">Latest run</span>
                <span className="font-medium text-ink-900">
                  {agents.latest_run ? `#${agents.latest_run.id} · ${agents.latest_run.status}` : 'not run'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-ink-500">Engine</span>
                <span className="text-ink-700">{agents.latest_run?.engine?.replace(/_/g, ' ') ?? '—'}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-ink-500">Agent steps</span>
                <span className="text-ink-700">{agents.latest_run?.steps ?? 0}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-ink-500">Duration</span>
                <span className="text-ink-700">
                  {agents.latest_run?.duration_ms ? `${(agents.latest_run.duration_ms / 1000).toFixed(2)} s` : '—'}
                </span>
              </div>
              {agents.latest_run?.headline && (
                <p className="rounded-xl border border-line bg-canvas px-3 py-2 text-xs leading-relaxed text-ink-600">
                  {agents.latest_run.headline}
                </p>
              )}
              <Link to="/agent-command" className="btn-ghost btn-sm w-full">
                Open command center
              </Link>
            </div>
          </Card>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader title="Priority distribution" subtitle="Zones by risk band" />
          <div className="card-pad">
            <MiniBarChart
              data={charts.priority_distribution}
              xKey="label"
              series={[{ key: 'count', label: 'Zones', colour: '#0E7C74' }]}
              height={190}
            />
          </div>
        </Card>
        <Card>
          <CardHeader title="Detection trend" subtitle="People and vehicles per day" />
          <div className="card-pad">
            <MiniLineChart
              data={charts.detection_trend}
              xKey="date"
              series={[
                { key: 'person', label: 'People', colour: '#B4791C' },
                { key: 'vehicle', label: 'Vehicles', colour: '#0E7C74' },
              ]}
              height={190}
            />
          </div>
        </Card>
        <Card>
          <CardHeader title="Affected population" subtitle="Scenario exposure estimate" icon={<Users className="h-4 w-4" />} />
          <div className="card-pad space-y-3">
            {data.dataset?.population_exposure.available ? (
              <>
                <Stat
                  label="Estimated exposed"
                  value={formatNumber(data.dataset.population_exposure.estimate)}
                  note={`${data.dataset.population_exposure.method.replace(/_/g, ' ')}`}
                  tone="amber"
                />
                <p className="text-[11px] leading-relaxed text-ink-400">{data.dataset.population_exposure.note}</p>
              </>
            ) : (
              <>
                <Stat label="Scenario planning figure" value={formatNumber(scenario.affected_population_estimate)} note="From scenario metadata" />
                <p className="text-[11px] leading-relaxed text-ink-400">
                  No population dataset is attached, so exposure is reported from the scenario record only.
                </p>
              </>
            )}
            <div className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] text-ink-500">
              <Clock className="mr-1 inline h-3 w-3" /> Last data sync {formatDateTime(processing.last_sync)}
            </div>
          </div>
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
        <Card>
          <CardHeader
            title="Recent AI recommendations"
            subtitle="Evidence-linked proposals awaiting approval"
            icon={<RouteIcon className="h-4 w-4" />}
            action={
              <Link to="/response-planner" className="text-xs text-teal-600 hover:underline">
                Planner
              </Link>
            }
          />
          {data.recent_recommendations.length === 0 ? (
            <Empty title="No deployment proposals yet" hint="Run the AI agents to generate prioritised, evidence-linked recommendations." />
          ) : (
            <ul className="divide-y divide-line/70">
              {data.recent_recommendations.map((rec) => (
                <li key={rec.id} className="px-5 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-sm font-medium text-ink-900">
                      {rec.team} → {rec.destination}
                    </p>
                    <PriorityBadge priority={rec.priority} />
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-ink-500">{rec.reason}</p>
                  <p className="mt-1 text-[10px] uppercase tracking-wide text-ink-300">
                    ETA {rec.eta_min} min · {rec.status}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card>
          <CardHeader title="Response activity timeline" subtitle="Processing jobs, agent runs and audit events" icon={<Clock className="h-4 w-4" />} />
          <ul className="max-h-[320px] divide-y divide-line/70 overflow-y-auto scroll-thin">
            {data.activity.length === 0 && <li className="px-5 py-6 text-xs text-ink-400">No activity recorded.</li>}
            {data.activity.map((event) => (
              <li key={event.id} className="flex items-start gap-3 px-5 py-2.5">
                <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${event.action.includes('fail') ? 'bg-danger-600' : 'bg-teal-500'}`} />
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-ink-800">{event.action.replace(/[._]/g, ' ')}</p>
                  <p className="truncate text-[11px] text-ink-400">{event.detail || event.actor}</p>
                  <p className="text-[10px] text-ink-300">{formatDateTime(event.at)}</p>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="rounded-xl border border-line bg-white/60 px-4 py-3 text-[11px] leading-relaxed text-ink-400">
        <AlertTriangle className="mr-1 inline h-3 w-3" />
        Figures are computed from stored records for this scenario. Detected people are imagery-derived lower bounds,
        damage classes are unsupervised screening results, and every deployment is a proposal requiring authorised approval.
      </div>
    </div>
  )
}
