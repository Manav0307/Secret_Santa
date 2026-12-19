import { useMemo, useState, type FormEvent } from 'react'
import { friendlyMessage, isApiError } from '../../api/errors'
import { useDeleteAccount, useUpdateMe } from '../../api/me'
import type { Me, PatchMeBody } from '../../api/types'
import { useAuth } from '../../auth/context'
import { LIMITS } from '../../config'
import { timeZoneOptions } from '../../lib/timezones'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CheckboxCard, SelectField, TextField } from '../ui/Field'
import { Modal } from '../ui/Modal'
import { useToast } from '../ui/toast'

export const DELETION_NOTICE = 'Your account and personal data are being deleted.'

/** "Profile & Timezone Settings" (sample 2) with account deletion (§3.1). Mount it only while open. */
export function ProfileModal({ me, onClose }: { me: Me; onClose: () => void }) {
  const [view, setView] = useState<'profile' | 'delete'>('profile')
  return view === 'profile' ? (
    <ProfileForm me={me} onClose={onClose} onDelete={() => setView('delete')} />
  ) : (
    <DeleteAccountDialog onCancel={() => setView('profile')} />
  )
}

function ProfileForm({ me, onClose, onDelete }: { me: Me; onClose: () => void; onDelete: () => void }) {
  const [displayName, setDisplayName] = useState(me.displayName)
  const [timezone, setTimezone] = useState(me.timezone)
  const [emailNotifications, setEmailNotifications] = useState(me.emailNotifications)
  const [nameError, setNameError] = useState<string | null>(null)
  const update = useUpdateMe()
  const toast = useToast()
  const zones = useMemo(() => timeZoneOptions([me.timezone]), [me.timezone])

  function submit(e: FormEvent) {
    e.preventDefault()
    const name = displayName.trim()
    if (!name) return setNameError('Enter a display name.')
    if (name.length > LIMITS.displayNameMax) return setNameError(`Use at most ${LIMITS.displayNameMax} characters.`)
    setNameError(null)

    const body: PatchMeBody = {}
    if (name !== me.displayName) body.displayName = name
    if (timezone !== me.timezone) body.timezone = timezone
    if (emailNotifications !== me.emailNotifications) body.emailNotifications = emailNotifications
    if (Object.keys(body).length === 0) return onClose()

    update.mutate(body, {
      onSuccess: () => {
        toast.show('Profile saved.', 'success')
        onClose()
      },
    })
  }

  const serverFieldError = update.error && isApiError(update.error, 'VALIDATION_ERROR') ? update.error.fieldErrors : []

  return (
    <Modal open title="Profile & Timezone Settings" onClose={onClose} dismissible={!update.isPending}>
      <form id="profile-form" onSubmit={submit} className="flex flex-col gap-gutter-md" noValidate>
        {update.isError && serverFieldError.length === 0 ? (
          <Alert variant="error">{friendlyMessage(update.error)}</Alert>
        ) : null}
        <TextField
          label="Display name"
          value={displayName}
          onChange={(e) => setDisplayName(e.target.value)}
          maxLength={LIMITS.displayNameMax}
          autoComplete="name"
          hint="Updates across all active exchanges you belong to."
          error={nameError ?? serverFieldError.find((f) => f.field === 'displayName')?.message ?? null}
          data-autofocus
        />
        <SelectField
          label="Preferred timezone"
          value={timezone}
          onChange={(e) => setTimezone(e.target.value)}
          hint="Dates and deadlines are shown in this timezone."
          error={serverFieldError.find((f) => f.field === 'timezone')?.message ?? null}
        >
          {zones.map((z) => (
            <option key={z.value} value={z.value}>
              {z.label}
            </option>
          ))}
        </SelectField>
        <CheckboxCard
          label="Email notifications"
          description="Receive draw, consent, and deadline alerts via email."
          checked={emailNotifications}
          onChange={(e) => setEmailNotifications(e.target.checked)}
        />
        <div className="flex flex-col-reverse gap-gutter-md border-t border-light-outline-variant pt-gutter-md sm:flex-row sm:items-center sm:justify-between">
          <button
            type="button"
            onClick={onDelete}
            className="self-start font-label text-label-lg text-light-error hover:underline"
          >
            Delete account
          </button>
          <div className="flex items-center gap-gutter-sm">
            <Button variant="outline" onClick={onClose} disabled={update.isPending}>
              Cancel
            </Button>
            <Button type="submit" loading={update.isPending}>
              Save Changes
            </Button>
          </div>
        </div>
      </form>
    </Modal>
  )
}

function DeleteAccountDialog({ onCancel }: { onCancel: () => void }) {
  const remove = useDeleteAccount()
  const { signOut } = useAuth()

  function confirm() {
    remove.mutate(undefined, {
      onSuccess: (res) => void signOut(res.message ?? DELETION_NOTICE),
    })
  }

  return (
    <ConfirmDialog
      open
      danger
      title="Delete your account?"
      confirmLabel="Delete account"
      typeToConfirm="DELETE"
      busy={remove.isPending}
      onConfirm={confirm}
      onCancel={onCancel}
    >
      <p>
        This withdraws you from exchanges that are still open, then erases your profile, wishlists and
        restrictions and deletes your login. It cannot be undone.
      </p>
      {remove.isError ? (
        <Alert variant={isApiError(remove.error, 'ACCOUNT_IN_USE') ? 'warning' : 'error'}>
          {friendlyMessage(remove.error)}
        </Alert>
      ) : null}
    </ConfirmDialog>
  )
}
