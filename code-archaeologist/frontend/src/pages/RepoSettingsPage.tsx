import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { RepoShell } from '../components/RepoShell'
import { Badge, Card, ErrorState, JobBadge, Spinner } from '../components/ui'
import { formatDateTime } from '../lib/format'

function GithubCard({ repo }: { repo: Repository }) {
  const qc = useQueryClient()
  const status = useQuery({
    queryKey: ['github-status', repo.id],
    queryFn: () => api.githubStatus(repo.id),
    refetchInterval: (q) => (q.state.data?.jobs.some((j) => ['queued', 'running'].includes(j.status)) ? 2000 : false),
  })
  const sync = useMutation({
    mutationFn: (full: boolean) => api.githubSync(repo.id, full),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['github-status', repo.id] }),
  })
  const s = status.data
  const busy = s?.jobs.some((j) => ['queued', 'running'].includes(j.status))
  return (
    <Card kicker="Remote catalog" title="GitHub metadata (read-only)">
      {status.isLoading && <Spinner />}
      {status.isError && <ErrorState error={status.error} />}
      {s && (
        <div className="space-y-3 text-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="kicker">Repository</dt>
            <dd>{s.github ?? 'not configured'}</dd>
            <dt className="kicker">Token</dt>
            <dd>{s.token_configured ? <Badge tone="green">configured on server</Badge> : <Badge>none (60 requests/hour)</Badge>}</dd>
            <dt className="kicker">Last success</dt>
            <dd className="font-mono text-xs">{formatDateTime(s.state?.last_success_at)}</dd>
            {s.state?.rate_limit_remaining !== null && s.state?.rate_limit_remaining !== undefined && (
              <>
                <dt className="kicker">Rate limit left</dt>
                <dd>{s.state.rate_limit_remaining}</dd>
              </>
            )}
            {s.state?.last_error && (
              <>
                <dt className="kicker">Last error</dt>
                <dd className="text-[var(--signal)]">{s.state.last_error}</dd>
              </>
            )}
            <dt className="kicker">Latest job</dt>
            <dd><JobBadge job={s.jobs[0]} /></dd>
          </dl>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" disabled={!s.configured || busy || sync.isPending} onClick={() => sync.mutate(false)}>
              {busy ? 'Syncing…' : 'Sync (incremental)'}
            </button>
            <button type="button" className="btn-secondary" disabled={!s.configured || busy || sync.isPending} onClick={() => sync.mutate(true)}>
              Full re-sync
            </button>
          </div>
          {sync.isError && <ErrorState error={sync.error} title="Sync could not start" />}
          <p className="meta">Only GET requests are made to api.github.com. Nothing is ever written to GitHub.</p>
        </div>
      )}
    </Card>
  )
}

function SettingsForm({ repo }: { repo: Repository }) {
  const qc = useQueryClient()
  const [form, setForm] = useState({
    name: repo.name,
    default_branch: repo.default_branch ?? '',
    github_owner: repo.github_owner ?? '',
    github_repo: repo.github_repo ?? '',
    allow_cloud_llm: repo.allow_cloud_llm,
    exclude_patterns: (repo.exclude_patterns ?? []).join('\n'),
  })
  const m = useMutation({
    mutationFn: () =>
      api.updateRepository(repo.id, {
        name: form.name.trim(),
        default_branch: form.default_branch.trim() || null,
        github_owner: form.github_owner.trim() || null,
        github_repo: form.github_repo.trim() || null,
        allow_cloud_llm: form.allow_cloud_llm,
        exclude_patterns: form.exclude_patterns.split('\n').map((x) => x.trim()).filter(Boolean),
      }),
    onSuccess: (r) => {
      qc.setQueryData(['repository', repo.id], r)
      void qc.invalidateQueries({ queryKey: ['github-status', repo.id] })
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    m.mutate()
  }
  const branches = repo.branches ?? []
  return (
    <Card kicker="Record" title="Repository settings">
      <form onSubmit={submit} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="rs-name" className="label">Display name</label>
            <input id="rs-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
          <div>
            <label htmlFor="rs-branch" className="label">Default branch to index</label>
            <input id="rs-branch" className="input" list="rs-branches" value={form.default_branch} onChange={(e) => setForm({ ...form, default_branch: e.target.value })} />
            <datalist id="rs-branches">{branches.map((b) => <option key={b} value={b} />)}</datalist>
          </div>
          <div>
            <label htmlFor="rs-owner" className="label">GitHub owner</label>
            <input id="rs-owner" className="input" value={form.github_owner} onChange={(e) => setForm({ ...form, github_owner: e.target.value })} />
          </div>
          <div>
            <label htmlFor="rs-repo" className="label">GitHub repository</label>
            <input id="rs-repo" className="input" value={form.github_repo} onChange={(e) => setForm({ ...form, github_repo: e.target.value })} />
          </div>
        </div>
        <div>
          <label htmlFor="rs-exclude" className="label">Exclusion patterns (one glob per line, applied on next index)</label>
          <textarea id="rs-exclude" className="input min-h-[80px] font-mono" value={form.exclude_patterns} onChange={(e) => setForm({ ...form, exclude_patterns: e.target.value })} placeholder={'docs/generated/**\n*.min.js'} />
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={form.allow_cloud_llm} onChange={(e) => setForm({ ...form, allow_cloud_llm: e.target.checked })} />
          <span>
            Allow sending evidence excerpts from this repository to a <strong>remote</strong> LLM provider.
            <span className="mt-1 block meta">Also requires server opt-in (ALLOW_CLOUD_LLM) and per-question consent. Off by default.</span>
          </span>
        </label>
        <button type="submit" className="btn-primary" disabled={m.isPending}>{m.isPending ? 'Saving…' : 'Save settings'}</button>
        {m.isSuccess && <p role="status" className="text-sm text-[#3f4a3c]">Saved.</p>}
        {m.isError && <ErrorState error={m.error} title="Could not save" />}
      </form>
    </Card>
  )
}

function DangerZone({ repo }: { repo: Repository }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [confirm, setConfirm] = useState('')
  const m = useMutation({
    mutationFn: () => api.deleteRepository(repo.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['repositories'] })
      navigate('/')
    },
  })
  return (
    <Card kicker="Deaccession" title="Delete indexed data">
      <p className="mb-3 text-sm text-[var(--ink)]">
        Removes this repository and <strong>all</strong> indexed data (commits, files, symbols, documents, GitHub metadata, embeddings and saved
        investigations) from the database. The Git repository on disk is not touched.
      </p>
      <label htmlFor="rs-confirm" className="label">Type the repository name ({repo.name}) to confirm</label>
      <div className="flex flex-wrap gap-2">
        <input id="rs-confirm" className="input max-w-xs" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        <button type="button" className="btn-danger" disabled={confirm !== repo.name || m.isPending} onClick={() => m.mutate()}>
          {m.isPending ? 'Deleting…' : 'Delete repository data'}
        </button>
      </div>
      {m.isError && <div className="mt-2"><ErrorState error={m.error} title="Delete failed" /></div>}
    </Card>
  )
}

export function RepoSettingsPage() {
  const { id = '' } = useParams()
  return (
    <RepoShell id={id}>
      {(repo) => (
        <div className="grid gap-4 xl:grid-cols-2">
          <div className="space-y-4">
            <SettingsForm repo={repo} />
            <DangerZone repo={repo} />
          </div>
          <GithubCard repo={repo} />
        </div>
      )}
    </RepoShell>
  )
}
