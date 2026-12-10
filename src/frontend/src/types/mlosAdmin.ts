// POST /qc/standardize/admin (toolbox/apps/mlos/standardize_admin.py): standardize the state, LGA and ward names of an
// MLoS to the ward boundary. `mlos_file` is a bare UploadFile (the only form field). The response body is the
// standardized CSV; two optional response headers add to it: X-Admin-Summary (the unique names before and after, built
// by toolbox/dataops/mlos_admin_standardize.py::summary) and X-Data-Warning. Both have to be listed in
// sda_toolbox.py's CORS `expose_headers` for the browser to let this code read them.

export interface AdminStandardizeFormInput {
  mlosFile: File | null
}

export const ADMIN_LEVELS = ['states', 'lgas', 'wards'] as const
export type AdminLevel = (typeof ADMIN_LEVELS)[number]

/** Unique states, LGAs (per state) and wards (per state and LGA). */
export type AdminCounts = Record<AdminLevel, number>

/** The columns the backend read the state, LGA and ward names from. */
export interface AdminPathColumns {
  state: string
  lga: string
  ward: string
}

export interface AdminSummary {
  /** Rows in the output (the same as in the upload when all is well). */
  rows: number
  /** Unique names in the upload. */
  input: AdminCounts
  /** Unique names in the standardized file. */
  output: AdminCounts
  /** States of the upload that the ward boundary layer has no wards for. */
  statesNotFound: string[]
  /** The state, LGA and ward columns the backend used. Null from a backend that does not send them. */
  columns: AdminPathColumns | null
}

export interface AdminStandardizeResponse {
  /** The standardized CSV. */
  blob: Blob
  /** Null when the backend did not send the summary header. */
  summary: AdminSummary | null
  /** The X-Data-Warning header text, or null when the backend found nothing to warn about. */
  warning: string | null
}
