// Parsing/splitting/merging logic for Microplan · DIP Generator. See the
// top-of-file comment in types/dipGenerator.ts for why this page needs more
// than "call the endpoint and parse the response" — it also has to (a) split
// the uploaded DIP into per-LGA batches BEFORE upload, since /dip/generator
// has no lgas/state param and no batching of its own, and (b) merge every
// batch's response back into one zip afterward. One upload can hold several
// states: the split goes state by state (a batch never crosses a state), and
// every result is tagged with its state so the page can count, chart, filter
// and zip it from state level down.

import Papa from 'papaparse'
import * as XLSX from 'xlsx'
import JSZip from 'jszip'
import { detectColumns, findTeamColumn, findDayOfActivityColumn } from './columns'
import { countPdfPages } from './pdfPageCount'
import type { DipBatch, DipGeneratorAnalysis, GeneratedTeamDip, IngestNote, IngestState, TeamType, ZipLayout } from '../types/dipGenerator'

export interface ParsedRows {
  headers: string[]
  rows: Record<string, string>[]
}

// Reads an uploaded .csv/.xlsx/.xls file into header-keyed rows. Same
// csv-vs-else branch convention as microplanValidateParse.ts::
// countRawSettlementRows, extended here to keep the actual row objects
// (not just a count) since we need to group and re-serialize them.
export async function parseFileRows(file: File): Promise<ParsedRows> {
  const name = file.name.toLowerCase()
  if (name.endsWith('.csv')) {
    const text = await file.text()
    const parsed = Papa.parse<Record<string, string>>(text, { header: true, skipEmptyLines: true })
    const headers = parsed.meta.fields ?? []
    return { headers, rows: parsed.data }
  }
  const buffer = await file.arrayBuffer()
  const workbook = XLSX.read(buffer, { type: 'array' })
  const sheet = workbook.Sheets[workbook.SheetNames[0]]
  const rows = XLSX.utils.sheet_to_json(sheet, { defval: '' }) as Record<string, string>[]
  const headers = rows.length > 0 ? Object.keys(rows[0]) : (XLSX.utils.sheet_to_json(sheet, { header: 1 })[0] as string[] ?? [])
  return { headers, rows }
}

// Reads just the column headers of an uploaded DIP file, client-side — same
// "preview:1 for csv, header:1 sheet read for xlsx" trick as
// utils/dailyReport.ts::readSettlementListHeaders, duplicated here rather
// than imported since that helper's own doc comment ties it specifically to
// POST /reports/daily. Lets DipGeneratorForm offer the file's REAL headers
// in the Team/Day column pickers (auto-filled from findTeamColumn/
// findDayOfActivityColumn, freely overridable) instead of the two functions
// below silently guessing with no way to correct a wrong or missed match —
// see the regression this fixes: a column literally named "Days" (plural)
// doesn't match findDayOfActivityColumn's \bday\b word-boundary regex.
export async function readDipFileHeaders(file: File): Promise<string[]> {
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''

  if (extension === 'csv') {
    const text = await file.text()
    const parsed = Papa.parse<Record<string, string>>(text, { header: true, preview: 1 })
    return parsed.meta.fields ?? []
  }

  if (extension === 'xlsx' || extension === 'xls') {
    const bytes = new Uint8Array(await file.arrayBuffer())
    const workbook = XLSX.read(bytes, { type: 'array' })
    const sheet = workbook.Sheets[workbook.SheetNames[0]]
    const rows = XLSX.utils.sheet_to_json(sheet, { header: 1 }) as unknown[][]
    return (rows[0] ?? []).map((v) => String(v))
  }

  // Not a format this page's own parseFileRows above would read as a table
  // either — surface no headers rather than guessing; the form falls back
  // to a free-text field (see DipGeneratorForm.tsx).
  return []
}

function isBlank(v: unknown): boolean {
  return v === null || v === undefined || String(v).trim() === ''
}

// The state of a row, trimmed; '' when the file has no state column or the cell is blank.
function stateOf(row: Record<string, string>, stateColumn: string | null): string {
  return stateColumn && !isBlank(row[stateColumn]) ? String(row[stateColumn]).trim() : ''
}

