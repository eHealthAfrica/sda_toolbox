import { formatBytes } from '../../utils/dailyPlan'

interface DipStandardizeResultCardProps {
  fileName: string
  sizeBytes: number
  downloadUrl: string
  warning: string | null
  /** Rows on the QC Review sheet; null when the workbook could not be read here. */
  reviewRows: number | null
}

export default function DipStandardizeResultCard({ fileName, sizeBytes, downloadUrl, warning, reviewRows }: DipStandardizeResultCardProps) {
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
        marginBottom: 16,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 260px' }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Standardized DIP is ready</div>
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 3 }}>
            📄 {fileName} — {formatBytes(sizeBytes)}
          </div>
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 3 }}>
            Two sheets: “Standardized” (every standardized row) and “QC Review”
            {reviewRows === null
              ? ' (the rows that broke a rule).'
              : reviewRows === 0
                ? ' (empty: every row passed).'
                : ` (${reviewRows.toLocaleString()} record${reviewRows === 1 ? '' : 's'} to check).`}
          </div>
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
          Download standardized DIP (.xlsx)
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
