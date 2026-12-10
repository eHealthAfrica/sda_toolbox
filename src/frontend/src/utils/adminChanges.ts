import Papa from 'papaparse'
import * as XLSX from 'xlsx'
import type { AdminPathColumns } from '../types/mlosAdmin'
import { detectColumns } from './columns'

// The "Names that changed" table of the admin-name standardizer. The backend sends back the standardized CSV and the
// unique counts, not a list of what it renamed, so the page works the list out itself, the way the MLoS Standardize
// tab works out its before/after: it reads the upload and the output and compares them. The standardizer never adds,
// drops or reorders rows (the backend warns if the row count differs), so row N of the output is row N of the upload.
//
// A "change" is one place name as spelled in the upload and what it became: a state, an LGA within its state, or a ward
// within its LGA, with the number of rows it covers. It is MERGED when more than one spelling in the upload ended up as
// the same name in the output (which is what lowers the unique counts the ingest note shows), and RENAMED when it was
// just respelled.

export type ChangeLevel = 'state' | 'lga' | 'ward'
export type ChangeKind = 'renamed' | 'merged'

export interface AdminChange {
  level: ChangeLevel
  /** Where the name sits: '' for a state, the state for an LGA, "State › LGA" for a ward. As spelled in the output. */
  where: string
  /** The name as the upload has it. */
  from: string
  /** The name in the standardized file. */
  to: string
  /** Rows of the file that carry this name. */
  rows: number
  kind: ChangeKind
}

export interface AdminChangeSet {
  changes: AdminChange[]
  renamed: number
  merged: number
}

/** The state, LGA and ward name of every row, in row order. */
export interface PathNames {
  state: string[]
  lga: string[]
  ward: string[]
}

const LEVEL_ORDER: Record<ChangeLevel, number> = { state: 0, lga: 1, ward: 2 }
export const CHANGE_LEVEL_LABELS: Record<ChangeLevel, string> = { state: 'State', lga: 'LGA', ward: 'Ward' }

const isBlank = (value: string) => value.trim() === ''

/** Marks stray spaces so a change like "Sheka " to "Sheka" can be seen: each space of a run, or a leading/trailing one, shows as '·'. */
export function visibleSpaces(name: string): string {
  return name
    .replace(/ {2,}/g, (run) => '·'.repeat(run.length))
    .replace(/ $/, '·')
    .replace(/^ /, '·')
}

/**
 * Compares the names of an upload with those of its standardized output, row by row. Returns null when the two do not
 * have the same number of rows, because the rows then cannot be lined up.
 */
export function computeAdminChanges(upload: PathNames, output: PathNames): AdminChangeSet | null {
  const rows = upload.state.length
  if (
    upload.lga.length !== rows || upload.ward.length !== rows ||
    output.state.length !== rows || output.lga.length !== rows || output.ward.length !== rows
  ) {
    return null
  }

  const groups = new Map<string, AdminChange>()
  // Every spelling that ended up as a given output name, changed or not: more than one means they were merged.
  const spellings = new Map<string, Set<string>>()

  function add(level: ChangeLevel, where: string, from: string, to: string) {
    if (isBlank(from) || isBlank(to)) return
    const target = `${level}\u0000${where}\u0000${to}`
    let seen = spellings.get(target)
    if (!seen) spellings.set(target, (seen = new Set()))
    seen.add(from)
    if (from === to) return
    const key = `${target}\u0000${from}`
    const group = groups.get(key)
    if (group) group.rows += 1
    else groups.set(key, { level, where, from, to, rows: 1, kind: 'renamed' })
  }

  for (let i = 0; i < rows; i++) {
    const state = output.state[i]
    const lga = output.lga[i]
    add('state', '', upload.state[i], state)
    add('lga', state, upload.lga[i], lga)
    add('ward', `${state} › ${lga}`, upload.ward[i], output.ward[i])
  }

  const changes = [...groups.values()]
  for (const change of changes) {
    const seen = spellings.get(`${change.level}\u0000${change.where}\u0000${change.to}`)
    if (seen && seen.size > 1) change.kind = 'merged'
  }
  changes.sort(
    (a, b) =>
      Number(a.kind === 'renamed') - Number(b.kind === 'renamed') ||
      LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level] ||
      b.rows - a.rows ||
      a.from.localeCompare(b.from),
  )
  return {
    changes,
    renamed: changes.filter((c) => c.kind === 'renamed').length,
    merged: changes.filter((c) => c.kind === 'merged').length,
  }
}

