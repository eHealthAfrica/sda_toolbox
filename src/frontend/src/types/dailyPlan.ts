// POST /microplan (toolbox/apps/planfeld/dip.py, extract_daily_plan): add a Day 1, Day 2, ... column to a digitized
// micro plan (DIP), with "Yes" where the activity runs that day. One file in, one CSV out.

export interface DailyPlanFormInput {
  /** The digitized micro plan (DIP). */
  dipFile: File
  /** The column of the file that names the activity days, for example "Day 1, Day 3" (the `day_col` query parameter). */
  dayCol: string
}

export interface DailyPlanResponse {
  /** The micro plan as a CSV, with one column added per campaign day. */
  blob: Blob
  /** Set by the backend (X-Data-Warning) when it finished but the file looked wrong. */
  warning: string | null
}
