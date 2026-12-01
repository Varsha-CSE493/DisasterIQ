import { useCallback, useEffect, useMemo, useState } from 'react'
import { Activity, Crosshair, Cpu, Play, SlidersHorizontal, Target, Video } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api, mediaUrl } from '../lib/api'
import type { Detection, GeorefPoint, Job, MediaAsset } from '../lib/types'
import {
  Card,
  CardHeader,
  Empty,
  ErrorNotice,
  Loading,
  Modal,
  Notice,
  Progress,
  SourceBadge,
  Stat,
  StatusBadge,
  formatDateTime,
} from '../components/ui'

export function LiveUavPage() {
  const { scenario, notify, can } = useApp()
  const [media, setMedia] = useState<MediaAsset[]>([])
  const [selected, setSelected] = useState<MediaAsset | null>(null)
  const [detections, setDetections] = useState<Detection[]>([])
  const [points, setPoints] = useState<GeorefPoint[]>([])
  const [model, setModel] = useState<{ available: boolean; model_name: string; reason: string; install_hint: string } | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [confidence, setConfidence] = useState(0.3)
  const [stride, setStride] = useState(3)
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [detail, setDetail] = useState<Detection | null>(null)

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [mediaList, modelInfo, geo] = await Promise.all([
        api.media(scenario.id),
        api.visionModel(),
        api.georefPoints(scenario.id),
      ])
      const visual = mediaList.items.filter((m) => ['uav_video', 'uav_image'].includes(m.kind))
      setMedia(visual)
      setSelected((current) => current ?? visual[0] ?? null)
      setModel(modelInfo)
      setPoints(geo.items)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load UAV data')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (!selected) return
    api
      .detections(selected.scenario_id, { media_id: selected.id })
      .then((res) => setDetections(res.items))
      .catch(() => setDetections([]))
  }, [selected])

  const poll = async (jobId: number) => {
    for (let i = 0; i < 300; i += 1) {
      const current = await api.job(jobId)
      setJob(current)
      if (current.status === 'completed' || current.status === 'failed') return current
      await new Promise((resolve) => setTimeout(resolve, 1200))
    }
    return null
  }

  const run = async () => {
    if (!selected) return
    setRunning(true)
    setError('')
    try {
      const { job: created, model: info } = await api.runVision({
        media_id: selected.id,
        confidence,
        frame_stride: stride,
        max_frames: 60,
      })
      setJob(created)
      const finished = await poll(created.id)
      if (finished?.status === 'completed') {
        notify(
          info.available ? 'Detection completed with the installed model.' : 'Annotated output generated from dataset reference labels.',
          'success',
        )
        const [dets, geo, mediaList] = await Promise.all([
          api.detections(selected.scenario_id, { media_id: selected.id }),
          api.georefPoints(selected.scenario_id),
          api.media(selected.scenario_id),
        ])
        setDetections(dets.items)
        setPoints(geo.items)
        const refreshed = mediaList.items.find((m) => m.id === selected.id)
        if (refreshed) setSelected(refreshed)
      } else {
        setError(finished?.error ?? 'Inference did not complete.')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Inference failed to start')
    } finally {
      setRunning(false)
    }
  }

  const rerunGeoref = async () => {
    if (!selected) return
    try {
      const { job: created } = await api.runGeoref(selected.id)
      await poll(created.id)
      const geo = await api.georefPoints(selected.scenario_id)
      setPoints(geo.items)
      notify('Georeferencing recalculated.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Georeferencing failed', 'error')
    }
  }

  const review = async (detection: Detection, status: string) => {
    try {
      await api.reviewDetection(detection.id, status)
      setDetections((prev) => prev.map((d) => (d.id === detection.id ? { ...d, review_status: status } : d)))
      notify(`Detection marked ${status}.`, 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Review failed', 'error')
    }
  }

  const summary = useMemo(() => {
    const counts: Record<string, number> = {}
    detections.forEach((d) => {
      counts[d.class_name] = (counts[d.class_name] ?? 0) + 1
    })
    return {
      counts,
      total: detections.length,
      people: counts.person ?? 0,
      vehicles: (counts.car ?? 0) + (counts.truck ?? 0) + (counts.bus ?? 0) + (counts.boat ?? 0),
      withGeo: detections.filter((d) => d.geo).length,
      meanConfidence: detections.length ? detections.reduce((sum, d) => sum + d.confidence, 0) / detections.length : 0,
      source: detections[0]?.detection_source ?? 'none',
      model: detections[0]?.model_name ?? '—',
    }
  }, [detections])

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading UAV analysis" />

  const annotatedUrl = job?.result?.annotated_video ?? selected?.annotated_url
  const thumbnails: string[] = (job?.result?.thumbnails as string[]) ?? []

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Live UAV analysis</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Frame extraction, object detection, tracking and annotated video generation. Inference runs in a background
            worker so this view stays responsive.
          </p>
        </div>
        <select
          className="input max-w-[280px] py-1.5 text-xs"
          value={selected?.id ?? ''}
          onChange={(event) => setSelected(media.find((m) => m.id === Number(event.target.value)) ?? null)}
          aria-label="Select UAV asset"
        >
          {media.length === 0 && <option value="">No UAV assets</option>}
          {media.map((asset) => (
            <option key={asset.id} value={asset.id}>
              {asset.name}
            </option>
          ))}
        </select>
      </div>

      {model && !model.available && (
        <Notice tone="warning">
          <strong>Detector not installed.</strong> {model.reason} Detections below come from the dataset's reference
          labels and are marked “reference label”. Install real inference with{' '}
          <code className="font-mono text-[10px]">{model.install_hint}</code>.
        </Notice>
      )}
      {error && <ErrorNotice message={error} onRetry={load} />}

      {!selected ? (
        <Empty
          title="No UAV media for this scenario"
          hint="Upload an MP4 or MOV flight on the Data Intelligence page, or run the demo scenario which ships a simulated flight."
        />
      ) : (
        <>
          <div className="grid gap-5 xl:grid-cols-[1.5fr_1fr]">
            <Card>
              <CardHeader
                title={selected.name}
                subtitle={`${selected.kind.replace(/_/g, ' ')} · ${selected.meta?.width ?? '?'}×${selected.meta?.height ?? '?'} · ${selected.meta?.duration_s ?? 0}s · ${formatDateTime(selected.created_at)}`}
                icon={<Video className="h-4 w-4" />}
                action={<StatusBadge status={selected.status} />}
              />
              <div className="grid gap-3 p-4 sm:grid-cols-2">
                <div>
                  <p className="label mb-1.5">Source footage</p>
                  <video
                    key={`src-${selected.id}`}
                    src={mediaUrl(selected.url)}
                    controls
                    preload="metadata"
                    className="w-full rounded-xl border border-line bg-ink-900/90"
                  />
                </div>
                <div>
                  <p className="label mb-1.5">
                    Annotated {summary.source === 'reference_annotation' ? '(reference labels)' : '(model output)'}
                  </p>
                  {annotatedUrl ? (
                    <video key={annotatedUrl} src={mediaUrl(annotatedUrl)} controls preload="metadata" className="w-full rounded-xl border border-line bg-ink-900/90" />
                  ) : (
                    <div className="flex h-[150px] items-center justify-center rounded-xl border border-dashed border-line bg-canvas text-center text-[11px] text-ink-400">
                      Run detection to render an annotated MP4
                    </div>
                  )}
                </div>
              </div>
              {thumbnails.length > 0 && (
                <div className="flex gap-2 overflow-x-auto border-t border-line px-4 py-3 scroll-thin">
                  {thumbnails.map((thumb) => (
                    <img key={thumb} src={mediaUrl(thumb)} alt="Annotated frame" className="h-20 rounded-lg border border-line object-cover" />
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <CardHeader title="Inference controls" subtitle="Thresholds, stride and model status" icon={<SlidersHorizontal className="h-4 w-4" />} />
              <div className="card-pad space-y-4">
                <div className="flex items-center justify-between rounded-xl border border-line bg-canvas px-3 py-2">
                  <div>
                    <p className="text-[11px] font-medium text-ink-800">{model?.model_name ?? 'model'}</p>
                    <p className="text-[10px] text-ink-400">{model?.available ? 'installed — real inference' : 'not installed'}</p>
                  </div>
                  <span
                    className={`chip ${model?.available ? 'border-emerald-600/25 bg-emerald-100 text-emerald-600' : 'border-amber-600/30 bg-amber-100 text-amber-600'}`}
                  >
                    {model?.available ? 'ready' : 'unavailable'}
                  </span>
                </div>

                <label className="block">
                  <span className="flex items-center justify-between text-[11px] text-ink-500">
                    Confidence threshold <span className="font-mono text-ink-800">{confidence.toFixed(2)}</span>
                  </span>
                  <input type="range" min={0.05} max={0.9} step={0.05} value={confidence} onChange={(event) => setConfidence(Number(event.target.value))} className="mt-1.5 w-full accent-teal-600" />
                </label>

                <label className="block">
                  <span className="flex items-center justify-between text-[11px] text-ink-500">
                    Frame stride <span className="font-mono text-ink-800">every {stride}</span>
                  </span>
                  <input type="range" min={1} max={12} step={1} value={stride} onChange={(event) => setStride(Number(event.target.value))} className="mt-1.5 w-full accent-teal-600" />
                </label>

                <button type="button" onClick={run} disabled={running || !can('run_analysis')} className="btn-primary w-full">
                  <Play className="h-4 w-4" /> {running ? 'Processing…' : 'Run detection'}
                </button>
                <button type="button" onClick={rerunGeoref} disabled={running || !can('run_analysis')} className="btn-ghost w-full">
                  <Crosshair className="h-4 w-4" /> Recompute coordinates
                </button>

                {job && (
                  <div className="rounded-xl border border-line bg-canvas px-3 py-2.5">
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
                    {job.result?.duration_ms ? (
                      <p className="mt-0.5 text-[10px] text-ink-300">
                        {job.result.frames_processed} frames · {(job.result.duration_ms / 1000).toFixed(2)} s
                      </p>
                    ) : null}
                  </div>
                )}

                {selected.warnings.length > 0 && (
                  <div className="space-y-1.5">
                    {selected.warnings.map((warning, index) => (
                      <p key={index} className="text-[10px] leading-relaxed text-amber-600">
                        • {warning}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            </Card>
          </div>

          <Card className="card-pad">
            <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 lg:grid-cols-6">
              <Stat label="Objects" value={summary.total} note={summary.source.replace(/_/g, ' ')} />
              <Stat label="People" value={summary.people} tone="amber" />
              <Stat label="Vehicles" value={summary.vehicles} tone="teal" />
              <Stat label="Georeferenced" value={summary.withGeo} note={`${points.length} in scenario`} tone="emerald" />
              <Stat label="Mean confidence" value={`${(summary.meanConfidence * 100).toFixed(0)}%`} />
              <Stat label="Model" value={<span className="text-sm">{summary.model}</span>} />
            </div>
          </Card>

          <div className="grid gap-5 xl:grid-cols-[1.6fr_1fr]">
            <Card>
              <CardHeader title="Detection records" subtitle="Boxes, confidence, track IDs and coordinates" icon={<Activity className="h-4 w-4" />} />
              {detections.length === 0 ? (
                <Empty title="No detections for this asset" hint="Run detection above to populate records." />
              ) : (
                <div className="table-wrap m-4 max-h-[420px] overflow-y-auto scroll-thin">
                  <table className="tbl">
                    <thead>
                      <tr>
                        <th>Class</th>
                        <th>Conf.</th>
                        <th>Track</th>
                        <th>Frame</th>
                        <th>Coordinates</th>
                        <th>± m</th>
                        <th>Source</th>
                        <th>Review</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detections.map((detection) => (
                        <tr key={detection.id} className="cursor-pointer" onClick={() => setDetail(detection)}>
                          <td className="font-medium text-ink-900">{detection.class_name}</td>
                          <td>{(detection.confidence * 100).toFixed(0)}%</td>
                          <td className="text-xs text-ink-400">#{detection.track_id ?? '—'}</td>
                          <td className="text-xs text-ink-400">{detection.frame_index ?? '—'}</td>
                          <td className="font-mono text-[11px]">
                            {detection.geo ? `${detection.geo.lat.toFixed(5)}, ${detection.geo.lon.toFixed(5)}` : '—'}
                          </td>
                          <td className="text-xs">{detection.geo ? detection.geo.uncertainty_m.toFixed(1) : '—'}</td>
                          <td>
                            <SourceBadge source={detection.detection_source} />
                          </td>
                          <td onClick={(event) => event.stopPropagation()}>
                            <div className="flex gap-1">
                              <button type="button" onClick={() => review(detection, 'confirmed')} className="btn-ghost btn-sm" disabled={!can('review')} aria-label="Confirm detection">
                                ✓
                              </button>
                              <button type="button" onClick={() => review(detection, 'rejected')} className="btn-ghost btn-sm" disabled={!can('review')} aria-label="Reject detection">
                                ✕
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card>
              <CardHeader title="Georeferenced positions" subtitle="Uncertainty propagated from sensor and attitude error" icon={<Target className="h-4 w-4" />} />
              <div className="card-pad space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <Stat label="Points" value={points.length} />
                  <Stat label="Flagged" value={points.filter((p) => p.uncertainty_m > 15).length} note="> 15 m uncertainty" tone="amber" />
                </div>
                <div className="max-h-[300px] space-y-1.5 overflow-y-auto scroll-thin">
                  {points.slice(0, 40).map((point) => (
                    <div key={point.id} className="rounded-lg border border-line bg-canvas px-2.5 py-1.5">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-medium text-ink-800">{point.class_name}</span>
                        <span className={point.uncertainty_m > 15 ? 'text-amber-600' : 'text-ink-400'}>± {point.uncertainty_m.toFixed(1)} m</span>
                      </div>
                      <p className="font-mono text-[10px] text-ink-400">
                        {point.lat.toFixed(6)}, {point.lon.toFixed(6)}
                      </p>
                      <p className="text-[10px] text-ink-300">
                        AGL {point.altitude_agl_m.toFixed(0)} m · {point.validation_status}
                      </p>
                    </div>
                  ))}
                  {points.length === 0 && <p className="text-xs text-ink-400">No coordinates yet.</p>}
                </div>
                <p className="text-[10px] leading-relaxed text-ink-400">
                  Pinhole camera-ray intersection with the terrain surface, using GNSS, altitude, gimbal attitude and
                  calibrated intrinsics — not the drone's own position.
                </p>
              </div>
            </Card>
          </div>
        </>
      )}

      <Modal open={Boolean(detail)} onClose={() => setDetail(null)} title="Detection detail">
        {detail && (
          <div className="space-y-2 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <p className="text-ink-400">Class</p>
              <p className="font-medium text-ink-900">{detail.class_name}</p>
              <p className="text-ink-400">Confidence</p>
              <p>{(detail.confidence * 100).toFixed(1)}%</p>
              <p className="text-ink-400">Bounding box (px)</p>
              <p className="font-mono">{detail.bbox.map((v) => v.toFixed(1)).join(', ')}</p>
              <p className="text-ink-400">Source</p>
              <p>
                <SourceBadge source={detail.detection_source} />
              </p>
              <p className="text-ink-400">Coordinates</p>
              <p className="font-mono">{detail.geo ? `${detail.geo.lat.toFixed(6)}, ${detail.geo.lon.toFixed(6)}` : 'unavailable'}</p>
              <p className="text-ink-400">Uncertainty</p>
              <p>{detail.geo ? `± ${detail.geo.uncertainty_m.toFixed(2)} m` : '—'}</p>
              <p className="text-ink-400">Method</p>
              <p className="text-[11px]">{detail.geo?.method?.replace(/_/g, ' ') ?? '—'}</p>
            </div>
            {detail.geo?.notes && <p className="rounded-lg bg-canvas px-2 py-1.5 text-[11px] text-amber-600">{detail.geo.notes}</p>}
            <p className="text-[10px] leading-relaxed text-ink-400">
              Coordinates are estimates with stated uncertainty; they are not survey-grade positions.
            </p>
          </div>
        )}
      </Modal>

      <div className="text-[11px] text-ink-400">
        <Cpu className="mr-1 inline h-3 w-3" /> Processing duration is measured per job and shown in the controls panel.
      </div>
    </div>
  )
}
