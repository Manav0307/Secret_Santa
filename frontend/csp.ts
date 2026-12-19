import type { Plugin } from 'vite'

/*
 * Content-Security-Policy for the production build. Amplify Gen 3 can't send custom response
 * headers for a static site, so the policy is delivered as a <meta http-equiv> tag instead.
 * connect-src names exactly this branch's API (from VITE_API_URL) and Cognito.
 * A meta CSP ignores frame-ancestors, so framing is refused in src/main.tsx instead.
 */

/** The origin (scheme + host) of the API URL, e.g. https://abc.execute-api.ap-southeast-2.amazonaws.com. */
export function apiOrigin(apiUrl: string): string {
  const url = new URL(apiUrl)
  if (url.protocol !== 'https:') throw new Error(`VITE_API_URL must be https, got ${url.protocol}`)
  return url.origin
}

/** Cognito's regional endpoint, from the user pool id ("ap-southeast-2_XXXX"). */
export function cognitoOrigin(userPoolId: string): string {
  const region = userPoolId.split('_')[0]
  if (!/^[a-z]{2}(-[a-z]+)+-\d$/.test(region)) throw new Error(`Unexpected user pool id: ${userPoolId}`)
  return `https://cognito-idp.${region}.amazonaws.com`
}

export function buildCsp(apiUrl: string, userPoolId: string): string {
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self' ${apiOrigin(apiUrl)} ${cognitoOrigin(userPoolId)}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    'upgrade-insecure-requests',
  ].join('; ')
}

/** Adds the CSP meta tag to index.html on `vite build` only (the dev server needs inline HMR code). */
export function cspPlugin(env: Record<string, string>): Plugin {
  return {
    name: 'secret-santa-csp',
    apply: 'build',
    transformIndexHtml() {
      if (!env.VITE_API_URL || !env.VITE_USER_POOL_ID) {
        throw new Error('VITE_API_URL and VITE_USER_POOL_ID must be set for a production build')
      }
      return [
        {
          tag: 'meta',
          attrs: { 'http-equiv': 'Content-Security-Policy', content: buildCsp(env.VITE_API_URL, env.VITE_USER_POOL_ID) },
          injectTo: 'head-prepend',
        },
      ]
    },
    generateBundle(_options, bundle) {
      for (const file of Object.values(bundle)) {
        const text = file.type === 'asset' && typeof file.source === 'string' ? file.source : ''
        if (inlinedFont(text)) this.error(`${file.fileName} inlines a data: font, which the CSP blocks`)
      }
    },
  }
}

/** True when CSS embeds a font as a data: URL (blocked by font-src 'self'). */
export function inlinedFont(css: string): boolean {
  return /url\(\s*["']?data:(font\/|application\/(font|x-font))/i.test(css)
}
