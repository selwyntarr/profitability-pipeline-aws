import { useState } from 'react'
import { gbp, num, plural, PROVENANCE, type Overview as OverviewData, type PageProps } from '../api'
import Flow from '../components/Flow'
import ProductPanel from '../components/ProductPanel'
import Status from '../components/Status'
import Verdict from '../components/Verdict'

type Props = PageProps & { overview: { data: OverviewData | null; error: string | null } }

export default function Overview({ overview: { data, error }, refresh }: Props) {
  const [open, setOpen] = useState('')
  if (!data) return <Status error={error} refresh={refresh} />
  const count = (test: (f: OverviewData['flow'][number]) => boolean) =>
    data.flow.filter(test).reduce((sum, f) => sum + f.count, 0)
  const buys = count((f) => f.end === 'BUY')
  const unmatched = count((f) => f.stage === 'not_matched_yet')

  return (
    <>
      <title>Overview · Pipeline</title>
      <div className="band">
        <h1>{buys === 1 ? '1 product' : `${num(buys)} products`} worth reselling</h1>
        {data.sent ? (
          <>
            <p className="lead">
              {plural(data.sources.length, 'source')} sent {plural(data.sent, 'row')}. This is where each one ended up.
              A row that is sent again counts once.
            </p>
            <Flow overview={data} />
            {unmatched > 0 && (
              <p className="aside">
                {plural(unmatched, 'row has', 'rows have')} no matching result yet. Any verdict they show uses a made-up shop price.
              </p>
            )}
            {data.decided_waiting > 0 && (
              <p className="aside">
                {plural(data.decided_waiting, 'row')} under Needs review {data.decided_waiting === 1 ? 'has' : 'have'} a
                saved decision that the pipeline hasn’t used yet.
              </p>
            )}
          </>
        ) : <p className="lead">No supplier has sent anything yet. Run the sources, and the rows will show up here.</p>}
      </div>
      <section>
        <h2>Best buys</h2>
        {data.best_buys.length ? (
          <table>
            <thead>
              <tr>
                <th>Product</th><th className="hide">Supplier</th><th className="r hide">Cost</th>
                <th className="r hide">Shop price</th><th className="r">Profit each</th><th>Verdict</th>
              </tr>
            </thead>
            <tbody>
              {data.best_buys.map((p) => (
                <tr key={p.product_id}>
                  <td><button className="link" onClick={() => setOpen(p.product_id)}>{p.name}</button></td>
                  <td className="hide">{p.supplier}</td>
                  <td className="r hide">{p.cost != null && gbp(p.cost)}</td>
                  <td className="r hide">{p.price != null && gbp(p.price)}</td>
                  <td className="r">{p.profit != null && gbp(p.profit)}</td>
                  <td><Verdict end={p.end} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p>No product is a Buy right now.</p>}
        <p className="soft">{PROVENANCE}</p>
      </section>
      <ProductPanel product={data.best_buys.find((p) => p.product_id === open)} onClose={() => setOpen('')} />
    </>
  )
}