// One entry per state of the raw upload, in first-seen order: its rows, its LGAs and wards, and how many of its rows
// prepare_dip_data would drop. `selected` is the set of states ticked in the run settings (null: all of them). A file
// with no state column (or only blank states) is a single entry with the name ''. teamColumn/dayColumn only matter for
// the dropped-row count; the run settings call this with neither, just to list the states.
export function summariseStates(
  parsed: ParsedRows,
  teamColumn: string | null,
  dayColumn: string | null,
  selected: string[] | null,
): { stateColumn: string | null; states: IngestState[] } {
  const { lga: lgaColumn, state: stateColumn, ward: wardColumn } = detectColumns(parsed.headers)
  const chosen = selected ? new Set(selected) : null
  const groups = new Map<string, { rows: number; lgas: Set<string>; wards: Set<string>; missing: number }>()
  for (const row of parsed.rows) {
    const name = stateOf(row, stateColumn)
    let group = groups.get(name)
    if (!group) {
      group = { rows: 0, lgas: new Set(), wards: new Set(), missing: 0 }
      groups.set(name, group)
    }
    group.rows += 1
    const teamBlank = teamColumn ? isBlank(row[teamColumn]) : true
    const dayBlank = dayColumn ? isBlank(row[dayColumn]) : true
    if (teamBlank && dayBlank) group.missing += 1
    if (lgaColumn && !isBlank(row[lgaColumn])) {
      const lga = String(row[lgaColumn]).trim()
      group.lgas.add(lga)
      if (wardColumn && !isBlank(row[wardColumn])) group.wards.add(`${lga}|${String(row[wardColumn]).trim()}`)
    }
  }
  const states = Array.from(groups.entries()).map(([name, g]) => ({
    name,
    rows: g.rows,
    lgas: g.lgas.size,
    wards: g.wards.size,
    rowsMissingBoth: g.missing,
    selected: !chosen || chosen.has(name),
  }))
  return { stateColumn, states }
}

// Mirrors prepare_dip_data's drop condition (dip_tools.py, line 102-105):
// a row survives if EITHER the team column OR the day-of-activity column is
// non-empty; it's dropped only when both are blank. Computed from the raw
// upload, before any batch is sent — the response zip can't tell us this.
// The dropped-row and LGA counts cover the states being generated only
// (`selectedStates`, null for all); the per-state table lists every state in
// the file, with the unticked ones marked as skipped.
//
// teamColumnOverride/dayColumnOverride let DipGeneratorForm's column
// pickers take precedence over the auto-detect below — undefined (not
// passed) falls back to the same findTeamColumn/findDayOfActivityColumn
// guess as before, so existing callers are unaffected; explicitly passing
// null means "the picker was left at 'Not set,'" which is deliberately
// different from "not passed."
export function buildIngestNote(
  parsed: ParsedRows,
  teamColumnOverride?: string | null,
  dayColumnOverride?: string | null,
  selectedStates?: string[] | null,
): IngestNote {
  const { headers, rows } = parsed
  const { lga: lgaColumn } = detectColumns(headers)
  const teamColumn = teamColumnOverride !== undefined ? teamColumnOverride : findTeamColumn(headers)
  const dayColumn = dayColumnOverride !== undefined ? dayColumnOverride : findDayOfActivityColumn(headers)
  const { stateColumn, states } = summariseStates(parsed, teamColumn, dayColumn, selectedStates ?? null)
  const running = states.filter((s) => s.selected)

  return {
    totalRows: rows.length,
    stateColumn,
    lgaColumn,
    teamColumn,
    dayColumn,
    states,
    rowsMissingBoth: running.reduce((sum, s) => sum + s.rowsMissingBoth, 0),
    distinctLgas: running.reduce((sum, s) => sum + s.lgas, 0),
  }
}

