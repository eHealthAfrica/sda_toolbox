import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, submitStandardizeAdmin } from '../../api/client'
import { useJobTracker } from '../../state/jobTracker'
import type { AdminStandardizeFormInput, AdminStandardizeResponse } from '../../types/mlosAdmin'
import { adminStandardizedName } from '../../utils/adminStandardize'
import { loadAdminChanges } from '../../utils/adminChanges'
import type { AdminChangeLoad } from '../../utils/adminChanges'
import { formatBytes } from '../../utils/checkout'
import AdminStandardizeForm from './AdminStandardizeForm'
import AdminIngestNote from './AdminIngestNote'
import AdminChangesTable from './AdminChangesTable'

// MLoS · Standardize admin names (POST /qc/standardize/admin). The endpoint answers with the standardized CSV and,
// in the X-Admin-Summary header, the unique states, LGAs and wards before and after. The page keeps the returned blob
// and offers it as a download, and shows the ingest note beside it. A run that ends with fewer unique names than it
// started with still finishes: the note warns, and the download stays available.
export default function AdminStandardizePage() {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<AdminStandardizeResponse | null>(null)
  const [downloadName, setDownloadName] = useState('mlos_admin_standardized.csv')
  // The names that changed, worked out in the browser from the upload and the output once a run finishes.
  const [changes, setChanges] = useState<AdminChangeLoad | 'loading' | null>(null)
  // Which run the listed changes belong to, so a slow list from an earlier run never lands under a newer one.
  const runRef = useRef(0)
  const { startJob, completeJob, failJob } = useJobTracker()

  async function handleSubmit(input: AdminStandardizeFormInput) {
    if (!input.mlosFile) return
    const file = input.mlosFile
    setSubmitting(true)
    setError(null)
    setResult(null)
    setChanges(null)
    const run = ++runRef.current
    const jobId = startJob('mlos-admin-standardize', file.name)
    try {
      const response = await submitStandardizeAdmin(input)
      setDownloadName(adminStandardizedName(file.name))
      setResult(response)
      completeJob(jobId)
      // The run is finished and its file is ready; listing what changed is a bonus that never holds either back.
      setChanges('loading')
      void loadAdminChanges(file, response.blob, response.summary?.columns ?? null).then((loaded) => {
        if (runRef.current === run) setChanges(loaded)
      })
    } catch (err) {
      if (err instanceof ApiError) {
        const detailText = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
        setError(`${err.message}${detailText ? ` — ${detailText}` : ''}`)
      } else if (err instanceof Error) {
        setError(err.message)
      } else {
        setError('Something went wrong while standardizing the admin names.')
      }
      setResult(null)
      failJob(jobId)
    } finally {
      setSubmitting(false)
    }
  }

  const downloadUrl = useMemo(() => (result ? URL.createObjectURL(result.blob) : null), [result])
  useEffect(() => {
    return () => {
      if (downloadUrl) URL.revokeObjectURL(downloadUrl)
    }
  }, [downloadUrl])

  return (
    <div>
      <AdminStandardizeForm onSubmit={handleSubmit} submitting={submitting} />

      {error && (
        <div
          role="alert"
          style={{
            background: '#fbe6e6',
            border: '1px solid #f0b8b8',
            borderRadius: 'var(--radius-md)',
            padding: '10px 14px',
            fontSize: 12.5,
            color: 'var(--color-critical)',
            marginBottom: 16,
          }}
        >
          {error}
        </div>
      )}

      {submitting && (
        <div role="status" style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '12px 0' }}>
          Matching every LGA and ward to the boundary — this can take a while for a large master list. Keep this page open.
        </div>
      )}

      {result && downloadUrl && (
        <>
          {result.summary ? (
            <AdminIngestNote summary={result.summary} warning={result.warning} />
          ) : (
            result.warning && (
              <div
                role="status"
                style={{
                  borderLeft: '4px solid var(--color-warning)',
                  background: 'var(--color-bg)',
                  borderRadius: 'var(--radius-md)',
                  padding: '9px 12px',
                  fontSize: 12.5,
                  marginBottom: 16,
                }}
              >
                {result.warning}
              </div>
            )
          )}

          <div
            style={{
              background: 'var(--color-surface)',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-lg)',
              boxShadow: 'var(--shadow-sm)',
              padding: '16px 20px',
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              flexWrap: 'wrap',
            }}
          >
            <div style={{ flex: '1 1 260px' }}>
              <div style={{ fontSize: 14, fontWeight: 700 }}>Standardized MLoS is ready</div>
              <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 3 }}>
                📄 {downloadName} — {formatBytes(result.blob.size)}
                {result.summary ? ` — ${result.summary.rows.toLocaleString('en-US')} records` : ''}
              </div>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6 }}>
              <a
                href={downloadUrl}
                download={downloadName}
                style={{
                  background: 'var(--color-primary)',
                  color: '#fff',
                  borderRadius: 'var(--radius-md)',
                  padding: '9px 20px',
                  fontSize: 13,
                  fontWeight: 600,
                  textDecoration: 'none',
                }}
              >
                ⬇ Download standardized CSV
              </a>
              <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                The file is always available, whatever the ingest note says.
              </span>
            </div>
          </div>

          {changes === 'loading' && (
            <div role="status" style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '16px 0' }}>
              Listing the names that changed…
            </div>
          )}
          {changes && changes !== 'loading' && changes.status === 'ready' && (
            <AdminChangesTable set={changes.set} baseName={downloadName} />
          )}
          {changes && changes !== 'loading' && changes.status === 'skipped' && (
            <div
              role="status"
              style={{
                borderLeft: '4px solid var(--color-warning)',
                background: 'var(--color-bg)',
                borderRadius: 'var(--radius-md)',
                padding: '9px 12px',
                fontSize: 12.5,
                margin: '16px 0 24px',
              }}
            >
              The list of changed names is not available for this run. {changes.reason}
            </div>
          )}
        </>
      )}

      {!result && !submitting && !error && (
        <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '24px 0', textAlign: 'center' }}>
          Upload an MLoS above to standardize its state, LGA and ward names to the ward boundary. The ingest note here
          compares the unique states, LGAs and wards before and after.
        </div>
      )}
    </div>
  )
}
