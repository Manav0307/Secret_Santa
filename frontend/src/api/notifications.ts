import { useInfiniteQuery, useMutation, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { api } from './client'
import { POLL_MS, queryKeys } from './queryClient'
import type { NotificationPage } from './types'

/**
 * `GET /me/notifications`: newest first, 20 per page. Only the first page carries the unread
 * count (counted among the latest 50; `unreadCountCapped` means "50+"). Polls every 60 s.
 */
export function useNotifications() {
  return useInfiniteQuery({
    queryKey: queryKeys.notifications,
    queryFn: ({ pageParam, signal }) =>
      api<NotificationPage>(
        pageParam ? `/me/notifications?cursor=${encodeURIComponent(pageParam)}` : '/me/notifications',
        { signal },
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
    refetchInterval: POLL_MS.notifications,
  })
}

/** Text for the bell badge: null when nothing is unread. */
export function unreadBadge(firstPage: NotificationPage | undefined): string | null {
  if (!firstPage?.unreadCount) return null
  return firstPage.unreadCountCapped ? '50+' : String(firstPage.unreadCount)
}

/** `POST /me/notifications/{id}/read`, shown as read at once. */
export function useMarkRead() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (notificationId: string) =>
      api(`/me/notifications/${encodeURIComponent(notificationId)}/read`, { method: 'POST' }),
    onMutate: async (notificationId) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.notifications })
      queryClient.setQueryData<InfiniteData<NotificationPage>>(queryKeys.notifications, (data) => {
        if (!data) return data
        let changed = false
        const pages = data.pages.map((page) => ({
          ...page,
          items: page.items.map((n) => {
            if (n.notificationId !== notificationId || n.read) return n
            changed = true
            return { ...n, read: true }
          }),
        }))
        if (changed && pages[0]?.unreadCount && !pages[0].unreadCountCapped) {
          pages[0] = { ...pages[0], unreadCount: pages[0].unreadCount - 1 }
        }
        return { ...data, pages }
      })
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.notifications }),
  })
}
