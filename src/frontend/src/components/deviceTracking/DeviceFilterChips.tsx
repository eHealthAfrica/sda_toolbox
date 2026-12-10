import type { Chip } from '../../utils/deviceTrackingEngine'

// The page-wide filters picked from the charts, as removable chips, in the same frame and chip style as the
// filter bar above it. Only drawn while at least one is active.
export default function DeviceFilterChips({ chips, onRemove, onClearAll }: { chips: Chip[]; onRemove: (chip: Chip) => void; onClearAll: () => void }) {
  if (chips.length === 0) return null
  return (
    <div
      role="region"
      aria-label="Filters picked from the charts"
      style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10, background: 'var(--color-surface-2)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: '14px 20px' }}
    >
      <span style={{ fontSize: 12, color: 'var(--color-text-muted)', fontWeight: 600, marginRight: 4 }}>Picked from the charts</span>
      {chips.map((c) => (
        <span key={c.dim} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, background: '#eaf1fb', color: 'var(--color-primary)', borderRadius: 20, padding: '5px 8px 5px 12px', fontSize: 12.5, fontWeight: 600 }}>
          {c.label}
          <button
            type="button"
            onClick={() => onRemove(c)}
            aria-label={`Remove filter ${c.label}`}
            style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer', fontSize: 15, lineHeight: 1, padding: '0 4px' }}
          >
            ×
          </button>
        </span>
      ))}
      {chips.length > 1 && (
        <button type="button" onClick={onClearAll} style={{ background: 'transparent', border: 'none', color: 'var(--color-primary)', fontSize: 12.5, fontWeight: 600, cursor: 'pointer', padding: '4px 6px' }}>
          Clear all
        </button>
      )}
      <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--color-text-muted)' }}>
        Every chart, card, line list and download is narrowed to these. Select a chart part again to remove it.
      </span>
    </div>
  )
}
