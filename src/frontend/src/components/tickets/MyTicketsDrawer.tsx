import { useCallback, useEffect, useState } from 'react'
import { ApiError, commentOnTicket, fetchTicket, markTicketSeen } from '../../api/client'
import type { Ticket, TicketDetail } from '../../types/tickets'
import { ago, isOpen, nextStep, ticketId } from '../../utils/tickets'
import { Activity, StatusPill } from './ticketParts'

interface Props {
  // A ticket to open straight away, or null for the list.
  initial: number | null
  tickets: Ticket[]
  onClose: () => void
  // Something changed (a reply was sent, a ticket was read): reload the counts.
  onChanged: () => void
  onReport: () => void
}

/** What the signed-in person sees of their own tickets: the list, then one ticket with its activity and a reply box. */
export default function MyTicketsDrawer({ initial, tickets, onClose, onChanged, onReport }: Props) {
  const [number, setNumber] = useState<number | null>(initial)
  const [detail, setDetail] = useState<TicketDetail | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [reply, setReply] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const load = useCallback(
    async (target: number) => {
      setProblem(null)
      try {
        const loaded = await fetchTicket(target)
        setDetail(loaded)
        if (loaded.unread) {
          await markTicketSeen(target)
          onChanged()
        }
      } catch (caught) {
        setDetail(null)
        setProblem(caught instanceof ApiError && caught.status === 404 ? 'That ticket was not found, or it is not yours.' : 'The ticket could not be loaded.')
      }
    },
    [onChanged],
  )

  useEffect(() => {
    setDetail(null)
    setReply('')
    if (number !== null) void load(number)
  }, [number, load])

  async function send() {
    if (number === null || !reply.trim()) return
    setBusy(true)
    setProblem(null)
    try {
      setDetail(await commentOnTicket(number, reply.trim()))
      setReply('')
      onChanged()
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'Your reply could not be sent.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="tk-drawer-wrap" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="tk-drawer" role="dialog" aria-modal="true" aria-label="My tickets">
        <button type="button" className="tk-close" onClick={onClose} aria-label="Close">×</button>

        {number === null && (
          <>
            <h3>My tickets</h3>
            <p className="tk-hint">Everything you have raised. Only you and the support team can see it.</p>
            <ul className="tk-mine">
              {tickets.map((item) => (
                <li key={item.number}>
                  <button type="button" onClick={() => setNumber(item.number)}>
                    <span className="tk-mine__title">
                      {item.unread && <span className="tk-dot" title="New reply" aria-label="New reply" />}
                      {item.title}
                    </span>
                    <span className="tk-mine__sub">
                      <span className="tk-id">{ticketId(item)}</span>
                      <StatusPill ticket={item} />
                      <span>{ago(item.created_at)}</span>
                    </span>
                  </button>
                </li>
              ))}
              {tickets.length === 0 && <li className="tk-hint">You have not raised any tickets yet.</li>}
            </ul>
            <div className="tk-actions tk-actions--start">
              <button type="button" className="tk-btn tk-btn--primary" onClick={onReport}>Report a problem</button>
            </div>
          </>
        )}

        {number !== null && (
          <>
            <button type="button" className="tk-back" onClick={() => setNumber(null)}>← All my tickets</button>
            {problem && !detail && <div className="tk-error" role="alert">{problem}</div>}
            {!detail && !problem && <p className="tk-hint">Loading…</p>}
            {detail && (
              <>
                <div className="tk-drawer__badges">
                  <span className="tk-id">{ticketId(detail)}</span> <StatusPill ticket={detail} />
                </div>
                <h3>{detail.title}</h3>
                <dl className="tk-kv">
                  <dt>Raised</dt><dd>{ago(detail.created_at)}</dd>
                  <dt>Type</dt><dd>{detail.type_label}</dd>
                  {detail.tool && (<><dt>Tool</dt><dd>{detail.tool}</dd></>)}
                  {detail.job_id && (<><dt>Failed job</dt><dd>{detail.job_id}</dd></>)}
                  <dt>You chose</dt><dd>{detail.reporter_priority.label}</dd>
                  <dt>Owner</dt><dd>{detail.owner ? detail.owner : 'Not picked up yet'}</dd>
                </dl>
                <p className="tk-body">{detail.description || 'No description given.'}</p>
                <div className="tk-next">{nextStep(detail)}</div>

                {isOpen(detail.status) && (
                  <label className="tk-field">
                    <span>{detail.status === 'waiting' ? 'Your reply' : 'Add a comment'}</span>
                    <textarea value={reply} maxLength={2000} onChange={(e) => setReply(e.target.value)} />
                    <span>
                      <button type="button" className="tk-btn tk-btn--primary" onClick={send} disabled={busy || !reply.trim()}>
                        {busy ? 'Sending…' : 'Send'}
                      </button>
                    </span>
                  </label>
                )}
                {problem && <div className="tk-error" role="alert">{problem}</div>}

                <h4>Activity</h4>
                <Activity events={detail.events} />
              </>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
