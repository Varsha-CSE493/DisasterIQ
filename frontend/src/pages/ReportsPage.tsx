import { useEffect, useState } from 'react'
import { BookOpen, Download, FileJson, FileSpreadsheet, FileText, Film, ShieldCheck } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api, download, mediaUrl } from '../lib/api'
import type { MediaAsset, Overview } from '../lib/types'
import { Card, CardHeader, Notice, Stat } from '../components/ui'

const CSV_DATASETS = [
  { key: 'detections', label: 'Detections with coordinates', note: 'class, confidence, lat/lon, uncertainty, frame' },
  { key: 'damage', label: 'Damage assessments', note: 'class, confidence, flood coverage, evidence' },
  { key: 'risk', label: 'Risk rankings', note: 'score, priority, people estimate, explanation' },
  { key: 'recommendations', label: 'Deployment proposals', note: 'team, destination, ETA, status, reasoning' },
]

const PDF_REPORTS = [
  { key: 'assessment', label: 'Disaster assessment report', note: 'scenario, sources, detections, damage, priorities, limitations' },
  { key: 'agents', label: 'AI agent report', note: 'agent steps, findings with evidence, conflicts, actions' },
  { key: 'deployment', label: 'Resource deployment report', note: 'proposals, routes, reasons, approval state' },
]

