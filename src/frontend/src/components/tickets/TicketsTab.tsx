import { useEffect, useMemo, useState } from 'react'
import {
  ApiError, commentOnTicket, fetchTicket, fetchTicketOwners, fetchTicketQueue, fetchTicketStats, patchTicket,
  sendTicketToAsana,
} from '../../api/client'
import type { Ticket, TicketDetail, TicketFilters, TicketPatch, TicketStatus } from '../../types/tickets'
import { ago, ticketId } from '../../utils/tickets'
import { useAdminData } from '../admin/useAdminData'
import { Card, EmptyNote, tdStyle, thStyle } from '../reliability/reliabilityShared'
import { Activity, DueText, PriorityPill, StatusPill } from './ticketParts'
import { useTickets } from './TicketsContext'

const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'all', label: 'All' },
  { value: 'new', label: 'New' },
  { value: 'triaged', label: 'Triaged' },
  { value: 'progress', label: 'In progress' },
  { value: 'waiting', label: 'Waiting on reporter' },
  { value: 'resolved', label: 'Resolved' },
]

/**
 * Admin → Tickets: everything people have raised, most urgent first. Open one to set its status, owner and
 * priority, reply to the reporter, or leave a note only administrators see. Changes are posted to Slack as
 * the server is set up to (TICKET_SLACK_STATUS).
 */
