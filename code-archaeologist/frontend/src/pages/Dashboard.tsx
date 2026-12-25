import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { AsciiPlate } from '../components/AsciiPlate'
import { PathText } from '../components/PathText'
import { Badge, Card, ConfidenceBadge, EmptyState, ErrorState, JobBadge, PageHeader, Spinner } from '../components/ui'
import { formatDateTime, shortSha } from '../lib/format'

function jobProgress(r: Repository): string | null {
  const j = r.latest_job
  if (!j || (j.status !== 'running' && j.status !== 'queued')) return null
  const p = j.progress as Record<string, number | string>
  if (p.phase && p.files_total) return `${p.phase}: ${p.files_done ?? 0}/${p.files_total} files`
  if (p.phase && p.commits_total) return `${p.phase}: ${p.commits_done ?? 0}/${p.commits_total} commits`
  return p.phase ? String(p.phase) : j.status
}

function RegisterForm() {
  const qc = useQueryClient()
  const [path, setPath] = useState('')
  const [name, setName] = useState('')
  const [owner, setOwner] = useState('')
  const [repo, setRepo] = useState('')
  const m = useMutation({
    mutationFn: async () => {
      const r = await api.registerRepository({
        path: path.trim(),
        name: name.trim() || undefined,
        github_owner: owner.trim() || undefined,
        github_repo: repo.trim() || undefined,
      })
      await api.startIndex(r.id, {})
      return r
    },
    onSuccess: () => {
      setPath('')
      setName('')
      setOwner('')
      setRepo('')
      void qc.invalidateQueries({ queryKey: ['repositories'] })
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (path.trim()) m.mutate()
  }
  return (
    <form onSubmit={submit} className="space-y-3" aria-label="Register a local repository">
      <div>
        <label htmlFor="reg-path" className="label">
          Local Git repository path <span className="text-[var(--signal)]">*</span>
        </label>
        <input id="reg-path" className="input font-mono" required value={path} onChange={(e) => setPath(e.target.value)} placeholder="C:\src\my-project or /home/me/src/project" />
        <p className="mt-1 meta">Must be inside a directory listed in ALLOWED_REPO_ROOTS on the server. Repository code is never executed.</p>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <div>
          <label htmlFor="reg-name" className="label">Display name</label>
          <input id="reg-name" className="input" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <label htmlFor="reg-owner" className="label">GitHub owner (optional)</label>
          <input id="reg-owner" className="input" value={owner} onChange={(e) => setOwner(e.target.value)} />
        </div>
        <div>
          <label htmlFor="reg-repo" className="label">GitHub repository (optional)</label>
          <input id="reg-repo" className="input" value={repo} onChange={(e) => setRepo(e.target.value)} />
        </div>
      </div>
      <button type="submit" className="btn-primary" disabled={m.isPending || !path.trim()}>
        {m.isPending ? 'Registering…' : 'Register and index'}
      </button>
      {m.isError && <ErrorState error={m.error} title="Registration failed" />}
    </form>
  )
}

function RepositoryRow({ r }: { r: Repository }) {
  const qc = useQueryClient()
  const index = useMutation({
    mutationFn: () => api.startIndex(r.id, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['repositories'] }),
  })
  const c = r.counts ?? {}
  const progress = jobProgress(r)
  const busy = r.latest_job?.status === 'running' || r.latest_job?.status === 'queued'
  return (
    <li className="flex flex-col gap-3 py-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-4 sm:gap-y-2">
      <div className="min-w-0 sm:flex-1">
        <Link to={`/repositories/${r.id}`} className="link font-medium">
          {r.name}
        </Link>
        <p className="font-mono text-xs leading-5 text-[var(--secondary)]" title={r.local_path}>
          <PathText value={r.local_path} />
        </p>
        <p className="mt-1 meta">
          {c.commits ?? 0} commits · {c.files ?? 0} files · {c.symbols ?? 0} symbols · {c.doc_chunks ?? 0} doc sections
          {r.github_owner ? ` · ${c.pull_requests ?? 0} PRs · ${c.issues ?? 0} issues` : ''}
        </p>
      </div>
      <div className="flex flex-col items-start gap-1 text-xs text-[var(--secondary)] sm:items-end">
        <JobBadge job={r.latest_job} />
        {progress && <span className="meta">{progress}</span>}
        {r.snapshot_commit_sha && (
          <span className="meta">
            {r.snapshot_branch} @ <span className="font-mono">{shortSha(r.snapshot_commit_sha)}</span>
          </span>
        )}
        {r.latest_job?.status === 'failed' && <span className="max-w-xs truncate text-[var(--signal)]" title={r.latest_job.error ?? ''}>{r.latest_job.error}</span>}
      </div>
      <button type="button" className="btn-secondary" onClick={() => index.mutate()} disabled={busy || index.isPending} aria-label={`Re-index ${r.name}`}>
        {busy ? 'Indexing…' : 'Re-index'}
      </button>
    </li>
  )
}

export function Dashboard() {
  const repos = useQuery({
    queryKey: ['repositories'],
    queryFn: api.repositories,
    refetchInterval: (q) => (q.state.data?.some((r) => r.latest_job && ['queued', 'running'].includes(r.latest_job.status)) ? 2000 : false),
  })
  const recent = useQuery({ queryKey: ['investigations', 'recent'], queryFn: () => api.investigations(undefined, 10) })
  const failed = useQuery({ queryKey: ['jobs', 'failed'], queryFn: () => api.jobs('failed', 10) })
  const repoName = (id: string) => repos.data?.find((r) => r.id === id)?.name ?? id.slice(0, 8)

  return (
    <>
      <PageHeader kicker="Archive / Dashboard" title="Dashboard" subtitle="Explain why code exists — with evidence from Git history, pull requests, issues and documentation." />
      <AsciiPlate kind="strata" />
      <div className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          <Card kicker="Catalog" title="Repositories">
            {repos.isLoading && <Spinner />}
            {repos.isError && <ErrorState error={repos.error} onRetry={() => void repos.refetch()} />}
            {repos.data && repos.data.length === 0 && <EmptyState title="No repositories registered yet">Register a local Git repository below to start.</EmptyState>}
            {repos.data && repos.data.length > 0 && (
              <ul className="divide-y divide-[var(--rule)]">
                {repos.data.map((r) => (
                  <RepositoryRow key={r.id} r={r} />
                ))}
              </ul>
            )}
          </Card>
          <Card kicker="Accession" title="Register a local repository">
            <RegisterForm />
          </Card>
        </div>
        <div className="space-y-5">
          <Card kicker="Field notes" title="Recent investigations" actions={<Link to="/investigate" className="link text-xs">New investigation</Link>}>
            {recent.isLoading && <Spinner />}
            {recent.isError && <ErrorState error={recent.error} />}
            {recent.data && recent.data.length === 0 && <EmptyState title="No investigations yet" />}
            {recent.data && recent.data.length > 0 && (
              <ul className="space-y-3">
                {recent.data.map((i) => (
                  <li key={i.id} className="border-b border-[var(--rule)] pb-3 last:border-b-0">
                    <Link to={`/investigations/${i.id}`} className="link narration text-sm font-medium">
                      {i.question}
                    </Link>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--secondary)]">
                      <ConfidenceBadge value={i.confidence} />
                      <span className="meta">{i.repository_name}</span>
                      {i.target.symbol && <span className="font-mono">{i.target.symbol}</span>}
                      <span className="meta">{formatDateTime(i.created_at)}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card kicker="Exceptions" title="Failed jobs">
            {failed.isLoading && <Spinner />}
            {failed.isError && <ErrorState error={failed.error} />}
            {failed.data && failed.data.length === 0 && <p className="text-sm text-[var(--secondary)]">No failed jobs.</p>}
            {failed.data && failed.data.length > 0 && (
              <ul className="space-y-2">
                {failed.data.map((j) => (
                  <li key={j.id} className="text-sm">
                    <div className="flex items-center gap-2">
                      <Badge tone="red">{j.kind}</Badge>
                      <Link to={`/repositories/${j.repository_id}`} className="link">
                        {repoName(j.repository_id)}
                      </Link>
                      <span className="meta">{formatDateTime(j.finished_at)}</span>
                    </div>
                    <p className="mt-1 break-words text-xs text-[var(--signal)]">{j.error}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  )
}
