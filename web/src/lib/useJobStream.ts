import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { JobEvent, JobSnapshot } from '@/lib/api/types'
import { INITIAL_STATE, JobStream, type JobStreamOptions, type JobStreamState } from './jobStream'

const noSubscribe = () => () => {}
const initial = () => INITIAL_STATE

/**
 * Follow a job's event stream while the component is mounted (or until `slug`/`jobId` change).
 * Returns the {@link JobStream} (for `control()`), or `null` without a job, and its state.
 *
 *     const { stream, state } = useJobStream(slug, project.latest_job?.id ?? null, { onEvent })
 *     await stream?.control('pause', () => api.pauseJob(slug, jobId))
 */
export function useJobStream(
  slug: string | null | undefined,
  jobId: number | null | undefined,
  options: JobStreamOptions = {},
): { stream: JobStream | null; state: JobStreamState } {
  const latest = useRef(options)
  useEffect(() => {
    latest.current = options
  })
  const [stream, setStream] = useState<JobStream | null>(null)

  // The stream is an external system (an EventSource): it is created, connected and closed here,
  // and the state only hands it to the render.
  useEffect(() => {
    if (!slug || jobId === null || jobId === undefined) {
      // eslint-disable-next-line react/set-state-in-effect
      setStream(null)
      return
    }
    const { EventSource, reconnectDelay } = latest.current
    const next = new JobStream(slug, jobId, {
      EventSource,
      reconnectDelay,
      onEvent: (event: JobEvent) => latest.current.onEvent?.(event),
      onSnapshot: (snapshot: JobSnapshot) => latest.current.onSnapshot?.(snapshot),
    })
    // eslint-disable-next-line react/set-state-in-effect
    setStream(next)
    next.connect()
    return () => next.close()
  }, [slug, jobId])

  const state = useSyncExternalStore(stream?.subscribe ?? noSubscribe, stream?.getState ?? initial)
  return { stream, state }
}
