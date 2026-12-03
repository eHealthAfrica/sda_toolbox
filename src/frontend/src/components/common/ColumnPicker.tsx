import { useState } from 'react'

interface ColumnPickerProps {
  id: string
  label: string
  /** The uploaded file's own headers; empty until they are read (or when they cannot be). */
  headers: string[]
  /** True while the headers are still being read. */
  reading: boolean
  value: string
  onChange: (value: string) => void
  /** What an empty choice means, shown as the first option and as the text box's placeholder. */
  emptyLabel: string
  /** Shown under the field. */
  hint?: string
}

const labelStyle = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--color-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.02em',
}
const controlStyle = {
  padding: '7px 9px',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  fontSize: 12.5,
  minWidth: 220,
}
const linkStyle = {
  alignSelf: 'flex-start' as const,
  background: 'transparent',
  border: 'none',
  padding: 0,
  color: 'var(--color-primary)',
  fontSize: 11,
  fontWeight: 600,
  cursor: 'pointer',
}

// A column field that is never in the way. It is a dropdown of the uploaded file's own headers; until those are read
// (or when they cannot be) it is a text box that can be typed in at once, and "Type a column name instead" switches
// to it later. A name that is not in the file is flagged, not blocked: the backend checks it and says what to fix.
export default function ColumnPicker({ id, label, headers, reading, value, onChange, emptyLabel, hint }: ColumnPickerProps) {
  const [typing, setTyping] = useState(false)
  const useText = headers.length === 0 || typing
  const notInFile = headers.length > 0 && !!value.trim() && !headers.includes(value.trim())

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 5, minWidth: 220 }}>
      <label style={labelStyle} htmlFor={id}>
        {label}
      </label>
      {useText ? (
        <input
          id={id}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={emptyLabel}
          style={controlStyle}
        />
      ) : (
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)} style={controlStyle}>
          <option value="">{emptyLabel}</option>
          {headers.map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>
      )}
      {reading && (
        <span role="status" style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
          Reading the file’s columns… you can type the column name now.
        </span>
      )}
      {!reading && headers.length > 0 && (
        <button type="button" onClick={() => setTyping((t) => !t)} style={linkStyle}>
          {typing ? 'Pick from the file’s columns instead' : 'Type a column name instead'}
        </button>
      )}
      {notInFile && (
        <span style={{ fontSize: 11, color: 'var(--color-warning)' }}>Not a column in this file — check the spelling.</span>
      )}
      {hint && !notInFile && <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{hint}</span>}
    </div>
  )
}
