import { useCallback, useEffect, useRef, useState } from 'react'
import {
  JobEvent,
  JobResponse,
  cancelJob,
  getJob
} from '../api/client'
import {
  JobStreamProjection,
  initialJobStreamProjection,
  isTerminalJobStatus,
  reduceJobEvent
} from '../utils/jobEventReducer'

const STREAM_EVENT_TYPES = [
  'job.created',
  'job.running',
  'job.progress',
  'job.cancel_requested',
  'job.succeeded',
  'job.failed',
  'job.cancelled',
  'step.started',
  'step.detail',
  'step.finished',
  'agent.step_started',
  'agent.thinking',
  'agent.tool_use',
  'agent.tool_result',
  'agent.message_delta',
  'agent.message',
  'agent.usage'
]

export function useJobStream(
  jobId: string | null,
  options: {
    onTerminal?: (job: JobResponse, projection: JobStreamProjection) => void
  } = {}
) {
  const [projection, setProjection] = useState<JobStreamProjection>(
    initialJobStreamProjection
  )
  const [job, setJob] = useState<JobResponse | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const onTerminalRef = useRef(options.onTerminal)
  onTerminalRef.current = options.onTerminal
  const terminalFiredRef = useRef<string | null>(null)
  const projectionRef = useRef(projection)
  projectionRef.current = projection

  useEffect(() => {
    if (!jobId) {
      setProjection(initialJobStreamProjection())
      setJob(null)
      setCancelling(false)
      terminalFiredRef.current = null
      return
    }
    let cancelled = false
    setProjection(initialJobStreamProjection())
    setJob(null)
    setCancelling(false)
    terminalFiredRef.current = null

    const applyEvents = (events: JobEvent[]) => {
      if (!events.length) return
      setProjection((prev) => {
        const next = events.reduce(reduceJobEvent, prev)
        projectionRef.current = next
        return next
      })
    }

    const notifyIfTerminal = (snapshot: JobResponse) => {
      if (
        isTerminalJobStatus(snapshot.status) &&
        terminalFiredRef.current !== snapshot.job_id
      ) {
        terminalFiredRef.current = snapshot.job_id
        onTerminalRef.current?.(snapshot, projectionRef.current)
      }
    }

    const resync = async () => {
      try {
        const snapshot = await getJob(jobId)
        if (cancelled) return null
        setJob(snapshot)
        if (snapshot.events?.length) applyEvents(snapshot.events)
        setProjection((prev) => {
          const next: JobStreamProjection = {
            ...prev,
            status: snapshot.status,
            progress: snapshot.progress ?? prev.progress,
            error: snapshot.error ?? prev.error,
            result: snapshot.result ?? prev.result,
            usage: (snapshot.usage as JobStreamProjection['usage']) ?? prev.usage
          }
          projectionRef.current = next
          return next
        })
        notifyIfTerminal(snapshot)
        return snapshot
      } catch {
        return null
      }
    }

    let source: EventSource | null = null
    let pollTimer: number | null = null

    const startFallbackPolling = () => {
      if (pollTimer !== null) return
      const tick = async () => {
        const snapshot = await resync()
        if (cancelled) return
        if (snapshot && isTerminalJobStatus(snapshot.status)) return
        pollTimer = window.setTimeout(() => void tick(), 900)
      }
      pollTimer = window.setTimeout(() => void tick(), 350)
    }

    if (typeof EventSource !== 'undefined') {
      source = new EventSource(
        `/api/jobs/${encodeURIComponent(jobId)}/stream`
      )
      const handleEvent = (raw: MessageEvent) => {
        try {
          const ev = JSON.parse(String(raw.data)) as JobEvent
          applyEvents([ev])
          if (
            ev.type === 'job.succeeded' ||
            ev.type === 'job.failed' ||
            ev.type === 'job.cancelled'
          ) {
            source?.close()
            void resync()
          }
        } catch {
          // Ignore malformed keepalive frames.
        }
      }
      for (const type of STREAM_EVENT_TYPES) {
        source.addEventListener(type, handleEvent)
      }
      source.onopen = () => {
        void resync()
      }
      source.onerror = () => {
        void resync().then((snapshot) => {
          if (cancelled) return
          if (snapshot && isTerminalJobStatus(snapshot.status)) {
            source?.close()
            return
          }
          // If SSE fails (404 on older server, buffering proxy, or closed stream),
          // fall back to sequential polling so progress never stalls.
          if (!source || source.readyState === EventSource.CLOSED) {
            source?.close()
            source = null
            startFallbackPolling()
          }
        })
      }
    } else {
      startFallbackPolling()
    }

    void resync()

    return () => {
      cancelled = true
      source?.close()
      if (pollTimer !== null) window.clearTimeout(pollTimer)
    }
  }, [jobId])

  const cancel = useCallback(async () => {
    if (!jobId || cancelling) return
    setCancelling(true)
    try {
      const updated = await cancelJob(jobId)
      setJob(updated)
      setProjection((prev) => ({
        ...prev,
        status: updated.status,
        progress: updated.progress ?? '正在停止任务…'
      }))
    } finally {
      setCancelling(false)
    }
  }, [jobId, cancelling])

  return { projection, job, cancel, cancelling }
}
