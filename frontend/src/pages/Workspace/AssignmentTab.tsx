import { useState, type FormEvent, type ReactNode } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { Assignment, GiftPlan } from '../../api/types'
import { isGiftPlan, useGiftPlan, useMyAssignment, useSaveGiftPlan } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { EmptyState, Skeleton } from '../../components/ui/Feedback'
import { TextField } from '../../components/ui/Field'
import { Icon } from '../../components/ui/Icon'
import { useToast } from '../../components/ui/toast'
import { forgetReveal, isRevealed, rememberReveal } from '../../features/workspace/reveal'
import { formatBudget, formatDateTime, formatMoney } from '../../lib/format'
import { isHttpsUrl, safeExternalUrl } from '../../lib/links'
import { cn } from '../../lib/cn'
import type { TabProps } from './types'

type Ready = Extract<Assignment, { status: 'ok' }>

/** My Assignment (§3.4). Assignment data lives only in memory (the query cache): never stored or logged. */
export function AssignmentTab({ view, timeZone, openTab }: TabProps) {
  const assignment = useMyAssignment(view.id)

  if (assignment.isPending) return <Skeleton className="h-72 rounded-xl bg-light-surface-container-lowest/70" />
  if (assignment.isError) return <Alert variant="error">{friendlyMessage(assignment.error)}</Alert>

  const a = assignment.data
  if (a.status === 'recalculating') {
    return (
      <StateCard
        tone="gold"
        badge="Recalculating..."
        title="Updating Secret Santa Match"
        testId="assignment-recalculating"
      >
        A participant withdrew. The draw is being updated with as few changes as possible to keep other matches intact.
        This page refreshes automatically.
      </StateCard>
    )
  }
  if (a.status === 'pending_resolution') {
    return (
      <StateCard
        tone="warning"
        badge="Pending resolution"
        title="No Active Draw During Resolution"
        testId="assignment-pending"
        action={
          <Button variant="outline" icon="balance" onClick={() => openTab('resolution')}>
            Open the Resolution tab
          </Button>
        }
      >
        Current restrictions do not allow a valid matching yet. Check the Resolution tab to see if your consent is
        requested.
      </StateCard>
    )
  }
  if (a.status !== 'ok') {
    return (
      <EmptyState icon="hourglass_top" title="The draw hasn't happened yet">
        {view.status === 'REGISTRATION'
          ? 'Your match appears here after registration closes and the draw runs.'
          : a.message}
      </EmptyState>
    )
  }

  const planEditable = (view.status === 'DRAW_READY' || view.status === 'FINALIZED') && !view.draw?.recalculating
  return (
    <section className="flex flex-col gap-gutter-lg">
      <h2 className="font-headline text-headline-md text-light-on-primary">My Secret Santa Assignment</h2>
      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
        <div className="flex flex-col gap-gutter-md lg:col-span-7">
          {/* A new draw version gets a fresh, wrapped card. */}
          <RevealCard key={`${view.id}:${a.drawVersion}`} exchangeId={view.id} assignment={a} timeZone={timeZone} />
        </div>
        <aside className="lg:col-span-5">
          <GiftPlanCard exchangeId={view.id} editable={planEditable} currency={a.budget.currency ?? 'INR'} />
        </aside>
      </div>
    </section>
  )
}

function StateCard({
  tone,
  badge,
  title,
  children,
  action,
  testId,
}: {
  tone: 'gold' | 'warning'
  badge: string
  title: string
  children: string
  action?: ReactNode
  testId: string
}) {
  return (
    <div
      data-testid={testId}
      className="flex flex-col items-center gap-gutter-md rounded-xl border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xl text-center"
    >
      <span
        className={cn(
          'inline-flex items-center gap-2 rounded-full px-gutter-md py-gutter-xs font-label text-label-lg',
          tone === 'gold' ? 'bg-gold-container text-on-gold-container' : 'bg-warning-container text-on-warning-container',
        )}
      >
        <span aria-hidden="true" className="h-2.5 w-2.5 animate-pulse rounded-full bg-warning motion-reduce:animate-none" />
        <span>{badge}</span>
      </span>
      <h3 className="font-headline text-headline-md text-light-on-surface">{title}</h3>
      <p className="max-w-md font-body text-body-md text-light-on-surface-variant">{children}</p>
      {action}
    </div>
  )
}

