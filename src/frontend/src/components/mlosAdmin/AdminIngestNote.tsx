import type { AdminSummary } from '../../types/mlosAdmin'
import { ADMIN_LEVELS } from '../../types/mlosAdmin'
import { LEVEL_LABELS, keptShare, otherWarnings, reducedDetail, reducedLevels } from '../../utils/adminStandardize'

interface AdminIngestNoteProps {
  summary: AdminSummary
  /** The X-Data-Warning text of the run, when the backend sent one. */
  warning: string | null
}

const AMBER = { bg: '#fff6e2', cellBg: '#fffaf0', border: '#e7c67a', text: '#6b4f16', strong: '#8a5a00', head: '#5a4000' }

// Where a level's names are counted, shown beside its label: the same LGA name can sit in two states, and the same ward
// name in two LGAs, so those levels are counted within their parent.
const LEVEL_SCOPE: Record<(typeof ADMIN_LEVELS)[number], string> = { states: '', lgas: 'within state', wards: 'within LGA' }

const chipBase = {
  display: 'inline-flex',
  alignItems: 'center',
  fontSize: 11,
  fontWeight: 600,
  padding: '3px 9px',
  borderRadius: 20,
} as const

// What the standardizer did with the upload, in numbers: the unique states, LGAs and wards before and after. LGAs are
// counted per state and wards per state and LGA, because the same name repeats across them. Standardizing matches
// each LGA and ward to the spelling in the ward boundary, so spellings that were really one place become one name; a
// lower count in the output is therefore normal, but also what a wrong match looks like, so it is called out. It is
// only a warning: the result is still there and can be downloaded.
export default function AdminIngestNote({ summary, warning }: AdminIngestNoteProps) {
  const reduced = reducedLevels(summary)
  const reducedSet = new Set(reduced.map((r) => r.level))
  const others = otherWarnings(warning)

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '16px 18px',
        marginBottom: 16,
      }}
    >
      <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Ingest note</h2>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
        Unique names in the upload against the standardized file. An LGA is counted within its state and a ward within its
        LGA, because those names repeat across the country.
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14 }}>
        {ADMIN_LEVELS.map((level) => {
          const before = summary.input[level]
          const after = summary.output[level]
          const isReduced = reducedSet.has(level)
          return (
            <div
              key={level}
              style={{
                border: `1px solid ${isReduced ? AMBER.border : 'var(--color-border)'}`,
                background: isReduced ? AMBER.cellBg : 'var(--color-surface-2)',
                borderRadius: 12,
                padding: '14px 16px',
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--color-text-secondary)' }}>
                {LEVEL_LABELS[level]}
                {LEVEL_SCOPE[level] && (
                  <span style={{ fontWeight: 400, color: 'var(--color-text-muted)', marginLeft: 5 }}>{LEVEL_SCOPE[level]}</span>
                )}
              </div>

              <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, margin: '10px 0 8px' }}>
                <div>
                  <div style={{ fontSize: 24, fontWeight: 650, letterSpacing: '-0.015em', fontVariantNumeric: 'tabular-nums' }}>
                    {before.toLocaleString('en-US')}
                  </div>
                  <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>in upload</div>
                </div>
                <div aria-hidden="true" style={{ color: 'var(--color-text-muted)', fontSize: 18, paddingBottom: 14 }}>
                  →
                </div>
                <div>
                  <div
                    style={{
                      fontSize: 24,
                      fontWeight: 650,
                      letterSpacing: '-0.015em',
                      fontVariantNumeric: 'tabular-nums',
                      color: isReduced ? AMBER.strong : undefined,
                    }}
                  >
                    {after.toLocaleString('en-US')}
                  </div>
                  <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>in output</div>
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', fontSize: 11, color: 'var(--color-text-muted)' }}>
                {isReduced ? (
                  <>
                    <span style={{ ...chipBase, background: AMBER.bg, color: AMBER.strong }}>
                      −{(before - after).toLocaleString('en-US')} fewer
                    </span>
                    <span>{keptShare(before, after)} of names kept</span>
                  </>
                ) : (
                  <span style={{ ...chipBase, background: '#e9f8e9', color: '#006300' }}>no change</span>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {reduced.length > 0 && (
        <div
          role="status"
          style={{
            display: 'flex',
            gap: 11,
            background: AMBER.bg,
            border: `1px solid ${AMBER.border}`,
            borderRadius: 10,
            padding: '12px 14px',
            marginTop: 14,
            fontSize: 12.5,
            lineHeight: 1.55,
            color: AMBER.text,
          }}
        >
          <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true" style={{ flex: 'none', marginTop: 1, color: '#b87a00' }}>
            <path d="M8 1.8l6.5 11.4H1.5L8 1.8z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
            <path d="M8 6.4v3M8 11.3v.1" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          <div>
            <b style={{ color: AMBER.head }}>The standardized file has fewer unique names than the upload: {reducedDetail(reduced)}.</b>{' '}
            Names that were matched to the same boundary name are merged into one, so check the standardized names before
            using the file. <b style={{ color: AMBER.head }}>You can still download it.</b>
          </div>
        </div>
      )}

      {others.length > 0 && (
        <ul role="status" style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 12, lineHeight: 1.55, color: AMBER.text }}>
          {others.map((item) => (
            <li key={`${item.code}:${item.message}`}>{item.message}</li>
          ))}
        </ul>
      )}

      {reduced.length === 0 && (
        <div
          style={{
            display: 'flex',
            gap: 10,
            alignItems: 'center',
            background: '#e9f8e9',
            border: '1px solid #b9e3b9',
            borderRadius: 10,
            padding: '11px 14px',
            marginTop: 14,
            fontSize: 12.5,
            color: '#006300',
          }}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M3 8.5l3.2 3.2L13 4.6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          No unique states, LGAs or wards were lost in standardizing.
        </div>
      )}
    </div>
  )
}
