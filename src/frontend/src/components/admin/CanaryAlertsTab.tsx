import { useMemo } from 'react'
import { fetchAlerts, fetchJobs } from '../../api/client'
import type { JobRow } from '../../types/jobs'
import { formatMs, relativeTime, truncate } from '../../utils/reliability'
import { Card, EmptyNote, Pill, buttonStyle, monoStyle, tdStyle, thStyle } from '../reliability/reliabilityShared'
import { useAdminData } from './useAdminData'

const HISTORY_SHOWN = 28

const SEVERITY_COLORS: Record<string, { background: string; color: string }> = {
  sev1: { background: '#fbe6e6', color: 'var(--color-critical)' },
  sev2: { background: '#fdf1d6', color: '#8a5a00' },
  sev3: { background: '#e7eefc', color: 'var(--color-primary)' },
}

// The newest canary run of each tool, worst-looking first (a failing tool before a passing one).
function latestPerTool(jobs: JobRow[]): JobRow[] {
  const seen = new Map<string, JobRow>()
  for (const job of jobs) if (!seen.has(job.tool)) seen.set(job.tool, job) // jobs arrive newest first
  return [...seen.values()].sort((a, b) => Number(b.status === 'failed') - Number(a.status === 'failed') || a.label.localeCompare(b.label))
}

interface CanaryAlertsTabProps {
  active: boolean
}

/** Admin → Canary & alerts: how the scheduled canary checks have been doing (read from the jobs the canary
 *  logs, source = canary) and which alerts the server has sent. Read-only: the canary is started by the
 *  host's scheduler, and the alert channels are set in the server's environment. */
