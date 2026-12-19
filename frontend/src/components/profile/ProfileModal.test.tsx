import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'
import type { PatchMeBody } from '../../api/types'
import { ME, renderWithProviders } from '../../test/render'
import { API, server } from '../../test/server'
import { DELETION_NOTICE, ProfileModal } from './ProfileModal'

const me = { ...ME, timezone: 'Asia/Kolkata' }

function renderModal() {
  const onClose = vi.fn()
  const utils = renderWithProviders(<ProfileModal me={me} onClose={onClose} />)
  return { ...utils, onClose }
}

describe('ProfileModal', () => {
  it('starts from my current settings', () => {
    renderModal()
    expect(screen.getByLabelText('Display name')).toHaveValue('Manav Motiramani')
    expect(screen.getByLabelText('Preferred timezone')).toHaveValue('Asia/Kolkata')
    expect(screen.getByRole('option', { name: 'Asia/Kolkata (UTC+05:30)' })).toBeInTheDocument()
    expect(screen.getByLabelText(/Email notifications/)).toBeChecked()
  })

  it('sends only the fields that changed', async () => {
    let body: PatchMeBody | null = null
    server.use(
      http.patch(`${API}/me`, async ({ request }) => {
        body = (await request.json()) as PatchMeBody
        return HttpResponse.json({ ...me, ...body })
      }),
    )
    const { onClose, queryClient } = renderModal()
    await userEvent.clear(screen.getByLabelText('Display name'))
    await userEvent.type(screen.getByLabelText('Display name'), 'Robert Evans')
    await userEvent.selectOptions(screen.getByLabelText('Preferred timezone'), 'Europe/London')
    await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }))

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(body).toEqual({ displayName: 'Robert Evans', timezone: 'Europe/London' })
    expect(queryClient.getQueryData(['me'])).toMatchObject({ displayName: 'Robert Evans', timezone: 'Europe/London' })
    expect(await screen.findByText('Profile saved.')).toBeInTheDocument()
  })

  it('closes without a request when nothing changed, and checks the name', async () => {
    const { onClose } = renderModal()
    await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(onClose).toHaveBeenCalledTimes(1)

    await userEvent.clear(screen.getByLabelText('Display name'))
    await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByText('Enter a display name.')).toBeInTheDocument()
  })

  it('explains why the account cannot be deleted yet (409)', async () => {
    server.use(
      http.delete(`${API}/me`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'ACCOUNT_IN_USE',
              message: 'You organize an exchange that is still running. Cancel it first.',
              details: {},
            },
          },
          { status: 409 },
        ),
      ),
    )
    const { auth } = renderModal()
    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }))
    const confirm = screen.getByRole('button', { name: 'Delete account' })
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'DELETE')
    await userEvent.click(confirm)
    expect(await screen.findByText('You organize an exchange that is still running. Cancel it first.')).toBeInTheDocument()
    expect(auth.signOut).not.toHaveBeenCalled()
  })

  it('signs out with a notice once deletion is scheduled (202)', async () => {
    server.use(
      http.delete(`${API}/me`, () =>
        HttpResponse.json({ status: 'deletion_scheduled', message: DELETION_NOTICE }, { status: 202 }),
      ),
    )
    const { auth } = renderModal()
    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }))
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'DELETE')
    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }))
    await waitFor(() => expect(auth.signOut).toHaveBeenCalledWith(DELETION_NOTICE))
  })

  it('goes back to the profile from the delete dialog', async () => {
    renderModal()
    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('dialog', { name: 'Profile & Timezone Settings' })).toBeInTheDocument()
  })
})