// Groups the raw uploaded rows by state and, inside a state, by LGA, and chunks each state's LGA list into batches of
// `batchSize` LGAs, re-serializing each batch's rows into its own CSV File (name ending ".csv" — read_mgr.py::
// read_dataset branches purely on filename extension, not content-sniffing) so it can be posted as its own dip_file.
// A batch never holds LGAs of two states (two states can share an LGA name, and a failed batch should name one state).
// Order follows the file's natural (first-seen) order, state by state, not alphabetical, so progress reads in a sensible
// sequence for whoever is watching. `selectedStates` (null: every state) skips the states left unticked in the run
// settings. A batchSize of 9999 therefore means one request per state.
export function splitDipFileByLga(
  parsed: ParsedRows,
  batchSize: number,
  selectedStates?: string[] | null,
): { batches: { state: string; lgas: string[]; rowCount: number; file: File }[]; lgaColumn: string | null } {
  const { headers, rows } = parsed
  const { lga: lgaColumn, state: stateColumn } = detectColumns(headers)
  const chosen = selectedStates ? new Set(selectedStates) : null

  const stateOrder: string[] = []
  const byState = new Map<string, { lgaOrder: string[]; rowsByLga: Map<string, Record<string, string>[]> }>()
  for (const row of rows) {
    const state = stateOf(row, stateColumn)
    if (chosen && !chosen.has(state)) continue
    let group = byState.get(state)
    if (!group) {
      group = { lgaOrder: [], rowsByLga: new Map() }
      byState.set(state, group)
      stateOrder.push(state)
    }
    // Without an LGA column the state's rows are one group — rather than guessing wrong and silently mis-grouping them.
    const lga = !lgaColumn ? '' : isBlank(row[lgaColumn]) ? '(blank)' : String(row[lgaColumn]).trim()
    if (!group.rowsByLga.has(lga)) {
      group.rowsByLga.set(lga, [])
      group.lgaOrder.push(lga)
    }
    group.rowsByLga.get(lga)!.push(row)
  }

  const batches: { state: string; lgas: string[]; rowCount: number; file: File }[] = []
  for (const state of stateOrder) {
    const { lgaOrder, rowsByLga } = byState.get(state)!
    const size = lgaColumn ? Math.max(1, batchSize) : Math.max(1, lgaOrder.length)
    for (let i = 0; i < lgaOrder.length; i += size) {
      const lgaGroup = lgaOrder.slice(i, i + size)
      const batchRows = lgaGroup.flatMap((lga) => rowsByLga.get(lga)!)
      const file = rowsToCsvFile(batchRows, `dip_batch_${batches.length + 1}.csv`)
      batches.push({ state, lgas: lgaColumn ? lgaGroup : [], rowCount: batchRows.length, file })
    }
  }
  return { batches, lgaColumn }
}

function rowsToCsvFile(rows: Record<string, string>[], filename: string): File {
  const csvText = Papa.unparse(rows)
  return new File([csvText], filename, { type: 'text/csv' })
}

// Every team's generated PDF is named
// `DIP of Team {team_code} {ward} ward, {lga} LGA {state} State.pdf`
// (template_generator.py::generate_team_pdf; earlier files had no state:
// `... {lga} LGA.pdf`, still read) — see the caveat in
// types/dipGenerator.ts about the "/" → " " mangling this applies to LGA
// names. Team code is assumed to contain no spaces (every real/observed
// sample is a zero-padded number, e.g. "000", "040"); ward is matched
// non-greedily since ward names can contain spaces.
export function parseTeamDipFilename(
  filename: string,
): { teamCode: string; ward: string; lga: string; state: string | null } | null {
  const match = filename.match(/^DIP of Team (\S+) (.+?) ward,\s*(.+?)\s+LGA(?:\s+(.+?)\s+State)?\s*\.pdf$/i)
  if (!match) return null
  return { teamCode: match[1], ward: match[2], lga: match[3], state: match[4] ?? null }
}

// A name this page does not recognise (a convention it was not written for) is not dropped: the PDF is still listed,
// previewable and in the download zip, under the LGA "Other files", with the team code read from "Team <code>" when
// the name has it. Dropping it would leave a finished run showing nothing at all.
export const UNRECOGNISED_LGA = 'Other files'

export function looseTeamDipFilename(filename: string): { teamCode: string; ward: string; lga: string; state: string | null } {
  const team = filename.match(/Team\s+(\S+)/i)
  return { teamCode: team ? team[1] : '—', ward: filename.replace(/\.pdf$/i, ''), lga: UNRECOGNISED_LGA, state: null }
}

// H2H teams are the norm and carry no prefix; a Special Team has an "SP" prefix ("SP003") and a Fixed Post an "FP" one.
export function teamTypeOf(teamCode: string): TeamType {
  const prefix = teamCode.trim().slice(0, 2).toUpperCase()
  return prefix === 'SP' || prefix === 'FP' ? prefix : 'H2H'
}

// A generated PDF as the page keeps it. `state` is the state of the batch that made it (the DIP's own spelling, so it
// matches the run settings' state picker); when that is blank the file name's own state is used.
export interface TeamPdfEntry {
  name: string
  bytes: Uint8Array
  state?: string
}

export function pdfState(entry: TeamPdfEntry): string {
  return entry.state?.trim() || parseTeamDipFilename(entry.name)?.state?.trim() || ''
}

interface BatchResponseData {
  teamPdfs: { name: string; bytes: Uint8Array }[]
  csvRows: Record<string, unknown>[]
}

