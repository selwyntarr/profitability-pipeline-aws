import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ApiError } from '../api'

export default function Login() {
  const [username, setUsername] = useState('demo')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const navigate = useNavigate()

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api('/api/login', { username, password })
      navigate('/overview')
    } catch (e) {
      const { status, message } = e as ApiError
      setError(status === 401 ? 'The username or password is wrong.' : `${message} Try again in a moment.`)
    }
  }

  return (
    <main className="login">
      <title>Sign in · Pipeline</title>
      <form onSubmit={submit}>
        <h1>Pipeline</h1>
        <p>Sign in with the demo login from your .env file.</p>
        <label>Username
          <input value={username} autoComplete="username" required
                 onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>Password
          <input type="password" value={password} autoComplete="current-password" required autoFocus
                 onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="problem" role="alert">{error}</p>}
        <button className="btn main" type="submit">Sign in</button>
      </form>
    </main>
  )
}
