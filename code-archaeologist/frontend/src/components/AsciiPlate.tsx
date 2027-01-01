/** Decorative ASCII plates for Ulrich. Hidden from assistive tech; never used as content. */

/** Keep the first line's indent. String.trim() would shift the plate left of the rows below it. */
function plateArt(raw: string) {
  return raw.replace(/^\n/, '').replace(/\n[ \t]*$/, '')
}

const STRATA = plateArt(String.raw`
        .  :  .  :  .  :  .  :  .  :  .  :  .  :  .
   ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ::::::::::::::::::::::::::::::::::::::::::::::::
   ------------------------------------------------   04  surface
     ::    ::    ::    ::    ::    ::    ::    ::
   ================================================   03  merge
     ##    ##    ##    ##    ##    ##    ##    ##
   ++++++++++++++++++++++++++++++++++++++++++++++++   02  find
     ::    ::    ::    ::    ::    ::    ::    ::
   ################################################   01  origin
                    |              |
                 [  trench   /   grid  ]
`)

const GRID = plateArt(String.raw`
   +--+--+--+--+--+--+--+--+--+--+
   |  |##|  |  |::|  |##|  |  |::|
   +--+--+--+--+--+--+--+--+--+--+
   |::|  |##|  |  |##|  |::|  |  |
   +--+--+--+--+--+--+--+--+--+--+
   |  |::|  |##|  |  |::|  |##|  |
   +--+--+--+--+--+--+--+--+--+--+
   |##|  |  |::|  |##|  |  |::|##|
   +--+--+--+--+--+--+--+--+--+--+
`)

const CATALOG = plateArt(String.raw`
   01  commit        ·  ·  ·  ·  ·  ·  ·  ·  08  issue
   02  pull request  ·  ·  ·  ·  ·  ·  ·  ·  09  review
   03  doc chunk     ·  ·  ·  ·  ·  ·  ·  ·  10  symbol
   04  code span     ·  ·  ·  ·  ·  ·  ·  ·  11  blame
   05  path history  ·  ·  ·  ·  ·  ·  ·  ·  12  unknown
`)

const TRENCH = plateArt(String.raw`
   ::  ::  ::  ::
   --------------
   ##  ##  ##  ##
`)

const LEDGER = plateArt(String.raw`
   +------------------------------+
   |  field ledger                |
   |  env     read-only           |
   |  key     this session        |
   |  leave   local unless asked  |
   +------------------------------+
`)

const PLATES = {
  strata: {
    art: STRATA,
    caption: 'Plate 01  /  excavation strata',
    note: 'Newest soil sits on top. Each band is a recorded change; the trench is the question under study.',
  },
  grid: {
    art: GRID,
    caption: 'Plate 02  /  dig grid',
    note: 'A survey square over the repository. Marked cells are files, symbols, and cited finds.',
  },
  catalog: {
    art: CATALOG,
    caption: 'Plate 03  /  catalog index',
    note: 'Every explanation is filed against a retrieved item. Unlisted reasons stay unknown.',
  },
  trench: {
    art: TRENCH,
    caption: 'Empty trench',
    note: '',
  },
  ledger: {
    art: LEDGER,
    caption: 'Plate 04  /  field ledger',
    note: 'Server settings stay on this machine. Change them with environment variables, not from this page.',
  },
} as const

export type AsciiPlateKind = keyof typeof PLATES

export function AsciiPlate({ kind = 'strata', compact = false }: { kind?: AsciiPlateKind; compact?: boolean }) {
  const plate = PLATES[kind]
  return (
    <figure className={`ascii-plate ${compact ? 'ascii-plate-compact' : ''}`} aria-hidden="true">
      <figcaption className="ascii-plate-caption">{plate.caption}</figcaption>
      <div className="ascii-plate-body">
        <pre>{plate.art}</pre>
        {!compact && plate.note && <p className="ascii-plate-note">{plate.note}</p>}
      </div>
    </figure>
  )
}
