import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Database, FileUp, HardDriveUpload, RefreshCw, ShieldCheck, Upload, Video } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api, mediaUrl } from '../lib/api'
import type { DataSource, Job, MediaAsset } from '../lib/types'
import {
  Card,
  CardHeader,
  Empty,
  ErrorNotice,
  Loading,
  Notice,
  Progress,
  StatusBadge,
  formatBytes,
  formatDateTime,
} from '../components/ui'

const KINDS = [
  { value: 'uav_video', label: 'UAV video (MP4/MOV)', accept: '.mp4,.mov,.avi,.mkv,.webm' },
  { value: 'uav_image', label: 'UAV image / photo', accept: '.jpg,.jpeg,.png,.tif,.tiff' },
  { value: 'satellite_imagery', label: 'Satellite / ortho imagery', accept: '.tif,.tiff,.jpg,.jpeg,.png' },
  { value: 'geojson', label: 'GeoJSON layer', accept: '.geojson,.json' },
  { value: 'csv', label: 'CSV with coordinates', accept: '.csv' },
]

const FLIGHT_FIELDS = [
  { key: 'gps_lat', label: 'GNSS latitude', placeholder: '9.5002', step: 'any' },
  { key: 'gps_lon', label: 'GNSS longitude', placeholder: '76.4112', step: 'any' },
  { key: 'altitude_m', label: 'Altitude (m, MSL)', placeholder: '118', step: 'any' },
  { key: 'yaw_deg', label: 'Yaw (° clockwise from N)', placeholder: '38', step: 'any' },
  { key: 'pitch_deg', label: 'Pitch (°, -90 = nadir)', placeholder: '-64', step: 'any' },
  { key: 'roll_deg', label: 'Roll (°)', placeholder: '0', step: 'any' },
]

