import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { StandardizeDipFormInput } from '../../types/dipStandardize'
import { readPlanHeaders } from '../../utils/dailyPlan'
import { findDayHeader, findTeamHeader } from '../../utils/dipStandardize'
import ColumnPicker from '../common/ColumnPicker'
import FileDropzone from '../common/FileDropzone'

interface DipStandardizeFormProps {
  onSubmit: (input: StandardizeDipFormInput) => void
  submitting: boolean
}

/**
 * Upload form for POST /microplan/standardize. `dip_file` is the micro plan; `day_col` and `team_col` are the columns
 * to standardize, each picked from a dropdown of the uploaded file's own headers (utils/dailyPlan.ts::readPlanHeaders,
 * read in the browser as soon as a file is chosen). The likeliest column is preselected, only when nothing has been
 * chosen yet, so it never overwrites a column the person picked or typed; either field can be typed in at once, and a
 * column left empty is looked up by the tool. `split_teams` is the checkbox.
 */
export default function DipStandardizeForm({ onSubmit, submitting }: DipStandardizeFormProps) {
  const [dipFile, setDipFile] = useState<File | null>(null)
  const [headers, setHeaders] = useState<string[]>([])
  const [dayCol, setDayCol] = useState('')
  const [teamCol, setTeamCol] = useState('')
  const [splitTeams, setSplitTeams] = useState(true)
  const [readingHeaders, setReadingHeaders] = useState(false)
  const [headerReadError, setHeaderReadError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const readId = useRef(0)

  async function handleFileChange(file: File | null) {
    const thisRead = ++readId.current
    setDipFile(file)
    setDayCol('')
    setTeamCol('')
    setHeaders([])
    setHeaderReadError(null)
    setReadingHeaders(!!file)
    if (!file) return
    try {
      const fileHeaders = await readPlanHeaders(file)
      if (thisRead !== readId.current) return // another file was chosen meanwhile
      setHeaders(fileHeaders)
      if (fileHeaders.length === 0) {
        setHeaderReadError('Could not read column headers from this file here — type the column names, or leave them empty to let the tool find them.')
        return
      }
      const dayDefault = findDayHeader(fileHeaders)
      const teamDefault = findTeamHeader(fileHeaders)
      if (dayDefault) setDayCol((chosen) => chosen.trim() || dayDefault)
      if (teamDefault) setTeamCol((chosen) => chosen.trim() || teamDefault)
    } catch {
      if (thisRead !== readId.current) return
      setHeaders([])
      setHeaderReadError('Could not read column headers from this file here — type the column names, or leave them empty to let the tool find them.')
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
    if (dayCol.trim() && dayCol.trim() === teamCol.trim()) {
      setFormError('The activity day column and the team code column must be different columns.')
      return
    }
    setFormError(null)
    onSubmit({ dipFile, dayCol: dayCol.trim(), teamCol: teamCol.trim(), splitTeams })
  }

  const canSubmit = !!dipFile && !submitting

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
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-start', gap: '20px 40px' }}>
        <FileDropzone
          label="Micro plan (DIP) *"
          hint="A digitized micro plan with an activity day column and a team code column."
          accept=".csv,.xlsx,.xls"
          file={dipFile}
          onChange={handleFileChange}
          fillWidth
        />

        <ColumnPicker
          id="standardize-day-col"
          label="Activity day column (day_col)"
          headers={headers}
          reading={readingHeaders}
          value={dayCol}
          onChange={setDayCol}
          emptyLabel="Let the tool find it"
          hint="Becomes “Day 1, 3”: every digit written is a day."
        />

        <ColumnPicker
          id="standardize-team-col"
          label="Team code column (team_col)"
          headers={headers}
          reading={readingHeaders}
          value={teamCol}
          onChange={setTeamCol}
          emptyLabel="Let the tool find it"
        />
      </div>

      {headerReadError && <div style={{ color: 'var(--color-text-muted)', fontSize: 11.5 }}>{headerReadError}</div>}

      <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12.5, cursor: 'pointer' }}>
        <input type="checkbox" checked={splitTeams} onChange={(e) => setSplitTeams(e.target.checked)} style={{ marginTop: 2 }} />
        <span>
          <strong>One row per team.</strong>{' '}
          <span style={{ color: 'var(--color-text-muted)' }}>
            Settlements with Multiple teams are split into individual rows (Untick to maintain cell)
          </span>
        </span>
      </label>

      <div style={{ display: 'flex', gap: 20, alignItems: 'center', justifyContent: 'flex-end', flexWrap: 'wrap' }}>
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
          {submitting ? 'Standardizing…' : 'Standardize DIP'}
        </button>
      </div>

      {formError && <div style={{ color: 'var(--color-critical)', fontSize: 12 }}>{formError}</div>}
    </form>
  )
}
