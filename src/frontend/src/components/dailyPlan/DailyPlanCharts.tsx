import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'

interface DailyPlanChartsProps {
  analysis: DailyPlanAnalysis
  selectedDay: string | null
  onSelectDay: (day: string | null) => void
}

const BAR_COLOR = '#2c5f9e'

const panelStyle = {
  background: 'var(--color-surface)',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-lg)',
  boxShadow: 'var(--shadow-sm)',
  padding: 16,
  flex: '1 1 340px',
  minWidth: 0,
}

// Two panels: how many settlements the plan puts on each campaign day (click a bar to filter the grid and table
// below to that day), and how many days each scheduled settlement is visited.
export default function DailyPlanCharts({ analysis, selectedDay, onSelectDay }: DailyPlanChartsProps) {
  if (analysis.dayColumns.length === 0) return null

  return (
    <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginBottom: 16 }}>
      <div style={panelStyle}>
        <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Settlements per day</h2>
        <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
          How many settlements the plan puts on each campaign day. Click a bar to filter below.
        </div>
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={analysis.perDay} margin={{ left: 0, right: 8, top: 4, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
            <XAxis dataKey="day" tick={{ fontSize: 11 }} />
            <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={44} />
            <Tooltip formatter={(value: number) => [value.toLocaleString(), 'Settlements']} />
            <Bar
              dataKey="count"
              radius={[3, 3, 0, 0]}
              cursor="pointer"
              onClick={(entry: { day: string }) => onSelectDay(selectedDay === entry.day ? null : entry.day)}
            >
              {analysis.perDay.map((entry) => (
                <Cell key={entry.day} fill={BAR_COLOR} fillOpacity={!selectedDay || selectedDay === entry.day ? 1 : 0.3} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div style={panelStyle}>
        <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Days per settlement</h2>
        <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
          Of the {analysis.scheduled.toLocaleString()} scheduled settlements, how many days each is visited.
        </div>
        {analysis.daysPerSettlement.length === 0 ? (
          <div style={{ padding: 40, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 13 }}>
            No settlement has a day marked.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={analysis.daysPerSettlement} margin={{ left: 0, right: 8, top: 4, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
              <XAxis dataKey="days" tick={{ fontSize: 11 }} tickFormatter={(d: number) => `${d} day${d === 1 ? '' : 's'}`} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={44} />
              <Tooltip
                labelFormatter={(d: number) => `Visited on ${d} day${d === 1 ? '' : 's'}`}
                formatter={(value: number) => [value.toLocaleString(), 'Settlements']}
              />
              <Bar dataKey="count" fill={BAR_COLOR} radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  )
}
