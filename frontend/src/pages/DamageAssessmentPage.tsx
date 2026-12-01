import { useCallback, useEffect, useMemo, useState } from 'react'
import { Building2, CheckCircle2, Droplets, Play, RefreshCw } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api, mediaUrl } from '../lib/api'
import type { DamageAssessment, Job, MediaAsset } from '../lib/types'
import { DonutChart } from '../components/charts'
import {
  Card,
  CardHeader,
  Empty,
  ErrorNotice,
  Loading,
  Modal,
  Notice,
  Progress,
  Stat,
  formatDateTime,
} from '../components/ui'

const CLASSES = [
  { key: 'no_visible_damage', label: 'No visible damage' },
  { key: 'minor_suspected_damage', label: 'Minor suspected' },
  { key: 'moderate_suspected_damage', label: 'Moderate suspected' },
  { key: 'severe_suspected_damage', label: 'Severe suspected' },
  { key: 'uncertain_needs_verification', label: 'Uncertain — verify' },
]

const CLASS_COLOURS: Record<string, string> = {
  severe_suspected_damage: '#B0473C',
  moderate_suspected_damage: '#D79A2B',
  minor_suspected_damage: '#B4791C',
  uncertain_needs_verification: '#6B7C8E',
  no_visible_damage: '#2F7D5B',
}

