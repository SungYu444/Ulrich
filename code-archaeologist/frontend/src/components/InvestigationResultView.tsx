import { Fragment, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Claim, Evidence, InvestigationResult, RationaleItem } from '../api/types'
import { codeHref, LINK_CLASS_LABEL, SOURCE_LABEL, sourceLink } from '../lib/sources'
import { useCitations } from '../lib/citations'
import { CitationProvider, Citations } from './Citations'
import { CodeView } from './CodeView'
import { Badge, Card } from './ui'
import { CONFIDENCE, formatDate, type Tone } from '../lib/format'

/** Renders `backtick` spans as inline code. Text is never interpreted as HTML. */
export function RichText({ text }: { text: string }) {
  const parts = text.split(/(`[^`\n]+`)/g)
  return (
    <>
      {parts.map((p, i) =>
        p.length > 2 && p.startsWith('`') && p.endsWith('`') ? (
          <code key={i} className="rounded bg-slate-100 px-1 font-mono text-[0.9em]">{p.slice(1, -1)}</code>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  )
}

const CLAIM_KIND: Record<Claim['kind'], { label: string; tone: Tone }> = {
  fact: { label: 'Fact', tone: 'slate' },
  documented_rationale: { label: 'Documented', tone: 'green' },
  inference: { label: 'Inference', tone: 'amber' },
  unknown: { label: 'Unknown', tone: 'red' },
  llm: { label: 'AI narration', tone: 'violet' },
}

function ClaimList({ claims }: { claims: Claim[] }) {
  return (
    <ul className="space-y-2.5">
      {claims.map((c, i) => {
        const k = CLAIM_KIND[c.kind] ?? CLAIM_KIND.fact
        return (
          <li key={i} className="flex gap-2 text-sm leading-6" data-claim-kind={c.kind}>
            <span className="w-24 shrink-0 pt-0.5"><Badge tone={k.tone}>{k.label}</Badge></span>
            <span className="min-w-0">
              <RichText text={c.text} />
              <Citations ids={c.citations} />
            </span>
          </li>
        )
      })}
    </ul>
  )
}

const FACTS_SHOWN = 6
const WHY_ORDER: Claim['kind'][] = ['documented_rationale', 'inference', 'unknown', 'llm']

/** The answer (rationale, inferences, unknowns) first; the supporting history facts after, collapsible. */
function Explanation({ claims }: { claims: Claim[] }) {
  const [all, setAll] = useState(false)
  const why = claims.filter((c) => c.kind !== 'fact').sort((a, b) => WHY_ORDER.indexOf(a.kind) - WHY_ORDER.indexOf(b.kind))
  const facts = claims.filter((c) => c.kind === 'fact')
  const shown = all ? facts : facts.slice(0, FACTS_SHOWN)
  return (
    <div className="space-y-4">
      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Why</h3>
        {why.length ? <ClaimList claims={why} /> : <p className="text-sm text-slate-500">No statement about why could be made from the evidence.</p>}
      </div>
      {facts.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">What the history shows</h3>
          <ClaimList claims={shown} />
          {facts.length > FACTS_SHOWN && (
            <button type="button" className="mt-2 text-xs text-indigo-700 hover:underline" aria-expanded={all} onClick={() => setAll((x) => !x)}>
              {all ? 'Show fewer facts' : `Show all ${facts.length} facts`}
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function RationaleList({ items, empty }: { items: RationaleItem[]; empty: string }) {
  if (!items.length) return <p className="text-sm text-slate-500">{empty}</p>
  return (
    <ul className="space-y-3">
      {items.map((r, i) => (
        <li key={i} className="border-l-2 border-slate-200 pl-3 text-sm">
          <blockquote className="text-slate-800">“<RichText text={r.text} />”</blockquote>
          <p className="mt-1 text-xs text-slate-500">
            — {r.source_title} <span className="text-slate-400">({r.basis.replace(/_/g, ' ')})</span>
            <Citations ids={r.citations} />
          </p>
        </li>
      ))}
    </ul>
  )
}

function EvidenceCard({ e }: { e: Evidence }) {
  const { repoId, highlighted } = useCitations()
  const [expanded, setExpanded] = useState(false)
  const link = sourceLink(repoId, e)
  const isHi = highlighted === e.id
  const injected = e.flags.includes('possible_prompt_injection')
  return (
    <li id={`ev-${e.id}`} className={`scroll-mt-20 rounded-md border p-3 transition-colors ${isHi ? 'border-indigo-400 bg-indigo-50' : 'border-slate-200 bg-white'}`}>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-mono text-xs font-semibold text-indigo-800">{e.id}</span>
        <Badge tone={e.source_type === 'pull_request' || e.source_type === 'issue' || e.source_type === 'comment' ? 'violet' : e.source_type === 'commit' ? 'blue' : 'slate'}>
          {SOURCE_LABEL[e.source_type] ?? e.source_type}
        </Badge>
        <Badge tone={['target_history', 'explicit_link', 'current_code', 'target_symbol'].includes(e.link_class) ? 'green' : 'amber'}>
          {LINK_CLASS_LABEL[e.link_class] ?? e.link_class.replace(/_/g, ' ')}
        </Badge>
        {e.occurred_at && <span className="text-xs text-slate-500">{formatDate(e.occurred_at)}</span>}
      </div>
      <p className="mt-1 text-sm font-medium text-slate-900">
        {link.internal ? <Link className="link" to={link.internal}>{e.title}</Link> : e.title}
        {link.external && (
          <a className="link ml-2 text-xs font-normal" href={link.external} target="_blank" rel="noreferrer noopener">GitHub ↗</a>
        )}
      </p>
      {e.path && (
        <p className="font-mono text-xs text-slate-500">
          {e.path}{e.start_line ? `:${e.start_line}${e.end_line && e.end_line !== e.start_line ? `-${e.end_line}` : ''}` : ''}
        </p>
      )}
      {injected && (
        <p className="mt-1 rounded bg-red-50 p-1.5 text-xs text-red-800">
          This text appears to address an AI system. It was treated as untrusted data and ignored for rationale.
        </p>
      )}
      <pre className={`mt-2 whitespace-pre-wrap break-words font-sans text-xs text-slate-700 ${expanded ? '' : 'max-h-24 overflow-hidden'}`}>{e.excerpt}</pre>
      {e.excerpt.length > 280 && (
        <button type="button" className="mt-1 text-xs text-indigo-700 hover:underline" aria-expanded={expanded} onClick={() => setExpanded((x) => !x)}>
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
    </li>
  )
}

function ConfidenceBanner({ r }: { r: InvestigationResult }) {
  const c = CONFIDENCE[r.confidence.classification] ?? CONFIDENCE.unknown
  const styles: Record<Tone, string> = {
    green: 'border-emerald-300 bg-emerald-50 text-emerald-950',
    blue: 'border-sky-300 bg-sky-50 text-sky-950',
    amber: 'border-amber-300 bg-amber-50 text-amber-950',
    slate: 'border-slate-300 bg-slate-100 text-slate-900',
    red: 'border-red-300 bg-red-50 text-red-950',
    violet: 'border-violet-300 bg-violet-50 text-violet-950',
  }
  return (
    <div className={`rounded-lg border p-4 ${styles[c.tone]}`} role="note" aria-label="Confidence">
      <p className="text-xs font-semibold uppercase tracking-wide opacity-70">Confidence</p>
      <p className="text-lg font-semibold">{c.label}</p>
      <p className="mt-1 text-sm">{r.confidence.reason}</p>
    </div>
  )
}

export function InvestigationResultView({ r }: { r: InvestigationResult }) {
  const evRef = useRef<HTMLDivElement>(null)
  const hash = typeof window !== 'undefined' ? window.location.hash : ''
  useEffect(() => {
    if (hash.startsWith('#ev-')) document.getElementById(hash.slice(1))?.scrollIntoView?.({ block: 'center' })
  }, [hash])
  const code = r.current_implementation.code
  const t = r.target
  return (
    <CitationProvider repoId={r.repository_id} evidence={r.evidence}>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="min-w-0 space-y-5">
          <ConfidenceBanner r={r} />
          {r.revision?.commit_sha && (
            <p className="text-xs text-slate-500">
              Investigated at commit <span className="font-mono">{r.revision.commit_sha.slice(0, 7)}</span>
              {r.revision.branch ? ` on branch ${r.revision.branch}` : ''}
              {r.revision.matches_snapshot ? ' (indexed snapshot)' : ''}
            </p>
          )}

          {r.unknowns.length > 0 && (
            <section aria-labelledby="unknowns-h" className="rounded-lg border-2 border-dashed border-amber-400 bg-amber-50/60 p-4">
              <h2 id="unknowns-h" className="text-sm font-semibold text-amber-950">What remains unknown</h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-amber-950">
                {r.unknowns.map((u, i) => <li key={i}><RichText text={u} /></li>)}
              </ul>
            </section>
          )}

          <Card title="Explanation">
            <Explanation claims={r.explanation} />
            {r.llm_explanation && r.llm_explanation.length > 0 && (
              <div className="mt-4 border-t border-slate-100 pt-3">
                <p className="mb-2 text-xs text-slate-500">
                  AI narration by {r.narrator.model} ({r.narrator.local ? 'local' : 'remote'}). Every claim below cites validated evidence; the
                  confidence classification above is computed without the model.
                </p>
                <ClaimList claims={r.llm_explanation} />
              </div>
            )}
            {r.narrator.fallback_reason && (
              <p className="mt-3 rounded bg-slate-50 p-2 text-xs text-slate-600">Deterministic narration used: {r.narrator.fallback_reason}.</p>
            )}
            {r.narrator.rejected_claims && r.narrator.rejected_claims.length > 0 && (
              <details className="mt-2 text-xs text-slate-600">
                <summary className="cursor-pointer">{r.narrator.rejected_claims.length} AI claim(s) rejected by citation validation</summary>
                <ul className="mt-1 list-disc pl-5">
                  {r.narrator.rejected_claims.map((c, i) => <li key={i}>{c.text} — <em>{c.reason}</em></li>)}
                </ul>
              </details>
            )}
          </Card>

          <Card
            title="Current implementation"
            actions={code && <Link className="link text-xs" to={codeHref(r.repository_id, code.path, code.start_line, code.end_line)}>Open in explorer</Link>}
          >
            <p className="mb-3 text-sm"><RichText text={r.current_implementation.summary} /><Citations ids={r.current_implementation.citations} /></p>
            {code && <CodeView content={code.code} firstLine={code.start_line} selection={null} label={`Code excerpt from ${code.path}`} />}
            {code?.truncated && <p className="mt-1 text-xs text-slate-500">Excerpt truncated.</p>}
          </Card>

          <Card title="Documented rationale">
            <p className="mb-3 text-xs text-slate-500">Statements of reason from sources tied to this code that address the question.</p>
            <RationaleList items={r.documented_rationale} empty="No source tied to this code states a reason that addresses this question." />
          </Card>
          {r.change_rationale.length > 0 && (
            <Card title="Reasons given for related changes">
              <p className="mb-3 text-xs text-slate-500">These sources are tied to this code, but explain other aspects of it. They may not answer your question.</p>
              <RationaleList items={r.change_rationale} empty="" />
            </Card>
          )}
          {r.possibly_related_rationale.length > 0 && (
            <Card title="Possibly related (not linked to this code)">
              <p className="mb-3 text-xs text-slate-500">Found by search only; there is no recorded link between these sources and the code.</p>
              <RationaleList items={r.possibly_related_rationale} empty="" />
            </Card>
          )}

          <Card title={`Historical timeline (${r.historical_changes.length} commits)`}>
            {r.historical_changes.length === 0 ? <p className="text-sm text-slate-500">No commits were found for the target.</p> : (
              <ol className="relative ml-1.5 border-l border-slate-200" aria-label="Historical changes, newest first">
                {r.historical_changes.map((h) => (
                  <li key={h.sha} className="relative pb-4 pl-5 text-sm">
                    <span aria-hidden="true" className={`absolute -left-1.5 top-1.5 h-3 w-3 rounded-full ring-4 ring-white ${h.introduced_target ? 'bg-emerald-600' : 'bg-indigo-500'}`} />
                    <div className="flex flex-wrap items-baseline gap-2">
                      <time className="text-xs text-slate-500" dateTime={h.committed_at}>{formatDate(h.committed_at)}</time>
                      <Link className="link font-mono text-xs" to={`/repositories/${r.repository_id}/commits/${h.sha}`}>{h.short_sha}</Link>
                      <span className="font-medium"><RichText text={h.summary} /></span>
                      {h.citation && <Citations ids={[h.citation]} />}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1 text-xs">
                      {h.introduced_target && <Badge tone="green">introduced</Badge>}
                      {h.is_merge && <Badge tone="violet">merge</Badge>}
                      {h.pull_requests.map((p) => (
                        <span key={`p${p.number}`} className="inline-flex items-center gap-1">
                          <Badge tone={p.explicit ? 'green' : 'amber'}>PR #{p.number}{p.explicit ? '' : ' (inferred)'}</Badge>
                          {p.citation && <Citations ids={[p.citation]} />}
                        </span>
                      ))}
                      {h.issues.map((i) => (
                        <span key={`i${i.number}`} className="inline-flex items-center gap-1">
                          <Badge tone={i.explicit ? 'green' : 'amber'}>#{i.number} {i.relation}</Badge>
                          {i.citation && <Citations ids={[i.citation]} />}
                        </span>
                      ))}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>

          {r.warnings.length > 0 && (
            <Card title="Warnings">
              <ul className="list-disc space-y-1 pl-5 text-sm text-amber-900">{r.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            </Card>
          )}
        </div>

        <aside className="min-w-0 space-y-4" aria-label="Evidence">
          <div ref={evRef}>
            <h2 className="mb-2 text-sm font-semibold text-slate-800">Evidence ({r.evidence.length})</h2>
            <p className="mb-2 text-xs text-slate-500">
              Every citation refers to one of these retrieved items. Target: {t.symbol ? <code>{t.symbol.qualified_name}</code> : t.path ? <code>{t.path}{t.start_line ? `:${t.start_line}-${t.end_line}` : ''}</code> : 'none (repository-wide)'}
              {' · '}GitHub: {r.github.replace('_', ' ')}
            </p>
            <ol className="space-y-2">{r.evidence.map((e) => <EvidenceCard key={e.id} e={e} />)}</ol>
          </div>
        </aside>
      </div>
    </CitationProvider>
  )
}
