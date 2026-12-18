import { num, plural, useApi, type PageProps } from '../api'
import Status from '../components/Status'

interface Rate { name: string; correct: number; total: number }
interface Matching { part: string; products: number; rates: Rate[] }
interface Reader { name: string; error: string | null; seconds_per_page: number | null; fields: Rate[] }
interface AccuracyData {
  matching: Matching | null
  scans: Reader[] | null
  problems: { matching?: string; scans?: string }
}

const MEANINGS: Record<string, string> = {
  automatic_matches_right: 'of automatic matches were right',
  matches_found: 'of products with a match were matched automatically',
  sent_to_a_person: 'of products were sent to a person',
}
const LABELS: Record<string, string> = {
  item_number: 'Item number', name: 'Description', price: 'Unit price',
  order_size: 'Pack size', pack_price: 'Pack price', weight_kg: 'Weight', tesseract: 'Plain OCR (Tesseract)',
}

const label = (key: string) => LABELS[key] ?? key.replaceAll('_', ' ')
const share = (r: Rate) => (r.total ? `${Number(((r.correct / r.total) * 100).toFixed(1))}%` : '–')

const measuredOn = ({ part, products }: Matching) => {
  if (part === 'practice') {
    return `Measured on ${plural(products, 'practice product')}, the ones the rules were tuned on. This is not the final test.`
  }
  if (part === 'final_test') {
    return `Final test: measured on ${plural(products, 'product')} that the rules were never tuned on. When in doubt it asks a person, because a wrong match costs more than a question.`
  }
  return `Measured on ${plural(products, 'product')} from “${part}”.`
}

function Missing({ problem }: { problem?: string }) {
  return problem ? <p className="problem" role="alert">{problem}</p> : <p className="unmeasured">Not measured yet</p>
}

export default function Accuracy({ version, refresh }: PageProps) {
  const { data, error } = useApi<AccuracyData>('/api/accuracy', version)
  if (!data) return <Status error={error} refresh={refresh} />
  const { matching, scans, problems } = data
  const fields = [...new Set(scans?.flatMap((s) => s.fields.map((f) => f.name)))]
  return (
    <>
      <title>Accuracy · Pipeline</title>
      <h1>How often is it right?</h1>
      <p className="lead">Measured on products whose right answers are known.</p>
      <section>
        <h2>Matching</h2>
        {matching ? (
          <>
            <p>{measuredOn(matching)}</p>
            <div className="figs">
              {matching.rates.map((r) => (
                <p key={r.name}>
                  <b>{share(r)}</b>{MEANINGS[r.name]}
                  <small>{num(r.correct)} of {num(r.total)}</small>
                </p>
              ))}
            </div>
          </>
        ) : <Missing problem={problems.matching} />}
      </section>
      <section>
        <h2>Reading scans</h2>
        {scans ? (
          <>
            <div className="scroll" tabIndex={0} role="region" aria-label="Scan reading results">
              <table>
                <thead><tr><th>Field</th>{scans.map((s) => <th key={s.name} className="r">{label(s.name)}</th>)}</tr></thead>
                <tbody>
                  {fields.map((name) => (
                    <tr key={name}>
                      <td>{label(name)}</td>
                      {scans.map((s) => {
                        const rate = s.fields.find((f) => f.name === name)
                        return (
                          <td key={s.name} className="r">
                            {rate ? <>{share(rate)}<small>{num(rate.correct)} of {num(rate.total)}</small></> : 'Not measured'}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                  <tr>
                    <td>Seconds per page</td>
                    {scans.map((s) => <td key={s.name} className="r">{s.seconds_per_page?.toFixed(1) ?? 'Not measured'}</td>)}
                  </tr>
                </tbody>
              </table>
            </div>
            {scans.map((s) => s.error && <p key={s.name}>{label(s.name)} wasn’t measured. {s.error}</p>)}
          </>
        ) : <Missing problem={problems.scans} />}
      </section>
    </>
  )
}
