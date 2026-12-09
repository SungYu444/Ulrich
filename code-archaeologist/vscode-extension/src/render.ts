// Renders an investigation result as a self-contained webview page. Every piece of repository-derived
// text is escaped; links are dispatched to the extension (which validates them) instead of navigating.

import { CONFIDENCE_LABEL, citationUrl, type Citable, type Claim, type Investigation } from './core'

export function escapeHtml(s: unknown): string {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export interface RenderOptions {
  webUrl: string
  nonce: string
  cspSource: string
}

function linkAttr(url: string | null): string {
  return url ? ` data-href="${escapeHtml(url)}" href="#"` : ''
}

function citationChips(ids: string[], byId: Map<string, Citable>, inv: Investigation, webUrl: string): string {
  return ids
    .map((id) => {
      const e = byId.get(id)
      const url = e ? citationUrl(webUrl, inv.repository_id, e) : null
      const title = e ? `${e.title}` : 'Unknown citation'
      return `<a class="cite"${linkAttr(url)} title="${escapeHtml(title)}">[${escapeHtml(id)}]</a>`
    })
    .join(' ')
}

function claimList(claims: Claim[], byId: Map<string, Citable>, inv: Investigation, webUrl: string): string {
  if (!claims.length) return ''
  return `<ul>${claims
    .map((c) => `<li>${escapeHtml(c.text)} ${citationChips(c.citations, byId, inv, webUrl)}</li>`)
    .join('')}</ul>`
}

function section(title: string, body: string): string {
  return body ? `<section><h2>${escapeHtml(title)}</h2>${body}</section>` : ''
}

export function renderInvestigation(inv: Investigation, opts: RenderOptions): string {
  const { webUrl } = opts
  const byId = new Map(inv.evidence.map((e) => [e.id, e]))
  const cls = inv.confidence.classification
  const target = inv.target
  const targetText = target.path
    ? `${target.path}${target.start_line ? `:${target.start_line}${target.end_line && target.end_line !== target.start_line ? `-${target.end_line}` : ''}` : ''}`
      + (target.symbol ? ` (${target.symbol.kind} ${target.symbol.qualified_name})` : '')
    : 'Repository-wide question'

  const rationale = inv.documented_rationale.length
    ? claimList(inv.documented_rationale, byId, inv, webUrl)
    : '<p class="muted">No source states the reason for this code. The reason is undocumented or unknown.</p>'

  const history = inv.historical_changes.length
    ? `<ol>${inv.historical_changes
      .map((h) => {
        const prs = h.pull_requests
          .map((p) => `PR #${p.number}${p.explicit ? '' : ' (inferred)'} ${p.citation ? citationChips([p.citation], byId, inv, webUrl) : ''}`)
          .join(', ')
        const issues = h.issues
          .map((i) => `issue #${i.number} (${escapeHtml(i.relation)}${i.explicit ? '' : ', inferred'}) ${i.citation ? citationChips([i.citation], byId, inv, webUrl) : ''}`)
          .join(', ')
        const tags = [h.introduced_target ? 'introduced' : '', h.is_merge ? 'merge' : ''].filter(Boolean).join(', ')
        return `<li><code>${escapeHtml(h.short_sha)}</code> ${escapeHtml((h.committed_at ?? '').slice(0, 10))} `
          + `${escapeHtml(h.summary)}${tags ? ` <span class="muted">(${tags})</span>` : ''} `
          + `${h.citation ? citationChips([h.citation], byId, inv, webUrl) : ''}`
          + `${prs || issues ? `<div class="muted">${[prs, issues].filter(Boolean).join('; ')}</div>` : ''}</li>`
      })
      .join('')}</ol>`
    : '<p class="muted">No commits touching this code were found.</p>'

  const evidence = inv.evidence
    .map((e) => {
      const url = citationUrl(webUrl, inv.repository_id, e)
      return `<li id="${escapeHtml(e.id)}"><strong>[${escapeHtml(e.id)}]</strong> `
        + `<a${linkAttr(url)}>${escapeHtml(e.title)}</a> `
        + `<span class="muted">${escapeHtml(e.source_type)}${e.link_class ? ` · ${escapeHtml(e.link_class)}` : ''}</span>`
        + (e.url && e.url !== url ? ` <a${linkAttr(e.url)}>GitHub</a>` : '')
        + '</li>'
    })
    .join('')

  const full = inv.id ? `${webUrl.replace(/\/+$/, '')}/investigations/${encodeURIComponent(inv.id)}` : null

  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${opts.cspSource} 'nonce-${opts.nonce}'; script-src 'nonce-${opts.nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Historical context</title>
<style nonce="${opts.nonce}">
  body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 0 1rem 2rem; line-height: 1.5; }
  h1 { font-size: 1.2rem; } h2 { font-size: 1rem; margin-top: 1.5rem; }
  .badge { display: inline-block; padding: 0.1rem 0.5rem; border-radius: 4px; border: 1px solid var(--vscode-focusBorder); font-weight: 600; }
  .badge.unknown, .badge.weak_inference { border-color: var(--vscode-editorWarning-foreground); }
  .muted { color: var(--vscode-descriptionForeground); }
  a { color: var(--vscode-textLink-foreground); }
  a:focus { outline: 1px solid var(--vscode-focusBorder); }
  .cite { font-size: 0.85em; text-decoration: none; }
  .warning { border-left: 3px solid var(--vscode-editorWarning-foreground); padding-left: 0.5rem; }
</style>
</head>
<body>
<h1>${escapeHtml(inv.question)}</h1>
<p><span class="badge ${escapeHtml(cls)}">${escapeHtml(CONFIDENCE_LABEL[cls] ?? cls)}</span>
 <span class="muted">${escapeHtml(inv.confidence.reason)}</span></p>
<p class="muted">Target: <code>${escapeHtml(targetText)}</code></p>
${inv.warnings.map((w) => `<p class="warning" role="note">${escapeHtml(w)}</p>`).join('')}
${section('Current implementation', `<p>${escapeHtml(inv.current_implementation.summary)} ${citationChips(inv.current_implementation.citations ?? [], byId, inv, webUrl)}</p>`)}
${section('Documented rationale', rationale)}
${section('Rationale given for related changes', claimList(inv.change_rationale, byId, inv, webUrl))}
${section('Possibly related (not established)', claimList(inv.possibly_related_rationale, byId, inv, webUrl))}
${section('Historical changes', history)}
${section('Unknowns', inv.unknowns.length ? `<ul>${inv.unknowns.map((u) => `<li>${escapeHtml(u)}</li>`).join('')}</ul>` : '')}
${section('Evidence', `<ul>${evidence}</ul>`)}
${full ? `<p><a${linkAttr(full)}>Open the full investigation in the browser</a></p>` : ''}
<script nonce="${opts.nonce}">
  const vscode = acquireVsCodeApi();
  document.addEventListener('click', (ev) => {
    const a = ev.target instanceof Element ? ev.target.closest('a[data-href]') : null;
    if (!a) return;
    ev.preventDefault();
    vscode.postMessage({ type: 'open', url: a.getAttribute('data-href') });
  });
</script>
</body>
</html>`
}
