import { Fragment, useState } from 'react'
import { num, plural, useApi, when, type PageProps, type SourceCount } from '../api'
import Status from '../components/Status'

interface Source extends SourceCount {
  suppliers: string[]
  files: string[]
  last_received: string | null
}

interface Detail {
  sample: { file: string; lines: string[] } | null
  rejects: { name: string; row: string | number | null; reason: string }[]
  rejected: number
  unexplained: number
}

const files = (names: string[]) =>
  names.length > 2 ? `${names[0]} and ${num(names.length - 1)} more` : names.join(', ') || 'No file name'

function SourceDetail({ id, version, refresh }: PageProps & { id: string }) {
  const { data, error } = useApi<Detail>(`/api/sources/${encodeURIComponent(id)}`, version)
  if (!data) return <div className="detail"><Status error={error} refresh={refresh} /></div>
  return (
    <div className="detail">
      {data.sample ? (
        <>
          <h2>First lines of the newest file</h2>
          <pre tabIndex={0} aria-label={`First lines of ${data.sample.file}`}>{data.sample.lines.join('\n')}</pre>
          <p className="soft">{data.sample.file}</p>
        </>
      ) : <p>The newest file is empty or no longer stored.</p>}
      {data.rejects.length > 0 && (
        <table>
          <thead><tr><th>Rejected row</th><th>Why</th></tr></thead>
          <tbody>
            {data.rejects.map((r, i) => (
              <tr key={i}><td>{r.name}{r.row && <small>Row {r.row}</small>}</td><td>{r.reason}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {data.rejected === 0 && <p>No rows were rejected.</p>}
      {data.rejects.length < data.rejected - data.unexplained && (
        <p>Showing the first {num(data.rejects.length)} of {num(data.rejected)} rejected rows.</p>
      )}
      {data.unexplained > 0 && (
        <p>The reasons for {plural(data.unexplained, 'rejected row')} are no longer stored.</p>
      )}
    </div>
  )
}

export default function Sources({ version, refresh }: PageProps) {
  const { data, error } = useApi<{ sources: Source[]; failed_messages: number }>('/api/sources', version)
  const [open, setOpen] = useState('')
  if (!data) return <Status error={error} refresh={refresh} />
  return (
    <>
      <title>Sources · Pipeline</title>
      <h1>{data.sources.length ? 'What each supplier sent' : 'Nothing received yet'}</h1>
      <p className="lead">
        {data.sources.length
          ? 'Open one to see its file and which rows were turned away. A row that is sent again counts once.'
          : 'Run the sources, and what each supplier sent will show up here.'}
      </p>
      {data.failed_messages > 0 && (
        <p className="problem">
          {plural(data.failed_messages, 'batch', 'batches')} of rows failed and can be sent through again with <code>make redrive</code>.
        </p>
      )}
      <section>
        {data.sources.map((s) => {
          const total = s.accepted + s.rejected
          const expanded = s.id === open
          return (
            <Fragment key={s.id}>
              <button className="src" aria-expanded={expanded} onClick={() => setOpen(expanded ? '' : s.id)}>
                <strong>{s.label}<small>{s.suppliers.length > 2 ? plural(s.suppliers.length, 'supplier') : s.suppliers.join(', ')}</small></strong>
                <span>{files(s.files)}{s.last_received && <small>Received {when(s.last_received)}</small>}</span>
                <span>
                  <span className="bar">
                    <i style={{ width: `${(s.accepted / total) * 100}%` }} /><i style={{ width: `${(s.rejected / total) * 100}%` }} />
                  </span>
                  <small>{num(s.accepted)} accepted, {num(s.rejected)} rejected</small>
                </span>
                <span className="open" aria-hidden="true">{expanded ? '−' : '+'}</span>
              </button>
              {expanded && <SourceDetail id={s.id} version={version} refresh={refresh} />}
            </Fragment>
          )
        })}
      </section>
    </>
  )
}
