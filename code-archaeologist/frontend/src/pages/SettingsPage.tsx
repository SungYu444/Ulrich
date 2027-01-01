import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['system'], queryFn: api.system })
  const oauth = useQuery({ queryKey: ['github-oauth'], queryFn: api.githubOauthStatus })
  const connect = useMutation({
    mutationFn: api.githubOauthStart,
    onSuccess: (r) => { window.location.href = r.authorize_url },
  })
  const disconnect = useMutation({
    mutationFn: api.githubOauthDisconnect,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['github-oauth'] })
      void qc.invalidateQueries({ queryKey: ['system'] })
    },
  })
  const githubResult = new URLSearchParams(window.location.search).get('github')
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
      <div className="grid items-start gap-6 lg:grid-cols-2">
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
                  {s.github.oauth_connected ? <Badge tone="blue">connected as {s.github.oauth_login}</Badge>
                    : s.github.token_configured ? <Badge tone="blue">token configured</Badge> : <Badge>anonymous</Badge>}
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
        <Card kicker="Remote catalog" title="GitHub connection">
          {oauth.isLoading && <Spinner />}
          {oauth.isError && <ErrorState error={oauth.error} />}
          {oauth.data && (
            <div className="space-y-3 text-sm">
              <p>
                {oauth.data.connected
                  ? <>Connected as <span className="font-mono">{oauth.data.login}</span>. Sync uses this account.</>
                  : oauth.data.oauth_configured
                    ? 'Connect GitHub to sync pull requests and issues with your account.'
                    : 'Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET on the server to enable GitHub login.'}
              </p>
              {githubResult === 'connected' && <p role="status" className="text-[#3f4a3c]">GitHub connected.</p>}
              {githubResult === 'error' && <p role="status" className="text-[var(--signal)]">GitHub connection failed.</p>}
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn-secondary" disabled={!oauth.data.oauth_configured || oauth.data.connected || connect.isPending} onClick={() => connect.mutate()}>
                  Connect GitHub
                </button>
                <button type="button" className="btn-secondary" disabled={!oauth.data.connected || disconnect.isPending} onClick={() => disconnect.mutate()}>
                  Disconnect
                </button>
              </div>
              {connect.isError && <ErrorState error={connect.error} title="Could not start GitHub login" />}
              <p className="meta">Commit history still comes from the local Git checkout. GitHub login requests the configured OAuth scope, which defaults to repo. This app still only sends GET requests.</p>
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
