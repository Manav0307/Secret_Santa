import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { Route } from 'react-router'
import { describe, expect, it } from 'vitest'
import { fakeAuth, LocationProbe, ME, renderWithProviders } from '../test/render'
import { API, server } from '../test/server'
import { RequireAuth } from './RequireAuth'

const loginRoute = <Route path="/login" element={<LocationProbe />} />

describe('RequireAuth', () => {
  it('sends signed-out users to login and remembers the invite link', async () => {
    renderWithProviders(
      <RequireAuth>
        <p>secret page</p>
      </RequireAuth>,
      { route: '/join/abc123', path: '/join/:code', auth: fakeAuth({ status: 'signedOut' }), extraRoutes: loginRoute },
    )
    expect(await screen.findByTestId('location')).toHaveTextContent('/login?next=%2Fjoin%2Fabc123')
    expect(screen.queryByText('secret page')).not.toBeInTheDocument()
  })

  it('shows the page once GET /me succeeds', async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.json(ME)))
    renderWithProviders(
      <RequireAuth>
        <p>secret page</p>
      </RequireAuth>,
    )
    expect(await screen.findByText('secret page')).toBeInTheDocument()
  })

  it('signs out with the server message when the account is deleted (403)', async () => {
    server.use(
      http.get(`${API}/me`, () =>
        HttpResponse.json(
          { error: { code: 'FORBIDDEN', message: 'This account has been deleted.', details: {} } },
          { status: 403 },
        ),
      ),
    )
    const auth = fakeAuth()
    renderWithProviders(
      <RequireAuth>
        <p>secret page</p>
      </RequireAuth>,
      { auth },
    )
    await waitFor(() => expect(auth.signOut).toHaveBeenCalledWith('This account has been deleted.'))
    expect(screen.queryByText('secret page')).not.toBeInTheDocument()
  })

  it('offers a retry when the profile cannot load', async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.error()))
    renderWithProviders(
      <RequireAuth>
        <p>secret page</p>
      </RequireAuth>,
    )
    expect(await screen.findByText("We couldn't load your profile")).toBeInTheDocument()
    expect(screen.getByText(/Can't reach the server/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument()
  })
})
