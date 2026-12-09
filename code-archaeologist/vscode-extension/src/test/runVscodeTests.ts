// Launches a real VS Code instance with this extension and runs src/test/suite against a live backend.
// Requires: a backend with the fixture repository indexed (CA_BACKEND_URL, default http://127.0.0.1:8000).
// Uses an installed VS Code when VSCODE_EXECUTABLE is set; otherwise @vscode/test-electron downloads one.
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { runTests } from '@vscode/test-electron'

async function main(): Promise<void> {
  const root = path.resolve(__dirname, '..', '..')
  const backend = process.env.CA_BACKEND_URL ?? 'http://127.0.0.1:8000'
  const repos = (await (await fetch(`${backend}/api/repositories`)).json()) as Array<{ name: string; local_path: string | null }>
  const fixture = repos.find((r) => r.name === 'fixture' && r.local_path)?.local_path
  if (!fixture) throw new Error(`The fixture repository is not registered with ${backend}`)
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'ca-vscode-'))
  try {
    await runTests({
      extensionDevelopmentPath: root,
      extensionTestsPath: path.join(root, 'out', 'test', 'suite', 'index.js'),
      vscodeExecutablePath: process.env.VSCODE_EXECUTABLE || undefined,
      launchArgs: [fixture, '--disable-extensions', '--disable-workspace-trust', '--user-data-dir', userData],
      extensionTestsEnv: { CA_BACKEND_URL: backend, CA_FIXTURE: fixture },
    })
  } finally {
    fs.rmSync(userData, { recursive: true, force: true })
  }
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
