import { describe, expect, it } from 'vitest'
import { apiOrigin, buildCsp, cognitoOrigin } from './csp'

describe('production CSP', () => {
  const csp = buildCsp('https://abc123.execute-api.ap-southeast-2.amazonaws.com/v1', 'ap-southeast-2_AbCdEf')

  it('lets the app talk only to its own API and Cognito', () => {
    expect(csp).toContain(
      "connect-src 'self' https://abc123.execute-api.ap-southeast-2.amazonaws.com https://cognito-idp.ap-southeast-2.amazonaws.com",
    )
  })

  it('allows no inline or third-party code', () => {
    expect(csp).toContain("script-src 'self'")
    expect(csp).toContain("style-src 'self'")
    expect(csp).toContain("object-src 'none'")
    expect(csp).not.toMatch(/unsafe-(inline|eval)|\*/)
  })

  it('rejects a non-https API and an odd pool id', () => {
    expect(() => apiOrigin('http://api.example/v1')).toThrow(/https/)
    expect(() => cognitoOrigin('nonsense')).toThrow()
  })
})
