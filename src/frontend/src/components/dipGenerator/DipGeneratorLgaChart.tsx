import { useMemo } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { GeneratedTeamDip, TeamType } from '../../types/dipGenerator'
import {
  TEAM_TYPES,
  TEAM_TYPE_COLOR,
  TEAM_TYPE_LABEL,
  drillBars,
  drillLevel,
  scopeTeamsIgnoringPlace,
  withPlace,
} from '../../utils/dipGeneratorFilter'
import type { DrillBar, DrillLevel, TeamFilter } from '../../utils/dipGeneratorFilter'

interface DipGeneratorDrillChartProps {
  teams: GeneratedTeamDip[]
  filter: TeamFilter
  onFilterChange: (filter: TeamFilter) => void
  hasStates: boolean
}

const ROW_HEIGHT = 24

const crumbStyle = {
  background: 'none',
  border: 'none',
  padding: 0,
  color: 'var(--color-primary)',
  fontSize: 12,
  fontWeight: 600,
  cursor: 'pointer',
} as const

// The team DIPs counted from state level down: one bar per state, then (after a click, or after choosing a state in the
// filter bar) one per LGA of that state, then one per ward of that LGA. The same TeamFilter drives the cards, the
// preview and the table, so a click here narrows all of them, and a filter chosen there redraws this. Each bar is split by
// team type (H2H, SP, FP); the toggle above narrows the whole page to one type. The team-type and search filters apply
// to the bars; the place filters decide which level is drawn (at ward level the chosen ward stays bright, the rest dim).
// A DIP with no state column starts at LGA level. (The file name is kept from the LGA-only chart this replaced.)
export default function DipGeneratorDrillChart({ teams, filter, onFilterChange, hasStates }: DipGeneratorDrillChartProps) {
  const level = drillLevel(filter, hasStates)
  const base = useMemo(() => scopeTeamsIgnoringPlace(teams, filter), [teams, filter])
  const pool = useMemo(
    () => base.filter((t) => (!filter.state || t.state === filter.state) && (!filter.lga || t.lga === filter.lga)),
    [base, filter.state, filter.lga],
  )
  const bars = useMemo(() => drillBars(pool, level), [pool, level])
  const present = TEAM_TYPES.filter((type) => pool.some((t) => t.teamType === type))
  const chartHeight = Math.max(240, bars.length * ROW_HEIGHT + 40)

  const title =
    level === 'state'
      ? 'Team DIPs by state'
      : level === 'lga'
        ? filter.state
          ? `Team DIPs by LGA — ${filter.state}`
          : 'Team DIPs by LGA'
        : `Team DIPs by ward — ${filter.lga}${filter.state ? `, ${filter.state}` : ''}`
  const hint =
    level === 'state'
      ? 'Click a state to drill into its LGAs.'
      : level === 'lga'
        ? 'Click an LGA to see its wards.'
        : 'Click a ward to list its teams below; click it again to clear.'

  function drill(key: string) {
    if (level === 'state') onFilterChange(withPlace(filter, 'state', key))
    else if (level === 'lga') onFilterChange(withPlace(filter, 'lga', key))
    else onFilterChange(withPlace(filter, 'ward', filter.ward === key ? '' : key))
  }

  const crumbs: { label: string; onClick?: () => void }[] = []
  if (hasStates) {
    crumbs.push({ label: 'All states', onClick: filter.state ? () => onFilterChange(withPlace(filter, 'state', '')) : undefined })
    if (filter.state) crumbs.push({ label: filter.state, onClick: filter.lga ? () => onFilterChange(withPlace(filter, 'lga', '')) : undefined })
  } else {
    crumbs.push({ label: 'All LGAs', onClick: filter.lga ? () => onFilterChange(withPlace(filter, 'lga', '')) : undefined })
  }
  if (filter.lga) crumbs.push({ label: filter.lga, onClick: filter.ward ? () => onFilterChange(withPlace(filter, 'ward', '')) : undefined })
  if (filter.ward) crumbs.push({ label: filter.ward })

  const typeButtons: { type: TeamType | ''; label: string }[] = [
    { type: '', label: 'All' },
    ...TEAM_TYPES.map((type) => ({ type, label: type })),
  ]

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: 16,
        marginBottom: 16,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>{title}</h2>
          <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 10 }}>
            {hint} Bars show the number of team PDFs, split by team type.
          </div>
        </div>
        <div role="group" aria-label="Team type" style={{ display: 'flex', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
          {typeButtons.map(({ type, label }) => (
            <button
              key={label}
              type="button"
              onClick={() => onFilterChange({ ...filter, type })}
              aria-pressed={filter.type === type}
              style={{
                border: 'none',
                borderRight: '1px solid var(--color-border)',
                background: filter.type === type ? 'var(--color-primary)' : 'var(--color-surface)',
                color: filter.type === type ? '#fff' : 'var(--color-text-muted)',
                padding: '5px 11px',
                fontSize: 11.5,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <nav aria-label="Chart level" style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', fontSize: 12, marginBottom: 10 }}>
        {crumbs.map((crumb, i) => (
          <span key={`${crumb.label}-${i}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            {i > 0 && <span style={{ color: 'var(--color-text-muted)' }}>›</span>}
            {crumb.onClick ? (
              <button type="button" onClick={crumb.onClick} style={crumbStyle}>
                {crumb.label}
              </button>
            ) : (
              <b>{crumb.label}</b>
            )}
          </span>
        ))}
      </nav>

      {bars.length === 0 ? (
        <div style={{ padding: 40, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 13 }}>
          {teams.length === 0 ? 'No team DIPs came back yet.' : 'No teams match the current filters.'}
        </div>
      ) : (
        <>
          <div style={{ maxHeight: 520, overflowY: 'auto' }}>
            <ResponsiveContainer width="100%" height={chartHeight}>
              <BarChart data={bars} layout="vertical" margin={{ left: 8, right: 24, top: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--color-border)" />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="key" width={140} tick={{ fontSize: 11 }} interval={0} />
                <Tooltip content={<BarTooltip level={level} />} cursor={{ fill: 'rgba(44,95,158,0.06)' }} />
                {TEAM_TYPES.map((type) => (
                  <Bar
                    key={type}
                    dataKey={type}
                    name={TEAM_TYPE_LABEL[type]}
                    stackId="teams"
                    fill={TEAM_TYPE_COLOR[type]}
                    barSize={14}
                    cursor="pointer"
                    onClick={(entry: DrillBar) => drill(entry.key)}
                  >
                    {bars.map((bar) => (
                      <Cell
                        key={bar.key}
                        fill={TEAM_TYPE_COLOR[type]}
                        fillOpacity={level === 'ward' && filter.ward && filter.ward !== bar.key ? 0.35 : 1}
                      />
                    ))}
                  </Bar>
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', fontSize: 11.5, color: 'var(--color-text-muted)', marginTop: 8 }}>
            {present.map((type) => (
              <span key={type} style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <i style={{ width: 10, height: 10, borderRadius: 2, background: TEAM_TYPE_COLOR[type], display: 'inline-block' }} />
                {TEAM_TYPE_LABEL[type]}
              </span>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

interface BarTooltipProps {
  active?: boolean
  payload?: { payload: DrillBar }[]
  level: DrillLevel
}

function BarTooltip({ active, payload, level }: BarTooltipProps) {
  const bar = active && payload && payload.length > 0 ? payload[0].payload : null
  if (!bar) return null
  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
        boxShadow: 'var(--shadow-sm)',
        padding: '8px 10px',
        fontSize: 11.5,
        lineHeight: 1.5,
      }}
    >
      <div style={{ fontWeight: 700 }}>{bar.key || '(no name)'}</div>
      <div>{bar.total.toLocaleString()} team PDFs</div>
      <div style={{ color: 'var(--color-text-muted)' }}>
        H2H {bar.H2H.toLocaleString()} · SP {bar.SP.toLocaleString()} · FP {bar.FP.toLocaleString()}
      </div>
      {level === 'state' && (
        <div style={{ color: 'var(--color-text-muted)' }}>
          {bar.lgas.toLocaleString()} LGA{bar.lgas === 1 ? '' : 's'} · {bar.wards.toLocaleString()} ward{bar.wards === 1 ? '' : 's'}
        </div>
      )}
      {level === 'lga' && (
        <div style={{ color: 'var(--color-text-muted)' }}>
          {bar.wards.toLocaleString()} ward{bar.wards === 1 ? '' : 's'}
        </div>
      )}
    </div>
  )
}
