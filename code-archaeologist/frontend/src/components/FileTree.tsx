import { useMemo, useState } from 'react'
import type { RepoFile } from '../api/types'

interface Dir {
  name: string
  path: string
  dirs: Map<string, Dir>
  files: RepoFile[]
}

function buildTree(files: RepoFile[]): Dir {
  const root: Dir = { name: '', path: '', dirs: new Map(), files: [] }
  for (const f of files) {
    const parts = f.path.split('/')
    let cur = root
    for (let i = 0; i < parts.length - 1; i++) {
      const p = parts.slice(0, i + 1).join('/')
      let next = cur.dirs.get(parts[i])
      if (!next) {
        next = { name: parts[i], path: p, dirs: new Map(), files: [] }
        cur.dirs.set(parts[i], next)
      }
      cur = next
    }
    cur.files.push(f)
  }
  return root
}

function DirNode({ dir, depth, selected, onSelect, open, toggle }: {
  dir: Dir
  depth: number
  selected: string | null
  onSelect: (path: string) => void
  open: Set<string>
  toggle: (path: string) => void
}) {
  const dirs = [...dir.dirs.values()].sort((a, b) => a.name.localeCompare(b.name))
  const files = [...dir.files].sort((a, b) => a.path.localeCompare(b.path))
  return (
    <ul role={depth === 0 ? 'tree' : 'group'} aria-label={depth === 0 ? 'Repository files' : undefined}>
      {dirs.map((d) => {
        const isOpen = open.has(d.path)
        return (
          <li key={d.path} role="treeitem" aria-expanded={isOpen} aria-selected={false}>
            <button
              type="button"
              onClick={() => toggle(d.path)}
              className="flex w-full min-w-0 items-center gap-1 px-1 py-0.5 text-left font-mono text-[12px] text-[var(--ink)] hover:bg-[rgba(154,118,98,.08)]"
              style={{ paddingLeft: depth * 12 + 4 }}
            >
              <span aria-hidden="true" className="w-3 text-[var(--secondary)]">{isOpen ? '▾' : '▸'}</span>
              <span className="min-w-0 truncate">{d.name}/</span>
            </button>
            {isOpen && <DirNode dir={d} depth={depth + 1} selected={selected} onSelect={onSelect} open={open} toggle={toggle} />}
          </li>
        )
      })}
      {files.map((f) => {
        const name = f.path.split('/').pop()
        const isSel = f.path === selected
        return (
          <li key={f.path} role="treeitem" aria-selected={isSel}>
            <button
              type="button"
              onClick={() => onSelect(f.path)}
              aria-current={isSel ? 'true' : undefined}
              title={f.path}
              className={`flex w-full min-w-0 items-center justify-between gap-2 px-1 py-0.5 text-left font-mono text-[12px] ${isSel ? 'bg-[rgba(154,118,98,.14)] font-medium text-[var(--ink)]' : 'text-[var(--secondary)] hover:bg-[rgba(154,118,98,.08)]'}`}
              style={{ paddingLeft: depth * 12 + 20 }}
            >
              <span className={`min-w-0 truncate ${f.is_deleted ? 'line-through' : ''}`}>{name}</span>
              {f.language && <span className="kicker shrink-0">{f.language}</span>}
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function FileTree({ files, selected, onSelect }: { files: RepoFile[]; selected: string | null; onSelect: (path: string) => void }) {
  const [filter, setFilter] = useState('')
  const filtered = useMemo(() => {
    const f = filter.trim().toLowerCase()
    return f ? files.filter((x) => x.path.toLowerCase().includes(f)) : files
  }, [files, filter])
  const tree = useMemo(() => buildTree(filtered), [filtered])
  const [open, setOpen] = useState<Set<string>>(() => {
    const s = new Set<string>()
    if (selected) {
      const parts = selected.split('/')
      for (let i = 1; i < parts.length; i++) s.add(parts.slice(0, i).join('/'))
    }
    return s
  })
  const allOpen = useMemo(() => {
    if (!filter.trim()) return open
    const s = new Set<string>()
    for (const f of filtered) {
      const parts = f.path.split('/')
      for (let i = 1; i < parts.length; i++) s.add(parts.slice(0, i).join('/'))
    }
    return s
  }, [filter, filtered, open])
  const toggle = (p: string) =>
    setOpen((prev) => {
      const s = new Set(prev)
      if (s.has(p)) s.delete(p)
      else s.add(p)
      return s
    })
  return (
    <div className="min-w-0">
      <label htmlFor="file-filter" className="sr-only">Filter files</label>
      <input id="file-filter" className="input mb-2" placeholder="Filter files…" value={filter} onChange={(e) => setFilter(e.target.value)} />
      {filtered.length === 0 ? <p className="text-sm text-[var(--secondary)]">No matching files.</p> : (
        <DirNode dir={tree} depth={0} selected={selected} onSelect={onSelect} open={allOpen} toggle={toggle} />
      )}
    </div>
  )
}
