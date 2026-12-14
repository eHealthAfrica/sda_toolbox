// Mirrors toolbox/tickets (the /tickets routes).
export type TicketStatus = 'new' | 'triaged' | 'progress' | 'waiting' | 'resolved'

export interface PriorityLevel {
  label: string
  // One line telling the reporter when to pick this level.
  hint: string
  // Targets in hours: a first reply, and a fix.
  respond: number
  resolve: number
}

export interface TicketConfig {
  scheme: string
  scheme_name: string
  // Index = rank: 0 is the most urgent.
  levels: PriorityLevel[]
  types: string[]
  statuses: { key: TicketStatus; label: string }[]
  max_per_hour: number
  // False when no Slack webhook is set up: tickets are then saved here only.
  slack: boolean
  // True when tickets can be copied to Asana (a token and a parent task are set on the server).
  asana: boolean
}

export interface TicketDue {
  kind: 'Reply' | 'Fix'
  due_at: string
  // Negative once overdue.
  remaining_minutes: number
}

export interface Ticket {
  number: number
  title: string
  description: string
  type: number
  type_label: string
  tool: string
  page: string
  job_id: string | null
  rank: number
  priority: PriorityLevel
  reporter_rank: number
  reporter_priority: PriorityLevel
  status: TicketStatus
  status_label: string
  owner: string
  owner_label: string
  requester: string
  requester_name: string
  created_at: string
  updated_at: string
  resolved_at: string | null
  due: TicketDue | null
  // The reporter has not looked since the team last wrote.
  unread: boolean
  // Administrators only.
  client?: string
  first_response_at?: string | null
  // The Asana subtask this ticket was copied to. Null until it has one.
  asana_gid?: string | null
  asana_url?: string | null
}

export interface TicketEvent {
  at: string
  kind: 'created' | 'status' | 'owner' | 'priority' | 'comment' | 'note'
  who: string
  text: string
  internal: boolean
  // Written by the person who raised the ticket.
  mine: boolean
}

export interface TicketDetail extends Ticket {
  events: TicketEvent[]
}

export interface NewTicketInput {
  title: string
  description: string
  type: number
  tool: string
  page: string
  job_id: string | null
  rank: number
  client: string
}

export interface TicketQueue {
  tickets: Ticket[]
  tools: string[]
}

export interface MyTickets {
  tickets: Ticket[]
  open: number
  unread: number
}

export interface TicketStats {
  open: number
  overdue: number
  unassigned: number
  resolved: number
  new: number
}

export interface TicketPatch {
  status?: TicketStatus
  owner?: string
  rank?: number
}

export interface TicketFilters {
  status: string
  rank: number | null
  tool: string
  search: string
}
