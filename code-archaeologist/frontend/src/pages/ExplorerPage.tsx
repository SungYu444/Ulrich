import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository, Symbol } from '../api/types'
import { CodeView, type LineRange } from '../components/CodeView'
import { FileTree } from '../components/FileTree'
import { InvestigateForm } from '../components/InvestigateForm'
import { RepoShell } from '../components/RepoShell'
import { PathText } from '../components/PathText'
import { Badge, Card, EmptyState, ErrorState, Spinner } from '../components/ui'
import { formatDate, shortSha } from '../lib/format'
import { codeHref } from '../lib/sources'

const DOC_LANGUAGES = new Set(['markdown', 'rst', 'asciidoc', 'text'])

function useSelection(): [string | null, LineRange | null, number | null, (p: Record<string, string | null>) => void] {
  const [sp, setSp] = useSearchParams()
  const path = sp.get('path')
  const line = Number(sp.get('line')) || 0
  const end = Number(sp.get('end')) || line
  const symbolId = Number(sp.get('symbol')) || null
  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k)
      else next.set(k, v)
    }
    setSp(next, { replace: false })
  }
  return [path, line ? { start: line, end: Math.max(line, end) } : null, symbolId, update]
}

function SymbolList({ symbols, activeId, onPick }: { symbols: Symbol[]; activeId: number | null; onPick: (s: Symbol) => void }) {
  if (symbols.length === 0) return <p className="text-sm text-[var(--secondary)]">No symbols extracted from this file.</p>
  return (
    <ul className="max-h-72 space-y-0.5 overflow-auto" aria-label="Symbols in file">
      {symbols.map((s) => (
        <li key={s.id}>
          <button
            type="button"
            onClick={() => onPick(s)}
            aria-current={s.id === activeId ? 'true' : undefined}
            className={`flex w-full items-baseline gap-2 px-1.5 py-1 text-left text-sm ${s.id === activeId ? 'bg-[rgba(154,118,98,.14)] text-[var(--ink)]' : 'hover:bg-[rgba(154,118,98,.08)]'}`}
            style={{ paddingLeft: s.parent_qualified_name ? 20 : 6 }}
          >
            <span className="kicker w-14 shrink-0">{s.kind}</span>
            <span className="truncate font-mono">{s.name}</span>
            <span className="ml-auto shrink-0 font-mono text-xs text-[var(--secondary)]">
              {s.start_line}–{s.end_line}
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

function SelectionHistory({ repoId, path, sel, symbol }: { repoId: string; path: string; sel: LineRange; symbol: Symbol | null }) {
  const q = useQuery({
    queryKey: ['history', repoId, path, sel.start, sel.end, symbol?.id],
    queryFn: () => (symbol ? api.symbolHistory(repoId, symbol.id) : api.rangeHistory(repoId, path, sel.start, sel.end)),
  })
  if (q.isLoading) return <Spinner label="Tracing history…" />
  if (q.isError) return <ErrorState error={q.error} />
  const h = q.data!
  if (h.commits.length === 0) return <p className="text-sm text-[var(--secondary)]">No commits found for this range.</p>
  return (
    <div className="space-y-2">
      {h.introduced_by && (
        <p className="meta">
          Introduced by{' '}
          <Link className="link font-mono" to={`/repositories/${repoId}/commits/${h.introduced_by}`}>
            {shortSha(h.introduced_by)}
          </Link>
        </p>
      )}
      <ul className="max-h-60 space-y-1 overflow-auto text-sm">
        {h.commits.slice(0, 12).map((c) => (
          <li key={c.sha} className="flex gap-2">
            <Link className="link shrink-0 font-mono text-xs" to={`/repositories/${repoId}/commits/${c.sha}`}>
              {shortSha(c.sha)}
            </Link>
            <span className="truncate" title={c.summary}>{c.summary}</span>
            <span className="ml-auto shrink-0 meta">{formatDate(c.committed_at)}</span>
          </li>
        ))}
      </ul>
      <Link
        className="link text-xs"
        to={`/repositories/${repoId}/timeline?${new URLSearchParams(symbol ? { symbol: String(symbol.id) } : { path, start: String(sel.start), end: String(sel.end) })}`}
      >
        Open full timeline ({h.commits.length} commits) →
      </Link>
    </div>
  )
}

function RelatedFiles({ repoId, path }: { repoId: string; path: string }) {
  const q = useQuery({ queryKey: ['related', repoId, path], queryFn: () => api.relatedFiles(repoId, path) })
  if (q.isLoading) return <Spinner />
  if (q.isError) return <ErrorState error={q.error} />
  const uniq = (xs: { path: string }[]) => [...new Set(xs.map((x) => x.path))]
  const groups: [string, string[]][] = [
    ['Imports', uniq(q.data!.imports)],
    ['Imported by', uniq(q.data!.imported_by)],
    ['Often changed together', q.data!.co_changed.map((c) => c.path)],
  ]
  return (
    <div className="space-y-3 text-sm">
      {groups.map(([label, paths]) => (
        <div key={label}>
          <h3 className="kicker">{label}</h3>
          {paths.length === 0 ? <p className="text-[var(--secondary)]">none</p> : (
            <ul className="mt-1 space-y-0.5">
              {paths.slice(0, 8).map((p) => (
                <li key={p} className="min-w-0">
                  <Link className="link font-mono text-xs" to={codeHref(repoId, p)}><PathText value={p} /></Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  )
}

function Explorer({ repo }: { repo: Repository }) {
  const [path, sel, symbolId, update] = useSelection()
  const [sp] = useSearchParams()
  const commit = sp.get('commit')
  const files = useQuery({ queryKey: ['files', repo.id], queryFn: () => api.files(repo.id), enabled: !!repo.snapshot_commit_sha })
  const file = useQuery({ queryKey: ['file', repo.id, path, commit], queryFn: () => api.file(repo.id, path!, commit), enabled: !!path })
  const symbols = useQuery({
    queryKey: ['symbols', repo.id, path, commit],
    queryFn: async () => commit ? (await api.file(repo.id, path!, commit)).symbols ?? [] : api.symbols(repo.id, { path: path!, limit: 500 }),
    enabled: !!path,
  })
  const activeSymbol = symbols.data?.find((s) => s.id === symbolId) ?? null
  const pickSymbol = (s: Symbol) => update({ symbol: String(s.id), line: String(s.start_line), end: String(s.end_line) })
  const pickLines = (r: LineRange) => update({ symbol: null, line: String(r.start), end: r.end !== r.start ? String(r.end) : null })

  const target = {
    ...(activeSymbol
      ? { file_path: path!, symbol: activeSymbol.qualified_name }
      : sel
        ? { file_path: path!, start_line: sel.start, end_line: sel.end }
        : path
          ? { file_path: path }
          : {}),
    ...(commit ? { commit } : {}),
  }

  return (
    <div className="grid-15 grid min-w-0 items-start gap-4 border border-[var(--rule)] p-3 md:grid-cols-[220px_minmax(0,1fr)] xl:grid-cols-[260px_minmax(0,1fr)_360px]">
      <Card kicker="Index" title={`Files${files.data ? ` (${files.data.length})` : ''}`} className="explorer-index min-w-0 md:sticky">
        {files.isLoading && <Spinner />}
        {files.isError && <ErrorState error={files.error} />}
        {files.data && (
          <div className="max-h-[36vh] min-w-0 overflow-auto md:max-h-[75vh]">
            <FileTree files={files.data} selected={path} onSelect={(p) => update({ path: p, line: null, end: null, symbol: null, commit })} />
          </div>
        )}
      </Card>

      <div className="min-w-0 space-y-4">
        {!path && <div className="md:col-span-1 xl:col-span-2"><EmptyState title="Select a file">Choose a file from the tree to browse its code, symbols and history.</EmptyState></div>}
        {path && (
          <Card
            kicker="Dig site"
            title={<PathText value={path} className="font-mono normal-case tracking-normal" />}
            actions={
              <span className="flex flex-wrap items-center gap-2 text-xs text-[var(--secondary)]">
                {file.data?.file.language && <Badge>{file.data.file.language}</Badge>}
                {file.data?.file.parse_status && <Badge tone={file.data.file.parse_status === 'failed' ? 'red' : 'slate'}>{file.data.file.parse_status}</Badge>}
                {file.data?.commit_sha && <span className="font-mono">@ {shortSha(file.data.commit_sha)}</span>}
                {commit && <Badge>revision</Badge>}
              </span>
            }
          >
            {file.isLoading && <Spinner label="Loading file…" />}
            {file.isError && <ErrorState error={file.error} title="Could not load file" />}
            {file.data && file.data.content === null && <EmptyState title="Content not stored">The file is binary, too large, or was skipped.</EmptyState>}
            {file.data && file.data.content !== null && (
              <>
                {file.data.path_history.length > 1 && (
                  <p className="mb-2 meta">
                    Previously:{' '}
                    {file.data.path_history.slice(1).map((p, i) => (
                      <span key={`${p}-${i}`}>
                        {i > 0 ? ' ← ' : ''}
                        <PathText value={p} />
                      </span>
                    ))}
                  </p>
                )}
                <p className="mb-2 meta">
                  {file.data.file.language && DOC_LANGUAGES.has(file.data.file.language)
                    ? 'Click a line number to select it; shift-click to select a range. Long documentation lines wrap.'
                    : 'Click a line number to select it; shift-click to select a range.'}
                </p>
                <CodeView content={file.data.content} selection={sel} onSelect={pickLines} label={`Source of ${path}`} wrap={!!file.data.file.language && DOC_LANGUAGES.has(file.data.file.language)} language={file.data.file.language} />
              </>
            )}
          </Card>
        )}
      </div>

      {path && (
        <div className="order-3 min-w-0 space-y-4 md:col-start-2 xl:col-start-3 xl:row-start-1">
          <Card kicker="Inquiry" title="Investigate">
            <p className="mb-3 text-sm text-[var(--ink)]">
              Target:{' '}
              <PathText
                className="font-mono text-xs"
                value={activeSymbol ? `${activeSymbol.kind} ${activeSymbol.qualified_name}` : sel ? `${path}:${sel.start}${sel.end !== sel.start ? `-${sel.end}` : ''}` : path}
              />
            </p>
            <InvestigateForm repositoryId={repo.id} target={target} allowCloud={repo.allow_cloud_llm} />
          </Card>
          <Card kicker="Catalog" title="Symbols">
            {symbols.isLoading && <Spinner />}
            {symbols.isError && <ErrorState error={symbols.error} />}
            {symbols.data && <SymbolList symbols={symbols.data} activeId={symbolId} onPick={pickSymbol} />}
          </Card>
          {sel && (
            <Card kicker="Strata" title="History of selection">
              <SelectionHistory repoId={repo.id} path={path} sel={sel} symbol={activeSymbol} />
            </Card>
          )}
          <Card kicker="Cross references" title="Related files">
            <RelatedFiles repoId={repo.id} path={path} />
          </Card>
        </div>
      )}
    </div>
  )
}

export function ExplorerPage() {
  const { id = '' } = useParams()
  return <RepoShell id={id}>{(repo) => <Explorer repo={repo} />}</RepoShell>
}
