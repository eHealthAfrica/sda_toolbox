import * as XLSX from 'xlsx'
import { detectColumns, findDayOfActivityColumn, findTeamColumn } from './columns'

// Reads the workbook that POST /microplan/standardize returns and totals it for the Standardize DIP page. Its
// "Standardized" sheet is the DIP with its activity day column as "Day 1, 3" and its team code column as a three-digit
// code; its "QC Review" sheet lists the rows that broke a rule, as uploaded, with what to check. It only counts what
// the backend wrote.

export type DipRow = Record<string, string>

export const STANDARDIZED_SHEET = 'Standardized'
export const REVIEW_SHEET = 'QC Review'

/** Name offered for the download: the uploaded file's name with "_standardized.xlsx" in place of its extension. */
export function standardizedName(uploadedName: string): string {
  const base = uploadedName.replace(/\.[^./\\]+$/, '').trim()
  return `${base || 'dip'}_standardized.xlsx`
}

/** What each QC Code on the review sheet means, in a few words. */
export const REVIEW_CODE_LABELS: Record<string, string> = {
  left_out: 'Left out (no day, no team)',
  no_day: 'No activity day',
  no_team: 'No team code',
  no_day_number: 'No day number',
  multi_digit_day: 'Day of two or more digits',
  team_code_too_large: 'Team code too large',
  team_code_letter_suffix: 'Team code ends with a letter',
  team_code_not_number: 'Team code not a number',
}

export interface ReviewCount {
  code: string
  label: string
  rows: number
}

/** The header to preselect as the activity day column: the first with the word "day" in it. */
export function findDayHeader(headers: string[]): string | null {
  return findDayOfActivityColumn(headers)
}

/** The header to preselect as the team code column: one named like "Team Code" or "Team". */
export function findTeamHeader(headers: string[]): string | null {
  return findTeamColumn(headers)
}

export interface DayCount {
  day: number
  label: string
  /** Settlements that include the day (rows, when the file has no settlement column). */
  settlements: number
  /** Distinct teams that work on the day. */
  teams: number
}

/** How a state stands: ready (nothing to review), pending (standardized rows and records to review), or none (no standardized rows). */
export type StateStanding = 'ready' | 'pending' | 'none'

export interface StateStatus {
  name: string
  standing: StateStanding
  /** Rows of this state on the Standardized sheet. */
  standardized: number
  /** Records of this state on the QC Review sheet. */
  review: number
}

export interface DipAnalysis {
  headers: string[]
  rows: DipRow[]
  dayColumn: string | null
  teamColumn: string | null
  uniqueTeamColumn: string | null
  stateColumn: string | null
  lgaColumn: string | null
  wardColumn: string | null
  settlementColumn: string | null

  /** The rows of the QC Review sheet: rows of the upload that broke a rule, with Source Row, QC Issue and QC Code first. */
  reviewHeaders: string[]
  review: DipRow[]
  /** How many review rows carry each QC Code, most first. */
  reviewCounts: ReviewCount[]

  total: number
  withoutDay: number
  withoutTeam: number
  teams: number
  /** Distinct settlements (state, LGA, ward and settlement together); the row count when the file has no settlement column. */
  settlements: number
  /** Distinct states, LGAs (within their state) and wards (within their LGA), counting the review rows too. */
  states: number
  lgas: number
  wards: number
  /** The states with no record on the review sheet, and how many states there are. Empty when the file has no state column. */
  statesReady: string[]
  statesTotal: number
  /** Every state with how it stands, by name. Empty when the file has no state column. */
  stateStatuses: StateStatus[]
  /** Every day number found in the file, lowest first. */
  days: number[]
  /** Teams that do not work on every day found in the file: the ones the validator would list under Missing Days. */
  teamsMissingDays: number
  /** Teams that work on every day found in the file. */
  teamsEveryDay: number
  /** How many teams work on 1, 2, ... days, up to the number of days in the file (teams with no day are left out). */
  teamsByDaysWorked: { daysWorked: number; label: string; teams: number }[]
  perDay: DayCount[]
}

/** The days named in a standardized entry such as "Day 1, 3": every digit written, any of 0 to 9. */
export function daysOf(entry: string | undefined): number[] {
  return Array.from(new Set((entry ?? '').match(/\d/g)?.map(Number) ?? [])).sort((a, b) => a - b)
}

/** The key that tells one team from another in a row: its unique team code, or LGA, ward and team code together. Null when the row has no team. */
export function teamKeyFor(
  row: DipRow,
  columns: Pick<DipAnalysis, 'uniqueTeamColumn' | 'teamColumn' | 'lgaColumn' | 'wardColumn'>,
): string | null {
  if (columns.uniqueTeamColumn) return (row[columns.uniqueTeamColumn] ?? '').trim() || null
  const team = columns.teamColumn ? (row[columns.teamColumn] ?? '').trim() : ''
  if (!team) return null
  return [columns.lgaColumn, columns.wardColumn].map((c) => (c ? (row[c] ?? '').trim() : '')).concat(team).join('|')
}

