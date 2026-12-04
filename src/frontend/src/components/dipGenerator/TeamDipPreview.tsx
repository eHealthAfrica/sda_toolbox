import { useEffect, useMemo, useState } from 'react'
import type { GeneratedTeamDip } from '../../types/dipGenerator'
import { TEAM_TYPE_LABEL } from '../../utils/dipGeneratorFilter'

interface TeamDipPreviewProps {
  teamDips: GeneratedTeamDip[] // the teams the page's filters leave
  selectedKey: string | null
  onSelect: (key: string) => void
  hasStates: boolean
}

// A run can hold thousands of PDFs; a select of every one of them is slow to build and no way to browse, so the list
// stops here and says how many more the filters would bring into view.
const MAX_OPTIONS = 400

// Same real-object-URL pattern as dipMapMerger/MapBookPreview.tsx — renders
// the actual returned PDF bytes, not a mockup image. It follows the page's
// filters: the pick list holds the teams in scope, and the first of them is
// shown until another is chosen.
export default function TeamDipPreview({ teamDips, selectedKey, onSelect, hasStates }: TeamDipPreviewProps) {
  const selected = useMemo(
    () => teamDips.find((t) => t.key === selectedKey) ?? teamDips[0] ?? null,
    [teamDips, selectedKey]
  )
  const options = useMemo(() => {
    const shown = teamDips.slice(0, MAX_OPTIONS)
    if (selected && !shown.includes(selected)) shown.unshift(selected)
    return shown
  }, [teamDips, selected])
  const [objectUrl, setObjectUrl] = useState<string | null>(null)

  useEffect(() => {
    if (!selected) {
      setObjectUrl(null)
      return
    }
    // See MapBookPreview.tsx for why .slice().buffer is needed here — newer
    // TypeScript DOM typings make Uint8Array.buffer generic over
    // ArrayBufferLike, which BlobPart doesn't accept directly.
    const blob = new Blob([selected.pdfBytes.slice().buffer as ArrayBuffer], { type: 'application/pdf' })
    const url = URL.createObjectURL(blob)
    setObjectUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [selected])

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
      <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Team DIP preview</h2>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
        Pick any generated team PDF to preview it inline before downloading the full zip. The list follows the filters in
        the table below.
      </div>
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <div style={{ width: 260, flexShrink: 0 }}>
          <select
            value={selected?.key ?? ''}
            onChange={(e) => onSelect(e.target.value)}
            disabled={teamDips.length === 0}
            style={{
              width: '100%',
              padding: '7px 9px',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              fontSize: 12.5,
              marginBottom: 12,
            }}
          >
            {teamDips.length === 0 && <option value="">No teams match</option>}
            {options.map((t) => (
              <option key={t.key} value={t.key}>
                {t.filename}
              </option>
            ))}
            {teamDips.length > options.length && (
              <option disabled value="">
                … {(teamDips.length - options.length).toLocaleString()} more — narrow with the filters
              </option>
            )}
          </select>
          {selected && (
            <table style={{ fontSize: 11.5, width: '100%' }}>
              <tbody>
                {hasStates && <MetaRow label="State" value={selected.state || '—'} />}
                <MetaRow label="LGA" value={selected.lga} />
                <MetaRow label="Ward" value={selected.ward} />
                <MetaRow label="Team code" value={selected.teamCode} />
                <MetaRow label="Type" value={`${selected.teamType} · ${TEAM_TYPE_LABEL[selected.teamType]}`} />
                <MetaRow label="Day(s)" value={selected.days?.join(', ') ?? '—'} />
                <MetaRow label="Pages" value={String(selected.pages)} />
              </tbody>
            </table>
          )}
        </div>
        <div
          style={{
            flex: '1 1 400px',
            minWidth: 300,
            border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)',
            overflow: 'hidden',
            background: '#525659',
          }}
        >
          {objectUrl ? (
            <iframe title="Team DIP preview" src={objectUrl} style={{ width: '100%', height: 420, border: 0, display: 'block' }} />
          ) : (
            <div style={{ height: 420, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontSize: 12.5 }}>
              No team selected
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <tr>
      <td style={{ padding: '4px 0', color: 'var(--color-text-muted)', width: 90 }}>{label}</td>
      <td style={{ padding: '4px 0' }}>{value}</td>
    </tr>
  )
}
