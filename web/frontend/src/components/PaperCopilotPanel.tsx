import { FormEvent, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown,
  Sigma,
  ChartColumn,
  GitCompareArrows,
  ScanSearch,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileCode2,
  History,
  Loader2,
  MessageSquarePlus,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Trash2,
  X
} from 'lucide-react'
import {
  QACitation,
  QAExchange,
  QASession,
  askPaper,
  clearPaperQAHistory,
  getPaperQAHistory
} from '../api/client'
import { useJobStream } from '../hooks/useJobStream'
import { isTerminalJobStatus, ReducedToolCall } from '../utils/jobEventReducer'
import { readStored, writeStored } from '../utils/storage'
import MarkdownView from './MarkdownView'
import ToolCallCard from './ToolCallCard'

const ModelPicker = lazy(() => import('./ModelPicker'))

export type AutoPromptRequest = {
  id: number
  question: string
  excerpt?: string | null
}

type Props = {
  slug: string
  selectedExcerpt?: string | null
  autoPrompt?: AutoPromptRequest | null
  onClearExcerpt?: () => void
  onConsumeAutoPrompt?: () => void
  onOpenSource: (path: string, lineStart: number, lineEnd?: number) => void
  onAppendToSummary?: (exchange: QAExchange) => void
}

const QUICK_PROMPTS = [
  {
    icon: Sigma,
    label: '拆解最难的核心方法与公式',
    prompt: '请从直觉到伪代码/公式，逐步拆解这篇论文最核心的方法机制。'
  },
  {
    icon: ChartColumn,
    label: '对比主实验表与消融结论',
    prompt: '请整理主实验表和消融实验里最关键的结论、核心指标数字及与最强基线的对比。'
  },
  {
    icon: GitCompareArrows,
    label: '本质差异与前作边界',
    prompt: '核心方法与现有最强基线最本质的差异是什么？它真正解决了什么旧方法解决不了的问题？'
  },
  {
    icon: ScanSearch,
    label: '挑出隐含假设、局限与复现坑点',
    prompt: '这篇论文有哪些隐含假设、实验局限、未披露细节或复现时最容易踩坑的地方？'
  }
]

