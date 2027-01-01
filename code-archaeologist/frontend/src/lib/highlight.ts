/** Token kinds used by the code browser. Text is never interpreted as HTML. */
export type TokenKind = 'plain' | 'keyword' | 'string' | 'comment' | 'number' | 'builtin'

export interface Token {
  text: string
  kind: TokenKind
}

type Carry =
  | { mode: 'plain' }
  | { mode: 'block'; end: string }
  | { mode: 'string'; end: string; escape: boolean; multiline: boolean }

interface LangSpec {
  lineComments: string[]
  blockComments: Array<[string, string]>
  strings: Array<{ start: string; end: string; escape: boolean; multiline: boolean }>
  keywords: Set<string>
  builtins: Set<string>
  identExtra?: string
  regex?: boolean
  rawStrings?: 'rust' | 'cpp'
  directives?: boolean
}

const words = (value: string) => new Set(value.split(/\s+/).filter(Boolean))

const C_STRINGS = [
  { start: '"', end: '"', escape: true, multiline: false },
  { start: "'", end: "'", escape: true, multiline: false },
]

const SPECS: Record<string, LangSpec> = {
  python: {
    lineComments: ['#'],
    blockComments: [],
    strings: [
      { start: '"""', end: '"""', escape: true, multiline: true },
      { start: "'''", end: "'''", escape: true, multiline: true },
      { start: '"', end: '"', escape: true, multiline: false },
      { start: "'", end: "'", escape: true, multiline: false },
    ],
    keywords: words('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case'),
    builtins: words('abs all any bool dict enumerate float int len list max min open print range set str sum tuple type zip'),
  },
  javascript: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: [
      { start: '`', end: '`', escape: true, multiline: true },
      ...C_STRINGS,
    ],
    keywords: words('async await break case catch class const continue debugger default delete do else export extends finally for from function if import in instanceof let new of return static super switch this throw try typeof var void while with yield'),
    builtins: words('Array Boolean Date Error JSON Map Math Number Object Promise RegExp Set String console'),
    regex: true,
  },
  go: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: [
      { start: '`', end: '`', escape: false, multiline: true },
      ...C_STRINGS,
    ],
    keywords: words('break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var'),
    builtins: words('append cap close copy delete len make new panic print println recover'),
  },
  java: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: [
      { start: '"""', end: '"""', escape: true, multiline: true },
      ...C_STRINGS,
    ],
    keywords: words('abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while var record sealed permits yield'),
    builtins: words('String Object Integer Boolean List Map Optional'),
  },
  rust: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: C_STRINGS,
    keywords: words('as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while'),
    builtins: words('Option Result Some None Ok Err Vec String str i32 i64 u32 u64 usize bool'),
    rawStrings: 'rust',
  },
  csharp: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: [
      { start: '"""', end: '"""', escape: true, multiline: true },
      { start: '@"', end: '"', escape: false, multiline: true },
      ...C_STRINGS,
    ],
    keywords: words('abstract as base bool break byte case catch char checked class const continue decimal default delegate do double else enum event explicit extern false finally fixed float for foreach goto if implicit in int interface internal is lock long namespace new null object operator out override params private protected public readonly record ref return sbyte sealed short sizeof stackalloc static string struct switch this throw true try typeof uint ulong unchecked unsafe ushort using virtual void volatile while var async await'),
    builtins: words('Console String Object List Dictionary Task'),
  },
  kotlin: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: [
      { start: '"""', end: '"""', escape: true, multiline: true },
      ...C_STRINGS,
    ],
    keywords: words('as break class continue do else false for fun if in interface is null object package return super this throw true try typealias typeof val var when while by catch constructor delegate dynamic field file finally get import init param property receiver set setparam where actual abstract annotation companion const crossinline data enum expect external final infix inline inner internal lateinit noinline open operator out override private protected public reified sealed suspend tailrec vararg'),
    builtins: words('Any Boolean Int Long String Unit List Map'),
  },
  ruby: {
    lineComments: ['#'],
    blockComments: [],
    strings: C_STRINGS,
    keywords: words('BEGIN END alias and begin break case class def defined? do else elsif end ensure false for if in module next nil not or redo rescue retry return self super then true undef unless until when while yield require require_relative'),
    builtins: words('Array Hash String Integer'),
    identExtra: '?!',
  },
  c: {
    lineComments: ['//'],
    blockComments: [['/*', '*/']],
    strings: C_STRINGS,
    directives: true,
    keywords: words('auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while _Bool _Complex _Imaginary'),
    builtins: words('NULL size_t'),
  },
}

