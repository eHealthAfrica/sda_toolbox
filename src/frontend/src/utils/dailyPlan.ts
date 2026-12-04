import Papa from 'papaparse'
import * as XLSX from 'xlsx'

/** Name offered for the download: the uploaded file's name with "_daily_plan.csv" in place of its extension. */
export function dailyPlanName(uploadedName: string): string {
  const base = uploadedName.replace(/\.[^./\\]+$/, '').trim()
  return `${base || 'micro_plan'}_daily_plan.csv`
}

/**
 * The header to preselect as the activity day column: one named "Days" (the name the tool used to require), else the
 * first one with the word "day" in it. Null when neither exists, and the person chooses.
 */
export function findDaysColumn(headers: string[]): string | null {
  return headers.find((h) => /^\s*days?\s*$/i.test(h)) ?? headers.find((h) => /\bdays?\b/i.test(h)) ?? null
}

const CSV_HEADER_BYTES = 256 * 1024

/**
 * Just the column names of the uploaded micro plan, read in the browser so the form can offer them. Quicker than
 * utils/dailyReport.ts::readSettlementListHeaders, which a big file makes wait: a CSV is read only as far as its first
 * 256 KB (a header line is short) and a workbook is opened with `sheetRows: 1`, so no data cell is parsed. Returns an
 * empty list for any other file type.
 */
export async function readPlanHeaders(file: File): Promise<string[]> {
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''

  if (extension === 'csv') {
    const text = await file.slice(0, CSV_HEADER_BYTES).text()
    const parsed = Papa.parse<Record<string, string>>(text, { header: true, preview: 1 })
    return (parsed.meta.fields ?? []).filter((h) => h.trim() !== '')
  }

  if (extension === 'xlsx' || extension === 'xls') {
    const workbook = XLSX.read(new Uint8Array(await file.arrayBuffer()), { type: 'array', sheetRows: 1 })
    const sheet = workbook.Sheets[workbook.SheetNames[0]]
    const rows = XLSX.utils.sheet_to_json(sheet, { header: 1 }) as unknown[][]
    return (rows[0] ?? []).map((v) => (v == null ? '' : String(v))).filter((h) => h.trim() !== '')
  }

  return []
}

/**
 * How many "Day N" columns the result has, read from the CSV's header line. Null when the header cannot be read
 * (the page then just leaves the number out). Cells are split on commas, which is enough for a header: the day
 * columns never hold one.
 */
export function countDayColumns(csvText: string): number | null {
  const header = csvText.replace(/^﻿/, '').split(/\r?\n/, 1)[0]
  if (!header) return null
  return header.split(',').filter((cell) => /^"?Day \d+"?$/.test(cell.trim())).length
}

/** Reads just the start of the blob: a header line is short, and the file itself can be large. */
export async function readDayColumns(blob: Blob): Promise<number | null> {
  try {
    return countDayColumns(await blob.slice(0, 64 * 1024).text())
  } catch {
    return null
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
