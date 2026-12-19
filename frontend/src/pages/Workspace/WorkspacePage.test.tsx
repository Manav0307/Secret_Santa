import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'
import { makeView } from '../../test/fixtures'
import { ME, renderWithProviders } from '../../test/render'
import { API, server } from '../../test/server'
import { recorder, renderWorkspace } from '../../test/workspace'
import { WorkspacePage } from './WorkspacePage'

const error = (status: number, code: string, message: string, details?: unknown) =>
  HttpResponse.json({ error: { code, message, details } }, { status })

describe('workspace frame', () => {
  it('shows the header, the banner and the visible tabs', async () => {
    renderWorkspace(makeView({ status: 'DRAW_READY', draw: { version: 3, requested: true, recalculating: false, locked: false } }))
    expect(await screen.findByRole('heading', { name: 'PDEU Friends Christmas Exchange' })).toBeInTheDocument()
    expect(screen.getByText('Organizer & Participant')).toBeInTheDocument()
    expect(screen.getByText('Draw ready')).toBeInTheDocument()
    expect(screen.getByText(/3 active, 1 withdrawn/)).toBeInTheDocument()
    expect(screen.getByTestId('status-banner')).toHaveTextContent(
      'Assignment is provisional and may change if someone withdraws. Do not purchase yet.',
    )
    expect(screen.getAllByRole('tab')).toHaveLength(6)
    for (const name of ['Overview', 'Participants', 'My Wishlist', 'My Restrictions', 'My Assignment', 'Audit Trail']) {
      expect(screen.getByRole('tab', { name })).toBeInTheDocument()
    }
    expect(screen.getByText('Provisional draw v3')).toBeInTheDocument()
  })

  it('keeps the tab in the URL', async () => {
    server.use(
      http.get(`${API}/exchanges/ex-1/participants`, () =>
        HttpResponse.json({
          participants: [
            { participantId: 'p-me', displayName: 'Manav Motiramani', status: 'active', isOrganizer: true, isMe: true },
            { participantId: 'p2', displayName: 'Robert Evans', status: 'joined', isOrganizer: false, isMe: false },
          ],
        }),
      ),
    )
    renderWorkspace(makeView({ viewer: { can: { manageParticipants: true } } }))
    await userEvent.click(await screen.findByRole('tab', { name: /Participants/ }))
    expect(screen.getByTestId('location')).toHaveTextContent('/exchanges/ex-1?tab=participants')
    expect(await screen.findByText('Robert Evans')).toBeInTheDocument()
    expect(screen.getByText('(You)')).toBeInTheDocument()
    // the organizer can remove others, never themselves
    expect(screen.getByRole('button', { name: 'Remove Robert Evans' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove Manav Motiramani' })).not.toBeInTheDocument()
  })

  it('falls back to Overview for a tab that does not apply', async () => {
    renderWorkspace(makeView({ status: 'REGISTRATION' }), 'resolution')
    expect(await screen.findByRole('tab', { name: /Overview/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('tab', { name: /Resolution/ })).not.toBeInTheDocument()
  })

  it('shows a friendly page when the exchange is missing or not mine', async () => {
    server.use(http.get(`${API}/exchanges/nope`, () => error(404, 'NOT_FOUND', 'Exchange not found.')))
    renderWithProviders(<WorkspacePage />, { me: ME, path: '/exchanges/:id', route: '/exchanges/nope' })
    expect(await screen.findByRole('heading', { name: 'Exchange not found' })).toBeInTheDocument()
    expect(screen.getByText(/you're not a member of it/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to My Exchanges' })).toHaveAttribute('href', '/')
  })

  it('shows the invite link after creating, with copy and rotate', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    const rotate = recorder()
    server.use(
      http.post(`${API}/exchanges/ex-1/invite/rotate`, async ({ request }) => {
        await rotate.record(request)
        return HttpResponse.json({ inviteCode: 'new', inviteUrl: 'http://localhost:5173/join/new' })
      }),
    )
    renderWorkspace(
      makeView({ inviteCode: 'abc', inviteUrl: 'http://localhost:5173/join/abc', viewer: { can: { rotateInvite: true } } }),
      undefined,
      { created: { warnings: ['Registration is shorter than the recommended 5 days.'] } },
    )
    expect(await screen.findByText(/Exchange created/)).toBeInTheDocument()
    expect(screen.getByText('Registration is shorter than the recommended 5 days.')).toBeInTheDocument()
    const card = screen.getByTestId('invite-card')
    expect(within(card).getByLabelText('Invite link')).toHaveValue('http://localhost:5173/join/abc')

    await userEvent.click(within(card).getByRole('button', { name: 'Copy Link' }))
    expect(writeText).toHaveBeenCalledWith('http://localhost:5173/join/abc')
    expect(await screen.findByText('Invite link copied.')).toBeInTheDocument()

    await userEvent.click(within(card).getByRole('button', { name: 'Rotate Code' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Rotate code' }))
    expect(await screen.findByText('New invite link created. The old link no longer works.')).toBeInTheDocument()
    expect(rotate.calls).toHaveLength(1)
  })
})

describe('organizer controls', () => {
  it('starts the draw', async () => {
    const draw = recorder()
    server.use(
      http.post(`${API}/exchanges/ex-1/draw`, async ({ request }) => {
        await draw.record(request)
        return HttpResponse.json({ status: 'queued' }, { status: 202 })
      }),
    )
    renderWorkspace(makeView({ status: 'PLANNING', viewer: { can: { startDraw: true } } }))
    await userEvent.click(await screen.findByRole('button', { name: 'Start Draw' }))
    expect(await screen.findByText(/The draw has started/)).toBeInTheDocument()
    expect(draw.calls).toHaveLength(1)
    expect(draw.calls[0].headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('shows why finalize was refused (409)', async () => {
    server.use(
      http.post(`${API}/exchanges/ex-1/finalize`, () =>
        error(409, 'DRAW_INVALID', 'Someone withdrew since the draw. A new draw is being made; try again shortly.'),
      ),
    )
    renderWorkspace(
      makeView({
        status: 'DRAW_READY',
        draw: { version: 2, requested: true, recalculating: false, locked: false },
        viewer: { can: { finalize: true } },
      }),
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Finalize Draw Now' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Finalize draw' }))
    expect(await screen.findByTestId('finalize-error')).toHaveTextContent(
      'Someone withdrew since the draw. A new draw is being made; try again shortly.',
    )
  })

  it('handles a VERSION_CONFLICT on edit by reloading and asking to retry', async () => {
    const patches = recorder()
    let current = makeView({ viewer: { can: { edit: true } } })
    renderWorkspace(current)
    server.use(
      http.get(`${API}/exchanges/ex-1`, () => HttpResponse.json(current)),
      http.patch(`${API}/exchanges/ex-1`, async ({ request }) => {
        await patches.record(request)
        if (patches.calls.length === 1) {
          // someone else saved meanwhile (and a participant withdrew)
          current = { ...current, version: 4, counts: { joined: 3, active: 3, withdrawn: 2 } }
          return error(409, 'VERSION_CONFLICT', 'The exchange changed.')
        }
        return HttpResponse.json({ ...current, version: 5, name: 'Office Party 2026' })
      }),
    )

    await userEvent.click(await screen.findByRole('button', { name: 'Edit Schedule / Budget' }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit schedule / budget' })
    const name = within(dialog).getByLabelText('Exchange name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Office Party 2026')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }))

    expect(await within(dialog).findByText(/Someone else changed this exchange/)).toBeInTheDocument()
    expect(patches.calls[0].headers.get('If-Match')).toBe('"3"')
    expect(patches.calls[0].body).toEqual({ name: 'Office Party 2026' })

    // after the reload the retry uses the new version
    expect(await screen.findByText(/3 active, 2 withdrawn/)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Exchange updated.')).toBeInTheDocument()
    expect(patches.calls).toHaveLength(2)
    expect(patches.calls[1].headers.get('If-Match')).toBe('"4"')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('locks fields whose deadline has passed', async () => {
    renderWorkspace(makeView({ status: 'FINALIZED', viewer: { can: { edit: true } } }))
    await userEvent.click(await screen.findByRole('button', { name: 'Edit Schedule / Budget' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText('Budget max (INR)')).toBeDisabled()
    expect(within(dialog).getByLabelText('Max participants')).toBeDisabled()
    expect(within(dialog).getByLabelText('Exchange name')).toBeEnabled()
    expect(within(dialog).getAllByText('Locked: its deadline has passed.').length).toBeGreaterThan(0)
  })

  it('requires a reason to cancel a finalized exchange', async () => {
    const cancel = recorder()
    server.use(
      http.post(`${API}/exchanges/ex-1/cancel`, async ({ request }) => {
        await cancel.record(request)
        return HttpResponse.json({ id: 'ex-1', status: 'CANCELLED' })
      }),
    )
    renderWorkspace(makeView({ status: 'FINALIZED', viewer: { can: { cancel: true } } }))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel Exchange' }))
    const dialog = await screen.findByRole('dialog', { name: 'Cancel this exchange?' })
    expect(within(dialog).getByText(/may already have bought gifts/)).toBeInTheDocument()

    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel exchange' }))
    expect(await within(dialog).findByText('Give a reason for cancelling a finalized exchange.')).toBeInTheDocument()
    expect(cancel.calls).toHaveLength(0)

    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'Office closed for the holidays')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel exchange' }))
    await waitFor(() => expect(cancel.calls).toHaveLength(1))
    expect(cancel.calls[0].body).toEqual({ reason: 'Office closed for the holidays' })
  })

  it('shows only the actions the viewer may take', async () => {
    renderWorkspace(makeView({ status: 'DRAW_READY', viewer: { isOrganizer: false, can: {} } }))
    await screen.findByRole('heading', { name: 'PDEU Friends Christmas Exchange' })
    expect(screen.queryByText('Organizer Controls')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Withdraw/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Confirm participation/ })).not.toBeInTheDocument()
  })
})

describe('participant actions', () => {
  it('confirms a joined participant', async () => {
    server.use(
      http.post(`${API}/exchanges/ex-1/confirm`, () =>
        HttpResponse.json({ exchangeId: 'ex-1', participantId: 'p-me', status: 'active' }),
      ),
    )
    renderWorkspace(
      makeView({ viewer: { isOrganizer: false, participationStatus: 'joined', can: { confirm: true, withdraw: true } } }),
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm participation' }))
    expect(await screen.findByText(/You're confirmed/)).toBeInTheDocument()
  })

  it('warns about the redraw when withdrawing during planning', async () => {
    const withdraw = recorder()
    server.use(
      http.post(`${API}/exchanges/ex-1/withdraw`, async ({ request }) => {
        await withdraw.record(request)
        return HttpResponse.json({
          exchangeId: 'ex-1',
          participantId: 'p-me',
          status: 'withdrawn',
          message: "You've withdrawn. The draw is being updated for everyone else.",
        })
      }),
    )
    renderWorkspace(makeView({ status: 'DRAW_READY', viewer: { isOrganizer: false, can: { withdraw: true } } }))
    await userEvent.click(await screen.findByRole('button', { name: 'Withdraw from Exchange' }))
    const dialog = await screen.findByRole('dialog', { name: 'Withdraw from this exchange?' })
    expect(within(dialog).getByText(/triggers a redraw for everyone else/)).toBeInTheDocument()
    await userEvent.type(within(dialog).getByLabelText('Reason (optional)'), 'Travelling')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    expect(await screen.findByText(/The draw is being updated for everyone else/)).toBeInTheDocument()
    expect(withdraw.calls[0].body).toEqual({ reason: 'Travelling' })
  })
})
