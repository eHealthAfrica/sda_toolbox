import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, submitContactAnalysis } from '../../api/client'
import { useJobTracker } from '../../state/jobTracker'
import { parseContactAnalysisCsv } from '../../api/parseResult'
import type { ContactAnalysisFormInput, ContactRecord, ParsedContactAnalysisResult } from '../../types/contactAnalysis'
import { detectColumns } from '../../utils/columns'
import type { DetectedColumns } from '../../utils/columns'
import {
  cellText,
  computeAverageContactProportion,
  computeContactByGroup,
  computeContactCounts,
  computeCoverageByGroup,
  computeCoverageCounts,
  countUniqueColumn,
  countUniqueKeys,
  detectRoundColumns,
  lgaKey,
  wardKey,
} from '../../utils/contactAggregate'
import type {
  ContactCountEntry,
  CoverageCountEntry,
  GroupContactEntry,
  GroupCoverageEntry,
} from '../../utils/contactAggregate'
import ContactAnalysisForm from './ContactAnalysisForm'
import ContactSummaryCards from './ContactSummaryCards'
import ContactCountCards from './ContactCountCards'
import ContactCoverageCards from './ContactCoverageCards'
import ContactByGroupChart from './ContactByGroupChart'
import CoverageByGroupChart from './CoverageByGroupChart'
import ContactMap from './ContactMap'
import ContactSettlementListTable from './ContactSettlementListTable'
import type { ContactListFilterReport } from './ContactSettlementListTable'
import TabbedPanel from '../common/TabbedPanel'

// The shared state -> LGA -> ward drill-down the charts and map participate
// in — same convention as REACH's ReachAnalysisPage.tsx. The settlement
// table (inside the same TabbedPanel as the map) is deliberately NOT scoped
// by this — it owns its own independent State/LGA/Ward/Contacts filter row
// instead, so it can be narrowed directly without clicking through the
// drill-down charts first.
type DrillLevel = 'state' | 'lga' | 'ward'

// Whole-result figures: they don't change with the selection (the summary cards show them as the "of N in the
// result" note once the selection narrows them).
interface ContactAnalysis {
  columns: DetectedColumns
  totalSettlements: number
  totalStates: number
  totalLgas: number
  totalWards: number
  // Which columns in this particular response are previous-campaign round
  // columns, recovered from the response itself (see
  // utils/contactAggregate.ts::detectRoundColumns) rather than assumed —
  // the count IS "how many rounds were used," per the input workbook's own
  // sheet count.
  roundColumns: string[]
  totalRounds: number
  records: ContactRecord[]
}

// Everything that DOES change with the selection (the chart drill-down plus the
// settlement list's filters) — the two by-group charts, the map and the cards
// read from this instead of `analysis` directly.
interface ContactScopedView {
  // The settlements in the drill-down scope that also pass the list's filters.
  records: ContactRecord[]
  // How many settlements are in the drill-down scope before the list's filters narrow them.
  scopeCount: number
  groupColumn: string | null
  contactByGroup: GroupContactEntry[]
  coverageByGroup: GroupCoverageEntry[]
}

// What the Contact and Coverage cards show: the drill-down scope, narrowed further by whatever the settlement
// list's own filters are set to.
interface ContactCardView {
  contactCounts: ContactCountEntry[]
  coverageCounts: CoverageCountEntry[]
  averageContactProportion: number | null
  // The figures on the summary cards, for the same selection.
  settlementCount: number
  stateCount: number
  lgaCount: number
  wardCount: number
  // Previous-campaign rounds with a recorded result for at least one settlement in the selection.
  roundCount: number
}

