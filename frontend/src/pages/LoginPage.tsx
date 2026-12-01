import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Lock, Mail, ShieldCheck, Waves } from 'lucide-react'
import { useApp } from '../context/AppContext'
import { Logo } from '../components/Logo'
import { ApiError } from '../lib/api'

const DEMO_ACCOUNTS = [
  { email: 'analyst@disasteriq.demo', password: 'Analyst!2024', label: 'Disaster Analyst', note: 'ingest, analyse, review' },
  { email: 'coordinator@disasteriq.demo', password: 'Coordinator!2024', label: 'Response Coordinator', note: 'approve deployments' },
  { email: 'admin@disasteriq.demo', password: 'Admin!2024', label: 'Administrator', note: 'full access + settings' },
  { email: 'evaluator@disasteriq.demo', password: 'Evaluator!2024', label: 'Read-only Evaluator', note: 'judge walkthrough' },
]

export function LoginPage() {
  const { login, notify } = useApp()
  const navigate = useNavigate()
  const [email, setEmail] = useState('analyst@disasteriq.demo')
  const [password, setPassword] = useState('Analyst!2024')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await login(email.trim(), password)
      notify('Signed in to DisasterIQ', 'success')
      navigate('/')
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Sign-in failed. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-ink-900 p-10 text-ivory lg:flex">
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.16]"
          style={{
            backgroundImage:
              'radial-gradient(circle at 20% 20%, #12948A 0, transparent 45%), radial-gradient(circle at 75% 65%, #B4791C 0, transparent 40%)',
          }}
        />
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.09]"
          style={{
            backgroundImage:
              'linear-gradient(to right, #F7F5F0 1px, transparent 1px), linear-gradient(to bottom, #F7F5F0 1px, transparent 1px)',
            backgroundSize: '46px 46px',
          }}
        />
        <div className="relative">
          <Logo size={40} />
          <p className="mt-6 max-w-md font-display text-[28px] font-semibold leading-tight">
            See the Disaster. Understand the Impact. Coordinate the Response.
          </p>
          <p className="mt-4 max-w-md text-sm leading-relaxed text-ivory/70">
            An agentic intelligence platform that fuses UAV video, satellite imagery and GIS layers into
            georeferenced detections, damage assessments, prioritised risk and approved response plans.
          </p>
        </div>

        <div className="relative grid gap-3 sm:grid-cols-2">
          {[
            { icon: Waves, title: 'Computer vision', text: 'YOLO detection, tracking, annotated video' },
            { icon: ShieldCheck, title: 'Georeferencing', text: 'Pinhole projection with uncertainty' },
          ].map((item) => (
            <div key={item.title} className="rounded-xl border border-ivory/15 bg-ivory/5 p-3.5">
              <item.icon className="h-4 w-4 text-ivory/70" aria-hidden />
              <p className="mt-2 text-xs font-medium">{item.title}</p>
              <p className="mt-0.5 text-[11px] leading-relaxed text-ivory/60">{item.text}</p>
            </div>
          ))}
        </div>

        <p className="relative text-[11px] leading-relaxed text-ivory/45">
          Decision-support prototype. The bundled scenario is a simulated exercise dataset; nothing here
          represents a real emergency incident.
        </p>
      </div>

      <div className="flex items-center justify-center bg-canvas px-5 py-12 sm:px-10">
        <div className="w-full max-w-md">
          <div className="lg:hidden">
            <Logo size={36} withWordmark />
          </div>
          <h1 className="mt-6 font-display text-2xl font-semibold text-ink-900">Sign in to the operations console</h1>
          <p className="mt-1.5 text-sm text-ink-500">Use a demo account below, then explore the guided exercise.</p>

          <form onSubmit={submit} className="mt-7 space-y-3.5">
            <label className="block">
              <span className="label">Email</span>
              <div className="relative mt-1.5">
                <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-300" />
                <input
                  type="email"
                  required
                  autoComplete="username"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  className="input pl-9"
                  placeholder="you@authority.gov"
                />
              </div>
            </label>

            <label className="block">
              <span className="label">Password</span>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-300" />
                <input
                  type="password"
                  required
                  minLength={6}
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="input pl-9"
                  placeholder="••••••••"
                />
              </div>
            </label>

            {error && (
              <p role="alert" className="rounded-xl border border-danger-600/30 bg-danger-100/60 px-3 py-2 text-xs text-danger-600">
                {error}
              </p>
            )}

            <button type="submit" disabled={busy} className="btn-primary w-full">
              {busy ? 'Signing in…' : 'Sign in'}
              {!busy && <ArrowRight className="h-4 w-4" />}
            </button>
          </form>

          <div className="mt-7 rounded-xl border border-line bg-white p-3">
            <p className="label mb-2">Demo accounts (seeded)</p>
            <div className="space-y-1">
              {DEMO_ACCOUNTS.map((account) => (
                <button
                  key={account.email}
                  type="button"
                  onClick={() => {
                    setEmail(account.email)
                    setPassword(account.password)
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-[11px] hover:bg-canvas"
                >
                  <span>
                    <span className="font-medium text-ink-800">{account.label}</span>
                    <span className="ml-1.5 text-ink-400">{account.note}</span>
                  </span>
                  <span className="shrink-0 text-teal-600">use</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