// ---------------------------------------------------------------- the gift-wrap reveal
function RevealCard({ exchangeId, assignment, timeZone }: { exchangeId: string; assignment: Ready; timeZone: string }) {
  const version = assignment.drawVersion
  const [revealed, setRevealed] = useState(() => isRevealed(exchangeId, version))
  const [animate, setAnimate] = useState(false)

  if (!revealed) {
    return (
      <div className="flex flex-col items-center gap-gutter-md rounded-xl bg-light-primary p-gutter-xl text-center text-light-on-primary shadow-sm">
        <span className="flex h-16 w-16 items-center justify-center rounded-full border border-gold/50 bg-light-primary-container">
          <Icon name="redeem" className="text-[32px] text-gold-container" />
        </span>
        <h3 className="font-headline text-headline-lg text-light-on-primary">Your Secret Santa Match is Ready</h3>
        <p className="max-w-md font-body text-body-md text-light-on-primary-container">
          Only you can see who you are matched with. Make sure nobody is looking over your shoulder before unwrapping!
        </p>
        <Button
          variant="gold"
          icon="featured_seasonal_and_gifts"
          className="mt-gutter-xs px-gutter-xl"
          onClick={() => {
            rememberReveal(exchangeId, version)
            setAnimate(true)
            setRevealed(true)
          }}
        >
          Unwrap My Assignment
        </Button>
      </div>
    )
  }

  const first = assignment.recipient.displayName.split(' ')[0]
  const items = [...assignment.wishlist.items].sort((x, y) => (x.priority ?? 9) - (y.priority ?? 9))
  const currency = assignment.budget.currency ?? 'INR'

  return (
    <div
      data-testid="assignment-revealed"
      className={cn(
        'flex flex-col gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl shadow-sm',
        animate && 'gift-unwrapped',
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-gutter-md border-b border-light-outline-variant pb-gutter-md">
        <div className="min-w-0">
          <span className="font-label text-label-sm text-gold">YOU ARE BUYING FOR</span>
          <h3 className="break-words font-headline text-display-lg-mobile text-light-primary">
            {assignment.recipient.displayName}
          </h3>
        </div>
        <div className="text-right">
          <span
            className={cn(
              'inline-flex items-center rounded-full px-gutter-sm py-0.5 font-label text-label-sm',
              assignment.isProvisional
                ? 'bg-gold-container text-on-gold-container'
                : 'bg-success-container text-on-success-container',
            )}
          >
            {assignment.isProvisional ? `Provisional · Draw v${version}` : `Final · Draw v${version}`}
          </span>
          <p className="mt-1 font-mono text-mono-md text-light-on-surface">
            Budget: {formatBudget(assignment.budget, ' – ')}
          </p>
          <p className="font-body text-body-md text-light-on-surface-variant">
            Exchange {formatDateTime(assignment.exchangeAt, timeZone)}
          </p>
        </div>
      </div>

      <Alert variant={assignment.isProvisional ? 'warning' : 'success'}>
        {assignment.message}{' '}
        {assignment.purchaseAllowed ? 'You can buy your gift now.' : "Don't buy anything until the draw is final."}
      </Alert>

      {assignment.wishlist.note ? (
        <div className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-sm">
          <span className="block font-label text-label-sm uppercase text-light-on-surface-variant">{first}&apos;s note</span>
          <p className="mt-0.5 whitespace-pre-line break-words font-body text-body-md text-light-on-surface">
            {assignment.wishlist.note}
          </p>
        </div>
      ) : null}

      <div className="flex flex-col gap-gutter-sm">
        <h4 className="font-title text-title-md text-light-on-surface">
          {first}&apos;s Wishlist ({items.length} {items.length === 1 ? 'item' : 'items'})
        </h4>
        {items.length === 0 ? (
          <p className="font-body text-body-md text-light-on-surface-variant">
            No wishlist yet. It updates here if they add one.
          </p>
        ) : (
          items.map((item, i) => {
            const link = safeExternalUrl(item.url)
            const meta = [
              item.priority ? `Priority ${item.priority}` : null,
              item.estimatedPrice !== null && item.estimatedPrice !== undefined
                ? `~${formatMoney(Number(item.estimatedPrice), currency)}`
                : null,
            ].filter(Boolean)
            return (
              <div
                key={item.id ?? i}
                className="flex flex-wrap items-center justify-between gap-gutter-md rounded border border-light-outline-variant p-gutter-md"
              >
                <div className="min-w-0">
                  <span className="break-words font-title text-title-md text-light-on-surface">{item.title}</span>
                  {meta.length ? (
                    <p className="font-body text-body-md text-light-on-surface-variant">{meta.join(' · ')}</p>
                  ) : null}
                  {item.notes ? (
                    <p className="break-words font-body text-body-md text-light-on-surface-variant">{item.notes}</p>
                  ) : null}
                </div>
                {link ? (
                  <a
                    href={link}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-label text-label-sm text-light-primary hover:underline"
                  >
                    View link
                    <Icon name="open_in_new" className="text-[14px]" />
                  </a>
                ) : null}
              </div>
            )
          })
        )}
      </div>

      <Button
        variant="ghost"
        icon="visibility_off"
        className="self-start"
        onClick={() => {
          forgetReveal(exchangeId, version)
          setAnimate(false)
          setRevealed(false)
        }}
      >
        Wrap it up again
      </Button>
    </div>
  )
}

// ---------------------------------------------------------------- gift plan
function GiftPlanCard({ exchangeId, editable, currency }: { exchangeId: string; editable: boolean; currency: string }) {
  const plan = useGiftPlan(exchangeId, true)
  if (plan.isPending) return <Skeleton className="h-72 rounded-md bg-light-surface-container-lowest/70" />
  if (plan.isError) return <Alert variant="error">{friendlyMessage(plan.error)}</Alert>
  if (!isGiftPlan(plan.data)) return null
  return (
    <GiftPlanForm
      key={plan.data.updatedAt ?? 'empty'}
      exchangeId={exchangeId}
      saved={plan.data}
      editable={editable}
      currency={currency}
    />
  )
}

function GiftPlanForm({
  exchangeId,
  saved,
  editable,
  currency,
}: {
  exchangeId: string
  saved: GiftPlan
  editable: boolean
  currency: string
}) {
  const [form, setForm] = useState({
    idea: saved.idea ?? '',
    store: saved.store ?? '',
    link: saved.link ?? '',
    price: saved.estimatedPrice === null || saved.estimatedPrice === undefined ? '' : String(saved.estimatedPrice),
  })
  const [errors, setErrors] = useState<Partial<Record<keyof typeof form, string>>>({})
  const save = useSaveGiftPlan(exchangeId)
  const toast = useToast()

  const set = (field: keyof typeof form) => (e: { target: { value: string } }) => {
    setForm((f) => ({ ...f, [field]: e.target.value }))
    setErrors((prev) => ({ ...prev, [field]: undefined }))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const next: typeof errors = {}
    const idea = form.idea.trim()
    const store = form.store.trim()
    const link = form.link.trim()
    const price = form.price.trim() === '' ? null : Number(form.price)
    if (idea.length > 500) next.idea = 'Use at most 500 characters.'
    if (store.length > 200) next.store = 'Use at most 200 characters.'
    if (link && !isHttpsUrl(link)) next.link = 'Use a full https:// link.'
    if (price !== null && (!Number.isFinite(price) || price < 0)) next.price = 'Enter a price of 0 or more.'
    setErrors(next)
    if (Object.keys(next).length) return
    save.mutate(
      {
        ...(idea ? { idea } : {}),
        ...(store ? { store } : {}),
        ...(link ? { link } : {}),
        ...(price !== null ? { estimatedPrice: price } : {}),
      },
      { onSuccess: () => toast.show('Gift plan saved.', 'success') },
    )
  }

  return (
    <Card as="section">
      <div className="flex items-center justify-between">
        <h3 className="font-headline text-headline-md text-light-on-surface">My Gift Plan</h3>
        <span className="inline-flex items-center gap-1 font-label text-label-sm text-light-on-surface-variant">
          <Icon name="lock" className="text-[16px]" />
          Private
        </span>
      </div>
      {!editable ? (
        <p className="font-body text-body-md text-light-on-surface-variant">
          The gift plan can be edited while the draw is ready or final.
        </p>
      ) : null}
      <form noValidate onSubmit={submit} className="flex flex-col gap-gutter-sm">
        <fieldset disabled={!editable || save.isPending} className="flex flex-col gap-gutter-sm">
          <TextField label="Gift idea" value={form.idea} onChange={set('idea')} error={errors.idea} />
          <TextField label="Store / Seller" value={form.store} onChange={set('store')} error={errors.store} />
          <TextField
            label="Link"
            type="url"
            placeholder="https://..."
            value={form.link}
            onChange={set('link')}
            error={errors.link}
          />
          <TextField
            label={`Estimated price (${currency})`}
            type="number"
            min={0}
            step="0.01"
            inputMode="decimal"
            className="tabular-nums"
            value={form.price}
            onChange={set('price')}
            error={errors.price}
          />
        </fieldset>
        {save.isError ? <Alert variant="error">{friendlyMessage(save.error)}</Alert> : null}
        {editable ? (
          <Button type="submit" icon="save" className="mt-gutter-xs" loading={save.isPending}>
            Save Gift Plan
          </Button>
        ) : null}
      </form>
    </Card>
  )
}
