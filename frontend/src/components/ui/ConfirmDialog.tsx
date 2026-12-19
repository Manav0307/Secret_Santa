import { useState, type ReactNode } from 'react'
import { Button } from './Button'
import { TextField } from './Field'
import { Modal } from './Modal'

export interface ConfirmDialogProps {
  open: boolean
  title: ReactNode
  children: ReactNode
  confirmLabel: string
  onConfirm: () => void
  onCancel: () => void
  danger?: boolean
  busy?: boolean
  /** When set, the user must type this word before confirming (e.g. "DELETE"). */
  typeToConfirm?: string
}

export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  onConfirm,
  onCancel,
  danger = false,
  busy = false,
  typeToConfirm,
}: ConfirmDialogProps) {
  const [typed, setTyped] = useState('')
  const blocked = typeToConfirm !== undefined && typed.trim() !== typeToConfirm

  function close() {
    setTyped('')
    onCancel()
  }

  return (
    <Modal
      open={open}
      title={title}
      onClose={close}
      dismissible={!busy}
      footer={
        <>
          <Button variant="outline" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={danger ? 'danger' : 'primary'}
            onClick={onConfirm}
            loading={busy}
            disabled={blocked}
            data-autofocus={typeToConfirm ? undefined : true}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-gutter-md font-body text-body-md text-light-on-surface">
        {children}
        {typeToConfirm ? (
          <TextField
            label={`Type ${typeToConfirm} to confirm`}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            autoComplete="off"
            data-autofocus
          />
        ) : null}
      </div>
    </Modal>
  )
}
