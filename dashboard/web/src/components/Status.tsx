export default function Status({ error, refresh }: { error: string | null; refresh: () => void }) {
  if (!error) return <p className="status" role="status">Loading…</p>
  return (
    <section className="status" role="alert">
      <h1>The pipeline can’t be reached</h1>
      <p className="lead">{error} No numbers are shown, because they could be out of date.</p>
      <button className="btn main" onClick={refresh}>Try again</button>
    </section>
  )
}
