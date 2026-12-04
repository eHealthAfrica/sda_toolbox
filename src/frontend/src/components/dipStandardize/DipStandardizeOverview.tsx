import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { DipAnalysis, StateStanding } from '../../utils/dipStandardize'
import StatCard from '../common/StatCard'

export type DipIssue = 'no-day' | 'no-team'

interface DipStandardizeOverviewProps {
  analysis: DipAnalysis
  selectedDay: number | null
  issue: DipIssue | null
  /** The bar of "Teams by days worked" that is picked (teams working this many days), or null. */
  selectedWorkdays: number | null
  onSelectDay: (day: number | null) => void
  onSelectIssue: (issue: DipIssue | null) => void
  onSelectWorkdays: (daysWorked: number | null) => void
}

const ROWS_COLOR = '#2c5f9e'
const TEAMS_COLOR = '#c9622a'

const STANDING_MARKS: Record<StateStanding, { symbol: string; label: string; color: string }> = {
  ready: { symbol: '✓', label: 'ready', color: 'var(--color-good)' },
  pending: { symbol: '!', label: 'has records to review', color: 'var(--color-warning)' },
  none: { symbol: '✗', label: 'no standardized rows', color: 'var(--color-critical)' },
}

const CHART_CARD = {
  background: 'var(--color-surface)',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-lg)',
  boxShadow: 'var(--shadow-sm)',
  padding: 16,
  minWidth: 0,
} as const

const CARD_ROW = { display: 'flex', gap: 12, flexWrap: 'wrap' } as const

/** "Kano, Jigawa" or "Kano, Jigawa and 3 more". */
function listNames(names: string[], shown = 3): string {
  return names.length <= shown ? names.join(', ') : `${names.slice(0, shown).join(', ')} and ${names.length - shown} more`
}

