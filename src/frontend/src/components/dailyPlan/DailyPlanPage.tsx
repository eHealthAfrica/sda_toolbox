import { useEffect, useMemo, useState } from 'react'
import { ApiError, submitDailyPlan } from '../../api/client'
import { useJobTracker } from '../../state/jobTracker'
import type { DailyPlanFormInput, DailyPlanResponse } from '../../types/dailyPlan'
import { dailyPlanName, readDayColumns } from '../../utils/dailyPlan'
import { analyseDailyPlan, parseDailyPlan } from '../../utils/dailyPlanAggregate'
import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'
import DailyPlanForm from './DailyPlanForm'
import DailyPlanCharts from './DailyPlanCharts'
import DailyPlanHeatGrid from './DailyPlanHeatGrid'
import DailyPlanPreviewTable from './DailyPlanPreviewTable'
import DailyPlanResultCard from './DailyPlanResultCard'
import DailyPlanStateFilter from './DailyPlanStateFilter'
import DailyPlanSummaryCards from './DailyPlanSummaryCards'

// Microplan · Expand Daily Plan (POST /microplan, extract_daily_plan). The endpoint answers with the micro plan as a
// CSV with a Day 1, Day 2, ... column added per campaign day. The page keeps the returned blob and offers it as a
// download, shows the backend's data warning when it sends one, and reads the CSV in the browser to total it: cards,
// settlements per day, an LGA-by-day grid and a filterable table of the rows. The totals only count what the backend
// marked; a file that cannot be read back still downloads.
export default function DailyPlanPage() {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<DailyPlanResponse | null>(null)
  const [downloadName, setDownloadName] = useState('micro_plan_daily_plan.csv')
  const [dayColumns, setDayColumns] = useState<number | null>(null)
  const [analysis, setAnalysis] = useState<DailyPlanAnalysis | null>(null)
  const [selectedState, setSelectedState] = useState<string | null>(null)
  const [selectedDay, setSelectedDay] = useState<string | null>(null)
  const [selectedLga, setSelectedLga] = useState<string | null>(null)
  const { startJob, completeJob, failJob } = useJobTracker()

  async function handleSubmit(input: DailyPlanFormInput) {
    setSubmitting(true)
    setError(null)
    setResult(null)
    setAnalysis(null)
    setSelectedState(null)
    setSelectedDay(null)
    setSelectedLga(null)
    const jobId = startJob('microplan-daily-plan', input.dipFile.name)
    try {
      const response = await submitDailyPlan(input)
      setDownloadName(dailyPlanName(input.dipFile.name))
      setDayColumns(await readDayColumns(response.blob))
      setAnalysis(await parseDailyPlan(response.blob))
      setResult(response)
      completeJob(jobId)
    } catch (err) {
      if (err instanceof ApiError) {
        const detailText = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
        setError(`${err.message}${detailText ? ` — ${detailText}` : ''}`)
      } else if (err instanceof Error) {
        setError(err.message)
      } else {
        setError('Something went wrong while expanding the daily plan.')
      }
      setResult(null)
      setAnalysis(null)
      failJob(jobId)
    } finally {
      setSubmitting(false)
    }
  }

  // The whole file's totals are kept; picking a state totals that state's rows again.
  const view = useMemo(
    () => (analysis && selectedState ? analyseDailyPlan(analysis.headers, analysis.rows, selectedState) : analysis),
    [analysis, selectedState],
  )
  // The state list always comes from the whole file; the rest follows `view`.
  const pickState = (state: string | null) => {
    setSelectedState(state)
    setSelectedLga(null)
  }

  const downloadUrl = useMemo(() => (result ? URL.createObjectURL(result.blob) : null), [result])
  useEffect(() => {
    return () => {
      if (downloadUrl) URL.revokeObjectURL(downloadUrl)
    }
  }, [downloadUrl])

  return (
    <div>
      <DailyPlanForm onSubmit={handleSubmit} submitting={submitting} />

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
          Expanding the daily plan — keep this page open.
        </div>
      )}

      {result && downloadUrl && (
        <DailyPlanResultCard
          fileName={downloadName}
          sizeBytes={result.blob.size}
          downloadUrl={downloadUrl}
          dayColumns={dayColumns}
          warning={result.warning}
        />
      )}

      {result && analysis && view && analysis.dayColumns.length > 0 && (
        <>
          <DailyPlanStateFilter analysis={analysis} selectedState={selectedState} onSelectState={pickState} />
          <DailyPlanSummaryCards analysis={view} allStates={analysis.states.length} />
          <DailyPlanCharts analysis={view} selectedDay={selectedDay} onSelectDay={setSelectedDay} />
          <DailyPlanHeatGrid
            analysis={view}
            selectedDay={selectedDay}
            selectedLga={selectedLga}
            onSelectDay={setSelectedDay}
            onSelectLga={setSelectedLga}
          />
          <DailyPlanPreviewTable
            analysis={view}
            selectedDay={selectedDay}
            selectedLga={selectedLga}
            onClear={() => {
              setSelectedDay(null)
              setSelectedLga(null)
            }}
          />
        </>
      )}

      {!result && !submitting && !error && (
        <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)', padding: '24px 0', textAlign: 'center' }}>
          Upload a digitized micro plan to add its Day 1, Day 2, … columns.
        </div>
      )}
    </div>
  )
}
