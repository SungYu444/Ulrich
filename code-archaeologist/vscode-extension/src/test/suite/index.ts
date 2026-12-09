// Runs inside the VS Code extension host (see runVscodeTests.ts). Minimal runner, no test framework.
import assert from 'node:assert/strict'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import * as vscode from 'vscode'
import type { Investigation } from '../../core'

const EXT_ID = 'code-archaeologist.code-archaeologist-vscode'

async function openAndSelect(file: string, startLine0: number, endLine0: number): Promise<void> {
  const doc = await vscode.workspace.openTextDocument(file)
  const editor = await vscode.window.showTextDocument(doc)
  editor.selection = new vscode.Selection(startLine0, 0, endLine0, doc.lineAt(endLine0).text.length)
}

function webviewTabs(): string[] {
  return vscode.window.tabGroups.all.flatMap((g) => g.tabs)
    .filter((t) => t.input instanceof vscode.TabInputWebview)
    .map((t) => t.label)
}

const tests: Array<[string, () => Promise<void>]> = [
  ['contributes the editor context menu command', async () => {
    const ext = vscode.extensions.getExtension(EXT_ID)
    assert.ok(ext, 'extension is installed in the test host')
    const menu = ext.packageJSON.contributes.menus['editor/context'] as Array<{ command: string }>
    assert.ok(menu.some((m) => m.command === 'codeArchaeologist.explain'))
    await ext.activate()
    const commands = await vscode.commands.getCommands(true)
    assert.ok(commands.includes('codeArchaeologist.explain'))
  }],
  ['explains a documented decision and opens the results view', async () => {
    await openAndSelect(path.join(process.env.CA_FIXTURE as string, 'src', 'export.py'), 5, 14)
    const inv = await vscode.commands.executeCommand<Investigation | undefined>('codeArchaeologist.explain', {
      question: 'Why does this endpoint perform a manual permission check instead of using the normal middleware?',
    })
    assert.ok(inv, 'an investigation result is returned')
    assert.equal(inv.target.path, 'src/export.py')
    assert.equal(inv.confidence.classification, 'explicitly_documented')
    assert.ok(inv.documented_rationale.length > 0)
    await new Promise((r) => setTimeout(r, 500))
    assert.ok(webviewTabs().some((l) => l.startsWith('History: Explicitly documented')), `tabs: ${webviewTabs().join(', ')}`)
  }],
  ['reports an undocumented decision as Unknown', async () => {
    await openAndSelect(path.join(process.env.CA_FIXTURE as string, 'src', 'cache.py'), 4, 4)
    const inv = await vscode.commands.executeCommand<Investigation | undefined>('codeArchaeologist.explain', {
      question: 'Why is CACHE_TTL_SECONDS set to 37 seconds?',
    })
    assert.ok(inv)
    assert.equal(inv.target.start_line, 5)
    assert.equal(inv.confidence.classification, 'unknown')
    assert.equal(inv.documented_rationale.length, 0)
    await new Promise((r) => setTimeout(r, 500))
    assert.ok(webviewTabs().some((l) => l === 'History: Unknown'), `tabs: ${webviewTabs().join(', ')}`)
  }],
  ['does nothing for a file outside every registered repository', async () => {
    const tmp = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'ca-outside-')), 'x.py')
    fs.writeFileSync(tmp, 'x = 1\n')
    await openAndSelect(tmp, 0, 0)
    const inv = await vscode.commands.executeCommand('codeArchaeologist.explain', { question: 'Why?' })
    assert.equal(inv, undefined)
  }],
]

export async function run(): Promise<void> {
  await vscode.workspace.getConfiguration('codeArchaeologist')
    .update('backendUrl', process.env.CA_BACKEND_URL, vscode.ConfigurationTarget.Global)
  const failures: string[] = []
  for (const [name, fn] of tests) {
    try {
      await fn()
      console.log(`  ok   ${name}`)
    } catch (err) {
      console.log(`  FAIL ${name}\n${err instanceof Error ? err.stack : String(err)}`)
      failures.push(name)
    }
  }
  console.log(`${tests.length - failures.length} passed, ${failures.length} failed`)
  if (failures.length) throw new Error(`${failures.length} VS Code test(s) failed`)
}
