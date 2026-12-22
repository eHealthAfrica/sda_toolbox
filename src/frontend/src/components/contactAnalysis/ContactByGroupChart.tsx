import { Bar, BarChart, Cell, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { GroupContactEntry } from '../../utils/contactAggregate'
import { getContactCountColor } from '../../utils/colors'

interface ContactByGroupChartProps {
  data: GroupContactEntry[]
  title: string
  groupLabel: string
  emptyMessage: string
  maxContact: number
  // Present at every drill level except the deepest (ward) — clicking a bar
  // drills the whole page's shared state -> LGA -> ward selection one level
  // further in. See ContactAnalysisPage.tsx's drillLevel/handleDrillSelect.
  onSelect?: (group: string) => void
  // Row count the page sizes both side-by-side charts for (the larger of the
  // two), so their plots end at the same height.
  rowCount?: number
}

const ROW_HEIGHT = 26
const MIN_PLOT_HEIGHT = 180
const MAX_PLOT_HEIGHT = 440

// Average `contact` (rounds visited) per group at the page's current drill
// level, one bar per group graded on the same continuous good/critical ramp
// as the map and count cards (utils/colors.ts::getContactCountColor) rather
// than a single flat bar color — so a low-contact group reads red at a
// glance without needing to check the axis.
export default function ContactByGroupChart({ data, title, groupLabel, emptyMessage, maxContact, onSelect, rowCount }: ContactByGroupChartProps) {
  const chartHeight = Math.max(MIN_PLOT_HEIGHT, Math.max(data.length, rowCount ?? 0) * ROW_HEIGHT)

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: 16,
        minWidth: 0,
      }}
    >
      <div style={{ minHeight: 56 }}>
        <h3 style={{ fontSize: 14, marginBottom: 4 }}>{title}</h3>
        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 8 }}>
          {data.length.toLocaleString()} {groupLabel} · highest average contact first
          {onSelect && data.length > 0 ? ' · click a bar to drill down' : ''}
        </div>
      </div>
      {data.length === 0 ? (
        <div style={{ padding: 40, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 13 }}>
          {emptyMessage}
        </div>
      ) : (
        <div style={{ maxHeight: MAX_PLOT_HEIGHT, overflowY: 'auto' }}>
          <ResponsiveContainer width="100%" height={chartHeight}>
            <BarChart data={data} layout="vertical" margin={{ left: 8, right: 24, top: 4, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--color-border)" />
              <XAxis type="number" domain={[0, maxContact]} allowDecimals={false} tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="group" width={150} tick={{ fontSize: 11 }} interval={0} />
              <Tooltip formatter={(value: number) => [value.toFixed(2), 'Average contact']} />
              <Bar
                dataKey="avgContact"
                barSize={12}
                radius={[0, 2, 2, 0]}
                cursor={onSelect ? 'pointer' : undefined}
                onClick={onSelect ? (entry: GroupContactEntry) => onSelect(entry.group) : undefined}
              >
                {data.map((entry) => (
                  <Cell key={entry.group} fill={getContactCountColor(entry.avgContact, maxContact)} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
