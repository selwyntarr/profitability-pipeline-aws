import { useEffect, useRef, useState } from 'react'
import {
  api, ApiError, gbp, inCurrency, plural, useApi, when,
  type Decision, type DecisionKind, type Marks, type PageProps, type ReviewItem,
} from '../api'
import Status from '../components/Status'

interface ReviewData { items: ReviewItem[]; decided: ReviewItem[]; matching_started: boolean }

type Save = (decision: DecisionKind, price_gbp?: number) => void

const describe = ({ decision, price_gbp }: Pick<Decision, 'decision' | 'price_gbp'>) =>
  ({ same: 'Same', different: 'Different', not_sure: 'Not sure', price: `Price set to ${gbp(price_gbp ?? 0)}` })[decision]

function Marked({ pieces, text }: { pieces?: Marks; text: string }) {
  if (!pieces) return text
  return pieces.map(([piece, differs], i) => differs ? <mark key={i}>{piece}</mark> : piece)
}

function MatchCase({ item, busy, save }: { item: ReviewItem; busy: boolean; save: Save }) {
  const shop = item.shop_product
  return (
    <>
      <div className="pair">
        <div>
          <span>From the supplier</span>
          <h3><Marked pieces={item.name_marks} text={item.name} /></h3>
          <dl>
            <dt>Item number</dt><dd>{item.item_number}</dd>
            {item.cost != null && <><dt>Cost, made up</dt><dd>{gbp(item.cost)}</dd></>}
            <dt>Supplier</dt><dd>{item.supplier}</dd>
          </dl>
        </div>
        <div>
          <span>In the shop</span>
          {shop ? (
            <>
              <h3><Marked pieces={item.shop_marks} text={shop.name} /></h3>
              <dl>
                <dt>Shop number</dt><dd>{shop.id}</dd>
                <dt>Price</dt><dd>{shop.price_gbp != null ? gbp(shop.price_gbp) : 'Not listed'}</dd>
              </dl>
            </>
          ) : <p>The pipeline didn’t say which shop product this could be.</p>}
        </div>
      </div>
      {item.match_reason && <p className="why">{item.match_reason}</p>}
      <div className="actions">
        <button className="btn main" disabled={busy || !shop} onClick={() => save('same')}>Same</button>
        <button className="btn main" disabled={busy || !shop} onClick={() => save('different')}>Different</button>
        <button className="btn" disabled={busy} onClick={() => save('not_sure')}>Not sure</button>
      </div>
    </>
  )
}

function PriceCase({ item, busy, save }: { item: ReviewItem; busy: boolean; save: Save }) {
  const [price, setPrice] = useState(item.cost?.toFixed(2) ?? '')
  const [invalid, setInvalid] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const text = price.trim()
    const valid = /^\d+(\.\d{1,2})?$/.test(text) && Number(text) > 0
    setInvalid(!valid)
    if (valid) save('price', Number(text))
    else input.current?.focus()
  }
  return (
    <>
      {item.has_scan ? (
        <iframe className="scan" title={`Scan of ${item.original_file}`}
                src={`/api/scan?product_id=${encodeURIComponent(item.product_id)}#toolbar=0&view=FitH`} />
      ) : <p className="scan none">The scanned page isn’t available on this computer.</p>}
      <div className="read">
        <h3>{item.name}</h3>
        <dl>
          <dt>Item number</dt><dd>{item.item_number}</dd>
          {item.original_file && <><dt>Where to look</dt><dd>{item.original_file}{item.original_row ? `, row ${item.original_row}` : ''}</dd></>}
          {item.cost != null && (
            <>
              <dt>Price we read</dt>
              <dd>
                {gbp(item.cost)}
                {item.cost_original != null && item.currency && item.currency !== 'GBP'
                  && ` (${inCurrency(item.cost_original, item.currency)} on the page)`}
              </dd>
            </>
          )}
        </dl>
      </div>
      <p className="why">
        {item.answer?.outdated ? 'The supplier’s price has changed since it was last corrected. Check it again.'
          : 'The scan was hard to read, or the price failed a check. Compare it with the page.'}
      </p>
      <form className="fix" onSubmit={submit} noValidate>
        <label>Unit price (£)
          <input ref={input} inputMode="decimal" value={price} aria-invalid={invalid}
                 aria-describedby={invalid ? 'price-problem' : undefined}
                 onChange={(e) => setPrice(e.target.value)} />
        </label>
        <button className="btn main" type="submit" disabled={busy}>Save price</button>
        <button className="btn" type="button" disabled={busy} onClick={() => save('not_sure')}>Not sure</button>
        {invalid && <p className="problem" id="price-problem" role="alert">Enter a price above zero, such as 4.90.</p>}
      </form>
    </>
  )
}

