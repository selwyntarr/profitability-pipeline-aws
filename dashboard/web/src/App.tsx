import { useCallback, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, num, useApi, when, type Overview as OverviewData } from './api'
import { startingGrid } from './grid'
import Accuracy from './pages/Accuracy'
import Login from './pages/Login'
import Overview from './pages/Overview'
import Products from './pages/Products'
import Review from './pages/Review'
import Sources from './pages/Sources'

const PAGES = ['Overview', 'Products', 'Review', 'Sources', 'Accuracy']

function Layout() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [version, setVersion] = useState(0)
  const [grid, setGrid] = useState(startingGrid)
  const refresh = useCallback(() => setVersion((v) => v + 1), [])
  const overview = useApi<OverviewData>('/api/overview', version)
  const page = { version, refresh }

  const wait = overview.data?.pending ? 2_000 : 30_000
  useEffect(() => {
    const timer = setInterval(refresh, wait)
    return () => clearInterval(timer)
  }, [refresh, wait])

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])

  const toReview = overview.data?.to_review ?? 0
  useEffect(() => {
    document.querySelector('nav [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' })
  }, [pathname, toReview])

  const logout = async () => {
    await api('/api/logout', {}).catch(() => null)
    navigate('/login')
  }

  return (
    <div className={pathname === '/products' ? 'app full' : 'app'}>
      <header>
        <b>Pipeline</b>
        <nav aria-label="Pages">
          {PAGES.map((name) => (
            <NavLink key={name} to={`/${name.toLowerCase()}`}>
              {name}
              {name === 'Review' && toReview > 0 && (
                <i>{num(toReview)}<span className="sr-only"> to review</span></i>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="note">
          {overview.data?.updated_at && <span>Data from {when(overview.data.updated_at)}</span>}
          <button onClick={logout}>Log out</button>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/overview" element={<Overview {...page} />} />
          <Route path="/products" element={<Products grid={grid} setGrid={setGrid} {...page} />} />
          <Route path="/review" element={<Review {...page} />} />
          <Route path="/sources" element={<Sources {...page} />} />
          <Route path="/accuracy" element={<Accuracy {...page} />} />
          <Route path="*" element={<Navigate to="/overview" replace />} />
        </Routes>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="*" element={<Layout />} />
    </Routes>
  )
}
