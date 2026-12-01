const TOKEN_KEY = 'disasteriq.token'

export class ApiError extends Error {
  status: number
  detail: string
  constructor(status: number, detail: string) {
    super(detail)
    this.status = status
    this.detail = detail
  }
}

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token: string) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

type Options = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal; params?: Record<string, unknown> }

function buildUrl(path: string, params?: Record<string, unknown>) {
  const url = path.startsWith('http') ? path : `/api${path}`
  if (!params) return url
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') query.set(key, String(value))
  })
  const qs = query.toString()
  return qs ? `${url}?${qs}` : url
}

export async function request<T>(path: string, options: Options = {}): Promise<T> {
  const headers: Record<string, string> = {}
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  let body: BodyInit | undefined
  if (options.form) {
    body = options.form
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  let response: Response
  try {
    response = await fetch(buildUrl(path, options.params), {
      method: options.method ?? (body ? 'POST' : 'GET'),
      headers,
      body,
      signal: options.signal,
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the DisasterIQ API. Is the backend service running?')
  }

  if (response.status === 401 && !path.includes('/auth/login')) {
    tokenStore.clear()
    window.dispatchEvent(new CustomEvent('disasteriq:unauthorized'))
  }

  if (!response.ok) {
    // A gateway/proxy 5xx with no JSON body means the API never answered.
    const proxyLike = [500, 502, 503, 504].includes(response.status)
    let detail = proxyLike
      ? `The DisasterIQ API did not answer (HTTP ${response.status}). Check that the backend service is running.`
      : `Request failed (${response.status})`
    try {
      const data = await response.json()
      if (typeof data.detail === 'string') detail = data.detail
      else if (data.errors) detail = data.errors.map((e: { field: string; message: string }) => `${e.field}: ${e.message}`).join(', ')
      else detail = JSON.stringify(data.detail ?? data)
    } catch {
      /* non-JSON error: keep the message above */
    }
    throw new ApiError(response.status, detail)
  }

  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type') ?? ''
  if (contentType.includes('application/json') || contentType.includes('geo+json')) return (await response.json()) as T
  return (await response.text()) as unknown as T
}

/** Media URLs are access-controlled, so the session token travels as a query param. */
export function mediaUrl(path: string | null | undefined): string {
  if (!path) return ''
  const token = tokenStore.get()
  if (!token || path.startsWith('http')) return path
  return `${path}${path.includes('?') ? '&' : '?'}access_token=${encodeURIComponent(token)}`
}

/** Streams a binary export with auth headers and triggers a browser download. */
export async function download(path: string, filename: string): Promise<void> {
  const token = tokenStore.get()
  const response = await fetch(`/api${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!response.ok) throw new ApiError(response.status, 'Export failed. Check your permissions.')
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

export const api = {
  login: (email: string, password: string) =>
    request<import('./types').LoginResponse>('/auth/login', { body: { email, password } }),
  me: () => request<import('./types').User>('/auth/me'),
  scenarios: () => request<import('./types').Scenario[]>('/scenarios'),
  scenario: (id: number) => request<import('./types').Scenario>(`/scenarios/${id}`),
  overview: (id: number) => request<import('./types').Overview>(`/scenarios/${id}/overview`),
  timeline: (id: number) => request<{ events: { type: string; at: string; title: string; detail: string; status: string }[] }>(`/scenarios/${id}/timeline`),
  media: (id: number, kind?: string) =>
    request<{ items: import('./types').MediaAsset[]; total: number }>('/ingestion/media', { params: { scenario_id: id, kind } }),
  sources: (id: number) => request<{ items: import('./types').DataSource[]; total: number }>('/ingestion/sources', { params: { scenario_id: id } }),
  upload: (form: FormData) => request<{ asset: import('./types').MediaAsset; warnings: string[] }>('/ingestion/upload', { form }),
  retryMedia: (mediaId: number) => request<{ asset: import('./types').MediaAsset; warnings: string[] }>(`/ingestion/media/${mediaId}/retry`, { method: 'POST' }),
  importFeatures: (mediaId: number) => request<{ created: number; skipped: number }>(`/ingestion/media/${mediaId}/import-features`, { method: 'POST' }),
  jobs: (id: number, kind?: string) =>
    request<{ items: import('./types').Job[] }>('/jobs', { params: { scenario_id: id, kind } }),
  job: (jobId: number) => request<import('./types').Job>(`/jobs/${jobId}`),
  visionModel: () => request<{ available: boolean; backend: string; model_name: string; reason: string; install_hint: string }>('/analysis/vision/model'),
  runVision: (body: { media_id: number; confidence?: number; iou?: number; frame_stride?: number; max_frames?: number }) =>
    request<{ job: import('./types').Job; model: { available: boolean; model_name: string; reason: string; install_hint: string } }>('/analysis/vision/run', { body }),
  detections: (id: number, params: Record<string, unknown> = {}) =>
    request<{ items: import('./types').Detection[]; counts: Record<string, number>; total: number }>('/analysis/detections', { params: { scenario_id: id, ...params } }),
  reviewDetection: (detId: number, status: string, note = '') =>
    request(`/analysis/detections/${detId}/review`, { method: 'PATCH', body: { status, note } }),
  runGeoref: (mediaId: number) =>
    request<{ job: import('./types').Job }>('/analysis/georef/run', { body: { media_id: mediaId } }),
  georefPoints: (id: number) =>
    request<{ items: import('./types').GeorefPoint[]; total: number; flagged_unreliable: number; mean_uncertainty_m: number | null; method_note: string }>(
      '/analysis/georef/points',
      { params: { scenario_id: id } },
    ),
  runDamage: (before_media_id: number, after_media_id: number) =>
    request<{ job: import('./types').Job }>('/analysis/damage/run', { body: { before_media_id, after_media_id } }),
  damage: (id: number) =>
    request<{ items: import('./types').DamageAssessment[]; total: number; method_note: string }>('/analysis/damage/assessments', {
      params: { scenario_id: id },
    }),
  reviewDamage: (assessmentId: number, severity_class: string, note: string) =>
    request(`/analysis/damage/assessments/${assessmentId}/review`, { method: 'PATCH', body: { severity_class, note } }),
  map: (id: number, params: Record<string, unknown> = {}) =>
    request<import('./types').MapLayers>('/geospatial/map', { params: { scenario_id: id, ...params } }),
  spatial: (id: number) => request<import('./types').SpatialAnalysis>('/geospatial/analysis', { params: { scenario_id: id } }),
  route: (params: Record<string, unknown>) =>
    request<{ found: boolean; path: number[][]; distance_km: number | null; eta_min: number | null; warnings: string[]; routing_note: string }>(
      '/geospatial/route',
      { params },
    ),
  simulate: (body: Record<string, unknown>) => request<Record<string, any>>('/geospatial/simulate', { body }),
  risk: (id: number) =>
    request<{ items: import('./types').RiskAssessment[]; total: number; model_note: string }>('/risk', { params: { scenario_id: id } }),
  recommendations: (id: number) =>
    request<{ items: import('./types').Recommendation[]; total: number }>('/recommendations', { params: { scenario_id: id } }),
  decide: (recId: number, decision: 'approved' | 'rejected', note: string) =>
    request<import('./types').Recommendation>(`/recommendations/${recId}/decision`, { body: { decision, note } }),
  resources: (id: number) =>
    request<{
      resources: import('./types').EmergencyResource[]
      facilities: import('./types').Facility[]
      summary: Record<string, number>
    }>('/resources', { params: { scenario_id: id } }),
  updateResource: (resourceId: number, body: { status?: string; units_available?: number }) =>
    request(`/resources/${resourceId}`, { method: 'PATCH', body }),
  agentsStatus: () =>
    request<{
      engine: string
      llm: { configured: boolean; mode: string; note: string; model: string }
      agents: { nodes: { id: string; label: string; kind: string }[]; edges: { from: string; to: string }[] }
      notes: string
    }>('/agents/status'),
  agentRuns: (id: number) => request<{ items: import('./types').AgentRun[] }>('/agents/runs', { params: { scenario_id: id } }),
  agentRun: (runId: number) => request<import('./types').AgentRun>(`/agents/runs/${runId}`),
  runAgents: (scenarioId: number, objective = '') =>
    request<import('./types').AgentRun>('/agents/runs', { body: { objective }, params: { scenario_id: scenarioId } }),
  evaluation: (id: number) => request<import('./types').Evaluation>('/evaluation', { params: { scenario_id: id } }),
  systemStatus: () => request<import('./types').SystemStatus>('/system/status'),
  audit: (limit = 100) => request<{ items: { id: number; action: string; actor: string; detail: string; at: string }[] }>('/system/audit', { params: { limit } }),
  settings: () =>
    request<{
      settings: { key: string; value: unknown; description: string }[]
      environment: Record<string, unknown>
      editable: boolean
    }>('/system/settings'),
  updateSetting: (key: string, value: unknown) => request(`/system/settings`, { method: 'PUT', body: { key, value } }),
  capabilities: () => request<Record<string, string[]>>('/system/capabilities'),
}
