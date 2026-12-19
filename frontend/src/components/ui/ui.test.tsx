import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { EXCHANGE_STATUSES } from '../../api/types'
import { makeAccents } from '../layout/festiveAccents'
import { FestiveBackground } from '../layout/FestiveBackground'
import { RoleBadge, StatusBadge } from './Badges'
import { Button } from './Button'
import { ConfirmDialog } from './ConfirmDialog'
import { PasswordField, TextField } from './Field'
import { Modal } from './Modal'
import { roleLabel, STATUS_STYLES } from './styles'
import { Tabs } from './Tabs'

describe('StatusBadge', () => {
  it('has a label and colour for all 8 exchange statuses', () => {
    expect(Object.keys(STATUS_STYLES).sort()).toEqual([...EXCHANGE_STATUSES].sort())
    for (const status of EXCHANGE_STATUSES) {
      const { unmount } = render(<StatusBadge status={status} />)
      const badge = screen.getByText(STATUS_STYLES[status].label).closest('[data-status]')
      expect(badge).toHaveAttribute('data-status', status)
      expect(badge?.className).toContain(STATUS_STYLES[status].className.split(' ')[0])
      unmount()
    }
  })

  it('uses the sample colours for the key phases', () => {
    expect(STATUS_STYLES.DRAW_READY.className).toContain('bg-gold-container')
    expect(STATUS_STYLES.RESOLUTION_PENDING.className).toContain('bg-warning-container')
    expect(STATUS_STYLES.RESOLUTION_PENDING.pulse).toBe(true)
    expect(STATUS_STYLES.FINALIZED.className).toContain('bg-success-container')
    expect(STATUS_STYLES.DISMISSED.className).toContain('bg-light-error-container')
  })
})

describe('RoleBadge', () => {
  it.each([
    ['organizer', true, 'Organizer & Participant'],
    ['organizer', false, 'Organizer'],
    ['participant', false, 'Participant'],
  ] as const)('%s (participates: %s) -> %s', (role, also, label) => {
    expect(roleLabel(role, also)).toBe(label)
    render(<RoleBadge role={role} alsoParticipates={also} />)
    expect(screen.getByText(label)).toBeInTheDocument()
  })
})

describe('Button', () => {
  it('is disabled and busy while loading', async () => {
    const onClick = vi.fn()
    render(
      <Button loading onClick={onClick}>
        Save
      </Button>,
    )
    const button = screen.getByRole('button', { name: /save/i })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    await userEvent.click(button)
    expect(onClick).not.toHaveBeenCalled()
  })
})

describe('Fields', () => {
  it('links the label, hint and error to the input', () => {
    const { rerender } = render(<TextField label="Exchange name" hint="Shown to everyone" />)
    const input = screen.getByLabelText('Exchange name')
    expect(input).toHaveAccessibleDescription('Shown to everyone')
    rerender(<TextField label="Exchange name" hint="Shown to everyone" error="Required" />)
    expect(screen.getByLabelText('Exchange name')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Exchange name')).toHaveAccessibleDescription('Required')
  })

  it('toggles password visibility', async () => {
    render(<PasswordField label="Password" defaultValue="secret" />)
    const input = screen.getByLabelText('Password')
    expect(input).toHaveAttribute('type', 'password')
    await userEvent.click(screen.getByRole('button', { name: 'Show password' }))
    expect(input).toHaveAttribute('type', 'text')
    await userEvent.click(screen.getByRole('button', { name: 'Hide password' }))
    expect(input).toHaveAttribute('type', 'password')
  })
})

function ModalHarness({ onClose }: { onClose: () => void }) {
  return (
    <Modal open title="Settings" onClose={onClose} footer={<button type="button">Save</button>}>
      <input aria-label="Name" />
    </Modal>
  )
}

describe('Modal', () => {
  it('is a labelled dialog that takes focus and closes on Escape', async () => {
    const onClose = vi.fn()
    render(<ModalHarness onClose={onClose} />)
    const dialog = screen.getByRole('dialog', { name: 'Settings' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('keeps Tab inside the dialog', async () => {
    render(<ModalHarness onClose={() => {}} />)
    const close = screen.getByRole('button', { name: 'Close' })
    const save = screen.getByRole('button', { name: 'Save' })
    expect(close).toHaveFocus()
    await userEvent.tab()
    expect(screen.getByLabelText('Name')).toHaveFocus()
    await userEvent.tab()
    expect(save).toHaveFocus()
    await userEvent.tab()
    expect(close).toHaveFocus()
    await userEvent.tab({ shift: true })
    expect(save).toHaveFocus()
  })

  it('renders nothing when closed', () => {
    render(
      <Modal open={false} title="Hidden" onClose={() => {}}>
        x
      </Modal>,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('ConfirmDialog', () => {
  it('requires the typed word before confirming', async () => {
    const onConfirm = vi.fn()
    render(
      <ConfirmDialog open title="Delete account?" confirmLabel="Delete" danger typeToConfirm="DELETE" onConfirm={onConfirm} onCancel={() => {}}>
        This cannot be undone.
      </ConfirmDialog>,
    )
    const confirm = screen.getByRole('button', { name: 'Delete' })
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'DELETE')
    expect(confirm).toBeEnabled()
    await userEvent.click(confirm)
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })

  it('cancels', async () => {
    const onCancel = vi.fn()
    render(
      <ConfirmDialog open title="Withdraw?" confirmLabel="Withdraw" onConfirm={() => {}} onCancel={onCancel}>
        Sure?
      </ConfirmDialog>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalledTimes(1)
  })
})

function TabsHarness() {
  const [tab, setTab] = useState('overview')
  return (
    <Tabs
      label="Workspace"
      value={tab}
      onChange={setTab}
      items={[
        { id: 'overview', label: 'Overview', icon: 'dashboard' },
        { id: 'wishlist', label: 'My Wishlist' },
        { id: 'restrictions', label: 'My Restrictions' },
      ]}
    >
      <p>Panel: {tab}</p>
    </Tabs>
  )
}

describe('Tabs', () => {
  it('switches with clicks and arrow keys, wrapping around', async () => {
    render(<TabsHarness />)
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('tab', { name: 'My Wishlist' }))
    expect(screen.getByText('Panel: wishlist')).toBeInTheDocument()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'My Restrictions' })).toHaveFocus()
    expect(screen.getByText('Panel: restrictions')).toBeInTheDocument()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByText('Panel: overview')).toBeInTheDocument()
    await userEvent.keyboard('{End}')
    expect(screen.getByText('Panel: restrictions')).toBeInTheDocument()
    expect(screen.getByRole('tabpanel')).toHaveAccessibleName('My Restrictions')
  })
})

describe('FestiveBackground', () => {
  it('matches the samples: 28 flakes, 16 twinkles, 48 dots', () => {
    const accents = makeAccents()
    expect(accents.filter((a) => a.kind === 'flake')).toHaveLength(28)
    expect(accents.filter((a) => a.kind === 'twinkle')).toHaveLength(16)
    expect(accents.filter((a) => a.kind === 'dot')).toHaveLength(48)
  })

  it('is hidden from screen readers and ignores the pointer', () => {
    render(<FestiveBackground />)
    const layer = screen.getByTestId('festive-bg')
    expect(layer).toHaveAttribute('aria-hidden', 'true')
    expect(layer.className).toContain('pointer-events-none')
    expect(layer.children).toHaveLength(92)
  })
})
