import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, Gauge, Route as RouteIcon, ShieldCheck, Sliders, XCircle } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { Recommendation, RiskAssessment } from '../lib/types'
import { Card, CardHeader, Empty, ErrorNotice, Loading, Modal, Notice, PriorityBadge, Stat, StatusBadge } from '../components/ui'

const FACTOR_LABELS: Record<string, string> = {
  people_exposure: 'People exposure',
  damage_severity: 'Damage severity',
  flood_exposure: 'Flood exposure',
  access_deficit: 'Access deficit',
  facility_isolation: 'Facility isolation',
  infrastructure_loss: 'Infrastructure loss',
}

export function ResponsePlannerPage() {
  const { scenario, notify, can } = useApp()
  const [risks, setRisks] = useState<RiskAssessment[]>([])
  const [recommendations, setRecommendations] = useState<Recommendation[]>([])
  const [modelNote, setModelNote] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [deciding, setDeciding] = useState<Recommendation | null>(null)
  const [decisionNote, setDecisionNote] = useState('')
  const [simulation, setSimulation] = useState<Record<string, any> | null>(null)
  const [simBusy, setSimBusy] = useState(false)
  const [overrides, setOverrides] = useState({ additional_teams: 2, population_multiplier: 1.2, close_road_segment_ids: '', reopen_road_segment_ids: '' })
  const [expandedRisk, setExpandedRisk] = useState<number | null>(null)

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [risk, recs] = await Promise.all([api.risk(scenario.id), api.recommendations(scenario.id)])
      setRisks(risk.items)
      setModelNote(risk.model_note)
      setRecommendations(recs.items)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load planning data')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  const decide = async (decision: 'approved' | 'rejected') => {
    if (!deciding) return
    try {
      await api.decide(deciding.id, decision, decisionNote)
      notify(`Proposal ${decision}.`, 'success')
      setDeciding(null)
      setDecisionNote('')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Decision failed', 'error')
    }
  }

  const runSimulation = async () => {
    if (!scenario) return
    setSimBusy(true)
    try {
      const parse = (value: string) =>
        value
          .split(',')
          .map((part) => Number(part.trim()))
          .filter((n) => Number.isFinite(n) && n > 0)
      const result = await api.simulate({
        scenario_id: scenario.id,
        additional_teams: overrides.additional_teams,
        population_multiplier: overrides.population_multiplier,
        close_road_segment_ids: parse(overrides.close_road_segment_ids),
        reopen_road_segment_ids: parse(overrides.reopen_road_segment_ids),
      })
      setSimulation(result)
      notify('What-if simulation computed. No records were modified.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Simulation failed', 'error')
    } finally {
      setSimBusy(false)
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading response planner" />
  if (error) return <ErrorNotice message={error} onRetry={load} />

  const proposed = recommendations.filter((r) => r.status === 'proposed')
  const approved = recommendations.filter((r) => r.status === 'approved')

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Emergency response planner</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Priority ranking with a documented, weighted score, followed by resource allocation over passable routes. Every
            deployment is a proposal requiring authorised human approval.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="chip border-amber-600/30 bg-amber-100 text-amber-600">proposal mode</span>
        </div>
      </div>

      <Card className="card-pad">
        <div className="grid gap-4 sm:grid-cols-4">
          <Stat label="Ranked zones" value={risks.length} note="Explainable scoring" />
          <Stat label="Critical / high" value={risks.filter((r) => ['critical', 'high'].includes(r.priority)).length} tone="danger" />
          <Stat label="Proposed deployments" value={proposed.length} tone="amber" />
          <Stat label="Approved deployments" value={approved.length} tone="emerald" />
        </div>
        <p className="mt-4 border-t border-line pt-3 text-[11px] leading-relaxed text-ink-400">{modelNote}</p>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[1.05fr_1fr]">
        <Card>
          <CardHeader title="Risk ranking" subtitle="Click a zone to see factor contributions" icon={<Gauge className="h-4 w-4" />} />
          {risks.length === 0 ? (
            <Empty title="No risk assessments" hint="Run the AI agents to score affected zones." />
          ) : (
            <ul className="divide-y divide-line/70">
              {risks.map((risk) => (
                <li key={risk.id}>
                  <button
                    type="button"
                    onClick={() => setExpandedRisk(expandedRisk === risk.id ? null : risk.id)}
                    className="w-full px-4 py-3 text-left hover:bg-canvas"
                    aria-expanded={expandedRisk === risk.id}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-semibold text-ink-900">{risk.location_name}</p>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="font-display text-sm font-semibold text-ink-900">{risk.score}</span>
                        <PriorityBadge priority={risk.priority} />
                      </div>
                    </div>
                    <p className="mt-1 text-[11px] leading-relaxed text-ink-500">{risk.explanation}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] text-ink-400">
                      <span>{risk.people_estimate} people (lower bound)</span>
                      <span>·</span>
                      <span>confidence factor {risk.factors.confidence_factor}</span>
                    </div>
                  </button>
                  {expandedRisk === risk.id && (
                    <div className="space-y-2 border-t border-line/70 bg-canvas/60 px-4 py-3">
                      {risk.factors.contributions.map((contribution) => (
                        <div key={contribution.factor}>
                          <div className="flex items-center justify-between text-[10px] text-ink-500">
                            <span>
                              {FACTOR_LABELS[contribution.factor] ?? contribution.factor} · weight {contribution.weight}
                            </span>
                            <span className="font-mono">{contribution.weighted_points} pts</span>
                          </div>
                          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line">
                            <div
                              className="h-full rounded-full bg-teal-500"
                              style={{ width: `${Math.min(100, contribution.normalised_value * 100)}%` }}
                            />
                          </div>
                          <p className="mt-0.5 text-[10px] text-ink-400">{contribution.reason}</p>
                        </div>
                      ))}
                      <p className="text-[10px] leading-relaxed text-amber-600">{risk.uncertainty}</p>
                      {risk.evidence_refs.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {risk.evidence_refs.slice(0, 6).map((ref, index) => (
                            <span key={index} className="chip border-line bg-white text-ink-500">
                              {ref.kind}:{ref.id}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Deployment proposals" subtitle="Assignment, route and reasoning" icon={<RouteIcon className="h-4 w-4" />} />
            {recommendations.length === 0 ? (
              <Empty title="No deployment proposals" hint="Run the agents so the response planner can allocate resources." />
            ) : (
              <ul className="divide-y divide-line/70">
                {recommendations.map((rec) => (
                  <li key={rec.id} className="px-4 py-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-ink-900">
                        {rec.team_name} <span className="text-ink-300">→</span> {rec.destination_name}
                      </p>
                      <div className="flex items-center gap-1.5">
                        <PriorityBadge priority={rec.priority} />
                        <StatusBadge status={rec.status} />
                      </div>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-3 text-[10px] text-ink-400">
                      <span>{rec.distance_km} km</span>
                      <span>ETA {rec.eta_min} min</span>
                      <span>route: {rec.route_source.replace(/_/g, ' ')}</span>
                      <span>confidence {rec.confidence.toFixed(2)}</span>
                    </div>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-ink-500">{rec.reason}</p>
                    <p className="mt-1 text-[10px] leading-relaxed text-ink-300">{rec.limitations}</p>
                    {rec.status === 'proposed' && (
                      <div className="mt-2 flex gap-1.5">
                        <button type="button" onClick={() => setDeciding(rec)} disabled={!can('approve')} className="btn-primary btn-sm">
                          <CheckCircle2 className="h-3 w-3" /> {can('approve') ? 'Approve' : 'Needs coordinator'}
                        </button>
                        <button type="button" onClick={() => setDeciding(rec)} disabled={!can('approve')} className="btn-ghost btn-sm">
                          <XCircle className="h-3 w-3" /> Reject
                        </button>
                      </div>
                    )}
                    {rec.status !== 'proposed' && rec.decision_note && (
                      <p className="mt-1.5 rounded-lg bg-canvas px-2 py-1 text-[10px] text-ink-500">Decision note: {rec.decision_note}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader title="What-if simulation" subtitle="Change assumptions; nothing is persisted" icon={<Sliders className="h-4 w-4" />} />
            <div className="card-pad space-y-3">
              <label className="block text-[11px] text-ink-500">
                Additional surge teams: <span className="font-mono text-ink-800">{overrides.additional_teams}</span>
                <input
                  type="range"
                  min={0}
                  max={8}
                  value={overrides.additional_teams}
                  onChange={(event) => setOverrides({ ...overrides, additional_teams: Number(event.target.value) })}
                  className="mt-1 w-full accent-teal-600"
                />
              </label>
              <label className="block text-[11px] text-ink-500">
                Population multiplier: <span className="font-mono text-ink-800">{overrides.population_multiplier.toFixed(1)}×</span>
                <input
                  type="range"
                  min={0.5}
                  max={3}
                  step={0.1}
                  value={overrides.population_multiplier}
                  onChange={(event) => setOverrides({ ...overrides, population_multiplier: Number(event.target.value) })}
                  className="mt-1 w-full accent-teal-600"
                />
              </label>
              <div className="grid grid-cols-2 gap-2">
                <label className="text-[11px] text-ink-500">
                  Close road IDs
                  <input
                    className="input mt-1 py-1.5 text-xs"
                    placeholder="e.g. 2,5"
                    value={overrides.close_road_segment_ids}
                    onChange={(event) => setOverrides({ ...overrides, close_road_segment_ids: event.target.value })}
                  />
                </label>
                <label className="text-[11px] text-ink-500">
                  Reopen road IDs
                  <input
                    className="input mt-1 py-1.5 text-xs"
                    placeholder="e.g. 1"
                    value={overrides.reopen_road_segment_ids}
                    onChange={(event) => setOverrides({ ...overrides, reopen_road_segment_ids: event.target.value })}
                  />
                </label>
              </div>
              <button type="button" onClick={runSimulation} disabled={simBusy || !can('plan')} className="btn-ghost w-full btn-sm">
                {simBusy ? 'Simulating…' : 'Run simulation'}
              </button>

              {simulation && (
                <div className="space-y-2 rounded-xl border border-line bg-canvas px-3 py-2.5 text-[11px]">
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <p className="label">Baseline</p>
                      <p className="text-ink-700">
                        {simulation.baseline.zones_served} served · {simulation.baseline.zones_unserved} unserved
                      </p>
                      <p className="text-ink-400">mean ETA {simulation.baseline.mean_eta_min} min</p>
                    </div>
                    <div>
                      <p className="label">Simulated</p>
                      <p className="text-ink-900">
                        {simulation.simulated.zones_served} served · {simulation.simulated.zones_unserved} unserved
                      </p>
                      <p className="text-ink-400">mean ETA {simulation.simulated.mean_eta_min} min</p>
                    </div>
                  </div>
                  <p className="text-[10px] text-ink-400">{simulation.note}</p>
                </div>
              )}
            </div>
          </Card>
        </div>
      </div>

      <Modal
        open={Boolean(deciding)}
        onClose={() => setDeciding(null)}
        title="Record deployment decision"
        footer={
          <>
            <button type="button" className="btn-ghost btn-sm" onClick={() => setDeciding(null)}>
              Cancel
            </button>
            <button type="button" className="btn-danger btn-sm" onClick={() => decide('rejected')}>
              Reject
            </button>
            <button type="button" className="btn-primary btn-sm" onClick={() => decide('approved')}>
              Approve
            </button>
          </>
        }
      >
        {deciding && (
          <div className="space-y-3">
            <div className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] text-ink-600">
              <p className="font-medium text-ink-900">
                {deciding.team_name} → {deciding.destination_name}
              </p>
              <p>
                {deciding.distance_km} km · ETA {deciding.eta_min} min · {deciding.priority} priority
              </p>
            </div>
            <p className="text-[11px] leading-relaxed text-ink-500">
              Approving marks the proposal authorised and reserves the resource. Decisions are final, recorded in the audit
              trail, and never dispatch real emergency services automatically.
            </p>
            <label className="block">
              <span className="label">Decision note</span>
              <textarea className="input mt-1.5 text-xs" rows={3} value={decisionNote} onChange={(event) => setDecisionNote(event.target.value)} />
            </label>
          </div>
        )}
      </Modal>

      <div className="flex items-start gap-2 rounded-xl border border-line bg-white px-4 py-3 text-[11px] leading-relaxed text-ink-400">
        <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
        The allocator matches capability to severity, prefers nearer reachable teams, and refuses to route through flooded or
        blocked segments. Zones without a passable route are listed as requiring aerial or waterborne access.
      </div>
    </div>
  )
}
