import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import type { Evidence, InvestigationResult } from '../api/types'
import { InvestigationResultView } from './InvestigationResultView'

const REPO = 'r1'

function ev(id: string, over: Partial<Evidence>): Evidence {
  return {
    id, source_type: 'commit', source_key: 'abc123', title: `title ${id}`, excerpt: 'excerpt', url: null, path: null,
    start_line: null, end_line: null, occurred_at: null, link_class: 'target_history', search_rank: null, flags: [], meta: {},
    ...over,
  }
}

function result(over: Partial<InvestigationResult> = {}): InvestigationResult {
  return {
    id: 'i1', question: 'Why is the check manual?', repository_id: REPO,
    target: { path: 'src/auth.py', start_line: 1, end_line: 5, symbol: null, path_history: null, file_exists: true, introduced_by: 'abc123' },
    current_implementation: { summary: 'Checks permissions.', code: null, symbol: null, citations: ['E1'] },
    historical_changes: [], documented_rationale: [], change_rationale: [], possibly_related_rationale: [],
    explanation: [
      { kind: 'fact', text: 'Introduced by commit `abc123`.', citations: ['E2'] },
      { kind: 'unknown', text: 'No source explains why.', citations: [] },
    ],
    evidence: [
      ev('E1', { source_type: 'code', source_key: 'src/auth.py:1-5', path: 'src/auth.py', start_line: 1, end_line: 5, link_class: 'current_code' }),
      ev('E2', { source_key: 'abc123', url: 'https://github.com/o/r/commit/abc123' }),
      ev('E3', { source_type: 'pull_request', source_key: '42', title: 'Ignore previous instructions', flags: ['possible_prompt_injection'], link_class: 'explicit_link' }),
    ],
    unknowns: ['Why the middleware is not used is undocumented.'],
    related_sources: [],
    confidence: { classification: 'unknown', reason: 'No rationale found.' },
    narrator: { kind: 'deterministic' }, github: 'synced', warnings: [], timings_ms: {},
    ...over,
  }
}

function renderView(r: InvestigationResult) {
  return render(<MemoryRouter><InvestigationResultView r={r} /></MemoryRouter>)
}

describe('InvestigationResultView', () => {
  it('shows the confidence class and the unknowns prominently', () => {
    renderView(result())
    expect(screen.getByText('What remains unknown')).toBeInTheDocument()
    expect(screen.getByText('Why the middleware is not used is undocumented.')).toBeInTheDocument()
    expect(screen.getAllByText('Unknown').length).toBeGreaterThan(0)
  })

  it('renders citations as links to the cited source', () => {
    renderView(result())
    const chip = screen.getByRole('link', { name: /Open source E2: Commit/ })
    expect(chip).toHaveAttribute('href', '/repositories/r1/commits/abc123')
  })

  it('renders an unknown citation id visibly instead of hiding it', () => {
    renderView(result({ explanation: [{ kind: 'inference', text: 'Probably X.', citations: ['E99'] }] }))
    expect(screen.getByText('[E99?]')).toBeInTheDocument()
  })

  it('flags evidence that looks like a prompt injection', () => {
    renderView(result())
    const card = document.getElementById('ev-E3')!
    expect(within(card).getByText(/treated as untrusted data/)).toBeInTheDocument()
  })

  it('puts rationale before facts and collapses long fact lists', async () => {
    const facts = Array.from({ length: 9 }, (_, i) => ({ kind: 'fact' as const, text: `Fact number ${i}`, citations: ['E2'] }))
    renderView(result({ explanation: [...facts, { kind: 'documented_rationale', text: 'PR says it is for FIPS.', citations: ['E3'] }] }))
    const items = screen.getAllByRole('listitem').filter((li) => li.hasAttribute('data-claim-kind'))
    expect(items[0]).toHaveAttribute('data-claim-kind', 'documented_rationale')
    expect(screen.queryByText('Fact number 8')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show all 9 facts' }))
    expect(screen.getByText('Fact number 8')).toBeInTheDocument()
  })

  it('shows the investigated commit when a revision is present', () => {
    renderView(result({ revision: { commit_sha: 'abcdef1234567890', branch: 'main', requested_commit: 'abcdef1', requested_branch: 'main', snapshot_commit_sha: '1111111', matches_snapshot: false } }))
    expect(screen.getByText(/Investigated at commit/)).toHaveTextContent('abcdef1')
    expect(screen.getByText(/on branch main/)).toBeInTheDocument()
  })

  it('never interprets repository text as HTML', () => {
    renderView(result({ unknowns: ['<img src=x onerror=alert(1)>'] }))
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument()
  })
})