import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, createTicket } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import type { TicketConfig, TicketDetail } from '../../types/tickets'
import { browserLabel, ticketId } from '../../utils/tickets'
import { NAV_GROUPS } from '../layout/navConfig'
import type { ReportOptions } from './TicketsContext'

interface Props {
  options: ReportOptions
  config: TicketConfig | null
  onClose: () => void
  onRaised: () => void
  onShowMine: (number: number) => void
}

/** The tools, as "Group · Tool", the same names the sidebar uses. */
function toolChoices(): { label: string; view: string }[] {
  return NAV_GROUPS.flatMap((group) => group.items.map((item) => ({ label: `${group.label} · ${item.label}`, view: item.view as string })))
}

const WHOLE_APP = 'Whole Toolbox or not sure'

function clockUtc(): string {
  const now = new Date()
  return `${String(now.getUTCHours()).padStart(2, '0')}:${String(now.getUTCMinutes()).padStart(2, '0')}`
}

/**
 * Report a problem or ask for something. The person's name comes from their account. The form says what is
 * sent along (the page, the failed job, the browser) and, when Slack is set up, shows the post the team will see.
 */
export default function ReportDialog({ options, config, onClose, onRaised, onShowMine }: Props) {
  const { user } = useAuth()
  const choices = useMemo(toolChoices, [])
  const levels = config?.levels ?? []
  const types = config?.types ?? []

  const initialTool = useMemo(() => {
    if (options.tool) return options.tool
    const match = choices.find((choice) => choice.view === options.view)
    return match ? match.label : ''
  }, [choices, options.tool, options.view])

  const [tool, setTool] = useState(initialTool)
  const [type, setType] = useState<number | ''>(options.type ?? (options.job ? 0 : ''))
  const [title, setTitle] = useState(options.title ?? '')
  const [description, setDescription] = useState(options.description ?? '')
  const [rank, setRank] = useState(options.rank ?? (options.job ? 1 : 2))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<TicketDetail | null>(null)
  const [openedAt] = useState(clockUtc)

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const page = options.page ?? ''
  const level = levels[Math.min(rank, Math.max(levels.length - 1, 0))]

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!title.trim()) return setError('Add a one-line summary so the team knows what this is about.')
    if (type === '') return setError('Choose what kind of ticket this is.')
    setBusy(true)
    setError(null)
    try {
      const ticket = await createTicket({
        title: title.trim(),
        description: description.trim(),
        type,
        tool: tool.trim(),
        page,
        job_id: options.job ?? null,
        rank,
        client: browserLabel(),
      })
      setDone(ticket)
      onRaised()
    } catch (caught) {
      setError(caught instanceof ApiError || caught instanceof Error ? caught.message : 'The ticket could not be raised. Try again.')
    } finally {
      setBusy(false)
    }
  }

  if (!config) {
    return (
      <div className="tk-backdrop" role="presentation">
        <div className="tk-dialog tk-dialog--small" role="dialog" aria-modal="true" aria-label="Report a problem">
          <h2>Report a problem</h2>
          <p className="tk-lead">Tickets are not available on this backend yet. Ask an administrator to update it.</p>
          <div className="tk-actions">
            <button type="button" className="tk-btn" onClick={onClose}>Close</button>
          </div>
        </div>
      </div>
    )
  }

  if (done) {
    return (
      <div className="tk-backdrop" role="presentation">
        <div className="tk-dialog tk-dialog--small" role="dialog" aria-modal="true" aria-label="Ticket raised">
          <h2>{ticketId(done)} is raised</h2>
          <p className="tk-lead">
            {config.slack
              ? `The support team has been told in Slack. They aim to reply within ${done.priority.respond} hour${done.priority.respond === 1 ? '' : 's'}.`
              : 'The support team will see it in their queue. Slack is not set up yet, so nothing was posted there.'}{' '}
            You can follow it, and reply, under My tickets.
          </p>
          <div className="tk-actions tk-actions--end">
            <button type="button" className="tk-btn" onClick={onClose}>Close</button>
            <button type="button" className="tk-btn tk-btn--primary" onClick={() => onShowMine(done.number)}>View ticket</button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="tk-backdrop" role="presentation">
      <div className={`tk-dialog${config.slack ? ' tk-dialog--wide' : ''}`} role="dialog" aria-modal="true" aria-labelledby="tk-report-title">
        <form className="tk-form" onSubmit={submit} noValidate>
          <button type="button" className="tk-close" onClick={onClose} aria-label="Close">×</button>
          <h2 id="tk-report-title">Report a problem</h2>
          <p className="tk-lead">
            Tell the team what went wrong or what you need.
            {config.slack ? ' It goes straight to the support channel in Slack.' : ' They will see it in their queue.'}
          </p>
          <p className="tk-hint">Raised as {user?.name ?? 'you'}, so replies reach you here under My tickets.</p>

          <div className="tk-row2">
            <label className="tk-field">
              <span>Where did it happen?</span>
              <select value={tool} onChange={(e) => setTool(e.target.value)}>
                <option value="">Choose a tool or page</option>
                <option value={WHOLE_APP}>{WHOLE_APP}</option>
                {tool && ![WHOLE_APP, ...choices.map((c) => c.label)].includes(tool) && <option value={tool}>{tool}</option>}
                {choices.map((choice) => (
                  <option key={choice.view} value={choice.label}>{choice.label}</option>
                ))}
              </select>
            </label>
            <label className="tk-field">
              <span>What kind of ticket?</span>
              <select value={type} onChange={(e) => setType(e.target.value === '' ? '' : Number(e.target.value))}>
                <option value="">Choose a type</option>
                {types.map((label, index) => (
                  <option key={label} value={index}>{label}</option>
                ))}
              </select>
            </label>
          </div>

          <label className="tk-field">
            <span>Short summary</span>
            <input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder="One line, e.g. Gridded H2H times out for Kebbi day 4" />
          </label>
          <label className="tk-field">
            <span>
              What happened? <em>What you expected, and what you saw instead</em>
            </span>
            <textarea value={description} maxLength={4000} onChange={(e) => setDescription(e.target.value)} placeholder="Steps, file name, LGA or ward affected…" />
          </label>

          <fieldset className="tk-field tk-levels">
            <legend>How much does this affect your work?</legend>
            {levels.map((item, index) => (
              <label key={item.label} className={`tk-level${rank === index ? ' tk-level--on' : ''}`}>
                <input type="radio" name="tk-rank" checked={rank === index} onChange={() => setRank(index)} />
                <span>
                  <b>{item.label}</b>
                  <small>{item.hint}</small>
                </span>
                <span className="tk-level__target">reply {item.respond}h</span>
              </label>
            ))}
          </fieldset>

          <div className="tk-sent">
            <span>Sent with it:</span>
            <span className="tk-chip">Page: {page || 'Home'}</span>
            {options.job && <span className="tk-chip tk-chip--info">Job {options.job}</span>}
            <span className="tk-chip">{browserLabel()}</span>
            <span className="tk-chip">Time {openedAt} UTC</span>
          </div>

          {error && <div className="tk-error" role="alert">{error}</div>}
          <div className="tk-actions">
            <span className="tk-hint">Up to {config.max_per_hour} tickets an hour per person. Uploaded file contents are never attached.</span>
            <span className="tk-actions__buttons">
              <button type="button" className="tk-btn" onClick={onClose}>Cancel</button>
              <button type="submit" className="tk-btn tk-btn--primary" disabled={busy}>
                {busy ? 'Raising…' : 'Raise ticket'}
              </button>
            </span>
          </div>
        </form>

        {config.slack && (
          <aside className="tk-side" aria-label="What the team sees in Slack">
            <h3>What the team sees in Slack</h3>
            <p className="tk-hint">Updates as you type</p>
            <div className="tk-slack">
              <div className="tk-slack__avatar" aria-hidden="true">TT</div>
              <div className="tk-slack__main">
                <div className="tk-slack__head">
                  <b>Toolbox Tickets</b> <span className="tk-slack__app">APP</span> <time>{openedAt}</time>
                </div>
                <div>
                  {rank === 0 && <span className="tk-slack__here">@here </span>}
                  New ticket raised by <b>{user?.name ?? 'you'}</b>
                </div>
                <div className={`tk-slack__card tk-slack__card--r${Math.min(rank, 3)}`}>
                  <div className="tk-slack__title">TK-… · {title.trim() || '(no summary yet)'}</div>
                  <div className="tk-slack__fields">
                    <div><small>Priority</small>{level?.label ?? ''}</div>
                    <div><small>Type</small>{type === '' ? '—' : types[type]}</div>
                    <div><small>Tool</small>{tool || '—'}</div>
                    <div><small>{options.job ? 'Failed job' : 'Page'}</small>{options.job ?? (page || '—')}</div>
                  </div>
                  {description.trim() && <div className="tk-slack__desc">{description.trim().length > 150 ? `${description.trim().slice(0, 147)}…` : description.trim()}</div>}
                </div>
                <span className="tk-slack__button">Open in Toolbox</span>
              </div>
            </div>
            <p className="tk-hint">{rank === 0 ? 'The top priority adds @here.' : 'Only the top priority adds @here.'} An administrator can change the priority after looking at it.</p>
          </aside>
        )}
      </div>
    </div>
  )
}
