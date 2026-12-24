import { useState } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import AssistantWorkspace, { AssistantMode } from './AssistantWorkspace'
import PaperCopilotPanel from './PaperCopilotPanel'
import PaperLintPanel from './PaperLintPanel'

describe('PaperLintPanel', () => {
  test('renders red flags, passed checks toggle, and invokes action handler', async () => {
    const user = userEvent.setup()
    const onAction = vi.fn()
    render(
      <PaperLintPanel
        report={{
          status: 'warn',
          score: 88,
          passed_checks: ['元信息字段完整', '正文无残留 LaTeX 命令'],
          findings: [
            {
              code: 'ungrounded_numbers',
              severity: 'warn',
              title: '发现 1 处待核对指标数字',
              detail: '99.87% 未在源码原样命中',
              action_target: 'source',
              source_hint: {
                path: 'raw/main.tex',
                line_start: 10,
                line_end: 30
              }
            }
          ],
          stats: { errors: 0, warnings: 1, infos: 0, passed: 2 }
        }}
        onAction={onAction}
      />
    )

    expect(screen.getByText(/需人工复核 · 88/)).toBeInTheDocument()
    expect(screen.getByText('发现 1 处待核对指标数字')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /对照原文/ }))
    expect(onAction).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'ungrounded_numbers' })
    )
    await user.click(screen.getByRole('button', { name: /已通过检查项/ }))
    expect(screen.getByText('元信息字段完整')).toBeInTheDocument()
  })
})

