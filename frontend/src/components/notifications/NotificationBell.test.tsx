import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route } from 'react-router'
import { describe, expect, it } from 'vitest'
import { unreadBadge } from '../../api/notifications'
import { LocationProbe, renderWithProviders } from '../../test/render'
import { makeNotification, notificationPage } from '../../test/fixtures'
import { API, server } from '../../test/server'
import { NotificationBell } from './NotificationBell'

function renderBell() {
  return renderWithProviders(<NotificationBell />, {
    path: '/',
    extraRoutes: <Route path="/exchanges/:id" element={<LocationProbe />} />,
  })
}

describe('unreadBadge', () => {
  it('shows the count, "50+" when capped, and nothing at zero', () => {
    expect(unreadBadge(notificationPage([makeNotification()]))).toBe('1')
    expect(unreadBadge(notificationPage([], { unreadCount: 50, unreadCountCapped: true }))).toBe('50+')
    expect(unreadBadge(notificationPage([], { unreadCount: 0 }))).toBeNull()
    expect(unreadBadge(undefined)).toBeNull()
  })
})

describe('NotificationBell', () => {
  it('shows "50+" when the unread count is capped', async () => {
    server.use(
      http.get(`${API}/me/notifications`, () =>
        HttpResponse.json(notificationPage([makeNotification()], { unreadCount: 50, unreadCountCapped: true })),
      ),
    )
    renderBell()
    expect(await screen.findByTestId('unread-badge')).toHaveTextContent('50+')
    expect(screen.getByRole('button', { name: 'Open notifications (50+ unread)' })).toBeInTheDocument()
  })

  it('marks a notification as read', async () => {
    const first = makeNotification({ title: 'Provisional draw ready: PDEU Friends' })
    const second = makeNotification({ title: 'Draw finalized', read: true })
    let marked: string | null = null
    server.use(
      http.get(`${API}/me/notifications`, () =>
        HttpResponse.json(notificationPage(marked ? [{ ...first, read: true }, second] : [first, second])),
      ),
      http.post(`${API}/me/notifications/:id/read`, ({ params }) => {
        marked = String(params.id)
        return HttpResponse.json({ notificationId: params.id, read: true })
      }),
    )
    renderBell()
    expect(await screen.findByTestId('unread-badge')).toHaveTextContent('1')

    await userEvent.click(screen.getByRole('button', { name: 'Open notifications (1 unread)' }))
    const drawer = screen.getByRole('dialog', { name: /Notifications/ })
    expect(within(drawer).getByText('1 unread')).toBeInTheDocument()
    expect(within(drawer).getAllByTestId('notification')).toHaveLength(2)
    expect(within(drawer).getAllByRole('button', { name: 'Mark as read' })).toHaveLength(1)

    await userEvent.click(within(drawer).getByRole('button', { name: 'Mark as read' }))
    await waitFor(() => expect(marked).toBe(first.notificationId))
    await waitFor(() => expect(screen.queryByTestId('unread-badge')).not.toBeInTheDocument())
    expect(within(drawer).queryByRole('button', { name: 'Mark as read' })).not.toBeInTheDocument()
  })

  it('opens the exchange a notification is about', async () => {
    const n = makeNotification({ title: 'Consent requested', exchangeId: 'ex-42' })
    server.use(
      http.get(`${API}/me/notifications`, () => HttpResponse.json(notificationPage([n]))),
      http.post(`${API}/me/notifications/:id/read`, ({ params }) => HttpResponse.json({ notificationId: params.id, read: true })),
    )
    renderBell()
    await userEvent.click(await screen.findByRole('button', { name: /Open notifications/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Consent requested' }))
    expect(await screen.findByTestId('location')).toHaveTextContent('/exchanges/ex-42')
  })

  it('loads older notifications', async () => {
    server.use(
      http.get(`${API}/me/notifications`, ({ request }) =>
        new URL(request.url).searchParams.get('cursor')
          ? HttpResponse.json(
              notificationPage([makeNotification({ title: 'Older one', read: true })], {
                unreadCount: null,
                unreadCountCapped: null,
              }),
            )
          : HttpResponse.json(notificationPage([makeNotification({ title: 'Newest one' })], { nextCursor: 'c2' })),
      ),
    )
    renderBell()
    await userEvent.click(await screen.findByRole('button', { name: /Open notifications \(1 unread\)/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('Older one')).toBeInTheDocument()
    expect(screen.getByText('Newest one')).toBeInTheDocument()
    // the badge still comes from the first page
    expect(screen.getByTestId('unread-badge')).toHaveTextContent('1')
  })

  it('shows an empty state', async () => {
    server.use(http.get(`${API}/me/notifications`, () => HttpResponse.json(notificationPage([]))))
    renderBell()
    await userEvent.click(await screen.findByRole('button', { name: 'Open notifications' }))
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument()
  })
})
