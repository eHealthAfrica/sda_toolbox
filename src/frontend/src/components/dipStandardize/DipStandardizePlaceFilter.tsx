import { useMemo } from 'react'
import type { CSSProperties } from 'react'
import type { DipAnalysis, DipRow } from '../../utils/dipStandardize'

// State, LGA, ward and settlement filters for the records frame (DipStandardizeRecords). The page narrows everything it
// shows with them: the cards, the charts and both tabs (standardized records and records to review), so a person can
// look at one place at a time. State, LGA and ward are
// lists that narrow each other (an LGA list only holds the LGAs of the chosen state, and so on); the settlement is typed,
// since a file can hold thousands, and the settlements of the chosen place are offered as suggestions. A filter is only
// shown for a column the file has.

export interface PlaceFilter {
  state: string
  lga: string
  ward: string
  settlement: string
}

export const EMPTY_PLACE: PlaceFilter = { state: '', lga: '', ward: '', settlement: '' }

export function placeIsActive(place: PlaceFilter): boolean {
  return !!(place.state || place.lga || place.ward || place.settlement.trim())
}

function valueOf(row: DipRow, column: string | null): string {
  return column ? (row[column] ?? '').trim() : ''
}

/** Whether a row (of the standardized sheet or the review sheet) is in the chosen place. A filter on a column the file lacks is ignored. */
export function rowInPlace(row: DipRow, analysis: DipAnalysis, place: PlaceFilter): boolean {
  if (place.state && analysis.stateColumn && valueOf(row, analysis.stateColumn) !== place.state) return false
  if (place.lga && analysis.lgaColumn && valueOf(row, analysis.lgaColumn) !== place.lga) return false
  if (place.ward && analysis.wardColumn && valueOf(row, analysis.wardColumn) !== place.ward) return false
  const typed = place.settlement.trim().toLowerCase()
  if (typed && analysis.settlementColumn && !valueOf(row, analysis.settlementColumn).toLowerCase().includes(typed)) return false
  return true
}

const MAX_SUGGESTIONS = 200

function distinct(rows: DipRow[], column: string | null): string[] {
  const seen = new Set<string>()
  for (const row of rows) {
    const value = valueOf(row, column)
    if (value) seen.add(value)
  }
  return Array.from(seen).sort((a, b) => a.localeCompare(b))
}

const labelStyle: CSSProperties = { display: 'flex', flexDirection: 'column', gap: 3, fontSize: 11, color: 'var(--color-text-muted)', fontWeight: 600 }
const controlStyle: CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface-2)',
  padding: '6px 8px',
  fontSize: 12.5,
  color: 'var(--color-text)',
  minWidth: 150,
  maxWidth: 220,
  font: 'inherit',
}

interface DipStandardizePlaceFilterProps {
  analysis: DipAnalysis
  place: PlaceFilter
  onChange: (place: PlaceFilter) => void
}

export default function DipStandardizePlaceFilter({ analysis, place, onChange }: DipStandardizePlaceFilterProps) {
  const { stateColumn, lgaColumn, wardColumn, settlementColumn } = analysis
  const allRows = useMemo(() => [...analysis.rows, ...analysis.review], [analysis.rows, analysis.review])

  const states = useMemo(() => distinct(allRows, stateColumn), [allRows, stateColumn])
  const lgas = useMemo(
    () => distinct(allRows.filter((row) => rowInPlace(row, analysis, { ...EMPTY_PLACE, state: place.state })), lgaColumn),
    [allRows, analysis, place.state, lgaColumn],
  )
  const wards = useMemo(
    () => distinct(allRows.filter((row) => rowInPlace(row, analysis, { ...EMPTY_PLACE, state: place.state, lga: place.lga })), wardColumn),
    [allRows, analysis, place.state, place.lga, wardColumn],
  )
  const settlements = useMemo(
    () =>
      distinct(
        allRows.filter((row) => rowInPlace(row, analysis, { ...EMPTY_PLACE, state: place.state, lga: place.lga, ward: place.ward })),
        settlementColumn,
      ).slice(0, MAX_SUGGESTIONS),
    [allRows, analysis, place.state, place.lga, place.ward, settlementColumn],
  )

  if (!stateColumn && !lgaColumn && !wardColumn && !settlementColumn) return null

  // Choosing a wider place clears the narrower ones, which may not exist in it.
  const setState = (state: string) => onChange({ ...place, state, lga: '', ward: '' })
  const setLga = (lga: string) => onChange({ ...place, lga, ward: '' })

  return (
    <div
      role="group"
      aria-label="Filter records by place"
      style={{
        display: 'flex',
        alignItems: 'flex-end',
        gap: 12,
        flexWrap: 'wrap',
        padding: '10px 12px',
        marginBottom: 12,
        background: 'var(--color-surface-2)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
      }}
    >
      {stateColumn && (
        <label style={labelStyle}>
          State
          <select value={place.state} onChange={(e) => setState(e.target.value)} style={controlStyle}>
            <option value="">All states</option>
            {states.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
      )}
      {lgaColumn && (
        <label style={labelStyle}>
          LGA
          <select value={place.lga} onChange={(e) => setLga(e.target.value)} style={controlStyle}>
            <option value="">All LGAs</option>
            {lgas.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>
      )}
      {wardColumn && (
        <label style={labelStyle}>
          Ward
          <select value={place.ward} onChange={(e) => onChange({ ...place, ward: e.target.value })} style={controlStyle}>
            <option value="">All wards</option>
            {wards.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
      )}
      {settlementColumn && (
        <label style={labelStyle}>
          Settlement
          <input
            type="search"
            list="dip-standardize-settlements"
            value={place.settlement}
            onChange={(e) => onChange({ ...place, settlement: e.target.value })}
            placeholder="Type a name"
            autoComplete="off"
            style={controlStyle}
          />
          <datalist id="dip-standardize-settlements">
            {settlements.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </label>
      )}
      {placeIsActive(place) && (
        <button
          type="button"
          onClick={() => onChange(EMPTY_PLACE)}
          style={{ background: 'transparent', border: 'none', color: 'var(--color-primary)', fontSize: 12, fontWeight: 600, cursor: 'pointer', padding: '8px 4px' }}
        >
          Clear place filters
        </button>
      )}
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginLeft: 'auto', alignSelf: 'center' }}>
        Applies to the cards, charts and records on this page.
      </div>
    </div>
  )
}
