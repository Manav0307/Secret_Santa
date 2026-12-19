import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { Participant, Restriction } from '../../api/types'
import { iso, makeView } from '../../test/fixtures'
import { API, server } from '../../test/server'
import { recorder, renderWorkspace } from '../../test/workspace'

const savedWishlist = {
  participantId: 'p-me',
  note: 'Size M for t-shirts.',
  items: [{ id: 'i1', title: 'Ceramic Desk Mug', priority: 3, estimatedPrice: 550 }],
  updatedAt: iso(-5),
}

describe('wishlist tab', () => {
  it('adds an item, flags unsaved changes and saves the whole list with one PUT', async () => {
    const put = recorder()
    server.use(
      http.get(`${API}/exchanges/ex-1/wishlist`, () => HttpResponse.json(savedWishlist)),
      http.put(`${API}/exchanges/ex-1/wishlist`, async ({ request }) => {
        await put.record(request)
        const body = put.calls[0].body as { note: string; items: object[] }
        return HttpResponse.json({
          participantId: 'p-me',
          note: body.note,
          items: body.items.map((it, i) => ({ id: `s${i}`, ...it })),
          updatedAt: iso(0),
        })
      }),
    )
    renderWorkspace(makeView({ viewer: { can: { editWishlist: true } } }), 'wishlist')

    expect(await screen.findByText('Ceramic Desk Mug')).toBeInTheDocument()
    expect(screen.getByTestId('wishlist-count')).toHaveTextContent('1')
    expect(screen.getByText('All changes saved')).toBeInTheDocument()

    // invalid link first
    await userEvent.type(screen.getByLabelText(/Item title/), 'Blue Tokai Coffee Beans')
    await userEvent.type(screen.getByLabelText(/Product link/), 'http://shop.example/beans')
    await userEvent.click(screen.getByRole('button', { name: 'Add to My Wishlist' }))
    expect(await screen.findByText('Use a full https:// link.')).toBeInTheDocument()

    await userEvent.clear(screen.getByLabelText(/Product link/))
    await userEvent.type(screen.getByLabelText(/Product link/), 'https://shop.example/beans')
    await userEvent.type(screen.getByLabelText('Est. price (INR)'), '850')
    await userEvent.click(screen.getByRole('button', { name: 'Add to My Wishlist' }))
    expect(await screen.findByText('Blue Tokai Coffee Beans')).toBeInTheDocument()
    expect(screen.getByTestId('wishlist-count')).toHaveTextContent('2')
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Save wishlist' }))
    expect(await screen.findByText('Wishlist saved.')).toBeInTheDocument()
    expect(put.calls[0].body).toEqual({
      note: 'Size M for t-shirts.',
      items: [
        { id: 'i1', title: 'Ceramic Desk Mug', priority: 3, estimatedPrice: 550 },
        { title: 'Blue Tokai Coffee Beans', url: 'https://shop.example/beans', estimatedPrice: 850, priority: 1 },
      ],
    })
    expect(await screen.findByText('All changes saved')).toBeInTheDocument()
  })

  it('edits and removes items', async () => {
    server.use(http.get(`${API}/exchanges/ex-1/wishlist`, () => HttpResponse.json(savedWishlist)))
    renderWorkspace(makeView({ viewer: { can: { editWishlist: true } } }), 'wishlist')
    await userEvent.click(await screen.findByRole('button', { name: 'Edit Ceramic Desk Mug' }))
    const title = screen.getByLabelText(/Item title/)
    expect(title).toHaveValue('Ceramic Desk Mug')
    await userEvent.clear(title)
    await userEvent.type(title, 'Green Desk Mug')
    await userEvent.click(screen.getByRole('button', { name: 'Update item' }))
    expect(await screen.findByText('Green Desk Mug')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Remove Green Desk Mug' }))
    expect(screen.getByTestId('wishlist-count')).toHaveTextContent('0')
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()
  })

  it('is read-only when the wishlist can no longer change', async () => {
    server.use(http.get(`${API}/exchanges/ex-1/wishlist`, () => HttpResponse.json(savedWishlist)))
    renderWorkspace(makeView({ status: 'COMPLETED' }), 'wishlist')
    expect(await screen.findByText('Ceramic Desk Mug')).toBeInTheDocument()
    expect(screen.getByText("The wishlist can't be changed any more.")).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save wishlist|Add to My Wishlist|Remove/ })).not.toBeInTheDocument()
  })
})

