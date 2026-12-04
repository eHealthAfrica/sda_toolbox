import { useEffect, useState } from 'react'
import type { DipAnalysis } from '../../utils/dipStandardize'
import type { DipIssue } from './DipStandardizeOverview'
import DipStandardizePlaceFilter, { placeIsActive } from './DipStandardizePlaceFilter'
import type { PlaceFilter } from './DipStandardizePlaceFilter'
import DipStandardizePreviewTable from './DipStandardizePreviewTable'
import DipStandardizeReviewTable from './DipStandardizeReviewTable'

interface DipStandardizeRecordsProps {
  /** The whole file: the place filters list its states, LGAs, wards and settlements. */
  analysis: DipAnalysis
  /** The part of it inside the chosen place (the whole file when no place is chosen): what the tables show. */
  view: DipAnalysis
  place: PlaceFilter
  onPlaceChange: (place: PlaceFilter) => void
  selectedDay: number | null
  issue: DipIssue | null
  selectedWorkdays: number | null
  onClear: () => void
}

type Tab = 'standardized' | 'review'

// One frame for the two sheets of the download: the standardized records and the records to review. It opens on the
// records to review when there are any, since those are what needs a person. The state, LGA, ward and settlement filters
// sit in this frame; the page holds their choice and narrows the cards, the charts and both tabs with it. The day, issue
// and days-worked picks made above apply to the standardized tab.
export default function DipStandardizeRecords({
  analysis,
  view,
  place,
  onPlaceChange,
  selectedDay,
  issue,
  selectedWorkdays,
  onClear,
}: DipStandardizeRecordsProps) {
  const [tab, setTab] = useState<Tab>(analysis.review.length > 0 ? 'review' : 'standardized')
  const reviewCount = view.review.length

  // Picking a day, an issue or a days-worked bar above filters the standardized records, so show them.
  useEffect(() => {
    if (selectedDay !== null || issue || selectedWorkdays !== null) setTab('standardized')
  }, [selectedDay, issue, selectedWorkdays])

  const tabs: { id: Tab; label: string }[] = [
    { id: 'standardized', label: `Standardized records (${view.total.toLocaleString()})` },
    { id: 'review', label: `Records to review (${reviewCount.toLocaleString()})` },
  ]

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: 16,
        marginBottom: 16,
      }}
    >
      <div role="tablist" style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--color-border)', marginBottom: 12 }}>
        {tabs.map((t) => {
          const active = tab === t.id
          const warn = t.id === 'review' && reviewCount > 0
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.id)}
              style={{
                background: 'transparent',
                border: 'none',
                borderBottom: `2px solid ${active ? (warn ? 'var(--color-warning)' : 'var(--color-primary)') : 'transparent'}`,
                marginBottom: -1,
                padding: '6px 12px',
                fontSize: 13,
                fontWeight: active ? 600 : 400,
                color: active ? 'var(--color-text)' : 'var(--color-text-muted)',
                cursor: 'pointer',
              }}
            >
              {t.label}
            </button>
          )
        })}
      </div>

      <DipStandardizePlaceFilter analysis={analysis} place={place} onChange={onPlaceChange} />

      {tab === 'standardized' ? (
        <DipStandardizePreviewTable analysis={view} selectedDay={selectedDay} issue={issue} selectedWorkdays={selectedWorkdays} onClear={onClear} />
      ) : (
        <DipStandardizeReviewTable analysis={view} inPlace={placeIsActive(place)} />
      )}
    </div>
  )
}
