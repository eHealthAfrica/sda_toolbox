import type { PopulationSummary } from '../../utils/reachAggregate'
import StatCard from '../common/StatCard'

interface PopulationSummaryCardsProps {
  summary: PopulationSummary
}

// "Potentially missed children" is the population figure summed across
// 'Not Visited' settlements — not a backend-computed field (REACH's own
// pipeline never touches population), so this whole section only renders
// when a population column was actually detected — see
// utils/reachAggregate.ts::computePopulationSummary and the caveat on
// utils/columns.ts::DetectedColumns.population.
export default function PopulationSummaryCards({ summary }: PopulationSummaryCardsProps) {
  const missedPct = summary.totalPopulation > 0 ? ((summary.missedPopulation / summary.totalPopulation) * 100).toFixed(1) : null

  return (
    <section style={{ marginBottom: 24, display: 'flex', flexDirection: 'column', height: 'calc(100% - 24px)' }}>
      <h3 style={{ fontSize: 14, marginBottom: 8 }}>Population coverage</h3>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', flex: 1 }}>
        <StatCard
          label="Target Population"
          value={summary.totalPopulation.toLocaleString()}
          accentColor="#2c5f9e"
          hint={`from ${summary.settlementsWithPopulation.toLocaleString()} settlements`}
          compact
        />
        <StatCard
          label="Potentially reached children"
          value={summary.visitedPopulation.toLocaleString()}
          accentColor="#0ca30c"
          compact
          hint={missedPct ? `${(100 - Number(missedPct)).toFixed(1)}% of Target Population` : undefined}
        />
        <StatCard
          label="Potentially missed children"
          value={summary.missedPopulation.toLocaleString()}
          accentColor="#d03b3b"
          compact
          hint={missedPct ? `${missedPct}% of Target Population` : undefined}
        />
      </div>
    </section>
  )
}
