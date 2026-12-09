// Captures real application screenshots for the README (docs/screenshots). Requires a running app with the
// itsdangerous sample (GitHub synced) and the fixture repository indexed. Usage:
//   BASE=http://127.0.0.1:5173 OUT=../docs/screenshots node e2e/screenshots.mjs
import { chromium } from '@playwright/test'

const base = process.env.BASE ?? 'http://127.0.0.1:5173'
const out = process.env.OUT ?? '../docs/screenshots'
const get = async (p) => (await fetch(base + p)).json()

const repos = await get('/api/repositories')
const byName = (n) => repos.find((r) => r.name === n)
const sample = byName(process.env.SHOT_REPO ?? 'itsdangerous')
const fixture = byName('fixture')
if (!sample || !fixture) throw new Error('Index the itsdangerous sample and the fixture repository first')
const signer = (await get(`/api/repositories/${sample.id}/symbols?q=Signer&path=src/itsdangerous/signer.py`)).find((s) => s.qualified_name === 'Signer')
const invs = await get(`/api/investigations?repository_id=${sample.id}`)
const documented = invs.find((i) => i.confidence === 'explicitly_documented')
const fixtureInvs = await get(`/api/investigations?repository_id=${fixture.id}`)
const unknown = fixtureInvs.find((i) => i.confidence === 'unknown')

const shots = [
  ['dashboard', '/'],
  ['explorer', `/repositories/${sample.id}?path=src/itsdangerous/signer.py&symbol=${signer.id}&line=${signer.start_line}&end=${signer.end_line}`],
  ['investigation-documented', `/investigations/${documented.id}`],
  ['investigation-unknown', `/investigations/${unknown.id}`],
  ['timeline', `/repositories/${sample.id}/timeline?symbol=${signer.id}`],
  ['pull-request', `/repositories/${sample.id}/pulls/378`],
  ['search', `/search?repo=${sample.id}&q=key+rotation`],
  ['repository-settings', `/repositories/${sample.id}/settings`],
  ['settings', '/settings'],
]
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (e) => errors.push(`${page.url()}: ${e.message}`))
page.on('console', (m) => { if (m.type() === 'error') errors.push(`${page.url()}: ${m.text()}`) })
for (const [name, path] of shots) {
  await page.goto(base + path)
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${out}/${name}.png` })
  console.log('captured', name)
}
await page.setViewportSize({ width: 390, height: 844 })
await page.goto(base + `/investigations/${documented.id}`)
await page.waitForLoadState('networkidle')
await page.screenshot({ path: `${out}/mobile-investigation.png` })
console.log('captured mobile-investigation')
await browser.close()
if (errors.length) { console.error(errors.join('\n')); process.exit(1) }