import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { ErrorState } from './ui'

export interface InvestigationTarget {
  file_path?: string
  symbol?: string
  start_line?: number
  end_line?: number
  commit?: string
  branch?: string
}

const EXAMPLE_QUESTIONS = [
  'Why does this code exist?',
  'Why was this implemented this way?',
  'When and why was this last changed?',
]

/** Submits an investigation for a repository/target and navigates to the result page. */
export function InvestigateForm({ repositoryId, target, allowCloud }: { repositoryId: string; target: InvestigationTarget; allowCloud: boolean }) {
  const navigate = useNavigate()
  const [question, setQuestion] = useState('')
  const [narrator, setNarrator] = useState<'deterministic' | 'llm'>('deterministic')
  const [cloudConsent, setCloudConsent] = useState(false)
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, staleTime: 60_000 })
  const llm = system.data?.llm
  const llmAvailable = !!llm && llm.provider !== 'none'
  const llmIsRemote = llmAvailable && llm.endpoint_is_local === false
  const m = useMutation({
    mutationFn: () =>
      api.investigate({
        repository_id: repositoryId,
        question: question.trim(),
        ...target,
        narrator,
        allow_cloud_llm: narrator === 'llm' && llmIsRemote ? cloudConsent : false,
      }),
    onSuccess: (r) => {
      if (r.id) navigate(`/investigations/${r.id}`)
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (question.trim().length >= 3) m.mutate()
  }
  return (
    <form onSubmit={submit} className="space-y-3" aria-label="Ask a historical question">
      <div>
        <label htmlFor="inv-question" className="label">Question</label>
        <textarea
          id="inv-question"
          className="input min-h-[72px] font-serif"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Why does this function perform a manual permission check?"
          maxLength={1000}
          required
        />
        <div className="mt-1 flex flex-wrap gap-1">
          {EXAMPLE_QUESTIONS.map((q) => (
            <button key={q} type="button" className="border border-[var(--rule)] px-1.5 py-1 font-mono text-[10px] uppercase tracking-[0.04em] text-[var(--secondary)] hover:border-[var(--umber)] hover:text-[var(--umber)]" onClick={() => setQuestion(q)}>
              {q}
            </button>
          ))}
        </div>
      </div>
      <fieldset>
        <legend className="label">Explanation</legend>
        <div className="flex flex-col gap-1 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" name="narrator" value="deterministic" checked={narrator === 'deterministic'} onChange={() => setNarrator('deterministic')} />
            Deterministic (no AI model; works offline)
          </label>
          <label className={`flex items-center gap-2 ${llmAvailable ? '' : 'text-[var(--secondary)]'}`}>
            <input type="radio" name="narrator" value="llm" disabled={!llmAvailable} checked={narrator === 'llm'} onChange={() => setNarrator('llm')} />
            LLM narration{llmAvailable ? ` (${llm.provider}${llm.model ? ` · ${llm.model}` : ''}${llmIsRemote ? ', remote' : ', local'})` : ' (not configured)'}
          </label>
        </div>
        {narrator === 'llm' && llmIsRemote && (
          <label className="mt-2 flex items-start gap-2 border border-[rgba(154,118,98,.4)] bg-[rgba(154,118,98,.08)] p-2 text-xs text-[var(--ink)]">
            <input type="checkbox" checked={cloudConsent} onChange={(e) => setCloudConsent(e.target.checked)} disabled={!allowCloud} />
            <span>
              I authorize sending the retrieved evidence excerpts for this question to the remote model provider.
              {!allowCloud && ' (Disabled: this repository does not allow cloud LLMs. Change it in repository settings.)'}
            </span>
          </label>
        )}
      </fieldset>
      <button type="submit" className="btn-primary" disabled={m.isPending || question.trim().length < 3}>
        {m.isPending ? 'Investigating…' : 'Investigate'}
      </button>
      {m.isPending && <p role="status" className="meta">Collecting history, discussions and documentation…</p>}
      {m.isError && <ErrorState error={m.error} title="Investigation failed" />}
    </form>
  )
}
