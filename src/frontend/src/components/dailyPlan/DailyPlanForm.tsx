import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { DailyPlanFormInput } from '../../types/dailyPlan'
import { findDaysColumn, readPlanHeaders } from '../../utils/dailyPlan'
import FileDropzone from '../common/FileDropzone'

interface DailyPlanFormProps {
  onSubmit: (input: DailyPlanFormInput) => void
  submitting: boolean
}

const fieldStyle = { display: 'flex', flexDirection: 'column' as const, gap: 5, minWidth: 220 }
const labelStyle = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--color-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.02em',
}
const selectStyle = {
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

/**
 * Upload form for POST /microplan. `dip_file` is the micro plan; `day_col` is the column that names the activity
 * days, a required Query parameter on the route (see api/client.ts::submitDailyPlan).
 *
 * The day column is a dropdown of the UPLOADED FILE'S OWN HEADERS (utils/dailyPlan.ts::readPlanHeaders, read in the
 * browser the moment a file is chosen). A header named "Days" (or else one with "day" in it) is preselected, but only
 * when nothing has been chosen yet, so it never overwrites a column the person picked or typed. The person is never
 * kept waiting for that: until the headers arrive the field is a text box that can be typed in, and afterwards
 * "Type a column name instead" switches back to it. Also a text box when the headers cannot be read.
 */
export default function DailyPlanForm({ onSubmit, submitting }: DailyPlanFormProps) {
  const [dipFile, setDipFile] = useState<File | null>(null)
  const [headers, setHeaders] = useState<string[]>([])
  const [dayCol, setDayCol] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [headerReadError, setHeaderReadError] = useState<string | null>(null)
  const [readingHeaders, setReadingHeaders] = useState(false)
  const [typing, setTyping] = useState(false)
  const readId = useRef(0)

  async function handleFileChange(file: File | null) {
    const thisRead = ++readId.current
    setDipFile(file)
    setDayCol('')
    setTyping(false)
    setHeaders([])
    setHeaderReadError(null)
    setReadingHeaders(!!file)
    if (!file) return
    try {
      const fileHeaders = await readPlanHeaders(file)
      if (thisRead !== readId.current) return        // another file was chosen meanwhile
      setHeaders(fileHeaders)
      if (fileHeaders.length === 0) {
        setHeaderReadError('Could not read column headers from this file here — type the column name.')
        return
      }
      const daysDefault = findDaysColumn(fileHeaders)
      if (daysDefault) setDayCol((chosen) => chosen.trim() || daysDefault)
    } catch {
      if (thisRead !== readId.current) return
      setHeaders([])
      setHeaderReadError('Could not read column headers from this file here — type the column name.')
    } finally {
      if (thisRead === readId.current) setReadingHeaders(false)
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!dipFile) {
      setFormError('The micro plan (DIP) file is required.')
      return
    }
    if (!dayCol.trim()) {
      setFormError('Choose the column that names the activity days.')
      return
    }
    setFormError(null)
    onSubmit({ dipFile, dayCol: dayCol.trim() })
  }

  const canSubmit = !!dipFile && !!dayCol.trim() && !submitting
  const useFreeText = headers.length === 0 || typing
  const notInFile = headers.length > 0 && !!dayCol.trim() && !headers.includes(dayCol.trim())

  return (
    <form
      onSubmit={handleSubmit}
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '24px 28px',
        display: 'flex',
        flexDirection: 'column',
        gap: 24,
        marginBottom: 24,
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-end', gap: '20px 40px' }}>
        <FileDropzone
          label="Micro plan (DIP) *"
          hint="A digitized micro plan with a column naming the activity days, for example “Day 1, Day 3”."
          accept=".csv,.xlsx,.xls"
          file={dipFile}
          onChange={handleFileChange}
          fillWidth
        />

        <div style={fieldStyle}>
          <label style={labelStyle} htmlFor="daily-plan-day-col">
            Activity day column (day_col) *
          </label>
          {useFreeText ? (
            <input
              id="daily-plan-day-col"
              type="text"
              value={dayCol}
              onChange={(e) => setDayCol(e.target.value)}
              placeholder="e.g. Days"
              style={selectStyle}
            />
          ) : (
            <select id="daily-plan-day-col" value={dayCol} onChange={(e) => setDayCol(e.target.value)} style={selectStyle}>
              <option value="">Choose a column…</option>
              {headers.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          )}
          {readingHeaders && (
            <span role="status" style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
              Reading the file’s columns… you can type the column name now.
            </span>
          )}
          {!readingHeaders && headers.length > 0 && (
            <button type="button" onClick={() => setTyping((t) => !t)} style={linkStyle}>
              {typing ? 'Pick from the file’s columns instead' : 'Type a column name instead'}
            </button>
          )}
          {notInFile && (
            <span style={{ fontSize: 11, color: 'var(--color-warning)' }}>Not a column in this file — check the spelling.</span>
          )}
        </div>
      </div>

      {headerReadError && <div style={{ color: 'var(--color-text-muted)', fontSize: 11.5 }}>{headerReadError}</div>}

      <div style={{ display: 'flex', gap: 20, alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 320px', fontSize: 11.5, color: 'var(--color-text-muted)' }}>
          One column is added for each campaign day, with “Yes” on the rows where the activity runs that day. The file
          is checked first: if the chosen column is empty or has no day numbers, or the file was expanded already, you
          are told what to fix. The file you upload here is not changed.
        </div>
        <button
          type="submit"
          disabled={!canSubmit}
          style={{
            background: canSubmit ? 'var(--color-primary)' : 'var(--color-text-muted)',
            color: '#fff',
            border: 'none',
            borderRadius: 'var(--radius-md)',
            padding: '9px 20px',
            fontSize: 13,
            fontWeight: 600,
            cursor: canSubmit ? 'pointer' : 'default',
          }}
        >
          {submitting ? 'Expanding…' : 'Expand Daily Plan'}
        </button>
      </div>

      {formError && <div style={{ color: 'var(--color-critical)', fontSize: 12 }}>{formError}</div>}
    </form>
  )
}
