import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { api, gbp, num, pct, timeShort, type Product } from '../api'
import VerdictBadge from './VerdictBadge'

function WaterfallRow({ label, value, max, color, bold }: {
  label: string; value: number; max: number; color: string; bold?: boolean
}) {
  const width = Math.max(Math.abs(value) / max * 100, 1.5)
  return (
    <div className="row" style={bold ? { fontWeight: 700 } : undefined}>
      <span className="lbl">{label}</span>
      <span><span className="bar" style={{ width: `${width}%`, background: color, display: 'block' }} /></span>
      <span className="val">{value < 0 ? '−' : ''}{Math.abs(value).toFixed(2)}</span>
    </div>
  )
}

export default function ProductDrawer({ ean, onClose }: { ean: string | null; onClose: () => void }) {
  const [p, setP] = useState<Product | null>(null)
  useEffect(() => {
    setP(null)
    if (ean) api<Product>(`/api/products/${encodeURIComponent(ean)}`).then(setP).catch(() => {})
  }, [ean])

  const price = p?.amazon_price_gbp ?? 0
  return (
    <Dialog.Root open={!!ean} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="drawer-overlay" />
        <Dialog.Content className="drawer-content" aria-describedby={undefined}>
          <Dialog.Close asChild><button className="close-btn" aria-label="Close">✕</button></Dialog.Close>
          {!p ? <p>Loading…</p> : (
            <>
              <Dialog.Title asChild><h2>{p.name}</h2></Dialog.Title>
              <div className="drawer-sub">
                {p.ean} · {p.supplier} · <span className="src">{p.source}</span>
              </div>
              <VerdictBadge verdict={p.verdict} />
              <div className="reason">{p.verdict_reason}{p.fees_source ? ` · fees: ${p.fees_source}` : ''}</div>

              {p.verdict !== 'NO_DATA' && price > 0 && (
                <div className="wf">
                  <WaterfallRow label="Amazon price" value={price} max={price} color="var(--accent)" />
                  <WaterfallRow label="Landed cost" value={-p.landed_cost_gbp} max={price} color="var(--skip)" />
                  <WaterfallRow label="Amazon fees" value={-(p.total_fees_gbp ?? 0)} max={price} color="var(--skip)" />
                  <WaterfallRow label="Allowances" value={-(p.allowances_gbp ?? 0)} max={price} color="var(--skip)" />
                  <WaterfallRow label="Profit / unit" value={p.profit_gbp ?? 0} max={price}
                                color={(p.profit_gbp ?? 0) >= 0 ? 'var(--buy)' : 'var(--skip)'} bold />
                </div>
              )}

              <div className="kfacts">
                <div className="kfact"><div className="k">Margin</div><div className="v">{pct(p.margin_pct)}</div></div>
                <div className="kfact"><div className="k">ROI</div><div className="v">{pct(p.roi_pct)}</div></div>
                <div className="kfact"><div className="k">Breakeven</div><div className="v">{gbp(p.breakeven_price_gbp)}</div></div>
                <div className="kfact"><div className="k">Capital @ MOQ {p.moq}</div><div className="v">{gbp(p.capital_required_gbp)}</div></div>
                {p.market && (<>
                  <div className="kfact"><div className="k">Sales rank</div><div className="v">{num(p.market.sales_rank)}</div></div>
                  <div className="kfact"><div className="k">Sold 30d</div><div className="v">{num(p.market.units_sold_30d)}</div></div>
                  <div className="kfact"><div className="k">90d avg price</div><div className="v">{gbp(p.market.avg_price_90d_gbp)}</div></div>
                  <div className="kfact"><div className="k">Offers</div><div className="v">{num(p.market.offer_count)}</div></div>
                </>)}
              </div>

              {(p.supplier_offers?.length ?? 0) > 1 && (
                <div className="panel" style={{ marginTop: 16 }}>
                  <div className="panel-h"><h3>Supplier comparison</h3><span className="src">cheapest landed wins</span></div>
                  <div className="tbl-wrap">
                    <table className="data">
                      <thead><tr><th>Supplier</th><th>Source</th><th className="num">Unit £</th><th className="num">Landed £</th></tr></thead>
                      <tbody>
                        {p.supplier_offers!.map((o, i) => (
                          <tr key={o.supplier} style={i === 0 ? { fontWeight: 700 } : undefined}>
                            <td>{o.supplier}{i === 0 ? ' ✓' : ''}</td>
                            <td><span className="src">{o.source}</span></td>
                            <td className="num">{gbp(o.unit_cost_gbp)}</td>
                            <td className="num">{gbp(o.landed_cost_gbp)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="drawer-sub" style={{ marginTop: 16 }}>scored {timeShort(p.scored_at)}</div>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
