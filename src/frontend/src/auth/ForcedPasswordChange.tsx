import { useAuth } from './AuthContext'
import ChangePasswordForm from './ChangePasswordForm'
import { BrandHeader, PoweredBy } from './LoginPage'
import './auth.css'

/** Shown instead of the app while the account still has the password an administrator set. */
export default function ForcedPasswordChange() {
  const { user, replaceUser, signOut } = useAuth()
  return (
    <div className="auth-screen">
      <div className="auth-card">
        <BrandHeader />
        <h1 className="auth-title">Choose your own password</h1>
        <p className="auth-lead">
          {user ? `Welcome, ${user.name}. ` : ''}The password you signed in with was set by an administrator. Choose one only you know before you
          continue. Enter the one you just signed in with as the current password.
        </p>
        <ChangePasswordForm onChanged={replaceUser} />
        <button type="button" className="auth-link" onClick={() => void signOut()}>
          Sign out
        </button>
      </div>
      <PoweredBy />
    </div>
  )
}