// Reads one batch's real response zip. dip_template.py writes each team PDF
// with arcname=os.path.join("DIPS.zip", basename) (line 142) — same
// folder-nesting quirk as /dip/merger's "LGA Map Book.zip" — so every PDF
// sits one folder deeper than the zip root; walking zip.files by full path
// (not assuming root) handles that with no special-casing.
//
// The standardized data comes back as a workbook, "<upload name> DIP.xlsx",
// written next to the PDFs (its "Dip" sheet is the dataset the PDFs were made
// from, with the unique_team_code column). Older builds of the route returned
// the same data as a "DIP.csv" at the zip root, so that is still read too.
// The rows of the "Dip" sheet of the workbook the route returns (the first sheet when there is no sheet of that
// name): every cell is read as text, as a CSV would give it, and an empty cell is "".
function readDipWorkbook(bytes: Uint8Array): Record<string, unknown>[] {
  const workbook = XLSX.read(bytes, { type: 'array' })
  const name = workbook.SheetNames.find((n) => n.trim().toLowerCase() === 'dip') ?? workbook.SheetNames[0]
  const sheet = name ? workbook.Sheets[name] : undefined
  if (!sheet) return []
  return XLSX.utils.sheet_to_json(sheet, { defval: '', raw: false }) as Record<string, unknown>[]
}

export async function extractGeneratorZipEntries(blob: Blob): Promise<BatchResponseData> {
  const zip = await JSZip.loadAsync(await blob.arrayBuffer())
  const teamPdfs: { name: string; bytes: Uint8Array }[] = []
  let csvRows: Record<string, unknown>[] = []

  for (const path of Object.keys(zip.files)) {
    const entry = zip.files[path]
    if (entry.dir) continue
    const basename = path.split('/').pop() ?? path
    if (basename.toLowerCase().endsWith('.pdf')) {
      const bytes = await entry.async('uint8array')
      teamPdfs.push({ name: basename, bytes })
    } else if (basename.toLowerCase() === 'dip.csv') {
      const text = await entry.async('text')
      const parsed = Papa.parse<Record<string, unknown>>(text, { header: true, skipEmptyLines: true })
      csvRows = parsed.data
    } else if (/\.xlsx?$/i.test(basename) && csvRows.length === 0) {
      csvRows = readDipWorkbook(await entry.async('uint8array'))
    }
  }

  return { teamPdfs, csvRows }
}

// Unions the activity-day tokens for one team's rows in the merged DIP.csv,
// mirroring clean_activity_days' "Day 1, Day 3"-style output (dip_tools.py,
// line 45-54) — reduced here to the plain digit set since we're aggregating
// across every settlement row for the team, not reformatting one cell.
// unique_team_code has no state in it, so when the sheet has a state column
// a row only counts for the team's own state (two states can share an LGA,
// ward and team code).
function collectTeamDays(
  csvRows: Record<string, unknown>[],
  dayColumn: string | null,
  uniqueTeamCode: string,
  teamCodeCol: string | null,
  stateColumn: string | null,
  state: string,
): string[] | null {
  if (!dayColumn || !teamCodeCol) return null
  const days = new Set<number>()
  let matched = false
  for (const row of csvRows) {
    if (row['unique_team_code'] !== uniqueTeamCode) continue
    if (stateColumn && state) {
      const rowState = String(row[stateColumn] ?? '').trim()
      if (rowState && rowState.toLowerCase() !== state.toLowerCase()) continue
    }
    matched = true
    const raw = String(row[dayColumn] ?? '')
    for (const d of raw.match(/\d/g) ?? []) {
      const n = Number(d)
      if (n >= 1 && n <= 4) days.add(n)
    }
  }
  if (!matched) return null
  return Array.from(days).sort().map((d) => `Day ${d}`)
}

