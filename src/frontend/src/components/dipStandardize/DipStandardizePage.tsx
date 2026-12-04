import { useEffect, useMemo, useState } from 'react'
import { ApiError, submitStandardizeDip } from '../../api/client'
import { useJobTracker } from '../../state/jobTracker'
import type { StandardizeDipFormInput, StandardizeDipResponse } from '../../types/dipStandardize'
import { analyseStandardizedDip, parseStandardizedDip, standardizedName } from '../../utils/dipStandardize'
import type { DipAnalysis } from '../../utils/dipStandardize'
import DipStandardizeForm from './DipStandardizeForm'
import DipStandardizeOverview from './DipStandardizeOverview'
import { EMPTY_PLACE, placeIsActive, rowInPlace } from './DipStandardizePlaceFilter'
import type { PlaceFilter } from './DipStandardizePlaceFilter'
import type { DipIssue } from './DipStandardizeOverview'
import DipStandardizeRecords from './DipStandardizeRecords'
import DipStandardizeResultCard from './DipStandardizeResultCard'

// Microplan · Standardize DIP (POST /microplan/standardize). The endpoint answers with an Excel workbook: a "Standardized"
// sheet (the DIP with its activity day column as "Day 1, 3" and its team codes as three digits) and a "QC Review" sheet
// (the rows that broke a rule, as uploaded, with what to check). The page keeps the returned blob and offers it as a
// download, shows the backend's data warning when it sends one, and reads the workbook in the browser to total it: cards
// for settlements, states, LGAs, wards and teams, a second row of quality cards (records to review, states ready, no day,
// no team), settlements and teams per campaign day, and one framed table with a tab for the standardized records and a
// tab for the records to review. The state, LGA, ward and settlement filters in that frame narrow all of it: the cards, the
// charts and both tabs. Picking a day, an issue card or a days-worked bar narrows the standardized records. The totals only count what the backend wrote; a file that cannot be read back still
// downloads.
export default function DipStandardizePage() {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<StandardizeDipResponse | null>(null)
  const [downloadName, setDownloadName] = useState('dip_standardized.xlsx')
  const [analysis, setAnalysis] = useState<DipAnalysis | null>(null)
  const [selectedDay, setSelectedDay] = useState<number | null>(null)
  const [issue, setIssue] = useState<DipIssue | null>(null)
  const [selectedWorkdays, setSelectedWorkdays] = useState<number | null>(null)
  const [place, setPlace] = useState<PlaceFilter>(EMPTY_PLACE)
  const { startJob, completeJob, failJob } = useJobTracker()

  async function handleSubmit(input: StandardizeDipFormInput) {
    setSubmitting(true)
    setError(null)
    setResult(null)
    setAnalysis(null)
    setSelectedDay(null)
    setIssue(null)
    setSelectedWorkdays(null)
    setPlace(EMPTY_PLACE)
    const jobId = startJob('microplan-standardize', input.dipFile.name)
    try {
      const response = await submitStandardizeDip(input)
      setDownloadName(standardizedName(input.dipFile.name))
      setAnalysis(await parseStandardizedDip(response.blob, input.dayCol, input.teamCol))
      setResult(response)
      completeJob(jobId)
    } catch (err) {
      if (err instanceof ApiError) {
        const detailText = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
        setError(`${err.message}${detailText ? ` — ${detailText}` : ''}`)
      } else if (err instanceof Error) {
        setError(err.message)
      } else {
        setError('Something went wrong while standardizing the DIP.')
      }
      setResult(null)
      setAnalysis(null)
      failJob(jobId)
    } finally {
      setSubmitting(false)
    }
  }

  // What the page shows: the whole file, or the part of it inside the place chosen in the filters of the records frame.
  // The campaign days stay the file's own days, so a place that skips a day shows it as a zero, not as a missing bar.
  const view = useMemo<DipAnalysis | null>(() => {
    if (!analysis || !placeIsActive(place)) return analysis
    return analyseStandardizedDip(
      analysis.headers,
      analysis.rows.filter((row) => rowInPlace(row, analysis, place)),
      analysis.dayColumn ?? undefined,
      analysis.teamColumn ?? undefined,
      { headers: analysis.reviewHeaders, rows: analysis.review.filter((row) => rowInPlace(row, analysis, place)) },
      analysis.days,
    )
  }, [analysis, place])

  const downloadUrl = useMemo(() => (result ? URL.createObjectURL(result.blob) : null), [result])
  useEffect(() => {
    return () => {
      if (downloadUrl) URL.revokeObjectURL(downloadUrl)
    }
  }, [downloadUrl])

  return (
    <div>
      <DipStandardizeForm onSubmit={handleSubmit} submitting={submitting} />

      {error && (
        <div
          role="alert"
          style={{
            background: '#fbe6e6',
            border: '1px solid #f0b8b8',
            borderRadius: 'var(--radius-md)',
            padding: '10px 14px',
            fontSize: 12.5,
            color: 'var(--color-critical)',
            marginBottom: 16,
          }}
        >
          {error}
        </div>
      )}

      {submitting && (
        <div role="status" style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '12px 0' }}>
          Standardizing the DIP — keep this page open.
        </div>
      )}

      {result && downloadUrl && (
        <DipStandardizeResultCard
          fileName={downloadName}
          sizeBytes={result.blob.size}
          downloadUrl={downloadUrl}
          warning={result.warning}
          reviewRows={analysis ? analysis.review.length : null}
        />
      )}

      {result && analysis && view && (
        <>
          {analysis.rows.length > 0 && (
            <DipStandardizeOverview
              analysis={view}
              selectedDay={selectedDay}
              issue={issue}
              selectedWorkdays={selectedWorkdays}
              onSelectDay={setSelectedDay}
              onSelectIssue={setIssue}
              onSelectWorkdays={setSelectedWorkdays}
            />
          )}
          <DipStandardizeRecords
            analysis={analysis}
            view={view}
            place={place}
            onPlaceChange={setPlace}
            selectedDay={selectedDay}
            issue={issue}
            selectedWorkdays={selectedWorkdays}
            onClear={() => {
              setSelectedDay(null)
              setIssue(null)
              setSelectedWorkdays(null)
            }}
          />
        </>
      )}

      {!result && !submitting && !error && (
        <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '24px 0', textAlign: 'center' }}>
          Upload a digitized micro plan to standardize its activity days and team codes.
        </div>
      )}
    </div>
  )
}
