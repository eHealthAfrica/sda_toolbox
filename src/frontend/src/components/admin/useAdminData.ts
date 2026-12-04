import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../../api/client'

export type LoadState = 'loading' | 'ok' | 'unavailable' | 'error'

interface UseAdminDataResult<T> {
  data: T | null
  state: LoadState
  updatedAt: number | null
  reload: () => void
}

/**
 * Loads one admin resource: now, then every `pollMs` while `active`, plus on demand through reload(). A 404
 * means the backend has not got that route ('unavailable'); any other failure keeps the data already on
 * screen and flags 'error'. The loader is read through a ref, so callers can pass an inline function; pass a
 * different `key` when the loader's inputs change (a filter, say) to load again at once.
 */
export function useAdminData<T>(load: () => Promise<T>, active: boolean, pollMs = 30_000, key = ''): UseAdminDataResult<T> {
  const [data, setData] = useState<T | null>(null)
  const [state, setState] = useState<LoadState>('loading')
  const [updatedAt, setUpdatedAt] = useState<number | null>(null)
  const [tick, setTick] = useState(0)
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => {
    if (!active) return
    let cancelled = false

    async function run() {
      try {
        const result = await loadRef.current()
        if (cancelled) return
        setData(result)
        setState('ok')
        setUpdatedAt(Date.now())
      } catch (error) {
        if (cancelled) return
        if (error instanceof ApiError && error.status === 404) {
          setData(null)
          setState('unavailable')
        } else {
          setState('error')
        }
      }
    }

    void run()
    const interval = pollMs > 0 ? setInterval(() => void run(), pollMs) : null
    return () => {
      cancelled = true
      if (interval) clearInterval(interval)
    }
  }, [active, pollMs, tick, key])

  const reload = useCallback(() => setTick((n) => n + 1), [])
  return { data, state, updatedAt, reload }
}
