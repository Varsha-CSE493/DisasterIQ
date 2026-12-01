import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  Bell,
  Building2,
  ChevronLeft,
  ChevronRight,
  Compass,
  Database,
  FileDown,
  Gauge,
  LayoutDashboard,
  LogOut,
  Map as MapIcon,
  Menu,
  Network,
  Route as RouteIcon,
  Settings,
  ShieldCheck,
  Truck,
  Video,
  X,
} from 'lucide-react'
import { useApp } from '../context/AppContext'
import { api } from '../lib/api'
import type { SystemStatus } from '../lib/types'
import { Logo } from './Logo'
import { formatDateTime } from './ui'

const NAV = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/mission-control', label: 'Mission Control', icon: Compass },
  { to: '/data-intelligence', label: 'Data Intelligence', icon: Database },
  { to: '/live-uav', label: 'Live UAV Analysis', icon: Video },
  { to: '/damage-assessment', label: 'Damage Assessment', icon: Building2 },
  { to: '/geospatial', label: 'Geospatial Intelligence', icon: MapIcon },
  { to: '/agent-command', label: 'AI Agent Command Center', icon: Network },
  { to: '/response-planner', label: 'Emergency Response Planner', icon: RouteIcon },
  { to: '/resources', label: 'Resource Management', icon: Truck },
  { to: '/reports', label: 'Reports & Exports', icon: FileDown },
  { to: '/model-evaluation', label: 'Model Evaluation', icon: Gauge },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function AppShell() {
  const { user, logout, scenario, scenarios, selectScenario, scenarios: all } = useApp()
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('disasteriq.collapsed') === '1')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [bellOpen, setBellOpen] = useState(false)
  const [audit, setAudit] = useState<{ id: number; action: string; detail: string; at: string }[]>([])
  const [profileOpen, setProfileOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()
  const profileRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    localStorage.setItem('disasteriq.collapsed', collapsed ? '1' : '0')
  }, [collapsed])

  useEffect(() => {
    api.systemStatus().then(setStatus).catch(() => setStatus(null))
  }, [location.pathname])

  useEffect(() => {
    setMobileOpen(false)
    setBellOpen(false)
  }, [location.pathname])

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(event.target as Node)) setProfileOpen(false)
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [])

  const openBell = async () => {
    setBellOpen((open) => !open)
    if (!bellOpen) {
      try {
        const data = await api.audit(12)
        setAudit(data.items)
      } catch {
        setAudit([])
      }
    }
  }

  const currentLabel = NAV.find((item) => (item.end ? location.pathname === item.to : location.pathname.startsWith(item.to)))?.label ?? 'Overview'
  const healthy = status?.service.database_ok ?? true

  return (
    <div className="flex min-h-screen bg-ivory">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-[1001] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm">
        Skip to content
      </a>

      <aside
        className={`no-print fixed inset-y-0 left-0 z-40 flex flex-col border-r border-line bg-white transition-[width,transform] duration-200 ${
          collapsed ? 'w-[76px]' : 'w-[264px]'
        } ${mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'}`}
      >
        <div className="flex h-16 items-center justify-between border-b border-line px-4">
          <Link to="/" className="flex items-center gap-2" aria-label="DisasterIQ home">
            <Logo size={30} withWordmark={!collapsed} />
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="rounded-lg p-1.5 text-ink-400 hover:bg-canvas lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="scroll-thin flex-1 space-y-0.5 overflow-y-auto px-2 py-3" aria-label="Main navigation">
          {NAV.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  `group flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-[13px] transition ${
                    isActive ? 'bg-teal-100/70 font-medium text-teal-600' : 'text-ink-600 hover:bg-canvas hover:text-ink-900'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </NavLink>
            )
          })}
        </nav>

        <div className="border-t border-line p-2">
          <button
            type="button"
            onClick={() => setCollapsed((value) => !value)}
            className="hidden w-full items-center gap-2 rounded-xl px-2.5 py-2 text-xs text-ink-400 hover:bg-canvas lg:flex"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
            {!collapsed && <span>Collapse</span>}
          </button>
        </div>
      </aside>

      <div className={`flex min-w-0 flex-1 flex-col transition-[margin] duration-200 ${collapsed ? 'lg:ml-[76px]' : 'lg:ml-[264px]'}`}>
        <header className="no-print sticky top-0 z-30 flex h-16 items-center gap-3 border-b border-line bg-ivory/90 px-4 backdrop-blur sm:px-6">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="rounded-lg p-2 text-ink-500 hover:bg-white lg:hidden"
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>

          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-ink-900">{currentLabel}</p>
            <p className="hidden truncate text-[11px] text-ink-400 sm:block">
              See the Disaster. Understand the Impact. Coordinate the Response.
            </p>
          </div>

          <label className="hidden items-center gap-2 md:flex">
            <span className="label whitespace-nowrap">Scenario</span>
            <select
              value={scenario?.id ?? ''}
              onChange={(event) => selectScenario(Number(event.target.value))}
              className="max-w-[260px] rounded-xl border border-line bg-white px-2.5 py-1.5 text-xs text-ink-700"
              aria-label="Select disaster scenario"
            >
              {all.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} {item.is_demo ? '· demo' : ''}
                </option>
              ))}
            </select>
          </label>

          <div
            className="hidden items-center gap-2 rounded-full border border-line bg-white px-2.5 py-1.5 text-[11px] text-ink-500 sm:flex"
            title={status ? `${status.service.database} · ${status.service.storage} · uptime ${Math.round(status.service.uptime_s / 60)} min` : 'Status unavailable'}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${healthy ? 'bg-emerald-600' : 'bg-danger-600'}`} />
            {healthy ? 'Systems nominal' : 'Degraded'}
          </div>

          <div className="relative">
            <button
              type="button"
              onClick={openBell}
              className="relative rounded-xl border border-line bg-white p-2 text-ink-500 hover:text-ink-900"
              aria-label="Notifications"
              aria-expanded={bellOpen}
            >
              <Bell className="h-4 w-4" />
            </button>
            {bellOpen && (
              <div className="absolute right-0 top-11 w-[320px] overflow-hidden rounded-xl border border-line bg-white shadow-lift">
                <div className="flex items-center justify-between border-b border-line px-3 py-2">
                  <p className="text-xs font-semibold text-ink-900">Activity & notifications</p>
                  <Link to="/settings" className="text-[11px] text-teal-600 hover:underline">
                    Audit trail
                  </Link>
                </div>
                <ul className="max-h-72 divide-y divide-line/70 overflow-y-auto">
                  {audit.length === 0 && <li className="px-3 py-4 text-xs text-ink-400">No recorded events.</li>}
                  {audit.map((item) => (
                    <li key={item.id} className="px-3 py-2">
                      <p className="text-[11px] font-medium text-ink-700">{item.action.replace(/[._]/g, ' ')}</p>
                      <p className="truncate text-[11px] text-ink-400">{item.detail}</p>
                      <p className="text-[10px] text-ink-300">{formatDateTime(item.at)}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          <div className="relative flex items-center gap-2" ref={profileRef}>
            <button
              type="button"
              onClick={() => setProfileOpen((open) => !open)}
              className="flex items-center gap-2 rounded-xl border border-line bg-white px-2 py-1.5 text-left hover:border-line-strong"
              aria-expanded={profileOpen}
            >
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-ink-900 text-[10px] font-semibold text-white">
                {user?.name?.slice(0, 1) ?? 'D'}
              </span>
              <span className="hidden leading-tight sm:block">
                <span className="block text-[11px] font-medium text-ink-900">{user?.name}</span>
                <span className="block text-[10px] text-ink-400">{user?.role_label}</span>
              </span>
            </button>
            {profileOpen && (
              <div className="absolute right-0 top-11 w-56 overflow-hidden rounded-xl border border-line bg-white shadow-lift">
                <div className="border-b border-line px-3 py-2.5">
                  <p className="truncate text-xs font-medium text-ink-900">{user?.email}</p>
                  <p className="truncate text-[11px] text-ink-400">{user?.organisation}</p>
                  <p className="mt-1 inline-flex items-center gap-1 text-[10px] text-teal-600">
                    <ShieldCheck className="h-3 w-3" /> {user?.role_label}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    logout()
                    navigate('/login')
                  }}
                  className="flex w-full items-center gap-2 px-3 py-2.5 text-xs text-ink-600 hover:bg-canvas"
                >
                  <LogOut className="h-3.5 w-3.5" /> Sign out
                </button>
              </div>
            )}
          </div>
        </header>

        <main id="main" className="min-w-0 flex-1 px-4 py-5 sm:px-6 sm:py-7">
          {scenarios.length === 0 && (
            <div className="mb-4 rounded-xl border border-amber-600/30 bg-amber-100/60 px-4 py-3 text-xs text-amber-600">
              No disaster scenarios are available. Create one in the API or enable demo seeding.
            </div>
          )}
          <Outlet />
        </main>

        <footer className="no-print border-t border-line px-4 py-3 text-[11px] text-ink-400 sm:px-6">
          DisasterIQ {status?.service.version ?? '1.0.0'} · {scenario?.is_demo ? 'Simulated exercise data — not a real incident' : 'Operational data'} ·
          Decision support only; all deployments require authorised human approval.
        </footer>
      </div>

      {mobileOpen && <div className="fixed inset-0 z-30 bg-ink-900/30 lg:hidden" onClick={() => setMobileOpen(false)} aria-hidden />}
    </div>
  )
}
