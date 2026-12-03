import { useMemo } from 'react'
import type { CSSProperties } from 'react'
import type { GeneratedTeamDip, TeamType } from '../../types/dipGenerator'
import { EMPTY_TEAM_FILTER, TEAM_TYPES, TEAM_TYPE_LABEL, distinctSorted, filterIsActive, withPlace } from '../../utils/dipGeneratorFilter'
import type { TeamFilter } from '../../utils/dipGeneratorFilter'

interface DipGeneratorFilterBarProps {
  teams: GeneratedTeamDip[] // every generated team: the lists below are read from them
  filter: TeamFilter
  onChange: (filter: TeamFilter) => void
  hasStates: boolean
}

const labelStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 3,
  fontSize: 11,
  color: 'var(--color-text-muted)',
  fontWeight: 600,
}
const controlStyle: CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface-2)',
  padding: '6px 8px',
  fontSize: 12.5,
  color: 'var(--color-text)',
  minWidth: 140,
  maxWidth: 220,
  font: 'inherit',
}
const chipStyle: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 4,
  background: '#eaf1fb',
  color: 'var(--color-primary)',
  borderRadius: 20,
  padding: '2px 4px 2px 9px',
  fontSize: 11,
  fontWeight: 600,
}
const chipButtonStyle: CSSProperties = {
  background: 'transparent',
  border: 'none',
  color: 'inherit',
  cursor: 'pointer',
  fontSize: 13,
  lineHeight: 1,
  padding: '0 4px',
}

// State, LGA and ward filters (each list only holds the places inside the one chosen before it), the team type and a
// search, in the frame of the team table. The filter is the page's: the title cards, the chart and the preview follow it
// too, and clicking a bar of the chart sets it from the other side. A DIP with no state in it has no state list and its
// LGA list is always available; with states, an LGA is picked inside its state and a ward inside its LGA.
export default function DipGeneratorFilterBar({ teams, filter, onChange, hasStates }: DipGeneratorFilterBarProps) {
  const states = useMemo(() => distinctSorted(teams.map((t) => t.state)), [teams])
  const lgas = useMemo(
    () => distinctSorted(teams.filter((t) => !filter.state || t.state === filter.state).map((t) => t.lga)),
    [teams, filter.state],
  )
  const wards = useMemo(
    () =>
      distinctSorted(
        teams.filter((t) => (!filter.state || t.state === filter.state) && (!filter.lga || t.lga === filter.lga)).map((t) => t.ward),
      ),
    [teams, filter.state, filter.lga],
  )

  const lgaDisabled = hasStates && !filter.state
  const wardDisabled = !filter.lga

  const chips: { label: string; clear: () => void }[] = []
  if (filter.state) chips.push({ label: filter.state, clear: () => onChange(withPlace(filter, 'state', '')) })
  if (filter.lga) chips.push({ label: filter.lga, clear: () => onChange(withPlace(filter, 'lga', '')) })
  if (filter.ward) chips.push({ label: filter.ward, clear: () => onChange(withPlace(filter, 'ward', '')) })
  if (filter.type) chips.push({ label: filter.type, clear: () => onChange({ ...filter, type: '' }) })
  if (filter.search.trim()) chips.push({ label: `“${filter.search.trim()}”`, clear: () => onChange({ ...filter, search: '' }) })

  return (
    <div
      role="group"
      aria-label="Filter team DIPs"
      style={{
        padding: '10px 12px',
        marginBottom: 12,
        background: 'var(--color-surface-2)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, flexWrap: 'wrap' }}>
        {hasStates && (
          <label style={labelStyle}>
            State
            <select value={filter.state} onChange={(e) => onChange(withPlace(filter, 'state', e.target.value))} style={controlStyle}>
              <option value="">All states</option>
              {states.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        )}
        <label style={labelStyle}>
          LGA
          <select
            value={filter.lga}
            onChange={(e) => onChange(withPlace(filter, 'lga', e.target.value))}
            disabled={lgaDisabled}
            style={{ ...controlStyle, opacity: lgaDisabled ? 0.6 : 1 }}
          >
            <option value="">{lgaDisabled ? 'All LGAs (pick a state)' : 'All LGAs'}</option>
            {lgas.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label style={labelStyle}>
          Ward
          <select
            value={filter.ward}
            onChange={(e) => onChange(withPlace(filter, 'ward', e.target.value))}
            disabled={wardDisabled}
            style={{ ...controlStyle, opacity: wardDisabled ? 0.6 : 1 }}
          >
            <option value="">{wardDisabled ? 'All wards (pick an LGA)' : 'All wards'}</option>
            {wards.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
        <label style={labelStyle}>
          Team type
          <select
            value={filter.type}
            onChange={(e) => onChange({ ...filter, type: e.target.value as TeamType | '' })}
            style={{ ...controlStyle, minWidth: 130 }}
          >
            <option value="">All types</option>
            {TEAM_TYPES.map((type) => (
              <option key={type} value={type}>
                {TEAM_TYPE_LABEL[type]}
              </option>
            ))}
          </select>
        </label>
        <label style={labelStyle}>
          Search
          <input
            type="search"
            value={filter.search}
            onChange={(e) => onChange({ ...filter, search: e.target.value })}
            placeholder="File name or team code"
            autoComplete="off"
            style={{ ...controlStyle, minWidth: 190 }}
          />
        </label>
      </div>
      {filterIsActive(filter) && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 10 }}>
          {chips.map((chip, i) => (
            <span key={`${chip.label}-${i}`} style={chipStyle}>
              {chip.label}
              <button type="button" onClick={chip.clear} aria-label={`Clear filter ${chip.label}`} style={chipButtonStyle}>
                ×
              </button>
            </span>
          ))}
          {chips.length > 1 && (
            <button
              type="button"
              onClick={() => onChange(EMPTY_TEAM_FILTER)}
              style={{ background: 'transparent', border: 'none', color: 'var(--color-primary)', fontSize: 11.5, fontWeight: 600, cursor: 'pointer', padding: '2px 4px' }}
            >
              Clear all
            </button>
          )}
          <span style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--color-text-muted)' }}>
            Applies to the cards, chart, preview and table on this page.
          </span>
        </div>
      )}
    </div>
  )
}
