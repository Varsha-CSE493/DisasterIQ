import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, BadgeCheck, ChevronDown, ChevronRight, GitBranch, Play, Terminal, Wand2 } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { AgentRun, AgentStep } from '../lib/types'
import { Card, CardHeader, Empty, ErrorNotice, Loading, Notice, StatusBadge, formatDateTime } from '../components/ui'

const AGENT_LAYOUT = [
  { key: 'Vision Intelligence Agent', col: 1, row: 0, short: 'Vision' },
  { key: 'Damage Assessment Agent', col: 1, row: 1, short: 'Damage' },
  { key: 'Geospatial Intelligence Agent', col: 2, row: 0, short: 'Geospatial' },
  { key: 'Accessibility Agent', col: 2, row: 1, short: 'Accessibility' },
  { key: 'Risk Prioritization Agent', col: 3, row: 0, short: 'Risk' },
  { key: 'Emergency Response Planning Agent', col: 3, row: 1, short: 'Response' },
]

export function AgentCommandPage() {
  const { scenario, notify, can } = useApp()
  const [runs, setRuns] = useState<AgentRun[]>([])
  const [run, setRun] = useState<AgentRun | null>(null)
  const [status, setStatus] = useState<{ engine: string; llm: { configured: boolean; note: string; mode: string } } | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [expanded, setExpanded] = useState<number | null>(null)

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const [list, info] = await Promise.all([api.agentRuns(scenario.id), api.agentsStatus()])
      setRuns(list.items)
      setStatus(info)
      if (list.items[0]) {
        const full = await api.agentRun(list.items[0].id)
        setRun(full)
      } else {
        setRun(null)
      }
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load agent runs')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  const execute = async () => {
    if (!scenario) return
    setBusy(true)
    try {
      const result = await api.runAgents(scenario.id, 'Operator-initiated coordination run')
      setRun(result)
      notify(`Run #${result.id} completed: ${result.steps.length} agent steps.`, 'success')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Agent run failed', 'error')
    } finally {
      setBusy(false)
    }
  }

  const selectRun = async (id: number) => {
    try {
      setRun(await api.agentRun(id))
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not load run', 'error')
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading agent command center" />
  if (error) return <ErrorNotice message={error} onRetry={load} />

  const stepFor = (name: string) => run?.steps.find((step) => step.agent_name === name)

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">AI agent command center</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Six specialist agents reason over validated records — detections, coordinates, damage evidence, road status and
            resources — and the coordinator validates outputs, resolves conflicts and records evidence references.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            className="input max-w-[200px] py-1.5 text-xs"
            value={run?.id ?? ''}
            onChange={(event) => selectRun(Number(event.target.value))}
            aria-label="Select agent run"
          >
            {runs.length === 0 && <option value="">No runs</option>}
            {runs.map((item) => (
              <option key={item.id} value={item.id}>
                Run #{item.id} · {item.status}
              </option>
            ))}
          </select>
          <button type="button" onClick={execute} disabled={busy || !can('run_agents')} className="btn-primary btn-sm">
            <Play className="h-3.5 w-3.5" /> {busy ? 'Coordinating…' : 'Run agents'}
          </button>
        </div>
      </div>

      <Notice tone={status?.llm.configured ? 'success' : 'info'}>
        <Wand2 className="mr-1 inline h-3 w-3" />
        Engine: <strong>{status?.engine.replace(/_/g, ' ')}</strong> — {status?.llm.note}
      </Notice>

      {!run ? (
        <Empty title="No agent runs yet" hint="Run the agents to generate prioritised, evidence-linked recommendations." />
      ) : (
        <>
          <Card>
            <CardHeader
              title={`Coordination workflow — run #${run.id}`}
              subtitle={`${run.status} · ${run.engine.replace(/_/g, ' ')} · ${run.duration_ms ? `${(run.duration_ms / 1000).toFixed(2)} s` : '—'} · ${formatDateTime(run.finished_at)}`}
              icon={<GitBranch className="h-4 w-4" />}
              action={<StatusBadge status={run.status} />}
            />
            <div className="overflow-x-auto p-4">
              <div className="min-w-[760px]">
                <div className="mb-3 flex items-center gap-2 rounded-xl border border-teal-600/25 bg-teal-100/40 px-3 py-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-teal-600 text-[10px] font-semibold text-white">C</span>
                  <div className="flex-1">
                    <p className="text-[11px] font-semibold text-ink-900">Central Coordinator</p>
                    <p className="text-[10px] text-ink-500">
                      dispatches tasks · validates outputs · resolves conflicts · enforces structured output
                    </p>
                  </div>
                  <span className="text-[10px] text-ink-400">{run.steps.length} steps executed</span>
                </div>

                <div className="grid grid-cols-3 gap-3">
                  {[1, 2, 3].map((col) => (
                    <div key={col} className="space-y-3">
                      {AGENT_LAYOUT.filter((agent) => agent.col === col).map((agent) => {
                        const step = stepFor(agent.key)
                        return (
                          <div
                            key={agent.key}
                            className={`rounded-xl border px-3 py-2 ${
                              step?.status === 'completed'
                                ? 'border-emerald-600/25 bg-emerald-100/40'
                                : step?.status === 'failed'
                                  ? 'border-danger-600/30 bg-danger-100/50'
                                  : 'border-line bg-canvas'
                            }`}
                          >
                            <div className="flex items-center justify-between">
                              <p className="text-[11px] font-semibold text-ink-900">{agent.short}</p>
                              {step ? <StatusBadge status={step.status} /> : <span className="text-[10px] text-ink-300">pending</span>}
                            </div>
                            <p className="mt-1 line-clamp-2 text-[10px] leading-snug text-ink-500">{step?.summary ?? 'Not executed'}</p>
                            {step && (
                              <div className="mt-1 flex items-center justify-between text-[10px] text-ink-400">
                                <span>conf {step.confidence.toFixed(2)}</span>
                                <span>{step.duration_ms ? `${(step.duration_ms / 1000).toFixed(2)}s` : ''}</span>
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  ))}
                </div>

                <div className="mt-3 flex items-center justify-between rounded-xl border border-amber-600/30 bg-amber-100/40 px-3 py-2">
                  <p className="text-[11px] font-medium text-ink-900">Human approval gate</p>
                  <p className="text-[10px] text-ink-500">
                    {run.recommended_actions.length} recommended actions await an authorised coordinator
                  </p>
                </div>
              </div>
            </div>
          </Card>

          <div className="grid gap-5 xl:grid-cols-[1.15fr_1fr]">
            <Card>
              <CardHeader title="Coordinator output" subtitle={run.narrative_source.replace(/_/g, ' ')} icon={<BadgeCheck className="h-4 w-4" />} />
              <div className="card-pad space-y-4">
                <p className="rounded-xl border border-line bg-canvas px-3 py-2.5 text-xs leading-relaxed text-ink-700">{run.headline}</p>

                <div>
                  <p className="label mb-1.5">Key findings</p>
                  <ul className="space-y-1.5">
                    {run.key_findings.map((finding, index) => (
                      <li key={index} className="text-[11px] leading-relaxed text-ink-600">
                        • {finding.text}
                        <span className="ml-1 text-[10px] text-ink-300">
                          [{finding.evidence_ids.join(', ') || 'no refs'}]
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div>
                  <p className="label mb-1.5">Recommended actions (proposals)</p>
                  <ul className="space-y-1.5">
                    {run.recommended_actions.map((action, index) => (
                      <li key={index} className="rounded-lg border border-line bg-white px-2.5 py-1.5 text-[11px] leading-relaxed text-ink-600">
                        <span className="mr-1 font-medium uppercase text-[9px] tracking-wide text-teal-600">{action.priority ?? 'action'}</span>
                        {action.text}
                        <span className="ml-1 text-[10px] text-ink-300">[{action.evidence_ids.join(', ') || 'no refs'}]</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div>
                  <p className="label mb-1.5">Verification requests</p>
                  <ul className="space-y-1 text-[11px] text-ink-600">
                    {run.verification_requests.map((request, index) => (
                      <li key={index}>• {request}</li>
                    ))}
                  </ul>
                </div>

                <div className="rounded-xl border border-line bg-canvas px-3 py-2">
                  <p className="label mb-1.5">Limitations</p>
                  <ul className="space-y-1 text-[10px] leading-relaxed text-ink-500">
                    {run.limitations.map((limit, index) => (
                      <li key={index}>• {limit}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </Card>

            <div className="space-y-5">
              <Card>
                <CardHeader title="Validation & conflicts" subtitle="Coordinator cross-checks" icon={<AlertTriangle className="h-4 w-4" />} />
                <div className="card-pad space-y-3">
                  <ul className="space-y-1.5">
                    {run.validation.map((check) => (
                      <li key={check.name} className="flex items-start gap-2 text-[11px]">
                        <span className={`mt-0.5 h-3.5 w-3.5 shrink-0 rounded-full ${check.passed ? 'bg-emerald-600' : 'bg-danger-600'}`} />
                        <span>
                          <span className="text-ink-800">{check.name}</span>
                          <span className="block text-[10px] text-ink-400">{check.detail}</span>
                        </span>
                      </li>
                    ))}
                  </ul>

                  <div className="border-t border-line pt-2">
                    <p className="label mb-1.5">Conflicts / evidence gaps</p>
                    {run.conflicts.length === 0 ? (
                      <p className="text-[11px] text-emerald-600">No conflicts detected between agent conclusions.</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {run.conflicts.map((conflict, index) => (
                          <li key={index} className="rounded-lg border border-amber-600/25 bg-amber-100/40 px-2.5 py-1.5">
                            <p className="text-[10px] font-semibold uppercase tracking-wide text-amber-600">
                              {conflict.severity} · {conflict.type.replace(/_/g, ' ')}
                            </p>
                            <p className="text-[11px] leading-relaxed text-ink-700">{conflict.description}</p>
                            <p className="mt-0.5 text-[10px] text-ink-500">Resolution: {conflict.resolution}</p>
                            <p className="text-[10px] text-ink-300">{conflict.agents.join(' · ')}</p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </Card>

              <Card>
                <CardHeader title="Run history" subtitle="Execution timestamps and durations" />
                <ul className="max-h-[240px] divide-y divide-line/70 overflow-y-auto scroll-thin">
                  {runs.map((item) => (
                    <li key={item.id}>
                      <button
                        type="button"
                        onClick={() => selectRun(item.id)}
                        className={`flex w-full items-center justify-between gap-2 px-4 py-2 text-left text-[11px] hover:bg-canvas ${run.id === item.id ? 'bg-canvas' : ''}`}
                      >
                        <span>
                          <span className="font-medium text-ink-800">Run #{item.id}</span>
                          <span className="ml-1.5 text-ink-400">{item.engine.replace(/_/g, ' ')}</span>
                        </span>
                        <span className="flex items-center gap-2">
                          <span className="text-ink-400">{item.duration_ms ? `${(item.duration_ms / 1000).toFixed(1)}s` : '—'}</span>
                          <StatusBadge status={item.status} />
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>
          </div>

          <Card>
            <CardHeader title="Agent step detail" subtitle="Structured output, evidence and tool invocations" icon={<Terminal className="h-4 w-4" />} />
            <ul className="divide-y divide-line/70">
              {run.steps.map((step: AgentStep) => (
                <li key={step.id}>
                  <button
                    type="button"
                    onClick={() => setExpanded(expanded === step.id ? null : step.id)}
                    className="flex w-full items-start justify-between gap-3 px-4 py-3 text-left hover:bg-canvas"
                    aria-expanded={expanded === step.id}
                  >
                    <span className="flex min-w-0 items-start gap-2">
                      {expanded === step.id ? <ChevronDown className="mt-0.5 h-4 w-4 text-ink-300" /> : <ChevronRight className="mt-0.5 h-4 w-4 text-ink-300" />}
                      <span className="min-w-0">
                        <span className="block text-xs font-semibold text-ink-900">
                          {step.sequence}. {step.agent_name}
                        </span>
                        <span className="block truncate text-[11px] text-ink-500">{step.summary}</span>
                      </span>
                    </span>
                    <span className="flex shrink-0 items-center gap-2">
                      <span className="text-[10px] text-ink-400">conf {step.confidence.toFixed(2)}</span>
                      <StatusBadge status={step.status} />
                    </span>
                  </button>
                  {expanded === step.id && (
                    <div className="space-y-3 border-t border-line/70 bg-canvas/60 px-4 py-3">
                      <p className="text-[11px] text-ink-500">{step.role}</p>
                      {step.tool_calls.length > 0 && (
                        <div>
                          <p className="label mb-1">Tool invocations</p>
                          <ul className="space-y-1">
                            {step.tool_calls.map((call, index) => (
                              <li key={index} className="font-mono text-[10px] text-ink-600">
                                {call.tool}({JSON.stringify(call.args)}) → {call.result}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {step.evidence.length > 0 && (
                        <div>
                          <p className="label mb-1">Evidence references</p>
                          <div className="flex flex-wrap gap-1">
                            {step.evidence.slice(0, 12).map((item, index) => (
                              <span key={index} className="chip border-line bg-white text-ink-500">
                                {item.kind}:{item.id} · {item.label}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                      <details className="rounded-lg border border-line bg-white px-2.5 py-1.5">
                        <summary className="cursor-pointer text-[11px] font-medium text-ink-700">Structured output (JSON)</summary>
                        <pre className="mt-1 max-h-64 overflow-auto text-[10px] leading-relaxed text-ink-500 scroll-thin">
                          {JSON.stringify(step.output, null, 2)}
                        </pre>
                      </details>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}
    </div>
  )
}
