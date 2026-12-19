import { useState } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { ExchangeView } from '../../api/types'
import { useWithdraw } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextAreaField } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { useToast } from '../../components/ui/toast'

const PLANNING = ['PLANNING', 'DRAW_READY', 'RESOLUTION_PENDING']

/** "Withdraw from Exchange" with its confirm dialog (§3.3). Shown only when `can.withdraw`. */
export function WithdrawButton({ view, fullWidth = false }: { view: ExchangeView; fullWidth?: boolean }) {
  const [open, setOpen] = useState(false)
  if (!view.viewer.can.withdraw) return null
  return (
    <>
      <Button variant="danger" icon="logout" fullWidth={fullWidth} onClick={() => setOpen(true)}>
        Withdraw from Exchange
      </Button>
      {open ? <WithdrawDialog view={view} onClose={() => setOpen(false)} /> : null}
    </>
  )
}

function WithdrawDialog({ view, onClose }: { view: ExchangeView; onClose: () => void }) {
  const [reason, setReason] = useState('')
  const withdraw = useWithdraw(view.id)
  const toast = useToast()
  const planning = PLANNING.includes(view.status)
  const tooLong = reason.length > 500

  function submit() {
    if (tooLong) return
    withdraw.mutate(reason.trim() || null, {
      onSuccess: (result) => {
        toast.show(result.message ?? "You've withdrawn from this exchange.", 'success')
        onClose()
      },
    })
  }

  return (
    <Modal
      open
      title="Withdraw from this exchange?"
      onClose={onClose}
      dismissible={!withdraw.isPending}
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={withdraw.isPending}>
            Stay in
          </Button>
          <Button variant="danger" onClick={submit} loading={withdraw.isPending} disabled={tooLong}>
            Withdraw
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-gutter-md font-body text-body-md text-light-on-surface">
        {planning ? (
          <Alert variant="warning">
            The draw has already been made. Withdrawing now triggers a redraw for everyone else, and you can't rejoin.
          </Alert>
        ) : (
          <p>You'll leave the draw. While registration is open you can rejoin with the invite link.</p>
        )}
        <TextAreaField
          label="Reason (optional)"
          rows={3}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          error={tooLong ? 'Use at most 500 characters.' : null}
        />
        {withdraw.isError ? <Alert variant="error">{friendlyMessage(withdraw.error)}</Alert> : null}
      </div>
    </Modal>
  )
}
