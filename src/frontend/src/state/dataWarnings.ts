import { useSyncExternalStore } from 'react'
import { parseDataWarning } from '../utils/dataWarnings'
import type { DataFinding } from '../utils/dataWarnings'

// Data-check warnings seen in this browser session. api/client.ts records one whenever a response carries an
// `X-Data-Warning` header that no result card already shows (see apiFetch), and the banner under the page
// title (components/layout/DataWarningBanner.tsx) lists them until the user dismisses them. Held in memory
// only: the permanent record is the job's `data_warning` field, shown in Admin → Data checks.

export interface DataWarningEntry {
  id: number
  at: number
  /** The API path that answered, e.g. '/tracking/gridded'. */
  path: string
  findings: DataFinding[]
}

const MAX_ENTRIES = 20

let entries: DataWarningEntry[] = []
let nextId = 1
const listeners = new Set<() => void>()

function publish(next: DataWarningEntry[]) {
  entries = next
  listeners.forEach((listener) => listener())
}

export function recordDataWarning(path: string, raw: string): void {
  const findings = parseDataWarning(raw)
  if (findings.length === 0) return
  publish([{ id: nextId++, at: Date.now(), path, findings }, ...entries].slice(0, MAX_ENTRIES))
}

export function dismissDataWarning(id: number): void {
  publish(entries.filter((entry) => entry.id !== id))
}

export function clearDataWarnings(): void {
  if (entries.length > 0) publish([])
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useDataWarnings(): DataWarningEntry[] {
  return useSyncExternalStore(subscribe, () => entries)
}
