import { useRef } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { gbp, pct, type Product } from '../api'
import Verdict from './Verdict'

const NO_VERDICT: Record<string, string> = {
  NO_DATA: 'There is no shop price for this product, so there is nothing to compare the cost with.',
  WAITING: 'The pipeline isn’t sure about this product. It gets a verdict after someone has reviewed it.',
  NO_MATCH: 'The shop doesn’t sell this product, so there is no price to compare the cost with.',
  NO_RESULT: 'The pipeline has received this product but hasn’t given it a result yet.',
}

const explain = (reason: string) =>
  reason.replaceAll(' < ', ' is below ').replaceAll('; ', ', ').replace('est sales', 'estimated monthly sales')

function Steps({ product: p, price }: { product: Product; price: number }) {
  const steps: [string, number | null][] = [
    ['Shop price', price],
    ['Product cost', p.cost],
    ['Shipping', p.shipping],
    ['Tax and duty', p.tax],
    ['Selling fees', p.fees],
    ['Returns, storage', p.allowances],
    ['Profit each', p.profit],
  ]
  return (
    <div className="steps">
      {steps.map(([label, value], i) => value != null && (
        <div key={label} className={i === 6 ? 'p' : ''}>
          <span>{label}</span>
          <span><i style={{ width: `${Math.min(100, Math.max(1, (Math.abs(value) / price) * 100))}%` }} /></span>
          <span className="r">{gbp(i > 0 && i < 6 ? -value : value)}</span>
        </div>
      ))}
    </div>
  )
}

export default function ProductPanel({ product: p, onClose }: { product?: Product; onClose: () => void }) {
  const opener = useRef<HTMLElement | null>(null)
  return (
    <Dialog.Root open={!!p} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="shade" />
        <Dialog.Content
          className="panel"
          aria-describedby={undefined}
          onOpenAutoFocus={() => { opener.current = document.activeElement as HTMLElement }}
          onCloseAutoFocus={(e) => { e.preventDefault(); opener.current?.focus() }}
        >
          <Dialog.Close className="btn">Close</Dialog.Close>
          {p && (
            <>
              <Dialog.Title asChild><h2>{p.name}</h2></Dialog.Title>
              <p>Item {p.item_number}</p>
              <Verdict end={p.end} />
              {p.stage === 'matched' && p.shop_product && <p>Matched to <strong>{p.shop_product.name}</strong></p>}
              {p.stage === 'not_matched_yet' && <p>Not matched to a shop product yet.</p>}
              {p.match_reason && <p>{p.match_reason}</p>}
              {NO_VERDICT[p.end] && <p>{NO_VERDICT[p.end]}</p>}
              {p.price != null && <Steps product={p} price={p.price} />}
              {p.margin != null && (
                <p>
                  {pct(p.margin)} of the sale price is profit.
                  {p.reason && ` Why ${p.end === 'BUY' ? 'it’s a Buy' : 'it isn’t a Buy'}: ${explain(p.reason)}.`}
                </p>
              )}
              {p.offers.length > 1 && (
                <>
                  <h2>Who sells it</h2>
                  <table>
                    <thead><tr><th>Supplier</th><th className="r">Cost</th><th className="r">With shipping and tax</th></tr></thead>
                    <tbody>
                      {p.offers.map((o) => (
                        <tr key={o.supplier}>
                          <td>{o.supplier}</td>
                          <td className="r">{gbp(o.unit_cost_gbp)}</td>
                          <td className="r">{gbp(o.landed_cost_gbp)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
              <h2>Where this came from</h2>
              <dl>
                <dt>Supplier</dt><dd>{p.supplier}</dd>
                {p.original_file && <><dt>File</dt><dd>{p.original_file}{p.original_row ? `, row ${p.original_row}` : ''}</dd></>}
                <dt>Product name</dt><dd>Real</dd>
                {p.price != null && <><dt>Shop price</dt><dd>{p.price_is_real ? 'Real' : 'Made up for the demo'}</dd></>}
                <dt>Cost, shipping, tax and fees</dt><dd>Made up for the demo</dd>
              </dl>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
