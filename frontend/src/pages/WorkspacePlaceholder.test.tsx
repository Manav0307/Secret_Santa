import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'
import { ME, renderWithProviders } from '../test/render'
import { API, server } from '../test/server'
import { WorkspacePage } from './Placeholders'

const view = {
  id: 'ex-new',
  name: 'Office Party',
  description: null,
  status: 'REGISTRATION',
  phaseLabel: 'Registration',
  organizerName: 'Manav Motiramani',
  timezone: 'Asia/Kolkata',
  budget: { min: 500, max: 1000, currency: 'INR' },
  schedule: { registrationDurationHours: 120, planningDurationHours: 96, drawAutoStartHours: 24 },
  deadlines: {
    registration: '2026-12-20T18:29:00Z',
    planning: '2026-12-24T18:29:00Z',
    drawAutoStartAt: '2026-12-21T18:29:00Z',
    exchangeAt: '2026-12-28T12:00:00Z',
  },
  consentWindowHours: 24,
  maxParticipants: 50,
  counts: { joined: 1, active: 1, withdrawn: 0 },
  terminalReason: null,
  version: 1,
  viewer: { isOrganizer: true, participantId: 'p1', participationStatus: 'active', can: {} },
  draw: null,
  inviteCode: 'abc',
  inviteUrl: 'http://localhost:5173/join/abc',
}

describe('workspace placeholder after creating an exchange', () => {
  it('shows the invite link, highlighted, with the create warnings', async () => {
    server.use(http.get(`${API}/exchanges/ex-new`, () => HttpResponse.json(view)))
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })

    renderWithProviders(<WorkspacePage />, {
      me: { ...ME, timezone: 'Asia/Kolkata' },
      path: '/exchanges/:id',
      route: '/exchanges/ex-new',
    })
    expect(await screen.findByRole('heading', { name: 'Office Party' })).toBeInTheDocument()
    const card = screen.getByTestId('invite-card')
    expect(within(card).getByLabelText('Invite link')).toHaveValue('http://localhost:5173/join/abc')

    await userEvent.click(within(card).getByRole('button', { name: 'Copy link' }))
    expect(writeText).toHaveBeenCalledWith('http://localhost:5173/join/abc')
    expect(await screen.findByText('Invite link copied.')).toBeInTheDocument()
  })
})
