import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { SearchResult } from '../api/types'
import { RepoSelect } from '../components/RepoSelect'
import { AsciiPlate } from '../components/AsciiPlate'
import { Badge, Card, EmptyState, ErrorState, PageHeader, Spinner } from '../components/ui'
import { PathText } from '../components/PathText'
import { citeIndex, formatDate } from '../lib/format'
import { SOURCE_LABEL, sourceLink } from '../lib/sources'

function ResultItem({ repoId, r }: { repoId: string; r: SearchResult }) {
  const link = sourceLink(repoId, r)
  const signals = Object.entries(r.signals)
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="kicker w-6 text-right">{citeIndex(r.rank)}</span>
        <Badge tone={r.source_type === 'pull_request' || r.source_type === 'issue' ? 'violet' : r.source_type === 'commit' ? 'blue' : 'slate'}>
          {SOURCE_LABEL[r.source_type] ?? r.source_type}
        </Badge>
        {link.internal ? <Link className="link min-w-0 break-words font-medium" to={link.internal}>{r.title}</Link> : <span className="min-w-0 break-words font-medium">{r.title}</span>}
        {link.external && <a className="link text-xs" href={link.external} target="_blank" rel="noreferrer noopener">GitHub ↗</a>}
      </div>
      <p className="mt-1 meta break-words sm:ml-8">
        {r.path && <PathText className="font-mono" value={`${r.path}${r.start_line ? `:${r.start_line}${r.end_line && r.end_line !== r.start_line ? `-${r.end_line}` : ''}` : ''}`} />}
        {r.occurred_at && <span> · {formatDate(r.occurred_at)}</span>}
        {signals.length > 0 && <span> · matched by {signals.map(([k, v]) => `${k} #${v}`).join(', ')}</span>}
        {r.relations.length > 0 && <span> · {r.relations.map((x) => x.type).join(', ')}</span>}
      </p>
      <pre className="mt-1 max-h-36 overflow-hidden whitespace-pre-wrap break-words font-mono text-[12px] leading-5 text-[var(--ink)] sm:ml-8">{r.snippet}</pre>
    </li>
  )
}

export function SearchPage() {
  const [sp, setSp] = useSearchParams()
  const [form, setForm] = useState({
    repository_id: sp.get('repo') ?? '',
    query: sp.get('q') ?? '',
    file_path: sp.get('path') ?? '',
    symbol: sp.get('symbol') ?? '',
  })
  const params = { repository_id: sp.get('repo') ?? '', query: sp.get('q') ?? '', file_path: sp.get('path') ?? '', symbol: sp.get('symbol') ?? '' }
  const enabled = !!params.repository_id && params.query.trim().length > 0
  const q = useQuery({
    queryKey: ['search', params],
    queryFn: () =>
      api.search({ repository_id: params.repository_id, query: params.query, file_path: params.file_path || undefined, symbol: params.symbol || undefined, limit: 30 }),
    enabled,
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const next: Record<string, string> = { repo: form.repository_id, q: form.query.trim() }
    if (form.file_path.trim()) next.path = form.file_path.trim()
    if (form.symbol.trim()) next.symbol = form.symbol.trim()
    setSp(next)
  }
  return (
    <>
      <PageHeader kicker="Archive / Search" title="Search" subtitle="Hybrid retrieval (full-text, keyword, vector and history/link signals fused with reciprocal rank fusion). No LLM involved." />
      <AsciiPlate kind="catalog" />
      <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
        <Card kicker="Query slip" title="Query">
          <form onSubmit={submit} className="space-y-3" role="search">
            <RepoSelect value={form.repository_id} onChange={(v) => setForm({ ...form, repository_id: v })} />
            <div>
              <label htmlFor="s-q" className="label">Search text</label>
              <input id="s-q" className="input" required value={form.query} onChange={(e) => setForm({ ...form, query: e.target.value })} placeholder="Why was this authorization check added?" />
            </div>
            <div>
              <label htmlFor="s-path" className="label">Focus file (optional)</label>
              <input id="s-path" className="input font-mono" value={form.file_path} onChange={(e) => setForm({ ...form, file_path: e.target.value })} placeholder="src/auth.py" />
            </div>
            <div>
              <label htmlFor="s-sym" className="label">Focus symbol (optional)</label>
              <input id="s-sym" className="input font-mono" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} placeholder="check_permission" />
            </div>
            <button type="submit" className="btn-primary" disabled={!form.repository_id || !form.query.trim()}>Search</button>
          </form>
        </Card>
        <Card kicker="Finds" title={q.data ? `${q.data.results.length} results` : 'Results'} actions={q.data && <span className="meta">{q.data.timings_ms.total_ms} ms</span>}>
          {!enabled && <EmptyState title="Enter a query">Choose a repository and describe what you are looking for.</EmptyState>}
          {q.isLoading && <Spinner label="Searching…" />}
          {q.isError && <ErrorState error={q.error} onRetry={() => void q.refetch()} />}
          {q.data?.warnings.map((w) => <p key={w} className="mb-2 border border-[rgba(154,118,98,.4)] bg-[rgba(154,118,98,.08)] p-2 text-xs text-[var(--ink)]">{w}</p>)}
          {q.data && q.data.results.length === 0 && <EmptyState title="No evidence matched this query" />}
          {q.data && q.data.results.length > 0 && (
            <ol className="divide-y divide-[var(--rule)]">
              {q.data.results.map((r) => <ResultItem key={`${r.source_type}:${r.source_key}`} repoId={params.repository_id} r={r} />)}
            </ol>
          )}
        </Card>
      </div>
    </>
  )
}
