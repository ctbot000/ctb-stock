import { useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { Navigate, useLocation } from 'react-router'
import { api, reason, useSession } from '../api'
import { Choice } from '../components/bits'

const WAYS = [
  ['in', 'Sign in'],
  ['up', 'New account'],
] as const

export function SignInPage() {
  const { data: session } = useSession()
  const { state } = useLocation()
  const client = useQueryClient()
  const [way, setWay] = useState<'in' | 'up'>('in')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const done = { onSuccess: () => client.resetQueries() }
  const signIn = api.useMutation('post', '/api/session', done)
  const signUp = api.useMutation('post', '/api/users', done)
  const { mutate, isPending, error } = way === 'in' ? signIn : signUp

  if (session?.user) return <Navigate to={(state as { from?: string } | null)?.from ?? '/portfolio'} replace />
  function submit(event: FormEvent) {
    event.preventDefault()
    mutate({ body: { username, password } })
  }
  return (
    <section className="sign-in">
      <title>Sign in · CTB Stock</title>
      <h1>{way === 'in' ? 'Sign in' : 'Open an account'}</h1>
      {session?.sign_up && <Choice label="Sign in or open an account" name="way" options={WAYS} value={way} onChange={setWay} />}
      <form onSubmit={submit}>
        <label className="field">
          Name
          <input autoComplete="username" required maxLength={30} value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label className="field">
          Password
          <input
            type="password"
            autoComplete={way === 'in' ? 'current-password' : 'new-password'}
            required
            minLength={way === 'in' ? undefined : 8}
            maxLength={200}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {way === 'up' && (
          <p className="note">
            At least 8 characters. No email is asked for, so a forgotten password cannot be reset. You start with virtual
            money in won and in dollars.
          </p>
        )}
        <button type="submit" className="button strong" disabled={isPending}>
          {way === 'in' ? 'Sign in' : 'Open the account'}
        </button>
        <div role="status">{error && <p className="wrong">{reason(error)}</p>}</div>
      </form>
    </section>
  )
}
