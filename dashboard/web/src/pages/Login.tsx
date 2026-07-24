import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'

export default function Login({ onLogin }: { onLogin: () => void }) {
  const [username, setUsername] = useState('demo')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const navigate = useNavigate()

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })
      onLogin()
      navigate('/overview')
    } catch {
      setError('Invalid username or password.')
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <h1>Profitability Pipeline</h1>
        <p>Demo login — credentials are in your .env (default demo / demo123).</p>
        <form onSubmit={submit}>
          <input className="input" placeholder="Username" value={username}
                 onChange={(e) => setUsername(e.target.value)} autoFocus />
          <input className="input" placeholder="Password" type="password" value={password}
                 onChange={(e) => setPassword(e.target.value)} />
          {error && <div className="err">{error}</div>}
          <button className="btn primary" type="submit">Sign in</button>
        </form>
      </div>
    </div>
  )
}
