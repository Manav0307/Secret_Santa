import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { AuditEntry, Incident } from '../../api/types'
import { iso, makeView } from '../../test/fixtures'
import { API, server } from '../../test/server'
import { recorder, renderWorkspace } from '../../test/workspace'

const incident: Incident = {
  incidentId: 'inc1',
  type: 'GIFT_PROBLEM',
  description: 'My parcel is delayed until the 27th.',
  status: 'open',
  organizerNote: null,
  createdAt: iso(-2),
  updatedAt: iso(-2),
  reporter: { participantId: 'p-r', displayName: 'Rahul Verma' },
}

const entry = (n: number, eventType = 'PARTICIPANT_JOINED'): AuditEntry => ({
  id: `a${n}`,
  eventType,
  actorName: `Person ${n}`,
  metadata: {},
  createdAt: iso(-n),
})

describe('incidents & audit tab', () => {
  it('lets an active participant report an issue', async () => {
    const post = recorder()
    let list: Incident[] = []
    server.use(
      http.get(`${API}/exchanges/ex-1/incidents`, () => HttpResponse.json({ incidents: list })),
      http.post(`${API}/exchanges/ex-1/incidents`, async ({ request }) => {
        await post.record(request)
        list = [{ ...incident, type: 'CANT_PARTICIPATE', reporter: undefined }]
        return HttpResponse.json(list[0], { status: 201 })
      }),
    )
    renderWorkspace(makeView({ status: 'FINALIZED', viewer: { isOrganizer: false } }), 'incidents')

    expect(await screen.findByText('No open incidents')).toBeInTheDocument()
    expect(screen.queryByText('Non-Sensitive Audit Trail')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Submit Incident Report' }))
    expect(await screen.findByText('Describe the situation for the organizer.')).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Description'), 'Family emergency, travelling.')
    await userEvent.click(screen.getByRole('button', { name: 'Submit Incident Report' }))
    expect(await screen.findByText('Report sent. The organizer has been notified.')).toBeInTheDocument()
    expect(post.calls[0].body).toEqual({ type: 'CANT_PARTICIPATE', description: 'Family emergency, travelling.' })
    expect(await screen.findByText('My reports (1 open)')).toBeInTheDocument()
  })

  it('lets the organizer resolve an incident with a note and page through the audit trail', async () => {
    const patch = recorder()
    server.use(
      http.get(`${API}/exchanges/ex-1/incidents`, () => HttpResponse.json({ incidents: [incident] })),
      http.patch(`${API}/exchanges/ex-1/incidents/inc1`, async ({ request }) => {
        await patch.record(request)
        return HttpResponse.json({ ...incident, status: 'resolved', organizerNote: 'Fine, bring it later.' })
      }),
      http.get(`${API}/exchanges/ex-1/audit`, ({ request }) => {
        const cursor = new URL(request.url).searchParams.get('cursor')
        return cursor
          ? HttpResponse.json({ items: [entry(3, 'EXCHANGE_CREATED')], nextCursor: null })
          : HttpResponse.json({ items: [entry(1), entry(2)], nextCursor: 'c2' })
      }),
    )
    renderWorkspace(makeView({ status: 'FINALIZED', viewer: { participantId: null, participationStatus: null } }), 'incidents')

    expect(await screen.findByText('My parcel is delayed until the 27th.')).toBeInTheDocument()
    expect(screen.getByText(/Rahul Verma ·/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Submit Incident Report' })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Resolve' }))
    const dialog = await screen.findByRole('dialog', { name: 'Resolve incident' })
    await userEvent.type(within(dialog).getByLabelText(/Note to the reporter/), 'Fine, bring it later.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Mark resolved' }))
    expect(await screen.findByText('Incident resolved.')).toBeInTheDocument()
    expect(patch.calls[0].body).toEqual({ status: 'resolved', organizerNote: 'Fine, bring it later.' })

    expect(await screen.findByText('Person 1 joined')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: /TIMESTAMP \(IST\)/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('Exchange created by Person 3')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument())
  })

  it('shows only the audit trail to the organizer before finalization', async () => {
    server.use(http.get(`${API}/exchanges/ex-1/audit`, () => HttpResponse.json({ items: [], nextCursor: null })))
    renderWorkspace(makeView({ status: 'PLANNING' }), 'incidents')
    expect(await screen.findByText('Non-Sensitive Audit Trail')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Audit Trail' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByText('Emergency Incident Report')).not.toBeInTheDocument()
    expect(await screen.findByText('No events yet.')).toBeInTheDocument()
  })
})
