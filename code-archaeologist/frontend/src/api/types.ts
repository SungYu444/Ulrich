// Response shapes of the backend API (see docs/api.md). Only fields the UI uses are typed strictly.

export interface Job {
  id: string
  repository_id: string
  kind: 'index' | 'github_sync' | string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  params: Record<string, unknown>
  progress: Record<string, unknown>
  stats: Record<string, unknown>
  error: string | null
  attempts: number
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface Repository {
  id: string
  name: string
  local_path: string
  default_branch: string | null
  github_owner: string | null
  github_repo: string | null
  allow_cloud_llm: boolean
  exclude_patterns: string[] | null
  snapshot_branch: string | null
  snapshot_commit_sha: string | null
  last_indexed_at: string | null
  created_at: string
  latest_job: Job | null
  counts: Record<string, number> | null
  branches: string[] | null
}

export interface IndexStatus {
  repository_id: string
  snapshot_branch: string | null
  snapshot_commit_sha: string | null
  last_indexed_at: string | null
  jobs: Job[]
}

export interface RepoFile {
  id: number
  path: string
  language: string | null
  size: number | null
  content_hash: string | null
  parse_status: string
  parse_error: string | null
  is_deleted: boolean
}

export interface FileContent {
  file: RepoFile
  name: string
  content: string | null
  commit_sha: string | null
  path_history: string[]
  symbols?: Symbol[]
}

export interface Symbol {
  id: number
  path: string
  language: string
  name: string
  qualified_name: string
  kind: string
  parent_qualified_name: string | null
  start_line: number
  end_line: number
  signature: string
  docstring: string | null
  stable_key: string
}

export interface CommitSummary {
  sha: string
  parents: string[]
  is_merge: boolean
  author_name: string | null
  committed_at: string
  summary: string
  files_changed?: number | null
  change_type?: string | null
  path?: string | null
}

export interface LinkedPull {
  number: number
  title: string
  html_url: string
  state: string
  explicit: boolean
  sources: string[]
}

export interface LinkedIssue {
  number: number
  title: string
  html_url: string
  state: string
  relation: string
  explicit: boolean
}

export interface CommitDetail extends CommitSummary {
  authored_at: string | null
  message: string | null
  files: { path: string; old_path: string | null; change_type: string; additions: number | null; deletions: number | null }[]
  pull_requests: LinkedPull[] | null
  issues: LinkedIssue[] | null
}

export interface RangeHistoryCommit {
  sha: string
  summary: string
  author_name: string | null
  committed_at: string
  is_merge: boolean
  reasons: string[]
  blamed_lines: number
  introduced_range: boolean
}

export interface RangeHistory {
  path: string
  start_line: number
  end_line: number
  path_history: string[]
  introduced_by: string | null
  commits: RangeHistoryCommit[]
  warnings: string[]
}

export interface Discussion {
  number: number
  title: string
  state: string
  html_url: string
  body: string | null
  author_login?: string | null
  created_at?: string | null
  merged_at?: string | null
  comments?: { id: number; kind: string; body: string; author_login: string | null; html_url: string | null; created_at: string | null; path: string | null; line: number | null }[]
  commits?: { sha: string; explicit: boolean; sources: string[]; summary: string | null; indexed: boolean }[]
  issues?: LinkedIssue[]
  links?: { source_type: string; source_ref: string; relation: string; explicit: boolean; pr_title: string | null; commit_summary: string | null }[]
}

export interface GithubStatus {
  configured: boolean
  github: string | null
  token_configured: boolean
  state: { last_success_at: string | null; last_error: string | null; rate_limit_remaining: number | null; stats: Record<string, unknown> | null } | null
  jobs: Job[]
}

export interface SearchResult {
  rank: number
  source_type: string
  source_key: string
  title: string
  snippet: string
  url: string | null
  path: string | null
  start_line: number | null
  end_line: number | null
  occurred_at: string | null
  meta: Record<string, unknown>
  signals: Record<string, number>
  relations: { type: string; [k: string]: unknown }[]
}

export interface SearchResponse {
  query: string
  target: Record<string, unknown>
  results: SearchResult[]
  generators: Record<string, number>
  warnings: string[]
  timings_ms: Record<string, number>
}

export type Confidence = 'explicitly_documented' | 'strongly_supported_inference' | 'weak_inference' | 'unknown'

export interface Evidence {
  id: string
  source_type: 'code' | 'commit' | 'pull_request' | 'issue' | 'comment' | 'doc_chunk' | 'symbol' | string
  source_key: string
  title: string
  excerpt: string
  url: string | null
  path: string | null
  start_line: number | null
  end_line: number | null
  occurred_at: string | null
  link_class: string
  search_rank: number | null
  flags: string[]
  meta: Record<string, unknown>
}

export interface Claim {
  kind: 'fact' | 'inference' | 'documented_rationale' | 'unknown' | 'llm'
  text: string
  citations: string[]
}

export interface RationaleItem {
  text: string
  citations: string[]
  basis: string
  source_title: string
  source_type: string
}

export interface HistoricalChange {
  sha: string
  short_sha: string
  committed_at: string
  author: string | null
  summary: string
  reasons: string[]
  introduced_target: boolean
  is_merge: boolean
  citation: string | null
  pull_requests: { number: number; title: string; explicit: boolean; sources: string[]; citation: string | null }[]
  issues: { number: number; title: string; relation: string; explicit: boolean; via: string[]; citation: string | null }[]
}

export interface InvestigationResult {
  id: string | null
  created_at?: string
  question: string
  repository_id: string
  target: {
    path: string | null
    start_line: number | null
    end_line: number | null
    symbol: { id: number; name: string; qualified_name: string; kind: string; path: string; start_line: number; end_line: number } | null
    path_history: string[] | null
    file_exists: boolean | null
    introduced_by: string | null
    commit?: string | null
    branch?: string | null
  }
  revision?: {
    commit_sha: string | null
    branch: string | null
    requested_commit: string | null
    requested_branch: string | null
    snapshot_commit_sha: string | null
    matches_snapshot: boolean
  }
  current_implementation: {
    summary: string
    code: { path: string; start_line: number; end_line: number; code: string; language: string | null; truncated: boolean; commit_sha: string | null } | null
    symbol: { qualified_name: string; kind: string; signature: string; docstring: string | null } | null
    citations: string[]
  }
  historical_changes: HistoricalChange[]
  documented_rationale: RationaleItem[]
  change_rationale: RationaleItem[]
  possibly_related_rationale: RationaleItem[]
  explanation: Claim[]
  llm_explanation?: Claim[]
  evidence: Evidence[]
  unknowns: string[]
  related_sources: { citation: string; title: string; source_type: string; url: string | null; link_class: string }[]
  confidence: { classification: Confidence; reason: string }
  narrator: { kind: string; model?: string; local?: boolean; fallback_reason?: string; accepted_claims?: number; rejected_claims?: { text: string; reason: string }[] }
  github: 'not_configured' | 'not_synced' | 'synced'
  warnings: string[]
  timings_ms: Record<string, number>
}

export interface InvestigationSummary {
  id: string
  repository_id: string
  repository_name: string | null
  question: string
  confidence: Confidence
  narrator: string
  target: { file_path: string | null; symbol: string | null; start_line: number | null; end_line: number | null; commit?: string | null; branch?: string | null }
  duration_ms: number
  created_at: string
}

export interface SystemInfo {
  deployment_mode: 'local' | 'shared'
  api_key_required: boolean
  llm: { provider: string; model: string | null; endpoint_is_local: boolean | null; cloud_allowed_by_deployment: boolean }
  embeddings: { provider: string; model: string | null; leaves_machine: boolean; vector_search?: string }
  github: { token_configured: boolean; oauth_configured?: boolean; oauth_connected?: boolean; oauth_login?: string | null }
  limits: Record<string, number>
  retention: { investigation_days: number }
}
