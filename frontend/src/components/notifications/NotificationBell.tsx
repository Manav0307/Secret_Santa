import { useState } from 'react'
import { useNavigate } from 'react-router'
import { friendlyMessage } from '../../api/errors'
import { unreadBadge, useMarkRead, useNotifications } from '../../api/notifications'
import type { Notification } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatRelative } from '../../lib/format'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { Drawer } from '../ui/Drawer'
import { EmptyState, Skeleton } from '../ui/Feedback'
import { Icon } from '../ui/Icon'

/** Header bell with the unread badge, and the slide-over notifications drawer (sample 2). */
export function NotificationBell() {
  const [open, setOpen] = useState(false)
  const query = useNotifications()
  const badge = unreadBadge(query.data?.pages[0])

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={badge ? `Open notifications (${badge} unread)` : 'Open notifications'}
        className="relative inline-flex h-10 w-10 items-center justify-center rounded-full border border-white/25 bg-light-primary-container/80 text-light-on-primary transition-colors duration-state-change hover:bg-light-primary-container"
      >
        <Icon name="notifications" className="text-[20px]" />
        {badge ? (
          <span
            data-testid="unread-badge"
            className="absolute -right-1 -top-1 inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-gold px-1.5 font-label text-label-sm font-bold text-on-gold shadow-sm"
          >
            {badge}
          </span>
        ) : null}
      </button>
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        side="right"
        title="Notifications"
        titleAside={
          badge ? (
            <span className="rounded-full bg-light-secondary px-gutter-sm py-0.5 font-label text-label-sm text-light-on-secondary">
              {badge} unread
            </span>
          ) : null
        }
      >
        <NotificationList query={query} onNavigate={() => setOpen(false)} />
      </Drawer>
    </>
  )
}

function NotificationList({
  query,
  onNavigate,
}: {
  query: ReturnType<typeof useNotifications>
  onNavigate: () => void
}) {
  const markRead = useMarkRead()
  const navigate = useNavigate()

  if (query.isPending) {
    return (
      <div className="flex flex-col gap-gutter-md" aria-busy="true">
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
      </div>
    )
  }
  if (query.isError) {
    return (
      <Alert variant="error">
        {friendlyMessage(query.error)}{' '}
        <button type="button" className="font-bold underline" onClick={() => void query.refetch()}>
          Try again
        </button>
      </Alert>
    )
  }

  const items = query.data.pages.flatMap((p) => p.items)
  if (items.length === 0) {
    return (
      <EmptyState icon="notifications" title="You're all caught up" className="border-0 p-gutter-lg">
        Draw results, consent requests and deadline reminders will appear here.
      </EmptyState>
    )
  }

  function open(n: Notification) {
    if (!n.read) markRead.mutate(n.notificationId)
    if (n.exchangeId) {
      onNavigate()
      void navigate(`/exchanges/${n.exchangeId}`)
    }
  }

  return (
    <>
      <ul className="flex flex-col gap-gutter-md" aria-label="Notifications list">
        {items.map((n) => (
          <li key={n.notificationId}>
            <article
              data-testid="notification"
              data-read={n.read}
              className={cn(
                'flex flex-col gap-gutter-xs rounded-md border p-gutter-md',
                n.read
                  ? 'border-light-outline-variant bg-light-surface-container-low'
                  : 'border-gold/30 bg-gold-container/50',
              )}
            >
              <div className="flex items-start justify-between gap-gutter-sm">
                {n.exchangeId ? (
                  <button
                    type="button"
                    onClick={() => open(n)}
                    className="text-left font-title text-title-md text-light-on-surface hover:underline"
                  >
                    {n.title}
                  </button>
                ) : (
                  <span className="font-title text-title-md text-light-on-surface">{n.title}</span>
                )}
                {n.read ? null : (
                  <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-light-secondary">
                    <span className="sr-only">Unread</span>
                  </span>
                )}
              </div>
              <p className="font-body text-body-md text-light-on-surface-variant">{n.body}</p>
              <div className="flex items-center justify-between pt-gutter-xs">
                <time dateTime={n.createdAt} className="font-mono text-label-sm text-light-on-surface-variant">
                  {formatRelative(n.createdAt)}
                </time>
                {n.read ? null : (
                  <button
                    type="button"
                    onClick={() => markRead.mutate(n.notificationId)}
                    className="font-label text-label-sm text-light-primary hover:underline"
                  >
                    Mark as read
                  </button>
                )}
              </div>
            </article>
          </li>
        ))}
      </ul>
      {query.hasNextPage ? (
        <Button
          variant="outline"
          size="sm"
          onClick={() => void query.fetchNextPage()}
          loading={query.isFetchingNextPage}
        >
          Load more
        </Button>
      ) : null}
    </>
  )
}
