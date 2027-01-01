import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { InvestigationResultView, RichText } from '../components/InvestigationResultView'
import { ErrorState, PageHeader, Spinner } from '../components/ui'
import { formatDateTime } from '../lib/format'

export function InvestigationPage() {
  const { invId = '' } = useParams()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const q = useQuery({ queryKey: ['investigation', invId], queryFn: () => api.investigation(invId) })
  const repo = useQuery({ queryKey: ['repository', q.data?.repository_id], queryFn: () => api.repository(q.data!.repository_id), enabled: !!q.data })
  const del = useMutation({
    mutationFn: () => api.deleteInvestigation(invId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['investigations'] })
      navigate('/investigate')
    },
  })
  if (q.isLoading) return <Spinner label="Loading investigation…" />
  if (q.isError) return <ErrorState error={q.error} title="Investigation not found" />
  const r = q.data!
  return (
    <>
      <PageHeader
        kicker="Archive / Investigation"
        tone="report"
        title={<RichText text={r.question} />}
        subtitle={
          <span className="flex flex-wrap gap-x-3 font-mono text-[11px] tracking-[0.04em]">
            {repo.data && <Link className="link" to={`/repositories/${repo.data.id}`}>{repo.data.name}</Link>}
            <span>{formatDateTime(r.created_at)}</span>
            <span>{r.narrator.kind === 'llm' ? `narrated by ${r.narrator.model}` : 'deterministic narration'}</span>
            {r.timings_ms.total_ms !== undefined && <span>{r.timings_ms.total_ms} ms</span>}
          </span>
        }
        actions={
          <>
            <Link className="btn-secondary" to={`/investigate?repo=${r.repository_id}`}>Ask another</Link>
            <button type="button" className="btn-danger" disabled={del.isPending} onClick={() => del.mutate()}>Delete</button>
          </>
        }
      />
      {del.isError && <ErrorState error={del.error} title="Delete failed" />}
      <InvestigationResultView r={r} />
    </>
  )
}
