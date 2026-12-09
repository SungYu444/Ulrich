import { useEffect, useRef } from 'react'

export interface LineRange {
  start: number
  end: number
}

/** Read-only code view with line numbers. Click a line number to select it; shift-click extends the selection. */
export function CodeView({ content, selection, onSelect, label, firstLine = 1 }: {
  content: string
  selection: LineRange | null
  onSelect?: (r: LineRange) => void
  label: string
  /** Line number of the first line of `content` (for excerpts). */
  firstLine?: number
}) {
  const lines = content.split(/\r?\n/)
  if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop()
  const ref = useRef<HTMLDivElement>(null)
  const first = selection?.start

  useEffect(() => {
    if (!first || !ref.current) return
    const el = ref.current.querySelector<HTMLElement>(`[data-line="${first}"]`)
    if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'center' })
  }, [first, content])

  const click = (n: number, shift: boolean) => {
    if (!onSelect) return
    if (shift && selection) onSelect({ start: Math.min(selection.start, n), end: Math.max(selection.start, n) })
    else onSelect({ start: n, end: n })
  }

  return (
    <div ref={ref} className="max-h-[70vh] overflow-auto rounded-md border border-slate-200 bg-white" role="region" aria-label={label} tabIndex={0}>
      <table className="w-full border-collapse font-mono text-[13px] leading-5">
        <tbody>
          {lines.map((text, i) => {
            const n = i + firstLine
            const sel = selection && n >= selection.start && n <= selection.end
            return (
              <tr key={n} data-line={n} className={sel ? 'bg-amber-100' : undefined}>
                <td className="w-12 select-none border-r border-slate-100 pr-2 text-right align-top text-slate-400">
                  {onSelect ? (
                    <button
                      type="button"
                      tabIndex={-1}
                      className="w-full text-right hover:text-indigo-700"
                      aria-label={`Select line ${n}`}
                      onClick={(e) => click(n, e.shiftKey)}
                    >
                      {n}
                    </button>
                  ) : n}
                </td>
                <td className="whitespace-pre px-3 text-slate-800">{text || ' '}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
