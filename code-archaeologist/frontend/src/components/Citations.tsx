import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { Evidence } from '../api/types'
import { CitationContext, useCitations } from '../lib/citations'
import { SOURCE_LABEL, sourceLink } from '../lib/sources'

export function CitationProvider({ repoId, evidence, children }: { repoId: string; evidence: Evidence[]; children: ReactNode }) {
  const [highlighted, setHighlighted] = useState<string | null>(null)
  const map = new Map(evidence.map((e) => [e.id, e]))
  return <CitationContext.Provider value={{ repoId, evidence: map, highlighted, setHighlighted }}>{children}</CitationContext.Provider>
}

/** A citation marker. Clicking opens the cited source; hovering or focusing highlights the evidence card. */
export function CitationChip({ id }: { id: string }) {
  const { repoId, evidence, setHighlighted } = useCitations()
  const e = evidence.get(id)
  if (!e) {
    // Should never happen: the backend validates citations. Render visibly rather than hiding it.
    return <span className="inline-flex border border-[rgba(195,77,60,.4)] bg-[rgba(195,77,60,.08)] px-1 font-mono text-[10px] tracking-[0.04em] text-[var(--signal)]" title="Citation not in evidence set">[{id}?]</span>
  }
  const link = sourceLink(repoId, e)
  const label = `${id}: ${SOURCE_LABEL[e.source_type] ?? e.source_type} — ${e.title}`
  const handlers = {
    onMouseEnter: () => setHighlighted(id),
    onMouseLeave: () => setHighlighted(null),
    onFocus: () => setHighlighted(id),
    onBlur: () => setHighlighted(null),
    title: label,
    'aria-label': `Open source ${label}`,
    className: 'cite-tag',
  }
  const text = `[CITE ${id}]`
  if (link.internal) return <Link to={link.internal} {...handlers}>{text}</Link>
  if (link.external) return <a href={link.external} target="_blank" rel="noreferrer noopener" {...handlers}>{text}</a>
  return <a href={`#ev-${id}`} {...handlers}>{text}</a>
}

export function Citations({ ids }: { ids: string[] }) {
  if (!ids.length) return null
  return (
    <span className="ml-1 inline-flex flex-wrap gap-0.5 align-baseline">
      {ids.map((id) => <CitationChip key={id} id={id} />)}
    </span>
  )
}
