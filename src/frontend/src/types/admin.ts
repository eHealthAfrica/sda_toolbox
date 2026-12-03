// Response shapes for the read-only routes the Admin page reads, besides the ones in types/reliability.ts and
// types/jobs.ts. Mirrors toolbox/job_tracker/router.py (GET /alerts, GET /upload-limit) and
// toolbox/apps/db_access/uuid_checker.py (GET and DELETE /uuid_cache).

export interface AlertRow {
  // Which rule raised it (A1, A2, ...), the tool it was about ('' for platform-wide ones) and its severity.
  rule: string
  tool: string
  severity: string
  sent_at: string
  // Channels the alert actually reached, e.g. ['webhook', 'email'].
  channels: string[]
  summary: string | null
}

export interface AlertsResponse {
  // Whether each channel is set up on the server. The webhook URL and addresses are never sent.
  channels: { webhook: boolean; email: boolean }
  recent: AlertRow[]
}

export interface UploadLimit {
  // null when the limit is switched off (MAX_UPLOAD_MB unset or 0).
  max_upload_bytes: number | null
  max_upload_mb: number | null
}

export interface UuidCacheInfo {
  // UUIDs that are reserved right now, and when the oldest and newest were reserved (ISO, UTC).
  count: number
  oldest: string | null
  newest: string | null
}
