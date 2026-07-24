import { useEffect, useState } from 'react'
import * as Progress from '@radix-ui/react-progress'
import { api, num, timeShort } from '../api'

interface SourceStats { files: number; rows_in: number; accepted: number; rejected: number; last_run: string | null }
interface PipelineData {
  sources: Record<string, SourceStats>
  dlq: Record<string, number | null>
  recent_runs: { run_id: string; source: string; key: string; rows_in: number; accepted: number; rejected: number; finished_at: string }[]
}

export default function Pipeline() {
  const [data, setData] = useState<PipelineData | null>(null)
  useEffect(() => {
    const load = () => api<PipelineData>('/api/pipeline').then(setData).catch(() => {})
    load()
    const t = setInterval(load, 15_000)
    return () => clearInterval(t)
  }, [])
  if (!data) return <p>Loading…</p>

  return (
    <>
      <div className="cards">
        {Object.entries(data.sources).map(([source, s]) => {
          const okPct = s.rows_in ? (s.accepted / s.rows_in) * 100 : 100
          return (
            <div className="stat" key={source}>
              <div className="k">{source} source</div>
              <div className="v">{num(s.accepted)}</div>
              <div className="d">{s.files} files · {num(s.rejected)} rejected</div>
              <Progress.Root className="progress-root" value={okPct} style={{ marginTop: 8 }}>
                <Progress.Indicator className="progress-fill" style={{ transform: `translateX(-${100 - okPct}%)` }} />
              </Progress.Root>
              <div className="d" style={{ marginTop: 6 }}>last run {timeShort(s.last_run)}</div>
            </div>
          )
        })}
        <div className="stat">
          <div className="k">Dead letters</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8 }}>
            {Object.entries(data.dlq).map(([queue, depth]) => (
              <span key={queue} className={`dlq-chip ${depth ? 'hot' : ''}`}>
                {queue}: {depth ?? 'n/a'}
              </span>
            ))}
          </div>
          <div className="d" style={{ marginTop: 8 }}>make redrive replays failures</div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-h"><h3>Recent ingest runs</h3></div>
        <div className="tbl-wrap">
          <table className="data">
            <thead>
              <tr><th>Finished</th><th>Source</th><th>Object key</th><th className="num">Rows</th><th className="num">Accepted</th><th className="num">Rejected</th></tr>
            </thead>
            <tbody>
              {data.recent_runs.map((r) => (
                <tr key={r.run_id} style={{ cursor: 'default' }}>
                  <td className="num" style={{ textAlign: 'left' }}>{timeShort(r.finished_at)}</td>
                  <td><span className="src">{r.source}</span></td>
                  <td className="name" title={r.key}>{r.key}</td>
                  <td className="num">{num(r.rows_in)}</td>
                  <td className="num pos">{num(r.accepted)}</td>
                  <td className={`num ${r.rejected ? 'neg' : ''}`}>{num(r.rejected)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