/** How many different days each team works across the given rows, by team key. The same count as the "Teams by days worked" chart. */
export function daysWorkedByTeam(
  rows: DipRow[],
  analysis: Pick<DipAnalysis, 'dayColumn' | 'uniqueTeamColumn' | 'teamColumn' | 'lgaColumn' | 'wardColumn'>,
): Map<string, number> {
  const worked = new Map<string, Set<number>>()
  for (const row of rows) {
    const team = teamKeyFor(row, analysis)
    if (!team) continue
    const set = worked.get(team) ?? new Set<number>()
    if (analysis.dayColumn) daysOf(row[analysis.dayColumn]).forEach((d) => set.add(d))
    worked.set(team, set)
  }
  return new Map(Array.from(worked.entries()).map(([team, set]) => [team, set.size]))
}

export function analyseStandardizedDip(
  headers: string[],
  rows: DipRow[],
  dayChoice?: string,
  teamChoice?: string,
  review: { headers: string[]; rows: DipRow[] } = { headers: [], rows: [] },
  /** The campaign days of the whole file. Given when the rows are only a part of the file (one place), so the days stay the file's days. */
  fileDays?: number[],
): DipAnalysis {
  const dayColumn = dayChoice && headers.includes(dayChoice) ? dayChoice : findDayHeader(headers)
  const teamColumn = teamChoice && headers.includes(teamChoice) ? teamChoice : findTeamHeader(headers)
  const uniqueTeamColumn = headers.includes('unique_team_code') ? 'unique_team_code' : null
  const admin = detectColumns(headers)

  const teamKey = (row: DipRow): string | null => {
    if (uniqueTeamColumn) return (row[uniqueTeamColumn] ?? '').trim() || null
    const team = teamColumn ? (row[teamColumn] ?? '').trim() : ''
    if (!team) return null
    return [admin.lga, admin.ward].map((c) => (c ? (row[c] ?? '').trim() : '')).concat(team).join('|')
  }

  const clean = (row: DipRow, column: string | null): string => (column ? (row[column] ?? '').trim() : '')
  const stateOf = (row: DipRow) => clean(row, admin.state)
  const lgaKey = (row: DipRow) => [stateOf(row), clean(row, admin.lga)].join('|').toLowerCase()
  const wardKey = (row: DipRow) => [lgaKey(row), clean(row, admin.ward)].join('|').toLowerCase()
  // A settlement is told apart by its place names together; without a settlement column every row stands for one.
  const settlementKey = (row: DipRow, index: number): string | null => {
    if (!admin.settlement) return `row ${index}`
    const name = clean(row, admin.settlement)
    return name ? [wardKey(row), name].join('|').toLowerCase() : null
  }

  const settlementsPerDay = new Map<number, Set<string>>()
  const teamsPerDay = new Map<number, Set<string>>()
  const daysPerTeam = new Map<string, Set<number>>()
  const allSettlements = new Set<string>()
  const allLgas = new Set<string>()
  const allWards = new Set<string>()
  const statesSeen = new Map<string, string>()
  const standardizedPerState = new Map<string, number>()
  const reviewPerState = new Map<string, number>()
  let withoutDay = 0
  let withoutTeam = 0

  const noteState = (row: DipRow) => {
    const name = stateOf(row)
    if (name && !statesSeen.has(name.toLowerCase())) statesSeen.set(name.toLowerCase(), name)
  }

  rows.forEach((row, index) => {
    const days = dayColumn ? daysOf(row[dayColumn]) : []
    const team = teamKey(row)
    const settlement = settlementKey(row, index)
    if (days.length === 0) withoutDay += 1
    if (!team) withoutTeam += 1
    noteState(row)
    if (stateOf(row)) standardizedPerState.set(stateOf(row).toLowerCase(), (standardizedPerState.get(stateOf(row).toLowerCase()) ?? 0) + 1)
    if (admin.lga && clean(row, admin.lga)) allLgas.add(lgaKey(row))
    if (admin.ward && clean(row, admin.ward)) allWards.add(wardKey(row))
    if (settlement) allSettlements.add(settlement)
    for (const day of days) {
      if (settlement) {
        const set = settlementsPerDay.get(day) ?? new Set<string>()
        set.add(settlement)
        settlementsPerDay.set(day, set)
      }
      if (team) {
        const set = teamsPerDay.get(day) ?? new Set<string>()
        set.add(team)
        teamsPerDay.set(day, set)
      }
    }
    if (team) {
      const set = daysPerTeam.get(team) ?? new Set<number>()
      days.forEach((d) => set.add(d))
      daysPerTeam.set(team, set)
    }
  })

  // The places on the review sheet count too: a row left out of the standardized sheet is still a place to look at.
  const statesWithIssues = new Set<string>()
  for (const row of review.rows) {
    noteState(row)
    const state = stateOf(row).toLowerCase()
    if (state) {
      statesWithIssues.add(state)
      reviewPerState.set(state, (reviewPerState.get(state) ?? 0) + 1)
    }
    if (admin.lga && clean(row, admin.lga)) allLgas.add(lgaKey(row))
    if (admin.ward && clean(row, admin.ward)) allWards.add(wardKey(row))
  }

  const days = fileDays ?? Array.from(new Set([...settlementsPerDay.keys(), ...teamsPerDay.keys()])).sort((a, b) => a - b)

  const counts = new Map<string, number>()
  for (const row of review.rows) {
    for (const code of (row['QC Code'] ?? '').split(';').filter((c) => c.trim() !== '')) {
      counts.set(code, (counts.get(code) ?? 0) + 1)
    }
  }

  return {
    headers,
    rows,
    reviewHeaders: review.headers,
    review: review.rows,
    reviewCounts: Array.from(counts.entries())
      .map(([code, n]) => ({ code, label: REVIEW_CODE_LABELS[code] ?? code, rows: n }))
      .sort((a, b) => b.rows - a.rows),
    dayColumn,
    teamColumn,
    uniqueTeamColumn,
    stateColumn: admin.state,
    lgaColumn: admin.lga,
    wardColumn: admin.ward,
    settlementColumn: admin.settlement,
    total: rows.length,
    withoutDay,
    withoutTeam,
    teams: daysPerTeam.size,
    settlements: admin.settlement ? allSettlements.size : rows.length,
    states: statesSeen.size,
    lgas: allLgas.size,
    wards: allWards.size,
    statesReady: admin.state
      ? Array.from(statesSeen.entries())
          .filter(([key]) => !statesWithIssues.has(key))
          .map(([, name]) => name)
          .sort((x, y) => x.localeCompare(y))
      : [],
    statesTotal: statesSeen.size,
    stateStatuses: admin.state
      ? Array.from(statesSeen.entries())
          .map(([key, name]): StateStatus => {
            const standardized = standardizedPerState.get(key) ?? 0
            const toReview = reviewPerState.get(key) ?? 0
            return { name, standardized, review: toReview, standing: toReview === 0 ? 'ready' : standardized === 0 ? 'none' : 'pending' }
          })
          .sort((x, y) => x.name.localeCompare(y.name))
      : [],
    days,
    teamsMissingDays: Array.from(daysPerTeam.values()).filter((worked) => days.some((d) => !worked.has(d))).length,
    teamsEveryDay: days.length > 0 ? Array.from(daysPerTeam.values()).filter((worked) => days.every((d) => worked.has(d))).length : 0,
    teamsByDaysWorked: days.map((_, i) => ({
      daysWorked: i + 1,
      label: `${i + 1} day${i === 0 ? '' : 's'}`,
      teams: Array.from(daysPerTeam.values()).filter((worked) => worked.size === i + 1).length,
    })),
    perDay: days.map((day) => ({
      day,
      label: `Day ${day}`,
      settlements: settlementsPerDay.get(day)?.size ?? 0,
      teams: teamsPerDay.get(day)?.size ?? 0,
    })),
  }
}

