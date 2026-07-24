import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import * as Select from '@radix-ui/react-select'
import * as Slider from '@radix-ui/react-slider'
import * as Switch from '@radix-ui/react-switch'
import * as ToggleGroup from '@radix-ui/react-toggle-group'
import { api, gbp, num, pct, type Product } from '../api'
import VerdictBadge from '../components/VerdictBadge'
import ProductDrawer from '../components/ProductDrawer'

interface Page { total: number; page: number; page_size: number; items: Product[] }

const COLUMNS: [string, string][] = [
  ['name', 'Product'], ['source', 'Source'], ['unit_cost_gbp', 'Cost £'],
  ['amazon_price_gbp', 'Price £'], ['margin_pct', 'Margin'], ['roi_pct', 'ROI'],
  ['est_monthly_sales', 'Est/mo'], ['est_monthly_profit_gbp', 'Profit £/mo'], ['verdict', 'Verdict'],
]

export default function Products() {
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<Page | null>(null)
  const [selected, setSelected] = useState<string | null>(null)

  const q = params.get('q') ?? ''
  const verdicts = params.getAll('verdict')
  const source = params.get('source') ?? 'all'
  const marginMin = Number(params.get('margin_min') ?? '')
  const includeRestricted = params.get('include_restricted') !== 'false'
  const sort = params.get('sort') ?? 'margin_pct'
  const order = params.get('order') ?? 'desc'
  const page = Number(params.get('page') ?? '1')

  const set = (updates: Record<string, string | string[] | null>) => {
    const next = new URLSearchParams(params)
    if (!('page' in updates)) next.set('page', '1')
    for (const [k, v] of Object.entries(updates)) {
      next.delete(k)
      if (v == null || v === '' || (Array.isArray(v) && !v.length)) continue
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x))
      else next.set(k, v)
    }
    setParams(next, { replace: true })
  }

  const query = useMemo(() => {
    const qs = new URLSearchParams()
    if (q) qs.set('q', q)
    verdicts.forEach((v) => qs.append('verdict', v))
    if (source !== 'all') qs.append('source', source)
    if (!Number.isNaN(marginMin) && params.get('margin_min')) qs.set('margin_min', String(marginMin / 100))
    if (!includeRestricted) qs.set('include_restricted', 'false')
    qs.set('sort', sort); qs.set('order', order)
    qs.set('page', String(page)); qs.set('page_size', '50')
    return qs.toString()
  }, [params])

  useEffect(() => {
    const t = setTimeout(() => api<Page>(`/api/products?${query}`).then(setData).catch(() => {}), 150)
    return () => clearTimeout(t)
  }, [query])

  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const sliderVal = Number.isNaN(marginMin) ? 0 : marginMin

  return (
    <div className="panel" style={{ marginTop: 0 }}>
      <div className="filterbar">
        <input className="input" style={{ minWidth: 210 }} placeholder="⌕  Search name / EAN / supplier"
               value={q} onChange={(e) => set({ q: e.target.value })} />
        <ToggleGroup.Root type="multiple" className="tgl" value={verdicts}
                          onValueChange={(v) => set({ verdict: v })}>
          {['BUY', 'WATCH', 'SKIP', 'NO_DATA'].map((v) => (
            <ToggleGroup.Item key={v} value={v}>{v}</ToggleGroup.Item>
          ))}
        </ToggleGroup.Root>
        <Select.Root value={source} onValueChange={(v) => set({ source: v === 'all' ? null : v })}>
          <Select.Trigger className="select-trigger">
            <Select.Value />
            <span style={{ fontSize: 10, color: 'var(--ink-faint)' }}>▼</span>
          </Select.Trigger>
          <Select.Portal>
            <Select.Content className="select-content" position="popper" sideOffset={4}>
              <Select.Viewport>
                {[['all', 'All sources'], ['api', 'API'], ['email', 'Email'], ['scrape', 'Scrape']].map(([v, label]) => (
                  <Select.Item key={v} value={v} className="select-item">
                    <Select.ItemText>{label}</Select.ItemText>
                  </Select.Item>
                ))}
              </Select.Viewport>
            </Select.Content>
          </Select.Portal>
        </Select.Root>
        <label className="filterlabel">
          min margin
          <Slider.Root className="slider-root" min={0} max={50} step={5} value={[sliderVal]}
                       onValueChange={([v]) => set({ margin_min: v ? String(v) : null })}>
            <Slider.Track className="slider-track"><Slider.Range className="slider-range" /></Slider.Track>
            <Slider.Thumb className="slider-thumb" aria-label="Minimum margin" />
          </Slider.Root>
          {sliderVal}%
        </label>
        <label className="filterlabel">
          restricted
          <Switch.Root className="switch-root" checked={includeRestricted}
                       onCheckedChange={(v) => set({ include_restricted: v ? null : 'false' })}>
            <Switch.Thumb className="switch-thumb" />
          </Switch.Root>
        </label>
      </div>

      <div className="tbl-wrap">
        <table className="data">
          <thead>
            <tr>
              {COLUMNS.map(([key, label]) => (
                <th key={key} className={sort === key ? 'sorted' : ''}
                    onClick={() => set({ sort: key, order: sort === key && order === 'desc' ? 'asc' : 'desc', page: String(page) })}>
                  {label}{sort === key ? (order === 'desc' ? ' ▾' : ' ▴') : ''}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data?.items.map((p) => (
              <tr key={p.ean} onClick={() => setSelected(p.ean)}>
                <td className="name" title={p.name}>{p.name}</td>
                <td><span className="src">{p.source}</span></td>
                <td className="num">{gbp(p.unit_cost_gbp)}</td>
                <td className="num">{gbp(p.amazon_price_gbp)}</td>
                <td className={`num ${(p.margin_pct ?? 0) < 0 ? 'neg' : ''}`}>{pct(p.margin_pct)}</td>
                <td className="num">{pct(p.roi_pct)}</td>
                <td className="num">{num(p.est_monthly_sales)}</td>
                <td className="num">{gbp(p.est_monthly_profit_gbp)}</td>
                <td><VerdictBadge verdict={p.verdict} reason={p.verdict_reason} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="pager">
        <span>{num(data?.total ?? 0)} products</span>
        <button className="btn" disabled={page <= 1} onClick={() => set({ page: String(page - 1) })}>‹ Prev</button>
        <span>page {page} / {totalPages}</span>
        <button className="btn" disabled={page >= totalPages} onClick={() => set({ page: String(page + 1) })}>Next ›</button>
      </div>

      <ProductDrawer ean={selected} onClose={() => setSelected(null)} />
    </div>
  )
}
