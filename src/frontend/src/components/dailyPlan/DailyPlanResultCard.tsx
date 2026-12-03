import { formatBytes } from '../../utils/dailyPlan'

interface DailyPlanResultCardProps {
  fileName: string
  sizeBytes: number
  downloadUrl: string
  /** How many Day columns were added; null when it could not be read from the file. */
  dayColumns: number | null
  warning: string | null
}

export default function DailyPlanResultCard({ fileName, sizeBytes, downloadUrl, dayColumns, warning }: DailyPlanResultCardProps) {
  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '20px 24px',
        display: 'flex',
        flexDirection: 'column',
        gap: 16,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 260px' }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Daily plan is ready</div>
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 3 }}>
            📄 {fileName} — {formatBytes(sizeBytes)}
          </div>
          {dayColumns !== null && (
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 3 }}>
              {dayColumns === 0
                ? 'No Day columns were added.'
                : `${dayColumns} day column${dayColumns === 1 ? '' : 's'} added (Day 1${dayColumns > 1 ? ` to Day ${dayColumns}` : ''}).`}
            </div>
          )}
        </div>
        <a
          href={downloadUrl}
          download={fileName}
          style={{
            background: 'var(--color-primary)',
            color: '#fff',
            borderRadius: 'var(--radius-md)',
            padding: '9px 20px',
            fontSize: 13,
            fontWeight: 600,
            textDecoration: 'none',
          }}
        >
          Download daily plan (.csv)
        </a>
      </div>

      {warning && (
        <div
          role="status"
          style={{
            borderLeft: '4px solid var(--color-warning)',
            background: 'var(--color-bg)',
            borderRadius: 'var(--radius-md)',
            padding: '9px 12px',
            fontSize: 12.5,
          }}
        >
          {warning}
        </div>
      )}
    </div>
  )
}
