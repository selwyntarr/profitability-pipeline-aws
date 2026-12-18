import { useEffect, useRef, useState } from 'react'
import { ENDS, num, type Overview } from '../api'

const HEIGHT = 400
const BAR = 14
const STAGES = {
  matched: ['Matched', '#ffffff'],
  needs_review: ['Needs review', '#ffeca3'],
  no_match: ['No match', '#58616b'],
  not_matched_yet: ['Not matched yet', '#8b939a'],
} as const
const END_COLOURS = { BUY: '#ffd84a', WATCH: '#ffeca3', SKIP: '#8b939a', NO_DATA: '#58616b', NO_RESULT: '#c9ced2' }

interface Node { key: string; name: string; count: number; colour: string; x: number; y: number; h: number; into: number; out: number }

const slot = (count: number, scale: number) => Math.max(count * scale + 12, 37)

export default function Flow({ overview: o }: { overview: Overview }) {
  const svg = useRef<SVGSVGElement>(null)
  const [width, setWidth] = useState(820)
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    watch.observe(svg.current!)
    return () => watch.disconnect()
  }, [])

  const total = (field: 'stage' | 'end', key: string) =>
    o.flow.reduce((sum, f) => sum + (f[field] === key ? f.count : 0), 0)

  const columns = [
    o.sources.map((s) => ({ key: s.id, name: s.label, count: s.accepted + s.rejected, colour: '#8b939a' })),
    [
      { key: 'accepted', name: 'Clean rows', count: o.accepted, colour: '#ffffff' },
      { key: 'rejected', name: 'Rejected', count: o.rejected, colour: '#ff8a5c' },
    ],
    Object.entries(STAGES).map(([key, [name, colour]]) => ({ key, name, count: total('stage', key), colour })),
    Object.entries(END_COLOURS).map(([key, colour]) => (
      { key, name: ENDS[key as keyof typeof END_COLOURS], count: total('end', key), colour })),
  ].map((column) => column.filter((n) => n.count > 0))

  let scale = HEIGHT / o.sent
  while (columns.some((c) => c.reduce((sum, n) => sum + slot(n.count, scale), 0) > HEIGHT) && scale * o.sent > 40) scale *= 0.97

  const xs = [150, width * 0.4, width * 0.65, width - 120]
  const nodes: Node[][] = columns.map((column, i) => {
    let y = 4
    return column.map((n) => {
      const node = { ...n, x: xs[i], y, h: n.count * scale, into: y, out: y }
      y += slot(n.count, scale)
      return node
    })
  })

  const links: { d: string; colour: string }[] = []
  const link = (from: Node | undefined, to: Node | undefined, count: number, colour: string) => {
    if (!from || !to || !count) return
    const h = count * scale
    const [x, y, z, m] = [from.x + BAR, from.out, to.into, (from.x + BAR + to.x) / 2]
    from.out += h
    to.into += h
    links.push({ colour, d: `M${x} ${y}C${m} ${y} ${m} ${z} ${to.x} ${z}V${z + h}C${m} ${z + h} ${m} ${y + h} ${x} ${y + h}Z` })
  }
  const find = (column: number, key: string) => nodes[column].find((n) => n.key === key)
  o.sources.forEach((s) => {
    link(find(0, s.id), find(1, 'accepted'), s.accepted, '#8b939a')
    link(find(0, s.id), find(1, 'rejected'), s.rejected, '#ff8a5c')
  })
  nodes[2].forEach((n) => link(find(1, 'accepted'), n, n.count, n.colour))
  nodes[2].forEach((stage) => nodes[3].forEach((end) => {
    const flow = o.flow.find((f) => f.stage === stage.key && f.end === end.key)
    link(stage, end, flow?.count ?? 0, end.colour)
  }))

  const summary = nodes.map((column) => column.map((n) => `${n.name} ${num(n.count)}`).join(', ')).join('. ')
  const sum = (column: Node[]) => column.reduce((n, node) => n + node.count, 0)
  const steps = [
    `${num(o.sent)} rows sent`,
    'After checking each row',
    `After matching the ${num(o.accepted)} clean rows`,
    `Verdicts for the ${num(sum(nodes[3]))} that go on`,
  ]
  return (
    <>
      <ol className="flow-steps">
        {nodes.map((column, i) => column.length > 0 && (
          <li key={steps[i]}>
            <h2>{steps[i]}</h2>
            {column.map((n) => (
              <div key={n.key}>
                <span>{n.name}</span><b>{num(n.count)}</b>
                <i style={{ width: `${(n.count / o.sent) * 100}%`, background: n.colour }} />
              </div>
            ))}
          </li>
        ))}
      </ol>
      <svg ref={svg} id="flow" role="img" aria-label={`${num(o.sent)} rows. ${summary}.`}>
        {links.map((l, i) => <path key={i} d={l.d} fill={l.colour} opacity=".34" />)}
        {nodes.map((column, i) => column.map((n) => {
          const x = i === 0 ? n.x - 12 : n.x + 24
          const y = n.y + Math.max(n.h / 2, 12)
          const anchor = i === 0 ? 'end' : 'start'
          return (
            <g key={n.key}>
              <rect x={n.x} y={n.y} width={BAR} height={Math.max(n.h, 3)} fill={n.colour} />
              <text x={x} y={y - 2} textAnchor={anchor}>{n.name}</text>
              <text className="n" x={x} y={y + 15} textAnchor={anchor}>{num(n.count)}</text>
            </g>
          )
        }))}
      </svg>
    </>
  )
}
