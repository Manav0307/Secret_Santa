import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { Proposal, ResolutionSummary } from '../../api/types'
import { iso, makeView, type ViewOverrides } from '../../test/fixtures'
import { API, server } from '../../test/server'
import { recorder, renderWorkspace } from '../../test/workspace'

const token = (raw: string) => btoa(raw).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_')

const proposal: Proposal = {
  proposalId: token('1#2#PC#PME'),
  restriction: { id: 'r1', direction: 'NOT_RECEIVE_FROM', otherDisplayName: 'Chirag Mehta' },
  message:
    'Your current restrictions are part of a set of constraints preventing a valid draw. Please review the proposed change and choose whether you agree.',
  expiresAt: iso(14.4),
}

const summary: ResolutionSummary = {
  status: 'RESOLUTION_PENDING',
  cycle: 1,
  round: 2,
  roundStatus: 'awaiting_consent',
  optimalSolutionsFound: 3,
  minimumChangesRequired: 1,
  participantsAffected: 1,
  approvals: { accepted: 0, declined: 0, pending: 1, expired: 0 },
  roundExpiresAt: iso(14.4),
  planningDeadline: iso(40),
  rejectedRoundsThisCycle: 0,
  dismissalRisk: 'MEDIUM',
  lastSolverResult: 'OPTIMAL',
}

const view = (viewer: ViewOverrides['viewer']) => makeView({ status: 'RESOLUTION_PENDING', viewer })

describe('resolution tab', () => {
  it('shows a participant their private consent card and records an answer after confirming', async () => {
    const respond = recorder()
    server.use(
      http.get(`${API}/exchanges/ex-1/resolution/my-proposals`, () => HttpResponse.json({ proposals: [proposal] })),
      http.post(`${API}/exchanges/ex-1/resolution/proposals/:pid/respond`, async ({ request, params }) => {
        await respond.record(request)
        return HttpResponse.json({ proposalId: params.pid, status: 'accepted' })
      }),
    )
    renderWorkspace(view({ isOrganizer: false }), 'resolution')

    const cards = await screen.findByTestId('my-proposals')
    expect(within(cards).getByText('PRIVATE CONSENT REQUEST · ROUND 2')).toBeInTheDocument()
    expect(within(cards).getByRole('heading', { name: 'Relax your restriction against Chirag Mehta?' })).toBeInTheDocument()
    expect(within(cards).getByText(/14h \d+m left/)).toBeInTheDocument()
    expect(within(cards).getByText(/Allow receiving a gift from/)).toBeInTheDocument()
    expect(screen.queryByTestId('resolution-summary')).not.toBeInTheDocument()

    await userEvent.click(within(cards).getByRole('button', { name: 'Accept Proposed Change' }))
    const dialog = await screen.findByRole('dialog', { name: 'Accept this change?' })
    expect(respond.calls).toHaveLength(0) // nothing is sent before confirming
    await userEvent.click(within(dialog).getByRole('button', { name: 'Yes, accept' }))
    await waitFor(() => expect(respond.calls).toHaveLength(1))
    expect(respond.calls[0].body).toEqual({ decision: 'ACCEPT' })
    expect(respond.calls[0].url).toContain(encodeURIComponent(proposal.proposalId))
    expect(await screen.findByText('Thanks. Your answer was recorded.')).toBeInTheDocument()
  })

  it('tells a participant when nothing is asked of them', async () => {
    server.use(http.get(`${API}/exchanges/ex-1/resolution/my-proposals`, () => HttpResponse.json({ proposals: [] })))
    renderWorkspace(view({ isOrganizer: false }), 'resolution')
    expect(await screen.findByRole('heading', { name: 'No requests for you' })).toBeInTheDocument()
  })

  it('shows the organizer only the read-only aggregate summary', async () => {
    server.use(http.get(`${API}/exchanges/ex-1/resolution`, () => HttpResponse.json(summary)))
    renderWorkspace(view({ participantId: null, participationStatus: null }), 'resolution')

    const card = await screen.findByTestId('resolution-summary')
    expect(within(card).getByRole('heading', { name: 'Cycle 1 · Resolution Round 2' })).toBeInTheDocument()
    expect(within(card).getByText('Dismissal Risk: MEDIUM')).toBeInTheDocument()
    expect(within(card).getByText('3 found')).toBeInTheDocument()
    expect(within(card).getByText('0 accepted · 0 declined · 1 pending')).toBeInTheDocument()
    expect(within(card).queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByTestId('my-proposals')).not.toBeInTheDocument()
    expect(screen.queryByText('Chirag Mehta')).not.toBeInTheDocument()
  })

  it('stacks both sections for an organizer who participates', async () => {
    server.use(
      http.get(`${API}/exchanges/ex-1/resolution`, () => HttpResponse.json(summary)),
      http.get(`${API}/exchanges/ex-1/resolution/my-proposals`, () => HttpResponse.json({ proposals: [proposal] })),
    )
    renderWorkspace(view({}), 'resolution')
    expect(await screen.findByTestId('my-proposals')).toBeInTheDocument()
    expect(await screen.findByTestId('resolution-summary')).toBeInTheDocument()
  })
})
