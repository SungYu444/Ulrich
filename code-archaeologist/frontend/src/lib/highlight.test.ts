import { describe, expect, it } from 'vitest'
import { highlightLines, languageIsHighlighted } from './highlight'

function kinds(line: { text: string; kind: string }[]) {
  return line.map((token) => `${token.kind}:${token.text}`)
}

describe('highlightLines', () => {
  it('marks Python keywords, strings, comments and numbers', () => {
    const [line] = highlightLines('def export_notes(request):  # check\n    return "notes"\n', 'python')
    expect(kinds(line)).toEqual([
      'keyword:def',
      'plain: export_notes(request):  ',
      'comment:# check',
    ])
    const second = highlightLines('def export_notes(request):  # check\n    return "notes"\n', 'python')[1]
    expect(second.some((token) => token.kind === 'keyword' && token.text === 'return')).toBe(true)
    expect(second.some((token) => token.kind === 'string' && token.text === '"notes"')).toBe(true)
  })

  it('keeps a Python triple-quoted string across lines', () => {
    const lines = highlightLines('x = """one\ntwo"""\n', 'python')
    expect(lines[0].some((token) => token.kind === 'string' && token.text.includes('"""one'))).toBe(true)
    expect(lines[1].every((token) => token.kind === 'string')).toBe(true)
  })

  it('highlights TypeScript keywords and leaves unknown languages plain', () => {
    const [line] = highlightLines('export function check(): number { return 1 }', 'typescript')
    expect(line.some((token) => token.kind === 'keyword' && token.text === 'function')).toBe(true)
    expect(line.some((token) => token.kind === 'number' && token.text === '1')).toBe(true)
    expect(highlightLines('<script>alert(1)</script>', 'text')).toEqual([[{ text: '<script>alert(1)</script>', kind: 'plain' }]])
    expect(languageIsHighlighted('python')).toBe(true)
    expect(languageIsHighlighted('kotlin')).toBe(true)
    expect(languageIsHighlighted('ruby')).toBe(true)
    expect(languageIsHighlighted('c')).toBe(true)
    expect(languageIsHighlighted('cpp')).toBe(true)
    expect(languageIsHighlighted('markdown')).toBe(false)
    const [kotlin] = highlightLines('fun check(): Boolean = true', 'kotlin')
    expect(kotlin.some((token) => token.kind === 'keyword' && token.text === 'fun')).toBe(true)
    const [ruby] = highlightLines('def check_permission # note', 'ruby')
    expect(ruby.some((token) => token.kind === 'keyword' && token.text === 'def')).toBe(true)
    const [c] = highlightLines('#include "authz.h"', 'c')
    expect(c.some((token) => token.kind === 'keyword' && token.text.startsWith('#include'))).toBe(true)
    const [directive] = highlightLines('int n = 1; // keep', 'c')
    expect(directive.some((token) => token.kind === 'comment' && token.text === '// keep')).toBe(true)
    const [rubyPredicate] = highlightLines('defined?(user)', 'ruby')
    expect(rubyPredicate.some((token) => token.kind === 'keyword' && token.text === 'defined?')).toBe(true)
    const [regex] = highlightLines('const re = /notes:export/i', 'javascript')
    expect(regex.some((token) => token.kind === 'string' && token.text === '/notes:export/i')).toBe(true)
    const [div] = highlightLines('const n = total / count', 'javascript')
    expect(div.some((token) => token.text.includes('/'))).toBe(true)
    expect(div.every((token) => token.kind !== 'string')).toBe(true)
    const [raw] = highlightLines('let s = r#"http://x"#;', 'rust')
    expect(raw.some((token) => token.kind === 'string' && token.text === 'r#"http://x"#')).toBe(true)
  })

  it('never drops source characters', () => {
    const src = 'if (user) {\n  return check_permission(user, "notes:export")\n}\n'
    const joined = highlightLines(src, 'javascript').map((line) => line.map((token) => token.text).join('')).join('\n')
    expect(joined).toBe('if (user) {\n  return check_permission(user, "notes:export")\n}')
  })
})
