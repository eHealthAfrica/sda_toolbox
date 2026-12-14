import { useState } from 'react'
import { clearDataWarnings, dismissDataWarning, useDataWarnings } from '../../state/dataWarnings'
import { findingLabel } from '../../utils/dataWarnings'
import { monoStyle } from '../reliability/reliabilityShared'

/**
 * Shows the data-check warnings that came back in this session (the `X-Data-Warning` header of a tool run), so a
 * finding such as "40% of rows have no coordinates" is seen when the run finishes instead of only in the logs.
 * Shown on every page under the page title; nothing is rendered while there are none. Each warning stays until
 * it is dismissed. The runs that keep their own warning in the result card (Checkout, Daily plan, Standardize DIP)
 * are not repeated here.
 */
export default function DataWarningBanner() {
  const warnings = useDataWarnings()
  const [open, setOpen] = useState(false)

  if (warnings.length === 0) return null

  const total = warnings.reduce((sum, w) => sum + w.findings.length, 0)
  const button = {
    border: 'none',
    background: 'none',
    padding: 0,
    color: 'var(--color-primary)',
    fontSize: 12,
    fontWeight: 600,
    cursor: 'pointer',
  } as const

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderLeft: '4px solid var(--color-warning)',
        borderRadius: 'var(--radius-md)',
        padding: '9px 12px',
        marginBottom: 14,
        fontSize: 12.5,
      }}
    >
      <div style={{ display: 'flex', gap: 14, alignItems: 'center', flexWrap: 'wrap' }}>
        <strong style={{ fontWeight: 600 }}>
          {total === 1 ? '1 data check found something' : `${total} data checks found something`} in {warnings.length === 1 ? 'a recent run' : `${warnings.length} recent runs`}.
        </strong>
        <span style={{ color: 'var(--color-text-secondary)' }}>The results are still produced; check the input if the numbers look off.</span>
        <span style={{ marginLeft: 'auto', display: 'inline-flex', gap: 14 }}>
          <button type="button" style={button} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            {open ? 'Hide details' : 'Show details'}
          </button>
          <button type="button" style={button} onClick={clearDataWarnings}>
            Dismiss all
          </button>
        </span>
      </div>

      {open && (
        <ul style={{ listStyle: 'none', margin: '10px 0 0', padding: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
          {warnings.map((warning) => (
            <li key={warning.id} style={{ borderTop: '1px solid var(--color-border)', paddingTop: 8 }}>
              <div style={{ display: 'flex', gap: 10, alignItems: 'baseline', flexWrap: 'wrap' }}>
                <span style={{ ...monoStyle, color: 'var(--color-text-secondary)' }}>{warning.path}</span>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{new Date(warning.at).toLocaleTimeString()}</span>
                <button type="button" style={{ ...button, marginLeft: 'auto', fontWeight: 500 }} onClick={() => dismissDataWarning(warning.id)}>
                  Dismiss
                </button>
              </div>
              <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                {warning.findings.map((finding, index) => (
                  <li key={`${finding.code}-${index}`} style={{ marginBottom: 2 }}>
                    <span style={{ fontWeight: 600 }}>{findingLabel(finding.code)}:</span> {finding.message}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
