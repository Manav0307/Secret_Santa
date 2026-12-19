import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'
import type { Assignment } from '../../api/types'
import { revealKey } from '../../features/workspace/reveal'
import { iso, makeView } from '../../test/fixtures'
import { API, server } from '../../test/server'
import { recorder, renderWorkspace } from '../../test/workspace'

const participantView = (status: 'DRAW_READY' | 'FINALIZED' | 'RESOLUTION_PENDING' | 'PLANNING' = 'DRAW_READY') =>
  makeView({
    status,
    draw: { version: 3, requested: true, recalculating: false, locked: status === 'FINALIZED' },
    viewer: { isOrganizer: false, participationStatus: 'active', can: { viewAssignment: true } },
  })

const ready: Assignment = {
  status: 'ok',
  isProvisional: true,
  drawVersion: 3,
  recipient: { participantId: 'p-r', displayName: 'Rahul Verma' },
  wishlist: {
    note: 'Into mechanical keyboards and filter coffee.',
    items: [
      { id: 'w2', title: 'Project Hail Mary (Paperback)', priority: 2, estimatedPrice: 550 },
      {
        id: 'w1',
        title: 'Brass Dabara Set',
        priority: 1,
        estimatedPrice: 750,
        url: 'https://shop.example/dabara',
      },
      { id: 'w3', title: 'Suspicious link', url: 'javascript:alert(1)' },
    ],
  },
  budget: { min: 500, max: 1000, currency: 'INR' },
  exchangeAt: iso(300),
  purchaseAllowed: false,
  message: 'This assignment may change if someone withdraws before 22 Dec 2026, 23:59. Do not buy yet.',
}

function serveAssignment(assignment: Assignment, plan: Record<string, unknown> ={ idea: null, store: null, link: null, estimatedPrice: null, updatedAt: null, recipientParticipantId: 'p-r' }) {
  server.use(
    http.get(`${API}/exchanges/ex-1/my-assignment`, () => HttpResponse.json(assignment)),
    http.get(`${API}/exchanges/ex-1/gift-plan`, () => HttpResponse.json(plan)),
  )
}

afterEach(() => sessionStorage.clear())

describe('assignment tab', () => {
  it('starts wrapped and reveals the match, remembering it for this draw version only', async () => {
    serveAssignment(ready)
    renderWorkspace(participantView(), 'assignment')
    expect(await screen.findByRole('heading', { name: 'Your Secret Santa Match is Ready' })).toBeInTheDocument()
    expect(screen.queryByText('Rahul Verma')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Unwrap My Assignment' }))
    const card = await screen.findByTestId('assignment-revealed')
    expect(card).toHaveClass('gift-unwrapped')
    expect(within(card).getByRole('heading', { name: 'Rahul Verma' })).toBeInTheDocument()
    expect(within(card).getByText('Provisional · Draw v3')).toBeInTheDocument()
    expect(within(card).getByText(/Do not buy yet/)).toBeInTheDocument()
    expect(within(card).getByText("Rahul's Wishlist (3 items)")).toBeInTheDocument()

    // priority 1 first; https links only, opened safely
    const titles = within(card).getAllByText(/Brass Dabara Set|Project Hail Mary|Suspicious link/).map((n) => n.textContent)
    expect(titles[0]).toBe('Brass Dabara Set')
    const links = within(card).getAllByRole('link', { name: /View link/ })
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', 'https://shop.example/dabara')
    expect(links[0]).toHaveAttribute('target', '_blank')
    expect(links[0]).toHaveAttribute('rel', 'noopener noreferrer')

    expect(sessionStorage.getItem(revealKey('ex-1', 3))).toBe('1')
    expect(localStorage.length).toBe(0)
  })

  it('opens already revealed for the same draw version', async () => {
    sessionStorage.setItem(revealKey('ex-1', 3), '1')
    serveAssignment(ready)
    renderWorkspace(participantView(), 'assignment')
    expect(await screen.findByTestId('assignment-revealed')).not.toHaveClass('gift-unwrapped')
  })

  it('wraps a new draw version again', async () => {
    sessionStorage.setItem(revealKey('ex-1', 2), '1')
    serveAssignment(ready)
    renderWorkspace(participantView(), 'assignment')
    expect(await screen.findByRole('button', { name: 'Unwrap My Assignment' })).toBeInTheDocument()
  })

  it('shows a final assignment and saves the gift plan', async () => {
    sessionStorage.setItem(revealKey('ex-1', 3), '1')
    const put = recorder()
    serveAssignment({ ...ready, isProvisional: false, purchaseAllowed: true, message: 'This is final. Happy gifting!' })
    server.use(
      http.put(`${API}/exchanges/ex-1/gift-plan`, async ({ request }) => {
        await put.record(request)
        return HttpResponse.json({ ...(put.calls[0].body as object), updatedAt: iso(0), recipientParticipantId: 'p-r' })
      }),
    )
    renderWorkspace(participantView('FINALIZED'), 'assignment')
    const card = await screen.findByTestId('assignment-revealed')
    expect(within(card).getByText('Final · Draw v3')).toBeInTheDocument()
    expect(within(card).getByText(/You can buy your gift now/)).toBeInTheDocument()

    await userEvent.type(await screen.findByLabelText('Gift idea'), 'Brass filter coffee set')
    await userEvent.type(screen.getByLabelText('Link'), 'http://not-secure.example')
    await userEvent.click(screen.getByRole('button', { name: 'Save Gift Plan' }))
    expect(await screen.findByText('Use a full https:// link.')).toBeInTheDocument()
    expect(put.calls).toHaveLength(0)

    await userEvent.clear(screen.getByLabelText('Link'))
    await userEvent.type(screen.getByLabelText('Link'), 'https://shop.example/dabara')
    await userEvent.type(screen.getByLabelText('Estimated price (INR)'), '820')
    await userEvent.click(screen.getByRole('button', { name: 'Save Gift Plan' }))
    expect(await screen.findByText('Gift plan saved.')).toBeInTheDocument()
    expect(put.calls[0].body).toEqual({
      idea: 'Brass filter coffee set',
      link: 'https://shop.example/dabara',
      estimatedPrice: 820,
    })
  })

  it('shows the recalculating state', async () => {
    serveAssignment({ status: 'recalculating', message: 'The draw is being updated.' })
    renderWorkspace(participantView(), 'assignment')
    expect(await screen.findByTestId('assignment-recalculating')).toHaveTextContent('Updating Secret Santa Match')
    expect(screen.queryByRole('button', { name: 'Unwrap My Assignment' })).not.toBeInTheDocument()
  })

  it('shows the pending-resolution state with a way to the Resolution tab', async () => {
    serveAssignment({ status: 'pending_resolution', message: 'The draw needs a few people to agree.' })
    server.use(http.get(`${API}/exchanges/ex-1/resolution/my-proposals`, () => HttpResponse.json({ proposals: [] })))
    renderWorkspace(participantView('RESOLUTION_PENDING'), 'assignment')
    expect(await screen.findByTestId('assignment-pending')).toHaveTextContent('No Active Draw During Resolution')
    await userEvent.click(screen.getByRole('button', { name: 'Open the Resolution tab' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('?tab=resolution'))
    expect(await screen.findByRole('heading', { name: 'No requests for you' })).toBeInTheDocument()
  })

  it('shows not-ready before the draw', async () => {
    serveAssignment({ status: 'not_ready', message: "The draw hasn't happened yet." })
    renderWorkspace(participantView('PLANNING'), 'assignment')
    expect(await screen.findByRole('heading', { name: "The draw hasn't happened yet" })).toBeInTheDocument()
  })
})