const participants: Participant[] = [
  { participantId: 'p-me', displayName: 'Manav Motiramani', status: 'active', isOrganizer: true, isMe: true },
  { participantId: 'p-c', displayName: 'Chirag Mehta', status: 'active', isOrganizer: false, isMe: false },
  { participantId: 'p-a', displayName: 'Ananya Nair', status: 'joined', isOrganizer: false, isMe: false },
  { participantId: 'p-k', displayName: 'Kabir Shah', status: 'withdrawn', isOrganizer: false, isMe: false },
]

const existing: Restriction = {
  restrictionId: 'r1',
  direction: 'NOT_RECEIVE_FROM',
  otherParticipantId: 'p-c',
  otherDisplayName: 'Chirag Mehta',
  status: 'active',
  createdAt: iso(-3),
}

describe('restrictions tab', () => {
  it('lists mine, offers only eligible people and shows the server warnings after adding', async () => {
    const post = recorder()
    let list = [existing]
    server.use(
      http.get(`${API}/exchanges/ex-1/participants`, () => HttpResponse.json({ participants })),
      http.get(`${API}/exchanges/ex-1/restrictions`, () => HttpResponse.json({ restrictions: list, limit: 3 })),
      http.post(`${API}/exchanges/ex-1/restrictions`, async ({ request }) => {
        await post.record(request)
        const added: Restriction = {
          restrictionId: 'r2',
          direction: 'NOT_RECEIVE_FROM',
          otherParticipantId: 'p-a',
          otherDisplayName: 'Ananya Nair',
          status: 'active',
          createdAt: iso(0),
        }
        list = [...list, added]
        return HttpResponse.json({ ...added, warnings: ['This may make the draw impossible.'] }, { status: 201 })
      }),
    )
    renderWorkspace(makeView({ viewer: { can: { editRestrictions: true } } }), 'restrictions')

    expect(await screen.findByRole('heading', { name: 'My Restrictions (1 / 3 max)' })).toBeInTheDocument()
    expect(screen.getByText(/Heads up:/)).toBeInTheDocument()
    const picker = screen.getByLabelText('Participant')
    await waitFor(() => expect(within(picker).getAllByRole('option')).toHaveLength(2))
    // not me, not Kabir (withdrawn), not Chirag (already restricted in this direction)
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Select a participant...',
      'Ananya Nair',
    ])
    await userEvent.click(screen.getByLabelText(/To whom would you prefer not to give/))
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Select a participant...',
      'Ananya Nair',
      'Chirag Mehta',
    ])
    await userEvent.click(screen.getByLabelText(/From whom would you prefer not to receive/))

    await userEvent.selectOptions(picker, 'p-a')
    await userEvent.click(screen.getByRole('button', { name: 'Add Restriction (2 slots left)' }))
    expect(await screen.findByText('This may make the draw impossible.')).toBeInTheDocument()
    expect(post.calls[0].body).toEqual({ otherParticipantId: 'p-a', direction: 'NOT_RECEIVE_FROM' })
    expect(await screen.findByRole('heading', { name: 'My Restrictions (2 / 3 max)' })).toBeInTheDocument()
  })

  it('is read-only after registration', async () => {
    server.use(
      http.get(`${API}/exchanges/ex-1/participants`, () => HttpResponse.json({ participants })),
      http.get(`${API}/exchanges/ex-1/restrictions`, () => HttpResponse.json({ restrictions: [existing], limit: 3 })),
    )
    renderWorkspace(makeView({ status: 'PLANNING' }), 'restrictions')
    expect(await screen.findByText(/Prefer not to receive a gift from/)).toBeInTheDocument()
    expect(screen.getByText('Restrictions can only be changed during registration.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Remove|Add Restriction/ })).not.toBeInTheDocument()
  })
})
