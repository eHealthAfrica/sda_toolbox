import StatCard from '../common/StatCard'
import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'

interface DailyPlanSummaryCardsProps {
  analysis: DailyPlanAnalysis
  /** How many states the whole file holds (the analysis may be filtered to one). */
  allStates?: number
}

export default function DailyPlanSummaryCards({ analysis, allStates = 0 }: DailyPlanSummaryCardsProps) {
  const { busiestDay, lightestDay } = analysis
  const days = analysis.dayColumns.length

  return (
    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
      <StatCard
        label="Settlements"
        value={analysis.total.toLocaleString()}
        accentColor="#2c5f9e"
        hint={`${analysis.scheduled.toLocaleString()} scheduled on at least one day`}
      />
      <StatCard
        label="Campaign days"
        value={days.toLocaleString()}
        accentColor="#2c5f9e"
        hint={days > 0 ? `${analysis.dayColumns[0]} to ${analysis.dayColumns[days - 1]}` : 'no Day columns were added'}
      />
      {allStates > 1 && (
        <StatCard
          label="States"
          value={analysis.stateFilter ? analysis.stateFilter : allStates.toLocaleString()}
          accentColor="#2c5f9e"
          hint={analysis.stateFilter ? `one of ${allStates.toLocaleString()} in the file` : 'in this file'}
        />
      )}
      {analysis.lgaColumn && (
        <StatCard
          label="LGAs"
          value={analysis.lgaCount.toLocaleString()}
          accentColor="#2c5f9e"
          hint={analysis.wardColumn ? `${analysis.wardCount.toLocaleString()} wards` : undefined}
        />
      )}
      {busiestDay && (
        <StatCard
          label="Busiest day"
          value={busiestDay.day}
          accentColor="var(--color-warning)"
          hint={`${busiestDay.count.toLocaleString()} settlements${
            lightestDay && lightestDay.day !== busiestDay.day
              ? ` · lightest is ${lightestDay.day} with ${lightestDay.count.toLocaleString()}`
              : ''
          }`}
        />
      )}
      <StatCard
        label="Not scheduled"
        value={analysis.unscheduled.toLocaleString()}
        accentColor={analysis.unscheduled > 0 ? 'var(--color-warning)' : 'var(--color-good)'}
        hint={analysis.unscheduled > 0 ? 'no day marked — check their Days entry' : 'every settlement has a day'}
      />
    </div>
  )
}
