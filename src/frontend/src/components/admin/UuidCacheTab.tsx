import { useState } from 'react'
import { ApiError, clearUuidCache, fetchUuidCache } from '../../api/client'
import { relativeTime } from '../../utils/reliability'
import { Card, EmptyNote, buttonStyle } from '../reliability/reliabilityShared'
import { useAdminData } from './useAdminData'

interface UuidCacheTabProps {
  active: boolean
}

/**
 * Admin → UUID cache. The "cache" is the list of UUIDs the UUID Checker has handed out as available and
 * reserved, so the same UUID is never given to two people. Clearing it releases every reservation (the
 * backend's DELETE /uuid_cache). Do it after a new MLoS version has been loaded: the reserved UUIDs are in
 * it by then, so the settlements check finds them and the reservations are no longer needed.
 */
export default function UuidCacheTab({ active }: UuidCacheTabProps) {
  const info = useAdminData(fetchUuidCache, active, 0)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const [failure, setFailure] = useState<string | null>(null)

  async function handleClear() {
    setBusy(true)
    setFailure(null)
    setResult(null)
    try {
      const { cleared } = await clearUuidCache()
      setResult(`Cleared ${cleared.toLocaleString()} reserved UUID${cleared === 1 ? '' : 's'}.`)
      setConfirming(false)
      info.reload()
    } catch (error) {
      setFailure(error instanceof ApiError || error instanceof Error ? error.message : 'Could not clear the reservations.')
    } finally {
      setBusy(false)
    }
  }

  const count = info.data?.count ?? 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Card
        title="Reserved UUIDs"
        sub="UUIDs the UUID Checker reported as available are reserved so they are not handed out twice"
        right={
          <button type="button" style={buttonStyle} onClick={info.reload}>
            Refresh
          </button>
        }
      >
        {info.state === 'loading' && !info.data && <EmptyNote>Loading…</EmptyNote>}
        {info.state === 'unavailable' && <EmptyNote>This backend has no GET /uuid_cache route yet.</EmptyNote>}
        {info.state === 'error' && !info.data && <EmptyNote>Could not read the reservations from the backend.</EmptyNote>}
        {info.data && (
          <div className="grid grid-g3">
            <div className="stat-tile">
              <div className="stat-label">Reserved now</div>
              <div className="stat-value tabular">{info.data.count.toLocaleString()}</div>
              <div className="stat-foot">UUIDs held back from the checker</div>
            </div>
            <div className="stat-tile">
              <div className="stat-label">Oldest reservation</div>
              <div className="stat-value" style={{ fontSize: 18 }}>
                {info.data.oldest ? relativeTime(info.data.oldest) : '—'}
              </div>
              <div className="stat-foot">{info.data.oldest ? new Date(info.data.oldest).toLocaleString() : 'nothing reserved'}</div>
            </div>
            <div className="stat-tile">
              <div className="stat-label">Newest reservation</div>
              <div className="stat-value" style={{ fontSize: 18 }}>
                {info.data.newest ? relativeTime(info.data.newest) : '—'}
              </div>
              <div className="stat-foot">{info.data.newest ? new Date(info.data.newest).toLocaleString() : 'nothing reserved'}</div>
            </div>
          </div>
        )}
      </Card>

      <Card title="Clear the reservations" sub="Do this after a new MLoS version has been loaded">
        <div style={{ fontSize: 12.5, lineHeight: 1.6, color: 'var(--color-text-secondary)', maxWidth: 680 }}>
          The reserved UUIDs have been adopted into the new MLoS by then, so the settlements check finds them and the reservations are no
          longer needed. Clearing early lets a UUID that has not reached the MLoS yet be handed out a second time. Nothing is deleted from the
          settlements database.
        </div>

        {!confirming ? (
          <div style={{ marginTop: 14 }}>
            <button
              type="button"
              style={{ ...buttonStyle, color: 'var(--color-critical)', opacity: count === 0 ? 0.5 : 1 }}
              disabled={count === 0 || info.state !== 'ok'}
              onClick={() => {
                setResult(null)
                setFailure(null)
                setConfirming(true)
              }}
            >
              Clear reservations…
            </button>
          </div>
        ) : (
          <div
            role="alertdialog"
            aria-label="Confirm clearing the reservations"
            style={{ marginTop: 14, border: '1px solid var(--color-critical)', borderRadius: 'var(--radius-md)', padding: 14, maxWidth: 520 }}
          >
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 4 }}>
              Clear {count.toLocaleString()} reserved UUID{count === 1 ? '' : 's'}?
            </div>
            <div style={{ fontSize: 12, color: 'var(--color-text-secondary)', marginBottom: 12 }}>
              This cannot be undone. Anyone checking a UUID afterwards sees it as available again unless it is already in the MLoS.
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleClear()}
                style={{ ...buttonStyle, border: 'none', background: 'var(--color-critical)', color: '#fff', opacity: busy ? 0.6 : 1 }}
              >
                {busy ? 'Clearing…' : 'Yes, clear them'}
              </button>
              <button type="button" disabled={busy} style={buttonStyle} onClick={() => setConfirming(false)}>
                Cancel
              </button>
            </div>
          </div>
        )}

        {result && (
          <div role="status" style={{ marginTop: 12, fontSize: 12.5, color: 'var(--color-good)' }}>
            {result}
          </div>
        )}
        {failure && (
          <div role="alert" style={{ marginTop: 12, fontSize: 12.5, color: 'var(--color-critical)' }}>
            {failure}
          </div>
        )}
      </Card>
    </div>
  )
}
