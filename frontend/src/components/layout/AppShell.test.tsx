import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route } from 'react-router'
import { describe, expect, it } from 'vitest'
import { DashboardPage } from '../../pages/Placeholders'
import { ME, renderWithProviders } from '../../test/render'
import { API, server } from '../../test/server'
import { AppShell } from './AppShell'

function renderShell(route = '/') {
  server.use(http.get(`${API}/me`, () => HttpResponse.json(ME)))
  return renderWithProviders(<AppShell />, {
    route,
    path: '/',
    extraRoutes: (
      <Route element={<AppShell />}>
        <Route path="/create" element={<p>create page</p>} />
      </Route>
    ),
  })
}

describe('AppShell', () => {
  it('shows the real display name and initials from GET /me', async () => {
    renderShell()
    const profile = await screen.findByRole('button', { name: /Manav Motiramani/ })
    expect(within(profile).getByText('MM')).toBeInTheDocument()
  })

  it('highlights the current page in the navigation', async () => {
    renderShell('/create')
    const nav = await screen.findByRole('navigation', { name: 'Primary navigation' })
    expect(within(nav).getByRole('link', { name: 'Create Exchange' })).toHaveAttribute('aria-current', 'page')
    expect(within(nav).getByRole('link', { name: 'My Exchanges' })).not.toHaveAttribute('aria-current')
  })

  it('signs out from the profile menu', async () => {
    const { auth } = renderShell()
    await userEvent.click(await screen.findByRole('button', { name: /Manav Motiramani/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))
    expect(auth.signOut).toHaveBeenCalledTimes(1)
  })

  it('opens the mobile navigation drawer', async () => {
    renderShell()
    await userEvent.click(screen.getByRole('button', { name: 'Open navigation menu' }))
    const drawer = screen.getByRole('dialog', { name: 'Secret Santa' })
    expect(within(drawer).getByRole('link', { name: 'Create Exchange' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('Dashboard placeholder', () => {
  it('shows the live usage limits from GET /me', async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.json(ME)))
    renderWithProviders(<DashboardPage />)
    expect(await screen.findByText('2 / 10')).toBeInTheDocument()
    expect(screen.getByText('5 / 25')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'My Exchanges' })).toBeInTheDocument()
  })
})
