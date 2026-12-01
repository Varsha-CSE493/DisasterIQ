export type Role = 'administrator' | 'disaster_analyst' | 'response_coordinator' | 'read_only_evaluator'

export interface User {
  id: number
  email: string
  name: string
  role: Role
  organisation: string
  role_label: string
}

export interface LoginResponse {
  access_token: string
  expires_at: string
  user: User
  permissions: string[]
}

export interface Scenario {
  id: number
  code: string
  name: string
  disaster_type: string
  region: string
  status: string
  severity: string
  description: string
  center_lat: number
  center_lon: number
  bbox: number[]
  area_km2: number
  affected_population_estimate: number
  is_demo: boolean
  data_classification: string
  started_at: string
  meta: Record<string, unknown>
  detections?: number
  urgent_zones?: number
}

export interface Overview {
  scenario: Scenario
  kpis: {
    affected_area_km2: number
    people_detected: number
    vehicles_detected: number
    buildings_total: number
    buildings_assessed: number
    damaged_infrastructure: number
    high_priority_locations: number
    resources_available: number
    resources_total: number
    detections_total: number
    georeferenced_detections: number
    georef_coverage: number
    media_assets: number
  }
  dataset: null | {
    clusters: number
    population_exposure: {
      available: boolean
      estimate: number | null
      method: string
      note: string
      density_per_km2?: number
      area_km2?: number
    }
  }
  processing: {
    queued: number
    running: number
    completed: number
    failed: number
    last_sync: string | null
    latest_job: JobSummary | null
  }
  agents: {
    status: string
    latest_run: null | {
      id: number
      status: string
      engine: string
      finished_at: string | null
      duration_ms: number | null
      headline: string
      steps: number
    }
    runs_total: number
  }
  charts: {
    damage_distribution: { key: string; label: string; count: number }[]
    priority_distribution: { key: string; label: string; count: number }[]
    detection_trend: { date: string; person: number; vehicle: number }[]
  }
  recent_recommendations: {
    id: number
    team: string
    destination: string
    priority: string
    eta_min: number
    status: string
    reason: string
  }[]
  activity: { id: number; action: string; actor: string; detail: string; at: string }[]
  data_quality_alerts: { level: string; text: string }[]
}

export interface JobSummary {
  id: number
  kind: string
  status: string
  progress: number
  message: string
  error: string | null
  duration_ms: number | null
  finished_at: string | null
}

export interface Job extends JobSummary {
  scenario_id: number
  media_id: number | null
  params: Record<string, unknown>
  result: Record<string, any>
  created_at: string
  started_at: string | null
}

export interface MediaAsset {
  id: number
  scenario_id: number
  source_id: number
  name: string
  kind: string
  mime_type: string
  size_bytes: number
  status: string
  error: string | null
  sha256: string
  created_at: string
  meta: Record<string, any>
  warnings: string[]
  url: string
  annotated_url: string | null
}

export interface DataSource {
  id: number
  name: string
  kind: string
  provider: string
  is_simulated: boolean
  provenance: string
  captured_at: string | null
  media_count: number
  media: MediaAsset[]
}

export interface Detection {
  id: number
  media_id: number
  class_name: string
  confidence: number
  bbox: number[]
  frame_index: number | null
  video_time_s: number | null
  track_id: number | null
  detection_source: string
  model_name: string
  review_status: string
  geo: null | {
    lat: number
    lon: number
    uncertainty_m: number
    method: string
    validation_status: string
    altitude_agl_m: number
    notes: string
  }
}

export interface DamageAssessment {
  id: number
  feature_type: string
  feature_ref: string
  severity_class: string
  severity_label: string
  confidence: number
  method: string
  evidence: {
    change_score?: number
    flood_coverage?: number
    texture_drop?: number
    statements?: string[]
    feature_name?: string
  }
  lat: number | null
  lon: number | null
  area_m2: number
  uncertainty: string
  source: string
  human_label: string | null
  review_note: string | null
  reviewed_at: string | null
  job_id: number | null
}

export type Geometry =
  | { type: 'Point'; coordinates: [number, number] }
  | { type: 'LineString'; coordinates: [number, number][] }
  | { type: 'Polygon'; coordinates: [number, number][][] }
  | { type: 'MultiPolygon'; coordinates: [number, number][][][] }

export interface Feature {
  type: 'Feature'
  geometry: Geometry
  properties: Record<string, any>
}

export interface FeatureCollection {
  type: 'FeatureCollection'
  features: Feature[]
}

export interface MapLayers {
  scenario: { id: number; name: string; center: [number, number]; bbox: number[]; is_demo: boolean }
  layers: Record<string, FeatureCollection>
  counts: Record<string, number>
  legend: {
    road_status: Record<string, string>
    priority: Record<string, string>
  }
}

export interface AgentStep {
  id: number
  agent_name: string
  role: string
  status: string
  sequence: number
  summary: string
  output: Record<string, any>
  evidence: { kind: string; id: number | string; label: string; detail?: string }[]
  tool_calls: { tool: string; args: Record<string, unknown>; result: string }[]
  confidence: number
  duration_ms: number | null
  error: string | null
}

