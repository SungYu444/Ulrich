import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { PathText } from '../components/PathText'
import { RepoShell } from '../components/RepoShell'
import { Badge, Card, ErrorState, Spinner } from '../components/ui'
import { formatDate, shortSha } from '../lib/format'
import { codeHref } from '../lib/sources'

function Discussion({ repo, kind, number }: { repo: Repository; kind: 'pull' | 'issue'; number: number }) {
  const q = useQuery({
    queryKey: [kind, repo.id, number],
    queryFn: () => (kind === 'pull' ? api.pull(repo.id, number) : api.issue(repo.id, number)),
  })
  if (q.isLoading) return <Spinner />
  if (q.isError) return <ErrorState error={q.error} title={`${kind === 'pull' ? 'Pull request' : 'Issue'} #${number} not available`} />
  const d = q.data!
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Card
          kicker={`Discussion / ${kind === 'pull' ? 'Pull request' : 'Issue'} ${d.number}`}
          title={`${kind === 'pull' ? 'PR' : 'Issue'} #${d.number}: ${d.title}`}
          actions={<a className="link text-xs" href={d.html_url} target="_blank" rel="noreferrer noopener">Open on GitHub ↗</a>}
        >
          <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-[var(--secondary)]">
            <Badge tone={d.merged_at ? 'violet' : d.state === 'open' ? 'green' : 'slate'}>{d.merged_at ? 'merged' : d.state}</Badge>
            {d.author_login && <span className="meta">by {d.author_login}</span>}
            <span className="meta">opened {formatDate(d.created_at)}</span>
            {d.merged_at && <span className="meta">merged {formatDate(d.merged_at)}</span>}
          </div>
          <p className="mb-2 meta">Text below is untrusted repository discussion, shown as plain text (secrets redacted).</p>
          <pre className="narration whitespace-pre-wrap break-words border border-[var(--rule)] bg-[rgba(55,54,48,.04)] p-3 text-sm text-[var(--ink)]">{d.body || '(no description)'}</pre>
        </Card>
        <Card kicker="Thread" title={`Comments (${d.comments?.length ?? 0})`}>
          {!d.comments?.length && <p className="text-sm text-[var(--secondary)]">No comments were synced.</p>}
          <ol className="space-y-3">
            {d.comments?.map((c) => (
              <li key={`${c.kind}-${c.id}`} className="border border-[var(--rule)] p-3">
                <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-[var(--secondary)]">
                  <Badge>{c.kind.replace('_', ' ')}</Badge>
                  <span className="meta">{c.author_login ?? 'unknown'}</span>
                  <span className="meta">{formatDate(c.created_at)}</span>
                  {c.path && (
                    <Link className="link min-w-0 font-mono" to={codeHref(repo.id, c.path, c.line)}>
                      <PathText value={`${c.path}${c.line ? `:${c.line}` : ''}`} />
                    </Link>
                  )}
                  {c.html_url && <a className="link ml-auto" href={c.html_url} target="_blank" rel="noreferrer noopener">GitHub ↗</a>}
                </div>
                <pre className="narration whitespace-pre-wrap break-words text-sm">{c.body}</pre>
              </li>
            ))}
          </ol>
        </Card>
      </div>
      <div className="space-y-4">
        {d.commits && (
          <Card kicker="Linked commits" title={`Commits (${d.commits.length})`}>
            <ul className="space-y-1.5 text-sm">
              {d.commits.map((c) => (
                <li key={c.sha} className="flex flex-wrap items-baseline gap-2">
                  {c.indexed ? (
                    <Link className="link font-mono text-xs" to={`/repositories/${repo.id}/commits/${c.sha}`}>{shortSha(c.sha)}</Link>
                  ) : <span className="font-mono text-xs text-[var(--secondary)]" title="Not on the indexed branch">{shortSha(c.sha)}</span>}
                  <span className="min-w-0 flex-1 truncate" title={c.summary ?? ''}>{c.summary ?? '(not indexed)'}</span>
                  <Badge tone={c.explicit ? 'green' : 'amber'}>{c.explicit ? 'explicit' : 'inferred'}</Badge>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {d.issues && (
          <Card kicker="Links" title="Linked issues">
            {d.issues.length === 0 && <p className="text-sm text-[var(--secondary)]">No linked issues.</p>}
            <ul className="space-y-1.5 text-sm">
              {d.issues.map((i) => (
                <li key={i.number}>
                  <Link className="link" to={`/repositories/${repo.id}/issues/${i.number}`}>#{i.number} {i.title}</Link>{' '}
                  <Badge tone={i.explicit ? 'green' : 'amber'}>{i.relation}</Badge>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {d.links && (
          <Card kicker="Back references" title="Referenced by">
            {d.links.length === 0 && <p className="text-sm text-[var(--secondary)]">No pull request or commit references this issue.</p>}
            <ul className="space-y-1.5 text-sm">
              {d.links.map((l) => (
                <li key={`${l.source_type}-${l.source_ref}`}>
                  {l.source_type === 'pull_request' ? (
                    <Link className="link" to={`/repositories/${repo.id}/pulls/${l.source_ref}`}>PR #{l.source_ref} {l.pr_title}</Link>
                  ) : (
                    <Link className="link" to={`/repositories/${repo.id}/commits/${l.source_ref}`}>
                      <span className="font-mono">{shortSha(l.source_ref)}</span> {l.commit_summary}
                    </Link>
                  )}{' '}
                  <Badge tone={l.explicit ? 'green' : 'amber'}>{l.relation}</Badge>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </div>
  )
}

export function DiscussionPage({ kind }: { kind: 'pull' | 'issue' }) {
  const { id = '', number = '' } = useParams()
  return <RepoShell id={id}>{(repo) => <Discussion repo={repo} kind={kind} number={Number(number)} />}</RepoShell>
}