// Cards for what the standardized file holds, in two rows: the counts (settlements, states, LGAs, wards, teams), then the
// quality checks (records to review, states ready, no activity day, no team code); and a chart of the campaign days with
// how many settlements and teams work each. The two issue cards and the bars filter the records below.
export default function DipStandardizeOverview({
  analysis,
  selectedDay,
  issue,
  selectedWorkdays,
  onSelectDay,
  onSelectIssue,
  onSelectWorkdays,
}: DipStandardizeOverviewProps) {
  const showTeams = analysis.teamColumn !== null
  const reviewCount = analysis.review.length
  const hasState = analysis.stateColumn !== null
  const allReady = hasState && analysis.statesTotal > 0 && analysis.statesReady.length === analysis.statesTotal
  return (
    <>
      <div style={{ ...CARD_ROW, marginBottom: 12 }}>
        {hasState && <StatCard label="States" value={analysis.states.toLocaleString()} accentColor={ROWS_COLOR} />}
        {analysis.lgaColumn && <StatCard label="LGAs" value={analysis.lgas.toLocaleString()} accentColor={ROWS_COLOR} />}
        {analysis.wardColumn && <StatCard label="Wards" value={analysis.wards.toLocaleString()} accentColor={ROWS_COLOR} />}
        <StatCard
          label="Settlements"
          value={analysis.settlements.toLocaleString()}
          accentColor={ROWS_COLOR}
          hint={analysis.settlementColumn ? undefined : 'no settlement column, so one per row'}
        />
        {showTeams && (
          <StatCard
            label="Teams"
            value={analysis.teams.toLocaleString()}
            accentColor={ROWS_COLOR}
            hint={
              analysis.days.length === 0
                ? 'no days found'
                : `${analysis.teamsEveryDay.toLocaleString()} ${analysis.teamsEveryDay === 1 ? 'team works' : 'teams work'} every day`
            }
          />
        )}
      </div>

      <div style={{ ...CARD_ROW, marginBottom: 12 }}>
        {hasState && (
          <StatCard
            label="States ready"
            value={`${analysis.statesReady.length.toLocaleString()} of ${analysis.statesTotal.toLocaleString()}`}
            accentColor={allReady ? 'var(--color-good)' : analysis.statesReady.length > 0 ? ROWS_COLOR : 'var(--color-warning)'}
            hint={
              analysis.statesReady.length > 0
                ? `no records to review: ${listNames(analysis.statesReady)}`
                : 'every state has records to review'
            }
          />
        )}
        <StatCard
          label="Records to review"
          value={reviewCount.toLocaleString()}
          accentColor={reviewCount > 0 ? 'var(--color-warning)' : 'var(--color-good)'}
          hint={reviewCount > 0 ? 'on the QC Review sheet' : 'every record passed'}
        />
        <StatCard
          label="No activity day"
          value={analysis.withoutDay.toLocaleString()}
          accentColor={analysis.withoutDay > 0 ? 'var(--color-warning)' : 'var(--color-good)'}
          hint={analysis.dayColumn ? `blank in ${analysis.dayColumn}` : 'no day column found'}
          onClick={analysis.withoutDay > 0 ? () => onSelectIssue(issue === 'no-day' ? null : 'no-day') : undefined}
          active={issue === 'no-day'}
        />
        {showTeams && (
          <StatCard
            label="No team code"
            value={analysis.withoutTeam.toLocaleString()}
            accentColor={analysis.withoutTeam > 0 ? 'var(--color-warning)' : 'var(--color-good)'}
            hint={`blank in ${analysis.teamColumn}`}
            onClick={analysis.withoutTeam > 0 ? () => onSelectIssue(issue === 'no-team' ? null : 'no-team') : undefined}
            active={issue === 'no-team'}
          />
        )}
      </div>

      {analysis.stateStatuses.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 12px' }}>
            {analysis.stateStatuses.map((state) => {
              const mark = STANDING_MARKS[state.standing]
              return (
                <span
                  key={state.name}
                  title={`${state.name}: ${state.standardized.toLocaleString()} standardized, ${state.review.toLocaleString()} to review`}
                  style={{ fontSize: 11, whiteSpace: 'nowrap', color: 'var(--color-text)' }}
                >
                  <span aria-label={mark.label} style={{ color: mark.color, fontWeight: 700, marginRight: 3 }}>
                    {mark.symbol}
                  </span>
                  {state.name}
                </span>
              )
            })}
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)', marginTop: 4 }}>
            ✓ ready · ! standardized rows and records to review · ✗ no standardized rows
          </div>
        </div>
      )}

      {analysis.dayColumn && (
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'stretch', marginBottom: 16 }}>
          <div style={{ ...CHART_CARD, flex: '2 1 460px' }}>
            <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Settlements and teams per campaign day</h2>
            <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
              A settlement counts on every day its “{analysis.dayColumn}” names.{' '}
              {showTeams ? 'A team that is missing from a day shows as a shorter orange bar. ' : ''}Click a day to filter below.
            </div>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={analysis.perDay} margin={{ left: 0, right: 8, top: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={44} />
                <Tooltip formatter={(value: number, name: string) => [value.toLocaleString(), name]} />
                <Legend wrapperStyle={{ fontSize: 11.5 }} />
                <Bar
                  dataKey="settlements"
                  name="Settlements"
                  radius={[3, 3, 0, 0]}
                  cursor="pointer"
                  onClick={(entry: { day: number }) => onSelectDay(selectedDay === entry.day ? null : entry.day)}
                >
                  {analysis.perDay.map((entry) => (
                    <Cell key={entry.day} fill={ROWS_COLOR} fillOpacity={selectedDay === null || selectedDay === entry.day ? 1 : 0.3} />
                  ))}
                </Bar>
                {showTeams && (
                  <Bar
                    dataKey="teams"
                    name="Teams"
                    radius={[3, 3, 0, 0]}
                    cursor="pointer"
                    onClick={(entry: { day: number }) => onSelectDay(selectedDay === entry.day ? null : entry.day)}
                  >
                    {analysis.perDay.map((entry) => (
                      <Cell key={entry.day} fill={TEAMS_COLOR} fillOpacity={selectedDay === null || selectedDay === entry.day ? 1 : 0.3} />
                    ))}
                  </Bar>
                )}
              </BarChart>
            </ResponsiveContainer>
          </div>

          {showTeams && analysis.teamsByDaysWorked.length > 0 && analysis.teams > 0 && (
            <div style={{ ...CHART_CARD, flex: '1 1 300px' }}>
              <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Teams by days worked</h2>
              <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
                How many teams work 1 day, 2 days and so on, out of the {analysis.days.length} {analysis.days.length === 1 ? 'day' : 'days'} in the file.
                Click a bar to list those teams below.
              </div>
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={analysis.teamsByDaysWorked} margin={{ left: 0, right: 8, top: 16, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={44} />
                  <Tooltip
                    cursor={{ fill: 'rgba(201, 98, 42, 0.08)' }}
                    formatter={(value: number) => [value.toLocaleString(), 'Teams']}
                    labelFormatter={(label: string) => `Teams working ${label}`}
                  />
                  <Bar
                    dataKey="teams"
                    name="Teams"
                    radius={[3, 3, 0, 0]}
                    cursor="pointer"
                    onClick={(entry: { daysWorked: number }) => onSelectWorkdays(selectedWorkdays === entry.daysWorked ? null : entry.daysWorked)}
                  >
                    {analysis.teamsByDaysWorked.map((entry) => (
                      <Cell
                        key={entry.daysWorked}
                        fill={TEAMS_COLOR}
                        fillOpacity={selectedWorkdays === null || selectedWorkdays === entry.daysWorked ? 1 : 0.3}
                      />
                    ))}
                    <LabelList dataKey="teams" position="top" style={{ fontSize: 11 }} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      )}
    </>
  )
}