// Combines every batch's extracted team PDFs + DIP.csv rows into the final
// analysis this page renders. `unique_team_code` (lga_ward_teamcode, added
// by prepare_dip_data) is the join key back to per-team day-of-activity data
// in the merged CSV — built from the RAW row values, so it only lines up
// with a PDF's parsed (and possibly "/"-mangled) lga/ward/teamCode when
// those don't contain the mangled character; unmatched teams get `days:
// null` rather than a guessed value.
//
// dayColumnOverride (same undefined-vs-null convention as buildIngestNote
// above) re-uses whatever the form's Day-column picker resolved to on the
// UPLOADED file, on the assumption the response DIP.csv carries that same
// column name straight through unchanged — kept consistent with the ingest
// note deliberately, rather than letting this side independently re-guess
// and possibly land on a different column than what the picker showed.
export function buildAnalysis(
  allTeamPdfs: TeamPdfEntry[],
  allCsvRows: Record<string, unknown>[],
  dayColumnOverride?: string | null,
): DipGeneratorAnalysis {
  const csvHeaders = allCsvRows.length > 0 ? Object.keys(allCsvRows[0]) : []
  const dayColumn = dayColumnOverride !== undefined ? dayColumnOverride : findDayOfActivityColumn(csvHeaders)
  const csvStateColumn = detectColumns(csvHeaders).state

  const teamDips: GeneratedTeamDip[] = allTeamPdfs
    .map((entry) => {
      const parsed = parseTeamDipFilename(entry.name) ?? looseTeamDipFilename(entry.name)
      const state = pdfState(entry)
      const uniqueTeamCode = `${parsed.lga}_${parsed.ward}_${parsed.teamCode}`
      const days = collectTeamDays(allCsvRows, dayColumn, uniqueTeamCode, 'unique_team_code', csvStateColumn, state)
      const stat: GeneratedTeamDip = {
        key: `${state}|${entry.name}`,
        state,
        teamType: teamTypeOf(parsed.teamCode),
        lga: parsed.lga,
        ward: parsed.ward,
        teamCode: parsed.teamCode,
        filename: entry.name,
        pages: countPdfPages(entry.bytes),
        days,
        pdfBytes: entry.bytes,
      }
      return stat
    })
    .sort(
      (a, b) =>
        a.state.localeCompare(b.state) || a.lga.localeCompare(b.lga) || a.ward.localeCompare(b.ward) || a.teamCode.localeCompare(b.teamCode),
    )

  const stateSet = new Set(teamDips.map((t) => t.state).filter((name) => name !== ''))
  const lgaSet = new Set(teamDips.map((t) => `${t.state}|${t.lga}`))
  const wardSet = new Set(teamDips.map((t) => `${t.state}|${t.lga}|${t.ward}`))

  return {
    teamDips,
    stateCount: stateSet.size,
    lgaCount: lgaSet.size,
    wardCount: wardSet.size,
    totalTeams: teamDips.length,
    csvRows: allCsvRows,
  }
}

// The rows of the merged DIP data sheet that belong to one state (all of them when the sheet has no state column, since
// there is then nothing to split on). Matching ignores case and surrounding spaces, as the sheet and the batch can
// spell a state slightly differently.
export function csvRowsForState(rows: Record<string, unknown>[], state: string): Record<string, unknown>[] {
  if (rows.length === 0) return rows
  const stateColumn = detectColumns(Object.keys(rows[0])).state
  if (!stateColumn) return rows
  const wanted = state.trim().toLowerCase()
  return rows.filter((row) => String(row[stateColumn] ?? '').trim().toLowerCase() === wanted)
}

// A state's folder name inside the zip: the state as written, with the characters a folder cannot hold made safe.
export function stateFolderName(state: string): string {
  const safe = state.replace(/[\\/:*?"<>|]+/g, '-').replace(/[. ]+$/, '').trim()
  return safe || 'No state'
}

// Assembles the downloadable zip from every completed batch (or, with `state`, from that state's batches only: its PDFs
// and its rows of the data sheet). Deliberately does NOT reproduce the backend's own "DIPS.zip"-named subfolder quirk
// (dip_template.py, line 142) — since this page is already doing client-side assembly work, team PDFs go under a
// plainly-named "DIPS/" folder instead, with the data sheet at the root, same as the real per-batch response. `layout`
// 'state' (the default) puts each state's PDFs in its own folder, DIPS/<State>/; 'flat' keeps them all in DIPS/.
export async function buildFinalZip(
  allTeamPdfs: TeamPdfEntry[],
  allCsvRows: Record<string, unknown>[],
  options: { layout?: ZipLayout; state?: string } = {},
): Promise<Blob> {
  const layout = options.layout ?? 'state'
  const only = options.state
  const pdfs = only === undefined ? allTeamPdfs : allTeamPdfs.filter((entry) => pdfState(entry) === only)
  const csvRows = only === undefined ? allCsvRows : csvRowsForState(allCsvRows, only)

  const zip = new JSZip()
  const dipsFolder = zip.folder('DIPS')
  for (const entry of pdfs) {
    const folder = layout === 'state' ? dipsFolder?.folder(stateFolderName(pdfState(entry))) : dipsFolder
    folder?.file(entry.name, entry.bytes)
  }
  if (csvRows.length > 0) {
    zip.file('DIP.csv', Papa.unparse(csvRows))
  }
  return zip.generateAsync({ type: 'blob' })
}

export function makeBatchId(index: number): string {
  return `batch-${index}`
}

export type { DipBatch }
