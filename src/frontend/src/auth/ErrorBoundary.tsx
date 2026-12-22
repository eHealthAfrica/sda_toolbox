import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'
import { useAuth } from './AuthContext'

interface Props {
  children: ReactNode
  onSignOut: () => void
}

interface State {
  error: Error | null
}

/**
 * Catches a screen that crashes while it draws. Without it React removes the whole page and the person is left
 * with a blank window and no clue why. This shows the message instead, and logs the details to the browser
 * console, so a crash can be reported with its cause.
 */
class Boundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('The page crashed while drawing:', error, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="crash-screen" role="alert">
        <div className="crash-card">
          <h1 className="crash-card__title">Something went wrong on this page</h1>
          <p className="crash-card__lead">
            The Toolbox hit an error while showing the page. Nothing you ran was changed. Reload to try again, and if it
            happens again send the message below (and the red error in the browser console, F12) to the Toolbox team.
          </p>
          <pre className="crash-card__error">{error.message || String(error)}</pre>
          <div className="crash-card__actions">
            <button type="button" className="auth-submit" onClick={() => window.location.reload()}>
              Reload the page
            </button>
            <button type="button" className="crash-card__secondary" onClick={this.props.onSignOut}>
              Sign out
            </button>
          </div>
        </div>
      </div>
    )
  }
}

export default function ErrorBoundary({ children }: { children: ReactNode }) {
  const { signOut } = useAuth()
  return <Boundary onSignOut={() => void signOut()}>{children}</Boundary>
}