export default function Review({ version, refresh }: PageProps) {
  const { data, error } = useApi<ReviewData>('/api/review', version)
  const [selected, setSelected] = useState('')
  const [last, setLast] = useState<{ id: string; name: string; result: string; undo: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const moved = useRef(false)

  useEffect(() => {
    setBusy(false)
    if (moved.current) {
      document.querySelector('.queue [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      heading.current?.focus()
    }
    moved.current = false
  }, [data, error])

  if (!data) return <Status error={error} refresh={refresh} />

  const { items, decided } = data
  const index = Math.max(0, items.findIndex((p) => p.product_id === selected))
  const item = items[index] as ReviewItem | undefined

  const send = async (path: string, body: object, done: () => void) => {
    setBusy(true)
    setProblem('')
    try {
      await api(path, body)
      done()
      moved.current = true
      refresh()
    } catch (e) {
      setProblem(`${(e as Error).message} Your last choice may not be saved.`)
      setBusy(false)
      if (e instanceof ApiError && e.status === 409) refresh()
    }
  }
  const save: Save = (decision, price_gbp) => item && send(
    '/api/decisions', { product_id: item.product_id, about: item.about, decision, price_gbp }, () => {
      setLast({ id: item.product_id, name: item.name, result: describe({ decision, price_gbp: price_gbp ?? null }), undo: true })
      setSelected(items[(index + 1) % items.length].product_id)
    })
  const undo = (id: string, name: string) => send(
    '/api/decisions/undo', { product_id: id }, () => {
      setLast({ id, name, result: 'Undone', undo: false })
      setSelected(items.some((p) => p.product_id === id) ? id : item?.product_id ?? id)
    })

  return (
    <>
      <title>Review · Pipeline</title>
      <h1 ref={item ? undefined : heading} tabIndex={-1}>{items.length ? `${items.length} to review` : 'Nothing to review'}</h1>
      <p className="lead">
        {items.length ? 'The pipeline wasn’t sure about these. None of them can be a Buy until someone decides.'
          : data.matching_started ? 'The pipeline is sure about everything else, or you’ve already decided.'
            : 'No product has a matching result yet. Uncertain matches and hard-to-read prices will show up here.'}
      </p>
      {last && (
        <div className="undo" role="status">
          {last.name}: {last.result}
          {last.undo && <button disabled={busy} onClick={() => undo(last.id, last.name)}>Undo</button>}
        </div>
      )}
      {problem && <p className="problem" role="alert">{problem}</p>}
      {item && (
        <div className="desk">
          <div className="queue" role="group" aria-label="Waiting for review">
            {items.map((p) => (
              <button key={p.product_id} aria-current={p === item || undefined} onClick={() => setSelected(p.product_id)}>
                {p.name}
                <small>
                  {p.question === 'price' ? 'Check a price' : 'Check a match'}
                  {p.answer && ` · ${describe(p.answer)}${p.answer.outdated ? ', but it has changed since' : ''}`}
                </small>
              </button>
            ))}
          </div>
          <section>
            <h2 ref={heading} tabIndex={-1}>{item.question === 'price' ? 'What is the unit price?' : 'Is this the same product?'}</h2>
            {item.question === 'price'
              ? <PriceCase key={item.product_id} item={item} busy={busy} save={save} />
              : <MatchCase item={item} busy={busy} save={save} />}
          </section>
        </div>
      )}
      {decided.length > 0 && (
        <section className="decided">
          <h2>{plural(decided.length, 'saved decision')}</h2>
          <p>The pipeline uses each decision within seconds. Undo takes back the newest one for that product.</p>
          <table>
            <thead><tr><th>Product</th><th>Decision</th><th className="hide">When</th><th><span className="sr-only">Undo</span></th></tr></thead>
            <tbody>
              {decided.map((p) => (
                <tr key={p.product_id}>
                  <td>{p.name}</td>
                  <td>{describe(p.decision!)}</td>
                  <td className="hide">{when(p.decision!.decided_at)}</td>
                  <td><button className="link" disabled={busy} aria-label={`Undo ${p.name}`} onClick={() => undo(p.product_id, p.name)}>Undo</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  )
}