export default function CanaryAlertsTab({ active }: CanaryAlertsTabProps) {
  const canary = useAdminData(() => fetchJobs({ limit: 200, source: 'canary' }), active, 60_000)
  const alerts = useAdminData(() => fetchAlerts(50), active, 60_000)

  const runs = useMemo(() => (canary.data ?? []).filter((job) => job.source === 'canary' && job.status !== 'active'), [canary.data])
  const history = runs.slice(0, HISTORY_SHOWN).reverse() // oldest on the left
  const latest = useMemo(() => latestPerTool(runs), [runs])
  const failing = latest.filter((job) => job.status === 'failed').length

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Card
        title="Canary checks"
        sub="A tiny fixture file is pushed through each key tool on a schedule, so a break is found before an analyst finds it"
        right={
          <button type="button" style={buttonStyle} onClick={canary.reload}>
            Refresh
          </button>
        }
      >
        {canary.state === 'loading' && !canary.data && <EmptyNote>Loading canary history…</EmptyNote>}
        {canary.state === 'error' && !canary.data && <EmptyNote>Could not load canary history from the backend.</EmptyNote>}
        {canary.data && runs.length === 0 && (
          <EmptyNote>No canary runs recorded yet. The canary runs from the host’s scheduler (scripts/schedule_canary.ps1).</EmptyNote>
        )}
        {runs.length > 0 && (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
              <Pill
                label={failing === 0 ? 'All checks passing' : `${failing} failing`}
                background={failing === 0 ? '#e9f8e9' : '#fbe6e6'}
                color={failing === 0 ? '#0a7a0a' : 'var(--color-critical)'}
              />
              <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>Last run {relativeTime(runs[0].started_at)}</span>
            </div>
            <div aria-label={`Last ${history.length} canary runs`} style={{ display: 'flex', gap: 3, flexWrap: 'wrap', marginBottom: 14 }}>
              {history.map((job) => (
                <span
                  key={job.id}
                  title={`${job.label}: ${job.status}, ${new Date(job.started_at).toLocaleString()}`}
                  style={{
                    width: 14,
                    height: 24,
                    borderRadius: 3,
                    background: job.status === 'failed' ? 'var(--color-critical)' : 'var(--color-good)',
                    opacity: job.status === 'failed' ? 1 : 0.75,
                  }}
                />
              ))}
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 520 }}>
                <thead>
                  <tr>
                    <th style={thStyle}>Check</th>
                    <th style={thStyle}>Last result</th>
                    <th style={thStyle}>When</th>
                    <th style={{ ...thStyle, textAlign: 'right' }}>Duration</th>
                    <th style={thStyle}>Error</th>
                  </tr>
                </thead>
                <tbody>
                  {latest.map((job) => (
                    <tr key={job.tool}>
                      <td style={tdStyle}>{job.label}</td>
                      <td style={tdStyle}>
                        <Pill
                          label={job.status === 'failed' ? 'Failed' : 'Passed'}
                          background={job.status === 'failed' ? '#fbe6e6' : '#e9f8e9'}
                          color={job.status === 'failed' ? 'var(--color-critical)' : '#0a7a0a'}
                        />
                      </td>
                      <td style={tdStyle}>{relativeTime(job.started_at)}</td>
                      <td style={{ ...tdStyle, textAlign: 'right' }}>{job.duration_ms === null ? '—' : formatMs(job.duration_ms)}</td>
                      <td style={{ ...tdStyle, ...monoStyle, color: 'var(--color-text-secondary)' }}>
                        {job.status === 'failed' ? truncate(job.error_detail ?? job.error ?? '', 80) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>

      <Card title="Notification channels" sub="Where alerts are delivered. Set in the server’s environment, so they are shown here but not edited here">
        {alerts.state === 'unavailable' && <EmptyNote>This backend has no /alerts route yet.</EmptyNote>}
        {alerts.state === 'error' && !alerts.data && <EmptyNote>Could not load alert settings from the backend.</EmptyNote>}
        {alerts.state === 'loading' && !alerts.data && <EmptyNote>Loading…</EmptyNote>}
        {alerts.data && (
          <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
            {(
              [
                ['Slack / Teams webhook', alerts.data.channels.webhook, 'ALERT_WEBHOOK_URL'],
                ['Email', alerts.data.channels.email, 'ALERT_EMAIL_TO and SMTP_HOST'],
              ] as const
            ).map(([name, on, setting]) => (
              <li
                key={name}
                style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 0', borderTop: '1px solid var(--color-border)', fontSize: 12.5 }}
              >
                <span style={{ fontWeight: 600 }}>{name}</span>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{setting}</span>
                <span style={{ marginLeft: 'auto' }}>
                  <Pill
                    label={on ? 'Active' : 'Not set up'}
                    background={on ? '#e9f8e9' : '#eeede9'}
                    color={on ? '#0a7a0a' : 'var(--color-text-secondary)'}
                  />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Recent alerts" sub="What was sent, and why. Newest first">
        {alerts.data && alerts.data.recent.length === 0 && <EmptyNote>No alerts have been sent yet.</EmptyNote>}
        {alerts.data && alerts.data.recent.length > 0 && (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 560 }}>
              <thead>
                <tr>
                  <th style={thStyle}>When</th>
                  <th style={thStyle}>Severity</th>
                  <th style={thStyle}>Rule</th>
                  <th style={thStyle}>Message</th>
                  <th style={thStyle}>Sent to</th>
                </tr>
              </thead>
              <tbody>
                {alerts.data.recent.map((alert, index) => (
                  <tr key={`${alert.sent_at}-${alert.rule}-${index}`}>
                    <td style={tdStyle} title={new Date(alert.sent_at).toLocaleString()}>
                      {relativeTime(alert.sent_at)}
                    </td>
                    <td style={tdStyle}>
                      <Pill
                        label={alert.severity}
                        background={(SEVERITY_COLORS[alert.severity] ?? SEVERITY_COLORS.sev3).background}
                        color={(SEVERITY_COLORS[alert.severity] ?? SEVERITY_COLORS.sev3).color}
                      />
                    </td>
                    <td style={{ ...tdStyle, ...monoStyle }}>{alert.rule}</td>
                    <td style={tdStyle}>{alert.summary ?? '—'}</td>
                    <td style={tdStyle}>{alert.channels.join(', ') || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
