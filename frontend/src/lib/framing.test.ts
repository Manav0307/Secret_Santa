import { describe, expect, it } from 'vitest'
import { isFramed } from './framing'

describe('isFramed', () => {
  it('is false for a top-level page', () => {
    expect(isFramed()).toBe(false)
  })

  it('is true inside a frame, and when the parent hides itself', () => {
    const framed = { self: {}, top: {} } as unknown as Window
    expect(isFramed(framed)).toBe(true)
    const hostile = {
      self: {},
      get top(): Window {
        throw new DOMException('Blocked a frame', 'SecurityError')
      },
    } as unknown as Window
    expect(isFramed(hostile)).toBe(true)
  })
})
