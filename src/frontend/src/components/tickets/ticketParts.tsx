import type { Ticket, TicketEvent, TicketStatus } from '../../types/tickets'
import { ago, dueLabel } from '../../utils/tickets'

const STATUS_STYLE: Record<TicketStatus, { background: string; color: string }> = {
  new: { background: '#eaf1fb', color: '#1c5cab' },
  triaged: { background: '#eeede9', color: 'var(--color-text-secondary)' },
  progress: { background: '#fdf1d6', color: '#8a5a00' },
  waiting: { background: '#eee9fb', color: '#4a3aa7' },
  resolved: { background: '#e9f8e9', color: '#0a7a0a' },
}

export function StatusPill({ ticket }: { ticket: Pick<Ticket, 'status' | 'status_label'> }) {
  const style = STATUS_STYLE[ticket.status] ?? STATUS_STYLE.triaged
  return (
    <span className="tk-pill" style={style}>
      {ticket.status_label}
    </span>
  )
}

/** The priority as the scheme in use words it, coloured by rank (0 = most urgent) whatever the scheme is. */
export function PriorityPill({ label, rank }: { label: string; rank: number }) {
  return <span className={`tk-pri tk-pri--r${Math.min(Math.max(rank, 0), 3)}`}>{label}</span>
}

export function DueText({ ticket }: { ticket: Pick<Ticket, 'due'> }) {
  const { text, tone } = dueLabel(ticket.due)
  return <span className={`tk-due tk-due--${tone}`}>{text}</span>
}

/** The activity under a ticket: what happened, newest last. Comments read as speech, the rest as one line. */
export function Activity({ events }: { events: TicketEvent[] }) {
  return (
    <ul className="tk-activity">
      {events.map((event, index) => {
        const speech = event.kind === 'comment' || event.kind === 'note'
        return (
          <li key={`${event.at}-${index}`} className={`tk-activity__item${event.kind === 'note' ? ' tk-activity__item--note' : ''}`}>
            {speech ? (
              <>
                <div className="tk-activity__who">
                  {event.who}
                  {event.kind === 'note' && <span className="tk-activity__tag">Internal note</span>}
                </div>
                <div className="tk-activity__body">{event.text}</div>
              </>
            ) : (
              <div className="tk-activity__line">{event.text}</div>
            )}
            <small>{ago(event.at)}</small>
          </li>
        )
      })}
    </ul>
  )
}
