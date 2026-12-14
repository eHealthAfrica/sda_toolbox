import { IS_SANDBOX } from '../../api/session'
import '../../auth/auth.css'

/** A strip across the top of the sandbox so nobody mistakes it for the live Toolbox. Renders nothing on the live app. */
export default function SandboxStrip() {
  if (!IS_SANDBOX) return null
  return (
    <div className="sandbox-strip" role="note">
      SANDBOX — for testing. Runs here are kept apart from the live Toolbox and do not count in its success rate, incidents or alerts.
    </div>
  )
}
