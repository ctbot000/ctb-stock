import '@fontsource-variable/atkinson-hyperlegible-next/wght.css'
import './styles.css'
import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { App, NotFound, Problem } from './App'
import { queryClient } from './api'
import { MarketPage } from './pages/MarketPage'
import { SignInPage } from './pages/SignInPage'

const router = createBrowserRouter([
  {
    element: <App />,
    children: [
      {
        errorElement: <Problem />,
        children: [
          { index: true, element: <MarketPage /> },
          { path: 'sign-in', element: <SignInPage /> },
          // The charts are most of the code, so they are only loaded where there are some.
          { path: 'stocks/:symbol', lazy: async () => ({ Component: (await import('./pages/StockPage')).StockPage }) },
          { path: 'portfolio', lazy: async () => ({ Component: (await import('./pages/PortfolioPage')).PortfolioPage }) },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
