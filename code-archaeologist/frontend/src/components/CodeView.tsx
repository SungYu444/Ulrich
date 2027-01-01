import { useEffect, useMemo, useRef, useState } from 'react'
import { highlightLines } from '../lib/highlight'

export interface LineRange {
  start: number
  end: number
}

/** Read-only code view with line numbers. Click a line number to select it; shift-click extends the selection. */
export function CodeView({ content, selection, onSelect, label, firstLine = 1, wrap = false, language = null }: {
  content: string
  selection: LineRange | null
  onSelect?: (r: LineRange) => void
  label: string
  /** Line number of the first line of `content` (for excerpts). */
  firstLine?: number
  /** Wrap long documentation lines instead of forcing a sideways scroll. */
  wrap?: boolean
  /** Detected language; known code languages are syntax-highlighted. */
  language?: string | null
}) {
  const highlighted = useMemo(() => highlightLines(content, language), [content, language])
  const scrollerRef = useRef<HTMLDivElement>(null)
  const tableRef = useRef<HTMLTableElement>(null)
  const first = selection?.start
  const [overflows, setOverflows] = useState(false)

  useEffect(() => {
    const scroller = scrollerRef.current
    if (!first || !scroller) return
    const el = scroller.querySelector<HTMLElement>(`[data-line="${first}"]`)
    if (!el) return
    // Keep the jump inside the code pane so the sticky header does not cover the page title.
    const scrollerBox = scroller.getBoundingClientRect()
    const lineBox = el.getBoundingClientRect()
    const alreadyVisible = lineBox.top >= scrollerBox.top && lineBox.bottom <= scrollerBox.bottom
    if (alreadyVisible) return
    const delta = lineBox.top - scrollerBox.top - Math.max(0, (scroller.clientHeight - lineBox.height) / 2)
    scroller.scrollTop = Math.max(0, scroller.scrollTop + delta)
  }, [first, content])

  useEffect(() => {
    const el = scrollerRef.current
    if (!el || wrap) {
      setOverflows(false)
      return
    }
    const check = () => setOverflows(el.scrollWidth > el.clientWidth + 1)
    check()
    const observer = new ResizeObserver(check)
    observer.observe(el)
    if (tableRef.current) observer.observe(tableRef.current)
    void document.fonts?.ready.then(check)
    return () => observer.disconnect()
  }, [content, wrap])

  const click = (n: number, shift: boolean) => {
    if (!onSelect) return
    if (shift && selection) onSelect({ start: Math.min(selection.start, n), end: Math.max(selection.start, n) })
    else onSelect({ start: n, end: n })
  }

  return (
    <div className="instrument min-w-0" role="region" aria-label={label}>
      <p className="kicker instrument-kicker px-4 pt-3">Instrument / code stratum</p>
      {overflows && (
        <p className="instrument-kicker px-4 pt-1 font-mono text-[11px] tracking-[0.04em]">Scroll sideways to read the full line.</p>
      )}
      <div ref={scrollerRef} className="code-scroll max-h-[70vh] overflow-auto" tabIndex={0}>
        <table ref={tableRef} className={`code-table mt-2 w-full font-mono text-[13px] leading-5 ${wrap ? 'code-wrap' : 'min-w-max'}`}>
          <tbody>
            {highlighted.map((tokens, i) => {
              const n = i + firstLine
              const sel = selection && n >= selection.start && n <= selection.end
              return (
                <tr key={n} data-line={n} className={sel ? 'code-line-selected' : undefined}>
                  <td className="code-gutter w-12 min-w-[2.75rem] select-none whitespace-nowrap border-r border-[rgba(214,208,197,.22)] pr-2 text-right align-top">
                    {onSelect ? (
                      <button
                        type="button"
                        tabIndex={-1}
                        className="w-full whitespace-nowrap text-right hover:text-[var(--cream)]"
                        aria-label={`Select line ${n}`}
                        onClick={(e) => click(n, e.shiftKey)}
                      >
                        {n}
                      </button>
                    ) : n}
                  </td>
                  <td className={`px-3 text-[var(--cream)] ${wrap ? 'whitespace-pre-wrap break-words' : 'whitespace-pre'}`}>
                    {tokens.map((token, ti) => (
                      <span key={ti} className={token.kind === 'plain' ? undefined : `tok-${token.kind}`}>{token.text}</span>
                    ))}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
