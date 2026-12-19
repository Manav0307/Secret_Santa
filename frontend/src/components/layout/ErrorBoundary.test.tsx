import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ErrorBoundary } from './ErrorBoundary'

function Boom(): never {
  throw new Error('private details must not be shown')
}

describe('ErrorBoundary', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows a fallback without the error text, and recovers when the reset key changes', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {}) // React reports caught errors in dev
    const { rerender } = render(
      <ErrorBoundary resetKey="/a">
        <Boom />
      </ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Something went wrong')
    expect(screen.queryByText(/private details/)).not.toBeInTheDocument()

    rerender(
      <ErrorBoundary resetKey="/b">
        <p>Back to normal</p>
      </ErrorBoundary>,
    )
    expect(screen.getByText('Back to normal')).toBeInTheDocument()
  })
})
