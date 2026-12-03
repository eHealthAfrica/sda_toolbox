import { useState } from 'react'
import type { FormEvent } from 'react'
import FileDropzone from '../common/FileDropzone'
import { findDayOfActivityColumn, findTeamColumn } from '../../utils/columns'
import { parseFileRows, summariseStates } from '../../utils/dipGeneratorParse'
import type { DipRunOptions, IngestState, ZipLayout } from '../../types/dipGenerator'

interface DipGeneratorFormProps {
  onSubmit: (options: DipRunOptions) => void
  submitting: boolean
}

const fieldStyle = { display: 'flex', flexDirection: 'column' as const, gap: 5 }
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
}
const linkButtonStyle = {
  background: 'none',
  border: 'none',
  padding: 0,
  color: 'var(--color-primary)',
  fontSize: 11.5,
  fontWeight: 600,
  cursor: 'pointer',
}
const NONE_OPTION = ''

// Upload form for POST /dip/generator — a compiled DIP, an optional
// validate_dip toggle (which requires a Team Allocation file when on — see
// the top-of-file comment in DipGeneratorPage.tsx: turning this on crashes
// every batch with a KeyError rather than actually validating anything, so
// use Microplan · Validate DIP for real validation instead), a client-only
// "LGAs per batch" control that drives the batching workaround in
// utils/dipGeneratorParse.ts (not a real backend parameter), the Team /
// Day-of-activity column pickers, and — for a DIP with a State column — a
// state picker and the zip layout.
//
// Those two column pickers are populated from the UPLOADED FILE'S OWN HEADERS
// (utils/dipGeneratorParse.ts::parseFileRows, read client-side the moment a
// file is chosen), same pattern as DailyReportForm's Day/Cumulative pickers.
// Each defaults to whatever findTeamColumn/findDayOfActivityColumn
// auto-detects, but is freely overridable — added specifically because that
// auto-detect is a narrow rule (e.g. a column named "Days" rather than "Day"
// won't match the regex) with previously no way to correct it. Neither column
// is a real /dip/generator parameter — both only sharpen this page's OWN
// client-side ingest note and per-team "Days" display (see buildIngestNote/
// buildAnalysis); the backend independently re-detects the day column itself
// when it actually generates PDFs, so an override here can't change what rows
// the backend drops, only how accurately this page predicts it.
//
// The same read lists the states in the file (summariseStates), every one
// ticked to start with. Unticking a state skips it entirely: none of its rows
// are sent. The zip layout ("a folder per state", the default, or all PDFs
// together) only changes how the finished downloads are packed.
export default function DipGeneratorForm({ onSubmit, submitting }: DipGeneratorFormProps) {
  const [dipFile, setDipFile] = useState<File | null>(null)
  const [validateDip, setValidateDip] = useState(false)
  const [teamAllocationFile, setTeamAllocationFile] = useState<File | null>(null)
  const [batchSize, setBatchSize] = useState(3)
  const [layout, setLayout] = useState<ZipLayout>('state')
  const [headers, setHeaders] = useState<string[]>([])
  const [teamColumn, setTeamColumn] = useState<string>(NONE_OPTION)
  const [dayColumn, setDayColumn] = useState<string>(NONE_OPTION)
  const [fileStates, setFileStates] = useState<IngestState[]>([])
  const [stateColumn, setStateColumn] = useState<string | null>(null)
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [headerReadError, setHeaderReadError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  async function handleFileChange(file: File | null) {
    setDipFile(file)
    setTeamColumn(NONE_OPTION)
    setDayColumn(NONE_OPTION)
    setHeaderReadError(null)
    setFileStates([])
    setStateColumn(null)
    setTicked(new Set())
    if (!file) {
      setHeaders([])
      return
    }
    try {
      const parsed = await parseFileRows(file)
      setHeaders(parsed.headers)
      if (parsed.headers.length === 0) {
        setHeaderReadError('Could not read column headers from this file client-side — enter the column names below directly.')
        return
      }
      setTeamColumn(findTeamColumn(parsed.headers) ?? NONE_OPTION)
      setDayColumn(findDayOfActivityColumn(parsed.headers) ?? NONE_OPTION)
      const summary = summariseStates(parsed, null, null, null)
      setStateColumn(summary.stateColumn)
      setFileStates(summary.states)
      setTicked(new Set(summary.states.map((s) => s.name)))
    } catch {
      setHeaders([])
      setHeaderReadError('Could not read column headers from this file client-side — enter the column names below directly.')
    }
  }

  // A file with a state column (and at least one state in it) gets the picker; without one there is nothing to choose.
  const hasStates = !!stateColumn && fileStates.some((s) => s.name !== '')
  const tickedCount = fileStates.filter((s) => ticked.has(s.name)).length

  function toggleState(name: string, on: boolean) {
    setTicked((prev) => {
      const next = new Set(prev)
      if (on) next.add(name)
      else next.delete(name)
      return next
    })
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!dipFile) {
      setFormError('A compiled DIP file is required.')
      return
    }
    if (validateDip && !teamAllocationFile) {
      setFormError('A Team Allocation file is required when validation is switched on.')
      return
    }
    if (hasStates && tickedCount === 0) {
      setFormError('Pick at least one state to generate.')
      return
    }
    setFormError(null)
    onSubmit({
      dipFile,
      validateDip,
      teamAllocationFile: validateDip ? teamAllocationFile : null,
      batchSize,
      teamColumn: teamColumn || null,
      dayColumn: dayColumn || null,
      states: hasStates ? fileStates.filter((s) => ticked.has(s.name)).map((s) => s.name) : null,
      layout,
    })
  }

  const canSubmit = !!dipFile && (!validateDip || !!teamAllocationFile) && (!hasStates || tickedCount > 0) && !submitting
  const useFreeText = headers.length === 0
  const runLabel = submitting
    ? 'Generating…'
    : hasStates && fileStates.length > 1
      ? tickedCount === fileStates.length
        ? `Generate DIPs for all ${tickedCount} states ▸`
        : tickedCount === 0
          ? 'Pick a state to generate'
          : `Generate DIPs for ${tickedCount} state${tickedCount === 1 ? '' : 's'} ▸`
      : 'Generate DIPs ▸'

  return (
    <form
      onSubmit={handleSubmit}
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '16px 18px',
        marginBottom: 16,
      }}
    >
      <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Run settings</h2>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
        Upload the compiled DIP — one file can hold several states, and each is generated on its own. Turn on validation to
        also require the ward Team Allocation file — see the design note below before relying on that toggle for anything.
      </div>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
        <FileDropzone label="DIP / Settlements file (.csv / .xlsx)" accept=".csv,.xlsx,.xls" file={dipFile} onChange={handleFileChange} fillWidth />
        {validateDip && (
          <FileDropzone
            label="Team Allocation file (.xlsx / .csv)"
            accept=".csv,.xlsx,.xls"
            file={teamAllocationFile}
            onChange={setTeamAllocationFile}
            fillWidth
          />
        )}
        <div style={fieldStyle}>
          <label style={labelStyle}>Team column</label>
          {useFreeText ? (
            <input
              type="text"
              value={teamColumn}
              onChange={(e) => setTeamColumn(e.target.value)}
              placeholder="e.g. Team Code"
              style={{ ...selectStyle, minWidth: 160 }}
            />
          ) : (
            <select value={teamColumn} onChange={(e) => setTeamColumn(e.target.value)} style={{ ...selectStyle, minWidth: 160 }}>
              <option value={NONE_OPTION}>Not set</option>
              {headers.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          )}
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>Day-of-activity column</label>
          {useFreeText ? (
            <input
              type="text"
              value={dayColumn}
              onChange={(e) => setDayColumn(e.target.value)}
              placeholder="e.g. Day"
              style={{ ...selectStyle, minWidth: 160 }}
            />
          ) : (
            <select value={dayColumn} onChange={(e) => setDayColumn(e.target.value)} style={{ ...selectStyle, minWidth: 160 }}>
              <option value={NONE_OPTION}>Not set</option>
              {headers.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          )}
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>LGAs per batch</label>
          <select value={batchSize} onChange={(e) => setBatchSize(Number(e.target.value))} style={{ ...selectStyle, minWidth: 130 }}>
            <option value={1}>1</option>
            <option value={3}>3 (default)</option>
            <option value={5}>5</option>
            <option value={10}>10</option>
            <option value={9999}>All (one request per state)</option>
          </select>
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>Download zip layout</label>
          <select value={layout} onChange={(e) => setLayout(e.target.value as ZipLayout)} style={{ ...selectStyle, minWidth: 190 }}>
            <option value="state">Folder per state (recommended)</option>
            <option value="flat">Flat — all PDFs together</option>
          </select>
        </div>
        <button
          type="submit"
          disabled={!canSubmit}
          style={{
            background: 'var(--color-primary)',
            color: '#fff',
            border: 'none',
            borderRadius: 'var(--radius-md)',
            padding: '9px 20px',
            fontSize: 12.5,
            fontWeight: 600,
            cursor: canSubmit ? 'pointer' : 'default',
            opacity: canSubmit ? 1 : 0.6,
          }}
        >
          {runLabel}
        </button>
      </div>
      {hasStates && (
        <fieldset style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', margin: '12px 0 0', padding: '10px 12px' }}>
          <legend style={{ ...labelStyle, padding: '0 6px' }}>States to generate</legend>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            {fileStates.map((s) => {
              const on = ticked.has(s.name)
              return (
                <label
                  key={s.name}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 7,
                    padding: '6px 10px',
                    border: `1px solid ${on ? 'var(--color-primary)' : 'var(--color-border)'}`,
                    borderRadius: 'var(--radius-md)',
                    background: on ? '#eaf1fb' : 'var(--color-surface)',
                    fontSize: 12.5,
                    cursor: 'pointer',
                    opacity: on ? 1 : 0.7,
                  }}
                >
                  <input type="checkbox" checked={on} onChange={(e) => toggleState(s.name, e.target.checked)} disabled={submitting} />
                  <b>{s.name || '(no state)'}</b>
                  <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                    {s.lgas.toLocaleString()} LGA{s.lgas === 1 ? '' : 's'} · {s.rows.toLocaleString()} rows
                  </span>
                </label>
              )
            })}
            {fileStates.length > 1 && (
              <>
                <button type="button" onClick={() => setTicked(new Set(fileStates.map((s) => s.name)))} style={linkButtonStyle}>
                  Select all
                </button>
                <button type="button" onClick={() => setTicked(new Set())} style={linkButtonStyle}>
                  Select none
                </button>
              </>
            )}
          </div>
          <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 8 }}>
            Read from the <b>{stateColumn}</b> column. An unticked state is skipped entirely — none of its rows are sent. Batches
            never cross a state, so a failed batch names its state and LGAs.
          </div>
        </fieldset>
      )}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 0 3px' }}>
        <input
          type="checkbox"
          id="validateDipToggle"
          checked={validateDip}
          onChange={(e) => setValidateDip(e.target.checked)}
          style={{ width: 15, height: 15, cursor: 'pointer' }}
        />
        <label htmlFor="validateDipToggle" style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--color-text)', cursor: 'pointer' }}>
          Validate against Team Allocation before generating (validate_dip)
        </label>
      </div>
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 2 }}>
        Off by default. Switching this on requires the Team Allocation upload above — see the design note for why it
        doesn't otherwise change what you get back.
      </div>
      {headerReadError && <div style={{ marginTop: 10, color: 'var(--color-text-muted)', fontSize: 11.5 }}>{headerReadError}</div>}
      {dipFile && !headerReadError && (
        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 6 }}>
          Team/Day-of-activity columns are auto-filled from the file above (override if the guess looks wrong) — they
          only sharpen the ingest note and per-team "Days" column below, not what actually gets generated.
        </div>
      )}
      {formError && <div style={{ marginTop: 10, color: 'var(--color-critical)', fontSize: 12 }}>{formError}</div>}
    </form>
  )
}
