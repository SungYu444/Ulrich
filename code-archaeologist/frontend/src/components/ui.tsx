import type { ReactNode } from 'react'
import { ApiError } from '../api/http'
import type { Confidence, Job } from '../api/types'
import { CONFIDENCE, TONES, type Tone } from '../lib/format'
import { AsciiPlate } from './AsciiPlate'

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 py-4 font-mono text-[12px] tracking-[0.04em] text-[var(--secondary)]">
      <span aria-hidden="true" className="h-4 w-4 animate-spin rounded-full border-2 border-[var(--rule)] border-t-[var(--clay)]" />
      {label}
    </div>
  )
}

export function ErrorState({ error, title = 'Something went wrong', onRetry }: { error: unknown; title?: string; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : String(error)
  const code = error instanceof ApiError ? error.code : null
  return (
    <div role="alert" className="border border-[rgba(195,77,60,.35)] bg-[rgba(195,77,60,.06)] p-4 text-sm text-[var(--ink)]">
      <p className="kicker text-[var(--signal)]">Alert</p>
      <p className="mt-1 font-medium">{title}</p>
      <p className="mt-1">{message}</p>
      {code && <p className="mt-1 font-mono text-xs text-[var(--signal)]">code: {code}</p>}
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn-secondary mt-3">
          Try again
        </button>
      )}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="border border-dashed border-[var(--rule)] bg-[var(--panel)] p-6 text-center text-sm text-[var(--secondary)]">
      <p className="kicker mb-2">Empty stratum</p>
      <AsciiPlate kind="trench" compact />
      <p className="font-medium text-[var(--ink)]">{title}</p>
      {children && <div className="mt-2">{children}</div>}
    </div>
  )
}

export function Card({ title, kicker, actions, children, className = '' }: { title?: ReactNode; kicker?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel min-w-0 ${className}`}>
      {(title || actions || kicker) && (
        <div className="panel-head">
          <div className="panel-heading">
            {kicker && <p className="catalog-stamp mb-1.5">{kicker}</p>}
            {title && <h2 className="panel-title">{title}</h2>}
          </div>
          {actions && <div className="panel-actions">{actions}</div>}
        </div>
      )}
      <div className="min-w-0 p-4">{children}</div>
    </section>
  )
}

export function Badge({ tone = 'slate', children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.04em] ${TONES[tone]}`}>
      {children}
    </span>
  )
}

export function ConfidenceBadge({ value }: { value: Confidence }) {
  const c = CONFIDENCE[value] ?? CONFIDENCE.unknown
  return (
    <Badge tone={c.tone} title={c.help}>
      {c.label}
    </Badge>
  )
}

export function JobBadge({ job }: { job: Pick<Job, 'status' | 'kind'> | null | undefined }) {
  if (!job) return <Badge>never indexed</Badge>
  const tone: Tone = job.status === 'succeeded' ? 'green' : job.status === 'failed' ? 'red' : job.status === 'running' ? 'blue' : 'slate'
  return <Badge tone={tone}>{`${job.kind === 'github_sync' ? 'GitHub sync' : 'index'} ${job.status}`}</Badge>
}

export function PageHeader({ kicker, title, subtitle, actions, tone = 'display' }: { kicker?: ReactNode; title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; tone?: 'display' | 'report' }) {
  return (
    <div className="page-plate flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {kicker && <p className="catalog-stamp mb-3">{kicker}</p>}
        <h1 className={tone === 'report' ? 'narration max-w-4xl text-[clamp(1.15rem,2.4vw,1.55rem)] leading-snug' : 'display text-[clamp(2.3rem,5.4vw,3.7rem)]'}>{title}</h1>
        {subtitle && <div className="narration mt-3 max-w-3xl text-[15px] text-[var(--secondary)]">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}
