import { createContext, useContext } from 'react'
import type { Evidence } from '../api/types'

export interface CitationCtx {
  repoId: string
  evidence: Map<string, Evidence>
  highlighted: string | null
  setHighlighted: (id: string | null) => void
}

export const CitationContext = createContext<CitationCtx | null>(null)

export function useCitations(): CitationCtx {
  const c = useContext(CitationContext)
  if (!c) throw new Error('useCitations must be used inside CitationProvider')
  return c
}

