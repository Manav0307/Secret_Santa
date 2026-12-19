import { useEffect, useRef, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import { useMe } from '../../api/me'
import { useAuth } from '../../auth/context'
import { cn } from '../../lib/cn'
import { initials } from '../../lib/text'
import { NotificationBell } from '../notifications/NotificationBell'
import { ProfileModal } from '../profile/ProfileModal'
import { Drawer } from '../ui/Drawer'
import { Icon } from '../ui/Icon'
import { Brand } from './Brand'
import { ErrorBoundary } from './ErrorBoundary'
import { FestiveBackground } from './FestiveBackground'

const NAV = [
  { to: '/', label: 'My Exchanges', end: true },
  { to: '/create', label: 'Create Exchange', end: false },
]

function desktopLinkClass({ isActive }: { isActive: boolean }) {
  return cn(
    'rounded px-gutter-md py-gutter-xs font-label text-label-lg',
    isActive
      ? 'bg-light-surface-container-lowest text-light-primary shadow-sm'
      : 'text-light-on-primary/90 hover:bg-light-primary-container hover:text-light-on-primary',
  )
}

function mobileLinkClass({ isActive }: { isActive: boolean }) {
  return cn(
    'rounded px-gutter-md py-gutter-sm font-label text-label-lg',
    isActive
      ? 'bg-light-primary-container text-light-on-primary-container'
      : 'text-light-on-surface hover:bg-light-surface-container-low',
  )
}

const MENU_ITEM =
  'flex w-full items-center gap-gutter-sm px-gutter-md py-gutter-sm text-left font-label text-label-lg hover:bg-light-surface-container-low'

function ProfileMenu({ name, onSettings }: { name: string; onSettings: () => void }) {
  const { signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="inline-flex items-center gap-gutter-sm rounded-full border border-white/25 bg-light-primary-container/80 py-1 pl-gutter-xs pr-gutter-md text-light-on-primary transition-colors duration-state-change hover:bg-light-primary-container"
      >
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gold font-label text-label-sm font-bold text-on-gold">
          {initials(name)}
        </span>
        <span className="hidden font-label text-label-lg text-light-on-primary sm:inline">{name}</span>
        <Icon name="expand_more" className="text-[18px] text-light-on-primary/80" />
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 mt-gutter-sm w-56 overflow-hidden rounded-md border border-light-outline-variant bg-light-surface-container-lowest py-gutter-xs text-light-on-surface shadow-lg"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false)
              onSettings()
            }}
            className={MENU_ITEM}
          >
            <Icon name="manage_accounts" className="text-[18px]" />
            Profile &amp; settings
          </button>
          <button type="button" role="menuitem" onClick={() => void signOut()} className={MENU_ITEM}>
            <Icon name="logout" className="text-[18px]" />
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  )
}

/** The samples' crimson sticky header, festive background and page container. */
export function AppShell({ children }: { children?: ReactNode }) {
  const me = useMe()
  const { signOut } = useAuth()
  const { pathname } = useLocation()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const name = me.data?.displayName ?? ''

  return (
    <div className="relative flex min-h-screen flex-col overflow-hidden bg-gradient-to-b from-light-primary to-light-primary-container font-body text-light-on-background antialiased">
      <FestiveBackground />
      <a
        href="#main"
        className="sr-only z-50 rounded bg-light-surface-container-lowest px-gutter-md py-gutter-sm text-light-primary focus:not-sr-only focus:absolute focus:left-gutter-md focus:top-gutter-md"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b-2 border-gold/70 bg-light-primary text-light-on-primary shadow-sm">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-gutter-md px-page-margin">
          <div className="flex items-center gap-gutter-lg">
            <Brand />
            <nav aria-label="Primary navigation" className="hidden items-center gap-gutter-xs md:flex">
              {NAV.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} className={desktopLinkClass}>
                  {item.label}
                </NavLink>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-gutter-sm">
            <NotificationBell />
            {name ? <ProfileMenu name={name} onSettings={() => setSettingsOpen(true)} /> : null}
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="inline-flex h-10 w-10 items-center justify-center rounded border border-white/30 text-light-on-primary hover:bg-light-primary-container md:hidden"
            >
              <Icon name="menu" className="text-[20px]" />
            </button>
          </div>
        </div>
      </header>

      <main
        id="main"
        className="relative z-10 mx-auto flex w-full max-w-6xl flex-1 flex-col gap-gutter-xl px-page-margin py-gutter-xl"
      >
        <ErrorBoundary resetKey={pathname}>{children ?? <Outlet />}</ErrorBoundary>
      </main>

      <Drawer open={mobileOpen} onClose={() => setMobileOpen(false)} side="left" title="Secret Santa">
        <nav aria-label="Mobile navigation" className="flex flex-col gap-gutter-sm">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={mobileLinkClass}
              onClick={() => setMobileOpen(false)}
            >
              {item.label}
            </NavLink>
          ))}
          <button
            type="button"
            onClick={() => {
              setMobileOpen(false)
              setSettingsOpen(true)
            }}
            className="mt-gutter-md rounded px-gutter-md py-gutter-sm text-left font-label text-label-lg text-light-on-surface hover:bg-light-surface-container-low"
          >
            Profile &amp; settings
          </button>
          <button
            type="button"
            onClick={() => void signOut()}
            className="rounded px-gutter-md py-gutter-sm text-left font-label text-label-lg text-light-error hover:bg-light-error-container/30"
          >
            Sign out
          </button>
        </nav>
      </Drawer>

      {settingsOpen && me.data ? <ProfileModal me={me.data} onClose={() => setSettingsOpen(false)} /> : null}
    </div>
  )
}
