import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { CreateExchangeBody } from '../api/types'
import { ME, renderWithProviders } from '../test/render'
import { API, server } from '../test/server'
import { CreateExchangePage } from './CreateExchangePage'

function renderCreate() {
  const me = { ...ME, timezone: 'Asia/Kolkata' }
  server.use(http.get(`${API}/me`, () => HttpResponse.json(me)))
  return renderWithProviders(<CreateExchangePage />, {
    me,
    route: '/create',
    path: '/create',
    extraRoutes: <Route path="/exchanges/:id" element={<p>workspace opened</p>} />,
  })
}

describe('CreateExchangePage', () => {
  it('has the sample sections and a live preview that starts valid', async () => {
    renderCreate()
    expect(screen.getByRole('heading', { name: '1. Exchange Details' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '2. Phase Schedule & Deadlines' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '3. Group Rules & Participation' })).toBeInTheDocument()
    expect(screen.getByText('3 (fixed)')).toBeInTheDocument()
    expect(screen.getByLabelText(/I am also participating in this exchange/)).toBeChecked()
    const preview = screen.getByRole('complementary', { name: 'Schedule Preview' })
    expect(within(preview).getByText(/^Closes .* IST$/)).toBeInTheDocument()
    expect(within(preview).getByText(/All schedule rules satisfied/)).toBeInTheDocument()
    // VITE_STAGE=dev in tests: the fast minimums are announced
    expect(screen.getByText(/Dev mode: short durations/)).toBeInTheDocument()
  })

  it('shows inline errors and does not submit an invalid form', async () => {
    let posted = false
    server.use(
      http.post(`${API}/exchanges`, () => {
        posted = true
        return HttpResponse.json({})
      }),
    )
    renderCreate()
    await userEvent.type(screen.getByLabelText('Budget min'), '2000')
    await userEvent.type(screen.getByLabelText('Budget max'), '1000')
    await userEvent.clear(screen.getByLabelText('Max participants'))
    await userEvent.type(screen.getByLabelText('Max participants'), '2')
    await userEvent.click(screen.getByRole('button', { name: /Create Exchange & Get Invite/ }))

    expect(screen.getByText('Please fix the highlighted fields.')).toBeInTheDocument()
    expect(screen.getByText('Give the exchange a name.')).toBeInTheDocument()
    expect(screen.getByText('The maximum must not be lower than the minimum.')).toBeInTheDocument()
    expect(screen.getByLabelText('Max participants')).toHaveAttribute('aria-invalid', 'true')
    expect(posted).toBe(false)
  })

  it('warns in the preview when the exchange date is too early', async () => {
    renderCreate()
    fireEvent.change(screen.getByLabelText('Gift-exchange date & time'), { target: { value: '2020-01-01T10:00' } })
    expect(await screen.findByText(/Some schedule rules aren't met yet/)).toBeInTheDocument()
    expect(screen.getByText(/after planning ends\.$/, { selector: '[role="alert"]' })).toBeInTheDocument()
  })

  it('creates the exchange and opens its workspace', async () => {
    let body: CreateExchangeBody | null = null
    server.use(
      http.post(`${API}/exchanges`, async ({ request }) => {
        body = (await request.json()) as CreateExchangeBody
        return HttpResponse.json(
          {
            id: 'ex-new',
            status: 'REGISTRATION',
            version: 1,
            participantId: 'p1',
            inviteCode: 'abc',
            inviteUrl: 'http://localhost:5173/join/abc',
            deadlines: {},
            warnings: [],
          },
          { status: 201 },
        )
      }),
    )
    renderCreate()
    await userEvent.type(screen.getByLabelText('Exchange name'), 'PDEU Friends Christmas Exchange')
    await userEvent.type(screen.getByLabelText('Budget min'), '500')
    await userEvent.type(screen.getByLabelText('Budget max'), '1000')
    await userEvent.selectOptions(screen.getByLabelText('Currency'), 'USD')
    await userEvent.click(screen.getByLabelText(/I am also participating in this exchange/))
    fireEvent.change(screen.getByLabelText('Gift-exchange date & time'), {
      target: { value: localIn('Asia/Kolkata', 14) },
    })
    await userEvent.click(screen.getByRole('button', { name: /Create Exchange & Get Invite/ }))

    expect(await screen.findByText('workspace opened')).toBeInTheDocument()
    expect(body).toMatchObject({
      name: 'PDEU Friends Christmas Exchange',
      budgetMin: 500,
      budgetMax: 1000,
      currency: 'USD',
      timezone: 'Asia/Kolkata',
      schedule: { registrationDurationHours: 120, planningDurationHours: 96, drawAutoStartHours: 24 },
      maxParticipants: 50,
      consentWindowHours: 24,
      organizerParticipates: false,
    })
  })

  it('shows the limit message from the server', async () => {
    server.use(
      http.post(`${API}/exchanges`, () =>
        HttpResponse.json(
          { error: { code: 'USER_LIMIT_REACHED', message: 'You can organize at most 10 active exchanges.', details: {} } },
          { status: 409 },
        ),
      ),
    )
    renderCreate()
    await userEvent.type(screen.getByLabelText('Exchange name'), 'One too many')
    await userEvent.click(screen.getByRole('button', { name: /Create Exchange & Get Invite/ }))
    expect(await screen.findByText('You can organize at most 10 active exchanges.')).toBeInTheDocument()
  })

  it('puts server validation messages on the matching fields', async () => {
    server.use(
      http.post(`${API}/exchanges`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'VALIDATION_ERROR',
              message: 'The schedule is invalid.',
              details: [{ field: 'schedule.exchangeAt', message: 'must be at least 72 h after the planning deadline' }],
            },
          },
          { status: 400 },
        ),
      ),
    )
    renderCreate()
    await userEvent.type(screen.getByLabelText('Exchange name'), 'Server says no')
    await userEvent.click(screen.getByRole('button', { name: /Create Exchange & Get Invite/ }))
    await waitFor(() =>
      expect(screen.getByLabelText('Gift-exchange date & time')).toHaveAccessibleDescription(
        'Must be at least 72 h after the planning deadline.',
      ),
    )
  })
})

/** A datetime-local value `days` from now in a zone. */
function localIn(timeZone: string, days: number): string {
  const d = new Date(Date.now() + days * 86_400_000)
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    })
      .formatToParts(d)
      .map((p) => [p.type, p.value]),
  )
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`
}
