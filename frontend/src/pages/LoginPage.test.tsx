import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as cognito from '../auth/cognito'
import { fakeAuth, renderWithProviders } from '../test/render'
import { LoginPage } from './LoginPage'

vi.mock('../auth/cognito', () => ({
  signInWithPassword: vi.fn(),
  registerAccount: vi.fn(),
  confirmAccount: vi.fn(),
  resendCode: vi.fn(),
  startPasswordReset: vi.fn(),
  finishPasswordReset: vi.fn(),
}))

const mocked = vi.mocked(cognito)
const cognitoError = (name: string) => Object.assign(new Error('raw cognito text'), { name })

function renderLogin(route = '/login', auth = fakeAuth({ status: 'signedOut' })) {
  return renderWithProviders(<LoginPage />, { route, path: '/login', auth })
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('LoginPage: sign in', () => {
  it('shows the sample layout with no prefilled data', () => {
    renderLogin()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeInTheDocument()
    expect(screen.getByText('Private Secret Santa exchanges, thoughtfully matched.')).toBeInTheDocument()
    expect(screen.getByLabelText('Email address')).toHaveValue('')
    expect(screen.getByLabelText('Password')).toHaveValue('')
    expect(screen.getByRole('tab', { name: 'Sign In' })).toHaveAttribute('aria-selected', 'true')
  })

  it('validates before calling Cognito', async () => {
    renderLogin()
    await userEvent.click(screen.getByRole('button', { name: 'Sign In to Secret Santa' }))
    expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()
    expect(screen.getByText('Enter your password.')).toBeInTheDocument()
    expect(mocked.signInWithPassword).not.toHaveBeenCalled()
  })

  it('signs in and refreshes the session', async () => {
    mocked.signInWithPassword.mockResolvedValue('done')
    const { auth } = renderLogin()
    await userEvent.type(screen.getByLabelText('Email address'), 'test1@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Winter2026')
    await userEvent.click(screen.getByRole('button', { name: 'Sign In to Secret Santa' }))
    await waitFor(() => expect(auth.refresh).toHaveBeenCalled())
    expect(mocked.signInWithPassword).toHaveBeenCalledWith('test1@example.com', 'Winter2026')
  })

  it('shows a plain error for a wrong password', async () => {
    mocked.signInWithPassword.mockRejectedValue(cognitoError('NotAuthorizedException'))
    renderLogin()
    await userEvent.type(screen.getByLabelText('Email address'), 'test1@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong')
    await userEvent.click(screen.getByRole('button', { name: 'Sign In to Secret Santa' }))
    expect(await screen.findByText('Incorrect email or password.')).toBeInTheDocument()
    expect(screen.queryByText('raw cognito text')).not.toBeInTheDocument()
  })

  it('sends unverified users to the code screen with a fresh code', async () => {
    mocked.signInWithPassword.mockResolvedValue('confirm_sign_up')
    mocked.resendCode.mockResolvedValue()
    renderLogin()
    await userEvent.type(screen.getByLabelText('Email address'), 'new@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Winter2026')
    await userEvent.click(screen.getByRole('button', { name: 'Sign In to Secret Santa' }))
    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
    expect(mocked.resendCode).toHaveBeenCalledWith('new@example.com')
  })

  it('shows the notice left by a sign-out', () => {
    renderLogin('/login', fakeAuth({ status: 'signedOut', notice: 'This account has been deleted.' }))
    expect(screen.getByText('This account has been deleted.')).toBeInTheDocument()
  })

  it('mentions the invitation when coming from an invite link', () => {
    renderLogin('/login?next=%2Fjoin%2Fabc')
    expect(screen.getByText('Sign in or create an account to open your invitation.')).toBeInTheDocument()
  })
})

describe('LoginPage: create account and verify', () => {
  it('signs up with the display name, verifies the code, then signs in', async () => {
    mocked.registerAccount.mockResolvedValue()
    mocked.confirmAccount.mockResolvedValue()
    mocked.signInWithPassword.mockResolvedValue('done')
    const { auth } = renderLogin()

    await userEvent.click(screen.getByRole('tab', { name: 'Create Account' }))
    expect(screen.getByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Display name'), 'Ananya Nair')
    await userEvent.type(screen.getByLabelText('Email address'), 'ananya@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'winter')
    expect(screen.getByText('An uppercase letter').closest('li')?.className).not.toContain('text-success')

    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }))
    expect(screen.getByText("The password doesn't meet the requirements yet.")).toBeInTheDocument()
    expect(mocked.registerAccount).not.toHaveBeenCalled()

    await userEvent.type(screen.getByLabelText('Password'), 'Snow26')
    expect(screen.getByText('An uppercase letter').closest('li')?.className).toContain('text-success')
    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }))
    expect(mocked.registerAccount).toHaveBeenCalledWith('ananya@example.com', 'winterSnow26', 'Ananya Nair')

    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
    expect(screen.getByText(/ananya@example.com/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Verification code'), '12ab3456')
    expect(screen.getByLabelText('Verification code')).toHaveValue('123456')
    await userEvent.click(screen.getByRole('button', { name: 'Verify Email' }))

    await waitFor(() => expect(auth.refresh).toHaveBeenCalled())
    expect(mocked.confirmAccount).toHaveBeenCalledWith('ananya@example.com', '123456')
    expect(mocked.signInWithPassword).toHaveBeenCalledWith('ananya@example.com', 'winterSnow26')
  })

  it('maps a wrong code and can resend it', async () => {
    mocked.registerAccount.mockResolvedValue()
    mocked.confirmAccount.mockRejectedValue(cognitoError('CodeMismatchException'))
    mocked.resendCode.mockResolvedValue()
    renderLogin()
    await userEvent.click(screen.getByRole('tab', { name: 'Create Account' }))
    await userEvent.type(screen.getByLabelText('Display name'), 'Kabir')
    await userEvent.type(screen.getByLabelText('Email address'), 'kabir@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Winter2026')
    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }))
    await screen.findByRole('heading', { name: 'Check your email' })

    await userEvent.type(screen.getByLabelText('Verification code'), '000000')
    await userEvent.click(screen.getByRole('button', { name: 'Verify Email' }))
    expect(await screen.findByText(/code isn't right/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Send a new code' }))
    expect(await screen.findByText(/A new code is on its way/)).toBeInTheDocument()
    expect(mocked.resendCode).toHaveBeenCalledWith('kabir@example.com')
  })

  it('reports an existing account', async () => {
    mocked.registerAccount.mockRejectedValue(cognitoError('UsernameExistsException'))
    renderLogin()
    await userEvent.click(screen.getByRole('tab', { name: 'Create Account' }))
    await userEvent.type(screen.getByLabelText('Display name'), 'Rahul')
    await userEvent.type(screen.getByLabelText('Email address'), 'rahul@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Winter2026')
    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }))
    expect(await screen.findByText(/already exists/)).toBeInTheDocument()
  })
})