export interface AgentRun {
  id: number
  scenario_id: number
  status: string
  engine: string
  objective: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  headline: string
  key_findings: { text: string; evidence_ids: string[] }[]
  recommended_actions: { text: string; evidence_ids: string[]; priority?: string }[]
  verification_requests: string[]
  limitations: string[]
  validation: { name: string; passed: boolean; detail: string }[]
  conflicts: {
    severity: string
    type: string
    description: string
    resolution: string
    agents: string[]
  }[]
  priority_counts: Record<string, number>
  narrative_source: string
  steps: AgentStep[]
}

export interface RiskAssessment {
  id: number
  location_name: string
  cluster_ref: string
  lat: number
  lon: number
  score: number
  priority: string
  factors: {
    contributions: {
      factor: string
      weight: number
      normalised_value: number
      weighted_points: number
      reason: string
    }[]
    weights: Record<string, number>
    confidence_factor: number
    severity_class?: string
    accessibility?: number
  }
  explanation: string
  evidence_refs: { kind: string; id: number | string; label: string }[]
  uncertainty: string
  people_estimate: number
  run_id: number | null
}

export interface Recommendation {
  id: number
  team_name: string
  resource_type: string
  destination_name: string
  lat: number
  lon: number
  route: { path?: number[][]; source?: string; warnings?: string[] }
  distance_km: number
  eta_min: number
  route_source: string
  reason: string
  limitations: string
  confidence: number
  priority: string
  status: 'proposed' | 'approved' | 'rejected'
  decided_at: string | null
  decision_note: string | null
  proposal_only: boolean
}

export interface EmergencyResource {
  id: number
  name: string
  resource_type: string
  capability: string
  capacity: number
  units_available: number
  status: string
  lat: number
  lon: number
  eta_note: string
}

export interface Facility {
  id: number
  name: string
  facility_type: string
  lat: number
  lon: number
  capacity: number
  occupancy: number
  status: string
  contact: string
}

export interface GeorefPoint {
  id: number
  detection_id: number
  class_name: string
  confidence: number
  lat: number
  lon: number
  uncertainty_m: number
  altitude_agl_m: number
  ground_elevation_m: number
  method: string
  validation_status: string
  notes: string
  frame_index: number | null
}

export interface Evaluation {
  scenario: { id: number; name: string; is_demo: boolean }
  georeferencing: {
    count: number
    mean_error_m: number | null
    median_error_m: number | null
    max_error_m: number | null
    rmse_m: number | null
    within_10m_ratio: number | null
    target_achieved: boolean
    target_mean_error_m: number
    message: string
    distribution: { range: string; count: number }[]
    errors: number[]
    points: {
      label: string
      ground_truth: { lat: number; lon: number; accuracy_m: number }
      estimate: { lat: number; lon: number; uncertainty_m: number }
      method: string
    }[]
    validation_basis: string
    control_point_sources?: string[]
  }
  detection: {
    total: number
    by_class: Record<string, number>
    detection_sources: Record<string, number>
    confidence: { mean: number | null; median: number | null; min: number | null; max: number | null; buckets: { range: string; count: number }[] }
    georeferenced: number
    georef_coverage: number | null
    uncertainty_m: { mean: number | null; median: number | null; max: number | null }
    precision_recall: { available: boolean; reason: string }
    model: {
      available: boolean
      backend: string
      model_name: string
      reason: string
      install_hint: string
      classes: string[]
      device: string
    }
  }
  latency: {
    processing: Record<string, { runs: number; mean_ms: number | null; median_ms: number | null; max_ms: number | null }>
    agents: { runs: number; mean_ms: number | null; per_agent_mean_ms: Record<string, number> }
  }
  reliability: { jobs_total: number; jobs_failed: number; success_rate: number | null }
  notes: string
}

export interface SystemStatus {
  service: {
    name: string
    version: string
    environment: string
    uptime_s: number
    python: string
    database: string
    database_ok: boolean
    storage: string
  }
  counts: Record<string, number>
  vision: {
    available: boolean
    backend: string
    model_name: string
    reason: string
    install_hint: string
    classes: string[]
    device: string
  }
  integrations: { service: string; configured: boolean; mode: string; note: string; model?: string; bucket?: string; project?: string }[]
  roles: { role: string; label: string; permissions: string[] }[]
  capabilities: Record<string, string[]>
  time: string
}

export interface SpatialAnalysis {
  clusters: {
    id: string
    label: string
    lat: number
    lon: number
    detection_count: number
    people_detected: number
    vehicles_detected: number
    severity_class: string
    severity_confidence: number
    flood_coverage: number
    accessibility: number
    blocked_road_share: number
    nearest_hospital: null | { id: number; name: string; distance_km: number }
    nearest_shelter: null | { id: number; name: string; distance_km: number }
    confidence: number
    access_warnings: string[]
    source_mix: string[]
  }[]
  detection_area_km2: number
  population_exposure: { available: boolean; estimate: number | null; method: string; note: string }
  facilities: {
    hospitals: number
    shelters: number
    shelter_capacity: number
    shelter_occupancy: number
    shelter_headroom: number
  }
  roads: { total: number; open: number; flooded: number; blocked: number; damaged: number }
  method_note: string
}
