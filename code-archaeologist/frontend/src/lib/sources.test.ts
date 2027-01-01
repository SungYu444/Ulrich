import { describe, expect, it } from 'vitest'
import type { Evidence } from '../api/types'
import { codeHref, sourceLink } from './sources'

const base = { url: null, path: null, start_line: null, end_line: null, meta: {} } as Pick<Evidence, 'url' | 'path' | 'start_line' | 'end_line' | 'meta'>

describe('sourceLink', () => {
  it('opens code and docs in the code browser at the cited lines', () => {
    expect(sourceLink('r', { ...base, source_type: 'doc_chunk', source_key: 'x', path: 'docs/a.md', start_line: 3, end_line: 9 }).internal)
      .toBe('/repositories/r?path=docs%2Fa.md&line=3&end=9')
  })
  it('maps commits, PRs and issues to their pages and keeps the GitHub URL', () => {
    expect(sourceLink('r', { ...base, source_type: 'commit', source_key: 'deadbeef' }).internal).toBe('/repositories/r/commits/deadbeef')
    const pr = sourceLink('r', { ...base, source_type: 'pull_request', source_key: '7', url: 'https://github.com/o/r/pull/7' })
    expect(pr).toEqual({ internal: '/repositories/r/pulls/7', external: 'https://github.com/o/r/pull/7' })
    expect(sourceLink('r', { ...base, source_type: 'issue', source_key: '9' }).internal).toBe('/repositories/r/issues/9')
  })
  it('opens a comment on its parent discussion', () => {
    const c = sourceLink('r', { ...base, source_type: 'comment', source_key: 'review_comment:1', meta: { parent_type: 'pull_request', parent_number: 5 } })
    expect(c.internal).toBe('/repositories/r/pulls/5')
  })
  it('omits the end line for a single line', () => {
    expect(codeHref('r', 'a.py', 4, 4)).toBe('/repositories/r?path=a.py&line=4')
    expect(codeHref('r', 'a.py', 4, 4, 'abc123')).toBe('/repositories/r?path=a.py&line=4&commit=abc123')
  })
})