/**
 * The only module that talks to Amplify Auth (Cognito user pool, SRP flow, WebClient without a
 * secret). Everything else calls these functions, which keeps the screens easy to test.
 */
import { Amplify } from 'aws-amplify'
import {
  confirmResetPassword,
  confirmSignUp,
  fetchAuthSession,
  getCurrentUser,
  resendSignUpCode,
  resetPassword,
  signIn,
  signOut,
  signUp,
} from 'aws-amplify/auth'
import { config } from '../config'

export function configureAmplify(): void {
  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId: config.userPoolId,
        userPoolClientId: config.userPoolClientId,
        loginWith: { email: true },
        signUpVerificationMethod: 'code',
      },
    },
  })
}

export interface SessionUser {
  userId: string
  email: string | null
}

/** The signed-in user, or null. */
export async function currentUser(): Promise<SessionUser | null> {
  try {
    const user = await getCurrentUser()
    const session = await fetchAuthSession()
    const email = session.tokens?.idToken?.payload?.email
    return { userId: user.userId, email: typeof email === 'string' ? email : null }
  } catch {
    return null
  }
}

export type SignInOutcome = 'done' | 'confirm_sign_up' | 'new_password_required' | 'reset_password' | 'other'

export async function signInWithPassword(email: string, password: string): Promise<SignInOutcome> {
  const { isSignedIn, nextStep } = await signIn({
    username: email.trim(),
    password,
    options: { authFlowType: 'USER_SRP_AUTH' },
  })
  if (isSignedIn || nextStep.signInStep === 'DONE') return 'done'
  switch (nextStep.signInStep) {
    case 'CONFIRM_SIGN_UP':
      return 'confirm_sign_up'
    case 'CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED':
      return 'new_password_required'
    case 'RESET_PASSWORD':
      return 'reset_password'
    default:
      return 'other'
  }
}

export async function registerAccount(email: string, password: string, displayName: string): Promise<void> {
  await signUp({
    username: email.trim(),
    password,
    // `name` becomes the profile's display name (PostConfirmation -> fn-auth-sync).
    options: { userAttributes: { email: email.trim(), name: displayName.trim() } },
  })
}

export async function confirmAccount(email: string, code: string): Promise<void> {
  await confirmSignUp({ username: email.trim(), confirmationCode: code.trim() })
}

export async function resendCode(email: string): Promise<void> {
  await resendSignUpCode({ username: email.trim() })
}

export async function startPasswordReset(email: string): Promise<void> {
  await resetPassword({ username: email.trim() })
}

export async function finishPasswordReset(email: string, code: string, newPassword: string): Promise<void> {
  await confirmResetPassword({ username: email.trim(), confirmationCode: code.trim(), newPassword })
}

export async function signOutEverywhere(): Promise<void> {
  try {
    await signOut()
  } catch {
    // Already signed out or offline: the local session is cleared either way.
  }
}