SPECS.typescript = {
  ...SPECS.javascript,
  keywords: words(`${[...SPECS.javascript.keywords].join(' ')} abstract any as asserts boolean declare enum implements infer interface is keyof module namespace never readonly require type unknown`),
}
SPECS.tsx = SPECS.typescript
SPECS.cpp = {
  ...SPECS.c,
  keywords: words(`${[...SPECS.c.keywords].join(' ')} bool catch class const_cast delete dynamic_cast explicit export false friend mutable namespace new noexcept nullptr operator private protected public reinterpret_cast static_cast template this throw true try typename using virtual`),
  builtins: words('NULL size_t std string vector'),
  rawStrings: 'cpp',
}

const ALIASES: Record<string, string> = {
  py: 'python',
  js: 'javascript',
  jsx: 'javascript',
  ts: 'typescript',
  cs: 'csharp',
}

function specFor(language: string | null | undefined): LangSpec | null {
  if (!language) return null
  const key = ALIASES[language] ?? language
  return SPECS[key] ?? null
}

function push(tokens: Token[], text: string, kind: TokenKind) {
  if (!text) return
  const last = tokens[tokens.length - 1]
  if (last && last.kind === kind) last.text += text
  else tokens.push({ text, kind })
}

function startsWith(source: string, index: number, value: string): boolean {
  return source.startsWith(value, index)
}

function readString(source: string, index: number, end: string, escape: boolean, multiline: boolean): { text: string; closed: boolean } {
  let i = index
  while (i < source.length) {
    if (!multiline && source[i] === '\n') return { text: source.slice(index, i), closed: false }
    if (escape && source[i] === '\\' && i + 1 < source.length) {
      i += 2
      continue
    }
    if (startsWith(source, i, end)) return { text: source.slice(index, i + end.length), closed: true }
    i += 1
  }
  return { text: source.slice(index), closed: false }
}

function regexAllowed(tokens: Token[]): boolean {
  for (let i = tokens.length - 1; i >= 0; i -= 1) {
    const text = tokens[i].text.trim()
    if (!text) continue
    if (tokens[i].kind === 'keyword') return true
    const last = text[text.length - 1]
    return !/[A-Za-z0-9_$)\]'"`]/.test(last)
  }
  return true
}

function readRegex(source: string, index: number): string | null {
  let i = index + 1
  let inClass = false
  while (i < source.length) {
    const ch = source[i]
    if (ch === '\\' && i + 1 < source.length) {
      i += 2
      continue
    }
    if (ch === '[') inClass = true
    else if (ch === ']') inClass = false
    else if (ch === '/' && !inClass) {
      i += 1
      while (i < source.length && /[a-z]/i.test(source[i])) i += 1
      return source.slice(index, i)
    }
    i += 1
  }
  return null
}

function readRawString(source: string, index: number, kind: LangSpec['rawStrings']): { text: string; end: string; closed: boolean } | null {
  if (kind === 'rust' && source[index] === 'r') {
    let hashes = 0
    let i = index + 1
    while (source[i] === '#') {
      hashes += 1
      i += 1
    }
    if (source[i] !== '"') return null
    const end = `"${'#'.repeat(hashes)}`
    const close = source.indexOf(end, i + 1)
    if (close === -1) return { text: source.slice(index), end, closed: false }
    return { text: source.slice(index, close + end.length), end, closed: true }
  }
  if (kind === 'cpp' && source.startsWith('R"', index)) {
    const open = source.indexOf('(', index + 2)
    if (open === -1 || open - (index + 2) > 16) return null
    const delim = source.slice(index + 2, open)
    const end = `)${delim}"`
    const close = source.indexOf(end, open + 1)
    if (close === -1) return { text: source.slice(index), end, closed: false }
    return { text: source.slice(index, close + end.length), end, closed: true }
  }
  return null
}