export default function TicketsTab({ active }: { active: boolean }) {
  const { config, pendingAdminTicket, consumePendingAdminTicket } = useTickets()
  const [filters, setFilters] = useState<TicketFilters>({ status: 'open', rank: null, tool: '', search: '' })
  const [search, setSearch] = useState('')
  const [openNumber, setOpenNumber] = useState<number | null>(null)

  // Typing in the search box asks the server a moment after the last key, not on every letter.
  useEffect(() => {
    const timer = setTimeout(() => setFilters((current) => (current.search === search ? current : { ...current, search })), 300)
    return () => clearTimeout(timer)
  }, [search])

  const key = JSON.stringify(filters)
  const queue = useAdminData(() => fetchTicketQueue(filters), active, 30_000, key)
  const stats = useAdminData(fetchTicketStats, active, 30_000)

  // A Slack post's link opens the ticket here.
  useEffect(() => {
    if (active && pendingAdminTicket !== null) {
      setOpenNumber(pendingAdminTicket)
      consumePendingAdminTicket()
    }
  }, [active, pendingAdminTicket, consumePendingAdminTicket])

  const tickets = queue.data?.tickets ?? []
  const tools = queue.data?.tools ?? []
  const levels = config?.levels ?? []

  function reloadAll() {
    queue.reload()
    stats.reload()
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <Card
        title="Tickets"
        sub={
          config?.slack
            ? 'Problems and requests raised by anyone using the Toolbox. Each one is posted to Slack; triage happens here.'
            : 'Problems and requests raised by anyone using the Toolbox. Slack is not set up (TICKET_WEBHOOK_URL or ALERT_WEBHOOK_URL), so nothing is posted: check here.'
        }
      >
        <div className="tk-kpis">
          <Kpi value={stats.data?.open} label="open" />
          <Kpi value={stats.data?.overdue} label="overdue" tone={stats.data && stats.data.overdue > 0 ? 'crit' : undefined} />
          <Kpi value={stats.data?.unassigned} label="unassigned" />
          <Kpi value={stats.data?.resolved} label="resolved" />
        </div>

        <div className="tk-filters">
          <select aria-label="Status" value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
            {STATUS_FILTERS.map((item) => (<option key={item.value} value={item.value}>{item.label}</option>))}
          </select>
          <select aria-label="Priority" value={filters.rank ?? ''} onChange={(e) => setFilters({ ...filters, rank: e.target.value === '' ? null : Number(e.target.value) })}>
            <option value="">Any priority</option>
            {levels.map((level, index) => (<option key={level.label} value={index}>{level.label}</option>))}
          </select>
          <select aria-label="Tool" value={filters.tool} onChange={(e) => setFilters({ ...filters, tool: e.target.value })}>
            <option value="">Any tool</option>
            {tools.map((tool) => (<option key={tool} value={tool}>{tool}</option>))}
          </select>
          <input type="search" aria-label="Search tickets" placeholder="Search tickets" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>

        {queue.state === 'loading' && <EmptyNote>Loading…</EmptyNote>}
        {queue.state === 'error' && <EmptyNote>The queue could not be loaded.</EmptyNote>}
        {queue.state === 'unavailable' && <EmptyNote>This backend has no tickets yet.</EmptyNote>}
        {queue.state === 'ok' && tickets.length === 0 && <EmptyNote>No tickets match these filters.</EmptyNote>}
        {tickets.length > 0 && (
          <div style={{ overflowX: 'auto' }}>
            <table className="tk-table">
              <thead>
                <tr>
                  <th style={thStyle}>Ticket</th>
                  <th style={thStyle}>Priority</th>
                  <th style={thStyle}>Status</th>
                  <th style={thStyle}>Owner</th>
                  <th style={thStyle}>Next deadline</th>
                </tr>
              </thead>
              <tbody>
                {tickets.map((ticket) => (
                  <Row key={ticket.number} ticket={ticket} onOpen={() => setOpenNumber(ticket.number)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Priority scheme in use" sub={`${config?.scheme_name ?? ''}. Reporters pick one of these; you can change it after reading the ticket. Set TICKET_PRIORITY_SCHEME (A, B or C) to switch scheme: stored tickets keep their rank.`}>
        <div className="tk-scheme">
          {levels.map((level, index) => (
            <div key={level.label} className="tk-scheme__row">
              <PriorityPill label={level.label} rank={index} />
              <span>{level.hint}</span>
              <span className="tk-scheme__target">Reply within {level.respond}h · fix within {level.resolve >= 48 ? `${level.resolve / 24}d` : `${level.resolve}h`}</span>
            </div>
          ))}
        </div>
      </Card>

      {openNumber !== null && (
        <AdminDrawer
          number={openNumber}
          onClose={() => setOpenNumber(null)}
          onChanged={reloadAll}
        />
      )}
    </div>
  )
}

function Kpi({ value, label, tone }: { value: number | undefined; label: string; tone?: 'crit' }) {
  return (
    <div className="tk-kpi">
      <div className={`tk-kpi__n${tone === 'crit' ? ' tk-kpi__n--crit' : ''}`}>{value ?? '–'}</div>
      <div className="tk-hint">{label}</div>
    </div>
  )
}

function Row({ ticket, onOpen }: { ticket: Ticket; onOpen: () => void }) {
  return (
    <tr className="tk-row" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === 'Enter' && onOpen()}>
      <td style={tdStyle}>
        <div className="tk-row__title">{ticket.title}</div>
        <div className="tk-row__sub">
          <span className="tk-id">{ticketId(ticket)}</span>
          {ticket.type_label}{ticket.tool ? ` · ${ticket.tool}` : ''} · {ticket.requester_name} · {ago(ticket.created_at)}
        </div>
      </td>
      <td style={tdStyle}>
        <PriorityPill label={ticket.priority.label} rank={ticket.rank} />
        {ticket.rank !== ticket.reporter_rank && <div className="tk-row__sub">reporter said {ticket.reporter_priority.label}</div>}
      </td>
      <td style={tdStyle}><StatusPill ticket={ticket} /></td>
      <td style={tdStyle}>{ticket.owner_label}</td>
      <td style={tdStyle}><DueText ticket={ticket} /></td>
    </tr>
  )
}

// Only a link on asana.com is shown as a link (the server checks this too).
function isAsanaLink(value: string | null | undefined): value is string {
  return !!value && /^https:\/\/([a-z0-9-]+\.)*asana\.com\//i.test(value)
}

function AdminDrawer({ number, onClose, onChanged }: { number: number; onClose: () => void; onChanged: () => void }) {
  const { config } = useTickets()
  const [ticket, setTicket] = useState<TicketDetail | null>(null)
  const [owners, setOwners] = useState<string[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [reply, setReply] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    let cancelled = false
    setTicket(null)
    setProblem(null)
    fetchTicket(number)
      .then((loaded) => !cancelled && setTicket(loaded))
      .catch((caught: unknown) => !cancelled && setProblem(caught instanceof ApiError && caught.status === 404 ? 'That ticket was not found.' : 'The ticket could not be loaded.'))
    fetchTicketOwners().then((list) => !cancelled && setOwners(list)).catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [number])

  const ownerChoices = useMemo(() => {
    const list = [...owners]
    if (ticket?.owner && !list.includes(ticket.owner)) list.push(ticket.owner)
    return list
  }, [owners, ticket?.owner])

  async function change(patch: TicketPatch) {
    setBusy(true)
    setProblem(null)
    try {
      setTicket(await patchTicket(number, patch))
      onChanged()
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'The change could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  async function sendToAsana() {
    setBusy(true)
    setProblem(null)
    try {
      setTicket(await sendTicketToAsana(number))
      onChanged()
    } catch (caught) {
      // The server's words say what to check (the token, the parent task, a rate limit); the activity keeps a note too.
      setProblem(caught instanceof Error ? caught.message : 'The Asana task could not be made.')
      fetchTicket(number).then(setTicket).catch(() => undefined)
    } finally {
      setBusy(false)
    }
  }

  async function post(kind: 'reply' | 'note') {
    const text = kind === 'reply' ? reply : note
    if (!text.trim()) return
    setBusy(true)
    setProblem(null)
    try {
      setTicket(await commentOnTicket(number, text.trim(), kind === 'note'))
      if (kind === 'reply') setReply('')
      else setNote('')
      onChanged()
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'That could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  const levels = config?.levels ?? []
  const statuses = config?.statuses ?? []

  return (
    <div className="tk-drawer-wrap" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="tk-drawer tk-drawer--admin" role="dialog" aria-modal="true" aria-label="Ticket detail">
        <button type="button" className="tk-close" onClick={onClose} aria-label="Close">×</button>
        {problem && !ticket && <div className="tk-error" role="alert">{problem}</div>}
        {!ticket && !problem && <p className="tk-hint">Loading…</p>}
        {ticket && (
          <>
            <div className="tk-drawer__badges">
              <span className="tk-id">{ticketId(ticket)}</span> <PriorityPill label={ticket.priority.label} rank={ticket.rank} /> <StatusPill ticket={ticket} />
            </div>
            <h3>{ticket.title}</h3>
            <dl className="tk-kv">
              <dt>Raised by</dt><dd>{ticket.requester_name} · {ticket.requester}</dd>
              <dt>When</dt><dd>{ago(ticket.created_at)}</dd>
              <dt>Type</dt><dd>{ticket.type_label}</dd>
              {ticket.tool && (<><dt>Tool</dt><dd>{ticket.tool}</dd></>)}
              {ticket.page && (<><dt>Page</dt><dd>{ticket.page}</dd></>)}
              {ticket.job_id && (<><dt>Failed job</dt><dd>{ticket.job_id}</dd></>)}
              {ticket.client && (<><dt>Browser</dt><dd>{ticket.client}</dd></>)}
              <dt>Reporter chose</dt><dd>{ticket.reporter_priority.label}</dd>
              <dt>Next deadline</dt><dd><DueText ticket={ticket} /></dd>
              {(config?.asana || ticket.asana_gid) && (
                <>
                  <dt>Asana</dt>
                  <dd>
                    {isAsanaLink(ticket.asana_url) ? (
                      <a href={ticket.asana_url} target="_blank" rel="noopener noreferrer">Open the task</a>
                    ) : ticket.asana_gid ? (
                      'Task made'
                    ) : (
                      <button type="button" className="tk-btn" disabled={busy} onClick={() => void sendToAsana()}>
                        Send to Asana
                      </button>
                    )}
                  </dd>
                </>
              )}
            </dl>
            <p className="tk-body">{ticket.description || 'No description given.'}</p>

            <div className="tk-controls">
              <label className="tk-field">
                <span>Status</span>
                <select value={ticket.status} disabled={busy} onChange={(e) => void change({ status: e.target.value as TicketStatus })}>
                  {statuses.map((item) => (<option key={item.key} value={item.key}>{item.label}</option>))}
                </select>
              </label>
              <label className="tk-field">
                <span>Owner</span>
                <select value={ticket.owner} disabled={busy} onChange={(e) => void change({ owner: e.target.value })}>
                  <option value="">Unassigned</option>
                  {ownerChoices.map((name) => (<option key={name} value={name}>{name}</option>))}
                </select>
              </label>
              <label className="tk-field">
                <span>Priority</span>
                <select value={ticket.rank} disabled={busy} onChange={(e) => void change({ rank: Number(e.target.value) })}>
                  {levels.map((level, index) => (<option key={level.label} value={index}>{level.label}</option>))}
                </select>
              </label>
            </div>
            <p className="tk-hint">
              {config?.slack ? 'Status, owner and priority changes are posted to Slack.' : 'Slack is not set up, so changes stay in the Toolbox.'}
            </p>
            {problem && <div className="tk-error" role="alert">{problem}</div>}

            <label className="tk-field">
              <span>Reply to {ticket.requester_name} <em>they see this under My tickets</em></span>
              <textarea value={reply} maxLength={2000} onChange={(e) => setReply(e.target.value)} />
              <span><button type="button" className="tk-btn tk-btn--primary" disabled={busy || !reply.trim()} onClick={() => void post('reply')}>Send reply</button></span>
            </label>
            <label className="tk-field">
              <span>Internal note <em>only administrators see this</em></span>
              <textarea value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
              <span><button type="button" className="tk-btn" disabled={busy || !note.trim()} onClick={() => void post('note')}>Add note</button></span>
            </label>

            <h4>Activity</h4>
            <Activity events={ticket.events} />
          </>
        )}
      </aside>
    </div>
  )
}
