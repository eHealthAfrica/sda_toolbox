import type { Ticket, TicketDue, TicketStatus } from '../types/tickets'

/** "5m ago", "3h ago", "2d ago". */
export function ago(iso: string, now: number = Date.now()): string {
  const time = new Date(iso).getTime()
  if (Number.isNaN(time)) return ''
  const minutes = Math.max(0, Math.floor((now - time) / 60000))
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes}m ago`
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`
  return `${Math.floor(minutes / 1440)}d ago`
}

/** A length of time in minutes as "45m", "3h 10m" or "2d 4h". */
export function span(minutes: number): string {
  const total = Math.max(0, Math.round(minutes))
  if (total < 60) return `${total}m`
  if (total < 1440) {
    const rest = total % 60
    return `${Math.floor(total / 60)}h${rest ? ` ${rest}m` : ''}`
  }
  const hours = Math.floor((total % 1440) / 60)
  return `${Math.floor(total / 1440)}d${hours ? ` ${hours}h` : ''}`
}

export type DueTone = 'crit' | 'warn' | 'ok' | 'done'

/** The next deadline in words, and how loudly to show it. */
export function dueLabel(due: TicketDue | null): { text: string; tone: DueTone } {
  if (!due) return { text: 'Done', tone: 'done' }
  if (due.remaining_minutes < 0) return { text: `${due.kind} overdue ${span(-due.remaining_minutes)}`, tone: 'crit' }
  return { text: `${due.kind} in ${span(due.remaining_minutes)}`, tone: due.remaining_minutes < 120 ? 'warn' : 'ok' }
}

export function ticketId(ticket: Pick<Ticket, 'number'> | number): string {
  return `TK-${typeof ticket === 'number' ? ticket : ticket.number}`
}

export function isOpen(status: TicketStatus): boolean {
  return status !== 'resolved'
}

/** "Chrome 130" or similar, so the team knows which browser a problem happened in. Never anything identifying. */
export function browserLabel(): string {
  const match = navigator.userAgent.match(/(Edg|Chrome|Firefox|Safari)\/(\d+)/)
  if (!match) return 'Browser'
  const name = match[1] === 'Edg' ? 'Edge' : match[1]
  return `${name} ${match[2]}`
}

/** What the reporter is told about where the ticket stands. */
export function nextStep(ticket: Ticket): string {
  switch (ticket.status) {
    case 'new':
      return `The support team has been told. They aim to reply within ${ticket.priority.respond} hour${ticket.priority.respond === 1 ? '' : 's'}.`
    case 'triaged':
      return 'The team has looked at it and will pick it up. You will see the status change here.'
    case 'progress':
      return ticket.owner ? `${ticket.owner} is working on it.` : 'The team is working on it.'
    case 'waiting':
      return 'The team needs something from you. Reply below and it goes back in their queue.'
    default:
      return 'This ticket is closed. If the problem comes back, raise a new ticket and mention this one.'
  }
}