export function DataIntelligencePage() {
  const { scenario, notify, can } = useApp()
  const [media, setMedia] = useState<MediaAsset[]>([])
  const [sources, setSources] = useState<DataSource[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [kind, setKind] = useState('uav_video')
  const [meta, setMeta] = useState<Record<string, string>>({})
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])
  const inputRef = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [m, s, j] = await Promise.all([api.media(scenario.id), api.sources(scenario.id), api.jobs(scenario.id)])
      setMedia(m.items)
      setSources(s.items)
      setJobs(j.items)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load data inventory')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    const pending = jobs.some((job) => job.status === 'running' || job.status === 'queued')
    if (!pending) return
    const timer = window.setInterval(load, 2500)
    return () => window.clearInterval(timer)
  }, [jobs, load])

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0 || !scenario) return
    setUploadError('')
    setWarnings([])
    setUploading(true)
    try {
      for (const file of Array.from(files)) {
        const form = new FormData()
        form.append('file', file)
        form.append('scenario_id', String(scenario.id))
        form.append('kind', kind)
        const payload: Record<string, unknown> = {}
        FLIGHT_FIELDS.forEach((field) => {
          const raw = meta[field.key]
          if (raw !== undefined && raw !== '') payload[field.key] = Number(raw)
        })
        if (Object.keys(payload).length) form.append('metadata', JSON.stringify(payload))
        form.append('is_simulated', 'false')
        const result = await api.upload(form)
        setWarnings(result.warnings)
        notify(`${file.name} ingested (${result.asset.status.replace(/_/g, ' ')})`, 'success')
      }
      await load()
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploading(false)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  const importFeatures = async (asset: MediaAsset) => {
    try {
      const result = await api.importFeatures(asset.id)
      notify(`${result.created} features imported${result.skipped ? `, ${result.skipped} skipped` : ''}`, 'success')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Import failed', 'error')
    }
  }

  const retry = async (asset: MediaAsset) => {
    try {
      const result = await api.retryMedia(asset.id)
      notify(result.warnings.length ? `Re-probed with warnings: ${result.warnings[0]}` : 'Asset re-validated', 'success')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Retry failed', 'error')
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading data inventory" />
  if (error) return <ErrorNotice message={error} onRetry={load} />

  return (
    <div className="space-y-5">
      <div>
        <h1 className="font-display text-xl font-semibold text-ink-900">Multimodal data ingestion</h1>
        <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
          Validated uploads with MIME and content sniffing, SHA-256 duplicate detection, metadata extraction and full
          provenance. Malformed files are reported, never silently discarded.
        </p>
      </div>

      <div className="grid gap-5 xl:grid-cols-[1fr_1.05fr]">
        <Card>
          <CardHeader title="Ingest new data" subtitle="Drag and drop, or choose files" icon={<HardDriveUpload className="h-4 w-4" />} />
          <div className="card-pad space-y-4">
            <label className="block">
              <span className="label">Data kind</span>
              <select value={kind} onChange={(event) => setKind(event.target.value)} className="input mt-1.5">
                {KINDS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>

            {(kind === 'uav_video' || kind === 'uav_image') && (
              <div>
                <p className="label mb-1.5">Flight metadata (optional but required for georeferencing)</p>
                <div className="grid grid-cols-2 gap-2">
                  {FLIGHT_FIELDS.map((field) => (
                    <label key={field.key} className="text-[11px] text-ink-500">
                      {field.label}
                      <input
                        className="input mt-1 py-1.5 text-xs"
                        inputMode="decimal"
                        placeholder={field.placeholder}
                        value={meta[field.key] ?? ''}
                        onChange={(event) => setMeta((prev) => ({ ...prev, [field.key]: event.target.value }))}
                      />
                    </label>
                  ))}
                </div>
                <p className="mt-1.5 text-[10px] leading-relaxed text-ink-400">
                  Missing values are recorded as warnings and the asset cannot be georeferenced until supplied.
                </p>
              </div>
            )}

            <div
              onDragOver={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault()
                setDragging(false)
                handleFiles(event.dataTransfer.files)
              }}
              className={`rounded-xl border-2 border-dashed px-4 py-8 text-center transition ${
                dragging ? 'border-teal-500 bg-teal-100/40' : 'border-line bg-canvas'
              }`}
            >
              <FileUp className="mx-auto h-6 w-6 text-ink-300" />
              <p className="mt-2 text-xs font-medium text-ink-700">Drop files here</p>
              <p className="mt-0.5 text-[11px] text-ink-400">
                {KINDS.find((k) => k.value === kind)?.accept} · max 512 MB
              </p>
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                disabled={uploading || !can('ingest')}
                className="btn-primary btn-sm mt-3"
              >
                <Upload className="h-3.5 w-3.5" /> {uploading ? 'Uploading…' : 'Choose files'}
              </button>
              <input
                ref={inputRef}
                type="file"
                multiple
                accept={KINDS.find((k) => k.value === kind)?.accept}
                className="hidden"
                onChange={(event) => handleFiles(event.target.files)}
              />
            </div>

            {!can('ingest') && <Notice tone="warning">Your role is read-only; uploads require the disaster analyst role.</Notice>}
            {uploadError && <ErrorNotice message={uploadError} />}
            {warnings.length > 0 && (
              <div className="space-y-1.5">
                {warnings.map((warning, index) => (
                  <Notice key={index} tone="warning">
                    <AlertCircle className="mr-1 inline h-3 w-3" /> {warning}
                  </Notice>
                ))}
              </div>
            )}

            <div className="rounded-xl border border-line bg-canvas px-3 py-2.5 text-[11px] leading-relaxed text-ink-500">
              <ShieldCheck className="mr-1 inline h-3 w-3 text-emerald-600" />
              Uploads are size-limited, type-checked, hashed for duplicate detection and never executed. Media is stored
              outside the database and served only to authenticated sessions.
            </div>
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Uploaded assets" subtitle={`${media.length} assets in this scenario`} icon={<Database className="h-4 w-4" />} />
            {media.length === 0 ? (
              <Empty title="No assets yet" hint="Ingest UAV footage, imagery or a GIS layer to begin." />
            ) : (
              <ul className="max-h-[420px] divide-y divide-line/70 overflow-y-auto scroll-thin">
                {media.map((asset) => (
                  <li key={asset.id} className="px-4 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-medium text-ink-900">{asset.name}</p>
                        <p className="mt-0.5 text-[10px] uppercase tracking-wide text-ink-300">
                          {asset.kind.replace(/_/g, ' ')} · {formatBytes(asset.size_bytes)} · sha {asset.sha256.slice(0, 10)}
                        </p>
                      </div>
                      <StatusBadge status={asset.status} />
                    </div>
                    {asset.warnings.length > 0 && (
                      <ul className="mt-1.5 space-y-1">
                        {asset.warnings.map((warning, index) => (
                          <li key={index} className="flex items-start gap-1 text-[10px] leading-relaxed text-amber-600">
                            <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" /> {warning}
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <a href={mediaUrl(asset.url)} target="_blank" rel="noreferrer" className="btn-ghost btn-sm">
                        <Video className="h-3 w-3" /> Open media
                      </a>
                      {(asset.kind === 'geojson' || asset.kind === 'csv') && (
                        <button type="button" onClick={() => importFeatures(asset)} className="btn-ghost btn-sm">
                          Import features
                        </button>
                      )}
                      <button type="button" onClick={() => retry(asset)} className="btn-ghost btn-sm">
                        <RefreshCw className="h-3 w-3" /> Re-validate
                      </button>
                      <span className="ml-auto text-[10px] text-ink-300">{formatDateTime(asset.created_at)}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader title="Processing status" subtitle="Background workers keep the UI responsive" />
            {jobs.length === 0 ? (
              <Empty title="No jobs yet" hint="Run inference or damage screening to create processing jobs." />
            ) : (
              <ul className="divide-y divide-line/70">
                {jobs.slice(0, 6).map((job) => (
                  <li key={job.id} className="px-4 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-medium text-ink-800">
                        {job.kind} #{job.id}
                      </p>
                      <StatusBadge status={job.status} />
                    </div>
                    <div className="mt-1.5">
                      <Progress value={job.progress} tone={job.status === 'failed' ? 'danger' : 'teal'} />
                    </div>
                    <p className="mt-1 text-[10px] text-ink-400">
                      {job.error ?? job.message} {job.duration_ms ? `· ${(job.duration_ms / 1000).toFixed(1)} s` : ''}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader title="Data provenance" subtitle="Every source states where it came from and whether it is simulated" />
        <div className="table-wrap m-4">
          <table className="tbl">
            <thead>
              <tr>
                <th>Source</th>
                <th>Kind</th>
                <th>Provider</th>
                <th>Nature</th>
                <th>Captured</th>
                <th>Assets</th>
                <th>Provenance</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((source) => (
                <tr key={source.id}>
                  <td className="font-medium text-ink-900">{source.name}</td>
                  <td className="text-xs uppercase tracking-wide text-ink-400">{source.kind.replace(/_/g, ' ')}</td>
                  <td className="text-xs">{source.provider}</td>
                  <td>
                    <span
                      className={`chip ${
                        source.is_simulated ? 'border-amber-600/30 bg-amber-100 text-amber-600' : 'border-emerald-600/25 bg-emerald-100 text-emerald-600'
                      }`}
                    >
                      {source.is_simulated ? 'simulated' : 'observed'}
                    </span>
                  </td>
                  <td className="text-xs">{formatDateTime(source.captured_at)}</td>
                  <td className="text-xs">{source.media_count}</td>
                  <td className="max-w-[380px] text-[11px] leading-relaxed text-ink-500">{source.provenance}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="px-4 pb-4">
          <Notice tone="info">
            <CheckCircle2 className="mr-1 inline h-3 w-3 text-emerald-600" />
            Simulated datasets are marked at source, asset and detection level so evaluation results are never confused with
            real observations.
          </Notice>
        </div>
      </Card>
    </div>
  )
}