function makeSessionId(): string {
  return `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
}

function formatFriendlyError(
  raw: string | null | undefined,
  fallback: string
): string {
  const msg = (raw || '').trim()
  if (!msg) return fallback
  if (/402|insufficient[_\s]?balance/i.test(msg)) {
    return 'LLM API 余额不足（402），请检查 .env 中的 API_KEY / BASE_URL / MODEL_NAME 配置。'
  }
  if (/401|unauthorized|invalid_api_key/i.test(msg)) {
    return 'LLM API 鉴权失败（401），请检查 .env 中的 API_KEY 配置。'
  }
  if (/connection error|connecterror|timed out|timeout/i.test(msg)) {
    return `无法连接到 LLM 接口（${msg}），请检查网络或代理设置。`
  }
  return msg
}

function ToolTraceGroup({
  calls,
  streaming,
  onOpenSource
}: {
  calls: ReducedToolCall[]
  streaming?: boolean
  onOpenSource: (path: string, lineStart: number, lineEnd?: number) => void
}) {
  const [open, setOpen] = useState(false)
  if (!calls.length) return null
  const runningCount = calls.filter((c) => c.status === 'running').length

  return (
    <div className="copilot-trace-group">
      <button
        type="button"
        className="copilot-trace-toggle"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        {streaming && runningCount > 0 ? (
          <Loader2 size={11} className="animate-spin text-moss" />
        ) : open ? (
          <ChevronDown size={12} className="text-muted" />
        ) : (
          <ChevronRight size={12} className="text-muted" />
        )}
        <span>
          {streaming && runningCount > 0
            ? `正在检索论文原文（已执行 ${calls.length} 步）`
            : `已查阅 ${calls.length} 处原文 · ${open ? '收起过程' : '查看检索过程'}`}
        </span>
      </button>
      {open && (
        <div className="mt-1.5 space-y-1">
          {calls.map((call) => (
            <ToolCallCard
              key={call.toolCallId}
              call={call}
              onOpenSource={onOpenSource}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export default function PaperCopilotPanel({
  slug,
  selectedExcerpt,
  autoPrompt,
  onClearExcerpt,
  onConsumeAutoPrompt,
  onOpenSource,
  onAppendToSummary
}: Props) {
  const modelKey = `paper-wiki.qa-model.${slug}`
  const [preference, setPreference] = useState(() => ({
    key: modelKey,
    value: readStored(modelKey, '')
  }))
  const model = preference.key === modelKey ? preference.value : readStored(modelKey, '')
  const [allExchanges, setAllExchanges] = useState<QAExchange[]>([])
  const [sessions, setSessions] = useState<QASession[]>([])
  const [activeSessionId, setActiveSessionId] = useState<string>('default')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [loadingHistory, setLoadingHistory] = useState(true)
  const [question, setQuestion] = useState('')
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null)
  const [pendingExcerpt, setPendingExcerpt] = useState<string | null>(null)
  const [activeJobId, setActiveJobId] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [appendedIds, setAppendedIds] = useState<Set<string>>(new Set())
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [showScrollBottom, setShowScrollBottom] = useState(false)

  const feedRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const stickToBottom = useRef(true)
  const lastAutoPromptId = useRef<number>(0)

  const syncFromDoc = useCallback(
    (doc: { exchanges: QAExchange[]; sessions?: QASession[] }, preserveSession = true) => {
      const normalizedExchanges = (doc.exchanges || []).map((ex) => ({
        ...ex,
        session_id: ex.session_id || 'default'
      }))
      setAllExchanges(normalizedExchanges)

      let nextSessions: QASession[] = doc.sessions ? [...doc.sessions] : []
      if (!nextSessions.length && normalizedExchanges.length) {
        const map = new Map<string, QAExchange[]>()
        for (const ex of normalizedExchanges) {
          const sid = ex.session_id || 'default'
          const list = map.get(sid) || []
          list.push(ex)
          map.set(sid, list)
        }
        nextSessions = Array.from(map.entries()).map(([sid, list]) => ({
          session_id: sid,
          title: list[0].question.slice(0, 36),
          created_at: list[0].created_at,
          updated_at: list[list.length - 1].created_at
        }))
      }
      setSessions(nextSessions)

      if (!preserveSession) {
        if (nextSessions.length > 0) {
          setActiveSessionId(nextSessions[0].session_id)
        } else {
          setActiveSessionId('default')
        }
      }
    },
    []
  )

  const loadHistory = useCallback(
    async (preserveSession = true) => {
      setLoadingHistory(true)
      try {
        const doc = await getPaperQAHistory(slug)
        syncFromDoc(doc, preserveSession)
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载问答历史失败')
      } finally {
        setLoadingHistory(false)
      }
    },
    [slug, syncFromDoc]
  )

  useEffect(() => {
    setActiveJobId(null)
    setPendingQuestion(null)
    setPendingExcerpt(null)
    setError('')
    setHistoryOpen(false)
    setConfirmDeleteId(null)
    void loadHistory(false)
  }, [slug, loadHistory])

  useEffect(() => {
    if (selectedExcerpt) {
      inputRef.current?.focus()
    }
  }, [selectedExcerpt])

  const exchanges = useMemo(
    () =>
      allExchanges.filter(
        (ex) => (ex.session_id || 'default') === activeSessionId
      ),
    [allExchanges, activeSessionId]
  )

  const activeSessionMeta = useMemo(
    () => sessions.find((s) => s.session_id === activeSessionId) || null,
    [sessions, activeSessionId]
  )

  const { projection, cancel, cancelling } = useJobStream(activeJobId, {
    onTerminal: (settled) => {
      setActiveJobId(null)
      setPendingQuestion(null)
      setPendingExcerpt(null)
      if (settled.status === 'failed') {
        setQuestion((draft) => draft || pendingQuestion || '')
        setError(formatFriendlyError(settled.error, '问答执行失败，请重试'))
        return
      }
      if (settled.status === 'cancelled') {
        setError('本次回答已手动停止。')
        return
      }
      void loadHistory(true)
    }
  })

  const isStreaming = Boolean(
    activeJobId && !isTerminalJobStatus(projection.status)
  )

  const scrollToBottom = useCallback((smooth = false) => {
    const el = feedRef.current
    if (!el) return
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({
        top: el.scrollHeight,
        behavior: smooth ? 'smooth' : 'auto'
      })
    } else {
      el.scrollTop = el.scrollHeight
    }
    stickToBottom.current = true
    setShowScrollBottom(false)
  }, [])

  useEffect(() => {
    if (stickToBottom.current) {
      scrollToBottom(false)
    }
  }, [exchanges.length, pendingQuestion, projection.streamedText, projection.toolCalls.length, scrollToBottom])

  const submitQuestion = useCallback(
    async (text: string, excerptOverride?: string | null) => {
      const trimmed = text.trim()
      if (!trimmed || pendingQuestion || isStreaming) return
      const excerptToUse =
        excerptOverride !== undefined ? excerptOverride : selectedExcerpt
      setError('')
      setQuestion('')
      setPendingQuestion(trimmed)
      setPendingExcerpt(excerptToUse || null)
      stickToBottom.current = true
      try {
        const job = await askPaper(slug, {
          question: trimmed,
          model: model || undefined,
          selected_excerpt: excerptToUse || undefined,
          session_id: activeSessionId
        })
        setActiveJobId(job.job_id)
        if (excerptOverride === undefined) onClearExcerpt?.()
      } catch (err) {
        setPendingQuestion(null)
        setPendingExcerpt(null)
        setQuestion((draft) => draft || trimmed)
        setError(err instanceof Error ? err.message : '发起追问失败')
      }
    },
    [slug, model, activeSessionId, pendingQuestion, isStreaming, selectedExcerpt, onClearExcerpt]
  )

  useEffect(() => {
    if (!autoPrompt || autoPrompt.id === lastAutoPromptId.current) return
    if (isStreaming || pendingQuestion) return
    lastAutoPromptId.current = autoPrompt.id
    onConsumeAutoPrompt?.()
    void submitQuestion(autoPrompt.question, autoPrompt.excerpt ?? null)
  }, [autoPrompt, isStreaming, pendingQuestion, onConsumeAutoPrompt, submitQuestion])

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    void submitQuestion(question)
  }

  function handleNewSession() {
    if (isStreaming) return
    const nextId = makeSessionId()
    setActiveSessionId(nextId)
    setHistoryOpen(false)
    setConfirmDeleteId(null)
    setError('')
    inputRef.current?.focus()
  }

  async function handleDeleteSession(targetId: string) {
    setError('')
    try {
      const doc = await clearPaperQAHistory(slug, targetId)
      const deletingActive = targetId === activeSessionId
      syncFromDoc(doc, !deletingActive)
      setConfirmDeleteId(null)
      if (deletingActive && (!doc.sessions || doc.sessions.length === 0)) {
        setActiveSessionId(makeSessionId())
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除对话失败')
    }
  }

  async function handleCopyAnswer(exchangeId: string, text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedId(exchangeId)
      window.setTimeout(() => setCopiedId((prev) => (prev === exchangeId ? null : prev)), 1500)
    } catch {
      setError('当前浏览器不允许自动复制，请手动选择复制。')
    }
  }

  function renderCitations(citations: QACitation[]) {
    if (!citations.length) return null
    return (
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {citations.map((cite) => (
          <button
            key={`${cite.path}:${cite.line_start}-${cite.line_end}`}
            type="button"
            className="inline-flex items-center gap-1 rounded-full border border-moss/30 bg-moss-soft/70 px-2.5 py-0.5 font-mono text-[11px] text-moss transition hover:bg-moss-soft"
            onClick={() =>
              onOpenSource(cite.path, cite.line_start, cite.line_end)
            }
          >
            <FileCode2 size={11} />
            {cite.path}:L{cite.line_start}
            {cite.line_end !== cite.line_start ? `-L${cite.line_end}` : ''}
          </button>
        ))}
      </div>
    )
  }

  return (
    <div className="copilot-root" aria-label="单篇论文伴读问答">
      <div className="copilot-session-bar">
        <div className="relative min-w-0 flex-1">
          <button
            type="button"
            className="copilot-session-trigger"
            aria-expanded={historyOpen}
            aria-label="切换历史对话"
            onClick={() => {
              setHistoryOpen((prev) => !prev)
              setConfirmDeleteId(null)
            }}
          >
            <History size={13} className="flex-none text-moss" />
            <span className="truncate">
              {activeSessionMeta?.title || '新对话'}
            </span>
            {sessions.length > 0 && (
              <span className="copilot-session-count">{sessions.length}</span>
            )}
            <ChevronDown size={12} className="flex-none text-muted" />
          </button>

          {historyOpen && (
            <div className="copilot-session-menu" role="menu" aria-label="历史对话列表">
              <div className="flex items-center justify-between border-b border-line px-3 py-2 text-[11px] text-muted">
                <span>历史对话</span>
                <span>{sessions.length} 个会话</span>
              </div>
              <div className="max-h-60 overflow-y-auto py-1">
                {sessions.length === 0 ? (
                  <p className="px-3 py-3 text-xs text-muted">暂无历史对话</p>
                ) : (
                  sessions.map((s) => {
                    const count = allExchanges.filter(
                      (ex) => (ex.session_id || 'default') === s.session_id
                    ).length
                    const isActive = s.session_id === activeSessionId
                    return (
                      <div
                        key={s.session_id}
                        className={`copilot-session-item ${isActive ? 'is-active' : ''}`}
                      >
                        <button
                          type="button"
                          className="min-w-0 flex-1 text-left"
                          onClick={() => {
                            setActiveSessionId(s.session_id)
                            setHistoryOpen(false)
                            setConfirmDeleteId(null)
                          }}
                        >
                          <div className="truncate text-xs font-medium text-ink">
                            {s.title}
                          </div>
                          <div className="mt-0.5 text-[10px] text-muted">
                            {count} 轮问答
                          </div>
                        </button>
                        {confirmDeleteId === s.session_id ? (
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              className="rounded bg-error px-1.5 py-0.5 text-[10px] text-white"
                              onClick={() => void handleDeleteSession(s.session_id)}
                            >
                              删除
                            </button>
                            <button
                              type="button"
                              className="rounded border border-line px-1.5 py-0.5 text-[10px] text-body"
                              onClick={() => setConfirmDeleteId(null)}
                            >
                              取消
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="flex-none rounded p-1 text-muted hover:bg-fog hover:text-error"
                            aria-label={`删除对话 ${s.title}`}
                            disabled={isStreaming}
                            onClick={() => setConfirmDeleteId(s.session_id)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </div>
                    )
                  })
                )}
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          className="copilot-new-chat-btn"
          disabled={isStreaming}
          onClick={handleNewSession}
          title="新建对话"
        >
          <Plus size={13} />
          <span>新对话</span>
        </button>
      </div>

      {error && (
        <p role="alert" className="alert-error mx-3 mt-2 text-xs">
          {error}
        </p>
      )}

      <div className="relative min-h-0 flex-1">
        <div
          ref={feedRef}
          className="copilot-feed"
          onScroll={() => {
            const el = feedRef.current
            if (!el) return
            const distance = el.scrollHeight - el.scrollTop - el.clientHeight
            const atBottom = distance < 48
            stickToBottom.current = atBottom
            setShowScrollBottom(!atBottom && exchanges.length > 0)
          }}
        >
          {loadingHistory ? (
            <div className="flex items-center gap-2 py-8 text-xs text-muted">
              <Loader2 size={13} className="animate-spin" />
              正在读取历史对话…
            </div>
          ) : exchanges.length === 0 && !pendingQuestion ? (
            <div className="copilot-empty">
              <div className="copilot-empty-icon">
                <Sparkles size={18} />
              </div>
              <h3>关于这篇论文，尽管提问</h3>
              <p>
                基于原文和图表回答，附出处。也可以选中摘要或 PDF 里的文字追问。
              </p>
              <div className="mt-4 space-y-2">
                {QUICK_PROMPTS.map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    className="copilot-starter-btn"
                    title={item.prompt}
                    onClick={() => void submitQuestion(item.prompt)}
                  >
                    <item.icon size={17} className="shrink-0 text-moss" />
                    <span className="flex-1 font-medium text-ink">{item.label}</span>
                    <ChevronRight size={15} className="shrink-0 text-muted" />
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {exchanges.map((item) => {
            const toolCalls: ReducedToolCall[] = item.tool_history.map(
              (tc, idx) => ({
                toolCallId: `${item.exchange_id}-tc-${idx}`,
                step: tc.step,
                name: tc.name,
                arguments: tc.arguments,
                status: 'done',
                outputChars: tc.output_chars
              })
            )
            return (
              <div key={item.exchange_id} className="copilot-turn">
                <div className="copilot-user-row">
                  <div className="copilot-user-bubble">
                    <p>{item.question}</p>
                    {item.selected_excerpt && (
                      <blockquote className="copilot-excerpt-quote">
                        “{item.selected_excerpt.slice(0, 160)}
                        {item.selected_excerpt.length > 160 ? '…' : ''}”
                      </blockquote>
                    )}
                  </div>
                </div>

                <div className="copilot-assistant-block">
                  {item.model && (
                    <p className="mb-1 break-all text-[11px] font-medium text-muted">
                      {item.model}
                    </p>
                  )}
                  <ToolTraceGroup
                    calls={toolCalls}
                    onOpenSource={onOpenSource}
                  />
                  <div className="copilot-markdown">
                    <MarkdownView markdown={item.answer} slug={slug} compact />
                  </div>
                  {renderCitations(item.citations)}

                  <div className="copilot-actions-bar">
                    <div className="flex flex-wrap items-center gap-1">
                      <button
                        type="button"
                        className="copilot-action-btn"
                        onClick={() =>
                          void handleCopyAnswer(item.exchange_id, item.answer)
                        }
                      >
                        {copiedId === item.exchange_id ? (
                          <Check size={11} className="text-moss" />
                        ) : (
                          <Copy size={11} />
                        )}
                        {copiedId === item.exchange_id ? '已复制' : '复制'}
                      </button>
                      <button
                        type="button"
                        className="copilot-action-btn"
                        disabled={isStreaming}
                        onClick={() =>
                          void submitQuestion(
                            item.question,
                            item.selected_excerpt ?? null
                          )
                        }
                      >
                        <RotateCcw size={11} />
                        重试
                      </button>
                      {onAppendToSummary && (
                        <button
                          type="button"
                          className="copilot-action-btn is-accent"
                          disabled={appendedIds.has(item.exchange_id)}
                          onClick={() => {
                            onAppendToSummary(item)
                            setAppendedIds((prev) =>
                              new Set(prev).add(item.exchange_id)
                            )
                          }}
                        >
                          <MessageSquarePlus size={11} />
                          {appendedIds.has(item.exchange_id)
                            ? '已追加到草稿'
                            : '追加到摘要'}
                        </button>
                      )}
                    </div>
                    {item.usage.total_tokens > 0 && (
                      <span className="text-[10px] text-muted">
                        {item.usage.total_tokens.toLocaleString()} tokens
                      </span>
                    )}
                  </div>
                </div>
              </div>
            )
          })}

          {pendingQuestion && (
            <div className="copilot-turn" aria-live="polite">
              <div className="copilot-user-row">
                <div className="copilot-user-bubble">
                  <p>{pendingQuestion}</p>
                  {pendingExcerpt && (
                    <blockquote className="copilot-excerpt-quote">
                      “{pendingExcerpt.slice(0, 160)}
                      {pendingExcerpt.length > 160 ? '…' : ''}”
                    </blockquote>
                  )}
                </div>
              </div>

              <div className="copilot-assistant-block is-streaming">
                <div className="flex items-center justify-between gap-2">
                  <ToolTraceGroup
                    calls={projection.toolCalls}
                    streaming
                    onOpenSource={onOpenSource}
                  />
                  <button
                    type="button"
                    className="inline-flex flex-none items-center gap-1 rounded-full border border-error-line bg-error-soft px-2.5 py-0.5 text-[11px] text-error hover:opacity-90"
                    disabled={cancelling}
                    onClick={() => void cancel()}
                  >
                    <Square size={9} />
                    {cancelling ? '停止中…' : '停止'}
                  </button>
                </div>

                {projection.streamedText ? (
                  <div className="copilot-markdown mt-1">
                    <MarkdownView
                      markdown={projection.streamedText}
                      slug={slug}
                      compact
                    />
                  </div>
                ) : (
                  <p className="mt-1.5 flex items-center gap-2 text-xs text-body">
                    <Loader2 size={12} className="animate-spin text-moss" />
                    {projection.progress ||
                      (projection.thinkingStep
                        ? `正在检索与思考（第 ${projection.thinkingStep} 步）…`
                        : '正在阅读论文原文…')}
                  </p>
                )}
              </div>
            </div>
          )}
        </div>

        {showScrollBottom && (
          <button
            type="button"
            className="copilot-scroll-bottom"
            aria-label="滚动到底部"
            onClick={() => scrollToBottom(true)}
          >
            <ArrowDown size={13} />
          </button>
        )}
      </div>

      <form onSubmit={handleSubmit} className="copilot-composer">
        {selectedExcerpt && (
          <div className="copilot-selected-chip">
            <span className="line-clamp-2">
              引用片段：“{selectedExcerpt.slice(0, 120)}
              {selectedExcerpt.length > 120 ? '…' : ''}”
            </span>
            {onClearExcerpt && (
              <button
                type="button"
                aria-label="清除引用片段"
                className="flex-none rounded p-0.5 text-muted hover:text-ink"
                onClick={onClearExcerpt}
              >
                <X size={12} />
              </button>
            )}
          </div>
        )}
        <Suspense fallback={<span className="px-2 py-1 text-xs text-muted">{model || '默认模型'}</span>}>
          <ModelPicker
            value={model}
            disabled={isStreaming || !!pendingQuestion}
            onChange={(value) => {
              writeStored(modelKey, value)
              setPreference({ key: modelKey, value })
            }}
          />
        </Suspense>
        <div className="copilot-input-shell">
          <textarea
            ref={inputRef}
            aria-label="向这篇论文提问"
            rows={2}
            className="copilot-textarea"
            placeholder="输入想核查的问题…（Enter 发送，Shift+Enter 换行）"
            value={question}
            disabled={isStreaming}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void submitQuestion(question)
              }
            }}
          />
          <button
            type="submit"
            className="copilot-send-btn"
            aria-label="提问"
            disabled={isStreaming || !!pendingQuestion || !question.trim()}
          >
            <Send size={13} />
          </button>
        </div>
      </form>
    </div>
  )
}
