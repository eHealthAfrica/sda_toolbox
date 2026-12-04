import { useEffect, useState } from 'react'
import { fetchIncidents } from '../api/client'

const POLL_MS = 60_000

// How many incidents are open or acknowledged right now, for the red count on the sidebar's Admin row.
// Polls only while `enabled`, and stays quiet on any error (a backend without /incidents just shows no
// count), so the sidebar never shows an error of its own.
export function useUnresolvedIncidentCount(enabled: boolean): number {
  const [count, setCount] = useState(0)

  useEffect(() => {
    if (!enabled) return
    let cancelled = false

    async function load() {
      try {
        const incidents = await fetchIncidents('all', 200)
        if (!cancelled) setCount(incidents.filter((i) => i.status !== 'resolved').length)
      } catch {
        // Keep the last count.
      }
    }

    void load()
    const interval = setInterval(() => void load(), POLL_MS)
    return () => {
      cancelled = true
      clearInterval(interval)
    }
  }, [enabled])

  return count
}
