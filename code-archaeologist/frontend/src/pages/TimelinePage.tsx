import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { RangeHistoryCommit, Repository } from '../api/types'
import { RepoShell } from '../components/RepoShell'
import { Badge, Card, EmptyState, ErrorState, Spinner } from '../components/ui'
import { formatDate, shortSha } from '../lib/format'
import { codeHref } from '../lib/sources'

const REASON_LABEL: Record<string, string> = {
  modified_lines: 'modified these lines',
  last_touched_lines: 'last touched these lines (blame)',
  modified_file: 'modified the file',
  introduced: 'introduced the code',
}

function Associations({ repoId, sha }: { repoId: string; sha: string }) {
  const q = useQuery({ queryKey: ['commit', repoId, sha], queryFn: () => api.commit(repoId, sha) })
  if (q.isLoading) return <Spinner label="Loading associations…" />
  if (q.isError) return <ErrorState error={q.error} />
  const c = q.data!
  if (c.pull_requests === null) return <p className="text-xs text-slate-500">GitHub not configured or not synced.</p>
  if (!c.pull_requests.length && !c.issues?.length) return <p className="text-xs text-slate-500">No associated pull request or issue.</p>
  return (
    <ul className="space-y-1 text-sm">
      {c.pull_requests.map((p) => (
        <li key={`p${p.number}`}>
          <Link className="link" to={`/repositories/${repoId}/pulls/${p.number}`}>PR #{p.number} {p.title}</Link>{' '}
          <Badge tone={p.explicit ? 'green' : 'amber'}>{p.explicit ? 'explicit' : 'inferred'}</Badge>
        </li>
      ))}
      {c.issues?.map((i) => (
        <li key={`i${i.number}`}>
          <Link className="link" to={`/repositories/${repoId}/issues/${i.number}`}>Issue #{i.number} {i.title}</Link>{' '}
          <Badge tone={i.explicit ? 'green' : 'amber'}>{i.relation}</Badge>
        </li>
      ))}
    </ul>
  )
}

function TimelineItem({ repoId, c, introducedBy }: { repoId: string; c: RangeHistoryCommit; introducedBy: string | null }) {
  const [open, setOpen] = useState(false)
  const introduced = c.sha === introducedBy
  return (
    <li className="relative pb-5 pl-6">
      <span aria-hidden="true" className={`absolute left-0 top-1.5 h-3 w-3 rounded-full ring-4 ring-white ${introduced ? 'bg-emerald-600' : c.reasons.includes('modified_lines') ? 'bg-indigo-600' : 'bg-slate-300'}`} />
      <div className="flex flex-wrap items-baseline gap-2">
        <time className="text-xs text-slate-500" dateTime={c.committed_at}>{formatDate(c.committed_at)}</time>
        <Link className="link font-mono text-xs" to={`/repositories/${repoId}/commits/${c.sha}`}>{shortSha(c.sha)}</Link>
        <span className="font-medium text-slate-900">{c.summary}</span>
        {c.author_name && <span className="text-xs text-slate-500">{c.author_name}</span>}
      </div>
      <div className="mt-1 flex flex-wrap gap-1">
        {introduced && <Badge tone="green">introduced</Badge>}
        {c.is_merge && <Badge tone="violet">merge</Badge>}
        {c.reasons.map((r) => <Badge key={r}>{REASON_LABEL[r] ?? r}</Badge>)}
        <button type="button" className="ml-1 text-xs text-indigo-700 hover:underline" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? 'Hide' : 'Show'} PRs & issues
        </button>
      </div>
      {open && <div className="mt-2"><Associations repoId={repoId} sha={c.sha} /></div>}
    </li>
  )
}

function Timeline({ repo }: { repo: Repository }) {
  const [sp, setSp] = useSearchParams()
  const symbolId = Number(sp.get('symbol')) || null
  const path = sp.get('path') ?? ''
  const start = Number(sp.get('start')) || 0
  const end = Number(sp.get('end')) || start
  const [draft, setDraft] = useState({ path, start: start ? String(start) : '', end: end ? String(end) : '' })
  const enabled = !!symbolId || (!!path && start > 0)
  const q = useQuery({
    queryKey: ['timeline', repo.id, symbolId, path, start, end],
    queryFn: () => (symbolId ? api.symbolHistory(repo.id, symbolId) : api.rangeHistory(repo.id, path, start, Math.max(start, end))),
    enabled,
  })
  return (
    <div className="space-y-4">
      <Card title="Historical timeline">
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            setSp({ path: draft.path.trim(), start: draft.start, end: draft.end || draft.start })
          }}
        >
          <div className="min-w-64 flex-1">
            <label htmlFor="tl-path" className="label">File path</label>
            <input id="tl-path" className="input font-mono" required value={draft.path} onChange={(e) => setDraft({ ...draft, path: e.target.value })} />
          </div>
          <div className="w-28">
            <label htmlFor="tl-start" className="label">Start line</label>
            <input id="tl-start" type="number" min={1} required className="input" value={draft.start} onChange={(e) => setDraft({ ...draft, start: e.target.value })} />
          </div>
          <div className="w-28">
            <label htmlFor="tl-end" className="label">End line</label>
            <input id="tl-end" type="number" min={1} className="input" value={draft.end} onChange={(e) => setDraft({ ...draft, end: e.target.value })} />
          </div>
          <button type="submit" className="btn-secondary">Trace</button>
        </form>
        <p className="mt-2 text-xs text-slate-500">Tip: select a symbol or lines in the explorer and choose “Open full timeline”.</p>
      </Card>
      {!enabled && <EmptyState title="Choose code to trace">Enter a file and line range, or open a timeline from the explorer.</EmptyState>}
      {q.isLoading && <Spinner label="Tracing history (git log -L / blame)…" />}
      {q.isError && <ErrorState error={q.error} />}
      {q.data && (
        <Card
          title={
            <span>
              <Link className="link font-mono" to={codeHref(repo.id, q.data.path, q.data.start_line, q.data.end_line)}>
                {q.data.path}:{q.data.start_line}-{q.data.end_line}
              </Link>{' '}
              — {q.data.commits.length} commits
            </span>
          }
        >
          {q.data.path_history.length > 1 && <p className="mb-3 text-xs text-slate-600">Path history: {q.data.path_history.join(' ← ')}</p>}
          {q.data.warnings.map((w) => <p key={w} className="mb-2 text-xs text-amber-800">{w}</p>)}
          {q.data.commits.length === 0 ? <EmptyState title="No commits found for this range" /> : (
            <ol className="relative ml-1.5 border-l border-slate-200 pl-0" aria-label="Commits, newest first">
              {q.data.commits.map((c) => <TimelineItem key={c.sha} repoId={repo.id} c={c} introducedBy={q.data.introduced_by} />)}
            </ol>
          )}
        </Card>
      )}
    </div>
  )
}

export function TimelinePage() {
  const { id = '' } = useParams()
  return <RepoShell id={id}>{(repo) => <Timeline repo={repo} />}</RepoShell>
}
