import { describe, expect, it } from 'vitest'
import { cn } from './cn'
import { loginPath, safeNext } from './safeNext'
import { initials } from './text'

describe('safeNext', () => {
  it('keeps paths inside the app', () => {
    expect(safeNext('/join/abc')).toBe('/join/abc')
    expect(safeNext('/exchanges/1?tab=wishlist')).toBe('/exchanges/1?tab=wishlist')
  })

  it.each([
    ['https://evil.example/x'],
    ['//evil.example'],
    ['/\\evil.example'],
    ['javascript:alert(1)'],
    ['exchanges/1'],
    ['/login?next=/x'],
    [''],
    [null],
    [undefined],
  ])('rejects %s', (value) => {
    expect(safeNext(value)).toBe('/')
  })
})

describe('loginPath', () => {
  it('carries the page the user wanted', () => {
    expect(loginPath('/join/abc')).toBe('/login?next=%2Fjoin%2Fabc')
  })
  it('stays plain for the home page or unsafe paths', () => {
    expect(loginPath('/')).toBe('/login')
    expect(loginPath('//evil')).toBe('/login')
  })
})

describe('initials', () => {
  it.each([
    ['Manav Motiramani', 'MM'],
    ['  ananya  maria nair ', 'AN'],
    ['santa', 'S'],
    ['', '?'],
    [null, '?'],
  ])('%s -> %s', (name, expected) => {
    expect(initials(name)).toBe(expected)
  })
})

describe('cn', () => {
  it('joins truthy class names only', () => {
    expect(cn('a', false, null, undefined, '', 'b')).toBe('a b')
  })
})
