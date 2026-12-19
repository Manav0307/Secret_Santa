import { useState, type FormEvent, type ReactNode } from 'react'
import { Navigate, useSearchParams } from 'react-router'
import { authErrorMessage, authErrorName } from '../auth/cognitoErrors'
import {
  confirmAccount,
  finishPasswordReset,
  registerAccount,
  resendCode,
  signInWithPassword,
  startPasswordReset,
} from '../auth/cognito'
import { useAuth } from '../auth/context'
import { isPasswordValid, PASSWORD_RULES } from '../auth/password'
import { Brand } from '../components/layout/Brand'
import { FestiveBackground } from '../components/layout/FestiveBackground'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { PasswordField, TextField } from '../components/ui/Field'
import { Icon } from '../components/ui/Icon'
import { LIMITS } from '../config'
import { cn } from '../lib/cn'
import { safeNext } from '../lib/safeNext'

type Mode = 'signin' | 'signup' | 'confirm' | 'forgot' | 'reset'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function headings(mode: Mode, email: string): { title: string; subtitle: string; submit: string } {
  switch (mode) {
    case 'signin':
      return {
        title: 'Welcome back',
        subtitle: 'Sign in to view your exchanges, wishlists, and Secret Santa assignments.',
        submit: 'Sign In to Secret Santa',
      }
    case 'signup':
      return {
        title: 'Create your account',
        subtitle: 'Join a private Secret Santa exchange or start organizing your own.',
        submit: 'Create Account',
      }
    case 'confirm':
      return {
        title: 'Check your email',
        subtitle: `Enter the verification code we sent to ${email}.`,
        submit: 'Verify Email',
      }
    case 'forgot':
      return {
        title: 'Reset your password',
        subtitle: "Enter your account email and we'll send you a reset code.",
        submit: 'Send Reset Code',
      }
    case 'reset':
      return {
        title: 'Choose a new password',
        subtitle: `Enter the code we sent to ${email} and your new password.`,
        submit: 'Set New Password',
      }
  }
}

