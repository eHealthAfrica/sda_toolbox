import StatCard from '../common/StatCard'
import type { GeneratedTeamDip } from '../../types/dipGenerator'
import { countByType } from '../../utils/dipGeneratorFilter'

interface DipGeneratorTitleCardsProps {
  /** The teams in scope of the page's filters, not the whole run: every card follows the filters. */
  teams: GeneratedTeamDip[]
}

// Composition cards, widest place first: States, LGAs, Wards and Teams. They count what the filters leave in scope, so
// choosing a state (in the table's filter bar, or by clicking a bar of the chart) shows that state's own figures. A
// DIP with no state column has no states to count; the card then says so instead of showing a misleading 0. There used
// to be a validate_dip caveat box here too, but it described the wrong failure mode — see DipGeneratorPage.tsx's own
// comment for the corrected, code-traced finding and the caveat card that carries it.
export default function DipGeneratorTitleCards({ teams }: DipGeneratorTitleCardsProps) {
  const states = Array.from(new Set(teams.map((t) => t.state).filter((s) => s !== '')))
  const lgas = new Set(teams.map((t) => `${t.state}|${t.lga}`)).size
  const wards = new Set(teams.map((t) => `${t.state}|${t.lga}|${t.ward}`)).size
  const byType = countByType(teams)

  const stateHint =
    states.length === 0
      ? teams.length === 0
        ? 'no team DIPs match the filters'
        : 'no state in the uploaded DIP'
      : states.length <= 4
        ? states.join(' · ')
        : `${states.length} states`

  return (
    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
      <StatCard label="States" value={states.length === 0 ? '—' : states.length.toLocaleString()} accentColor="#2c5f9e" hint={stateHint} />
      <StatCard
        label="LGAs"
        value={lgas.toLocaleString()}
        accentColor="#2c5f9e"
        hint={states.length > 1 ? `across ${states.length} states` : states.length === 1 ? `in ${states[0]}` : 'distinct LGAs covered'}
      />
      <StatCard label="Wards" value={wards.toLocaleString()} accentColor="#2c5f9e" hint="distinct state · LGA · ward groups" />
      <StatCard
        label="Teams"
        value={teams.length.toLocaleString()}
        accentColor="#2c5f9e"
        hint={`H2H ${byType.H2H.toLocaleString()} · SP ${byType.SP.toLocaleString()} · FP ${byType.FP.toLocaleString()} — one PDF each`}
      />
    </div>
  )
}