interface Table {
  fields: string[]
  rows: Record<string, string>[]
}

function parseCsv(text: string): Table {
  // Names stay text: no number or boolean guessing, so "007" or "TRUE" read back as they were written.
  const parsed = Papa.parse<Record<string, string>>(text, { header: true, dynamicTyping: false, skipEmptyLines: true })
  return { fields: parsed.meta.fields ?? [], rows: parsed.data }
}

async function readUpload(file: File): Promise<Table | null> {
  const lower = file.name.toLowerCase()
  if (lower.endsWith('.csv')) return parseCsv(await file.text())
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls')) {
    const workbook = XLSX.read(new Uint8Array(await file.arrayBuffer()), { type: 'array' })
    const sheet = workbook.Sheets[workbook.SheetNames[0]]
    if (!sheet) return null
    const grid = XLSX.utils.sheet_to_json<unknown[]>(sheet, { header: 1, defval: '', raw: false })
    if (grid.length === 0) return null
    const fields = grid[0].map((cell) => String(cell ?? '').trim())
    const rows = grid.slice(1).map((cells) => {
      const row: Record<string, string> = {}
      fields.forEach((field, index) => {
        row[field] = String(cells[index] ?? '')
      })
      return row
    })
    return { fields, rows }
  }
  return null
}

function pathNames(table: Table, columns: AdminPathColumns): PathNames {
  const read = (column: string) => table.rows.map((row) => String(row[column] ?? ''))
  return { state: read(columns.state), lga: read(columns.lga), ward: read(columns.ward) }
}

export type AdminChangeLoad =
  | { status: 'ready'; set: AdminChangeSet }
  | { status: 'skipped'; reason: string }

/**
 * Lists the names the run changed. `columns` is what the backend sent in X-Admin-Summary; without it the columns are
 * found from the upload's headers. Never throws: whatever stops the comparison comes back as a reason to show, because
 * the standardized file itself is fine.
 */
export async function loadAdminChanges(
  upload: File,
  output: Blob,
  columns: AdminPathColumns | null,
): Promise<AdminChangeLoad> {
  try {
    const before = await readUpload(upload)
    if (!before) {
      return {
        status: 'skipped',
        reason: `The upload "${upload.name}" is not a .csv or Excel file, so its names cannot be compared here. The standardized file is complete; download it to see the result.`,
      }
    }
    let found = columns
    if (!found) {
      const detected = detectColumns(before.fields)
      if (!detected.state || !detected.lga || !detected.ward) {
        return { status: 'skipped', reason: 'The state, LGA and ward columns could not be found in the upload, so its names cannot be compared.' }
      }
      found = { state: detected.state, lga: detected.lga, ward: detected.ward }
    }
    const after = parseCsv(await output.text())
    for (const [label, table] of [['upload', before], ['standardized file', after]] as const) {
      const missing = [found.state, found.lga, found.ward].filter((column) => !table.fields.includes(column))
      if (missing.length) {
        return { status: 'skipped', reason: `The ${label} has no ${missing.map((m) => `"${m}"`).join(', ')} column, so its names cannot be compared.` }
      }
    }
    const set = computeAdminChanges(pathNames(before, found), pathNames(after, found))
    if (!set) {
      return {
        status: 'skipped',
        reason: `The upload has ${before.rows.length.toLocaleString('en-US')} rows and the standardized file ${after.rows.length.toLocaleString('en-US')}, so the names cannot be lined up row by row.`,
      }
    }
    return { status: 'ready', set }
  } catch (err) {
    console.warn('Could not list the changed admin names:', err)
    return { status: 'skipped', reason: 'The names that changed could not be listed for this file. The standardized file itself is complete.' }
  }
}
