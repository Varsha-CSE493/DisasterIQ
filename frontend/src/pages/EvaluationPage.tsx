import { useEffect, useState } from 'react'
import { Crosshair, Cpu, Gauge, Info, Target, Timer } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { Evaluation } from '../lib/types'
import { MiniBarChart } from '../components/charts'
import { Card, CardHeader, Empty, ErrorNotice, Loading, Notice, Stat, StatusBadge } from '../components/ui'

export function EvaluationPage() {
  const { scenario } = useApp()
  const [data, setData] = useState<Evaluation | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!scenario) return
    setLoading(true)
    api
      .evaluation(scenario.id)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load evaluation'))
      .finally(() => setLoading(false))
  }, [scenario])

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Computing evaluation metrics" />
  if (error) return <ErrorNotice message={error} />
  if (!data) return null

  const geo = data.georeferencing
  const detection = data.detection

  return (
    <div className="space-y-5">
      <div>
        <h1 className="font-display text-xl font-semibold text-ink-900">Model evaluation</h1>
        <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
          Metrics are computed from stored records only. Missing ground truth produces an explicit gap, never an estimate.
        </p>
      </div>

      <Card>
        <CardHeader
          title="Georeferencing accuracy"
          subtitle={geo.validation_basis}
          icon={<Target className="h-4 w-4" />}
          action={
            <span
              className={`chip ${
                geo.count === 0
                  ? 'border-line-strong bg-canvas text-ink-500'
                  : geo.target_achieved
                    ? 'border-emerald-600/25 bg-emerald-100 text-emerald-600'
                    : 'border-danger-600/30 bg-danger-100 text-danger-600'
              }`}
            >
              {geo.count === 0 ? 'no control points' : geo.target_achieved ? '10 m target met' : '10 m target not met'}
            </span>
          }
        />
        <div className="card-pad">
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Validated points" value={geo.count} note={geo.control_point_sources?.join(', ') ?? ''} />
            <Stat label="Mean error" value={geo.mean_error_m != null ? `${geo.mean_error_m} m` : '—'} tone={geo.target_achieved ? 'emerald' : 'danger'} />
            <Stat label="Median error" value={geo.median_error_m != null ? `${geo.median_error_m} m` : '—'} />
            <Stat label="Max error" value={geo.max_error_m != null ? `${geo.max_error_m} m` : '—'} tone="amber" />
            <Stat label="RMSE" value={geo.rmse_m != null ? `${geo.rmse_m} m` : '—'} />
            <Stat
              label="Within 10 m"
              value={geo.within_10m_ratio != null ? `${(geo.within_10m_ratio * 100).toFixed(0)}%` : '—'}
              tone="teal"
            />
          </div>
          <p className="mt-4 border-t border-line pt-3 text-xs text-ink-600">{geo.message}</p>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
        <Card>
          <CardHeader title="Error distribution" subtitle="Absolute positional error per validated point" icon={<Crosshair className="h-4 w-4" />} />
          <div className="card-pad">
            {geo.count === 0 ? (
              <Empty title="No control points" hint="Georeferencing accuracy needs independent ground-truth coordinates." />
            ) : (
              <MiniBarChart
                data={geo.distribution}
                xKey="range"
                series={[{ key: 'count', label: 'Points', colour: '#0E7C74' }]}
                height={210}
              />
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Validation detail" subtitle="Estimate versus independent control point" />
          {geo.points.length === 0 ? (
            <Empty title="Nothing to compare" />
          ) : (
            <div className="table-wrap m-4 max-h-[268px] overflow-y-auto scroll-thin">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Point</th>
                    <th>Estimate</th>
                    <th>Control</th>
                    <th>± estimate</th>
                  </tr>
                </thead>
                <tbody>
                  {geo.points.map((point, index) => (
                    <tr key={index}>
                      <td className="text-[11px]">{point.label}</td>
                      <td className="font-mono text-[10px]">
                        {point.estimate.lat.toFixed(5)}, {point.estimate.lon.toFixed(5)}
                      </td>
                      <td className="font-mono text-[10px]">
                        {point.ground_truth.lat.toFixed(5)}, {point.ground_truth.lon.toFixed(5)}
                      </td>
                      <td className="text-[11px]">{point.estimate.uncertainty_m.toFixed(1)} m</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader title="Detection quality" subtitle="Confidence and source composition" icon={<Gauge className="h-4 w-4" />} />
          <div className="card-pad space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Stat label="Detections" value={detection.total} />
              <Stat label="Georeferenced" value={`${detection.georef_coverage != null ? Math.round(detection.georef_coverage * 100) : 0}%`} tone="teal" />
              <Stat label="Mean confidence" value={detection.confidence.mean != null ? `${(detection.confidence.mean * 100).toFixed(0)}%` : '—'} />
              <Stat label="Mean ± m" value={detection.uncertainty_m.mean != null ? `${detection.uncertainty_m.mean} m` : '—'} />
            </div>
            <div>
              <p className="label mb-1">Confidence distribution</p>
              <MiniBarChart data={detection.confidence.buckets} xKey="range" series={[{ key: 'count', label: 'Objects', colour: '#B4791C' }]} height={160} />
            </div>
            <div className="flex flex-wrap gap-1">
              {Object.entries(detection.detection_sources).map(([source, count]) => (
                <span key={source} className="chip border-line bg-canvas text-ink-500">
                  {source.replace(/_/g, ' ')}: {count}
                </span>
              ))}
            </div>
          </div>
        </Card>

        <Card>
          <CardHeader title="Detector status" subtitle="Honest capability report" icon={<Cpu className="h-4 w-4" />} />
          <div className="card-pad space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Backend</span>
              <span className="font-medium text-ink-900">{detection.model.backend.replace(/_/g, ' ')}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Model</span>
              <span className="text-ink-700">{detection.model.model_name}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Available</span>
              <StatusBadge status={detection.model.available ? 'ready' : 'maintenance'} />
            </div>
            <p className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] leading-relaxed text-ink-500">
              {detection.model.reason}
            </p>
            {!detection.model.available && (
              <p className="rounded-xl border border-amber-600/30 bg-amber-100/50 px-3 py-2 font-mono text-[10px] leading-relaxed text-amber-600">
                {detection.model.install_hint}
              </p>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Precision & recall" subtitle="Only reported with labelled ground truth" />
          <div className="card-pad space-y-2 text-[11px] leading-relaxed text-ink-500">
            <span className="chip border-line-strong bg-canvas text-ink-500">
              {detection.precision_recall.available ? 'available' : 'not available'}
            </span>
            <p>{detection.precision_recall.reason}</p>
            <p className="pt-2 text-ink-400">
              Without a labelled test set, precision and recall cannot be measured honestly. Reporting them would be a
              fabrication, so the metric stays empty rather than estimated.
            </p>
          </div>
        </Card>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Processing latency" subtitle="Measured per job kind" icon={<Timer className="h-4 w-4" />} />
          <div className="table-wrap m-4">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Stage</th>
                  <th>Runs</th>
                  <th>Mean</th>
                  <th>Median</th>
                  <th>Max</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.latency.processing).map(([kind, stats]) => (
                  <tr key={kind}>
                    <td className="capitalize">{kind}</td>
                    <td>{stats.runs}</td>
                    <td>{stats.mean_ms != null ? `${(stats.mean_ms / 1000).toFixed(2)} s` : '—'}</td>
                    <td>{stats.median_ms != null ? `${(stats.median_ms / 1000).toFixed(2)} s` : '—'}</td>
                    <td>{stats.max_ms != null ? `${(stats.max_ms / 1000).toFixed(2)} s` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card>
          <CardHeader title="Agent execution latency" subtitle="Coordinator overhead by agent" />
          <div className="card-pad space-y-2">
            <div className="grid grid-cols-2 gap-3">
              <Stat label="Agent runs" value={data.latency.agents.runs} />
              <Stat label="Mean run" value={data.latency.agents.mean_ms != null ? `${(data.latency.agents.mean_ms / 1000).toFixed(2)} s` : '—'} tone="teal" />
            </div>
            <ul className="space-y-1 pt-2 text-[11px]">
              {Object.entries(data.latency.agents.per_agent_mean_ms).map(([agent, ms]) => (
                <li key={agent} className="flex items-center justify-between gap-2">
                  <span className="truncate text-ink-500">{agent}</span>
                  <span className="font-mono text-ink-700">{ms.toFixed(1)} ms</span>
                </li>
              ))}
              {Object.keys(data.latency.agents.per_agent_mean_ms).length === 0 && <li className="text-ink-400">No agent runs recorded.</li>}
            </ul>
            <div className="border-t border-line pt-2 text-[11px] text-ink-500">
              Job success rate{' '}
              <strong className="text-ink-900">
                {data.reliability.success_rate != null ? `${(data.reliability.success_rate * 100).toFixed(0)}%` : '—'}
              </strong>{' '}
              over {data.reliability.jobs_total} jobs ({data.reliability.jobs_failed} failed).
            </div>
          </div>
        </Card>
      </div>

      <Notice tone="info">
        <Info className="mr-1 inline h-3 w-3" /> {data.notes}
      </Notice>
    </div>
  )
}
