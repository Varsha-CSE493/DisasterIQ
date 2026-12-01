import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { AppProvider, useApp } from './context/AppContext'
import { AppShell } from './components/AppShell'
import { Loading } from './components/ui'
import { LoginPage } from './pages/LoginPage'
import { OverviewPage } from './pages/OverviewPage'
import { MissionControlPage } from './pages/MissionControlPage'
import { DataIntelligencePage } from './pages/DataIntelligencePage'
import { LiveUavPage } from './pages/LiveUavPage'
import { DamageAssessmentPage } from './pages/DamageAssessmentPage'
import { GeospatialPage } from './pages/GeospatialPage'
import { AgentCommandPage } from './pages/AgentCommandPage'
import { ResponsePlannerPage } from './pages/ResponsePlannerPage'
import { ResourcesPage } from './pages/ResourcesPage'
import { ReportsPage } from './pages/ReportsPage'
import { EvaluationPage } from './pages/EvaluationPage'
import { SettingsPage } from './pages/SettingsPage'

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('DisasterIQ UI error', error, info.componentStack)
  }

  render() {
    if (this.state.error) {
      return (
        <div className="mx-auto max-w-lg px-6 py-24 text-center">
          <h1 className="text-lg font-semibold text-ink-900">This view failed to render</h1>
          <p className="mt-2 text-sm text-ink-500">
            {this.state.error.message}. The rest of the application is unaffected.
          </p>
          <button type="button" className="btn-primary mt-5" onClick={() => this.setState({ error: null })}>
            Try again
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

function Protected() {
  const { user, loading } = useApp()
  if (loading) return <Loading label="Restoring session" />
  if (!user) return <Navigate to="/login" replace />
  return <AppShell />
}

function AppRoutes() {
  const { user, loading } = useApp()
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-ivory">
        <Loading label="Starting DisasterIQ" />
      </div>
    )
  }
  return (
    <Routes>
      <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route element={<Protected />}>
        <Route index element={<OverviewPage />} />
        <Route path="mission-control" element={<MissionControlPage />} />
        <Route path="data-intelligence" element={<DataIntelligencePage />} />
        <Route path="live-uav" element={<LiveUavPage />} />
        <Route path="damage-assessment" element={<DamageAssessmentPage />} />
        <Route path="geospatial" element={<GeospatialPage />} />
        <Route path="agent-command" element={<AgentCommandPage />} />
        <Route path="response-planner" element={<ResponsePlannerPage />} />
        <Route path="resources" element={<ResourcesPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="model-evaluation" element={<EvaluationPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <ErrorBoundary>
      <AppProvider>
        <AppRoutes />
      </AppProvider>
    </ErrorBoundary>
  )
}