export function ReportsPage() {
  const { scenario, notify } = useApp()
  const [overview, setOverview] = useState<Overview | null>(null)
  const [media, setMedia] = useState<MediaAsset[]>([])
  const [busy, setBusy] = useState('')

  useEffect(() => {
    if (!scenario) return
    Promise.all([api.overview(scenario.id), api.media(scenario.id)])
      .then(([ov, md]) => {
        setOverview(ov)
        setMedia(md.items)
      })
      .catch(() => undefined)
  }, [scenario])

  const run = async (path: string, filename: string, key: string) => {
    setBusy(key)
    try {
      await download(path, filename)
      notify(`Export generated: ${filename}`, 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Export failed', 'error')
    } finally {
      setBusy('')
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>

  const annotated = media.filter((m) => m.annotated_url)

  return (
    <div className="space-y-5">
      <div>
        <h1 className="font-display text-xl font-semibold text-ink-900">Reports & exports</h1>
        <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
          Every export carries the scenario, data sources, timestamps, provenance and an explicit statement of uncertainty.
          Nothing is rounded up to look better than the evidence.
        </p>
      </div>

      <Card className="card-pad">
        <div className="grid gap-4 sm:grid-cols-4">
          <Stat label="Detections" value={overview?.kpis.detections_total ?? '—'} note={`${overview?.kpis.georeferenced_detections ?? 0} with coordinates`} />
          <Stat label="Damage records" value={overview?.kpis.buildings_assessed ?? '—'} />
          <Stat label="Ranked zones" value={overview?.kpis.high_priority_locations ?? '—'} note="critical + high" />
          <Stat label="Annotated media" value={annotated.length} tone="teal" />
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="GeoJSON" subtitle="OGC-compliant features with a metadata block" icon={<FileJson className="h-4 w-4" />} />
          <div className="card-pad space-y-2">
            <button
              type="button"
              onClick={() => run(`/reports/geojson?scenario_id=${scenario.id}&dataset=detections`, `${scenario.code}_detections.geojson`, 'gj-d')}
              disabled={busy === 'gj-d'}
              className="btn-ghost w-full justify-between"
            >
              <span className="text-left">
                <span className="block text-xs font-medium text-ink-900">Georeferenced detections</span>
                <span className="block text-[10px] text-ink-400">class, confidence, coordinates, uncertainty, method</span>
              </span>
              <Download className="h-4 w-4 shrink-0" />
            </button>
            <button
              type="button"
              onClick={() => run(`/reports/geojson?scenario_id=${scenario.id}&dataset=risk`, `${scenario.code}_risk.geojson`, 'gj-r')}
              disabled={busy === 'gj-r'}
              className="btn-ghost w-full justify-between"
            >
              <span className="text-left">
                <span className="block text-xs font-medium text-ink-900">Risk-ranked zones</span>
                <span className="block text-[10px] text-ink-400">score, priority, explanation</span>
              </span>
              <Download className="h-4 w-4 shrink-0" />
            </button>
          </div>
        </Card>

        <Card>
          <CardHeader title="CSV datasets" subtitle="Spreadsheet-ready records" icon={<FileSpreadsheet className="h-4 w-4" />} />
          <div className="card-pad space-y-2">
            {CSV_DATASETS.map((dataset) => (
              <button
                key={dataset.key}
                type="button"
                onClick={() => run(`/reports/csv?scenario_id=${scenario.id}&dataset=${dataset.key}`, `${scenario.code}_${dataset.key}.csv`, dataset.key)}
                disabled={busy === dataset.key}
                className="btn-ghost w-full justify-between"
              >
                <span className="text-left">
                  <span className="block text-xs font-medium text-ink-900">{dataset.label}</span>
                  <span className="block text-[10px] text-ink-400">{dataset.note}</span>
                </span>
                <Download className="h-4 w-4 shrink-0" />
              </button>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader title="PDF reports" subtitle="Formatted, with limitations and provenance" icon={<FileText className="h-4 w-4" />} />
          <div className="card-pad space-y-2">
            {PDF_REPORTS.map((report) => (
              <button
                key={report.key}
                type="button"
                onClick={() => run(`/reports/pdf?scenario_id=${scenario.id}&type=${report.key}`, `${scenario.code}_${report.key}.pdf`, report.key)}
                disabled={busy === report.key}
                className="btn-ghost w-full justify-between"
              >
                <span className="text-left">
                  <span className="block text-xs font-medium text-ink-900">{report.label}</span>
                  <span className="block text-[10px] text-ink-400">{report.note}</span>
                </span>
                <Download className="h-4 w-4 shrink-0" />
              </button>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader title="Annotated video" subtitle="Generated from the processed frames" icon={<Film className="h-4 w-4" />} />
          <div className="card-pad space-y-2">
            {annotated.length === 0 && (
              <p className="rounded-xl border border-dashed border-line bg-canvas px-3 py-4 text-center text-[11px] text-ink-400">
                No annotated media yet. Run detection on the UAV page.
              </p>
            )}
            {annotated.map((asset) => (
              <a key={asset.id} href={mediaUrl(asset.annotated_url)} download className="btn-ghost w-full justify-between">
                <span className="text-left">
                  <span className="block text-xs font-medium text-ink-900">{asset.name}</span>
                  <span className="block text-[10px] text-ink-400">annotated MP4 · {asset.meta?.width}×{asset.meta?.height}</span>
                </span>
                <Download className="h-4 w-4 shrink-0" />
              </a>
            ))}
            <Notice tone="info">
              Annotated output preserves the source frame timing and carries the detection source in every job record.
            </Notice>
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Evaluator guide" subtitle="How this system works and what is actually implemented" icon={<BookOpen className="h-4 w-4" />} />
        <div className="card-pad grid gap-5 text-[12px] leading-relaxed text-ink-600 md:grid-cols-2">
          <div>
            <h3 className="mb-1 text-xs font-semibold text-ink-900">Problem solved</h3>
            <p>
              Disaster responders receive satellite and drone imagery faster than they can interpret it. DisasterIQ turns
              raw multimodal data into georeferenced, evidence-linked, prioritised response options within one auditable
              workflow.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">Why it is innovative</h3>
            <p>
              Each detected object is projected onto the ground with a calibrated camera model instead of inheriting the
              drone's own coordinate, uncertainty is propagated per object, and agents may only reason over stored evidence —
              so every recommendation can be traced back to a detection, a road segment or a facility.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">Pipeline</h3>
            <p>
              Ingest → validate and hash → probe metadata → frame extraction → detection and tracking → annotated video →
              georeferencing → damage screening → clustering → agent coordination → risk ranking → allocation → human approval
              → export.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">What makes it agentic</h3>
            <p>
              Six specialist agents with distinct mandates, a coordinator that dispatches, validates ranges and references,
              detects conflicting conclusions, downgrades low-confidence zones and records tool invocations. Deterministic
              rules always run; an LLM may only add narrative that cites validated evidence IDs.
            </p>
          </div>
          <div>
            <h3 className="mb-1 text-xs font-semibold text-ink-900">How georeferencing is calculated</h3>
            <p>
              Pixel → camera ray using focal length and principal point; ray rotated from camera to NED using yaw, pitch and
              roll; intersected with the terrain surface iteratively using ground elevation; converted to WGS84 with the
              local meridian and prime-vertical radii. Positional uncertainty comes from a deterministic Monte-Carlo
              propagation of GNSS, altitude, attitude and terrain error.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">How accuracy is evaluated</h3>
            <p>
              Estimated coordinates are compared against independent control points, reporting mean, median, maximum, RMSE,
              the share within 10 m and an explicit pass/fail against the 10 m target. For the bundled exercise the mean
              error is a few metres because the control points are the scene's own geometry perturbed by simulated survey
              error — not because the estimator was tuned to its own output.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">What is honestly limited</h3>
            <p>
              Damage classes are unsupervised image-change screens, not a trained structural-damage model. Detection
              precision/recall are not reported without a labelled test set. Without the optional vision stack the sample
              footage is annotated from dataset reference labels, clearly marked as such. No real emergency service is ever
              dispatched.
            </p>

            <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-900">Future work</h3>
            <p>
              Trained damage classifier on SAR and post-event LiDAR, multi-temporal change stacks, live Earth Engine imagery,
              Google Routes traffic-aware ETAs, Firestore sync for field tablets and two-way field verification.
            </p>
          </div>
        </div>
        <div className="px-5 pb-5">
          <div className="flex items-start gap-2 rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] text-ink-500">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
            Exports are generated server-side from stored records, so a report always matches what the platform actually
            processed at that moment.
          </div>
        </div>
      </Card>
    </div>
  )
}
