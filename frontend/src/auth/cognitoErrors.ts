/** Plain-language text for Cognito / Amplify Auth errors (matched by the error's `name`). */
const MESSAGES: Record<string, string> = {
  NotAuthorizedException: 'Incorrect email or password.',
  UserNotFoundException: 'Incorrect email or password.',
  UsernameExistsException: 'An account with this email already exists. Try signing in instead.',
  UserNotConfirmedException: 'Please verify your email address first.',
  CodeMismatchException: "That code isn't right. Check the email and try again.",
  ExpiredCodeException: 'That code has expired. Request a new one.',
  InvalidPasswordException: "The password doesn't meet the requirements below.",
  InvalidParameterException: 'Some details are not valid. Please check the form.',
  LimitExceededException: 'Too many attempts. Please wait a few minutes and try again.',
  TooManyRequestsException: 'Too many attempts. Please wait a few minutes and try again.',
  TooManyFailedAttemptsException: 'Too many attempts. Please wait a few minutes and try again.',
  CodeDeliveryFailureException: "We couldn't send the email. Please try again in a moment.",
  UserAlreadyAuthenticatedException: "You're already signed in.",
  NetworkError: "Can't reach the sign-in service. Check your connection and try again.",
  EmptySignInUsername: 'Enter your email address.',
  EmptySignInPassword: 'Enter your password.',
  EmptySignUpUsername: 'Enter your email address.',
  EmptySignUpPassword: 'Enter a password.',
  EmptyConfirmSignUpCode: 'Enter the code from the email.',
  EmptyConfirmResetPasswordConfirmationCode: 'Enter the code from the email.',
}

export function authErrorMessage(error: unknown): string {
  const name = (error as { name?: string } | null)?.name
  if (name && MESSAGES[name]) return MESSAGES[name]
  return 'Something went wrong. Please try again.'
}

export function authErrorName(error: unknown): string | undefined {
  return (error as { name?: string } | null)?.name
}
