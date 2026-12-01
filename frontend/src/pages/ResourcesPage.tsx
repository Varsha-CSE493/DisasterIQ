import { useCallback, useEffect, useState } from 'react'
import { Building2, Hospital, RefreshCw, Tent, Truck } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { EmergencyResource, Facility } from '../lib/types'
import { Card, CardHeader, ErrorNotice, Loading, Notice, Progress, Stat, StatusBadge } from '../components/ui'

export function ResourcesPage() {
  const { scenario, notify, can } = useApp()
  const [resources, setResources] = useState<EmergencyResource[]>([])
  const [facilities, setFacilities] = useState<Facility[]>([])
  const [summary, setSummary] = useState<Record<string, number>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    if (!scenario) return
    setLoading(true)
    try {
      const data = await api.resources(scenario.id)
      setResources(data.resources)
      setFacilities(data.facilities)
      setSummary(data.summary)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load resources')
    } finally {
      setLoading(false)
    }
  }, [scenario])

  useEffect(() => {
    load()
  }, [load])

  const update = async (resource: EmergencyResource, patch: { status?: string; units_available?: number }) => {
    try {
      await api.updateResource(resource.id, patch)
      notify(`${resource.name} updated.`, 'success')
      await load()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Update failed', 'error')
    }
  }

  if (!scenario) return <Notice tone="warning">Select a scenario first.</Notice>
  if (loading) return <Loading label="Loading resource inventory" />
  if (error) return <ErrorNotice message={error} onRetry={load} />

  const hospitals = facilities.filter((f) => f.facility_type === 'hospital')
  const shelters = facilities.filter((f) => f.facility_type === 'shelter')

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink-900">Resource management</h1>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-500">
            Teams, medical units, logistics and facilities feeding the allocation engine. Availability changes immediately
            affect new deployment proposals.
          </p>
        </div>
        <button type="button" onClick={load} className="btn-ghost btn-sm">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <Card className="card-pad">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          <Stat label="Teams total" value={summary.teams_total ?? resources.length} />
          <Stat label="Available" value={summary.teams_available ?? 0} tone="emerald" />
          <Stat label="Assigned" value={summary.teams_assigned ?? 0} tone="teal" />
          <Stat label="Shelter capacity" value={summary.shelter_capacity ?? 0} note="beds / places" />
          <Stat
            label="Shelter occupancy"
            value={`${summary.shelter_occupancy ?? 0}`}
            note={`${Math.round(((summary.shelter_occupancy ?? 0) / Math.max(1, summary.shelter_capacity ?? 1)) * 100)}% used`}
            tone="amber"
          />
        </div>
      </Card>

      <Card>
        <CardHeader title="Emergency resources" subtitle="Availability drives allocation; assigned units are reserved" icon={<Truck className="h-4 w-4" />} />
        <div className="table-wrap m-4">
          <table className="tbl">
            <thead>
              <tr>
                <th>Team</th>
                <th>Type</th>
                <th>Capability</th>
                <th>Capacity</th>
                <th>Units</th>
                <th>Status</th>
                <th>Location</th>
                <th>Update</th>
              </tr>
            </thead>
            <tbody>
              {resources.map((resource) => (
                <tr key={resource.id}>
                  <td className="font-medium text-ink-900">{resource.name}</td>
                  <td className="text-xs">{resource.resource_type.replace(/_/g, ' ')}</td>
                  <td className="max-w-[180px] text-[11px] text-ink-500">{resource.capability}</td>
                  <td>{resource.capacity}</td>
                  <td>{resource.units_available}</td>
                  <td>
                    <StatusBadge status={resource.status} />
                  </td>
                  <td className="font-mono text-[10px] text-ink-400">
                    {resource.lat.toFixed(4)}, {resource.lon.toFixed(4)}
                  </td>
                  <td>
                    <select
                      className="input py-1 text-[11px]"
                      value={resource.status}
                      disabled={!can('plan')}
                      onChange={(event) => update(resource, { status: event.target.value })}
                      aria-label={`Update ${resource.name} status`}
                    >
                      <option value="available">available</option>
                      <option value="assigned">assigned</option>
                      <option value="maintenance">maintenance</option>
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="px-4 pb-4">
          <Notice tone="info">{resources[0]?.eta_note ? `Staging note: ${resources[0].eta_note}` : 'Resource status changes are audited.'}</Notice>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Hospitals" subtitle="Capacity, occupancy and operational status" icon={<Hospital className="h-4 w-4" />} />
          <ul className="divide-y divide-line/70">
            {hospitals.map((hospital) => (
              <li key={hospital.id} className="px-4 py-3">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-medium text-ink-900">{hospital.name}</p>
                  <StatusBadge status={hospital.status} />
                </div>
                <div className="mt-1.5">
                  <Progress value={hospital.occupancy / Math.max(1, hospital.capacity)} tone={hospital.occupancy / Math.max(1, hospital.capacity) > 0.85 ? 'amber' : 'teal'} />
                </div>
                <p className="mt-1 text-[10px] text-ink-400">
                  {hospital.occupancy}/{hospital.capacity} beds · {hospital.contact}
                </p>
              </li>
            ))}
            {hospitals.length === 0 && <li className="px-4 py-4 text-xs text-ink-400">No hospitals mapped.</li>}
          </ul>
        </Card>

        <Card>
          <CardHeader title="Shelters" subtitle="Places available for displaced residents" icon={<Tent className="h-4 w-4" />} />
          <ul className="divide-y divide-line/70">
            {shelters.map((shelter) => {
              const used = shelter.occupancy / Math.max(1, shelter.capacity)
              return (
                <li key={shelter.id} className="px-4 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-medium text-ink-900">{shelter.name}</p>
                    <span className={`chip ${used > 0.9 ? 'border-danger-600/30 bg-danger-100 text-danger-600' : 'border-emerald-600/25 bg-emerald-100 text-emerald-600'}`}>
                      {used > 0.9 ? 'at capacity' : `${Math.max(0, shelter.capacity - shelter.occupancy)} free`}
                    </span>
                  </div>
                  <div className="mt-1.5">
                    <Progress value={used} tone={used > 0.9 ? 'danger' : used > 0.7 ? 'amber' : 'teal'} />
                  </div>
                  <p className="mt-1 text-[10px] text-ink-400">
                    {shelter.occupancy}/{shelter.capacity} places · {shelter.status}
                  </p>
                </li>
              )
            })}
            {shelters.length === 0 && <li className="px-4 py-4 text-xs text-ink-400">No shelters mapped.</li>}
          </ul>
        </Card>
      </div>

      <div className="flex items-start gap-2 rounded-xl border border-line bg-white px-4 py-3 text-[11px] leading-relaxed text-ink-400">
        <Building2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        Availability here is the operational assumption used by the planner. In a real deployment it would be reconciled with
        the county/state resource management system before approval.
      </div>
    </div>
  )
}
