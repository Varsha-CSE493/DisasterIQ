import { useCallback, useEffect, useState } from 'react'
import { Database, KeyRound, ScrollText, Server, ShieldCheck, SlidersHorizontal } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { SystemStatus } from '../lib/types'
import { Card, CardHeader, ErrorNotice, Loading, Notice, Stat, StatusBadge, formatDateTime } from '../components/ui'

const CAPABILITY_NOTES: Record<string, string> = {
  implemented: 'Working in this build and verifiable in the UI or API.',
  optional: 'Implemented behind a credential or extra dependency; degrades with an explicit message.',
  not_claimed: 'Deliberately out of scope — listed so the boundary is explicit.',
}

export function SettingsPage() {
  const { user, notify, can } = useApp()
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [settings, setSettings] = useState<{ key: string; value: unknown; description: string }[]>([])
  const [editable, setEditable] = useState(false)
  const [audit, setAudit] = useState<{ id: number; action: string; actor: string; detail: string; at: string }[]>([])
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [systemStatus, settingData, auditData] = await Promise.all([api.systemStatus(), api.settings(), api.audit(60)])
      setStatus(systemStatus)
      setSettings(settingData.settings)
      setEditable(settingData.editable)
      setAudit(auditData.items)
      setDrafts(
        Object.fromEntries(settingData.settings.map((setting) => [setting.key, JSON.stringify(setting.value)])),
      )
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load system settings')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const save = async (key: string) => {
    setSaving(key)
    try {
      const raw = drafts[key]
      let parsed: unknown
      try {
        parsed = JSON.parse(raw)
      } catch {
        parsed = raw
      }
      await api.updateSetting(key, parsed)
      notify(`Setting "${key}" updated.`, 'success')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Update failed', 'error')
    } finally {
      setSaving('')
    }
  }

  if (loading) return <Loading label="Loading settings" />
  if (error) return <ErrorNotice message={error} onRetry={load} />
  if (!status) return null

  const uptime = `${Math.floor(status.service.uptime_s / 3600)}h ${Math.floor((status.service.uptime_s % 3600) / 60)}m`

  return (
    <div className="space-y-5">
      <div>
        <h1 className="font-display text-xl font-semibold text-ink-900">Settings</h1>
        <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
          Service health, integration state, role permissions, audited system settings and the honest capability matrix.
        </p>
      </div>

      <Card>
        <CardHeader
          title="Service status"
          subtitle={`${status.service.name} ${status.service.version} · ${status.service.environment} · ${status.time}`}
          icon={<Server className="h-4 w-4" />}
          action={<StatusBadge status={status.service.database_ok ? 'operational' : 'failed'} />}
        />
        <div className="card-pad">
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Uptime" value={uptime} />
            <Stat label="Python" value={<span className="text-sm">{status.service.python}</span>} />
            <Stat label="Database" value={<span className="text-sm">{status.service.database}</span>} tone={status.service.database_ok ? 'emerald' : 'danger'} />
            <Stat label="Storage" value={<span className="text-sm">{status.service.storage}</span>} />
            <Stat label="Scenarios" value={status.counts.scenarios ?? 0} />
            <Stat label="Users" value={status.counts.users ?? 0} />
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3 border-t border-line pt-3 text-[11px] text-ink-500 sm:grid-cols-4 lg:grid-cols-8">
            {['media_assets', 'detections', 'geolocations', 'damage_assessments', 'agent_runs', 'risks', 'recommendations', 'audit_events'].map((key) => (
              <div key={key}>
                <p className="text-[10px] uppercase tracking-wide text-ink-300">{key.replace(/_/g, ' ')}</p>
                <p className="font-medium text-ink-800">{status.counts[key] ?? 0}</p>
              </div>
            ))}
          </div>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Integrations" subtitle="Configured state, not aspiration" icon={<KeyRound className="h-4 w-4" />} />
          <ul className="divide-y divide-line/70">
            {status.integrations.map((integration) => (
              <li key={integration.service} className="flex items-start justify-between gap-3 px-4 py-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium capitalize text-ink-900">{integration.service.replace(/_/g, ' ')}</p>
                  <p className="text-[10px] leading-relaxed text-ink-400">{integration.note}</p>
                  {integration.model && <p className="text-[10px] text-ink-300">model {integration.model}</p>}
                  {integration.project && <p className="text-[10px] text-ink-300">project {integration.project}</p>}
                </div>
                <span
                  className={`chip shrink-0 ${
                    integration.configured
                      ? 'border-emerald-600/25 bg-emerald-100 text-emerald-600'
                      : 'border-line-strong bg-canvas text-ink-500'
                  }`}
                >
                  {integration.configured ? integration.mode : 'not configured'}
                </span>
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <CardHeader title="Vision stack" subtitle="Detector availability" icon={<Database className="h-4 w-4" />} />
          <div className="card-pad space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Backend</span>
              <span className="font-medium text-ink-900">{status.vision.backend.replace(/_/g, ' ')}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Model</span>
              <span>{status.vision.model_name}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Device</span>
              <span>{status.vision.device}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-500">Classes</span>
              <span className="text-[10px] text-ink-400">{status.vision.classes.join(', ')}</span>
            </div>
            <p className="rounded-xl border border-line bg-canvas px-3 py-2 text-[11px] leading-relaxed text-ink-500">{status.vision.reason}</p>
            {!status.vision.available && (
              <p className="rounded-xl border border-amber-600/30 bg-amber-100/50 px-3 py-2 font-mono text-[10px] leading-relaxed text-amber-600">
                {status.vision.install_hint}
              </p>
            )}
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Capability matrix" subtitle="What is implemented, optional, and explicitly not claimed" icon={<ShieldCheck className="h-4 w-4" />} />
        <div className="card-pad grid gap-4 md:grid-cols-3">
          {Object.entries(status.capabilities).map(([bucket, items]) => (
            <div key={bucket}>
              <p className="label mb-1">{bucket.replace(/_/g, ' ')}</p>
              <p className="mb-2 text-[10px] leading-relaxed text-ink-300">{CAPABILITY_NOTES[bucket]}</p>
              <ul className="space-y-1">
                {items.map((item) => (
                  <li key={item} className="text-[11px] leading-relaxed text-ink-600">
                    • {item}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[1.15fr_1fr]">
        <Card>
          <CardHeader
            title="System settings"
            subtitle={editable ? 'Changes are validated, stored and audited' : 'Read-only for your role'}
            icon={<SlidersHorizontal className="h-4 w-4" />}
          />
          <div className="card-pad space-y-3">
            {settings.map((setting) => (
              <div key={setting.key} className="rounded-xl border border-line bg-canvas px-3 py-2">
                <p className="text-[11px] font-medium text-ink-900">{setting.key}</p>
                <p className="text-[10px] leading-relaxed text-ink-400">{setting.description}</p>
                <div className="mt-1.5 flex gap-1.5">
                  <input
                    className="input py-1 text-[11px]"
                    value={drafts[setting.key] ?? ''}
                    disabled={!can('manage_settings')}
                    onChange={(event) => setDrafts({ ...drafts, [setting.key]: event.target.value })}
                  />
                  <button
                    type="button"
                    className="btn-ghost btn-sm"
                    disabled={!can('manage_settings') || saving === setting.key}
                    onClick={() => save(setting.key)}
                  >
                    Save
                  </button>
                </div>
              </div>
            ))}
            {settings.length === 0 && <p className="text-xs text-ink-400">No runtime settings exposed.</p>}
            {!can('manage_settings') && <Notice tone="info">Administrator role required to modify settings.</Notice>}
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Role permissions" subtitle="Server-enforced RBAC" icon={<ShieldCheck className="h-4 w-4" />} />
            <div className="max-h-[320px] space-y-2 overflow-y-auto p-4 scroll-thin">
              {status.roles.map((role) => (
                <div key={role.role} className="rounded-xl border border-line bg-canvas px-3 py-2">
                  <p className="text-[11px] font-medium text-ink-900">
                    {role.label} {user?.role === role.role && <span className="text-[10px] text-teal-600">(you)</span>}
                  </p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {role.permissions.map((permission) => (
                      <span key={permission} className="chip border-line bg-white text-[10px] text-ink-500">
                        {permission.replace(/_/g, ' ')}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader title="Audit trail" subtitle="Append-only record of security-relevant actions" icon={<ScrollText className="h-4 w-4" />} />
        <div className="table-wrap m-4 max-h-[420px] overflow-y-auto scroll-thin">
          <table className="tbl">
            <thead>
              <tr>
                <th>Time</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {audit.map((event) => (
                <tr key={event.id}>
                  <td className="whitespace-nowrap text-[11px] text-ink-400">{formatDateTime(event.at)}</td>
                  <td className="text-[11px]">{event.actor}</td>
                  <td>
                    <span className="chip border-line bg-canvas text-[10px] text-ink-600">{event.action}</span>
                  </td>
                  <td className="max-w-[520px] text-[11px] leading-relaxed text-ink-500">{event.detail}</td>
                </tr>
              ))}
              {audit.length === 0 && (
                <tr>
                  <td colSpan={4} className="text-center text-xs text-ink-400">
                    No audit events yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
