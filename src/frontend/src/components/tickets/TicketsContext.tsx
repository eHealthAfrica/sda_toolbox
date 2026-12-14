import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { fetchMyTickets, fetchTicketConfig } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import type { AppView } from '../layout/navConfig'
import type { MyTickets, TicketConfig } from '../../types/tickets'
import MyTicketsDrawer from './MyTicketsDrawer'
import ReportDialog from './ReportDialog'
import './tickets.css'

/** What the Report a problem form starts with. Every field is optional: the form fills in what it can. */
export interface ReportOptions {
  // The page the person is on, so the tool is pre-selected.
  view?: AppView
  // The page title, sent with the ticket.
  page?: string
  // A tool named in the form's "Group · Tool" style, when it is not a page of its own (a failed job's tool).
  tool?: string
  job?: string
  title?: string
  description?: string
  rank?: number
  type?: number
}

interface TicketsValue {
  config: TicketConfig | null
  // Open tickets of the signed-in person, and how many have a reply they have not read.
  openCount: number
  unread: number
  openReport: (options?: ReportOptions) => void
  openMine: (number?: number | null) => void
  refreshMine: () => void
  // An administrator who followed a link to a ticket: App.tsx opens Admin → Tickets, which then clears this.
  pendingAdminTicket: number | null
  consumePendingAdminTicket: () => void
}

const TicketsContext = createContext<TicketsValue | null>(null)

const POLL_MS = 60_000

/**
 * Everything about tickets that is not a page of its own: the Report a problem dialog (opened from the top bar,
 * or from a failed job), the My tickets drawer, and the count of replies waiting for the signed-in person.
 * Mount it once, inside the signed-in app.
 */
export function TicketsProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const [config, setConfig] = useState<TicketConfig | null>(null)
  const [mine, setMine] = useState<MyTickets | null>(null)
  const [report, setReport] = useState<ReportOptions | null>(null)
  const [drawer, setDrawer] = useState<{ number: number | null } | null>(null)
  const [pendingAdminTicket, setPendingAdminTicket] = useState<number | null>(null)
  const isAdmin = user?.role === 'admin'
  const isAdminRef = useRef(isAdmin)
  isAdminRef.current = isAdmin

  useEffect(() => {
    let cancelled = false
    fetchTicketConfig()
      .then((value) => {
        if (!cancelled) setConfig(value)
      })
      .catch(() => {
        // An older backend without tickets: the buttons stay, and the dialog says so when opened.
      })
    return () => {
      cancelled = true
    }
  }, [])

  const refreshMine = useCallback(() => {
    fetchMyTickets()
      .then(setMine)
      .catch(() => {
        // Keep what is on screen; the next poll tries again.
      })
  }, [])

  useEffect(() => {
    refreshMine()
    const timer = setInterval(refreshMine, POLL_MS)
    return () => clearInterval(timer)
  }, [refreshMine])

  // A link from a Slack post: /?ticket=1052. An administrator lands in the queue on that ticket, anyone else in
  // their own list (the server answers "not found" for a ticket that is not theirs).
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const raw = params.get('ticket')
    if (!raw) return
    const number = Number(raw)
    params.delete('ticket')
    const rest = params.toString()
    window.history.replaceState(null, '', window.location.pathname + (rest ? `?${rest}` : '') + window.location.hash)
    if (!Number.isInteger(number) || number < 1) return
    if (isAdminRef.current) setPendingAdminTicket(number)
    else setDrawer({ number })
  }, [])

  const value = useMemo<TicketsValue>(
    () => ({
      config,
      openCount: mine?.open ?? 0,
      unread: mine?.unread ?? 0,
      openReport: (options) => setReport(options ?? {}),
      openMine: (number = null) => {
        setDrawer({ number })
        refreshMine()
      },
      refreshMine,
      pendingAdminTicket,
      consumePendingAdminTicket: () => setPendingAdminTicket(null),
    }),
    [config, mine, pendingAdminTicket, refreshMine],
  )

  return (
    <TicketsContext.Provider value={value}>
      {children}
      {report && (
        <ReportDialog
          options={report}
          config={config}
          onClose={() => setReport(null)}
          onRaised={refreshMine}
          onShowMine={(number) => {
            setReport(null)
            setDrawer({ number })
          }}
        />
      )}
      {drawer && (
        <MyTicketsDrawer
          initial={drawer.number}
          tickets={mine?.tickets ?? []}
          onClose={() => setDrawer(null)}
          onChanged={refreshMine}
          onReport={() => {
            setDrawer(null)
            setReport({})
          }}
        />
      )}
    </TicketsContext.Provider>
  )
}

export function useTickets(): TicketsValue {
  const value = useContext(TicketsContext)
  if (!value) throw new Error('useTickets must be used inside TicketsProvider')
  return value
}
