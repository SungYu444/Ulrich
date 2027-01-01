import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { PathText } from '../components/PathText'
import { RepoShell } from '../components/RepoShell'
import { Badge, Card, EmptyState, ErrorState, Spinner } from '../components/ui'
import { formatDate, shortSha } from '../lib/format'
import { codeHref } from '../lib/sources'

const PAGE = 50

function Commits({ repo }: { repo: Repository }) {
  const [sp, setSp] = useSearchParams()
  const path = sp.get('path') ?? ''
  const page = Math.max(0, Number(sp.get('page')) || 0)
  const [draft, setDraft] = useState(path)
  const q = useQuery({
    queryKey: ['commits', repo.id, path, page],
    queryFn: () => api.commits(repo.id, { path: path || undefined, limit: PAGE, offset: page * PAGE }),
  })
  const go = (patch: Record<string, string>) => setSp({ ...Object.fromEntries(sp), ...patch })
  return (
    <Card kicker="Log" title="Commit history">
      <form
        className="mb-4 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          go({ path: draft.trim(), page: '0' })
        }}
      >
        <div className="min-w-0 flex-1 basis-full sm:basis-64">
          <label htmlFor="commit-path" className="label">Filter by file path (follows renames)</label>
          <input id="commit-path" className="input font-mono" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="src/module/file.py" />
        </div>
        <button type="submit" className="btn-secondary">Filter</button>
      </form>
      {q.isLoading && <Spinner />}
      {q.isError && <ErrorState error={q.error} onRetry={() => void q.refetch()} />}
      {q.data && q.data.length === 0 && <EmptyState title="No commits found" />}
      {q.data && q.data.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="commit-log w-full text-left font-mono text-[12px]">
              <thead className="kicker">
                <tr>
                  <th scope="col" className="py-2 pr-3">Commit</th>
                  <th scope="col" className="py-2 pr-3">Message</th>
                  <th scope="col" className="py-2 pr-3">Author</th>
                  <th scope="col" className="py-2 pr-3">Date</th>
                  <th scope="col" className="py-2">Change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rule)]">
                {q.data.map((c) => (
                  <tr key={c.sha}>
                    <td className="py-1.5 pr-3" data-label="Commit">
                      <Link className="link font-mono" to={`/repositories/${repo.id}/commits/${c.sha}`}>{shortSha(c.sha)}</Link>
                    </td>
                    <td className="max-w-xl py-1.5 pr-3 font-serif text-[13px]" data-label="Message">
                      <span className="block whitespace-normal sm:line-clamp-1" title={c.summary}>{c.summary}</span>
                    </td>
                    <td className="py-1.5 pr-3 text-[var(--secondary)]" data-label="Author">{c.author_name}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap text-[var(--secondary)]" data-label="Date">{formatDate(c.committed_at)}</td>
                    <td className="py-1.5" data-label="Change">
                      <span className="flex flex-wrap gap-1">
                        {c.is_merge && <Badge tone="violet">merge</Badge>}
                        {c.change_type && <Badge>{c.change_type}</Badge>}
                        {c.path && c.path !== path && <PathText className="font-mono text-xs text-[var(--secondary)]" value={c.path} />}
                        {!c.is_merge && !c.change_type && !(c.path && c.path !== path) && <span className="text-[var(--secondary)]">—</span>}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <div className="mt-4 flex gap-2">
        <button type="button" className="btn-secondary" disabled={page === 0} onClick={() => go({ page: String(page - 1) })}>Newer</button>
        <button type="button" className="btn-secondary" disabled={!q.data || q.data.length < PAGE} onClick={() => go({ page: String(page + 1) })}>Older</button>
      </div>
    </Card>
  )
}

export function CommitsPage() {
  const { id = '' } = useParams()
  return <RepoShell id={id}>{(repo) => <Commits repo={repo} />}</RepoShell>
}

function CommitDetailView({ repo, sha }: { repo: Repository; sha: string }) {
  const q = useQuery({ queryKey: ['commit', repo.id, sha], queryFn: () => api.commit(repo.id, sha) })
  if (q.isLoading) return <Spinner />
  if (q.isError) return <ErrorState error={q.error} title="Commit not found" />
  const c = q.data!
  const ghUrl = repo.github_owner ? `https://github.com/${repo.github_owner}/${repo.github_repo}/commit/${c.sha}` : null
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Card
          kicker={`Evidence / Commit ${shortSha(c.sha)}`}
          title={<span className="break-all font-mono normal-case tracking-normal">{c.sha}</span>}
          actions={
            <span className="flex flex-wrap gap-3">
              <Link className="link text-xs" to={`/investigate?repo=${repo.id}&commit=${c.sha}`}>Investigate this commit</Link>
              {ghUrl && <a className="link text-xs" href={ghUrl} target="_blank" rel="noreferrer noopener">View on GitHub ↗</a>}
            </span>
          }
        >
          <dl className="meta-grid mb-3 text-sm">
            <dt className="kicker">Author</dt>
            <dd>{c.author_name ?? '—'}</dd>
            <dt className="kicker">Committed</dt>
            <dd className="font-mono text-xs">{formatDate(c.committed_at)}</dd>
            <dt className="kicker">Parents</dt>
            <dd className="flex flex-wrap gap-2">
              {c.parents.length === 0 && <span>root commit</span>}
              {c.parents.map((p) => (
                <Link key={p} className="link font-mono" to={`/repositories/${repo.id}/commits/${p}`}>{shortSha(p)}</Link>
              ))}
              {c.is_merge && <Badge tone="violet">merge commit</Badge>}
            </dd>
          </dl>
          <pre className="whitespace-pre-wrap break-words border border-[var(--rule)] bg-[rgba(55,54,48,.04)] p-3 font-mono text-sm text-[var(--ink)]">{c.message ?? c.summary}</pre>
        </Card>
        <Card kicker="Files" title={`Files changed (${c.files.length})`}>
          {c.is_merge && <p className="mb-2 meta">For merge commits, changes are listed relative to the first parent.</p>}
          {c.files.length === 0 ? <p className="text-sm text-[var(--secondary)]">No file changes recorded.</p> : (
            <ul className="space-y-1 text-sm">
              {c.files.map((f) => (
                <li key={`${f.old_path ?? ''}${f.path}`} className="flex flex-wrap items-center gap-2">
                  <Badge tone={f.change_type === 'D' ? 'red' : f.change_type === 'A' ? 'green' : f.change_type === 'R' ? 'violet' : 'slate'}>{f.change_type}</Badge>
                  {f.change_type === 'D' ? <PathText className="font-mono text-xs" value={f.path} /> : (
                    <Link className="link font-mono text-xs" to={codeHref(repo.id, f.path, null, null, c.sha)}><PathText value={f.path} /></Link>
                  )}
                  {f.old_path && <span className="font-mono text-xs text-[var(--secondary)]">← <PathText value={f.old_path} /></span>}
                  {f.additions !== null && (
                    <span className="font-mono text-xs">
                      <span className="text-[#3f4a3c]">+{f.additions}</span> <span className="text-[var(--signal)]">−{f.deletions}</span>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <div className="space-y-4">
        <Card kicker="Discussion" title="Pull requests">
          {c.pull_requests === null && <p className="text-sm text-[var(--secondary)]">GitHub is not configured or synced for this repository.</p>}
          {c.pull_requests?.length === 0 && <p className="text-sm text-[var(--secondary)]">No pull request is associated with this commit.</p>}
          <ul className="space-y-2 text-sm">
            {c.pull_requests?.map((p) => (
              <li key={p.number}>
                <Link className="link" to={`/repositories/${repo.id}/pulls/${p.number}`}>#{p.number} {p.title}</Link>
                <div className="mt-0.5 flex gap-1">
                  <Badge tone={p.explicit ? 'green' : 'amber'}>{p.explicit ? 'explicit link' : 'inferred link'}</Badge>
                  <span className="meta">{p.sources.join(', ')}</span>
                </div>
              </li>
            ))}
          </ul>
        </Card>
        <Card kicker="Discussion" title="Issues">
          {c.issues === null && <p className="text-sm text-[var(--secondary)]">GitHub is not configured or synced for this repository.</p>}
          {c.issues?.length === 0 && <p className="text-sm text-[var(--secondary)]">No issue is linked to this commit.</p>}
          <ul className="space-y-2 text-sm">
            {c.issues?.map((i) => (
              <li key={i.number}>
                <Link className="link" to={`/repositories/${repo.id}/issues/${i.number}`}>#{i.number} {i.title}</Link>
                <div className="mt-0.5 flex gap-1">
                  <Badge tone={i.explicit ? 'green' : 'amber'}>{i.relation}</Badge>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  )
}

export function CommitPage() {
  const { id = '', sha = '' } = useParams()
  return <RepoShell id={id}>{(repo) => <CommitDetailView repo={repo} sha={sha} />}</RepoShell>
}
