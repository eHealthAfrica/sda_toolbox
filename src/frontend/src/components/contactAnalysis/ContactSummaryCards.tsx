import StatCard from '../common/StatCard'

interface ContactSummaryCardsProps {
  // The current selection: the chart drill-down scope, narrowed by the settlement list's filters.
  totalSettlements: number
  totalStates: number
  totalLgas: number
  totalWards: number
  totalRounds: number
  // The same figures for the whole result. When a figure is smaller than its whole-result value the card
  // says "of N in the result".
  whole?: { settlements: number; states: number; lgas: number; wards: number; rounds: number }
}

// All five figures follow the page's selection (drill-down plus the settlement
// list's filters). For the rounds card that is the number of rounds with a
// recorded result for at least one selected settlement.
// LGA/ward counts here are already deduplicated against their parent admin
// level(s) — see utils/contactAggregate.ts::lgaKey/wardKey — so a repeated
// LGA or ward name in a different state/LGA is correctly counted as
// distinct. `totalRounds` is the number of previous-campaign round columns
// this particular upload's response actually had (see
// utils/contactAggregate.ts::detectRoundColumns) — not a fixed constant,
// since it comes from however many sheets the uploaded workbook had.
export default function ContactSummaryCards({
  totalSettlements,
  totalStates,
  totalLgas,
  totalWards,
  totalRounds,
  whole,
}: ContactSummaryCardsProps) {
  // "of N in the result" once the selection has narrowed a figure, else the card's usual note.
  const narrowed = (value: number, all: number | undefined, usual?: string): string | undefined =>
    all !== undefined && value < all ? `of ${all.toLocaleString()} in the result` : usual

  return (
    <section style={{ marginBottom: 24 }}>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
        <StatCard
          label="States"
          value={totalStates.toLocaleString()}
          accentColor="#2c5f9e"
          hint={narrowed(totalStates, whole?.states)}
        />
        <StatCard
          label="LGAs"
          value={totalLgas.toLocaleString()}
          accentColor="#2c5f9e"
          hint={narrowed(totalLgas, whole?.lgas, 'unique state + LGA')}
        />
        <StatCard
          label="Wards"
          value={totalWards.toLocaleString()}
          accentColor="#2c5f9e"
          hint={narrowed(totalWards, whole?.wards, 'unique state + LGA + ward')}
        />
        <StatCard
          label="Settlements"
          value={totalSettlements.toLocaleString()}
          accentColor="#2c5f9e"
          hint={narrowed(totalSettlements, whole?.settlements)}
        />
        <StatCard
          label="Campaign rounds compared"
          value={totalRounds.toLocaleString()}
          accentColor="#2c5f9e"
          hint={narrowed(totalRounds, whole?.rounds, 'From Previous Rounds')}
        />
      </div>
    </section>
  )
}
