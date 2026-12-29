import { useQueryClient } from '@tanstack/react-query'
import { Link, NavLink, Outlet, ScrollRestoration, useLocation, useNavigate } from 'react-router'
import { api, useSession } from './api'
import { Search } from './components/Search'

export function App() {
  const { data: session } = useSession()
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top">
        <div className="top-row">
          <Link to="/" className="brand">
            <img src="/icon.svg" alt="" width="26" height="26" />
            CTB Stock
          </Link>
          <Search />
          <nav aria-label="Main">
            <NavLink to="/" end>
              Market
            </NavLink>
            <NavLink to="/portfolio">Portfolio</NavLink>
          </nav>
          <Account />
        </div>
      </header>
      {session?.demo && <aside className="demo" aria-label="About the prices">Demo: the companies and their prices are made up.</aside>}
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="bottom">
        <p>
          Trading here is with virtual money. Forecasts are often wrong, and none of this is investment advice: see how
          they have done on each stock’s page.
        </p>
        <p>
          <a href="https://github.com/ctbot000/ctb-stock">Source and method</a> · <a href="/docs">API</a>
        </p>
      </footer>
      <ScrollRestoration />
    </>
  )
}

function Account() {
  const { data: session } = useSession()
  const client = useQueryClient()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const signOut = api.useMutation('delete', '/api/session', {
    onSuccess: async () => {
      // Nothing of the account may stay on the screen, or in memory.
      navigate('/')
      await client.resetQueries()
    },
  })
  if (!session) return <span className="account" />
  if (!session.user)
    return (
      <span className="account">
        <Link className="button" to="/sign-in" state={{ from: pathname }}>
          Sign in
        </Link>
      </span>
    )
  return (
    <span className="account">
      <span className="who" title={session.user.username}>
        {session.user.username}
      </span>
      <button type="button" className="button" onClick={() => signOut.mutate({})} disabled={signOut.isPending}>
        Sign out
      </button>
    </span>
  )
}

export function NotFound() {
  return (
    <section className="message">
      <title>Not found · CTB Stock</title>
      <h1>There is no such page</h1>
      <p>
        <Link to="/">Go to the market</Link>, or search for a stock above.
      </p>
    </section>
  )
}

export function Problem() {
  return (
    <section className="message">
      <title>Problem · CTB Stock</title>
      <h1>This page could not be shown</h1>
      <p>
        <button type="button" className="button" onClick={() => window.location.reload()}>
          Load it again
        </button>
      </p>
    </section>
  )
}
