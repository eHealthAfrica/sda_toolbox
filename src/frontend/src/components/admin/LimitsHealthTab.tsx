import { fetchReady, fetchUploadLimit } from '../../api/client'
import ReadyPanel from '../reliability/ReadyPanel'
import { Card, EmptyNote, buttonStyle } from '../reliability/reliabilityShared'
import { useAdminData } from './useAdminData'

function formatLimit(mb: number | null): string {
  if (mb === null) return 'No limit'
  return mb >= 1024 ? `${(mb / 1024).toFixed(mb % 1024 === 0 ? 0 : 1)} GB` : `${mb} MB`
}

interface LimitsHealthTabProps {
  active: boolean
}

/** Admin → Limits & health: the upload limit the API enforces and the live readiness checks. Read-only:
 *  the limit comes from MAX_UPLOAD_MB in the server's environment, so changing it needs a restart. */
export default function LimitsHealthTab({ active }: LimitsHealthTabProps) {
  const limit = useAdminData(fetchUploadLimit, active, 0)
  const ready = useAdminData(fetchReady, active, 30_000)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Card title="Upload limit" sub="Applied to every tool that accepts a file. Over-limit uploads are refused with the reason, before any work starts">
        {limit.state === 'loading' && !limit.data && <EmptyNote>Loading…</EmptyNote>}
        {limit.state === 'unavailable' && <EmptyNote>This backend has no /upload-limit route.</EmptyNote>}
        {limit.state === 'error' && !limit.data && <EmptyNote>Could not read the upload limit from the backend.</EmptyNote>}
        {limit.data && (
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
            <span className="stat-value tabular" style={{ margin: 0 }}>
              {formatLimit(limit.data.max_upload_mb)}
            </span>
            <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
              per request. Set by <code>MAX_UPLOAD_MB</code> on the server; changing it needs a restart.
            </span>
          </div>
        )}
      </Card>

      <Card
        title="Service health"
        sub="Live checks from GET /ready"
        right={
          <button type="button" style={buttonStyle} onClick={ready.reload}>
            Re-check
          </button>
        }
      >
        <ReadyPanel report={ready.data} unavailable={ready.state === 'unavailable'} />
        {ready.state === 'error' && !ready.data && <EmptyNote>Could not reach the backend to run the checks.</EmptyNote>}
      </Card>
    </div>
  )
}
