import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  ApiError,
  apiRequest,
  buildInvestigationBody,
  citationUrl,
  isAllowedUrl,
  matchRepository,
  toLineRange,
  type Investigation,
  type Repository,
} from '../../core'

const repos: Repository[] = [
  { id: 'outer', name: 'outer', local_path: 'C:\\work\\mono' },
  { id: 'inner', name: 'inner', local_path: 'C:\\work\\mono\\packages\\lib' },
  { id: 'nopath', name: 'nopath', local_path: null },
]

test('matchRepository picks the longest matching root and returns a POSIX relative path', () => {
  assert.deepEqual(matchRepository(repos, 'c:\\Work\\Mono\\packages\\lib\\src\\a.ts', true),
    { repo: repos[1], relativePath: 'src/a.ts' })
  assert.deepEqual(matchRepository(repos, 'C:\\work\\mono\\README.md', true),
    { repo: repos[0], relativePath: 'README.md' })
})

test('matchRepository rejects siblings with a common prefix and files outside every repository', () => {
  assert.equal(matchRepository(repos, 'C:\\work\\mono-other\\a.py', true), null)
  assert.equal(matchRepository(repos, 'D:\\elsewhere\\a.py', true), null)
  assert.equal(matchRepository(repos, 'C:\\work\\mono', true), null)
})

test('matchRepository is case-sensitive on POSIX', () => {
  const posix: Repository[] = [{ id: 'r', name: 'r', local_path: '/home/u/Repo' }]
  assert.equal(matchRepository(posix, '/home/u/repo/a.py', false), null)
  assert.deepEqual(matchRepository(posix, '/home/u/Repo/src/a.py', false), { repo: posix[0], relativePath: 'src/a.py' })
})

test('toLineRange converts to 1-based inclusive lines and drops a trailing empty line', () => {
  assert.deepEqual(toLineRange(5, 14, 3), { startLine: 6, endLine: 15 })
  assert.deepEqual(toLineRange(5, 15, 0), { startLine: 6, endLine: 15 })
  assert.deepEqual(toLineRange(4, 4, 0), { startLine: 5, endLine: 5 })
})

test('buildInvestigationBody uses the API field names and the deterministic narrator', () => {
  assert.deepEqual(buildInvestigationBody('id', 'src/a.py', { startLine: 2, endLine: 3 }, '  Why?  '), {
    repository_id: 'id', question: 'Why?', file_path: 'src/a.py', start_line: 2, end_line: 3,
    narrator: 'deterministic', save: true,
  })
})

test('citationUrl mirrors the web UI routes and falls back to the GitHub URL', () => {
  const base = { title: 't', url: null, path: null, start_line: null, end_line: null }
  const web = 'http://localhost:5173/'
  assert.equal(citationUrl(web, 'R', { ...base, id: 'E1', source_type: 'code', source_key: 'k', path: 'src/a b.py', start_line: 3, end_line: 9 }),
    'http://localhost:5173/repositories/R?path=src%2Fa+b.py&line=3&end=9')
  assert.equal(citationUrl(web, 'R', { ...base, id: 'E2', source_type: 'commit', source_key: 'abc' }),
    'http://localhost:5173/repositories/R/commits/abc')
  assert.equal(citationUrl(web, 'R', { ...base, id: 'E3', source_type: 'pull_request', source_key: '12' }),
    'http://localhost:5173/repositories/R/pulls/12')
  assert.equal(citationUrl(web, 'R', { ...base, id: 'E4', source_type: 'comment', source_key: 'c1', meta: { parent_type: 'pull_request', parent_number: 7 } }),
    'http://localhost:5173/repositories/R/pulls/7')
  assert.equal(citationUrl(web, 'R', { ...base, id: 'E5', source_type: 'comment', source_key: 'c2', url: 'https://github.com/o/r/pull/7#c', meta: {} }),
    'https://github.com/o/r/pull/7#c')
})

test('isAllowedUrl only permits the web UI origin and https github.com', () => {
  const web = 'http://127.0.0.1:5173'
  assert.ok(isAllowedUrl('http://127.0.0.1:5173/repositories/x', web))
  assert.ok(isAllowedUrl('https://github.com/o/r/pull/1', web))
  assert.ok(!isAllowedUrl('http://github.com/o/r', web))
  assert.ok(!isAllowedUrl('https://github.com.evil.example/x', web))
  assert.ok(!isAllowedUrl('http://127.0.0.1:8080/', web))
  assert.ok(!isAllowedUrl('file:///etc/passwd', web))
  assert.ok(!isAllowedUrl('javascript:alert(1)', web))
  assert.ok(!isAllowedUrl('not a url', web))
})

test('apiRequest sends JSON with a bearer key and surfaces the error envelope', async () => {
  let seen: { url: string; init: RequestInit } | undefined
  const fake = (async (url: string, init: RequestInit) => {
    seen = { url, init }
    return new Response(JSON.stringify({ error: { code: 'path_not_allowed', message: 'nope', request_id: 'x' } }),
      { status: 403, headers: { 'Content-Type': 'application/json' } })
  }) as unknown as typeof fetch
  await assert.rejects(apiRequest({ baseUrl: 'http://h:1/', apiKey: 'k', fetchImpl: fake }, '/api/x', { a: 1 }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'path_not_allowed' && err.message === 'nope')
  assert.equal(seen?.url, 'http://h:1/api/x')
  assert.equal(seen?.init.method, 'POST')
  assert.equal((seen?.init.headers as Record<string, string>).Authorization, 'Bearer k')
  assert.equal(seen?.init.body, '{"a":1}')
})

test('apiRequest reports an unreachable backend clearly', async () => {
  const failing = (async () => { throw new TypeError('fetch failed') }) as unknown as typeof fetch
  await assert.rejects(apiRequest({ baseUrl: 'http://h:1', fetchImpl: failing }, '/api/repositories'),
    (err: unknown) => err instanceof ApiError && err.code === 'unreachable')
})

// Live check against a real backend with the fixture repository indexed (skipped unless configured).
const live = process.env.CA_BACKEND_URL
test('live: a fixture selection is resolved and investigated through the real API', { skip: !live }, async () => {
  const opts = { baseUrl: live as string }
  const all = await apiRequest<Repository[]>(opts, '/api/repositories')
  const fixture = all.find((r) => r.name === 'fixture' && r.local_path)
  assert.ok(fixture, 'fixture repository must be registered and indexed')
  const file = `${fixture.local_path}${process.platform === 'win32' ? '\\src\\export.py' : '/src/export.py'}`
  const match = matchRepository(all, file)
  assert.ok(match)
  assert.equal(match.relativePath, 'src/export.py')
  const inv = await apiRequest<Investigation>(opts, '/api/investigations', buildInvestigationBody(
    match.repo.id, match.relativePath, toLineRange(5, 14, 40),
    'Why does this endpoint perform a manual permission check instead of using the normal middleware?'))
  assert.equal(inv.confidence.classification, 'explicitly_documented')
  const ids = new Set(inv.evidence.map((e) => e.id))
  for (const claim of inv.documented_rationale) for (const c of claim.citations) assert.ok(ids.has(c))
})
