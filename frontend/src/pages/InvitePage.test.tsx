import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { CannotJoinReason, InvitePreview } from '../api/types'
import { makeInvite } from '../test/fixtures'
import { ME, renderWithProviders } from '../test/render'
import { API, server } from '../test/server'
import { InvitePage } from './InvitePage'

const CODE = 'q7Lk2pV9xR4tAbCdEfGhIj'

function renderInvite(preview: InvitePreview | { status: number; code: string }) {
  server.use(
    http.get(`${API}/me`, () => HttpResponse.json({ ...ME, timezone: 'Asia/Kolkata' })),
    http.get(`${API}/invites/${CODE}`, () =>
      'status' in preview
        ? HttpResponse.json({ error: { code: preview.code, message: '', details: {} } }, { status: preview.status })
        : HttpResponse.json(preview),
    ),
  )
  return renderWithProviders(<InvitePage />, { route: `/join/${CODE}`, path: '/join/:code' })
}

describe('InvitePage', () => {
  it('shows the invitation details in my timezone', async () => {
    renderInvite(makeInvite())
    expect(await screen.findByRole('heading', { name: 'PDEU Friends Christmas Exchange' })).toBeInTheDocument()
    expect(screen.getByText('Robert Evans')).toBeInTheDocument()
    expect(screen.getByText('Secret Santa for our college group.')).toBeInTheDocument()
    expect(screen.getByText('₹500 – ₹1,000')).toBeInTheDocument()
    expect(screen.getByText('12 joined / 50 max')).toBeInTheDocument()
    expect(screen.getByText('20 Dec 2026, 11:59 PM IST')).toBeInTheDocument()
    expect(screen.getByText('25 Dec 2026, 5:30 PM IST')).toBeInTheDocument()
    expect(screen.getByText(`/join/${CODE}`)).toBeInTheDocument()
    expect(screen.queryByText(/Valid Invite|Expired State/)).not.toBeInTheDocument()
  })

  it('joins, confirms and links to the workspace', async () => {
    const calls: string[] = []
    server.use(
      http.post(`${API}/invites/${CODE}/join`, () => {
        calls.push('join')
        return HttpResponse.json({ exchangeId: 'ex-inv', participantId: 'p9', status: 'joined' }, { status: 201 })
      }),
      http.post(`${API}/exchanges/ex-inv/confirm`, () => {
        calls.push('confirm')
        return HttpResponse.json({ exchangeId: 'ex-inv', participantId: 'p9', status: 'active' })
      }),
    )
    renderInvite(makeInvite())
    await userEvent.click(await screen.findByRole('button', { name: 'Join Exchange' }))
    expect(await screen.findByText('Status: Joined (Confirmation required)')).toBeInTheDocument()
    expect(screen.getByText(/Confirm participation before 20 Dec 2026, 11:59 PM IST/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Confirm Participation' }))
    expect(await screen.findByText("You're active in this exchange!")).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open Exchange Workspace/ })).toHaveAttribute('href', '/exchanges/ex-inv')
    expect(calls).toEqual(['join', 'confirm'])
  })

  it('starts at the confirm step when I already joined', async () => {
    renderInvite(makeInvite({ participationStatus: 'joined', canJoin: false, cannotJoinReason: 'ALREADY_MEMBER' }))
    expect(await screen.findByRole('button', { name: 'Confirm Participation' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Join Exchange' })).not.toBeInTheDocument()
  })

  it('links an existing member straight to the workspace', async () => {
    renderInvite(makeInvite({ participationStatus: 'active', canJoin: false, cannotJoinReason: 'ALREADY_MEMBER' }))
    expect(await screen.findByRole('link', { name: /Open Exchange Workspace/ })).toBeInTheDocument()
  })

  it.each([
    ['REMOVED_BY_ORGANIZER', /organizer removed you/],
    ['EXCHANGE_FULL', /This exchange is full/],
    ['USER_LIMIT_REACHED', /limit of 25 active exchanges/],
  ] as Array<[CannotJoinReason, RegExp]>)('explains why I cannot join: %s', async (reason, text) => {
    renderInvite(makeInvite({ canJoin: false, cannotJoinReason: reason }))
    expect(await screen.findByText(text)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Join Exchange' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Return to My Exchanges' })).toHaveAttribute('href', '/')
  })

  it.each([
    [410, 'INVITE_EXPIRED'],
    [404, 'NOT_FOUND'],
  ])('shows the expired card for %i %s', async (status, code) => {
    renderInvite({ status, code })
    expect(await screen.findByRole('heading', { name: 'This invitation link is no longer valid' })).toBeInTheDocument()
    expect(screen.getByText('INVITE EXPIRED OR ROTATED')).toBeInTheDocument()
  })

  it('switches to the expired card when registration closes while joining', async () => {
    server.use(
      http.post(`${API}/invites/${CODE}/join`, () =>
        HttpResponse.json({ error: { code: 'INVITE_EXPIRED', message: 'gone', details: {} } }, { status: 410 }),
      ),
    )
    renderInvite(makeInvite())
    await userEvent.click(await screen.findByRole('button', { name: 'Join Exchange' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'This invitation link is no longer valid' })).toBeInTheDocument(),
    )
  })

  it('shows the server reason when the exchange fills up meanwhile', async () => {
    server.use(
      http.post(`${API}/invites/${CODE}/join`, () =>
        HttpResponse.json({ error: { code: 'EXCHANGE_FULL', message: 'This exchange is full.', details: {} } }, { status: 409 }),
      ),
    )
    renderInvite(makeInvite())
    await userEvent.click(await screen.findByRole('button', { name: 'Join Exchange' }))
    expect(await screen.findByText('This exchange is full.')).toBeInTheDocument()
  })
})
