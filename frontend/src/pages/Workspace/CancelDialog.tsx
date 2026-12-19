import { useState } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { ExchangeView } from '../../api/types'
import { useCancelExchange } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextAreaField } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { useToast } from '../../components/ui/toast'

/** Cancel Exchange (§3.2): a reason is required once assignments are locked (FINALIZED). */
export function CancelDialog({ view, onClose }: { view: ExchangeView; onClose: () => void }) {
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)
  const cancel = useCancelExchange(view.id)
  const toast = useToast()
  const finalized = view.status === 'FINALIZED'
  const trimmed = reason.trim()
  const error =
    reason.length > 500
      ? 'Use at most 500 characters.'
      : finalized && touched && !trimmed
        ? 'Give a reason for cancelling a finalized exchange.'
        : null

  function submit() {
    setTouched(true)
    if (reason.length > 500 || (finalized && !trimmed)) return
    cancel.mutate(trimmed || null, {
      onSuccess: () => {
        toast.show('The exchange was cancelled. Everyone has been notified.', 'success')
        onClose()
      },
    })
  }

  return (
    <Modal
      open
      title="Cancel this exchange?"
      onClose={onClose}
      dismissible={!cancel.isPending}
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={cancel.isPending}>
            Keep exchange
          </Button>
          <Button variant="danger" onClick={submit} loading={cancel.isPending}>
            Cancel exchange
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-gutter-md font-body text-body-md text-light-on-surface">
        {finalized ? (
          <Alert variant="warning" bold>
            Assignments are locked, so participants may already have bought gifts. Everyone is told not to purchase or
            dispatch anything more. This can't be undone.
          </Alert>
        ) : (
          <p>Everyone in the exchange is notified and the draw is discarded. This can't be undone.</p>
        )}
        <TextAreaField
          label={finalized ? 'Reason (required)' : 'Reason (optional)'}
          hint="Kept with the exchange's record."
          rows={3}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          onBlur={() => setTouched(true)}
          error={error}
          required={finalized}
        />
        {cancel.isError ? <Alert variant="error">{friendlyMessage(cancel.error)}</Alert> : null}
      </div>
    </Modal>
  )
}
