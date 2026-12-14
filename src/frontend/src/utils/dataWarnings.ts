// The data checks (toolbox/dataops) report what they found as one line in the `X-Data-Warning` response header,
// and the job tracker keeps the same line in the job's `data_warning` field. The line is
// "<code>: <message>; <code>: <message>", so this file splits it back into findings.

export interface DataFinding {
  code: string
  message: string
}

// A finding starts with a lower-case code and a colon, so ';' followed by one is a boundary. A ';' inside a
// message (followed by anything else) is not.
const BOUNDARY = /;\s+(?=[a-z][a-z0-9_]*:\s)/
const FINDING = /^([a-z][a-z0-9_]*):\s*([\s\S]*)$/

export function parseDataWarning(raw: string | null | undefined): DataFinding[] {
  if (!raw) return []
  return raw
    .split(BOUNDARY)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const match = FINDING.exec(part)
      return match ? { code: match[1], message: match[2].trim() } : { code: 'warning', message: part }
    })
}

/** 'skipped_malformed_rows' → 'Skipped malformed rows'. */
export function findingLabel(code: string): string {
  const words = code.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** How many times each finding code appears across the given warning lines, most frequent first. */
export function countFindings(lines: Array<string | null | undefined>): Array<{ code: string; count: number }> {
  const counts = new Map<string, number>()
  for (const line of lines) {
    for (const finding of parseDataWarning(line)) counts.set(finding.code, (counts.get(finding.code) ?? 0) + 1)
  }
  return [...counts.entries()].map(([code, count]) => ({ code, count })).sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
}
