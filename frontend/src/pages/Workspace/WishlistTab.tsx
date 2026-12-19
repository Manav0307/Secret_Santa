import { useState, type FormEvent } from 'react'
import { friendlyMessage, isApiError } from '../../api/errors'
import type { WishItem, Wishlist } from '../../api/types'
import { useSaveWishlist, useWishlist } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Skeleton } from '../../components/ui/Feedback'
import { SelectField, TextAreaField, TextField } from '../../components/ui/Field'
import { Icon } from '../../components/ui/Icon'
import { useToast } from '../../components/ui/toast'
import {
  draftFromItem,
  EMPTY_DRAFT,
  PRIORITIES,
  validateItem,
  wishlistBody,
  wishlistChanged,
  WISHLIST_LIMITS,
  type ItemDraft,
  type ItemErrors,
  type WishlistState,
} from '../../features/workspace/wishlist'
import { formatMoney } from '../../lib/format'
import { cn } from '../../lib/cn'
import { linkHost, safeExternalUrl } from '../../lib/links'
import type { TabProps } from './types'

/** My Wishlist (§3.4): note + up to 25 items, saved with one PUT. */
export function WishlistTab({ view }: TabProps) {
  const wishlist = useWishlist(view.id)
  const currency = view.budget.currency ?? 'INR'
  if (wishlist.isPending) return <Skeleton className="h-64 rounded-md bg-light-surface-container-lowest/70" />
  if (wishlist.isError) return <Alert variant="error">{friendlyMessage(wishlist.error)}</Alert>
  // Re-mount the editor whenever a new version is saved, so it starts from the stored list.
  return (
    <WishlistEditor
      key={wishlist.data.updatedAt ?? 'empty'}
      exchangeId={view.id}
      saved={wishlist.data}
      editable={view.viewer.can.editWishlist}
      currency={currency}
    />
  )
}

function toState(w: Wishlist): WishlistState {
  return { note: w.note ?? '', items: w.items }
}

