// Pure helpers shared by the extension and its tests. No `vscode` import here, so this module can be
// unit-tested with plain Node. All retrieval and reasoning happens in the backend; this is only a client.

export interface Repository {
  id: string
  name: string
  local_path: string | null
}

export interface Citable {
  id: string
  source_type: string
  source_key: string
  title: string
  url: string | null
  path: string | null
  start_line: number | null
  end_line: number | null
  link_class?: string
  excerpt?: string
  meta?: Record<string, unknown> | null
}

export interface Claim {
  kind?: string
  text: string
  citations: string[]
  source_title?: string
  basis?: string
}

export interface Investigation {
  id?: string
  question: string
  repository_id: string
  target: { path: string | null; start_line: number | null; end_line: number | null; symbol?: { qualified_name: string; kind: string } | null }
  current_implementation: { summary: string; citations?: string[] }
  historical_changes: Array<{
    sha: string
    short_sha: string
    committed_at: string | null
    summary: string
    citation: string | null
    introduced_target?: boolean
    is_merge?: boolean
    pull_requests: Array<{ number: number; title: string; explicit: boolean; citation: string | null }>
    issues: Array<{ number: number; title: string; relation: string; explicit: boolean; citation: string | null }>
  }>
  documented_rationale: Claim[]
  change_rationale: Claim[]
  possibly_related_rationale: Claim[]
  explanation: Claim[]
  evidence: Citable[]
  unknowns: string[]
  confidence: { classification: string; reason: string }
  warnings: string[]
}

export interface Selection {
  /** 1-based, inclusive. */
  startLine: number
  endLine: number
}

export const CONFIDENCE_LABEL: Record<string, string> = {
  explicitly_documented: 'Explicitly documented',
  strongly_supported_inference: 'Strongly supported inference',
  weak_inference: 'Weak inference',
  unknown: 'Unknown',
}

function normalize(p: string, caseInsensitive: boolean): string {
  let n = p.replace(/\\/g, '/').replace(/\/+$/, '')
  if (caseInsensitive) n = n.toLowerCase()
  return n
}

/**
 * Finds the registered repository containing `filePath` (longest matching root wins) and the file's
 * repository-relative POSIX path. Returns null when the file is outside every registered repository.
 */
export function matchRepository(repos: Repository[], filePath: string,
  caseInsensitive = process.platform === 'win32'): { repo: Repository; relativePath: string } | null {
  const file = normalize(filePath, caseInsensitive)
  const original = filePath.replace(/\\/g, '/')
  let best: { repo: Repository; relativePath: string; len: number } | null = null
  for (const repo of repos) {
    if (!repo.local_path) continue
    const root = normalize(repo.local_path, caseInsensitive)
    if (!root || !file.startsWith(root + '/')) continue
    if (!best || root.length > best.len) {
      best = { repo, relativePath: original.slice(root.length + 1), len: root.length }
    }
  }
  if (!best) return null
  if (best.relativePath.split('/').some((seg) => seg === '..' || seg === '')) return null
  return { repo: best.repo, relativePath: best.relativePath }
}

/** Converts a 0-based editor selection to the 1-based inclusive range the API expects. */
export function toLineRange(startLine0: number, endLine0: number, endCharacter: number): Selection {
  let end = endLine0
  // A selection ending at column 0 of the next line does not include that line.
  if (end > startLine0 && endCharacter === 0) end -= 1
  return { startLine: startLine0 + 1, endLine: end + 1 }
}

export function buildInvestigationBody(repositoryId: string, relativePath: string, sel: Selection, question: string) {
  return {
    repository_id: repositoryId,
    question: question.trim(),
    file_path: relativePath,
    start_line: sel.startLine,
    end_line: sel.endLine,
    narrator: 'deterministic' as const,
    save: true,
  }
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string | undefined, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export interface ClientOptions {
  baseUrl: string
  apiKey?: string
  timeoutMs?: number
  fetchImpl?: typeof fetch
}

export async function apiRequest<T>(opts: ClientOptions, path: string, body?: unknown): Promise<T> {
  const doFetch = opts.fetchImpl ?? fetch
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (opts.apiKey) headers.Authorization = `Bearer ${opts.apiKey}`
  const url = opts.baseUrl.replace(/\/+$/, '') + path
  let res: Response
  try {
    res = await doFetch(url, {
      method: body === undefined ? 'GET' : 'POST',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(opts.timeoutMs ?? 120_000),
    })
  } catch (err) {
    const reason = err instanceof Error ? err.message : String(err)
    throw new ApiError(0, 'unreachable', `Cannot reach the backend at ${opts.baseUrl} (${reason}).`)
  }
  const text = await res.text()
  let data: unknown = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = null
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string } } | null)?.error
    throw new ApiError(res.status, err?.code, err?.message ?? `HTTP ${res.status}`)
  }
  return data as T
}

function codeRoute(repoId: string, path: string, start: number | null, end: number | null): string {
  const sp = new URLSearchParams({ path })
  if (start) sp.set('line', String(start))
  if (start && end && end !== start) sp.set('end', String(end))
  return `/repositories/${repoId}?${sp.toString()}`
}

/** Mirrors the web UI's routing (frontend/src/lib/sources.ts) so citations open the same pages. */
export function citationUrl(webUrl: string, repoId: string, e: Citable): string | null {
  const base = webUrl.replace(/\/+$/, '')
  const enc = encodeURIComponent
  const meta = e.meta ?? {}
  let route: string | null = null
  switch (e.source_type) {
    case 'code':
    case 'symbol':
    case 'doc_chunk':
      route = e.path ? codeRoute(repoId, e.path, e.start_line, e.end_line) : null
      break
    case 'commit':
      route = `/repositories/${repoId}/commits/${enc(e.source_key)}`
      break
    case 'pull_request':
      route = `/repositories/${repoId}/pulls/${enc(e.source_key)}`
      break
    case 'issue':
      route = `/repositories/${repoId}/issues/${enc(e.source_key)}`
      break
    case 'comment': {
      const n = meta.parent_number
      const kind = meta.parent_type === 'pull_request' ? 'pulls' : 'issues'
      route = typeof n === 'number' ? `/repositories/${repoId}/${kind}/${n}` : null
      break
    }
  }
  if (route) return base + route
  return e.url
}

/** Only the configured web UI and github.com may be opened from the results view. */
export function isAllowedUrl(url: string, webUrl: string): boolean {
  let u: URL
  let w: URL
  try {
    u = new URL(url)
    w = new URL(webUrl)
  } catch {
    return false
  }
  if (u.origin === w.origin) return true
  return u.protocol === 'https:' && u.hostname === 'github.com'
}
