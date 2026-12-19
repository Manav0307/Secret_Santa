import { Link } from 'react-router'
import { FullPage } from '../components/layout/FullPage'
import { buttonClasses } from '../components/ui/styles'
import { Icon } from '../components/ui/Icon'

export function NotFoundPage() {
  return (
    <FullPage>
      <main className="flex w-full max-w-xl flex-col items-center gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl text-center text-light-on-surface shadow-md">
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-light-error-container text-light-on-error-container">
          <Icon name="explore_off" className="text-[28px]" />
        </span>
        <h1 className="font-headline text-headline-lg">Page not found</h1>
        <p className="max-w-md font-body text-body-lg text-light-on-surface-variant">
          The link may be mistyped, or the page may have moved.
        </p>
        <Link to="/" className={buttonClasses('outline')}>
          Return to My Exchanges
        </Link>
      </main>
    </FullPage>
  )
}
