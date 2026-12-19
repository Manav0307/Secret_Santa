/** Build-time settings from VITE_* variables (.env.local locally, Amplify branch variables when hosted). */

function required(name: keyof ImportMetaEnv): string {
  const value = import.meta.env[name]
  if (!value) {
    throw new Error(`Missing ${name}. Copy .env.example to .env.local and fill it in.`)
  }
  return String(value)
}

export type Stage = 'dev' | 'prod'

export const config = {
  apiUrl: required('VITE_API_URL').replace(/\/+$/, ''),
  userPoolId: required('VITE_USER_POOL_ID'),
  userPoolClientId: required('VITE_USER_POOL_CLIENT_ID'),
  stage: (import.meta.env.VITE_STAGE === 'prod' ? 'prod' : 'dev') as Stage,
} as const

/** Mirrors the backend's limits (layers/common/santa). */
export const LIMITS = {
  displayNameMax: 50,
  restrictionsPerPerson: 3,
  wishlistItemsMax: 25,
} as const
