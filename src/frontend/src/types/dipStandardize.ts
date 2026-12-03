// POST /microplan/standardize (toolbox/apps/planfeld/dip.py, standardize_daily_plan): rewrite the activity day column
// ("day 1 & 3" -> "Day 1, 3") and the team code column ("12/13" -> "012", "013") of a digitized micro plan (DIP).
// One file in, one Excel workbook out: a "Standardized" sheet and a "QC Review" sheet.

export interface StandardizeDipFormInput {
  /** The digitized micro plan (DIP). */
  dipFile: File
  /** The activity day column (`day_col`). Empty: the tool looks for it. */
  dayCol: string
  /** The team code column (`team_col`). Empty: the tool looks for it. */
  teamCol: string
  /** One row per team for a settlement that lists several (`split_teams`), as the validator expects. */
  splitTeams: boolean
}

export interface StandardizeDipResponse {
  /** The workbook: every standardized row, and the rows that broke a rule. */
  blob: Blob
  /** Set by the backend (X-Data-Warning) when it finished but the file looked wrong. */
  warning: string | null
}
