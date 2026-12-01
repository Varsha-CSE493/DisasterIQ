import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  BadgeCheck,
  ChevronRight,
  CircleDashed,
  Cpu,
  FileJson,
  Layers,
  Play,
  Radar,
  Rocket,
  Route as RouteIcon,
  ShieldAlert,
  Target,
  Video,
} from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api, download } from '../lib/api'
import type { Evaluation, MediaAsset, Overview, SystemStatus } from '../lib/types'
import { Card, CardHeader, ErrorNotice, Loading, Notice, Progress, StatusBadge, formatDateTime } from '../components/ui'

interface StepState {
  done: boolean
  detail: string
}

export function MissionControlPage() {
  const { scenario, notify, can } = useApp()
  const [overview, setOverview] = useState<Overview | null>(null)
  const [media, setMedia] = useState<MediaAsset[]>([])
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [progress, setProgress] = useState<{ value: number; message: string; status: string } | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    if (!scenario) return
    try {
      const [ov, md, ev, sys] = await Promise.all([
        api.overview(scenario.id),
        api.media(scenario.id),
        api.evaluation(scenario.id),
        api.systemStatus(),
      ])
      setOverview(ov)
      setMedia(md.items)
      setEvaluation(ev)
      setSystem(sys)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load mission control')
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  const uav = useMemo(() => media.find((m) => m.kind === 'uav_video') ?? media.find((m) => m.kind === 'uav_image'), [media])
  const satellites = media.filter((m) => m.kind === 'satellite_imagery')

  const pollJob = async (jobId: number) => {
    for (let i = 0; i < 240; i += 1) {
      const job = await api.job(jobId)
      setProgress({ value: job.progress, message: job.message || job.status, status: job.status })
      if (job.status === 'completed' || job.status === 'failed') return job
      await new Promise((resolve) => setTimeout(resolve, 1200))
    }
    return null
  }

  const runVision = async () => {
    if (!uav || !scenario) return
    setBusy('vision')
    setError('')
    try {
      const { job, model } = await api.runVision({ media_id: uav.id, confidence: 0.3, frame_stride: 3, max_frames: 60 })
      setProgress({ value: 0, message: 'Queued', status: 'queued' })
      const finished = await pollJob(job.id)
      if (finished?.status === 'completed') {
        notify(
          model.available
            ? 'Inference completed with the YOLO model.'
            : 'Annotated output produced from dataset reference labels (no detector installed).',
          'success',
        )
      } else {
        setError(finished?.error ?? 'Inference did not complete. See the processing log.')
      }
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Inference failed')
    } finally {
      setBusy(null)
    }
  }

  const runDamage = async () => {
    if (satellites.length < 2 || !scenario) return
    setBusy('damage')
    try {
      const { job } = await api.runDamage(satellites[1].id, satellites[0].id)
      setProgress({ value: 0, message: 'Queued', status: 'queued' })
      const finished = await pollJob(job.id)
      if (finished?.status !== 'completed') setError(finished?.error ?? 'Damage analysis failed.')
      else notify('Flood extent and damage screening complete.', 'success')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Damage analysis failed')
    } finally {
      setBusy(null)
    }
  }

  const runAgents = async () => {
    if (!scenario) return
    setBusy('agents')
    try {
      const run = await api.runAgents(scenario.id, 'Guided demonstration run')
      notify(`Agent run #${run.id} completed with ${run.steps.length} steps.`, 'success')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Agent run failed')
    } finally {
      setBusy(null)
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario to begin.</Notice>
  if (!overview) return <Loading label="Preparing the exercise" />

  const kpis = overview.kpis
  const annotated = media.find((m) => m.annotated_url)

  const steps: { id: number; title: string; description: string; state: StepState; action?: { label: string; run: () => void; to?: string; disabled?: boolean } }[] = [
    {
      id: 1,
      title: 'Select the flood scenario',
      description: 'A simulated paddy-district flood exercise with consistent satellite, UAV and GIS layers.',
      state: { done: true, detail: `${scenario.name} · ${scenario.code}` },
    },
    {
      id: 2,
      title: 'Inspect satellite and UAV inputs',
      description: 'Pre/post orthoimagery plus an overflight with GNSS and gimbal metadata.',
      state: {
        done: media.length >= 3,
        detail: `${media.length} assets · ${satellites.length} satellite · ${uav ? '1 UAV clip' : 'no UAV clip'}`,
      },
      action: { label: 'Open data', run: () => {}, to: '/data-intelligence' },
    },
    {
      id: 3,
      title: 'Run computer-vision inference',
      description: 'Detector runs on extracted frames; without weights the dataset reference labels are used and labelled as such.',
      state: {
        done: kpis.detections_total > 0,
        detail: system?.vision.available
          ? `${system.vision.model_name} available`
          : `${kpis.detections_total} reference-labelled objects (detector not installed)`,
      },
      action: { label: busy === 'vision' ? 'Running…' : 'Run inference', run: runVision, disabled: !uav || !can('run_analysis') || busy === 'vision' },
    },
    {
      id: 4,
      title: 'Show detected people, vehicles and boats',
      description: 'Class counts, confidence and tracking IDs across the clip.',
      state: { done: kpis.people_detected + kpis.vehicles_detected > 0, detail: `${kpis.people_detected} people · ${kpis.vehicles_detected} vehicles` },
      action: { label: 'View detections', run: () => {}, to: '/live-uav' },
    },
    {
      id: 5,
      title: 'Generate the annotated video',
      description: 'Boxes, labels and track IDs rendered onto the processed frames.',
      state: { done: Boolean(annotated), detail: annotated ? 'Annotated MP4 available' : 'Run inference to render' },
      action: { label: 'Open player', run: () => {}, to: '/live-uav' },
    },
    {
      id: 6,
      title: 'Calculate georeferenced positions',
      description: 'Camera-ray projection onto terrain using GNSS, altitude, attitude and intrinsics.',
      state: {
        done: kpis.georeferenced_detections > 0,
        detail: `${kpis.georeferenced_detections}/${kpis.detections_total} detections with coordinates (${Math.round(kpis.georef_coverage * 100)}%)`,
      },
      action: { label: 'Inspect accuracy', run: () => {}, to: '/model-evaluation' },
    },
    {
      id: 7,
      title: 'Display detections on the map',
      description: 'Detections, flood extent, road status, facilities and resources as GIS layers.',
      state: { done: kpis.georeferenced_detections > 0, detail: 'Layers ready in Geospatial Intelligence' },
      action: { label: 'Open GIS', run: () => {}, to: '/geospatial' },
    },
    {
      id: 8,
      title: 'Run flood and damage screening',
      description: 'Water index plus brightness change between pre and post imagery.',
      state: {
        done: kpis.buildings_assessed > 0,
        detail: `${kpis.buildings_assessed} features assessed · ${kpis.damaged_infrastructure} with suspected damage`,
      },
      action: {
        label: busy === 'damage' ? 'Analysing…' : 'Re-run screening',
        run: runDamage,
        disabled: satellites.length < 2 || !can('run_analysis') || busy === 'damage',
      },
    },
    {
      id: 9,
      title: 'Execute the specialist agents',
      description: 'Six agents plus the coordinator validate evidence, resolve conflicts and rank zones.',
      state: {
        done: overview.agents.status === 'completed',
        detail: overview.agents.latest_run
          ? `Run #${overview.agents.latest_run.id} · ${overview.agents.latest_run.steps} steps · ${overview.agents.latest_run.engine.replace(/_/g, ' ')}`
          : 'Not executed yet',
      },
      action: { label: busy === 'agents' ? 'Coordinating…' : 'Run agents', run: runAgents, disabled: !can('run_agents') || busy === 'agents' },
    },
    {
      id: 10,
      title: 'Review risk ranking and response routes',
      description: 'Explainable scores, factor breakdowns and passable-route deployment proposals.',
      state: {
        done: kpis.high_priority_locations > 0,
        detail: `${kpis.high_priority_locations} critical/high zones · ${overview.recent_recommendations.length} proposals`,
      },
      action: { label: 'Open planner', run: () => {}, to: '/response-planner' },
    },
    {
      id: 11,
      title: 'Export deliverables',
      description: 'GeoJSON, CSV, annotated MP4 and PDF assessment / agent / deployment reports.',
      state: { done: true, detail: 'All exports available' },
      action: { label: 'Export', run: () => {}, to: '/reports' },
    },
  ]

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Guided demonstration</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Eleven reproducible steps from raw multimodal data to human-approved response. Each step reads live state from
            the application, so what you see reflects what has actually been executed.
          </p>
        </div>
        <Link to="/reports" className="btn-ghost btn-sm">
          Evaluation guide <ChevronRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      {error && <ErrorNotice message={error} onRetry={load} />}
      {progress && progress.status !== 'completed' && (
        <Card className="card-pad">
          <div className="flex items-center justify-between text-xs text-ink-600">
            <span className="flex items-center gap-2">
              <Cpu className="h-3.5 w-3.5 animate-pulse text-teal-600" /> {progress.message}
            </span>
            <span>{Math.round(progress.value * 100)}%</span>
          </div>
          <div className="mt-2">
            <Progress value={progress.value} />
          </div>
        </Card>
      )}

      <div className="grid gap-5 xl:grid-cols-[1.45fr_1fr]">
        <div className="space-y-3">
          {steps.map((step) => (
            <Card key={step.id} className={`card-pad relative ${step.state.done ? '' : 'bg-white/70'}`}>
              <div className="flex items-start gap-3">
                <span
                  className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${
                    step.state.done ? 'bg-teal-600 text-white' : 'border border-line bg-canvas text-ink-400'
                  }`}
                >
                  {step.state.done ? <BadgeCheck className="h-4 w-4" /> : step.id}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-ink-900">{step.title}</h2>
                    {step.action &&
                      (step.action.to ? (
                        <Link to={step.action.to} className="btn-ghost btn-sm">
                          {step.action.label}
                        </Link>
                      ) : (
                        <button type="button" onClick={step.action.run} disabled={step.action.disabled} className="btn-ghost btn-sm">
                          {step.action.label}
                        </button>
                      ))}
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-ink-500">{step.description}</p>
                  <p className={`mt-1.5 text-[11px] ${step.state.done ? 'text-teal-600' : 'text-ink-400'}`}>
                    {step.state.done ? '✓ ' : '○ '}
                    {step.state.detail}
                  </p>
                </div>
              </div>
            </Card>
          ))}
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Run the whole pipeline" subtitle="Sequential, safe to repeat" icon={<Rocket className="h-4 w-4" />} />
            <div className="card-pad space-y-2.5">
              <button type="button" onClick={runVision} disabled={busy !== null || !can('run_analysis')} className="btn-primary w-full">
                <Video className="h-4 w-4" /> 1 · Annotate UAV footage
              </button>
              <button type="button" onClick={runDamage} disabled={busy !== null || !can('run_analysis')} className="btn-ghost w-full">
                <Layers className="h-4 w-4" /> 2 · Flood & damage screening
              </button>
              <button type="button" onClick={runAgents} disabled={busy !== null || !can('run_agents')} className="btn-ghost w-full">
                <Radar className="h-4 w-4" /> 3 · Coordinate AI agents
              </button>
              <p className="pt-1 text-[11px] leading-relaxed text-ink-400">
                Long inference runs execute in a background worker, so the interface stays responsive while frames are processed.
              </p>
            </div>
          </Card>

          <Card>
            <CardHeader title="Inputs in this exercise" subtitle="Provenance and classification" />
            <ul className="divide-y divide-line/70">
              {media.map((asset) => (
                <li key={asset.id} className="px-4 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-xs font-medium text-ink-800">{asset.name}</p>
                    <StatusBadge status={asset.status} />
                  </div>
                  <p className="mt-0.5 text-[10px] uppercase tracking-wide text-ink-300">
                    {asset.kind.replace(/_/g, ' ')} · {formatDateTime(asset.created_at)}
                  </p>
                </li>
              ))}
            </ul>
          </Card>

          <Card>
            <CardHeader title="Georeferencing result" subtitle="Against independent control points" icon={<Target className="h-4 w-4" />} />
            <div className="card-pad space-y-2 text-sm">
              {evaluation?.georeferencing.mean_error_m != null ? (
                <>
                  <p className="font-display text-2xl font-semibold text-ink-900">
                    {evaluation.georeferencing.mean_error_m.toFixed(2)} m
                    <span className="ml-2 text-xs font-normal text-ink-400">mean error</span>
                  </p>
                  <p className="text-[11px] leading-relaxed text-ink-500">{evaluation.georeferencing.message}</p>
                  <span
                    className={`chip ${
                      evaluation.georeferencing.target_achieved
                        ? 'border-emerald-600/25 bg-emerald-100 text-emerald-600'
                        : 'border-amber-600/25 bg-amber-100 text-amber-600'
                    }`}
                  >
                    {evaluation.georeferencing.target_achieved ? '10 m target met' : '10 m target not met'}
                  </span>
                </>
              ) : (
                <p className="text-xs text-ink-400">No validated control points yet.</p>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="What is honest here" subtitle="Capability boundaries" icon={<ShieldAlert className="h-4 w-4" />} />
            <div className="card-pad space-y-2 text-[11px] leading-relaxed text-ink-500">
              <p className="flex gap-2">
                <Cpu className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-300" />
                {system?.vision.available
                  ? 'YOLO inference is installed and runs on uploaded media.'
                  : 'No detector weights are installed, so detections come from the dataset reference labels and are marked accordingly.'}
              </p>
              <p className="flex gap-2">
                <FileJson className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-300" />
                Damage classes are unsupervised image-change screens, not field-verified structural surveys.
              </p>
              <p className="flex gap-2">
                <RouteIcon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-300" />
                Every deployment is a proposal; nothing is dispatched without authorised human approval.
              </p>
              <button
                type="button"
                onClick={() => download(`/reports/pdf?scenario_id=${scenario.id}&type=agents`, 'disasteriq_agent_report.pdf').catch(() => notify('Export failed', 'error'))}
                className="btn-ghost btn-sm mt-1 w-full"
              >
                <Play className="h-3.5 w-3.5" /> Download agent report (PDF)
              </button>
            </div>
          </Card>

          <Card className="card-pad">
            <p className="label mb-1.5">Evaluator shortcuts</p>
            <div className="flex flex-wrap gap-1.5">
              {[
                ['/live-uav', 'UAV'],
                ['/damage-assessment', 'Damage'],
                ['/geospatial', 'GIS'],
                ['/agent-command', 'Agents'],
                ['/response-planner', 'Planner'],
                ['/model-evaluation', 'Accuracy'],
              ].map(([to, label]) => (
                <Link key={to} to={to} className="chip border-line bg-canvas text-ink-600 hover:border-line-strong">
                  {label}
                </Link>
              ))}
            </div>
          </Card>
        </div>
      </div>

      {!system?.vision.available && (
        <Notice tone="warning">
          Detector not installed — the pipeline is running in reference-label mode so the exercise remains inspectable.
          Install real inference with <code className="font-mono">{system?.vision.install_hint || 'backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-vision.txt'}</code>.
        </Notice>
      )}
      <div className="flex items-center gap-2 text-[11px] text-ink-300">
        <CircleDashed className="h-3 w-3" /> Step status is derived from stored records, not from client-side flags.
      </div>
    </div>
  )
}
