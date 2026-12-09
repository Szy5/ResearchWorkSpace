import { describe, expect, test } from 'vitest'
import { JobEvent } from '../api/client'
import {
  initialJobStreamProjection,
  reduceJobEvent,
  replayJobEvents
} from './jobEventReducer'

describe('jobEventReducer', () => {
  test('folds tool calls, streamed deltas, final message, and usage identically on replay vs live', () => {
    const events: JobEvent[] = [
      {
        seq: 1,
        type: 'job.created',
        timestamp: '2026-11-30T00:00:00Z',
        data: { status: 'pending' }
      },
      {
        seq: 2,
        type: 'agent.step_started',
        timestamp: '2026-11-30T00:00:01Z',
        data: { step: 1, max_steps: 6, model: 'test-model' }
      },
      {
        seq: 3,
        type: 'agent.tool_use',
        timestamp: '2026-11-30T00:00:02Z',
        data: {
          step: 1,
          tool_call_id: 'tc-1',
          name: 'read_lines',
          arguments: { path: 'raw/main.tex', start_line: 1, end_line: 20 }
        }
      },
      {
        seq: 4,
        type: 'agent.tool_result',
        timestamp: '2026-11-30T00:00:03Z',
        data: {
          step: 1,
          tool_call_id: 'tc-1',
          name: 'read_lines',
          output_chars: 320,
          preview: 'L1: \\section{Intro}',
          is_error: false
        }
      },
      {
        seq: 5,
        type: 'agent.message_delta',
        timestamp: '2026-11-30T00:00:04Z',
        data: { step: 2, delta: '核心结论' }
      },
      {
        seq: 6,
        type: 'agent.message_delta',
        timestamp: '2026-11-30T00:00:05Z',
        data: { step: 2, delta: '在这里。' }
      },
      {
        seq: 7,
        type: 'agent.message',
        timestamp: '2026-11-30T00:00:06Z',
        data: { step: 2, text: '核心结论在这里 [raw/main.tex:L1-L20]。' }
      },
      {
        seq: 8,
        type: 'agent.usage',
        timestamp: '2026-11-30T00:00:06Z',
        data: {
          prompt_tokens: 1000,
          completion_tokens: 200,
          total_tokens: 1200,
          cached_tokens: 400,
          cache_write_tokens: 0,
          llm_calls: 2,
          tool_calls: 1
        }
      },
      {
        seq: 9,
        type: 'job.succeeded',
        timestamp: '2026-11-30T00:00:07Z',
        data: { status: 'succeeded', result: { slug: 'demo' } }
      }
    ]

    const replayed = replayJobEvents(events)
    // Apply duplicate seq to verify idempotency across replay + live tail.
    const withDup = reduceJobEvent(replayed, events[4])

    expect(withDup.status).toBe('succeeded')
    expect(withDup.toolCalls).toHaveLength(1)
    expect(withDup.toolCalls[0]).toMatchObject({
      toolCallId: 'tc-1',
      name: 'read_lines',
      status: 'done',
      outputChars: 320
    })
    expect(withDup.finalText).toBe('核心结论在这里 [raw/main.tex:L1-L20]。')
    expect(withDup.streamedText).toBe(withDup.finalText)
    expect(withDup.usage?.cached_tokens).toBe(400)
    expect(withDup.result).toEqual({ slug: 'demo' })
  })

  test('handles cancellation cleanly', () => {
    let state = initialJobStreamProjection()
    state = reduceJobEvent(state, {
      seq: 1,
      type: 'job.cancel_requested',
      timestamp: '2026-11-30T00:00:01Z',
      data: {}
    })
    expect(state.progress).toContain('停止')
    state = reduceJobEvent(state, {
      seq: 2,
      type: 'job.cancelled',
      timestamp: '2026-11-30T00:00:02Z',
      data: { error: '任务已手动停止。' }
    })
    expect(state.status).toBe('cancelled')
    expect(state.error).toBe('任务已手动停止。')
  })
})