function WishlistEditor({
  exchangeId,
  saved,
  editable,
  currency,
}: {
  exchangeId: string
  saved: Wishlist
  editable: boolean
  currency: string
}) {
  const [state, setState] = useState<WishlistState>(() => toState(saved))
  const [editing, setEditing] = useState<number | null>(null)
  const save = useSaveWishlist(exchangeId)
  const toast = useToast()
  const dirty = wishlistChanged(toState(saved), state)
  const full = state.items.length >= WISHLIST_LIMITS.items
  const noteTooLong = state.note.length > WISHLIST_LIMITS.note

  function upsert(item: WishItem) {
    setState((s) => {
      if (editing === null) return { ...s, items: [...s.items, item] }
      const items = s.items.map((it, i) => (i === editing ? { ...item, id: it.id } : it))
      return { ...s, items }
    })
    setEditing(null)
  }

  function removeAt(index: number) {
    setState((s) => ({ ...s, items: s.items.filter((_, i) => i !== index) }))
    if (editing === index) setEditing(null)
  }

  function submit() {
    if (noteTooLong) return
    save.mutate(wishlistBody(state), {
      onSuccess: () => toast.show('Wishlist saved.', 'success'),
    })
  }

  const saveError =
    save.isError && isApiError(save.error, 'VALIDATION_ERROR')
      ? 'Some items are not valid. Check the links (https:// only) and prices, then try again.'
      : save.isError
        ? friendlyMessage(save.error)
        : null

  return (
    <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
      <div className={cn('flex flex-col gap-gutter-md', editable ? 'lg:col-span-7' : 'lg:col-span-12')}>
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
          <h2 className="font-headline text-headline-md text-light-on-primary">
            My Wishlist (<span data-testid="wishlist-count">{state.items.length}</span> / {WISHLIST_LIMITS.items} items)
          </h2>
          <span className="font-body text-body-md text-light-on-primary-container">
            Visible only to your assigned Secret Santa
          </span>
        </div>

        {!editable ? (
          <Alert variant="info" icon="lock">
            The wishlist can't be changed any more.
          </Alert>
        ) : null}

        <Card className="gap-gutter-xs p-gutter-md">
          {editable ? (
            <TextAreaField
              label="Personal note (sizes, allergies, preferences)"
              rows={2}
              value={state.note}
              onChange={(e) => setState((s) => ({ ...s, note: e.target.value }))}
              error={noteTooLong ? `Use at most ${WISHLIST_LIMITS.note} characters.` : null}
            />
          ) : (
            <>
              <span className="font-label text-label-lg text-light-on-surface">Personal note</span>
              <p className="whitespace-pre-line font-body text-body-md text-light-on-surface-variant">
                {state.note || 'No note.'}
              </p>
            </>
          )}
        </Card>

        <ul className="flex flex-col gap-gutter-md" aria-label="Wishlist items">
          {state.items.length === 0 ? (
            <li className="rounded-md border border-dashed border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg text-center font-body text-body-md text-light-on-surface-variant">
              No items yet. {editable ? 'Add a few ideas so your Secret Santa knows what you like.' : ''}
            </li>
          ) : (
            state.items.map((item, index) => (
              <WishItemCard
                key={item.id ?? `new-${index}`}
                item={item}
                currency={currency}
                selected={editing === index}
                onEdit={editable ? () => setEditing(index) : undefined}
                onRemove={editable ? () => removeAt(index) : undefined}
              />
            ))
          )}
        </ul>

        {editable ? (
          <div className="sticky bottom-gutter-md z-10 flex flex-wrap items-center justify-between gap-gutter-sm rounded-md border border-gold/50 bg-light-surface-container-lowest p-gutter-md shadow-sm">
            <span
              role="status"
              className={cn(
                'inline-flex items-center gap-1 font-label text-label-lg',
                dirty ? 'text-warning' : 'text-light-on-surface-variant',
              )}
            >
              <Icon name={dirty ? 'edit_note' : 'cloud_done'} className="text-[18px]" />
              {dirty ? 'Unsaved changes' : 'All changes saved'}
            </span>
            <Button icon="save" onClick={submit} loading={save.isPending} disabled={!dirty || noteTooLong}>
              Save wishlist
            </Button>
            {saveError ? (
              <Alert variant="error" className="w-full">
                {saveError}
              </Alert>
            ) : null}
          </div>
        ) : null}
      </div>

      {editable ? (
        <aside className="lg:col-span-5">
          <ItemForm
            key={editing ?? 'new'}
            initial={editing === null ? EMPTY_DRAFT : draftFromItem(state.items[editing])}
            mode={editing === null ? 'add' : 'edit'}
            disabled={editing === null && full}
            currency={currency}
            onSubmit={upsert}
            onCancel={() => setEditing(null)}
          />
        </aside>
      ) : null}
    </div>
  )
}

function WishItemCard({
  item,
  currency,
  selected,
  onEdit,
  onRemove,
}: {
  item: WishItem
  currency: string
  selected: boolean
  onEdit?: () => void
  onRemove?: () => void
}) {
  const link = safeExternalUrl(item.url)
  return (
    <li
      className={cn(
        'flex items-start justify-between gap-gutter-md rounded-md border bg-light-surface-container-lowest p-gutter-md',
        selected ? 'border-gold ring-2 ring-gold/40' : 'border-light-outline-variant',
      )}
    >
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-gutter-xs">
          {item.priority ? (
            <span
              className={cn(
                'rounded px-2 py-0.5 font-label text-label-sm',
                item.priority === 1
                  ? 'bg-gold-container text-on-gold-container'
                  : 'bg-light-surface-container text-light-on-surface-variant',
              )}
            >
              Priority {item.priority}
            </span>
          ) : null}
          {item.estimatedPrice !== null && item.estimatedPrice !== undefined ? (
            <span className="font-mono text-label-sm text-light-on-surface-variant">
              ~{formatMoney(Number(item.estimatedPrice), currency)}
            </span>
          ) : null}
        </div>
        <h3 className="break-words font-title text-title-md text-light-on-surface">{item.title}</h3>
        {item.notes ? <p className="break-words font-body text-body-md text-light-on-surface-variant">{item.notes}</p> : null}
        {link ? (
          <a
            href={link}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 break-all font-mono text-label-sm text-light-primary hover:underline"
          >
            {linkHost(link)}
            <Icon name="open_in_new" className="text-[14px]" />
          </a>
        ) : null}
      </div>
      {onEdit || onRemove ? (
        <div className="flex shrink-0 items-center">
          {onEdit ? (
            <button
              type="button"
              onClick={onEdit}
              aria-label={`Edit ${item.title}`}
              className="p-1 text-light-on-surface-variant hover:text-light-primary"
            >
              <Icon name="edit" className="text-[18px]" />
            </button>
          ) : null}
          {onRemove ? (
            <button
              type="button"
              onClick={onRemove}
              aria-label={`Remove ${item.title}`}
              className="p-1 text-light-on-surface-variant hover:text-light-error"
            >
              <Icon name="delete" className="text-[18px]" />
            </button>
          ) : null}
        </div>
      ) : null}
    </li>
  )
}