/** One sheet as text: its header row and its rows keyed by header. Empty when the sheet is missing. */
function readSheet(workbook: XLSX.WorkBook, name: string): { headers: string[]; rows: DipRow[] } {
  const sheet = workbook.Sheets[name]
  if (!sheet) return { headers: [], rows: [] }
  const grid = XLSX.utils.sheet_to_json<unknown[]>(sheet, { header: 1, defval: '', raw: false })
  const headers = (grid[0] ?? []).map((h) => String(h ?? '').trim())
  const rows = grid.slice(1).map((cells) => {
    const row: DipRow = {}
    headers.forEach((h, i) => {
      if (h) row[h] = String(cells[i] ?? '')
    })
    return row
  })
  return { headers: headers.filter((h) => h !== ''), rows }
}

/** Parses the workbook the route returned. Null when it cannot be read; the page then shows only the download. */
export async function parseStandardizedDip(blob: Blob, dayChoice?: string, teamChoice?: string): Promise<DipAnalysis | null> {
  try {
    const workbook = XLSX.read(new Uint8Array(await blob.arrayBuffer()), { type: 'array' })
    const standardized = readSheet(workbook, STANDARDIZED_SHEET)
    if (standardized.headers.length === 0) return null
    return analyseStandardizedDip(standardized.headers, standardized.rows, dayChoice, teamChoice, readSheet(workbook, REVIEW_SHEET))
  } catch {
    return null
  }
}