export function DamageAssessmentPage() {
  const { scenario, notify, can } = useApp()
  const [assessments, setAssessments] = useState<DamageAssessment[]>([])
  const [media, setMedia] = useState<MediaAsset[]>([])
  const [methodNote, setMethodNote] = useState('')
  const [beforeId, setBeforeId] = useState<number | null>(null)
  const [afterId, setAfterId] = useState<number | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [running, setRunning] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState<DamageAssessment | null>(null)
  const [editClass, setEditClass] = useState('no_visible_damage')
  const [editNote, setEditNote] = useState('')
  const [filter, setFilter] = useState('all')

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [damage, mediaList] = await Promise.all([api.damage(scenario.id), api.media(scenario.id)])
      setAssessments(damage.items)
      setMethodNote(damage.method_note)
      const imagery = mediaList.items.filter((m) => ['satellite_imagery', 'uav_image'].includes(m.kind))
      setMedia(imagery)
      const ordered = [...imagery].sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
      setBeforeId((current) => current ?? ordered[0]?.id ?? null)
      setAfterId((current) => current ?? ordered[ordered.length - 1]?.id ?? null)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load assessments')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  const run = async () => {
    if (!beforeId || !afterId || beforeId === afterId) {
      notify('Choose two different images (pre- and post-disaster).', 'error')
      return
    }
    setRunning(true)
    try {
      const { job: created } = await api.runDamage(beforeId, afterId)
      setJob(created)
      for (let i = 0; i < 180; i += 1) {
        const current = await api.job(created.id)
        setJob(current)
        if (current.status === 'completed' || current.status === 'failed') break
        await new Promise((resolve) => setTimeout(resolve, 1200))
      }
      await load()
      notify('Damage screening complete.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Damage analysis failed', 'error')
    } finally {
      setRunning(false)
    }
  }

  const saveReview = async () => {
    if (!editing) return
    try {
      await api.reviewDamage(editing.id, editClass, editNote)
      notify('Analyst correction recorded.', 'success')
      setEditing(null)
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Correction failed', 'error')
    }
  }

  const distribution = useMemo(() => {
    const counts: Record<string, number> = {}
    assessments
      .filter((a) => a.feature_type === 'building')
      .forEach((a) => {
        const key = a.human_label ?? a.severity_class
        counts[key] = (counts[key] ?? 0) + 1
      })
    return CLASSES.map((cls) => ({ key: cls.key, label: cls.label, count: counts[cls.key] ?? 0 }))
  }, [assessments])

  const filtered = assessments.filter((a) => {
    if (filter === 'all') return true
    if (filter === 'buildings') return a.feature_type === 'building'
    if (filter === 'reviewed') return Boolean(a.human_label)
    return a.feature_type === filter
  })

  const buildings = assessments.filter((a) => a.feature_type === 'building')
  const severe = buildings.filter((a) => (a.human_label ?? a.severity_class) === 'severe_suspected_damage').length
  const meanConfidence = buildings.length ? buildings.reduce((sum, a) => sum + a.confidence, 0) / buildings.length : 0

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading damage assessments" />
  if (error) return <ErrorNotice message={error} onRetry={load} />

  const overlayUrl = job?.result?.overlay_url as string | undefined

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Damage assessment</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Flood extent and building severity from aligned pre/post imagery. Results carry their method, evidence and
            uncertainty, and analysts can override every classification.
          </p>
        </div>
        <button type="button" onClick={load} className="btn-ghost btn-sm">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <Card className="card-pad">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Features assessed" value={assessments.length} note={`${buildings.length} buildings`} />
          <Stat label="Severe suspected" value={severe} tone="danger" note="Requires field verification" />
          <Stat label="Mean confidence" value={`${Math.round(meanConfidence * 100)}%`} tone="teal" />
          <Stat label="Reviewed by analysts" value={assessments.filter((a) => a.human_label).length} tone="emerald" />
        </div>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[1fr_1.1fr]">
        <Card>
          <CardHeader title="Run change detection" subtitle="Select aligned pre- and post-disaster imagery" icon={<Droplets className="h-4 w-4" />} />
          <div className="card-pad space-y-3">
            <label className="block">
              <span className="label">Pre-disaster image</span>
              <select className="input mt-1.5 text-xs" value={beforeId ?? ''} onChange={(event) => setBeforeId(Number(event.target.value))}>
                {media.map((asset) => (
                  <option key={asset.id} value={asset.id}>
                    {asset.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="label">Post-disaster image</span>
              <select className="input mt-1.5 text-xs" value={afterId ?? ''} onChange={(event) => setAfterId(Number(event.target.value))}>
                {media.map((asset) => (
                  <option key={asset.id} value={asset.id}>
                    {asset.name}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={run} disabled={running || !can('run_analysis') || media.length < 2} className="btn-primary w-full">
              <Play className="h-4 w-4" /> {running ? 'Analysing…' : 'Analyse flood extent & damage'}
            </button>
            {job && (
              <div className="rounded-xl border border-line bg-canvas px-3 py-2">
                <div className="flex items-center justify-between text-[11px] text-ink-500">
                  <span>
                    Job #{job.id} · {job.status}
                  </span>
                  <span>{Math.round(job.progress * 100)}%</span>
                </div>
                <div className="mt-1.5">
                  <Progress value={job.progress} tone={job.status === 'failed' ? 'danger' : 'teal'} />
                </div>
                <p className="mt-1 text-[10px] text-ink-400">{job.error ?? job.message}</p>
              </div>
            )}
            {overlayUrl && (
              <div>
                <p className="label mb-1.5">Flood overlay (post image + detected water)</p>
                <img src={mediaUrl(overlayUrl)} alt="Detected flood extent overlay" className="w-full rounded-xl border border-line" />
              </div>
            )}
            <Notice tone="info">{methodNote}</Notice>
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Damage class distribution" subtitle="Building assessments" icon={<Building2 className="h-4 w-4" />} />
            <div className="card-pad">
              <DonutChart data={distribution} colours={CLASSES.map((c) => CLASS_COLOURS[c.key])} />
            </div>
          </Card>

          <Card>
            <CardHeader title="Scene-level evidence" subtitle="Aggregate change metrics" />
            <div className="card-pad space-y-2 text-xs">
              {assessments
                .filter((a) => a.feature_type === 'area')
                .map((area) => (
                  <div key={area.id} className="rounded-xl border border-line bg-canvas px-3 py-2">
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-ink-900">{area.severity_label}</span>
                      <span className="text-ink-400">{(area.confidence * 100).toFixed(0)}% confidence</span>
                    </div>
                    <ul className="mt-1 space-y-0.5 text-[11px] text-ink-500">
                      {(area.evidence.statements ?? []).map((statement, index) => (
                        <li key={index}>• {statement}</li>
                      ))}
                    </ul>
                    {area.area_m2 > 0 && (
                      <p className="mt-1 text-[10px] text-ink-400">Flooded area ≈ {(area.area_m2 / 1_000_000).toFixed(3)} km²</p>
                    )}
                  </div>
                ))}
              {assessments.every((a) => a.feature_type !== 'area') && <p className="text-ink-400">No scene-level assessment recorded.</p>}
            </div>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader
          title="Assessment records"
          subtitle="Analyst corrections are stored with reviewer identity and note"
          action={
            <select value={filter} onChange={(event) => setFilter(event.target.value)} className="input max-w-[170px] py-1 text-xs" aria-label="Filter assessments">
              <option value="all">All features</option>
              <option value="buildings">Buildings</option>
              <option value="area">Scene level</option>
              <option value="reviewed">Analyst reviewed</option>
            </select>
          }
        />
        {filtered.length === 0 ? (
          <Empty title="No assessments" hint="Run change detection on a pre/post image pair to populate this table." />
        ) : (
          <div className="table-wrap m-4 max-h-[480px] overflow-y-auto scroll-thin">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Feature</th>
                  <th>Class</th>
                  <th>Confidence</th>
                  <th>Flood coverage</th>
                  <th>Change score</th>
                  <th>Method</th>
                  <th>Analyst</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => {
                  const label = item.human_label ?? item.severity_class
                  return (
                    <tr key={item.id}>
                      <td>
                        <p className="font-medium text-ink-900">{item.evidence.feature_name ?? item.feature_ref}</p>
                        <p className="text-[10px] uppercase tracking-wide text-ink-300">{item.feature_type}</p>
                      </td>
                      <td>
                        <span className="chip border-transparent" style={{ background: `${CLASS_COLOURS[label]}1a`, color: CLASS_COLOURS[label] }}>
                          {label.replace(/_/g, ' ')}
                        </span>
                      </td>
                      <td>{(item.confidence * 100).toFixed(0)}%</td>
                      <td>{item.evidence.flood_coverage != null ? `${(item.evidence.flood_coverage * 100).toFixed(0)}%` : '—'}</td>
                      <td>{item.evidence.change_score != null ? item.evidence.change_score.toFixed(3) : '—'}</td>
                      <td className="max-w-[180px] text-[10px] leading-tight text-ink-400">{item.method.replace(/_/g, ' ')}</td>
                      <td>
                        {item.human_label ? (
                          <span className="chip border-emerald-600/25 bg-emerald-100 text-emerald-600">
                            <CheckCircle2 className="h-3 w-3" /> {item.human_label.replace(/_/g, ' ')}
                          </span>
                        ) : (
                          <span className="text-[10px] text-ink-300">model only</span>
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn-ghost btn-sm"
                          disabled={!can('review')}
                          onClick={() => {
                            setEditing(item)
                            setEditClass(label)
                            setEditNote(item.review_note ?? '')
                          }}
                        >
                          Review
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <div className="px-4 pb-4">
          <Notice tone="warning">
            Unsupervised optical screening only. No trained structural-damage classifier, SAR or LiDAR analysis was applied,
            so “suspected” classes must be validated in the field.
          </Notice>
        </div>
      </Card>

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title="Analyst correction"
        footer={
          <>
            <button type="button" className="btn-ghost btn-sm" onClick={() => setEditing(null)}>
              Cancel
            </button>
            <button type="button" className="btn-primary btn-sm" onClick={saveReview}>
              Save correction
            </button>
          </>
        }
      >
        {editing && (
          <div className="space-y-3">
            <div className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] text-ink-500">
              <p className="font-medium text-ink-800">{editing.evidence.feature_name ?? editing.feature_ref}</p>
              <p>
                Model: {editing.severity_label} · {(editing.confidence * 100).toFixed(0)}% confidence
              </p>
              <p className="mt-1">{editing.uncertainty}</p>
            </div>
            <label className="block">
              <span className="label">Corrected class</span>
              <select className="input mt-1.5 text-xs" value={editClass} onChange={(event) => setEditClass(event.target.value)}>
                {CLASSES.map((cls) => (
                  <option key={cls.key} value={cls.key}>
                    {cls.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="label">Note (recorded in the audit trail)</span>
              <textarea
                className="input mt-1.5 text-xs"
                rows={3}
                value={editNote}
                onChange={(event) => setEditNote(event.target.value)}
                placeholder="e.g. field team confirms roof collapse on the north side"
              />
            </label>
          </div>
        )}
      </Modal>

      <p className="text-[11px] text-ink-400">
        Last analyst review {formatDateTime(assessments.find((a) => a.reviewed_at)?.reviewed_at)} · {assessments.length} records
      </p>
    </div>
  )
}
