import { expect, request, test } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// The deterministic fixture repository (python scripts/make_fixture_repo.py .data/fixture).
const here = path.dirname(fileURLToPath(import.meta.url))
const FIXTURE = path.resolve(process.env.E2E_FIXTURE_REPO ?? path.join(here, '..', '..', '.data', 'fixture'))
let repoId = ''

test.beforeAll(async ({ baseURL }) => {
  const api = await request.newContext({ baseURL })
  const listed = await (await api.get('/api/repositories')).json()
  const repos: { id: string; local_path: string }[] = Array.isArray(listed) ? listed : listed.items
  const norm = (p: string) => path.resolve(p).toLowerCase()
  let repo = repos.find((r) => norm(r.local_path) === norm(FIXTURE))
  if (!repo) {
    const r = await api.post('/api/repositories', { data: { path: FIXTURE, name: 'fixture' } })
    expect(r.status(), await r.text()).toBe(201)
    repo = await r.json()
  }
  repoId = repo!.id
  // Index (incremental, cheap when unchanged) and wait for completion.
  expect((await api.post(`/api/repositories/${repoId}/index`, { data: {} })).ok()).toBeTruthy()
  await expect.poll(async () => (await (await api.get(`/api/repositories/${repoId}/index-status`)).json()).jobs[0].status,
    { timeout: 60_000 }).toBe('succeeded')
  await api.dispose()
})

test('dashboard lists the indexed fixture repository', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Backend ready')).toBeVisible()
  await expect(page.getByRole('link', { name: 'fixture', exact: true }).first()).toBeVisible()
})

test('documented decision: navigate to a function, ask, and inspect cited evidence', async ({ page }) => {
  await page.goto(`/repositories/${repoId}`)
  const tree = page.getByRole('tree', { name: 'Repository files' })
  await tree.getByRole('button', { name: /^src\/?$/ }).click().catch(() => {}) // directories may start expanded
  await tree.getByRole('button', { name: /export\.py/ }).click()
  await expect(page).toHaveURL(/path=src%2Fexport\.py/)
  await page.getByRole('list', { name: 'Symbols in file' }).getByRole('button', { name: /export_notes/ }).first().click()
  await expect(page.getByText('class').or(page.getByText('Target:')).first()).toBeVisible()

  await page.getByRole('textbox', { name: 'Question' }).fill('Why does this endpoint perform a manual permission check instead of using the normal middleware?')
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page).toHaveURL(/\/investigations\//, { timeout: 30_000 })

  await expect(page.getByRole('note', { name: 'Confidence' })).toContainText('Explicitly documented')
  await expect(page.getByText('to prevent unauthorized bulk export').first()).toBeVisible()
  // GitHub is not configured for the fixture, and the UI must say so rather than hide it.
  await expect(page.getByText('What remains unknown')).toBeVisible()

  // Every citation chip resolves to an evidence card (no "[E?]" markers).
  await expect(page.getByText(/\[E\d+\?\]/)).toHaveCount(0)
  const chip = page.getByRole('link', { name: /^Open source E\d+: Documentation/ }).first()
  await chip.click()
  await expect(page).toHaveURL(/path=docs%2Fadr%2F0002/)
  await expect(page.getByText('instead of relying on the middleware').first()).toBeVisible()
})

test('undocumented decision is reported as unknown, not explained', async ({ page }) => {
  await page.goto(`/repositories/${repoId}?path=src%2Fcache.py&line=5`)
  await page.getByRole('textbox', { name: 'Question' }).fill('Why is CACHE_TTL_SECONDS set to 37 seconds?')
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page).toHaveURL(/\/investigations\//, { timeout: 30_000 })
  await expect(page.getByRole('note', { name: 'Confidence' })).toContainText(/Confidence\s*Unknown/)
  await expect(page.getByText('What remains unknown')).toBeVisible()
  await expect(page.getByText(/explicitly states why/).first()).toBeVisible()
})

test('investigation can start from a commit', async ({ page, baseURL }) => {
  const api = await request.newContext({ baseURL })
  const commits = await (await api.get(`/api/repositories/${repoId}/commits?limit=20`)).json()
  const security = commits.find((c: { summary: string }) => c.summary.includes('Fix authorization bypass'))
  expect(security).toBeTruthy()
  await api.dispose()

  await page.goto(`/investigate?repo=${repoId}&commit=${security.sha}`)
  await expect(page.getByLabel('Commit (optional)')).toHaveValue(security.sha)
  await page.getByRole('textbox', { name: 'Question' }).fill('Why was the streaming export authorization fixed?')
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page).toHaveURL(/\/investigations\//, { timeout: 30_000 })
  await expect(page.getByText(/Investigated at commit/)).toBeVisible()
  await expect(page.getByRole('note', { name: 'Confidence' })).toContainText('Explicitly documented')
  await expect(page.getByText('to prevent unauthorized bulk export').first()).toBeVisible()
  await expect(page.getByText(/\[E\d+\?\]/)).toHaveCount(0)
})

test('search works without an LLM and shows provenance', async ({ page }) => {
  await page.goto(`/search?repo=${repoId}&q=manual+permission+check`)
  await expect(page.getByText(/\d+ results/)).toBeVisible()
  await expect(page.getByText('docs/adr/0002-manual-permission-check-for-export.md', { exact: false }).first()).toBeVisible()
})