describe('PaperCopilotPanel', () => {
  const deletedUrls: string[] = []

  beforeEach(() => {
    deletedUrls.length = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url)
        if (path === '/api/papers/qa/models') {
          return Response.json({
            default: 'claude-test',
            models: ['claude-test', 'gemini-test', 'gpt-test'],
            stale: false
          })
        }
        if (
          path === '/api/papers/demo/qa' &&
          (!init?.method || init.method === 'GET')
        ) {
          return Response.json({
            slug: 'demo',
            sessions: [
              {
                session_id: 's-main',
                title: '主实验提升多少？',
                created_at: '2026-11-30T00:00:00Z',
                updated_at: '2026-11-30T00:01:00Z'
              },
              {
                session_id: 's-other',
                title: '消融实验结论',
                created_at: '2026-11-29T00:00:00Z',
                updated_at: '2026-11-29T00:05:00Z'
              }
            ],
            exchanges: [
              {
                exchange_id: 'ex-1',
                session_id: 's-main',
                question: '主实验提升多少？',
                answer:
                  '在 **HotpotQA** 上 F1 提升了 `4.2%`，满足 $E=mc^2$ [raw/exp.tex:L42-L55]。',
                citations: [
                  {
                    raw_tag: '[raw/exp.tex:L42-L55]',
                    path: 'raw/exp.tex',
                    line_start: 42,
                    line_end: 55
                  }
                ],
                tool_history: [
                  {
                    step: 1,
                    name: 'grep_files',
                    arguments: { pattern: 'HotpotQA' },
                    output_chars: 180
                  }
                ],
                usage: {
                  prompt_tokens: 500,
                  completion_tokens: 80,
                  total_tokens: 580,
                  cached_tokens: 200,
                  cache_write_tokens: 0,
                  llm_calls: 2,
                  tool_calls: 1
                },
                model: 'test-model',
                created_at: '2026-11-30T00:00:00Z'
              },
              {
                exchange_id: 'ex-2',
                session_id: 's-other',
                question: '消融实验结论',
                answer: '去掉检索模块下降 6.1%。',
                citations: [],
                tool_history: [],
                usage: {
                  prompt_tokens: 100,
                  completion_tokens: 40,
                  total_tokens: 140,
                  cached_tokens: 0,
                  cache_write_tokens: 0,
                  llm_calls: 1,
                  tool_calls: 0
                },
                model: 'test-model',
                created_at: '2026-11-29T00:05:00Z'
              }
            ]
          })
        }
        if (
          path.startsWith('/api/papers/demo/qa') &&
          init?.method === 'DELETE'
        ) {
          deletedUrls.push(path)
          return Response.json({
            slug: 'demo',
            sessions: [],
            exchanges: []
          })
        }
        return Response.json({ detail: 'not found' }, { status: 404 })
      })
    )
  })

  test('renders Markdown+KaTeX answers, collapses tool trace by default, opens citation, and appends QA', async () => {
    const user = userEvent.setup()
    const onOpenSource = vi.fn()
    const onAppendToSummary = vi.fn()

    render(
      <PaperCopilotPanel
        slug="demo"
        onOpenSource={onOpenSource}
        onAppendToSummary={onAppendToSummary}
      />
    )

    await waitFor(() =>
      expect(screen.getAllByText('主实验提升多少？').length).toBeGreaterThan(0)
    )
    // Markdown bold & KaTeX formula are rendered (not raw text)
    expect(document.querySelector('strong')?.textContent).toBe('HotpotQA')
    expect(document.querySelector('.katex')).not.toBeNull()

    // Tool call details are collapsed by default and expand on click
    expect(screen.queryByText('"HotpotQA"')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /已查阅 1 处原文/ }))
    expect(screen.getByText('"HotpotQA"')).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: /raw\/exp\.tex:L42-L55/ })
    )
    expect(onOpenSource).toHaveBeenCalledWith('raw/exp.tex', 42, 55)

    await user.click(screen.getByRole('button', { name: /追加到摘要/ }))
    expect(onAppendToSummary).toHaveBeenCalledWith(
      expect.objectContaining({ exchange_id: 'ex-1' })
    )
  })

  test('searches models by keyboard, remembers the selection per paper, and sends it with the session', async () => {
    const user = userEvent.setup()
    const view = render(
      <PaperCopilotPanel slug="demo" onOpenSource={vi.fn()} />
    )
    await screen.findByText('test-model')
    await user.click(
      await screen.findByRole('button', { name: /选择伴读模型.*claude-test/ })
    )
    await user.type(await screen.findByRole('combobox'), 'gemini{Enter}')
    expect(
      screen.getByRole('button', { name: /选择伴读模型.*gemini-test/ })
    ).toBeEnabled()
    await user.type(screen.getByLabelText('向这篇论文提问'), '补充解释{Enter}')
    const request = vi
      .mocked(fetch)
      .mock.calls.find(([url]) => url === '/api/papers/demo/ask')
    expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
      question: '补充解释',
      model: 'gemini-test',
      session_id: 's-main'
    })
    await screen.findByRole('alert')
    view.unmount()
    const other = render(
      <PaperCopilotPanel slug="other" onOpenSource={vi.fn()} />
    )
    await screen.findByRole('button', { name: /选择伴读模型.*claude-test/ })
    other.unmount()
    render(
      <PaperCopilotPanel
        slug="demo"
        onOpenSource={vi.fn()}
        autoPrompt={{ id: 1, question: '解释', excerpt: 'x' }}
      />
    )
    await waitFor(() => {
      const calls = vi
        .mocked(fetch)
        .mock.calls.filter(([url]) => url === '/api/papers/demo/ask')
      expect(JSON.parse(String(calls[1]?.[1]?.body))).toMatchObject({
        model: 'gemini-test',
        question: '解释',
        selected_excerpt: 'x'
      })
    })
  })

  test('switches between sessions, creates new session, and deletes a single session with confirmation', async () => {
    const user = userEvent.setup()

    render(<PaperCopilotPanel slug="demo" onOpenSource={vi.fn()} />)

    await waitFor(() =>
      expect(screen.getAllByText('主实验提升多少？').length).toBeGreaterThan(0)
    )
    expect(
      screen.queryByText('去掉检索模块下降 6.1%。')
    ).not.toBeInTheDocument()

    // Switch to second session
    await user.click(screen.getByRole('button', { name: '切换历史对话' }))
    await user.click(screen.getByRole('button', { name: /^消融实验结论/ }))
    expect(screen.getByText('去掉检索模块下降 6.1%。')).toBeInTheDocument()

    // Start a brand-new empty session
    await user.click(screen.getByRole('button', { name: /新对话/ }))
    expect(screen.getByText('关于这篇论文，尽管提问')).toBeInTheDocument()

    // Delete specific session with inline confirmation
    await user.click(screen.getByRole('button', { name: '切换历史对话' }))
    await user.click(
      screen.getByRole('button', { name: '删除对话 消融实验结论' })
    )
    await user.click(screen.getByRole('button', { name: '删除' }))
    await waitFor(() =>
      expect(deletedUrls).toContain('/api/papers/demo/qa?session_id=s-other')
    )
  })
})

describe('AssistantWorkspace', () => {
  function Harness() {
    const [open, setOpen] = useState(false)
    const [mode, setMode] = useState<AssistantMode>('dock-right')
    return (
      <AssistantWorkspace
        open={open}
        mode={mode}
        infoBadgeCount={2}
        onOpenChange={setOpen}
        onModeChange={setMode}
        onToggleInfo={vi.fn()}
      >
        <div>Assistant Body</div>
      </AssistantWorkspace>
    )
  }

  test('starts collapsed as FAB, opens docked-right, and switches floating/left/fullscreen/Escape', async () => {
    const user = userEvent.setup()
    render(<Harness />)

    expect(screen.queryByText('Assistant Body')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '打开 AI 伴读' }))
    expect(
      screen.getByRole('complementary', { name: 'AI 伴读停靠工作台' })
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '浮动面板' }))
    expect(
      screen.getByRole('region', { name: 'AI 伴读浮动工作台' })
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '全屏展开' }))
    expect(
      screen.getByRole('region', { name: 'AI 伴读全屏工作台' })
    ).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(
      screen.getByRole('region', { name: 'AI 伴读浮动工作台' })
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '收起 AI 伴读' }))
    expect(screen.queryByText('Assistant Body')).not.toBeInTheDocument()
  })
})
