import { describe, expect, it } from 'vitest'
import { authErrorMessage } from './cognitoErrors'
import { isPasswordValid, passwordProblems } from './password'

describe('password rules (Cognito policy: 8+, lower, upper, number; symbols optional)', () => {
  it('accepts a password meeting every rule, with or without symbols', () => {
    expect(isPasswordValid('Winter2026')).toBe(true)
    expect(isPasswordValid('Winter2026!')).toBe(true)
  })

  it.each([
    ['Wint26', ['length']],
    ['WINTER2026', ['lower']],
    ['winter2026', ['upper']],
    ['WinterSnow', ['number']],
    ['', ['length', 'lower', 'upper', 'number']],
  ])('%s is missing %j', (password, missing) => {
    expect(passwordProblems(password)).toEqual(missing)
  })
})

describe('authErrorMessage', () => {
  const err = (name: string) => Object.assign(new Error('raw'), { name })

  it('never reveals whether an account exists', () => {
    expect(authErrorMessage(err('UserNotFoundException'))).toBe(authErrorMessage(err('NotAuthorizedException')))
  })

  it('maps known Cognito errors to plain text', () => {
    expect(authErrorMessage(err('CodeMismatchException'))).toMatch(/code isn't right/)
    expect(authErrorMessage(err('UsernameExistsException'))).toMatch(/already exists/)
    expect(authErrorMessage(err('LimitExceededException'))).toMatch(/Too many attempts/)
  })

  it('falls back to a generic message without leaking the raw error', () => {
    expect(authErrorMessage(err('SomethingNew'))).toBe('Something went wrong. Please try again.')
    expect(authErrorMessage(null)).toBe('Something went wrong. Please try again.')
  })
})
