import type { Confidence } from '../api/types'

export const TONES = {
  slate: 'bg-slate-100 text-slate-700 ring-slate-200',
  green: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
  blue: 'bg-sky-50 text-sky-800 ring-sky-200',
  amber: 'bg-amber-50 text-amber-900 ring-amber-200',
  red: 'bg-red-50 text-red-800 ring-red-200',
  violet: 'bg-violet-50 text-violet-800 ring-violet-200',
} as const

export type Tone = keyof typeof TONES

export const CONFIDENCE: Record<Confidence, { label: string; tone: Tone; help: string }> = {
  explicitly_documented: {
    label: 'Explicitly documented',
    tone: 'green',
    help: 'A source tied to this code states a reason that addresses the question.',
  },
  strongly_supported_inference: {
    label: 'Strongly supported inference',
    tone: 'blue',
    help: 'A source states a relevant reason, but it could not be tied to specific code.',
  },
  weak_inference: {
    label: 'Weak inference',
    tone: 'amber',
    help: 'Only loosely related sources, or reasons given for other changes, were found.',
  },
  unknown: { label: 'Unknown', tone: 'slate', help: 'No retrieved source explains why this code is the way it is.' },
}

export function shortSha(sha: string | null | undefined): string {
  return sha ? sha.slice(0, 7) : ''
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toISOString().slice(0, 10)
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString()
}
