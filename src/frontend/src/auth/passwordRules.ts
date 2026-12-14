// The checks the browser makes before a new password is sent, so the person sees the problem at once. The
// server applies the same rules (toolbox/auth/passwords.py) and has the last word.

export const MIN_PASSWORD_LENGTH = 10

export function newPasswordProblems(password: string, confirmation: string, current = ''): string[] {
  const problems: string[] = []
  if (password.length < MIN_PASSWORD_LENGTH) problems.push(`Use at least ${MIN_PASSWORD_LENGTH} characters.`)
  if (password.trim() !== password) problems.push('Do not start or end the password with a space.')
  if (current && password === current) problems.push('Choose a password you are not using now.')
  if (confirmation !== password) problems.push('The two passwords do not match.')
  return problems
}
