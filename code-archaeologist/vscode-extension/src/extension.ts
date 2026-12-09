import * as crypto from 'node:crypto'
import * as vscode from 'vscode'
import {
  ApiError,
  apiRequest,
  buildInvestigationBody,
  CONFIDENCE_LABEL,
  isAllowedUrl,
  matchRepository,
  toLineRange,
  type ClientOptions,
  type Investigation,
  type Repository,
} from './core'
import { renderInvestigation } from './render'

const SECRET_KEY = 'codeArchaeologist.apiKey'
let panel: vscode.WebviewPanel | undefined

interface ExplainArgs {
  /** Supplying a question skips the input box (used by tests and keybindings). */
  question?: string
}

async function clientOptions(context: vscode.ExtensionContext): Promise<ClientOptions & { webUrl: string }> {
  const cfg = vscode.workspace.getConfiguration('codeArchaeologist')
  return {
    baseUrl: cfg.get<string>('backendUrl', 'http://127.0.0.1:8000'),
    webUrl: cfg.get<string>('webUrl', 'http://127.0.0.1:5173'),
    apiKey: (await context.secrets.get(SECRET_KEY)) || undefined,
    timeoutMs: Math.max(5, cfg.get<number>('requestTimeoutSeconds', 120)) * 1000,
  }
}

function showResult(context: vscode.ExtensionContext, inv: Investigation, webUrl: string): void {
  if (!panel) {
    panel = vscode.window.createWebviewPanel('codeArchaeologist.result', 'Historical context',
      { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true }, { enableScripts: true, localResourceRoots: [] })
    panel.onDidDispose(() => { panel = undefined }, null, context.subscriptions)
    panel.webview.onDidReceiveMessage(async (msg: { type?: string; url?: string }) => {
      if (msg?.type !== 'open' || typeof msg.url !== 'string') return
      const currentWeb = vscode.workspace.getConfiguration('codeArchaeologist').get<string>('webUrl', webUrl)
      if (!isAllowedUrl(msg.url, currentWeb)) {
        void vscode.window.showWarningMessage(`Refusing to open an unexpected link: ${msg.url}`)
        return
      }
      await vscode.env.openExternal(vscode.Uri.parse(msg.url, true))
    }, null, context.subscriptions)
  }
  const label = CONFIDENCE_LABEL[inv.confidence.classification] ?? inv.confidence.classification
  panel.title = `History: ${label}`
  panel.webview.html = renderInvestigation(inv, {
    webUrl,
    nonce: crypto.randomBytes(16).toString('base64'),
    cspSource: panel.webview.cspSource,
  })
  panel.reveal(vscode.ViewColumn.Beside, true)
}

async function explain(context: vscode.ExtensionContext, rawArgs?: unknown): Promise<Investigation | undefined> {
  // From the editor context menu VS Code passes the resource Uri, not ExplainArgs.
  const provided = typeof (rawArgs as ExplainArgs | undefined)?.question === 'string'
    ? (rawArgs as ExplainArgs).question
    : undefined
  const editor = vscode.window.activeTextEditor
  if (!editor || editor.document.uri.scheme !== 'file') {
    void vscode.window.showErrorMessage('Open a file from a registered repository and select some code first.')
    return undefined
  }
  const opts = await clientOptions(context)
  try {
    const repos = await apiRequest<Repository[]>(opts, '/api/repositories')
    const match = matchRepository(repos, editor.document.uri.fsPath)
    if (!match) {
      void vscode.window.showErrorMessage(
        'This file is not inside a repository registered with the Code Archaeologist backend. '
        + 'Register and index the repository in the web UI first.', 'Open web UI')
        .then((choice) => (choice ? vscode.env.openExternal(vscode.Uri.parse(opts.webUrl)) : undefined))
      return undefined
    }
    const sel = editor.selection
    const range = toLineRange(sel.start.line, sel.end.line, sel.end.character)
    const cfg = vscode.workspace.getConfiguration('codeArchaeologist')
    const question = provided ?? await vscode.window.showInputBox({
      title: `Explain ${match.relativePath}:${range.startLine}${range.endLine !== range.startLine ? `-${range.endLine}` : ''}`,
      prompt: 'Ask why this code exists. Answers use the indexed commit; unsaved or uncommitted edits are not seen.',
      value: cfg.get<string>('defaultQuestion', 'Why is this code implemented this way?'),
      validateInput: (v) => (v.trim() ? undefined : 'Enter a question'),
    })
    if (!question?.trim()) return undefined

    const inv = await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: 'Investigating historical context…' },
      () => apiRequest<Investigation>(opts, '/api/investigations',
        buildInvestigationBody(match.repo.id, match.relativePath, range, question)))
    showResult(context, inv, opts.webUrl)
    return inv
  } catch (err) {
    const message = err instanceof ApiError ? err.message : `Unexpected error: ${String(err)}`
    void vscode.window.showErrorMessage(`Code Archaeologist: ${message}`)
    if (provided !== undefined) throw err
    return undefined
  }
}

export function activate(context: vscode.ExtensionContext): void {
  context.subscriptions.push(
    vscode.commands.registerCommand('codeArchaeologist.explain', (args?: unknown) => explain(context, args)),
    vscode.commands.registerCommand('codeArchaeologist.setApiKey', async () => {
      const key = await vscode.window.showInputBox({
        title: 'Code Archaeologist API key',
        prompt: 'Only needed when the backend runs with DEPLOYMENT_MODE=shared. Leave empty to remove the key.',
        password: true,
        ignoreFocusOut: true,
      })
      if (key === undefined) return
      if (key) await context.secrets.store(SECRET_KEY, key)
      else await context.secrets.delete(SECRET_KEY)
      void vscode.window.showInformationMessage(key ? 'API key stored in VS Code secret storage.' : 'API key removed.')
    }),
  )
}

export function deactivate(): void {
  panel?.dispose()
}
