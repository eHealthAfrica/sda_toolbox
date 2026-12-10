import { ADMIN_LEVELS } from '../types/mlosAdmin'
import type { AdminCounts, AdminLevel, AdminPathColumns, AdminSummary } from '../types/mlosAdmin'

export const LEVEL_LABELS: Record<AdminLevel, string> = { states: 'States', lgas: 'LGAs', wards: 'Wards' }

// How each level reads inside a sentence.
const LEVEL_WORDS: Record<AdminLevel, string> = { states: 'states', lgas: 'LGAs', wards: 'wards' }

/** The warning code the backend uses for fewer unique names (dataops/mlos_admin_standardize.py); the page words it itself. */
export const REDUCED_CODE = 'admin_names_reduced'

function readCounts(value: unknown): AdminCounts | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  const counts = {} as AdminCounts
  for (const level of ADMIN_LEVELS) {
    const count = record[level]
    if (typeof count !== 'number' || !Number.isInteger(count) || count < 0) return null
    counts[level] = count
  }
  return counts
}

function readPathColumns(value: unknown): AdminPathColumns | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  const { state, lga, ward } = record
  if (typeof state !== 'string' || typeof lga !== 'string' || typeof ward !== 'string') return null
  return { state, lga, ward }
}

/**
 * Reads the X-Admin-Summary header, JSON like
 * {"rows": 9120, "input": {"states": 1, "lgas": 20, "wards": 415}, "output": {"states": 1, "lgas": 20, "wards": 412},
 *  "states_not_found": [], "columns": {"state": "State", "lga": "LGA", "ward": "Ward"}}  (columns is optional).
 * Both sides need all three counts. Anything else, including a missing header, gives null so the page shows no numbers
 * rather than wrong ones.
 */
export function parseAdminSummary(header: string | null): AdminSummary | null {
  if (!header) return null
  try {
    const body: unknown = JSON.parse(header)
    if (typeof body !== 'object' || body === null || Array.isArray(body)) return null
    const record = body as Record<string, unknown>
    const input = readCounts(record.input)
    const output = readCounts(record.output)
    if (!input || !output) return null
    const rows = typeof record.rows === 'number' && Number.isFinite(record.rows) ? record.rows : 0
    const notFound = Array.isArray(record.states_not_found)
      ? record.states_not_found.filter((name): name is string => typeof name === 'string')
      : []
    return { rows, input, output, statesNotFound: notFound, columns: readPathColumns(record.columns) }
  } catch {
    return null
  }
}

export interface ReducedLevel {
  level: AdminLevel
  before: number
  after: number
}

/** Every level that has fewer unique names in the output than in the upload, in states, LGAs, wards order. */
export function reducedLevels(summary: AdminSummary): ReducedLevel[] {
  return ADMIN_LEVELS.filter((level) => summary.output[level] < summary.input[level]).map((level) => ({
    level,
    before: summary.input[level],
    after: summary.output[level],
  }))
}

/** "wards 412 (was 415), LGAs 19 (was 20)" */
export function reducedDetail(reduced: ReducedLevel[]): string {
  return reduced
    .map(({ level, before, after }) => `${LEVEL_WORDS[level]} ${after.toLocaleString('en-US')} (was ${before.toLocaleString('en-US')})`)
    .join(', ')
}

/** Share of the upload's unique names that are still there in the output, "99.4%". Under 100% for a reduced level. */
export function keptShare(before: number, after: number): string {
  if (before <= 0) return '100%'
  // Rounded down to one decimal, so a level that lost any names never reads as a full "100.0%".
  const share = Math.floor((after / before) * 1000) / 10
  return `${share.toFixed(1)}%`
}

export interface DataWarning {
  code: string
  message: string
}

/**
 * Splits the X-Data-Warning text, "code: message; code: message", into its findings. A '; ' only starts a new finding
 * when what follows looks like "code: ", so a message that has a '; ' inside it stays in one piece.
 */
export function splitWarnings(text: string | null): DataWarning[] {
  if (!text) return []
  return text
    .split(/;\s+(?=[a-z][a-z0-9_]*:\s)/)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const match = /^([a-z][a-z0-9_]*):\s+([\s\S]*)$/.exec(part)
      return match ? { code: match[1], message: match[2] } : { code: '', message: part }
    })
}

/** The warnings the backend sent, without the fewer-unique-names one (the ingest note words that itself from the numbers). */
export function otherWarnings(text: string | null): DataWarning[] {
  return splitWarnings(text).filter((warning) => warning.code !== REDUCED_CODE)
}

/** Name for the downloaded CSV: the upload's own name plus "_admin_standardized", so it never overwrites the original. */
export function adminStandardizedName(originalName: string): string {
  const trimmed = originalName.trim()
  const dot = trimmed.lastIndexOf('.')
  const hasExtension = dot > 0 && dot < trimmed.length - 1
  const base = hasExtension ? trimmed.slice(0, dot) : trimmed
  return `${base || 'mlos'}_admin_standardized.csv`
}
