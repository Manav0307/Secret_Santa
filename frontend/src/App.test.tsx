import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { AppRoutes } from './App'
import { makeView, notificationPage } from './test/fixtures'
import { fakeAuth, LocationProbe, ME, renderWithProviders } from './test/render'
import { API, server } from './test/server'

/** Deep links must work when opened directly (Amplify serves index.html for every route). */
describe('app routes', () => {
  function renderApp(route: string, auth = fakeAuth()) {
    server.use(
      http.get(`${API}/me`, () => HttpResponse.json(ME)),
      http.get(`${API}/me/notifications`, () => HttpResponse.json(notificationPage([]))),
    )
    return renderWithProviders(
      <>
        <AppRoutes />
        <LocationProbe />
      </>,
      { route, auth, me: ME },
    )
  }

  it('shows the 404 page for an unknown path', async () => {
    renderApp('/no/such/page')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Return to My Exchanges' })).toHaveAttribute('href', '/')
  })

  it('opens an exchange workspace directly from its URL', async () => {
    server.use(
      http.get(`${API}/exchanges/ex-1`, () => HttpResponse.json(makeView())),
      http.get(`${API}/exchanges/ex-1/participants`, () => HttpResponse.json({ participants: [] })),
    )
    renderApp('/exchanges/ex-1?tab=participants')
    expect(await screen.findByRole('heading', { name: 'PDEU Friends Christmas Exchange' })).toBeInTheDocument()
    // inside the app shell, with the tab from the URL selected
    expect(screen.getByRole('navigation', { name: 'Primary navigation' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Participants' })).toHaveAttribute('aria-selected', 'true')
  })

  it('sends a signed-out visitor of a deep link to login and back afterwards', async () => {
    renderApp('/exchanges/ex-1', fakeAuth({ status: 'signedOut' }))
    expect(await screen.findByTestId('location')).toHaveTextContent('/login?next=%2Fexchanges%2Fex-1')
  })
})