function ItemForm({
  initial,
  mode,
  disabled,
  currency,
  onSubmit,
  onCancel,
}: {
  initial: ItemDraft
  mode: 'add' | 'edit'
  disabled: boolean
  currency: string
  onSubmit: (item: WishItem) => void
  onCancel: () => void
}) {
  const [draft, setDraft] = useState<ItemDraft>(initial)
  const [errors, setErrors] = useState<ItemErrors>({})

  const set = (field: keyof ItemDraft) => (e: { target: { value: string } }) => {
    setDraft((d) => ({ ...d, [field]: e.target.value }))
    setErrors((prev) => ({ ...prev, [field]: undefined }))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const result = validateItem(draft)
    setErrors(result.errors)
    if (!result.item) return
    onSubmit(result.item)
    if (mode === 'add') setDraft(EMPTY_DRAFT)
  }

  return (
    <Card as="section">
      <h3 className="font-headline text-headline-md text-light-on-surface">
        {mode === 'add' ? 'Add Wishlist Item' : 'Edit Wishlist Item'}
      </h3>
      {disabled ? (
        <Alert variant="info">You've reached {WISHLIST_LIMITS.items} items. Remove one to add another.</Alert>
      ) : null}
      <form noValidate onSubmit={submit} className="flex flex-col gap-gutter-sm">
        <fieldset disabled={disabled} className="flex flex-col gap-gutter-sm">
          <TextField
            label={`Item title (≤ ${WISHLIST_LIMITS.title} chars)`}
            placeholder="e.g. Stainless Steel Travel Tumbler"
            value={draft.title}
            onChange={set('title')}
            error={errors.title}
          />
          <TextField
            label="Product link (https:// only)"
            type="url"
            placeholder="https://..."
            value={draft.url}
            onChange={set('url')}
            error={errors.url}
          />
          <div className="grid grid-cols-2 gap-gutter-sm">
            <TextField
              label={`Est. price (${currency})`}
              type="number"
              min={0}
              step="0.01"
              inputMode="decimal"
              value={draft.price}
              onChange={set('price')}
              error={errors.price}
            />
            <SelectField label="Priority" value={draft.priority} onChange={set('priority')} error={errors.priority}>
              {PRIORITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </SelectField>
          </div>
          <TextField
            label="Notes"
            placeholder="Color, size, or edition"
            value={draft.notes}
            onChange={set('notes')}
            error={errors.notes}
          />
          <div className="mt-gutter-xs flex flex-wrap gap-gutter-sm">
            <Button type="submit" icon={mode === 'add' ? 'add' : 'check'}>
              {mode === 'add' ? 'Add to My Wishlist' : 'Update item'}
            </Button>
            {mode === 'edit' ? (
              <Button variant="outline" onClick={onCancel}>
                Cancel
              </Button>
            ) : null}
          </div>
        </fieldset>
        <p className="font-body text-body-md text-light-on-surface-variant">
          Items are kept here until you press <strong>Save wishlist</strong>.
        </p>
      </form>
    </Card>
  )
}
