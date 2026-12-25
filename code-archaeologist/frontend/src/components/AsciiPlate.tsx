/** Decorative ASCII plates for Ulrich. Hidden from assistive tech; never used as content. */

const STRATA = String.raw`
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
`.trim()

const GRID = String.raw`
   +--+--+--+--+--+--+--+--+--+--+
   |  |##|  |  |::|  |##|  |  |::|
   +--+--+--+--+--+--+--+--+--+--+
   |::|  |##|  |  |##|  |::|  |  |
   +--+--+--+--+--+--+--+--+--+--+
   |  |::|  |##|  |  |::|  |##|  |
   +--+--+--+--+--+--+--+--+--+--+
   |##|  |  |::|  |##|  |  |::|##|
   +--+--+--+--+--+--+--+--+--+--+
`.trim()

const CATALOG = String.raw`
   01  commit        ·  ·  ·  ·  ·  ·  ·  ·  08  issue
   02  pull request  ·  ·  ·  ·  ·  ·  ·  ·  09  review
   03  doc chunk     ·  ·  ·  ·  ·  ·  ·  ·  10  symbol
   04  code span     ·  ·  ·  ·  ·  ·  ·  ·  11  blame
   05  path history  ·  ·  ·  ·  ·  ·  ·  ·  12  unknown
`.trim()

const TRENCH = String.raw`
   ::  ::  ::  ::
   --------------
   ##  ##  ##  ##
`.trim()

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
