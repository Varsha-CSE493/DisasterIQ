import type { ReactNode } from 'react'
import { AlertTriangle, Info, Loader2, X } from 'lucide-react'
import { useEffect } from 'react'

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{children}</section>
}

export function CardHeader({
  title,
  subtitle,
  action,
  icon,
}: {
  title: string
  subtitle?: string
  action?: ReactNode
  icon?: ReactNode
}) {
  return (
    <header className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
      <div className="flex items-start gap-3">
        {icon && <span className="mt-0.5 text-ink-400">{icon}</span>}
        <div>
          <h2 className="text-[15px] font-semibold text-ink-900">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs leading-relaxed text-ink-400">{subtitle}</p>}
        </div>
      </div>
      {action}
    </header>
  )
}

export function Stat({
  label,
  value,
  note,
  tone = 'default',
}: {
  label: string
  value: ReactNode
  note?: string
  tone?: 'default' | 'teal' | 'amber' | 'danger' | 'emerald'
}) {
  const tones: Record<string, string> = {
    default: 'text-ink-900',
    teal: 'text-teal-600',
    amber: 'text-amber-600',
    danger: 'text-danger-600',
    emerald: 'text-emerald-600',
  }
  return (
    <div className="min-w-0">
      <p className="label">{label}</p>
      <p className={`mt-1.5 font-display text-2xl font-semibold leading-none tracking-tight ${tones[tone]}`}>{value}</p>
      {note && <p className="mt-1.5 text-[11px] leading-snug text-ink-400">{note}</p>}
    </div>
  )
}

const PRIORITY_STYLES: Record<string, string> = {
  critical: 'border-danger-600/25 bg-danger-100 text-danger-600',
  high: 'border-amber-600/25 bg-amber-100 text-amber-600',
  medium: 'border-teal-600/25 bg-teal-100 text-teal-600',
  low: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
  uncertain: 'border-line-strong bg-canvas text-ink-500',
  monitor: 'border-line-strong bg-canvas text-ink-400',
}

export function PriorityBadge({ priority }: { priority: string }) {
  return <span className={`chip ${PRIORITY_STYLES[priority] ?? PRIORITY_STYLES.uncertain}`}>{priority}</span>
}

export function StatusBadge({ status }: { status: string }) {
  const key = status.toLowerCase()
  const map: Record<string, string> = {
    completed: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    approved: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    operational: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    available: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    open: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    ready: 'border-emerald-600/25 bg-emerald-100 text-emerald-600',
    running: 'border-teal-600/25 bg-teal-100 text-teal-600',
    queued: 'border-line-strong bg-canvas text-ink-500',
    proposed: 'border-amber-600/25 bg-amber-100 text-amber-600',
    limited: 'border-amber-600/25 bg-amber-100 text-amber-600',
    damaged: 'border-amber-600/25 bg-amber-100 text-amber-600',
    assigned: 'border-teal-600/25 bg-teal-100 text-teal-600',
    flooded: 'border-teal-600/25 bg-teal-100 text-teal-600',
    failed: 'border-danger-600/25 bg-danger-100 text-danger-600',
    rejected: 'border-danger-600/25 bg-danger-100 text-danger-600',
    blocked: 'border-danger-600/25 bg-danger-100 text-danger-600',
    invalid: 'border-danger-600/25 bg-danger-100 text-danger-600',
    maintenance: 'border-line-strong bg-canvas text-ink-500',
  }
  return (
    <span className={`chip ${map[key] ?? 'border-line-strong bg-canvas text-ink-500'}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden />
      {status.replace(/_/g, ' ')}
    </span>
  )
}

export function Progress({ value, tone = 'teal' }: { value: number; tone?: string }) {
  const colours: Record<string, string> = { teal: 'bg-teal-500', amber: 'bg-amber-500', danger: 'bg-danger-600' }
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-line">
      <div
        className={`h-full rounded-full transition-all ${colours[tone] ?? colours.teal}`}
        style={{ width: `${Math.max(2, Math.min(100, value * 100))}%` }}
      />
    </div>
  )
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 px-6 py-16 text-sm text-ink-400">
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
      <span>{label}…</span>
    </div>
  )
}

export function Empty({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      <div className="rounded-full border border-line bg-canvas p-3 text-ink-300" aria-hidden>
        <Info className="h-5 w-5" />
      </div>
      <p className="text-sm font-medium text-ink-700">{title}</p>
      {hint && <p className="max-w-md text-xs leading-relaxed text-ink-400">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function ErrorNotice({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-danger-600/30 bg-danger-100/60 px-4 py-3 text-sm text-danger-600">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="flex-1 leading-relaxed">{message}</div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn btn-sm border-danger-600/30 bg-white text-danger-600">
          Retry
        </button>
      )}
    </div>
  )
}

export function Notice({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'warning' | 'success' }) {
  const styles = {
    info: 'border-line-strong bg-canvas text-ink-600',
    warning: 'border-amber-600/30 bg-amber-100/60 text-amber-600',
    success: 'border-emerald-600/25 bg-emerald-100/60 text-emerald-600',
  }[tone]
  return <div className={`rounded-xl border px-4 py-3 text-xs leading-relaxed ${styles}`}>{children}</div>
}

export function Modal({
  open,
  onClose,
  title,
  children,
  footer,
}: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  footer?: ReactNode
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null
  return (
    <div className="fixed inset-0 z-[900] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-ink-900/35 backdrop-blur-[2px]" onClick={onClose} aria-hidden />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="relative z-10 w-full max-w-lg overflow-hidden rounded-2xl border border-line bg-white shadow-lift"
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <h3 className="text-sm font-semibold text-ink-900">{title}</h3>
          <button type="button" onClick={onClose} aria-label="Close dialog" className="rounded-lg p-1 text-ink-400 hover:bg-canvas">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="px-5 py-4 text-sm text-ink-700">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-line bg-canvas px-5 py-3">{footer}</div>}
      </div>
    </div>
  )
}

export function SourceBadge({ source }: { source: string }) {
  if (source === 'reference_annotation') {
    return (
      <span className="chip border-amber-600/30 bg-amber-100 text-amber-600" title="Dataset reference label, not live model output">
        reference label
      </span>
    )
  }
  if (source === 'model_inference') {
    return <span className="chip border-teal-600/25 bg-teal-100 text-teal-600">model inference</span>
  }
  return <span className="chip border-line-strong bg-canvas text-ink-500">{source}</span>
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return '—'
  return value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits })
}

export function formatBytes(bytes: number): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  return `${(bytes / 1024 ** i).toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}
