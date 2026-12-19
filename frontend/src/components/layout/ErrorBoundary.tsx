import { Component, type ErrorInfo, type ReactNode } from 'react'
import { buttonClasses } from '../ui/styles'
import { Icon } from '../ui/Icon'

interface Props {
  children: ReactNode
  /** Changing this (e.g. the route) clears a caught error. */
  resetKey?: string
}

interface State {
  failed: boolean
  resetKey?: string
}

/**
 * Catches render errors so one broken view doesn't blank the whole app. Deliberately logs nothing
 * about the error's content: a view may hold private data (assignments, wishlists).
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false, resetKey: this.props.resetKey }

  static getDerivedStateFromError(): Partial<State> {
    return { failed: true }
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (props.resetKey !== state.resetKey) return { failed: false, resetKey: props.resetKey }
    return null
  }

  componentDidCatch(_error: unknown, _info: ErrorInfo) {
    // Intentionally empty: no console output, no third-party reporting (design §7.6).
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div
        role="alert"
        className="flex flex-col items-center gap-gutter-md rounded-xl border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xl text-center"
      >
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-light-error-container text-light-on-error-container">
          <Icon name="error" className="text-[28px]" />
        </span>
        <h2 className="font-headline text-headline-md text-light-on-surface">Something went wrong</h2>
        <p className="max-w-md font-body text-body-md text-light-on-surface-variant">
          This page hit an unexpected problem. Reloading usually fixes it.
        </p>
        <div className="flex flex-wrap justify-center gap-gutter-sm">
          <button type="button" className={buttonClasses('primary')} onClick={() => window.location.reload()}>
            Reload page
          </button>
          <a href="/" className={buttonClasses('outline')}>
            Go to My Exchanges
          </a>
        </div>
      </div>
    )
  }
}