function highlightChunk(source: string, spec: LangSpec, carry: Carry): { tokens: Token[]; carry: Carry } {
  const tokens: Token[] = []
  let i = 0

  if (carry.mode === 'block') {
    const end = source.indexOf(carry.end)
    if (end === -1) {
      push(tokens, source, 'comment')
      return { tokens, carry }
    }
    push(tokens, source.slice(0, end + carry.end.length), 'comment')
    i = end + carry.end.length
    carry = { mode: 'plain' }
  } else if (carry.mode === 'string') {
    const read = readString(source, 0, carry.end, carry.escape, true)
    push(tokens, read.text, 'string')
    if (!read.closed) return { tokens, carry }
    i = read.text.length
    carry = { mode: 'plain' }
  }

  while (i < source.length) {
    const block = spec.blockComments.find(([start]) => startsWith(source, i, start))
    if (block) {
      const end = source.indexOf(block[1], i + block[0].length)
      if (end === -1) {
        push(tokens, source.slice(i), 'comment')
        return { tokens, carry: { mode: 'block', end: block[1] } }
      }
      push(tokens, source.slice(i, end + block[1].length), 'comment')
      i = end + block[1].length
      continue
    }

    const line = spec.lineComments.find((marker) => startsWith(source, i, marker))
    if (line) {
      push(tokens, source.slice(i), 'comment')
      break
    }

    if (spec.directives && source[i] === '#' && source.slice(0, i).trim() === '') {
      push(tokens, source.slice(i), 'keyword')
      break
    }

    const raw = readRawString(source, i, spec.rawStrings)
    if (raw) {
      push(tokens, raw.text, 'string')
      if (!raw.closed) return { tokens, carry: { mode: 'string', end: raw.end, escape: false, multiline: true } }
      i += raw.text.length
      continue
    }

    const str = spec.strings.find((item) => startsWith(source, i, item.start))
    if (str) {
      const read = readString(source, i + str.start.length, str.end, str.escape, str.multiline)
      const text = str.start + read.text
      push(tokens, text, 'string')
      if (!read.closed && str.multiline) {
        return { tokens, carry: { mode: 'string', end: str.end, escape: str.escape, multiline: true } }
      }
      i += text.length
      continue
    }

    const ch = source[i]
    if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(source[i + 1] ?? ''))) {
      let j = i + 1
      while (j < source.length && /[0-9A-Fa-fxXbBoO._]/.test(source[j])) j += 1
      push(tokens, source.slice(i, j), 'number')
      i = j
      continue
    }

    if (spec.regex && ch === '/' && regexAllowed(tokens)) {
      const regex = readRegex(source, i)
      if (regex) {
        push(tokens, regex, 'string')
        i += regex.length
        continue
      }
    }

    const extra = spec.identExtra ?? ''
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i + 1
      while (j < source.length && (/[A-Za-z0-9_$]/.test(source[j]) || extra.includes(source[j]))) j += 1
      const word = source.slice(i, j)
      const kind: TokenKind = spec.keywords.has(word) ? 'keyword' : spec.builtins.has(word) ? 'builtin' : 'plain'
      push(tokens, word, kind)
      i = j
      continue
    }

    push(tokens, ch, 'plain')
    i += 1
  }

  return { tokens, carry }
}

/** Split source into per-line tokens. Unknown languages stay plain text. */
export function highlightLines(content: string, language: string | null | undefined): Token[][] {
  const lines = content.split(/\r?\n/)
  if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop()
  const spec = specFor(language)
  if (!spec) return lines.map((line) => [{ text: line || ' ', kind: 'plain' as const }])

  let carry: Carry = { mode: 'plain' }
  return lines.map((line) => {
    const result = highlightChunk(line, spec, carry)
    carry = result.carry
    return result.tokens.length ? result.tokens : [{ text: ' ', kind: 'plain' }]
  })
}

export function languageIsHighlighted(language: string | null | undefined): boolean {
  return specFor(language) !== null
}
