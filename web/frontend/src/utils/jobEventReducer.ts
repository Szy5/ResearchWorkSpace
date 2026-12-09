import { AgentUsage, JobEvent, JobResponse } from '../api/client'

export type ReducedToolCall = {
  toolCallId: string
  step: number
  name: string
  arguments: Record<string, unknown>
  status: 'running' | 'done' | 'error'
  outputChars?: number
  preview?: string
}

export type JobStreamProjection = {
  status: JobResponse['status']
  progress: string | null
  thinkingStep: number | null
  currentStep: number | null
  maxSteps: number | null
  model: string | null
  toolCalls: ReducedToolCall[]
  streamedText: string
  finalText: string | null
  usage: AgentUsage | null
  error: string | null
  result: Record<string, unknown> | null
  lastSeq: number
  seenSeqs: ReadonlySet<number>
}

export function initialJobStreamProjection(): JobStreamProjection {
  return {
    status: 'pending',
    progress: null,
    thinkingStep: null,
    currentStep: null,
    maxSteps: null,
    model: null,
    toolCalls: [],
    streamedText: '',
    finalText: null,
    usage: null,
    error: null,
    result: null,
    lastSeq: 0,
    seenSeqs: new Set<number>()
  }
}

/** Pure fold from one JobEvent onto the current projection.
 *  Identical function runs for history replay and live SSE stream. */
export function reduceJobEvent(
  state: JobStreamProjection,
  event: JobEvent
): JobStreamProjection {
  if (state.seenSeqs.has(event.seq)) return state
  const seenSeqs = new Set(state.seenSeqs)
  seenSeqs.add(event.seq)
  const lastSeq = Math.max(state.lastSeq, event.seq)
  const data = event.data || {}

  switch (event.type) {
    case 'job.created':
      return {
        ...state,
        status: (data.status as JobResponse['status']) || 'pending',
        lastSeq,
        seenSeqs
      }
    case 'job.running':
      return {
        ...state,
        status: 'running',
        lastSeq,
        seenSeqs
      }
    case 'job.progress':
      return {
        ...state,
        progress: typeof data.message === 'string' ? data.message : state.progress,
        lastSeq,
        seenSeqs
      }
    case 'job.cancel_requested':
      return {
        ...state,
        progress: '正在停止任务…',
        lastSeq,
        seenSeqs
      }
    case 'step.started':
      return {
        ...state,
        status: 'running',
        progress: typeof data.label === 'string' ? data.label : state.progress,
        lastSeq,
        seenSeqs
      }
    case 'step.detail':
      return {
        ...state,
        progress: typeof data.detail === 'string' ? data.detail : state.progress,
        lastSeq,
        seenSeqs
      }
    case 'agent.step_started':
      return {
        ...state,
        status: 'running',
        currentStep: typeof data.step === 'number' ? data.step : state.currentStep,
        maxSteps: typeof data.max_steps === 'number' ? data.max_steps : state.maxSteps,
        model: typeof data.model === 'string' ? data.model : state.model,
        lastSeq,
        seenSeqs
      }
    case 'agent.thinking':
      return {
        ...state,
        status: 'running',
        thinkingStep: typeof data.step === 'number' ? data.step : state.currentStep ?? 1,
        lastSeq,
        seenSeqs
      }
    case 'agent.tool_use': {
      const toolCallId =
        typeof data.tool_call_id === 'string'
          ? data.tool_call_id
          : `tool-${event.seq}`
      const name = typeof data.name === 'string' ? data.name : 'tool'
      const args =
        data.arguments && typeof data.arguments === 'object'
          ? (data.arguments as Record<string, unknown>)
          : {}
      const step = typeof data.step === 'number' ? data.step : state.currentStep ?? 1
      const existingIdx = state.toolCalls.findIndex(
        (item) => item.toolCallId === toolCallId
      )
      const nextCalls = [...state.toolCalls]
      const entry: ReducedToolCall = {
        toolCallId,
        step,
        name,
        arguments: args,
        status: 'running'
      }
      if (existingIdx >= 0) nextCalls[existingIdx] = { ...nextCalls[existingIdx], ...entry }
      else nextCalls.push(entry)
      const hint = String(args.path || args.pattern || args.scope || '')
      return {
        ...state,
        thinkingStep: null,
        progress: `正在调用 ${name}${hint ? `（${hint}）` : ''}`,
        toolCalls: nextCalls,
        lastSeq,
        seenSeqs
      }
    }
    case 'agent.tool_result': {
      const toolCallId =
        typeof data.tool_call_id === 'string' ? data.tool_call_id : ''
      const isError = Boolean(data.is_error)
      const nextCalls = state.toolCalls.map((item) =>
        item.toolCallId === toolCallId
          ? {
              ...item,
              status: (isError ? 'error' : 'done') as ReducedToolCall['status'],
              outputChars:
                typeof data.output_chars === 'number' ? data.output_chars : undefined,
              preview: typeof data.preview === 'string' ? data.preview : undefined
            }
          : item
      )
      return {
        ...state,
        toolCalls: nextCalls,
        lastSeq,
        seenSeqs
      }
    }
    case 'agent.message_delta': {
      const delta = typeof data.delta === 'string' ? data.delta : ''
      return {
        ...state,
        thinkingStep: null,
        streamedText: state.streamedText + delta,
        lastSeq,
        seenSeqs
      }
    }
    case 'agent.message': {
      const text = typeof data.text === 'string' ? data.text : state.streamedText
      return {
        ...state,
        thinkingStep: null,
        streamedText: text,
        finalText: text,
        lastSeq,
        seenSeqs
      }
    }
    case 'agent.usage':
      return {
        ...state,
        usage: {
          prompt_tokens: Number(data.prompt_tokens || 0),
          completion_tokens: Number(data.completion_tokens || 0),
          total_tokens: Number(data.total_tokens || 0),
          cached_tokens: Number(data.cached_tokens || 0),
          cache_write_tokens: Number(data.cache_write_tokens || 0),
          llm_calls: Number(data.llm_calls || 0),
          tool_calls: Number(data.tool_calls || 0)
        },
        lastSeq,
        seenSeqs
      }
    case 'job.succeeded':
      return {
        ...state,
        status: 'succeeded',
        thinkingStep: null,
        result:
          data.result && typeof data.result === 'object'
            ? (data.result as Record<string, unknown>)
            : state.result,
        usage:
          data.usage && typeof data.usage === 'object'
            ? (data.usage as AgentUsage)
            : state.usage,
        lastSeq,
        seenSeqs
      }
    case 'job.failed':
      return {
        ...state,
        status: 'failed',
        thinkingStep: null,
        error: typeof data.error === 'string' ? data.error : '任务执行失败',
        lastSeq,
        seenSeqs
      }
    case 'job.cancelled':
      return {
        ...state,
        status: 'cancelled',
        thinkingStep: null,
        progress: '任务已停止',
        error: typeof data.error === 'string' ? data.error : '任务已手动停止。',
        lastSeq,
        seenSeqs
      }
    default:
      return { ...state, lastSeq, seenSeqs }
  }
}

export function replayJobEvents(events: JobEvent[]): JobStreamProjection {
  return events.reduce(reduceJobEvent, initialJobStreamProjection())
}

export function isTerminalJobStatus(status: JobResponse['status']): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled'
}