function PasswordChecklist({ password }: { password: string }) {
  return (
    <ul aria-label="Password requirements" className="grid grid-cols-1 gap-1 sm:grid-cols-2">
      {PASSWORD_RULES.map((rule) => {
        const ok = rule.test(password)
        return (
          <li
            key={rule.id}
            className={cn(
              'flex items-center gap-1 font-body text-body-md',
              ok ? 'text-success' : 'text-light-on-surface-variant',
            )}
          >
            <Icon name={ok ? 'check_circle' : 'radio_button_unchecked'} className="text-[16px]" />
            <span>
              {rule.label}
              <span className="sr-only">{ok ? ' (done)' : ' (missing)'}</span>
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function ModeTabs({ mode, onChange }: { mode: Mode; onChange: (m: Mode) => void }) {
  const tab = (id: Mode, label: string) => {
    const selected = mode === id
    return (
      <button
        type="button"
        role="tab"
        aria-selected={selected}
        onClick={() => onChange(id)}
        className={cn(
          'rounded px-gutter-md py-gutter-xs font-label text-label-lg transition-colors duration-state-change',
          selected
            ? 'bg-light-surface-container-lowest text-light-on-surface shadow-sm'
            : 'text-light-on-surface-variant hover:text-light-on-surface',
        )}
      >
        {label}
      </button>
    )
  }
  return (
    <div role="tablist" aria-label="Authentication mode" className="inline-flex self-start rounded-md bg-light-surface-container p-1">
      {tab('signin', 'Sign In')}
      {tab('signup', 'Create Account')}
    </div>
  )
}

/** Sample 1 (login / sign up), plus email verification and password reset in the same card. */
export function LoginPage() {
  const { state, refresh } = useAuth()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const fromInvite = next.startsWith('/join/')

  const [mode, setModeState] = useState<Mode>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [code, setCode] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [notice, setNotice] = useState<string | null>(
    state.status === 'signedOut' ? (state.notice ?? null) : null,
  )
  const [busy, setBusy] = useState(false)

  if (state.status === 'signedIn') return <Navigate to={next} replace />

  function setMode(m: Mode) {
    setModeState(m)
    setError(null)
    setFieldErrors({})
    setCode('')
    if (m === 'signin' || m === 'signup') setNotice(null)
  }

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (e) {
      if (authErrorName(e) === 'UserAlreadyAuthenticatedException') {
        await refresh()
        return
      }
      if (authErrorName(e) === 'UserNotConfirmedException') {
        await resendCode(email).catch(() => undefined)
        setModeState('confirm')
        setNotice('Your email is not verified yet. We sent you a new code.')
        return
      }
      setError(authErrorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  function validate(): boolean {
    const errs: Record<string, string> = {}
    if (mode !== 'confirm' && mode !== 'reset' && !EMAIL_RE.test(email.trim())) {
      errs.email = 'Enter a valid email address.'
    }
    if (mode === 'signin' && !password) errs.password = 'Enter your password.'
    if (mode === 'signup') {
      const name = displayName.trim()
      if (!name) errs.displayName = 'Enter the name other participants will see.'
      else if (name.length > LIMITS.displayNameMax) errs.displayName = `At most ${LIMITS.displayNameMax} characters.`
      if (!isPasswordValid(password)) errs.password = "The password doesn't meet the requirements yet."
    }
    if ((mode === 'confirm' || mode === 'reset') && !/^\d{6}$/.test(code.trim())) {
      errs.code = 'Enter the 6-digit code from the email.'
    }
    if (mode === 'reset' && !isPasswordValid(newPassword)) {
      errs.newPassword = "The password doesn't meet the requirements yet."
    }
    setFieldErrors(errs)
    return Object.keys(errs).length === 0
  }

  async function signInNow() {
    const outcome = await signInWithPassword(email, password)
    if (outcome === 'done') {
      await refresh()
    } else if (outcome === 'confirm_sign_up') {
      await resendCode(email).catch(() => undefined)
      setModeState('confirm')
      setNotice('Your email is not verified yet. We sent you a new code.')
    } else if (outcome === 'reset_password' || outcome === 'new_password_required') {
      setModeState('forgot')
      setNotice('This account needs a new password. Send yourself a reset code to set one.')
    } else {
      setError('This sign-in step is not supported here. Please contact the organizer.')
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy || !validate()) return
    void run(async () => {
      switch (mode) {
        case 'signin':
          await signInNow()
          break
        case 'signup':
          await registerAccount(email, password, displayName)
          setModeState('confirm')
          setNotice(null)
          break
        case 'confirm':
          await confirmAccount(email, code)
          if (password) {
            await signInNow()
          } else {
            setModeState('signin')
            setNotice('Email verified. Please sign in.')
          }
          break
        case 'forgot':
          await startPasswordReset(email)
          setModeState('reset')
          setNotice(null)
          break
        case 'reset':
          await finishPasswordReset(email, code, newPassword)
          setPassword('')
          setNewPassword('')
          setModeState('signin')
          setNotice('Password changed. Sign in with your new password.')
          break
      }
    })
  }

  const text = headings(mode, email.trim())
  const back = (target: Mode, label: string): ReactNode => (
    <button
      type="button"
      onClick={() => setMode(target)}
      className="inline-flex items-center gap-1 self-start font-label text-label-lg text-light-primary hover:underline"
    >
      <Icon name="arrow_back" className="text-[18px]" />
      {label}
    </button>
  )

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-gradient-to-b from-light-primary to-light-primary-container px-gutter-lg py-section font-body text-light-on-background antialiased">
      <FestiveBackground />

      <main className="relative z-10 grid w-full max-w-4xl grid-cols-1 overflow-hidden rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest shadow-md lg:grid-cols-12">
        {/* Festive left panel */}
        <section className="relative flex flex-col justify-between gap-gutter-xl overflow-hidden bg-gradient-to-br from-light-primary to-light-primary-container p-gutter-xl text-light-on-primary lg:col-span-5">
          <Icon
            name="ac_unit"
            className="pointer-events-none absolute -bottom-8 -right-6 text-[140px] text-white/10"
          />
          <div className="relative z-10 flex flex-col gap-gutter-md">
            <div className="flex items-center justify-between gap-gutter-sm">
              <Brand to={null} large />
              <span className="inline-flex items-center gap-1 rounded-full border border-gold/50 bg-light-secondary px-2.5 py-0.5 font-label text-label-sm text-light-on-secondary">
                <Icon name="park" className="text-[13px]" />
                <span>Christmas</span>
              </span>
            </div>
            <h1 className="text-balance font-headline text-display-lg-mobile text-light-on-primary lg:text-headline-lg">
              Private Secret Santa exchanges, thoughtfully matched.
            </h1>
            <p className="text-pretty font-body text-body-md text-light-on-primary-container">
              Organize gift swaps with friends, family, or colleagues. Set budgets, collect wishlists, and protect
              every assignment with strict privacy.
            </p>
          </div>
          <ul className="relative z-10 flex flex-col gap-gutter-sm border-t border-gold/30 pt-gutter-lg">
            {[
              ['lock', 'Nobody ever sees the full giver-to-recipient list'],
              ['verified_user', 'Invite-only groups with automated redraws'],
              ['event_available', 'Clear deadlines before anyone buys a gift'],
            ].map(([icon, label]) => (
              <li key={icon} className="flex items-center gap-gutter-sm text-body-md text-light-on-primary">
                <Icon name={icon} className="text-[18px] text-gold-container" />
                <span>{label}</span>
              </li>
            ))}
          </ul>
        </section>

        {/* Auth form panel */}
        <section className="flex flex-col justify-center gap-gutter-lg p-gutter-xl text-light-on-surface lg:col-span-7">
          <div className="flex flex-col gap-gutter-xs">
            {mode === 'signin' || mode === 'signup' ? <ModeTabs mode={mode} onChange={setMode} /> : null}
            {mode === 'confirm' ? back('signup', 'Back to create account') : null}
            {mode === 'forgot' || mode === 'reset' ? back('signin', 'Back to sign in') : null}
            <h2 className="mt-gutter-sm font-headline text-headline-md text-light-on-surface">{text.title}</h2>
            <p className="font-body text-body-md text-light-on-surface-variant">{text.subtitle}</p>
          </div>

          {notice ? <Alert variant="success">{notice}</Alert> : null}
          {error ? <Alert variant="error">{error}</Alert> : null}

          <form className="flex flex-col gap-gutter-md" onSubmit={onSubmit} noValidate>
            {mode === 'signup' ? (
              <TextField
                label="Display name"
                placeholder="e.g. Robert Evans"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                autoComplete="name"
                maxLength={LIMITS.displayNameMax}
                hint="Shown to other participants in your exchanges."
                error={fieldErrors.displayName}
              />
            ) : null}

            {mode === 'signin' || mode === 'signup' || mode === 'forgot' ? (
              <TextField
                label="Email address"
                type="email"
                icon="mail"
                inputMode="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="username"
                error={fieldErrors.email}
              />
            ) : null}

            {mode === 'signin' || mode === 'signup' ? (
              <PasswordField
                label="Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                error={fieldErrors.password}
                labelAside={
                  mode === 'signin' ? (
                    <button
                      type="button"
                      onClick={() => {
                        setMode('forgot')
                      }}
                      className="font-label text-label-sm text-light-primary hover:underline"
                    >
                      Forgot password?
                    </button>
                  ) : undefined
                }
              />
            ) : null}
            {mode === 'signup' ? <PasswordChecklist password={password} /> : null}

            {mode === 'confirm' || mode === 'reset' ? (
              <TextField
                label="Verification code"
                icon="pin"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                error={fieldErrors.code}
                className="font-mono tracking-widest"
              />
            ) : null}

            {mode === 'reset' ? (
              <>
                <PasswordField
                  label="New password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  autoComplete="new-password"
                  error={fieldErrors.newPassword}
                />
                <PasswordChecklist password={newPassword} />
              </>
            ) : null}

            <Button type="submit" fullWidth loading={busy} className="mt-gutter-xs">
              {text.submit}
            </Button>

            {mode === 'confirm' ? (
              <Button
                variant="ghost"
                className="self-center"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await resendCode(email)
                    setNotice('A new code is on its way. Check your inbox (and spam folder).')
                  })
                }
              >
                Send a new code
              </Button>
            ) : null}
          </form>

          <p className="text-balance border-t border-light-outline-variant pt-gutter-md text-center font-body text-body-md text-light-on-surface-variant">
            {fromInvite
              ? 'Sign in or create an account to open your invitation.'
              : 'Have an invite link? Sign in or create an account to preview and join your group.'}
          </p>
        </section>
      </main>
    </div>
  )
}
