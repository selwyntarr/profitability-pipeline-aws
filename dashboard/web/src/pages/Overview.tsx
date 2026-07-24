import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip as ChartTooltip } from 'recharts'
import type { Summary } from '../App'
import { gbp, num, pct } from '../api'
import VerdictBadge from '../components/VerdictBadge'

const VERDICT_COLORS: Record<string, string> = {
  BUY: 'var(--buy)', WATCH: 'var(--watch)', SKIP: 'var(--skip)', NO_DATA: 'var(--nodata)',
}

export default function Overview({ summary }: { summary: Summary | null }) {
  if (!summary) return <p>Loading…</p>
  const donut = Object.entries(summary.verdicts).map(([name, value]) => ({ name, value }))
  return (
    <>
      <div className="cards">
        <div className="stat">
          <div className="k">Products scored</div>
          <div className="v">{num(summary.total_scored)}</div>
          <div className="d">{Object.entries(summary.by_source).map(([s, n]) => `${s} ${n}`).join(' · ')}</div>
        </div>
        <div className="stat">
          <div className="k">Profitable</div>
          <div className="v">{pct(summary.pct_profitable)}</div>
          <div className="d pos">{(summary.verdicts.BUY ?? 0) + (summary.verdicts.WATCH ?? 0)} BUY + WATCH</div>
        </div>
        <div className="stat">
          <div className="k">Best margin</div>
          <div className="v">{pct(summary.best_margin)}</div>
          <div className="d">{summary.top_opportunities[0]?.name?.slice(0, 26) ?? '—'}</div>
        </div>
        <div className="stat">
          <div className="k">Capital · top 10 buys</div>
          <div className="v">{gbp(summary.capital_top10_gbp)}</div>
          <div className="d">at MOQ</div>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(240px, 320px) 1fr', gap: 20 }}>
        <div className="panel">
          <div className="panel-h"><h3>Verdicts</h3></div>
          <div className="panel-b" style={{ height: 240 }}>
            <ResponsiveContainer>
              <PieChart>
                <Pie data={donut} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2} stroke="none">
                  {donut.map((d) => <Cell key={d.name} fill={VERDICT_COLORS[d.name] ?? 'var(--nodata)'} />)}
                </Pie>
                <ChartTooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 8, fontSize: 12.5 }} />
              </PieChart>
            </ResponsiveContainer>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center', marginTop: -8 }}>
              {donut.map((d) => <span key={d.name} className={`badge ${d.name}`}>{d.name} {d.value}</span>)}
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-h"><h3>Top opportunities</h3><span className="src">by est. monthly profit</span></div>
          <div className="tbl-wrap">
            <table className="data">
              <thead>
                <tr><th>Product</th><th className="num">Margin</th><th className="num">ROI</th><th className="num">Est £/mo</th><th>Verdict</th></tr>
              </thead>
              <tbody>
                {summary.top_opportunities.map((p) => (
                  <tr key={p.ean}>
                    <td className="name">{p.name}</td>
                    <td className="num">{pct(p.margin_pct)}</td>
                    <td className="num">{pct(p.roi_pct)}</td>
                    <td className="num">{gbp(p.est_monthly_profit_gbp)}</td>
                    <td><VerdictBadge verdict={p.verdict} reason={p.verdict_reason} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </>
  )
}
