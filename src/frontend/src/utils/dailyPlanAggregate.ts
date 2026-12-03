import Papa from 'papaparse'
import { detectColumns } from './columns'

// Reads the CSV that POST /microplan returns (the micro plan with a "Day 1", "Day 2", ... column added per campaign
// day, "Yes" where the activity runs that day) and totals it for the Expand Daily Plan page's cards and charts.
// Nothing here re-derives the plan: it only counts what the backend already marked.

export type DailyPlanRow = Record<string, string>

export interface LgaDayRow {
  /** State and LGA together, so two LGAs with the same name in different states stay apart. */
  key: string
  /** The name shown: the LGA, with its state in brackets when the file has more than one. */
  label: string
  lga: string
  settlements: number
  /** Settlements marked "Yes" on each day, in the order of DailyPlanAnalysis.dayColumns. */
  perDay: number[]
}

export interface DailyPlanAnalysis {
  headers: string[]
  rows: DailyPlanRow[]
  /** "Day 1", "Day 2", ... in day order. */
  dayColumns: string[]
  /** The columns found for the places (null when the file has none that can be recognised). */
  stateColumn: string | null
  lgaColumn: string | null
  wardColumn: string | null
  settlementColumn: string | null

  /** Every state in the file with its settlements (from all rows, even when `rows` is filtered to one state). */
  states: { state: string; count: number }[]
  /** The state the rows were filtered to, or null for all. */
  stateFilter: string | null

  total: number
  /** Settlements marked on at least one day. */
  scheduled: number
  unscheduled: number
  lgaCount: number
  wardCount: number

  perDay: { day: string; count: number }[]
  /** Of the scheduled settlements, how many are visited on 1, 2, 3 ... days. */
  daysPerSettlement: { days: number; count: number }[]
  /** One row per LGA, busiest first. Empty when no LGA column was found. */
  lgaRows: LgaDayRow[]
  busiestDay: { day: string; count: number } | null
  lightestDay: { day: string; count: number } | null
}

export const isYes = (value: string | undefined): boolean => (value ?? '').trim().toLowerCase() === 'yes'

const dayNumber = (name: string): number => Number(name.replace(/\D+/g, ''))

const NO_STATE = '(no state)'

const cell = (row: DailyPlanRow, column: string | null): string => (column ? (row[column] ?? '').trim() : '')

/** The key of the row's LGA: its state and its LGA name, so LGAs sharing a name in two states are not merged. */
export function lgaKeyOf(row: DailyPlanRow, a: Pick<DailyPlanAnalysis, 'stateColumn' | 'lgaColumn'>): string {
  return `${a.stateColumn ? cell(row, a.stateColumn) || NO_STATE : ''}|${cell(row, a.lgaColumn)}`
}

/**
 * Totals the expanded plan. With `stateFilter` only that state's rows are counted; `states` always lists every state
 * in the file so the page can offer them.
 */
export function analyseDailyPlan(headers: string[], allRows: DailyPlanRow[], stateFilter: string | null = null): DailyPlanAnalysis {
  const dayColumns = headers.filter((h) => /^Day \d+$/.test(h.trim())).sort((a, b) => dayNumber(a) - dayNumber(b))
  const detected = detectColumns(headers.filter((h) => !dayColumns.includes(h)))

  const stateCounts = new Map<string, number>()
  if (detected.state) {
    for (const row of allRows) {
      const state = cell(row, detected.state) || NO_STATE
      stateCounts.set(state, (stateCounts.get(state) ?? 0) + 1)
    }
  }
  const states = Array.from(stateCounts.entries())
    .map(([state, count]) => ({ state, count }))
    .sort((a, b) => a.state.localeCompare(b.state))
  const activeFilter = detected.state && stateFilter && stateCounts.has(stateFilter) ? stateFilter : null
  const rows = activeFilter ? allRows.filter((row) => (cell(row, detected.state) || NO_STATE) === activeFilter) : allRows
  const showState = !activeFilter && states.length > 1

  const perDayCounts = dayColumns.map(() => 0)
  const histogram = new Map<number, number>()
  const lgaMap = new Map<string, LgaDayRow>()
  const wards = new Set<string>()
  let scheduled = 0

  for (const row of rows) {
    const marks = dayColumns.map((column) => isYes(row[column]))
    const days = marks.filter(Boolean).length
    marks.forEach((marked, i) => {
      if (marked) perDayCounts[i] += 1
    })
    if (days > 0) {
      scheduled += 1
      histogram.set(days, (histogram.get(days) ?? 0) + 1)
    }

    const lga = cell(row, detected.lga)
    const key = lgaKeyOf(row, { stateColumn: detected.state, lgaColumn: detected.lga })
    if (detected.ward) wards.add(`${key}|${cell(row, detected.ward)}`)
    if (!detected.lga) continue
    const state = detected.state ? cell(row, detected.state) || NO_STATE : ''
    const entry = lgaMap.get(key) ?? {
      key,
      label: showState && state ? `${lga || '(no LGA)'} (${state})` : lga || '(no LGA)',
      lga,
      settlements: 0,
      perDay: dayColumns.map(() => 0),
    }
    entry.settlements += 1
    marks.forEach((marked, i) => {
      if (marked) entry.perDay[i] += 1
    })
    lgaMap.set(key, entry)
  }

  const perDay = dayColumns.map((day, i) => ({ day, count: perDayCounts[i] }))
  const byCount = [...perDay].sort((a, b) => b.count - a.count)

  return {
    headers,
    rows,
    dayColumns,
    stateColumn: detected.state,
    lgaColumn: detected.lga,
    wardColumn: detected.ward,
    settlementColumn: detected.settlement,
    states,
    stateFilter: activeFilter,
    total: rows.length,
    scheduled,
    unscheduled: rows.length - scheduled,
    lgaCount: lgaMap.size,
    wardCount: wards.size,
    perDay,
    daysPerSettlement: Array.from(histogram.entries())
      .map(([days, count]) => ({ days, count }))
      .sort((a, b) => a.days - b.days),
    lgaRows: Array.from(lgaMap.values()).sort((a, b) => b.settlements - a.settlements || a.label.localeCompare(b.label)),
    busiestDay: byCount[0] ?? null,
    lightestDay: byCount.length > 0 ? byCount[byCount.length - 1] : null,
  }
}

/** Parses the CSV the route returned. Null when it cannot be read; the page then shows only the download. */
export async function parseDailyPlan(blob: Blob): Promise<DailyPlanAnalysis | null> {
  try {
    const parsed = Papa.parse<DailyPlanRow>((await blob.text()).replace(/^﻿/, ''), {
      header: true,
      skipEmptyLines: true,
    })
    const headers = parsed.meta.fields ?? []
    if (headers.length === 0) return null
    return analyseDailyPlan(headers, parsed.data)
  } catch {
    return null
  }
}
