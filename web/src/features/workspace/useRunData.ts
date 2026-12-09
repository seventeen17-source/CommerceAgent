/**
 * Loads one run and its trace for the operator screens.
 *
 * The operator cannot list runs: there is no list endpoint, and cross-owner reads are refused by
 * design (see `ui-productization.md` section D). So every operator screen works from a known run id,
 * and a failure to load is reported as the authority reported it -- never as empty data.
 */

import { useCallback, useEffect, useState } from 'react'

import { getRun, getRunTrace, type RunEvent, type RunView } from './api'
import type { ApiFailure } from './api'

export type RunData = {
  run: RunView | null
  events: RunEvent[]
  failure: ApiFailure | null
  loading: boolean
  reload: () => void
}

export function useRunData(runId: string, token: string): RunData {
  const [run, setRun] = useState<RunView | null>(null)
  const [events, setEvents] = useState<RunEvent[]>([])
  const [failure, setFailure] = useState<ApiFailure | null>(null)
  const [loading, setLoading] = useState(false)
  const [nonce, setNonce] = useState(0)

  const reload = useCallback(() => setNonce((value) => value + 1), [])

  useEffect(() => {
    const id = runId.trim()
    if (!id || !token.trim()) {
      setRun(null)
      setEvents([])
      setFailure(null)
      return
    }

    let cancelled = false
    setLoading(true)
    setFailure(null)

    void (async () => {
      const runResult = await getRun(id, token)
      if (cancelled) return
      if (!runResult.ok) {
        setRun(null)
        setEvents([])
        setFailure(runResult)
        setLoading(false)
        return
      }
      setRun(runResult.data)

      const traceResult = await getRunTrace(id, token)
      if (cancelled) return
      if (traceResult.ok) {
        setEvents(traceResult.data)
      } else {
        setEvents([])
        setFailure(traceResult)
      }
      setLoading(false)
    })()

    return () => {
      cancelled = true
    }
  }, [runId, token, nonce])

  return { run, events, failure, loading, reload }
}
