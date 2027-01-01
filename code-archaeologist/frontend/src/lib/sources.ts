import type { Evidence, SearchResult } from '../api/types'

export interface SourceLink {
  /** In-app route (preferred); null when the source only exists on GitHub. */
  internal: string | null
  /** Original external URL (GitHub), when known. */
  external: string | null
}

type Sourceish = Pick<Evidence, 'source_type' | 'source_key' | 'url' | 'path' | 'start_line' | 'end_line' | 'meta'> | SearchResult

export function codeHref(repoId: string, path: string, start?: number | null, end?: number | null, commit?: string | null): string {
  const sp = new URLSearchParams({ path })
  if (start) sp.set('line', String(start))
  if (start && end && end !== start) sp.set('end', String(end))
  if (commit) sp.set('commit', commit)
  return `/repositories/${repoId}?${sp.toString()}`
}

/** Where a citation opens: the code browser for code/docs, the commit page, or the PR/issue discussion. */
export function sourceLink(repoId: string, s: Sourceish): SourceLink {
  const meta = (s.meta ?? {}) as Record<string, unknown>
  switch (s.source_type) {
    case 'code':
    case 'symbol':
    case 'doc_chunk':
      return { internal: s.path ? codeHref(repoId, s.path, s.start_line, s.end_line, typeof meta.commit_sha === 'string' ? meta.commit_sha : null) : null, external: s.url }
    case 'commit':
      return { internal: `/repositories/${repoId}/commits/${s.source_key}`, external: s.url }
    case 'pull_request':
      return { internal: `/repositories/${repoId}/pulls/${s.source_key}`, external: s.url }
    case 'issue':
      return { internal: `/repositories/${repoId}/issues/${s.source_key}`, external: s.url }
    case 'comment': {
      const n = meta.parent_number
      const kind = meta.parent_type === 'pull_request' ? 'pulls' : 'issues'
      return { internal: typeof n === 'number' ? `/repositories/${repoId}/${kind}/${n}` : null, external: s.url }
    }
    default:
      return { internal: null, external: s.url }
  }
}

export const SOURCE_LABEL: Record<string, string> = {
  code: 'Code',
  symbol: 'Symbol',
  doc_chunk: 'Documentation',
  commit: 'Commit',
  pull_request: 'Pull request',
  issue: 'Issue',
  comment: 'Comment',
}

export const LINK_CLASS_LABEL: Record<string, string> = {
  current_code: 'current code',
  target_symbol: 'target symbol',
  target_history: 'changed this code',
  explicit_link: 'explicitly linked',
  inferred_link: 'inferred link',
  documentation_mentions_target: 'docs mention target',
  search_match: 'search match only',
}
