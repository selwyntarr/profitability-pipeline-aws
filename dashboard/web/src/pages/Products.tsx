import { Fragment, memo, useDeferredValue, useMemo, useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { gbp, num, pct, plural, PROVENANCE, useApi, type PageProps, type Product, type SourceCount } from '../api'
import ProductPanel from '../components/ProductPanel'
import Status from '../components/Status'
import Verdict from '../components/Verdict'
import { COLUMNS, END_ORDER, VIEWS, visibleProducts, type Column, type GridState } from '../grid'

const ICONS = { text: 'A', tag: '◉', money: '£', percent: '%' }

interface Props extends PageProps {
  grid: GridState
  setGrid: React.Dispatch<React.SetStateAction<GridState>>
}

function SourceTag({ id, sources }: { id: string; sources: SourceCount[] }) {
  const index = sources.findIndex((s) => s.id === id)
  return <span className={`v t${index % 6}`}>{sources[index]?.label ?? id}</span>
}

function cell(p: Product, column: Column, sources: SourceCount[]) {
  if (column.key === 'end') return <Verdict end={p.end} />
  if (column.key === 'source') return <SourceTag id={p.source} sources={sources} />
  if (column.key === 'shop' && p.stage === 'not_matched_yet') return <span className="soft">Not matched yet</span>
  const value = column.value(p)
  if (typeof value !== 'number') return value
  return column.kind === 'percent' ? pct(value) : gbp(value)
}

const cellClass = (c: Column) =>
  ({ name: 'pin', shop: 'shop' })[c.key] ?? (c.kind === 'money' || c.kind === 'percent' ? 'r' : undefined)

const Row = memo(function Row({ product: p, number, columns, sources, onOpen }: {
  product: Product; number: number; columns: Column[]; sources: SourceCount[]; onOpen: (id: string) => void
}) {
  return (
    <tr data-id={p.product_id}>
      <td className="num">
        <button tabIndex={-1} aria-label={`Open ${p.name}`} onClick={() => onOpen(p.product_id)}>
          <span>{num(number)}</span><b aria-hidden="true">⤢</b>
        </button>
      </td>
      {columns.map((c) => (
        <td key={c.key} tabIndex={number === 1 && c.key === 'name' ? 0 : -1} className={cellClass(c)}
            title={c.key === 'name' || c.key === 'shop' ? String(c.value(p) ?? '') : undefined}>
          {c.key === 'name'
            ? <span onClick={() => getSelection()?.isCollapsed && onOpen(p.product_id)}>{p.name}</span>
            : cell(p, c, sources)}
        </td>
      ))}
    </tr>
  )
})

function moveTo(from: HTMLTableCellElement, key: string) {
  const row = from.parentElement as HTMLTableRowElement
  if (key === 'ArrowLeft' || key === 'ArrowRight') {
    return row.cells[from.cellIndex + (key === 'ArrowLeft' ? -1 : 1)]
  }
  const rows = [...row.parentElement!.querySelectorAll<HTMLTableRowElement>('tr[data-id]')]
  return rows[rows.indexOf(row) + (key === 'ArrowUp' ? -1 : 1)]?.cells[from.cellIndex]
}

export default function Products({ version, refresh, grid: g, setGrid }: Props) {
  const { data, error } = useApi<{ items: Product[]; sources: SourceCount[] }>('/api/products', version)
  const [open, setOpen] = useState('')
  const query = useDeferredValue(g.query)
  const set = (change: Partial<GridState>) => setGrid((old) => ({ ...old, ...change }))
  const columns = useMemo(() => COLUMNS.filter((c) => !g.hidden.includes(c.key)), [g.hidden])
  const shown = useMemo(() => visibleProducts(data?.items ?? [], g, query), [data, g, query])

  if (!data) return <Status error={error} refresh={refresh} />

  const { group } = g
  const keys: string[] = { '': [], end: END_ORDER, source: data.sources.map((s) => s.id) }[group]
  const groups = group
    ? keys.map((key) => ({ key, rows: shown.filter((p) => p[group] === key) })).filter((x) => x.rows.length)
    : [{ key: '', rows: shown }]
  const priced = shown.filter((p) => p.profit != null && p.price != null)
  const total = (key: 'profit' | 'price') => priced.reduce((sum, p) => sum + p[key]!, 0)

  const sortBy = (c: Column) => set(g.sort === c.key
    ? { direction: g.direction === 1 ? -1 : 1 }
    : { sort: c.key, direction: c.kind === 'text' || c.kind === 'tag' ? 1 : -1 })

  const onKeyDown = (e: React.KeyboardEvent) => {
    const from = e.target as HTMLElement
    if (!(from instanceof HTMLTableCellElement)) return
    if (e.key === 'Enter') {
      e.preventDefault()
      setOpen(from.parentElement!.dataset.id!)
    } else if (e.key.startsWith('Arrow')) {
      e.preventDefault()
      const to = moveTo(from, e.key)
      if (to?.hasAttribute('tabindex')) to.focus()
    }
  }

  let number = 0
  return (
    <>
      <title>Products · Pipeline</title>
      <h1 className="sr-only">Products</h1>
      <div className="views" role="group" aria-label="Views">
        {Object.entries(VIEWS).map(([name, test]) => (
          <button key={name} aria-pressed={g.view === name} onClick={() => set({ view: name })}>
            {name}<span>{num(data.items.filter(test).length)}</span>
          </button>
        ))}
      </div>
      <div className="tools">
        <Menu.Root>
          <Menu.Trigger className={g.hidden.length ? 'on' : ''}>
            {g.hidden.length ? plural(g.hidden.length, 'hidden column') : 'Hide columns'}
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content className="menu" align="start" sideOffset={4}>
              {COLUMNS.slice(1).map((c) => (
                <Menu.CheckboxItem key={c.key} checked={!g.hidden.includes(c.key)}
                  onSelect={(e) => e.preventDefault()}
                  onCheckedChange={(show) => set({
                    hidden: show ? g.hidden.filter((k) => k !== c.key) : [...g.hidden, c.key],
                  })}>
                  <span className="tick"><Menu.ItemIndicator>✓</Menu.ItemIndicator></span>{c.name}
                </Menu.CheckboxItem>
              ))}
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
        <select aria-label="Filter by supplier" className={g.source ? 'on' : ''} value={g.source}
                onChange={(e) => set({ source: e.target.value })}>
          <option value="">All suppliers</option>
          {data.sources.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
        </select>
        <select aria-label="Group rows" className={group ? 'on' : ''} value={group}
                onChange={(e) => set({ group: e.target.value as GridState['group'] })}>
          <option value="">No grouping</option>
          <option value="end">Group by verdict</option>
          <option value="source">Group by supplier</option>
        </select>
        <button className={g.tall ? 'on' : ''} aria-pressed={g.tall} onClick={() => set({ tall: !g.tall })}>Tall rows</button>
        <input type="search" placeholder="Find a product" aria-label="Find a product" value={g.query}
               onChange={(e) => set({ query: e.target.value })} />
      </div>
      <div className="grid">
        {shown.length ? (
          <table className={g.tall ? 'sheet tall' : 'sheet'} role="grid" aria-readonly="true" aria-label="Products" onKeyDown={onKeyDown}>
            <thead>
              <tr>
                <th className="num"><span className="sr-only">Row</span></th>
                {columns.map((c) => (
                  <th key={c.key} className={c.key === 'name' ? 'pin' : ''}
                      aria-sort={g.sort !== c.key ? 'none' : g.direction === 1 ? 'ascending' : 'descending'}>
                    <button onClick={() => sortBy(c)}>
                      <em aria-hidden="true">{ICONS[c.kind]}</em>{c.name}
                      <u aria-hidden="true">{g.sort === c.key && (g.direction === 1 ? '↑' : '↓')}</u>
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {groups.map(({ key, rows }) => (
                <Fragment key={key}>
                  {group && (
                    <tr className="grp">
                      <td colSpan={columns.length + 1}>
                        <div>
                          {group === 'end' ? <Verdict end={rows[0].end} /> : <SourceTag id={key} sources={data.sources} />}
                          {num(rows.length)}
                        </div>
                      </td>
                    </tr>
                  )}
                  {rows.map((p) => (
                    <Row key={p.product_id} product={p} number={++number} columns={columns}
                         sources={data.sources} onOpen={setOpen} />
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="empty">
            {data.items.length ? 'No products match. Clear the search or pick another view.'
              : 'No products have arrived yet. Run the sources, and they will show up here.'}
          </p>
        )}
      </div>
      <div className="foot">
        <span role="status">
          <span><b>{num(shown.length)}</b> {shown.length === 1 ? 'product' : 'products'}</span>
          {priced.length > 0 && (
            <>
              <span>Average profit <b>{gbp(total('profit') / priced.length)}</b></span>
              <span>Total profit ÷ total shop price <b>{pct(total('profit') / total('price'))}</b></span>
            </>
          )}
        </span>
        <span className="keys">Arrow keys move, Enter opens</span>
        <span className="touch">Tap a name to open it</span>
        <small>{PROVENANCE}</small>
      </div>
      <ProductPanel product={data.items.find((p) => p.product_id === open)} onClose={() => setOpen('')} />
    </>
  )
}
