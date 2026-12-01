import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { CheckCircle2, Info, TriangleAlert, X } from 'lucide-react'
import { api, ApiError, tokenStore } from '../lib/api'
import type { Scenario, User } from '../lib/types'

type Toast = { id: number; message: string; tone: 'success' | 'error' | 'info' }

interface AppState {
  user: User | null
  permissions: string[]
  loading: boolean
  scenarios: Scenario[]
  scenario: Scenario | null
  selectScenario: (id: number) => void
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  can: (permission: string) => boolean
  refreshScenarios: () => Promise<void>
  toasts: Toast[]
  notify: (message: string, tone?: Toast['tone']) => void
  dismiss: (id: number) => void
}

const PERMISSION_KEY = 'disasteriq.permissions'
const SCENARIO_KEY = 'disasteriq.scenario'
const AppContext = createContext<AppState | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [permissions, setPermissions] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(PERMISSION_KEY) ?? '[]')
    } catch {
      return []
    }
  })
  const [loading, setLoading] = useState(true)
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [scenario, setScenario] = useState<Scenario | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])

  const notify = useCallback((message: string, tone: Toast['tone'] = 'info') => {
    const id = Date.now() + Math.random()
    setToasts((prev) => [...prev, { id, message, tone }])
    window.setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 5200)
  }, [])

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const refreshScenarios = useCallback(async () => {
    const list = await api.scenarios()
    setScenarios(list)
    setScenario((current) => {
      const stored = Number(localStorage.getItem(SCENARIO_KEY) ?? 0)
      const next = current ?? list.find((s) => s.id === stored) ?? list[0] ?? null
      return next
    })
  }, [])

  const selectScenario = useCallback((id: number) => {
    localStorage.setItem(SCENARIO_KEY, String(id))
    setScenario((prev) => scenarios.find((s) => s.id === id) ?? prev)
  }, [scenarios])

  const clearSession = useCallback(() => {
    tokenStore.clear()
    localStorage.removeItem(PERMISSION_KEY)
    setUser(null)
    setPermissions([])
  }, [])

  const login = useCallback(
    async (email: string, password: string) => {
      const response = await api.login(email, password)
      tokenStore.set(response.access_token)
      localStorage.setItem(PERMISSION_KEY, JSON.stringify(response.permissions))
      setPermissions(response.permissions)
      setUser(response.user)
      await refreshScenarios()
    },
    [refreshScenarios],
  )

  useEffect(() => {
    const bootstrap = async () => {
      if (!tokenStore.get()) {
        setLoading(false)
        return
      }
      try {
        const me = await api.me()
        setUser(me)
        await refreshScenarios()
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) clearSession()
      } finally {
        setLoading(false)
      }
    }
    bootstrap()
    const onUnauthorized = () => clearSession()
    window.addEventListener('disasteriq:unauthorized', onUnauthorized)
    return () => window.removeEventListener('disasteriq:unauthorized', onUnauthorized)
  }, [clearSession, refreshScenarios])

  useEffect(() => {
    localStorage.removeItem(PERMISSION_KEY)
    if (user) localStorage.setItem(PERMISSION_KEY, JSON.stringify(permissions))
  }, [permissions, user])

  const can = useCallback((permission: string) => permissions.includes(permission), [permissions])
  const logout = useCallback(() => {
    clearSession()
    setScenarios([])
    setScenario(null)
  }, [clearSession])

  const value = useMemo(
    () => ({
      user, permissions, loading, scenarios, scenario, selectScenario, login, logout, can,
      refreshScenarios, toasts, notify, dismiss,
    }),
    [user, permissions, loading, scenarios, scenario, selectScenario, login, logout, can, refreshScenarios, toasts, notify, dismiss],
  )

  return (
    <AppContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-5 right-5 z-[1000] flex w-[min(92vw,360px)] flex-col gap-2">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            role="status"
            className={`pointer-events-auto flex items-start gap-3 rounded-xl border px-4 py-3 text-sm shadow-lift ${
              toast.tone === 'error'
                ? 'border-danger-600/30 bg-white text-danger-600'
                : toast.tone === 'success'
                  ? 'border-emerald-600/30 bg-white text-emerald-600'
                  : 'border-line bg-white text-ink-700'
            }`}
          >
            {toast.tone === 'error' ? (
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
            ) : toast.tone === 'success' ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            ) : (
              <Info className="mt-0.5 h-4 w-4 shrink-0" />
            )}
            <span className="flex-1 leading-snug">{toast.message}</span>
            <button type="button" onClick={() => dismiss(toast.id)} aria-label="Dismiss notification" className="text-ink-300 hover:text-ink-500">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </AppContext.Provider>
  )
}

export function useApp(): AppState {
  const context = useContext(AppContext)
  if (!context) throw new Error('useApp must be used inside AppProvider')
  return context
}
