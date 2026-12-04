// Filtering, drilling and counting for the generated team DIPs on Microplan · DIP Generator. One TeamFilter drives every
// element of the results: the title cards, the state → LGA → ward chart, the preview list and the table. State, LGA and
// ward are places that narrow each other (choosing a wider place clears the narrower ones, which may not exist in it);
// the team type (H2H, SP, FP) and the search text narrow the teams further.

import type { GeneratedTeamDip, TeamType } from '../types/dipGenerator'

export interface TeamFilter {
  state: string
  lga: string
  ward: string
  type: TeamType | ''
  search: string
}

export const EMPTY_TEAM_FILTER: TeamFilter = { state: '', lga: '', ward: '', type: '', search: '' }

export const TEAM_TYPES: TeamType[] = ['H2H', 'SP', 'FP']

export const TEAM_TYPE_LABEL: Record<TeamType, string> = {
  H2H: 'H2H teams',
  SP: 'Special Team (SP)',
  FP: 'Fixed Post (FP)',
}

// Same blue the LGA bars always had for the norm (H2H); the two exceptions stand apart from it.
export const TEAM_TYPE_COLOR: Record<TeamType, string> = {
  H2H: '#2c5f9e',
  SP: '#eb6834',
  FP: '#4a3aa7',
}

export function filterIsActive(filter: TeamFilter): boolean {
  return !!(filter.state || filter.lga || filter.ward || filter.type || filter.search.trim())
}

function inPlace(team: GeneratedTeamDip, filter: TeamFilter): boolean {
  return (
    (!filter.state || team.state === filter.state) &&
    (!filter.lga || team.lga === filter.lga) &&
    (!filter.ward || team.ward === filter.ward)
  )
}

function inTeams(team: GeneratedTeamDip, filter: TeamFilter): boolean {
  if (filter.type && team.teamType !== filter.type) return false
  const typed = filter.search.trim().toLowerCase()
  if (typed && !`${team.filename} ${team.teamCode}`.toLowerCase().includes(typed)) return false
  return true
}

/** The teams the whole page shows: the chosen place, team type and search together. */
export function scopeTeams(teams: GeneratedTeamDip[], filter: TeamFilter): GeneratedTeamDip[] {
  return teams.filter((t) => inPlace(t, filter) && inTeams(t, filter))
}

/** The teams of a team type and search only, whatever the place: what the chart draws its bars from. */
export function scopeTeamsIgnoringPlace(teams: GeneratedTeamDip[], filter: TeamFilter): GeneratedTeamDip[] {
  return teams.filter((t) => inTeams(t, filter))
}

/** Choosing a place clears the narrower ones: a new state clears LGA and ward, a new LGA clears the ward. */
export function withPlace(filter: TeamFilter, level: 'state' | 'lga' | 'ward', value: string): TeamFilter {
  if (level === 'state') return { ...filter, state: value, lga: '', ward: '' }
  if (level === 'lga') return { ...filter, lga: value, ward: '' }
  return { ...filter, ward: value }
}

export function distinctSorted(values: string[]): string[] {
  return Array.from(new Set(values.filter((v) => v !== ''))).sort((a, b) => a.localeCompare(b))
}

/** The levels of the drill-down chart, from the widest: states, then the LGAs of a state, then the wards of an LGA. */
export type DrillLevel = 'state' | 'lga' | 'ward'

/** A file with no state in it starts at LGA level: there is no state to start from. */
export function drillLevel(filter: TeamFilter, hasStates: boolean): DrillLevel {
  if (hasStates && !filter.state) return 'state'
  return filter.lga ? 'ward' : 'lga'
}

export interface DrillBar {
  key: string
  total: number
  H2H: number
  SP: number
  FP: number
  lgas: number
  wards: number
}

/** One bar per state, LGA or ward (by `level`), counting team PDFs by team type, largest first. */
export function drillBars(teams: GeneratedTeamDip[], level: DrillLevel): DrillBar[] {
  const groups = new Map<string, DrillBar & { lgaSet: Set<string>; wardSet: Set<string> }>()
  for (const t of teams) {
    const key = level === 'state' ? t.state : level === 'lga' ? t.lga : t.ward
    let bar = groups.get(key)
    if (!bar) {
      bar = { key, total: 0, H2H: 0, SP: 0, FP: 0, lgas: 0, wards: 0, lgaSet: new Set(), wardSet: new Set() }
      groups.set(key, bar)
    }
    bar[t.teamType] += 1
    bar.total += 1
    bar.lgaSet.add(`${t.state}|${t.lga}`)
    bar.wardSet.add(`${t.state}|${t.lga}|${t.ward}`)
  }
  return Array.from(groups.values())
    .map(({ lgaSet, wardSet, ...bar }) => ({ ...bar, lgas: lgaSet.size, wards: wardSet.size }))
    .sort((a, b) => b.total - a.total || a.key.localeCompare(b.key))
}

export function countByType(teams: GeneratedTeamDip[]): Record<TeamType, number> {
  const counts: Record<TeamType, number> = { H2H: 0, SP: 0, FP: 0 }
  for (const t of teams) counts[t.teamType] += 1
  return counts
}
