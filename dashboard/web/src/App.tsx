import { useCallback, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import * as Switch from '@radix-ui/react-switch'
import { api, timeShort } from './api'
import Login from './pages/Login'
import Overview from './pages/Overview'
import Products from './pages/Products'
import Pipeline from './pages/Pipeline'

interface Summary {
  total_scored: number
  verdicts: Record<string, number>
  by_source: Record<string, number>
  pct_profitable: number
  best_margin: number
  capital_top10_gbp: number
  top_opportunities: import('./api').Product[]
  last_scored_at: string | null
  last_ingested_at: string | null
}

export type { Summary }

function Layout({ summary }: { summary: Summary | null }) {
  const navigate = useNavigate()
  const [dark, setDark] = useState(
    () => window.matchMedia('(prefers-color-scheme: dark)').matches,
  )
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  }, [dark])

  const logout = async () => {
    await api('/api/logout', { method: 'POST' })
    navigate('/login')
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          Profitability Pipeline
          <small>China suppliers → UK Amazon</small>
        </div>
        <nav className="nav">
          <NavLink to="/overview">Overview</NavLink>
          <NavLink to="/products">Products</NavLink>
          <NavLink to="/pipeline">Pipeline</NavLink>
        </nav>
        <div className="foot">
          <label className="filterlabel" style={{ justifyContent: 'space-between' }}>
            Dark mode
            <Switch.Root className="switch-root" checked={dark} onCheckedChange={setDark}>
              <Switch.Thumb className="switch-thumb" />
            </Switch.Root>
          </label>
          <button className="btn" onClick={logout}>Log out</button>
        </div>
      </aside>
      <div className="main">
        <div className="topbar">
          <h1>Dashboard</h1>
          <span className="freshness">
            last updated {timeShort(summary?.last_scored_at ?? summary?.last_ingested_at)}
          </span>
        </div>
        <div className="content">
          <Routes>
            <Route path="/overview" element={<Overview summary={summary} />} />
            <Route path="/products" element={<Products />} />
            <Route path="/pipeline" element={<Pipeline />} />
            <Route path="*" element={<Navigate to="/overview" replace />} />
          </Routes>
        </div>
      </div>
    </div>
  )
}

export default function App() {
  const [summary, setSummary] = useState<Summary | null>(null)
  const refresh = useCallback(() => {
    api<Summary>('/api/summary').then(setSummary).catch(() => {})
  }, [])
  useEffect(() => {
    refresh()
    const t = setInterval(refresh, 30_000)
    return () => clearInterval(t)
  }, [refresh])

  return (
    <Routes>
      <Route path="/login" element={<Login onLogin={refresh} />} />
      <Route path="*" element={<Layout summary={summary} />} />
    </Routes>
  )
}
