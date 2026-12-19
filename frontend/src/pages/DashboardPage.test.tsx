import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { makeExchange } from '../test/fixtures'
import { ME, renderWithProviders } from '../test/render'
import { API, server } from '../test/server'
import { DashboardPage } from './DashboardPage'

function mockMe() {
  server.use(http.get(`${API}/me`, () => HttpResponse.json({ ...ME, timezone: 'Asia/Kolkata' })))
}

describe('DashboardPage', () => {
  it('shows an empty state with a way to create an exchange', async () => {
    mockMe()
    server.use(http.get(`${API}/me/exchanges`, () => HttpResponse.json({ items: [], nextCursor: null })))
    renderWithProviders(<DashboardPage />)
    expect(await screen.findByRole('heading', { name: 'No exchanges yet' })).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /Create Exchange/ })).toHaveLength(2)
    expect(screen.getByText('2 / 10')).toBeInTheDocument()
  })

  it('lists exchanges as cards and filters by role', async () => {
    mockMe()
    let limitSeen: string | null = null
    server.use(
      http.get(`${API}/me/exchanges`, ({ request }) => {
        limitSeen = new URL(request.url).searchParams.get('limit')
        return HttpResponse.json({
          items: [
            makeExchange({ name: 'Family Secret Santa', role: 'organizer', status: 'REGISTRATION' }),
            makeExchange({
              name: 'Design Team Swap',
              role: 'participant',
              status: 'FINALIZED',
              budget: { min: 25, max: 40, currency: 'USD' },
            }),
            makeExchange({
              name: 'Neighbors Cookie Swap',
              role: 'participant',
              status: 'DISMISSED',
              terminalReason: 'NOT_ENOUGH_PARTICIPANTS',
              counts: { joined: 2, active: 2 },
            }),
          ],
          nextCursor: null,
        })
      }),
    )
    renderWithProviders(<DashboardPage />)

    const cards = await screen.findAllByTestId('exchange-card')
    expect(cards).toHaveLength(3)
    expect(limitSeen).toBe('50')

    const family = cards[0]
    expect(family).toHaveAttribute('href', expect.stringMatching(/^\/exchanges\/ex-/))
    expect(within(family).getByText('Organizer & Participant')).toBeInTheDocument()
    expect(within(family).getByText('Registration')).toBeInTheDocument()
    expect(within(family).getByText('₹500–₹1,000')).toBeInTheDocument()
    expect(within(family).getByText(/3 active · 1 joined/)).toBeInTheDocument()
    expect(within(family).getByText(/^Registration closes .* IST$/)).toBeInTheDocument()

    expect(within(cards[1]).getByText('$25–$40 USD')).toBeInTheDocument()
    expect(within(cards[2]).getByText('Dismissed — Do not purchase or dispatch gifts.')).toBeInTheDocument()
    expect(within(cards[2]).getByText('Ended: fewer than 3 confirmed')).toBeInTheDocument()

    expect(screen.getByRole('button', { name: 'All (3)' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Organizing (1)' }))
    expect(screen.getAllByTestId('exchange-card')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Participating (2)' }))
    expect(screen.getAllByTestId('exchange-card')).toHaveLength(2)
    expect(screen.queryByText('Family Secret Santa')).not.toBeInTheDocument()
  })

  it('loads more with the cursor', async () => {
    mockMe()
    const cursors: Array<string | null> = []
    server.use(
      http.get(`${API}/me/exchanges`, ({ request }) => {
        const cursor = new URL(request.url).searchParams.get('cursor')
        cursors.push(cursor)
        return cursor
          ? HttpResponse.json({ items: [makeExchange({ name: 'Older exchange' })], nextCursor: null })
          : HttpResponse.json({ items: [makeExchange({ name: 'Newest exchange' })], nextCursor: 'page-2' })
      }),
    )
    renderWithProviders(<DashboardPage />)
    expect(await screen.findByText('Newest exchange')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'All (1+)' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('Older exchange')).toBeInTheDocument()
    expect(cursors).toEqual([null, 'page-2'])
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'All (2)' })).toBeInTheDocument()
  })

  it('offers a retry when the list fails', async () => {
    mockMe()
    server.use(http.get(`${API}/me/exchanges`, () => HttpResponse.error()))
    renderWithProviders(<DashboardPage />)
    expect(await screen.findByText(/Can't reach the server/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})
