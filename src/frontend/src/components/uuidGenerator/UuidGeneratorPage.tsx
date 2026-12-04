import { useState } from 'react'
import { ApiError, generateUuids } from '../../api/client'
import { MAX_GENERATE_UUIDS, type GeneratedUuids } from '../../types/uuidChecker'
import { downloadCsv } from '../../utils/csvExport'
import { UUID_AVAILABILITY_COLORS } from '../../utils/colors'
import { useJobTracker } from '../../state/jobTracker'
import StatCard from '../common/StatCard'

const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'

// UUID Generator (GET /uuid_generate) — new UUIDs for new settlements. The backend checks each against the MLoS and the
// reservations (via the batch checker), replaces any that are taken, and reserves the ones it returns, so
// they will not be handed out again.
export default function UuidGeneratorPage() {
  const [countText, setCountText] = useState('10')
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<GeneratedUuids | null>(null)
  const [copied, setCopied] = useState(false)
  const { startJob, completeJob, failJob } = useJobTracker()

  const count = Number(countText)
  const valid = Number.isInteger(count) && count >= 1 && count <= MAX_GENERATE_UUIDS

  async function handleGenerate() {
    if (!valid) return
    setGenerating(true)
    setError(null)
    setCopied(false)
    const jobId = startJob('uuid-generator', `${count.toLocaleString()} UUIDs`)
    try {
      setResult(await generateUuids(count))
      completeJob(jobId)
    } catch (err) {
      if (err instanceof ApiError) {
        const detailText = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
        setError(`${err.message}${detailText ? ` — ${detailText}` : ''}`)
      } else if (err instanceof Error) {
        setError(err.message)
      } else {
        setError('Something went wrong while generating UUIDs.')
      }
      setResult(null)
      failJob(jobId)
    } finally {
      setGenerating(false)
    }
  }

  async function handleCopy() {
    if (!result) return
    try {
      await navigator.clipboard.writeText(result.uuids.join('\n'))
      setCopied(true)
    } catch {
      setError('Could not copy to the clipboard — use the CSV download instead.')
    }
  }

  function handleDownload() {
    if (!result) return
    downloadCsv('generated_uuids.csv', result.uuids.map((uuid) => ({ uuid })))
  }

  const buttonDisabled = generating || !valid

  return (
    <div>
      <div
        style={{
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
          borderRadius: 'var(--radius-lg)',
          boxShadow: 'var(--shadow-sm)',
          padding: 20,
          marginBottom: 24,
        }}
      >
        <label style={{ display: 'block', fontSize: 12.5, fontWeight: 600, marginBottom: 6 }} htmlFor="uuid-generate-count">
          Number of UUIDs *
        </label>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            id="uuid-generate-count"
            type="number"
            min={1}
            max={MAX_GENERATE_UUIDS}
            step={1}
            value={countText}
            onChange={(e) => setCountText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleGenerate()
            }}
            style={{
              width: 140,
              padding: '8px 10px',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              fontSize: 13,
            }}
          />
          <button
            type="button"
            onClick={handleGenerate}
            disabled={buttonDisabled}
            style={{
              background: buttonDisabled ? 'var(--color-text-muted)' : 'var(--color-primary)',
              color: '#fff',
              border: 'none',
              borderRadius: 'var(--radius-md)',
              padding: '9px 22px',
              fontSize: 13,
              fontWeight: 600,
              cursor: buttonDisabled ? 'default' : 'pointer',
            }}
          >
            {generating ? 'Generating…' : 'Generate'}
          </button>
        </div>
        <div style={{ marginTop: 8, fontSize: 12, color: valid || !countText ? 'var(--color-text-muted)' : 'var(--color-critical)' }}>
          {valid || !countText
            ? `Between 1 and ${MAX_GENERATE_UUIDS.toLocaleString()}. Generated UUIDs are reserved straight away, so only generate what you need.`
            : `Enter a whole number between 1 and ${MAX_GENERATE_UUIDS.toLocaleString()}.`}
        </div>

        {error && <div style={{ color: 'var(--color-critical)', fontSize: 12, marginTop: 10 }}>{error}</div>}
      </div>

      {result && (
        <section>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              <StatCard
                label="Generated"
                value={result.uuids.length.toLocaleString()}
                accentColor={UUID_AVAILABILITY_COLORS.Available}
                hint="checked and reserved"
              />
              <StatCard
                label="Replaced"
                value={result.regenerated.toLocaleString()}
                accentColor="#2c5f9e"
                hint="already taken, regenerated"
              />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              {[
                { label: copied ? '✓ Copied' : 'Copy all', onClick: handleCopy },
                { label: '⬇ Download (CSV)', onClick: handleDownload },
              ].map((b) => (
                <button
                  key={b.label}
                  type="button"
                  onClick={b.onClick}
                  style={{
                    background: 'var(--color-surface)',
                    border: '1px solid var(--color-primary)',
                    color: 'var(--color-primary)',
                    borderRadius: 'var(--radius-md)',
                    padding: '9px 18px',
                    fontSize: 13,
                    fontWeight: 600,
                    cursor: 'pointer',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {b.label}
                </button>
              ))}
            </div>
          </div>

          <textarea
            readOnly
            value={result.uuids.join('\n')}
            rows={Math.min(result.uuids.length, 16)}
            aria-label="Generated UUIDs"
            style={{
              width: '100%',
              padding: '8px 10px',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              fontSize: 12.5,
              fontFamily: MONO,
              background: 'var(--color-bg)',
              resize: 'vertical',
            }}
          />
        </section>
      )}

      {!result && !generating && (
        <div style={{ color: 'var(--color-text-muted)', fontSize: 13 }}>
          Enter how many UUIDs you need and press Generate. Each one is checked against the MLoS and the reservations
          before it is handed out.
        </div>
      )}
    </div>
  )
}
