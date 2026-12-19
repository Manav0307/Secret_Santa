import type { WishItem } from '../../api/types'
import { isHttpsUrl } from '../../lib/links'

/** Server limits (backend/functions/api_wishlist): 25 items, title 120, notes 500, note 1000. */
export const WISHLIST_LIMITS = { items: 25, title: 120, notes: 500, note: 1000, url: 2048, maxPrice: 10_000_000 }

/** Priorities offered in the form (the server accepts 1–5). */
export const PRIORITIES = [
  { value: '1', label: '1 (Most wanted)' },
  { value: '2', label: '2 (Medium)' },
  { value: '3', label: '3 (Nice to have)' },
]

export interface ItemDraft {
  title: string
  url: string
  price: string
  priority: string
  notes: string
}

export type ItemErrors = Partial<Record<keyof ItemDraft, string>>

export const EMPTY_DRAFT: ItemDraft = { title: '', url: '', price: '', priority: '1', notes: '' }

export function draftFromItem(item: WishItem): ItemDraft {
  return {
    title: item.title,
    url: item.url ?? '',
    price: item.estimatedPrice === null || item.estimatedPrice === undefined ? '' : String(item.estimatedPrice),
    priority: item.priority ? String(item.priority) : '1',
    notes: item.notes ?? '',
  }
}

/** Checks one item; returns the item to store when valid (the id is kept by the caller). */
export function validateItem(draft: ItemDraft): { errors: ItemErrors; item: WishItem | null } {
  const errors: ItemErrors = {}
  const title = draft.title.trim()
  if (!title) errors.title = 'Give the item a title.'
  else if (title.length > WISHLIST_LIMITS.title) errors.title = `Use at most ${WISHLIST_LIMITS.title} characters.`

  const url = draft.url.trim()
  if (url && (url.length > WISHLIST_LIMITS.url || !isHttpsUrl(url))) {
    errors.url = 'Use a full https:// link.'
  }

  let price: number | null = null
  if (draft.price.trim() !== '') {
    price = Number(draft.price)
    if (!Number.isFinite(price) || price < 0 || price > WISHLIST_LIMITS.maxPrice) {
      errors.price = 'Enter a price of 0 or more.'
    } else if (Math.round(price * 100) !== price * 100) {
      errors.price = 'Use at most 2 decimal places.'
    }
  }

  const priority = Number(draft.priority)
  if (!Number.isInteger(priority) || priority < 1 || priority > 3) errors.priority = 'Choose a priority from 1 to 3.'

  const notes = draft.notes.trim()
  if (notes.length > WISHLIST_LIMITS.notes) errors.notes = `Use at most ${WISHLIST_LIMITS.notes} characters.`

  if (Object.keys(errors).length) return { errors, item: null }
  return {
    errors,
    item: {
      title,
      ...(url ? { url } : {}),
      ...(price !== null ? { estimatedPrice: price } : {}),
      priority,
      ...(notes ? { notes } : {}),
    },
  }
}

/** The wire form of an item (drops empty optional fields), used for saving and for change detection. */
export function normalizeItem(item: WishItem): WishItem {
  return {
    ...(item.id ? { id: item.id } : {}),
    title: item.title,
    ...(item.url ? { url: item.url } : {}),
    ...(item.estimatedPrice !== null && item.estimatedPrice !== undefined
      ? { estimatedPrice: Number(item.estimatedPrice) }
      : {}),
    ...(item.priority ? { priority: Number(item.priority) } : {}),
    ...(item.notes ? { notes: item.notes } : {}),
  }
}

export interface WishlistState {
  note: string
  items: WishItem[]
}

export function wishlistBody(state: WishlistState): { note: string | null; items: WishItem[] } {
  return { note: state.note.trim() || null, items: state.items.map(normalizeItem) }
}

/** True when the editor differs from what was last saved. */
export function wishlistChanged(saved: WishlistState, current: WishlistState): boolean {
  return JSON.stringify(wishlistBody(saved)) !== JSON.stringify(wishlistBody(current))
}
