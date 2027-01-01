import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { getApiKey, setApiKey } from '../api/http'
import { api } from '../api/client'
import { AsciiPlate } from '../components/AsciiPlate'
import { Badge, Card, ErrorState, PageHeader, Spinner } from '../components/ui'

function Row({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="kicker">{k}</dt>
      <dd>{children}</dd>
    </>
  )
}

export function SettingsPage() {
  const q = useQuery({ queryKey: ['system'], queryFn: api.system })
  const [key, setKey] = useState(getApiKey())
  const [saved, setSaved] = useState(false)
  const save = (e: FormEvent) => {
    e.preventDefault()
    setApiKey(key.trim())
    setSaved(true)
  }
  const s = q.data
  return (
    <>
      <PageHeader kicker="Archive / Settings" title="Settings" subtitle="Server configuration is read-only here; change it with environment variables (see docs/setup.md)." />
      <AsciiPlate kind="ledger" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card kicker="Privacy log" title="Privacy: what leaves this machine">
          {q.isLoading && <Spinner />}
          {q.isError && <ErrorState error={q.error} />}
          {s && (
            <div className="space-y-3 text-sm">
              <dl className="meta-grid">
                <Row k="LLM narration">
                  {s.llm.provider === 'none' ? (
                    <><Badge tone="green">disabled</Badge> <span className="meta">Explanations are fully deterministic.</span></>
                  ) : (
                    <>
                      {s.llm.provider}{s.llm.model ? ` · ${s.llm.model}` : ''}{' '}
                      {s.llm.endpoint_is_local ? <Badge tone="green">local endpoint</Badge> : <Badge tone="amber">remote endpoint</Badge>}
                      <span className="mt-1 block meta">
                        {s.llm.endpoint_is_local
                          ? 'Evidence excerpts are sent only to the local model server.'
                          : s.llm.cloud_allowed_by_deployment
                            ? 'Evidence excerpts are sent to the remote provider only for repositories that allow it and with per-question consent.'
                            : 'Remote use is blocked by server configuration (ALLOW_CLOUD_LLM=false).'}
                      </span>
                    </>
                  )}
                </Row>
                <Row k="Embeddings">
                  {s.embeddings.provider}{s.embeddings.model ? ` · ${s.embeddings.model}` : ''}{' '}
                  {s.embeddings.leaves_machine ? <Badge tone="amber">sends text to provider</Badge> : <Badge tone="green">computed locally</Badge>}
                  {s.embeddings.vector_search && (
                    <span className="block text-xs text-slate-500">Vector search: {s.embeddings.vector_search}</span>
                  )}
                </Row>
                <Row k="GitHub">
                  {s.github.token_configured ? <Badge tone="blue">token configured</Badge> : <Badge>anonymous</Badge>}
                  <span className="mt-1 block meta">Only read requests for owner/repo you configure; repository content is never uploaded.</span>
                </Row>
                <Row k="Deployment mode">
                  {s.deployment_mode} {s.api_key_required && <Badge tone="blue">API key required</Badge>}
                </Row>
                <Row k="Retention">
                  {s.retention.investigation_days > 0
                    ? `Saved investigations are deleted after ${s.retention.investigation_days} days.`
                    : 'Saved investigations are kept until deleted.'}
                </Row>
                {Object.entries(s.limits).map(([k, v]) => (
                  <Row key={k} k={k.replace(/_/g, ' ')}>{v.toLocaleString()}</Row>
                ))}
              </dl>
            </div>
          )}
        </Card>
        <Card kicker="Session" title="API key (shared deployments)">
          <form onSubmit={save} className="space-y-3">
            <p className="text-sm text-[var(--ink)]">
              {s?.api_key_required ? 'This server requires an API key.' : 'This server does not require an API key (local mode).'} The key is kept in this
              browser tab's session storage only and is sent as a Bearer token.
            </p>
            <div>
              <label htmlFor="api-key" className="label">API key</label>
              <input id="api-key" type="password" autoComplete="off" className="input font-mono" value={key} onChange={(e) => { setKey(e.target.value); setSaved(false) }} />
            </div>
            <button type="submit" className="btn-primary">Save for this session</button>
            {saved && <p role="status" className="text-sm text-[#3f4a3c]">Saved.</p>}
          </form>
        </Card>
      </div>
    </>
  )
}
