import { request } from './http'
import type {
  CommitDetail,
  CommitSummary,
  Discussion,
  FileContent,
  GithubStatus,
  IndexStatus,
  InvestigationResult,
  InvestigationSummary,
  Job,
  RangeHistory,
  RepoFile,
  Repository,
  SearchResponse,
  Symbol,
  SystemInfo,
} from './types'

const enc = encodeURIComponent

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') sp.set(k, String(v))
  const s = sp.toString()
  return s ? `?${s}` : ''
}

const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })

export const api = {
  system: () => request<SystemInfo>('/api/system'),

  repositories: () => request<Repository[]>('/api/repositories'),
  repository: (id: string) => request<Repository>(`/api/repositories/${enc(id)}`),
  registerRepository: (body: { path: string; name?: string; default_branch?: string; github_owner?: string; github_repo?: string }) =>
    request<Repository>('/api/repositories', post(body)),
  updateRepository: (id: string, body: Partial<Pick<Repository, 'name' | 'default_branch' | 'github_owner' | 'github_repo' | 'allow_cloud_llm' | 'exclude_patterns'>>) =>
    request<Repository>(`/api/repositories/${enc(id)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteRepository: (id: string) => request<null>(`/api/repositories/${enc(id)}`, { method: 'DELETE' }),
  startIndex: (id: string, body: { branch?: string; full?: boolean } = {}) =>
    request<Job>(`/api/repositories/${enc(id)}/index`, post(body)),
  indexStatus: (id: string) => request<IndexStatus>(`/api/repositories/${enc(id)}/index-status`),
  jobs: (status?: Job['status'], limit = 20) => request<Job[]>(`/api/jobs${qs({ status, limit })}`),

  files: (id: string) => request<RepoFile[]>(`/api/repositories/${enc(id)}/files`),
  file: (id: string, path: string, commit?: string | null) =>
    request<FileContent>(`/api/repositories/${enc(id)}/file${qs({ path, commit })}`),
  symbols: (id: string, params: { path?: string; q?: string; limit?: number }) =>
    request<Symbol[]>(`/api/repositories/${enc(id)}/symbols${qs(params)}`),
  symbolHistory: (id: string, symbolId: number) =>
    request<RangeHistory>(`/api/repositories/${enc(id)}/symbols/${symbolId}/history`),
  rangeHistory: (id: string, path: string, start: number, end: number) =>
    request<RangeHistory>(`/api/repositories/${enc(id)}/history${qs({ path, start_line: start, end_line: end })}`),
  relatedFiles: (id: string, path: string) =>
    request<{ imports: { path: string }[]; imported_by: { path: string }[]; co_changed: { path: string; shared_commits: number }[] }>(
      `/api/repositories/${enc(id)}/related-files${qs({ path })}`,
    ),

  commits: (id: string, params: { path?: string; limit?: number; offset?: number } = {}) =>
    request<CommitSummary[]>(`/api/repositories/${enc(id)}/commits${qs(params)}`),
  commit: (id: string, sha: string) => request<CommitDetail>(`/api/repositories/${enc(id)}/commits/${enc(sha)}`),

  githubStatus: (id: string) => request<GithubStatus>(`/api/repositories/${enc(id)}/github/status`),
  githubOauthStatus: () => request<{ oauth_configured: boolean; connected: boolean; login: string | null; scope: string | null }>('/api/github/oauth/status'),
  githubOauthStart: () => request<{ authorize_url: string }>('/api/github/oauth/start', { method: 'POST' }),
  githubOauthDisconnect: () => request<{ connected: boolean }>('/api/github/oauth/disconnect', { method: 'POST' }),
  githubSync: (id: string, full = false) => request<Job>(`/api/repositories/${enc(id)}/github/sync`, post({ full })),
  pull: (id: string, n: number) => request<Discussion>(`/api/repositories/${enc(id)}/pulls/${n}`),
  issue: (id: string, n: number) => request<Discussion>(`/api/repositories/${enc(id)}/issues/${n}`),

  search: (body: { repository_id: string; query: string; file_path?: string; symbol?: string; start_line?: number; end_line?: number; limit?: number }) =>
    request<SearchResponse>('/api/search', post(body)),

  investigate: (body: {
    repository_id: string
    question: string
    file_path?: string
    symbol?: string
    start_line?: number
    end_line?: number
    commit?: string
    branch?: string
    narrator?: 'deterministic' | 'llm'
    allow_cloud_llm?: boolean
  }) => request<InvestigationResult>('/api/investigations', post(body)),
  investigations: (repositoryId?: string, limit = 20) =>
    request<InvestigationSummary[]>(`/api/investigations${qs({ repository_id: repositoryId, limit })}`),
  investigation: (id: string) => request<InvestigationResult>(`/api/investigations/${enc(id)}`),
  deleteInvestigation: (id: string) => request<null>(`/api/investigations/${enc(id)}`, { method: 'DELETE' }),
}
