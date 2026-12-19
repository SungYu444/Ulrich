import type { Confidence } from '../api/types'

export const TONES = {
  slate: 'border-[var(--rule)] bg-[rgba(115,118,109,.08)] text-[var(--ink)]',
  green: 'border-[rgba(115,118,109,.35)] bg-[rgba(115,118,109,.12)] text-[#3f4a3c]',
  blue: 'border-[rgba(76,141,165,.35)] bg-[rgba(76,141,165,.1)] text-[var(--water-ink)]',
  amber: 'border-[rgba(154,118,98,.4)] bg-[rgba(154,118,98,.1)] text-[#6d5344]',
  red: 'border-[rgba(195,77,60,.4)] bg-[rgba(195,77,60,.08)] text-[var(--signal)]',
  violet: 'border-[rgba(154,118,98,.35)] bg-[rgba(154,118,98,.08)] text-[#6a5348]',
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

export function citeIndex(n: number): string {
  return String(n).padStart(2, '0')
}
