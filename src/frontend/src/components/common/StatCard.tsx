import type { CSSProperties, ReactNode } from 'react'

interface StatCardProps {
  label: string
  value: ReactNode
  accentColor?: string
  hint?: string
  // Optional — lets a card double as a filter toggle (e.g. MlosQcPage's
  // issue-flag cards filtering the settlement table below). Cards that
  // don't pass onClick render exactly as before.
  onClick?: () => void
  active?: boolean
  // Smaller padding and type for cards that sit in a half-width column.
  compact?: boolean
}

const cardStyle = (accentColor?: string, clickable?: boolean, active?: boolean, compact?: boolean): CSSProperties => ({
  background: active ? '#eaf1fb' : 'var(--color-surface)',
  border: active ? '1px solid var(--color-primary)' : '1px solid var(--color-border)',
  borderTop: accentColor ? `3px solid ${accentColor}` : '1px solid var(--color-border)',
  borderRadius: 'var(--radius-lg)',
  boxShadow: 'var(--shadow-sm)',
  padding: compact ? '5px 10px' : '14px 16px',
  minWidth: compact ? 96 : 150,
  flex: compact ? '1 1 96px' : '1 1 150px',
  cursor: clickable ? 'pointer' : undefined,
  transition: 'border-color .12s, background .12s',
})

export default function StatCard({ label, value, accentColor, hint, onClick, active, compact }: StatCardProps) {
  return (
    <div
      style={cardStyle(accentColor, !!onClick, active, compact)}
      onClick={onClick}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
    >
      <div style={{ fontSize: compact ? 10.5 : 12, color: 'var(--color-text-muted)', marginBottom: compact ? 2 : 6 }}>{label}</div>
      <div style={{ fontSize: compact ? 15 : 24, fontWeight: 700, lineHeight: 1.1 }}>{value}</div>
      {hint && (
        <div style={{ fontSize: compact ? 10 : 11, color: 'var(--color-text-muted)', marginTop: compact ? 1 : 4 }}>{hint}</div>
      )}
      {onClick && (
        <div style={{ fontSize: 10.5, color: 'var(--color-primary)', marginTop: 6, fontWeight: 600 }}>
          {active ? 'Filtering below · click to clear' : 'Click to filter below'}
        </div>
      )}
    </div>
  )
}
