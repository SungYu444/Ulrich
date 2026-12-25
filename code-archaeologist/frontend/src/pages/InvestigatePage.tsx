import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { InvestigateForm, type InvestigationTarget } from '../components/InvestigateForm'
import { RepoSelect } from '../components/RepoSelect'
import { Card, ConfidenceBadge, EmptyState, ErrorState, PageHeader, Spinner } from '../components/ui'
import { formatDateTime } from '../lib/format'

export function InvestigatePage() {
  const [sp] = useSearchParams()
  const [repoId, setRepoId] = useState(sp.get('repo') ?? '')
  const [path, setPath] = useState('')
  const [symbol, setSymbol] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [commit, setCommit] = useState(sp.get('commit') ?? '')
  const [branch, setBranch] = useState(sp.get('branch') ?? '')
  const repos = useQuery({ queryKey: ['repositories'], queryFn: api.repositories })
  const repo = repos.data?.find((r) => r.id === repoId)
  const files = useQuery({ queryKey: ['files', repoId], queryFn: () => api.files(repoId), enabled: !!repoId })
  const pathValid = !!files.data?.some((f) => f.path === path)
  const symbols = useQuery({ queryKey: ['symbols', repoId, path], queryFn: () => api.symbols(repoId, { path, limit: 500 }), enabled: !!repoId && pathValid })
  const history = useQuery({ queryKey: ['investigations', repoId], queryFn: () => api.investigations(repoId || undefined, 20) })

  const target: InvestigationTarget = {}
  if (pathValid) target.file_path = path
  if (pathValid && symbol) target.symbol = symbol
  else if (pathValid && Number(start) > 0) {
    target.start_line = Number(start)
    target.end_line = Math.max(Number(start), Number(end) || Number(start))
  }
  if (commit.trim()) target.commit = commit.trim()
  if (branch.trim()) target.branch = branch.trim()

  return (
    <>
      <PageHeader title="Investigate" subtitle="Ask why code exists. Answers are built from retrieved evidence only; unknown reasons are reported as unknown." />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <Card title="1. Choose what to investigate">
          <div className="grid gap-3 sm:grid-cols-2">
            <RepoSelect
              value={repoId}
              onChange={(v) => {
                setRepoId(v)
                setPath('')
                setSymbol('')
              }}
            />
            <div>
              <label htmlFor="inv-path" className="label">File (optional)</label>
              <input
                id="inv-path"
                className="input font-mono"
                list="inv-files"
                value={path}
                disabled={!repoId}
                onChange={(e) => {
                  setPath(e.target.value)
                  setSymbol('')
                }}
                placeholder={repoId ? 'Start typing a path…' : 'Select a repository first'}
                aria-invalid={!!path && !!files.data && !pathValid}
              />
              <datalist id="inv-files">{files.data?.filter((f) => !f.is_deleted).map((f) => <option key={f.path} value={f.path} />)}</datalist>
              {path && files.data && !pathValid && <p className="mt-1 text-xs text-amber-800">Not an indexed file path.</p>}
            </div>
            <div>
              <label htmlFor="inv-symbol" className="label">Function / class (optional)</label>
              <select id="inv-symbol" className="input font-mono" value={symbol} onChange={(e) => setSymbol(e.target.value)} disabled={!pathValid || !symbols.data?.length}>
                <option value="">{pathValid ? (symbols.data?.length ? 'Whole file or line range' : 'No symbols in file') : '—'}</option>
                {symbols.data?.map((s) => (
                  <option key={s.id} value={s.qualified_name}>{`${s.kind} ${s.qualified_name} (${s.start_line}–${s.end_line})`}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="inv-start" className="label">Start line</label>
                <input id="inv-start" type="number" min={1} className="input" value={start} disabled={!pathValid || !!symbol} onChange={(e) => setStart(e.target.value)} />
              </div>
              <div>
                <label htmlFor="inv-end" className="label">End line</label>
                <input id="inv-end" type="number" min={1} className="input" value={end} disabled={!pathValid || !!symbol} onChange={(e) => setEnd(e.target.value)} />
              </div>
            </div>
            <div>
              <label htmlFor="inv-commit" className="label">Commit (optional)</label>
              <input id="inv-commit" className="input font-mono" value={commit} disabled={!repoId} onChange={(e) => setCommit(e.target.value)} placeholder="SHA, or leave blank for the indexed snapshot" />
            </div>
            <div>
              <label htmlFor="inv-branch" className="label">Branch (optional)</label>
              <input id="inv-branch" className="input font-mono" value={branch} disabled={!repoId} onChange={(e) => setBranch(e.target.value)} placeholder="Local branch name" />
            </div>
          </div>
          {pathValid && (
            <p className="mt-3 text-xs text-slate-500">
              Prefer browsing? <Link className="link" to={`/repositories/${repoId}?path=${encodeURIComponent(path)}`}>Open this file in the explorer</Link> and select lines directly.
            </p>
          )}
          <hr className="my-4 border-slate-100" />
          <h2 className="mb-2 text-sm font-semibold text-slate-800">2. Ask your question</h2>
          {repoId ? <InvestigateForm repositoryId={repoId} target={target} allowCloud={!!repo?.allow_cloud_llm} /> : <p className="text-sm text-slate-500">Select a repository to continue.</p>}
        </Card>
        <Card title="Previous investigations">
          {history.isLoading && <Spinner />}
          {history.isError && <ErrorState error={history.error} />}
          {history.data?.length === 0 && <EmptyState title="None yet" />}
          <ul className="space-y-3">
            {history.data?.map((i) => (
              <li key={i.id}>
                <Link className="link text-sm" to={`/investigations/${i.id}`}>{i.question}</Link>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <ConfidenceBadge value={i.confidence} />
                  {i.target.symbol && <span className="font-mono">{i.target.symbol}</span>}
                  {!i.target.symbol && i.target.file_path && <span className="font-mono">{i.target.file_path}</span>}
                  {i.target.commit && <span className="font-mono">{i.target.commit.slice(0, 7)}</span>}
                  {i.target.branch && <span className="font-mono">{i.target.branch}</span>}
                  <span>{formatDateTime(i.created_at)}</span>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  )
}