export default function ContactAnalysisPage() {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ParsedContactAnalysisResult | null>(null)
  // The raw CSV response, kept alongside the parsed records purely so the
  // download button can hand back exactly what /contact_analysis produced —
  // same resultBlob convention as ReachAnalysisPage.
  const [resultBlob, setResultBlob] = useState<Blob | null>(null)
  const [drillState, setDrillState] = useState<string | null>(null)
  const [drillLga, setDrillLga] = useState<string | null>(null)
  // The settlement list's own State/LGA/Ward/Contacts filters, reported up by the list (null = none active). The
  // Contact and Coverage cards follow them as well as the charts' drill-down.
  const [listFilter, setListFilter] = useState<ContactListFilterReport | null>(null)
  const handleListFilter = useCallback((report: ContactListFilterReport | null) => setListFilter(report), [])
  // Which of the map/list views is showing inside the shared TabbedPanel
  // frame below — same convention as H2H/REACH's settlementView, including
  // defaulting to the table (the map is still one click away via the tab).
  const [settlementView, setSettlementView] = useState<'map' | 'list'>('list')
  const { startJob, completeJob, failJob } = useJobTracker()

  async function handleSubmit(input: ContactAnalysisFormInput) {
    setSubmitting(true)
    setError(null)
    setDrillState(null)
    setDrillLga(null)
    setListFilter(null)
    const jobId = startJob('contact-analysis', input.baseFile?.name ?? 'Contact analysis run')
    try {
      const csvBlob = await submitContactAnalysis(input)
      const parsed = await parseContactAnalysisCsv(csvBlob, `${input.baseFile?.name.split('.')[0] ?? 'contact'}_analysis.csv`)
      setResult(parsed)
      setResultBlob(csvBlob)
      completeJob(jobId)
    } catch (err) {
      if (err instanceof ApiError) {
        const detailText = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
        setError(`${err.message}${detailText ? ` — ${detailText}` : ''}`)
      } else if (err instanceof Error) {
        setError(err.message)
      } else {
        setError('Something went wrong while running the contact analysis.')
      }
      setResult(null)
      setResultBlob(null)
      failJob(jobId)
    } finally {
      setSubmitting(false)
    }
  }

  // POST /contact_analysis's response is the raw CSV itself (see
  // api/client.ts::submitContactAnalysis) — same download convention as
  // REACH's handleDownloadCsv.
  function handleDownloadCsv() {
    if (!resultBlob) return
    const baseName = (result?.sourceFilename ?? 'contact_analysis').replace(/\.[^./]+$/, '')
    const url = URL.createObjectURL(resultBlob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${baseName}.csv`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  }

  const analysis = useMemo<ContactAnalysis | null>(() => {
    if (!result) return null

    const columns = detectColumns(result.columns)
    const records = result.records
    const roundColumns = detectRoundColumns(records, result.columns, [
      columns.state,
      columns.lga,
      columns.ward,
      columns.settlement,
      columns.latitude,
      columns.longitude,
      columns.population,
      columns.accessibility,
    ])

    return {
      columns,
      totalSettlements: records.length,
      totalStates: countUniqueColumn(records, columns.state),
      totalLgas: countUniqueKeys(records, (r) => lgaKey(r, columns.state, columns.lga)),
      totalWards: countUniqueKeys(records, (r) => wardKey(r, columns.state, columns.lga, columns.ward)),
      roundColumns,
      totalRounds: roundColumns.length,
      records,
    }
  }, [result])

  // If a fresh run's data no longer has the previously-selected state (a
  // second, different upload in the same session), fall back to the top
  // level rather than showing an empty scope with a stale breadcrumb — same
  // "clamp on new data" idea as REACH's ReachAnalysisPage.
  useEffect(() => {
    if (!analysis || !drillState) return
    const stillPresent = analysis.records.some((r) => cellText(r, analysis.columns.state) === drillState)
    if (!stillPresent) {
      setDrillState(null)
      setDrillLga(null)
    }
  }, [analysis, drillState])

  // The state and LGA the page is scoped to: the chart drill-down, or failing that whatever the settlement list's
  // State/LGA filters are set to. Picking a state in the list therefore steps the charts down to its LGAs, just as
  // clicking its bar would.
  const effState = drillState ?? listFilter?.state ?? null
  const effLga = drillLga ?? listFilter?.lga ?? null
  const drillLevel: DrillLevel = effLga ? 'ward' : effState ? 'lga' : 'state'

  // The charts, the map and the cards all show the settlements in the drill-down scope that ALSO pass the list's
  // filters (State, LGA, Ward, Contacts). The list's records are the very same objects as `analysis.records`, so a
  // Set of them is a cheap way to intersect.
  const scoped = useMemo<ContactScopedView | null>(() => {
    if (!analysis) return null
    const { columns, records } = analysis

    let inDrill = records
    if (drillState) inDrill = inDrill.filter((r) => cellText(r, columns.state) === drillState)
    if (drillLga) inDrill = inDrill.filter((r) => cellText(r, columns.lga) === drillLga)

    let scopedRecords = inDrill
    if (listFilter) {
      const passing = new Set(listFilter.records)
      scopedRecords = inDrill.filter((r) => passing.has(r))
    }

    const groupColumn = drillLevel === 'state' ? columns.state : drillLevel === 'lga' ? columns.lga : columns.ward

    return {
      records: scopedRecords,
      scopeCount: inDrill.length,
      groupColumn,
      contactByGroup: computeContactByGroup(scopedRecords, groupColumn),
      coverageByGroup: computeCoverageByGroup(scopedRecords, groupColumn),
    }
  }, [analysis, drillState, drillLga, drillLevel, listFilter])

  // The cards (summary, Contact and Coverage) count that same selection.
  const cardView = useMemo<ContactCardView | null>(() => {
    if (!scoped || !analysis) return null
    const { columns } = analysis
    const records = scoped.records
    return {
      contactCounts: computeContactCounts(records),
      coverageCounts: computeCoverageCounts(records),
      averageContactProportion: computeAverageContactProportion(records),
      settlementCount: records.length,
      stateCount: countUniqueColumn(records, columns.state),
      lgaCount: countUniqueKeys(records, (r) => lgaKey(r, columns.state, columns.lga)),
      wardCount: countUniqueKeys(records, (r) => wardKey(r, columns.state, columns.lga, columns.ward)),
      roundCount: analysis.roundColumns.filter((col) => records.some((r) => cellText(r, col) !== null)).length,
    }
  }, [analysis, scoped])

  const groupNoun = drillLevel === 'state' ? 'state' : drillLevel === 'lga' ? 'LGA' : 'ward'
  const groupNounPlural = drillLevel === 'state' ? 'states' : drillLevel === 'lga' ? 'LGAs' : 'wards'
  const scopeSuffix = effLga
    ? ` in ${effState ? `${effState} → ` : ''}${effLga}`
    : effState
      ? ` in ${effState}`
      : ''
  // The list's Ward and Contacts filters don't move the charts down a level, so the chart titles name them.
  const listExtraLabels = [
    listFilter?.ward ? `Ward: ${listFilter.ward}` : null,
    listFilter && listFilter.contact !== null ? `Contacts: ${listFilter.contact} of ${analysis?.totalRounds ?? ''}` : null,
  ].filter((label): label is string => label !== null)
  const filterSuffix = listExtraLabels.length > 0 ? ` (${listExtraLabels.join(' · ')})` : ''

  const noMatchMessage = "No settlements match the settlement list's filters here."

  function handleDrillSelect(group: string) {
    if (drillLevel === 'state') setDrillState(group)
    else if (drillLevel === 'lga') {
      // A state picked in the list is pinned into the drill-down first, so the breadcrumb stays consistent.
      setDrillState(effState)
      setDrillLga(group)
    }
    // Ward is the deepest level this page drills to — its charts never get
    // an onSelect handler in the first place (see the JSX below).
  }

  return (
    <div>
      <ContactAnalysisForm onSubmit={handleSubmit} submitting={submitting} />

      {error && (
        <div
          style={{
            background: '#fdecea',
            border: '1px solid var(--color-critical)',
            color: '#7a2020',
            borderRadius: 'var(--radius-md)',
            padding: '10px 14px',
            fontSize: 13,
            marginBottom: 20,
          }}
        >
          {error}
        </div>
      )}

      {submitting && (
        <div style={{ color: 'var(--color-text-muted)', fontSize: 13, marginBottom: 20 }}>
          Running contact analysis — triangulating against every previous campaign round can take a while for large
          uploads…
        </div>
      )}

      {analysis && scoped && cardView && (
        <>
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: 10,
              marginBottom: 16,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
              <button
                type="button"
                onClick={() => {
                  setDrillState(null)
                  setDrillLga(null)
                }}
                style={{
                  background: 'none',
                  border: 'none',
                  padding: 0,
                  cursor: drillState || drillLga ? 'pointer' : 'default',
                  color: drillState || drillLga ? 'var(--color-primary)' : 'var(--color-text)',
                  fontWeight: drillState || drillLga ? 400 : 600,
                  textDecoration: drillState || drillLga ? 'underline' : 'none',
                }}
              >
                All states
              </button>
              {effState && (
                <>
                  <span style={{ color: 'var(--color-text-muted)' }}>→</span>
                  <button
                    type="button"
                    onClick={() => setDrillLga(null)}
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: 0,
                      cursor: drillLga ? 'pointer' : 'default',
                      color: drillLga ? 'var(--color-primary)' : 'var(--color-text)',
                      fontWeight: drillLga ? 400 : 600,
                      textDecoration: drillLga ? 'underline' : 'none',
                    }}
                  >
                    {effState}
                  </button>
                  {!drillState && <span style={{ color: 'var(--color-text-muted)', fontSize: 11 }}>(from the list)</span>}
                </>
              )}
              {effLga && (
                <>
                  <span style={{ color: 'var(--color-text-muted)' }}>→</span>
                  <span style={{ fontWeight: 600 }}>{effLga}</span>
                  {!drillLga && <span style={{ color: 'var(--color-text-muted)', fontSize: 11 }}>(from the list)</span>}
                </>
              )}
            </div>

            {resultBlob && (
              <button
                type="button"
                onClick={handleDownloadCsv}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  background: 'var(--color-surface)',
                  color: 'var(--color-primary)',
                  border: '1px solid var(--color-primary)',
                  borderRadius: 'var(--radius-md)',
                  padding: '8px 14px',
                  fontSize: 12.5,
                  fontWeight: 600,
                  cursor: 'pointer',
                }}
              >
                ⬇ Download results CSV
              </button>
            )}
          </div>

          {listFilter && (
            <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
              The charts, map and cards below follow the settlement list's filters (
              <strong style={{ color: 'var(--color-text)' }}>{listFilter.labels.join(' · ')}</strong>
              ): {cardView.settlementCount.toLocaleString()} of {scoped.scopeCount.toLocaleString()} settlements. Clear
              the filters in the list to see the whole scope again.
            </div>
          )}
          <ContactSummaryCards
            totalSettlements={cardView.settlementCount}
            totalStates={cardView.stateCount}
            totalLgas={cardView.lgaCount}
            totalWards={cardView.wardCount}
            totalRounds={cardView.roundCount}
            whole={{
              settlements: analysis.totalSettlements,
              states: analysis.totalStates,
              lgas: analysis.totalLgas,
              wards: analysis.totalWards,
              rounds: analysis.totalRounds,
            }}
          />
          <ContactCountCards
            counts={cardView.contactCounts}
            maxContact={analysis.totalRounds}
            averageContactProportion={cardView.averageContactProportion}
          />
          <ContactCoverageCards counts={cardView.coverageCounts} />

          {/* The two by-group charts sit side by side (stacking on narrow widths).
              Both are sized for the longer of the two lists so their plots end
              at the same height, and the grid stretches the cards to match. */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 440px), 1fr))',
              gap: 16,
              alignItems: 'stretch',
              marginBottom: 24,
            }}
          >
            <ContactByGroupChart
              data={scoped.contactByGroup}
              title={`Average contact by ${groupNoun}${scopeSuffix}${filterSuffix}`}
              groupLabel={groupNounPlural}
              emptyMessage={listFilter ? noMatchMessage : `No ${groupNoun} column detected in the result.`}
              maxContact={analysis.totalRounds}
              onSelect={drillLevel !== 'ward' ? handleDrillSelect : undefined}
              rowCount={Math.max(scoped.contactByGroup.length, scoped.coverageByGroup.length)}
            />
            <CoverageByGroupChart
              data={scoped.coverageByGroup}
              title={`Coverage by ${groupNoun}${scopeSuffix}${filterSuffix}`}
              groupLabel={groupNounPlural}
              emptyMessage={listFilter ? noMatchMessage : `No ${groupNoun} column detected in the result.`}
              onSelect={drillLevel !== 'ward' ? handleDrillSelect : undefined}
              rowCount={Math.max(scoped.contactByGroup.length, scoped.coverageByGroup.length)}
            />
          </div>

          <TabbedPanel
            activeKey={settlementView}
            onChange={(key) => setSettlementView(key as 'map' | 'list')}
            tabs={[
              {
                key: 'map',
                label: 'Map',
                content: (
                  <ContactMap records={scoped.records} columns={analysis.columns} maxContact={analysis.totalRounds} bare />
                ),
              },
              {
                key: 'list',
                label: 'List',
                content: (
                  <ContactSettlementListTable
                    records={analysis.records}
                    columns={analysis.columns}
                    maxContact={analysis.totalRounds}
                    bare
                    onFilteredChange={handleListFilter}
                  />
                ),
              },
            ]}
          />
        </>
      )}

      {!result && !submitting && !error && (
        <div style={{ color: 'var(--color-text-muted)', fontSize: 13 }}>
          Upload a baseline settlement list and a previous campaigns workbook above and run the analysis to see
          results here.
        </div>
      )}
    </div>
  )
}
