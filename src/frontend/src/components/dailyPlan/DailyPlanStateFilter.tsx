import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'

interface DailyPlanStateFilterProps {
  /** The analysis of the whole file: its `states` list every state, whatever is selected. */
  analysis: DailyPlanAnalysis
  selectedState: string | null
  onSelectState: (state: string | null) => void
}

const chipStyle = (active: boolean) => ({
  border: `1px solid ${active ? 'var(--color-primary)' : 'var(--color-border)'}`,
  background: active ? '#eaf1fb' : 'var(--color-surface)',
  color: active ? 'var(--color-primary)' : 'var(--color-text)',
  borderRadius: 20,
  padding: '3px 12px',
  fontSize: 12,
  fontWeight: active ? 600 : 400,
  cursor: 'pointer',
})

// A file can hold several states. One chip per state (with its settlements) narrows the whole page to that state;
// "All states" shows them together. Hidden when the file has one state or none can be recognised.
export default function DailyPlanStateFilter({ analysis, selectedState, onSelectState }: DailyPlanStateFilterProps) {
  if (analysis.states.length < 2) return null
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 16 }}>
      <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>State</span>
      <button type="button" onClick={() => onSelectState(null)} aria-pressed={!selectedState} style={chipStyle(!selectedState)}>
        All states · {analysis.rows.length.toLocaleString()}
      </button>
      {analysis.states.map((s) => (
        <button
          key={s.state}
          type="button"
          onClick={() => onSelectState(selectedState === s.state ? null : s.state)}
          aria-pressed={selectedState === s.state}
          style={chipStyle(selectedState === s.state)}
        >
          {s.state} · {s.count.toLocaleString()}
        </button>
      ))}
    </div>
  )
}