describe('LoginPage: forgot password', () => {
  it('sends a code, sets a new password, then asks to sign in', async () => {
    mocked.startPasswordReset.mockResolvedValue()
    mocked.finishPasswordReset.mockResolvedValue()
    renderLogin()
    await userEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))
    expect(screen.getByRole('heading', { name: 'Reset your password' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Email address'), 'test1@example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Send Reset Code' }))
    expect(mocked.startPasswordReset).toHaveBeenCalledWith('test1@example.com')

    expect(await screen.findByRole('heading', { name: 'Choose a new password' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Verification code'), '654321')
    await userEvent.type(screen.getByLabelText('New password'), 'NewWinter27')
    await userEvent.click(screen.getByRole('button', { name: 'Set New Password' }))

    expect(await screen.findByText('Password changed. Sign in with your new password.')).toBeInTheDocument()
    expect(mocked.finishPasswordReset).toHaveBeenCalledWith('test1@example.com', '654321', 'NewWinter27')
    expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeInTheDocument()
    expect(screen.getByLabelText('Email address')).toHaveValue('test1@example.com')
  })

  it('goes back to sign in', async () => {
    renderLogin()
    await userEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))
    await userEvent.click(screen.getByRole('button', { name: 'Back to sign in' }))
    expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeInTheDocument()
  })
})
