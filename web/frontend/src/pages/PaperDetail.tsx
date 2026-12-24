import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  Check,
  Columns2,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  FileText,
  GitBranch,
  Info,
  Link2,
  List,
  Maximize2,
  MessageSquare,
  Minimize2,
  MoreHorizontal,
  PanelLeftOpen,
  RefreshCw,
  Save,
  Send,
  Sparkles,
  Square
} from 'lucide-react'
import { toast } from 'sonner'
import { Group, Panel, Separator } from 'react-resizable-panels'
import {
  fetchPaper,
  getPaper,
  getPaperEgoGraph,
  getPaperLineage,
  LintFinding,
  listJobs,
  markMetaReviewed,
  markPriorWorksReviewed,
  PaperDetail as Detail,
  PaperEgoGraph,
  PaperLineage,
  PaperMetaEdits,
  PriorWorksPayload,
  QAExchange,
  startIngest,
  updateMeta,
  updatePriorWorks,
  updateSummary
} from '../api/client'
import AssistantWorkspace, {
  AssistantMode
} from '../components/AssistantWorkspace'
import Dialog from '../components/Dialog'
import LineageMiniGraph from '../components/LineageMiniGraph'
import MarkdownView from '../components/MarkdownView'
import PaperCopilotPanel, {
  AutoPromptRequest
} from '../components/PaperCopilotPanel'
import PaperInfoDrawer, { PaperInfoTab } from '../components/PaperInfoDrawer'
import PdfViewer from '../components/PdfViewer'
import PriorWorksView from '../components/PriorWorksView'
import ReadButton from '../components/ReadButton'
import ReadingProgress from '../components/ReadingProgress'
import ReadingOutline from '../components/ReadingOutline'
import SelectionPopover from '../components/SelectionPopover'
import SourceSnippetModal from '../components/SourceSnippetModal'
import ToolCallCard from '../components/ToolCallCard'
import {
  useNavigationGuard,
  useUnsavedChanges
} from '../context/NavigationGuard'
import { useJobStream } from '../hooks/useJobStream'
import useMediaQuery from '../hooks/useMediaQuery'
import useScrollMemory from '../hooks/useScrollMemory'
import { isTerminalJobStatus } from '../utils/jobEventReducer'
import {
  contentFingerprint,
  readingHeadings,
  readingMarkdown
} from '../utils/reading'
import { readStored, writeStored } from '../utils/storage'

type Props = {
  slug: string | null
  refreshKey?: number
  onChanged: () => void
  onOpenPaper?: (slug: string) => void
  onOpenPublish?: (slug: string) => void
  onTogglePaperDrawer?: () => void
  onBackToLibrary?: () => void
  onOpenActivity?: () => void
  activeTaskCount?: number
}

type Drafts = {
  summary: string
  meta: PaperMetaEdits
  prior: PriorWorksPayload | null
}

const initialDrafts = (paper: Detail): Drafts => ({
  summary: paper.summary,
  meta: {
    title: paper.meta.title,
    authors: paper.meta.authors,
    abstract: paper.meta.abstract,
    year: paper.meta.year,
    venue: paper.meta.venue,
    arxiv_id: paper.meta.arxiv_id,
    url:
      paper.meta.url ||
      (paper.meta.arxiv_id
        ? `https://arxiv.org/abs/${paper.meta.arxiv_id}`
        : ''),
    code_url: paper.meta.code_url || '',
    tags: paper.meta.tags
  },
  prior: paper.prior_works
})

export default function PaperDetail(props: Props) {
  if (!props.slug)
    return (
      <div className="reader-welcome">
        <div className="reader-welcome-icon">
          <BookOpen size={30} strokeWidth={1.2} />
        </div>
        <p className="eyebrow">A SPACE TO THINK</p>
        <h2>留一点时间，认真读。</h2>
        <p>选择一篇论文，开始阅读、整理与核验。</p>
        <span>论文摘要 · 前作分析 · 创新范式</span>
      </div>
    )
  return (
    <PaperReader
      key={`${props.slug}.${props.refreshKey || 0}`}
      {...props}
      slug={props.slug}
    />
  )
}

function PaperReader({
  slug,
  onChanged,
  onOpenPaper,
  onOpenPublish,
  onTogglePaperDrawer,
  onBackToLibrary,
  onOpenActivity,
  activeTaskCount = 0
}: Props & { slug: string }) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [lineage, setLineage] = useState<PaperLineage | null>(null)
  const [egoGraph, setEgoGraph] = useState<PaperEgoGraph | null>(null)
  const [ingestingIds, setIngestingIds] = useState<Set<string>>(() => new Set())
  const [submittedIds, setSubmittedIds] = useState<Set<string>>(() => new Set())
  const [drafts, setDrafts] = useState<Drafts | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [summaryEditing, setSummaryEditing] = useState(false)
  const [metaEditing, setMetaEditing] = useState(false)
  const [priorEditing, setPriorEditing] = useState(false)

  // Reading & workspace presentation state
  const [viewMode, setViewMode] = useState<
    'overview' | 'pdf' | 'split' | 'lineage'
  >('overview')
  const [outlineOpen, setOutlineOpen] = useState(true)
  const [outlinePopover, setOutlinePopover] = useState(false)
  const [infoOpen, setInfoOpen] = useState(false)
  const [infoTab, setInfoTab] = useState<PaperInfoTab>('analysis')
  const [assistantOpen, setAssistantOpen] = useState(false)
  const [assistantMode, setAssistantMode] = useState<AssistantMode>(() => {
    const stored = readStored<string>('paper-wiki.assistant-mode', 'dock-right')
    if (
      stored === 'dock-right' ||
      stored === 'dock-left' ||
      stored === 'floating'
    ) {
      return stored
    }
    return 'dock-right'
  })
  const [moreMenuOpen, setMoreMenuOpen] = useState(false)
  const [copiedBibtex, setCopiedBibtex] = useState(false)
  const [focused, setFocused] = useState(false)
  const [regenerateConfirm, setRegenerateConfirm] = useState(false)
  const [regenerateMode, setRegenerateMode] = useState<'agent' | 'workflow'>(
    'agent'
  )
  const [activeRegenJobId, setActiveRegenJobId] = useState<string | null>(null)
  const [selectedExcerpt, setSelectedExcerpt] = useState<string | null>(null)
  const [autoPrompt, setAutoPrompt] = useState<AutoPromptRequest | null>(null)
  const [sourceModalTarget, setSourceModalTarget] = useState<{
    path: string
    lineStart: number
    lineEnd?: number
  } | null>(null)
  const [loadVersion, setLoadVersion] = useState(0)

  const isWideOutline = useMediaQuery('(min-width: 1280px)')
  const narrowReader = useMediaQuery('(max-width: 959px)')
  const isDockedAssistant = assistantOpen && !narrowReader &&
    (assistantMode === 'dock-right' || assistantMode === 'dock-left')
  const reader = useRef<HTMLDivElement>(null)
  const outlineButton = useRef<HTMLDivElement>(null)
  useEffect(() => {
    setOutlinePopover(false)
  }, [viewMode, isWideOutline, assistantOpen, summaryEditing])

  useEffect(() => {
    if (!outlinePopover) return
    const dismiss = (event: PointerEvent) => {
      if (!outlineButton.current?.contains(event.target as Node)) setOutlinePopover(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOutlinePopover(false)
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
    }
  }, [outlinePopover])
  const mounted = useRef(true)
  const actionLock = useRef(false)
  const state = useRef({ detail, drafts })
  state.current = { detail, drafts }
  const { request } = useNavigationGuard()

  const dirty = Boolean(
    detail &&
    drafts &&
    JSON.stringify(initialDrafts(detail)) !== JSON.stringify(drafts)
  )

  useEffect(() => {
    if (!moreMenuOpen) return
    const onPointerDown = (e: MouseEvent) => {
      if (!(e.target as HTMLElement | null)?.closest('.reader-more-wrap')) {
        setMoreMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    return () => document.removeEventListener('mousedown', onPointerDown)
  }, [moreMenuOpen])

  useEffect(() => {
    if (!infoOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setInfoOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [infoOpen])

  useEffect(() => {
    let cancelled = false
    void getPaperLineage(slug)
      .then((res) => {
        if (!cancelled) setLineage(res)
      })
      .catch(() => {
        if (!cancelled) setLineage(null)
      })
    void getPaperEgoGraph(slug)
      .then((res) => {
        if (!cancelled) setEgoGraph(res)
      })
      .catch(() => {
        if (!cancelled) setEgoGraph(null)
      })
    return () => {
      cancelled = true
    }
  }, [slug, loadVersion])

  async function handleQuickIngestPrior(arxivId: string) {
    if (ingestingIds.has(arxivId) || submittedIds.has(arxivId)) return
    setIngestingIds((prev) => new Set(prev).add(arxivId))
    setError('')
    try {
      await fetchPaper(arxivId, { andIngest: true, mode: 'agent' })
      setSubmittedIds((prev) => new Set(prev).add(arxivId))
      setNotice(
        `已提交 arXiv:${arxivId} 入库与摘要生成任务，可在右上角任务中心查看进度。`
      )
    } catch (err) {
      setError(
        err instanceof Error ? err.message : `提交 ${arxivId} 入库失败`
      )
    } finally {
      setIngestingIds((prev) => {
        const next = new Set(prev)
        next.delete(arxivId)
        return next
      })
    }
  }

  useEffect(() => {
    let cancelled = false
    mounted.current = true
    setLoading(true)
    setError('')
    void getPaper(slug)
      .then((paper) => {
        if (cancelled) return
        setDetail(paper)
        const recovered = readStored<{
          version: string
          drafts: Drafts
        } | null>(`paper-wiki.draft.${slug}`, null, true)
        if (recovered && recovered.version === paper.updated_at) {
          setDrafts(recovered.drafts)
          setSummaryEditing(recovered.drafts.summary !== paper.summary)
          if (
            JSON.stringify(recovered.drafts.prior) !==
            JSON.stringify(paper.prior_works)
          ) {
            setInfoOpen(true)
            setInfoTab('analysis')
            setPriorEditing(true)
          } else if (
            JSON.stringify(recovered.drafts.meta) !==
            JSON.stringify(initialDrafts(paper).meta)
          ) {
            setInfoOpen(true)
            setInfoTab('review')
            setMetaEditing(true)
          }
          setNotice('已恢复这篇论文的未保存草稿。')
        } else {
          setDrafts(initialDrafts(paper))
          if (recovered)
            setNotice(
              '检测到旧版草稿。可先下载草稿备份，再根据最新内容编辑。'
            )
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
      mounted.current = false
    }
  }, [slug, loadVersion])

  useEffect(() => {
    if (dirty && detail && drafts)
      writeStored(
        `paper-wiki.draft.${slug}`,
        { version: detail.updated_at, drafts },
        true
      )
  }, [slug, dirty, detail, drafts])

  const accept = useCallback((next: Detail) => {
    if (mounted.current) setDetail(next)
    state.current.detail = next
  }, [])

  const discard = useCallback(() => {
    const current = state.current.detail
    if (current) {
      const next = initialDrafts(current)
      setDrafts(next)
      state.current.drafts = next
    }
    try {
      sessionStorage.removeItem(`paper-wiki.draft.${slug}`)
    } catch {
      /* optional storage */
    }
    setSummaryEditing(false)
    setMetaEditing(false)
    setPriorEditing(false)
  }, [slug])

  const save = useCallback(async () => {
    if (actionLock.current) throw new Error('操作进行中，请稍后再保存')
    let { detail: paper, drafts: current } = state.current
    if (!paper || !current) throw new Error('论文尚未加载')
    if (!current.meta.title.trim()) throw new Error('论文标题不能为空')
    if (
      current.meta.year !== null &&
      (!Number.isInteger(current.meta.year) ||
        current.meta.year < 1900 ||
        current.meta.year > new Date().getFullYear() + 1)
    )
      throw new Error('请输入有效的论文年份')
    actionLock.current = true
    setBusy(true)
    setError('')
    try {
      if (
        JSON.stringify(initialDrafts(paper).meta) !==
        JSON.stringify(current.meta)
      ) {
        paper = await updateMeta(slug, paper.updated_at, current.meta)
        accept(paper)
      }
      if (current.summary !== paper.summary) {
        paper = await updateSummary(slug, paper.updated_at, current.summary)
        accept(paper)
      }
      if (
        JSON.stringify(current.prior) !== JSON.stringify(paper.prior_works) &&
        current.prior
      ) {
        paper = await updatePriorWorks(slug, paper.updated_at, current.prior)
        accept(paper)
      }
      const next = initialDrafts(paper)
      state.current.drafts = next
      if (mounted.current) {
        setDrafts(next)
        setSummaryEditing(false)
        setMetaEditing(false)
        setPriorEditing(false)
        setNotice('修改已保存。人工核验状态保持不变。')
      }
      try {
        sessionStorage.removeItem(`paper-wiki.draft.${slug}`)
      } catch {
        /* optional storage */
      }
      onChanged()
    } finally {
      actionLock.current = false
      if (mounted.current) setBusy(false)
    }
  }, [slug, onChanged, accept])

  useUnsavedChanges({ dirty, save, discard })

  async function run(action: () => Promise<void>) {
    setError('')
    setNotice('')
    try {
      await action()
    } catch (err) {
      if (mounted.current)
        setError(err instanceof Error ? err.message : '操作失败，草稿已保留')
    }
  }

  const markdown = useMemo(
    () => (detail ? readingMarkdown(detail.summary, detail.meta.title) : ''),
    [detail?.summary, detail?.meta.title]
  )
  const headings = useMemo(() => readingHeadings(markdown), [markdown])

  useScrollMemory(
    reader,
    `paper-wiki.reading.${slug}.${contentFingerprint(markdown)}`,
    Boolean(detail) && !loading && !summaryEditing && (viewMode === 'overview' || viewMode === 'split'),
    isDockedAssistant ? `${viewMode}:${assistantMode}` : viewMode
  )

  function downloadDraft(recovered = false) {
    const saved = readStored<{ drafts: Drafts } | null>(
      `paper-wiki.draft.${slug}`,
      null,
      true
    )
    const blob = new Blob(
      [JSON.stringify(recovered ? saved?.drafts || drafts : drafts, null, 2)],
      { type: 'application/json' }
    )
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${slug}-draft.json`
    link.click()
    URL.revokeObjectURL(url)
  }

  async function toggleRead() {
    if (!detail || actionLock.current) return
    actionLock.current = true
    setBusy(true)
    try {
      const next = await updateMeta(slug, detail.updated_at, {
        is_read: !detail.meta.is_read
      })
      if (state.current.detail === detail) accept(next)
      toast.success(next.meta.is_read ? '已标为已读' : '已标为未读')
      onChanged()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '阅读状态保存失败')
    } finally {
      actionLock.current = false
      if (mounted.current) setBusy(false)
    }
  }

  async function verify(prior: boolean) {
    if (!detail || dirty || actionLock.current) return
    actionLock.current = true
    setBusy(true)
    try {
      const next = await (prior ? markPriorWorksReviewed : markMetaReviewed)(
        slug,
        detail.updated_at
      )
      accept(next)
      setNotice(
        prior
          ? '前作分析已标记为人工核验通过。'
          : '元信息与论文摘要已标记为人工核验通过。'
      )
      onChanged()
    } finally {
      actionLock.current = false
      if (mounted.current) setBusy(false)
    }
  }

  const regenStream = useJobStream(activeRegenJobId, {
    onTerminal: (settled) => {
      setActiveRegenJobId(null)
      actionLock.current = false
      if (mounted.current) setBusy(false)
      if (settled.status === 'failed') {
        if (mounted.current)
          setError(settled.error || '生成失败，原笔记仍可阅读')
        return
      }
      if (settled.status === 'cancelled') {
        if (mounted.current) setNotice('已停止重新生成，原笔记保持不变。')
        return
      }
      void getPaper(slug)
        .then((next) => {
          if (mounted.current) {
            accept(next)
            setDrafts(initialDrafts(next))
            setNotice('论文摘要已更新，新内容需要重新核验。')
          }
          onChanged()
        })
        .catch((err) => {
          if (mounted.current)
            setError(
              err instanceof Error ? err.message : '重新加载论文失败'
            )
        })
    }
  })

  async function regenerate() {
    if (actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setRegenerateConfirm(false)
    try {
      const jobs = await listJobs({ slug, limit: 20 })
      const running = jobs.find(
        (job) =>
          ['pending', 'running'].includes(job.status) &&
          job.target
            .split(',')
            .some((target) =>
              ['summary', 'ingest', 'fetch_and_ingest'].includes(target)
            )
      )
      const job =
        running ||
        (await startIngest(
          slug,
          ['summary'],
          true,
          detail?.updated_at,
          regenerateMode
        ))
      setNotice('摘要正在重新生成，下方可实时查看检索进度或随时停止。')
      setActiveRegenJobId(job.job_id)
    } catch (err) {
      actionLock.current = false
      if (mounted.current) setBusy(false)
      throw err
    }
  }

  const handleSelectionAsk = useCallback((text: string) => {
    setSelectedExcerpt(text.slice(0, 800))
    setAssistantOpen(true)
  }, [])

  const handleSelectionExplain = useCallback((text: string) => {
    setAssistantOpen(true)
    setAutoPrompt({
      id: Date.now(),
      question:
        '请结合论文上下文，用通俗清晰的语言解释这段内容，并说明它在整篇论文中的作用。',
      excerpt: text.slice(0, 800)
    })
  }, [])

  function handleAppendQA(exchange: QAExchange) {
    setDrafts((prev) => {
      if (!prev) return prev
      const citeList = exchange.citations
        .map(
          (c) =>
            `\`${c.path}:L${c.line_start}${c.line_end !== c.line_start ? `-L${c.line_end}` : ''}\``
        )
        .join('、')
      const block =
        `\n\n### 伴读追问：${exchange.question}\n\n${exchange.answer}` +
        (citeList ? `\n\n> 原文依据：${citeList}` : '')
      return { ...prev, summary: `${prev.summary.trimEnd()}${block}\n` }
    })
    setNotice('已将问答结果追加到笔记草稿，请记得点击“保存修改”。')
  }

  function buildBibtex(paper: Detail): string {
    const firstAuthor = (paper.meta.authors[0] || 'paper')
      .split(/\s+/)
      .slice(-1)[0]
      .replace(/[^A-Za-z0-9]/g, '')
      .toLowerCase()
    const year = paper.meta.year || new Date().getFullYear()
    const key = `${firstAuthor || 'paper'}${year}${paper.slug.replace(/[^A-Za-z0-9]/g, '')}`
    const authors = paper.meta.authors.join(' and ') || 'Unknown'
    const lines = [
      `@article{${key},`,
      `  title={${paper.meta.title}},`,
      `  author={${authors}},`,
      `  year={${year}},`
    ]
    if (paper.meta.arxiv_id) {
      lines.push(`  eprint={${paper.meta.arxiv_id}},`)
      lines.push(`  archivePrefix={arXiv},`)
    }
    if (paper.meta.venue) lines.push(`  journal={${paper.meta.venue}},`)
    if (paper.meta.url) lines.push(`  url={${paper.meta.url}},`)
    lines.push('}')
    return lines.join('\n')
  }

  async function copyBibtex() {
    if (!detail) return
    const text = buildBibtex(detail)
    try {
      await navigator.clipboard.writeText(text)
      setCopiedBibtex(true)
      window.setTimeout(() => setCopiedBibtex(false), 2000)
    } catch {
      setNotice('当前浏览器不允许自动复制，请检查剪贴板权限。')
    }
  }

  function openInfoPanel(tab: PaperInfoTab) {
    setInfoTab(tab)
    setInfoOpen(true)
  }

  function handleLintAction(finding: LintFinding) {
    if (finding.action_target === 'summary') {
      setSummaryEditing(true)
    } else if (finding.action_target === 'meta') {
      openInfoPanel('review')
      setMetaEditing(true)
    } else if (finding.action_target === 'prior_works') {
      openInfoPanel('analysis')
    } else if (finding.action_target === 'source' && finding.source_hint) {
      setSourceModalTarget({
        path: finding.source_hint.path,
        lineStart: finding.source_hint.line_start,
        lineEnd: finding.source_hint.line_end ?? undefined
      })
    }
  }

  if (loading)
    return (
      <section className="paper-reader" aria-label="论文阅读区">
        <header className="reader-topbar">
          <div className="reader-topbar-left">
            {onTogglePaperDrawer && (
              <button
                type="button"
                className="topbar-pill-btn"
                aria-label="切换论文"
                onClick={onTogglePaperDrawer}
              >
                <PanelLeftOpen size={14} />
                <span className="hidden md:inline">论文列表</span>
              </button>
            )}
          </div>
          <div className="reader-topbar-center text-xs text-muted">
            正在加载论文…
          </div>
          <div className="reader-topbar-right" />
        </header>
        <div className="p-8" aria-label="加载论文中">
          <div className="loading-skeleton mb-5 h-12" />
          <div className="loading-skeleton h-72" />
        </div>
      </section>
    )

  if (!detail || !drafts)
    return (
      <section className="paper-reader" aria-label="论文阅读区">
        <header className="reader-topbar">
          <div className="reader-topbar-left">
            {onTogglePaperDrawer && (
              <button
                type="button"
                className="topbar-pill-btn"
                aria-label="切换论文"
                onClick={onTogglePaperDrawer}
              >
                <PanelLeftOpen size={14} />
                <span className="hidden md:inline">论文列表</span>
              </button>
            )}
          </div>
          <div className="reader-topbar-center" />
          <div className="reader-topbar-right" />
        </header>
        <div className="m-6">
          <p role="alert" className="alert-error">
            {error || '没有找到这篇论文。'}
          </p>
          <button
            className="action-button mt-4"
            onClick={() => setLoadVersion((v) => v + 1)}
          >
            重新加载
          </button>
        </div>
      </section>
    )

  function setMeta(patch: Partial<PaperMetaEdits>) {
    setDrafts((prev) => prev && { ...prev, meta: { ...prev.meta, ...patch } })
  }

  const lintCount = detail.lint?.findings.length ?? 0
  const infoBadgeCount = lintCount + (!detail.meta.reviewed ? 1 : 0)
  const canDockOutline = viewMode === 'overview' && !summaryEditing &&
    isWideOutline && headings.length > 0 && !isDockedAssistant
  const showStickyOutline = canDockOutline && outlineOpen
  const showOutline = canDockOutline ? outlineOpen : outlinePopover

  const scrollableArticleHero = (
    <header className="article-hero">
      <div className="reader-meta">
        <div className="flex flex-wrap items-center gap-2">
          <span>
            {detail.meta.venue || 'arXiv'}
            {detail.meta.year ? ` · ${detail.meta.year}` : ''}
          </span>
          <ReadButton
            title={detail.meta.title}
            read={!!detail.meta.is_read}
            disabled={busy}
            onClick={() => void toggleRead()}
          />
          {Boolean(detail.sci_pattern?.primary_pattern) && (
            <button
              type="button"
              className="badge badge-pattern cursor-pointer"
              onClick={() => openInfoPanel('analysis')}
              title="查看前作与创新范式"
            >
              {String(
                detail.sci_pattern?.primary_pattern_name ||
                  detail.sci_pattern?.primary_pattern
              )}
            </button>
          )}
        </div>
        <div className="flex items-center gap-2">
          {detail.lint && (
            <button
              type="button"
              className="paper-pill"
              onClick={() => openInfoPanel('review')}
              title="查看自动质检红旗报告"
            >
              Lint {detail.lint.score}
              {lintCount > 0 ? ` · ${lintCount} 项待核` : ' · 通过'}
            </button>
          )}
          <button
            type="button"
            className={`text-[11px] hover:underline ${
              detail.meta.reviewed ? 'font-medium text-moss' : 'text-muted'
            }`}
            onClick={() => openInfoPanel('review')}
          >
            {detail.meta.reviewed ? '已人工核验' : '待人工核验'}
          </button>
        </div>
      </div>

      <h1>{detail.meta.title}</h1>
      <p className="reader-authors">
        {detail.meta.authors.join(', ') || slug}
      </p>

      <div className="paper-action-pills">
        {(detail.meta.arxiv_id || detail.meta.url) && (
          <a
            className="paper-pill"
            href={
              detail.meta.url ||
              `https://arxiv.org/abs/${detail.meta.arxiv_id}`
            }
            target="_blank"
            rel="noreferrer"
          >
            arXiv:{detail.meta.arxiv_id || slug}
            <ExternalLink size={11} />
          </a>
        )}
        <button
          type="button"
          className="paper-pill"
          onClick={() => void copyBibtex()}
        >
          {copiedBibtex ? (
            <Check size={11} className="text-moss" />
          ) : (
            <Copy size={11} />
          )}
          {copiedBibtex ? '已复制 BibTeX' : '复制 BibTeX'}
        </button>
        {detail.has_pdf && (
          <button
            type="button"
            className="paper-pill"
            onClick={() => {
              setSummaryEditing(false)
              setViewMode(viewMode === 'pdf' ? 'overview' : 'pdf')
            }}
          >
            <FileText size={11} />
            阅读原论文 PDF
          </button>
        )}
        {detail.meta.code_url && (
          <a
            className="paper-pill"
            href={detail.meta.code_url}
            target="_blank"
            rel="noreferrer"
          >
            代码仓库 <ExternalLink size={11} />
          </a>
        )}
      </div>
    </header>
  )

  const overviewReadingPane = (
    <div className="overview-body-wrap">
      {showStickyOutline && (
        <aside className="outline-rail">
          <ReadingOutline
            headings={headings}
            containerRef={reader}
            mode="sticky"
          />
        </aside>
      )}
      <div
        ref={reader}
        className="reading-scroll"
        tabIndex={0}
        aria-label="摘要正文"
      >
        {!summaryEditing && <ReadingProgress reader={reader} />}
        <div className="reading-document">
          {scrollableArticleHero}
          {summaryEditing ? (
            <div className="mt-4">
              <label className="field-label" htmlFor="summary-editor">
                论文摘要 Markdown
              </label>
              <textarea
                id="summary-editor"
                className="editor min-h-[65vh]"
                disabled={busy}
                value={drafts.summary}
                onChange={(e) =>
                  setDrafts({ ...drafts, summary: e.target.value })
                }
              />
            </div>
          ) : (
            <>
              {!drafts.summary.trim() && !activeRegenJobId ? (
                <div className="empty-state my-8">
                  <Sparkles size={24} className="mx-auto mb-3 text-moss" />
                  <h3>这篇论文尚未生成摘要</h3>
                  <p className="mt-2 text-sm text-body">
                    源码与确定性资产已就绪，你可以立即生成摘要，或打开「AI 伴读」直接检索原文。
                  </p>
                  <button
                    type="button"
                    className="button-primary mt-5 h-9"
                    disabled={busy}
                    onClick={() => setRegenerateConfirm(true)}
                  >
                    <Sparkles size={14} />
                    立即生成摘要
                  </button>
                </div>
              ) : (
                <MarkdownView
                  markdown={readingMarkdown(drafts.summary, detail.meta.title)}
                  slug={slug}
                />
              )}
              <footer className="reading-footer">
                <button
                  type="button"
                  className="action-button text-moss"
                  disabled={busy}
                  onClick={() => void toggleRead()}
                >
                  <Check size={15} />
                  {detail.meta.is_read ? '已读，改为未读' : '读完了，标为已读'}
                </button>
                <div className="flex flex-wrap items-center gap-4">
                  <button
                    type="button"
                    className="text-link"
                    onClick={() => setAssistantOpen(true)}
                  >
                    <MessageSquare size={13} />
                    打开 AI 伴读
                  </button>
                  <button
                    type="button"
                    className="text-link"
                    onClick={() => request(() => setRegenerateConfirm(true))}
                    disabled={busy}
                  >
                    <RefreshCw size={13} />
                    重新生成摘要
                  </button>
                </div>
              </footer>
            </>
          )}
        </div>
        <SelectionPopover
          containerRef={reader}
          disabled={summaryEditing}
          onAsk={handleSelectionAsk}
          onExplain={handleSelectionExplain}
        />
      </div>
    </div>
  )

  const pdfViewNode = (
    <PdfViewer
      slug={slug}
      title={detail.meta.title}
      hasPdf={Boolean(detail.has_pdf)}
      arxivId={detail.meta.arxiv_id}
      onAskSelection={handleSelectionAsk}
      onExplainSelection={handleSelectionExplain}
    />
  )

  const lineagePane = (
    <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="eyebrow">PAPER LINEAGE</p>
            <h2 className="mt-1 text-lg font-bold text-ink">
              {detail.meta.title}
            </h2>
          </div>
          {Boolean(detail.sci_pattern?.primary_pattern) && (
            <span className="badge badge-pattern">
              {String(
                detail.sci_pattern?.primary_pattern_name ||
                  detail.sci_pattern?.primary_pattern
              )}
            </span>
          )}
        </div>

        <LineageMiniGraph
          graph={egoGraph}
          size="large"
          onOpenPaper={(targetSlug) => onOpenPaper?.(targetSlug)}
        />

        <div className="grid gap-6 lg:grid-cols-12">
          <div className="lg:col-span-7">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-ink">
                上游关键前作 ({drafts.prior?.prior_works.length ?? 0})
              </h3>
              <button
                type="button"
                className="text-link text-xs"
                onClick={() => {
                  setInfoTab('analysis')
                  setPriorEditing(true)
                  setInfoOpen(true)
                }}
              >
                编辑前作
              </button>
            </div>
            <PriorWorksView
              value={drafts.prior}
              lineage={lineage}
              onOpenPaper={onOpenPaper}
              onQuickIngest={(arxivId) => void handleQuickIngestPrior(arxivId)}
              ingestingIds={ingestingIds}
              submittedIds={submittedIds}
            />
          </div>

          <div className="space-y-5 lg:col-span-5">
            <section className="rounded-2xl border border-line bg-canvas p-4">
              <div className="mb-3 flex items-center justify-between">
                <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                  <Link2 size={14} className="text-moss" />
                  库内同源论文
                </h3>
                <span className="text-xs text-muted">
                  {lineage?.related.length ?? 0} 篇
                </span>
              </div>
              {lineage && lineage.related.length > 0 ? (
                <div className="space-y-2">
                  {lineage.related.map((item) => (
                    <button
                      key={item.slug}
                      type="button"
                      className="block w-full rounded-xl border border-line bg-fog/40 p-3 text-left transition hover:border-moss/40 hover:bg-canvas"
                      onClick={() => onOpenPaper?.(item.slug)}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-2 text-xs font-semibold text-ink">
                          {item.title}
                        </span>
                        <ArrowUpRight
                          size={13}
                          className="mt-0.5 flex-none text-muted"
                        />
                      </div>
                      <p className="mt-1 text-[11px] text-muted">
                        共引 {item.shared_count} 篇前作
                        {item.year ? ` · ${item.year}` : ''}
                      </p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {item.shared_prior_works.slice(0, 3).map((pw) => (
                          <span
                            key={pw.key}
                            className="max-w-full truncate rounded bg-canvas px-1.5 py-0.5 text-[10.5px] text-body"
                          >
                            {pw.title.length > 26
                              ? `${pw.title.slice(0, 26)}…`
                              : pw.title}
                          </span>
                        ))}
                      </div>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted">
                  库内暂无共享关键前作的同源论文。
                </p>
              )}
            </section>

            <section className="rounded-2xl border border-line bg-canvas p-4">
              <div className="mb-3 flex items-center justify-between">
                <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                  <GitBranch size={14} className="text-moss" />
                  库内后续引用
                </h3>
                <span className="text-xs text-muted">
                  {lineage?.downstream.length ?? 0} 篇
                </span>
              </div>
              {lineage && lineage.downstream.length > 0 ? (
                <div className="space-y-2">
                  {lineage.downstream.map((ref) => (
                    <button
                      key={`${ref.slug}-${ref.role}`}
                      type="button"
                      className="block w-full rounded-xl border border-line bg-fog/40 p-3 text-left transition hover:border-moss/40 hover:bg-canvas"
                      onClick={() => onOpenPaper?.(ref.slug)}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-2 text-xs font-semibold text-ink">
                          {ref.title}
                        </span>
                        {ref.role && (
                          <span className="role-badge flex-none">
                            {ref.role}
                          </span>
                        )}
                      </div>
                      {ref.relationship_sentence && (
                        <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-5 text-body">
                          {ref.relationship_sentence}
                        </p>
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted">
                  库内暂未收录引用本论文的后续工作。
                </p>
              )}
            </section>
          </div>
        </div>
      </div>
    </div>
  )

  const mainReadingContent =
    viewMode === 'lineage' && !summaryEditing ? (
      lineagePane
    ) : viewMode === 'pdf' && !summaryEditing ? (
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {pdfViewNode}
      </div>
    ) : viewMode === 'split' && !summaryEditing ? (
      <Group
        orientation="horizontal"
        id="paper-split-group"
        className="min-h-0 min-w-0 flex-1"
      >
        <Panel id="split-overview" defaultSize="50%" minSize="26%">
          <div className="flex h-full min-h-0 min-w-0 flex-col">
            {overviewReadingPane}
          </div>
        </Panel>
        <Separator className="panel-resize-handle" aria-label="调整双栏宽度" />
        <Panel id="split-pdf" defaultSize="50%" minSize="26%">
          <div className="flex h-full min-h-0 min-w-0 flex-col">
            {pdfViewNode}
          </div>
        </Panel>
      </Group>
    ) : (
      overviewReadingPane
    )

  const copilotPanelNode = (
    <PaperCopilotPanel
      slug={slug}
      selectedExcerpt={selectedExcerpt}
      autoPrompt={autoPrompt}
      onClearExcerpt={() => setSelectedExcerpt(null)}
      onConsumeAutoPrompt={() => setAutoPrompt(null)}
      onOpenSource={(path, lineStart, lineEnd) =>
        setSourceModalTarget({ path, lineStart, lineEnd })
      }
      onAppendToSummary={handleAppendQA}
    />
  )

  const assistantWorkspaceNode = (
    <AssistantWorkspace
      open={assistantOpen}
      mode={narrowReader ? 'fullscreen' : assistantMode}
      narrow={narrowReader}
      infoBadgeCount={infoBadgeCount}
      infoOpen={infoOpen}
      onOpenChange={setAssistantOpen}
      onModeChange={setAssistantMode}
      onToggleInfo={() => setInfoOpen((prev) => !prev)}
    >
      {copilotPanelNode}
    </AssistantWorkspace>
  )

  return (
    <section
      className={`paper-reader ${focused ? 'is-focused' : ''}`}
      aria-label="论文阅读区"
    >
      {/* Compact 48px single-row reader header */}
      <header className="reader-topbar">
        <div className="reader-topbar-left">
          {onTogglePaperDrawer && (
            <button
              type="button"
              className="topbar-pill-btn"
              aria-label="切换论文"
              onClick={onTogglePaperDrawer}
            >
              <PanelLeftOpen size={14} />
              <span className="hidden md:inline">论文列表</span>
            </button>
          )}
          {onBackToLibrary && (
            <button
              type="button"
              className="topbar-pill-btn md:hidden"
              aria-label="返回列表"
              onClick={onBackToLibrary}
            >
              <ArrowLeft size={14} />
            </button>
          )}
          {(viewMode === 'overview' || viewMode === 'split') && !summaryEditing && (
            <div className="relative" ref={outlineButton}>
              <button
                type="button"
                className={`topbar-pill-btn ${showOutline ? 'is-active' : ''}`}
                aria-pressed={showOutline}
                aria-label="目录"
                onClick={() => canDockOutline ? setOutlineOpen(!outlineOpen) : setOutlinePopover(!outlinePopover)}
              >
                <List size={14} />
                <span className="hidden lg:inline">目录</span>
              </button>
              {outlinePopover && !canDockOutline && (
                <div className="outline-dropdown">
                  <ReadingOutline
                    headings={headings}
                    containerRef={reader}
                    mode="popover"
                    onSelect={() => setOutlinePopover(false)}
                  />
                </div>
              )}
            </div>
          )}
        </div>

        <div className="reader-topbar-center">
          <div
            className="view-pill-switch"
            role="group"
            aria-label="阅读视图切换"
          >
            <button
              type="button"
              className={
                viewMode === 'overview' && !summaryEditing ? 'is-selected' : ''
              }
              onClick={() => {
                setSummaryEditing(false)
                setViewMode('overview')
              }}
            >
              <BookOpen size={13} />
              <span>摘要</span>
            </button>
            <button
              type="button"
              className={
                viewMode === 'pdf' && !summaryEditing ? 'is-selected' : ''
              }
              onClick={() => {
                setSummaryEditing(false)
                setViewMode('pdf')
              }}
            >
              <FileText size={13} />
              <span>原论文 PDF</span>
            </button>
            <button
              type="button"
              className={
                viewMode === 'split' && !summaryEditing ? 'is-selected' : ''
              }
              onClick={() => {
                setSummaryEditing(false)
                setViewMode('split')
              }}
            >
              <Columns2 size={13} />
              <span className="sr-only sm:not-sr-only">双栏对照</span>
            </button>
            <button
              type="button"
              className={
                viewMode === 'lineage' && !summaryEditing ? 'is-selected' : ''
              }
              onClick={() => {
                setSummaryEditing(false)
                setViewMode('lineage')
              }}
            >
              <GitBranch size={13} />
              <span>脉络</span>
              {egoGraph && egoGraph.nodes.length > 1 && (
                <span className="text-[10.5px] opacity-75">
                  ({egoGraph.nodes.length - 1})
                </span>
              )}
            </button>
          </div>
        </div>

        <div className="reader-topbar-right">
          <button
            type="button"
            className={`topbar-pill-btn ${infoOpen ? 'is-active' : ''}`}
            aria-label="论文信息"
            aria-expanded={infoOpen}
            onClick={() => setInfoOpen((prev) => !prev)}
          >
            <Info size={14} />
            <span className="hidden xl:inline">论文信息</span>
            {lintCount > 0 && (
              <span className="topbar-badge">{lintCount}</span>
            )}
          </button>

          <button
            type="button"
            className={`topbar-pill-btn ${assistantOpen ? 'is-active' : ''}`}
            aria-label="AI 伴读"
            aria-pressed={assistantOpen}
            title="AI 伴读 (⌘J)"
            onClick={() => setAssistantOpen((prev) => !prev)}
          >
            <MessageSquare size={14} />
            <span className="hidden xl:inline">AI 伴读</span>
          </button>

          <button
            type="button"
            className={`topbar-pill-btn ${summaryEditing ? 'is-active' : ''}`}
            aria-label={summaryEditing ? '预览摘要' : '编辑摘要'}
            aria-pressed={summaryEditing}
            disabled={busy}
            onClick={() => setSummaryEditing(!summaryEditing)}
          >
            <Edit3 size={13} />
            <span className="hidden lg:inline">
              {summaryEditing ? '预览' : '编辑摘要'}
            </span>
          </button>

          <button
            type="button"
            className="topbar-pill-btn"
            disabled={!detail.summary.trim() || busy}
            onClick={() => onOpenPublish?.(slug)}
            title="整理为公众号文章"
            aria-label="生成文章"
          >
            <Send size={13} />
            <span className="hidden lg:inline">生成文章</span>
          </button>

          <div className="reader-more-wrap relative">
            <button
              type="button"
              className="topbar-pill-btn"
              aria-label="更多操作"
              aria-expanded={moreMenuOpen}
              onClick={() => setMoreMenuOpen((prev) => !prev)}
            >
              <MoreHorizontal size={15} />
              {activeTaskCount > 0 && <span className="status-dot" />}
            </button>
            {moreMenuOpen && (
              <div className="reader-more-menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setFocused(!focused)
                    setMoreMenuOpen(false)
                  }}
                >
                  {focused ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                  {focused ? '退出专注模式' : '专注全屏阅读'}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    openInfoPanel('analysis')
                    setMoreMenuOpen(false)
                  }}
                >
                  <Sparkles size={13} />
                  前作与创新范式
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    openInfoPanel('review')
                    setMoreMenuOpen(false)
                  }}
                >
                  <Info size={13} />
                  质检与人工核验
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    void copyBibtex()
                    setMoreMenuOpen(false)
                  }}
                >
                  <Copy size={13} />
                  复制 BibTeX
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={busy}
                  onClick={() => {
                    setMoreMenuOpen(false)
                    request(() => setRegenerateConfirm(true))
                  }}
                >
                  <RefreshCw size={13} />
                  重新生成摘要
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    downloadDraft()
                    setMoreMenuOpen(false)
                  }}
                >
                  <Download size={13} />
                  下载草稿备份
                </button>
                {onOpenActivity && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMoreMenuOpen(false)
                      onOpenActivity()
                    }}
                  >
                    <Activity size={13} />
                    任务中心
                    {activeTaskCount > 0 ? ` (${activeTaskCount})` : ''}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </header>

      {(dirty || summaryEditing) && (
        <div className="draft-toolbar">
          <span>{dirty ? '有未保存的修改' : '编辑模式'}</span>
          <div className="flex gap-2">
            <button
              className="action-button h-8 text-xs"
              disabled={busy}
              onClick={() => request(discard)}
            >
              取消编辑
            </button>
            <button
              className="button-primary h-8 text-xs"
              disabled={busy || !dirty}
              onClick={() => void run(save)}
            >
              <Save size={13} />
              {busy ? '保存中…' : '保存修改'}
            </button>
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="reader-alert alert-error">
          {error}
          <div className="mt-3 flex flex-wrap gap-3">
            <button className="underline" onClick={() => downloadDraft()}>
              下载草稿备份
            </button>
            <button
              className="underline"
              onClick={() =>
                request(() => {
                  discard()
                  setLoadVersion((v) => v + 1)
                })
              }
            >
              重新加载最新版本
            </button>
          </div>
        </div>
      )}

      {notice && (
        <div role="status" className="reader-alert alert-success">
          {notice}
          {notice.includes('旧版草稿') && (
            <button
              className="ml-3 underline"
              onClick={() => downloadDraft(true)}
            >
              下载草稿备份
            </button>
          )}
        </div>
      )}

      {activeRegenJobId &&
        !isTerminalJobStatus(regenStream.projection.status) && (
          <div
            className="reader-alert rounded-xl border border-moss/35 bg-canvas p-4 text-xs"
            aria-live="polite"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-ink">
                {regenStream.projection.progress || '正在重新生成论文摘要…'}
              </span>
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded border border-error-line bg-error-soft px-2.5 py-1 text-xs text-error"
                disabled={regenStream.cancelling}
                onClick={() => void regenStream.cancel()}
              >
                <Square size={11} />
                {regenStream.cancelling ? '停止中…' : '停止生成'}
              </button>
            </div>
            {regenStream.projection.toolCalls.length > 0 && (
              <div className="mt-2.5 space-y-1.5">
                {regenStream.projection.toolCalls.map((call) => (
                  <ToolCallCard
                    key={call.toolCallId}
                    call={call}
                    onOpenSource={(path, lineStart, lineEnd) =>
                      setSourceModalTarget({ path, lineStart, lineEnd })
                    }
                  />
                ))}
              </div>
            )}
            {regenStream.projection.streamedText && (
              <pre className="mt-2.5 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-fog/70 p-2.5 font-sans text-xs leading-6 text-body">
                {regenStream.projection.streamedText.slice(-900)}
              </pre>
            )}
          </div>
        )}

      <div className="reading-layout">
        {isDockedAssistant ? (
          <Group
            orientation="horizontal"
            id={`reader-dock-${assistantMode}`}
            className="min-h-0 min-w-0 flex-1"
          >
            {assistantMode === 'dock-left' && (
              <>
                <Panel
                  id="dock-assistant-left"
                  defaultSize="32%"
                  minSize="300px"
                  maxSize="52%"
                >
                  {assistantWorkspaceNode}
                </Panel>
                <Separator
                  className="panel-resize-handle"
                  aria-label="调整 AI 伴读宽度"
                />
              </>
            )}

            <Panel id="dock-main-reader" defaultSize="68%" minSize="40%">
              <div className="flex h-full min-h-0 min-w-0 flex-col">
                {mainReadingContent}
              </div>
            </Panel>

            {assistantMode === 'dock-right' && (
              <>
                <Separator
                  className="panel-resize-handle"
                  aria-label="调整 AI 伴读宽度"
                />
                <Panel
                  id="dock-assistant-right"
                  defaultSize="32%"
                  minSize="300px"
                  maxSize="52%"
                >
                  {assistantWorkspaceNode}
                </Panel>
              </>
            )}
          </Group>
        ) : (
          <>
            <div className="flex min-h-0 min-w-0 flex-1 flex-col">
              {mainReadingContent}
            </div>
            {assistantWorkspaceNode}
          </>
        )}

        <PaperInfoDrawer
          open={infoOpen}
          tab={infoTab}
          detail={detail}
          lineage={lineage}
          egoGraph={egoGraph}
          metaDraft={drafts.meta}
          priorDraft={drafts.prior}
          busy={busy}
          dirty={dirty}
          metaEditing={metaEditing}
          priorEditing={priorEditing}
          onTabChange={setInfoTab}
          onClose={() => setInfoOpen(false)}
          onMetaChange={setMeta}
          onPriorChange={(prior) => setDrafts({ ...drafts, prior })}
          onToggleMetaEditing={() => setMetaEditing((prev) => !prev)}
          onTogglePriorEditing={() => setPriorEditing((prev) => !prev)}
          onSave={() => void run(save)}
          onVerify={(prior) => void run(() => verify(prior))}
          onLintAction={handleLintAction}
          onOpenPaper={(targetSlug) => {
            setInfoOpen(false)
            onOpenPaper?.(targetSlug)
          }}
          onQuickIngest={(arxivId) => void handleQuickIngestPrior(arxivId)}
          ingestingIds={ingestingIds}
          submittedIds={submittedIds}
        />
      </div>

      {regenerateConfirm && (
        <Dialog
          title="重新生成论文摘要"
          onClose={() => setRegenerateConfirm(false)}
        >
          <div className="p-6">
            <p className="text-sm leading-7 text-body">
              本次会调用模型并覆盖已保存的论文摘要，包括你手动修改过的正文。前作分析和创新范式不在本次生成范围内。建议先下载当前摘要备份。
            </p>
            <div className="mt-4 flex items-center gap-3 text-xs">
              <span className="text-muted">生成模式：</span>
              <div className="segmented-control compact">
                <button
                  type="button"
                  className={regenerateMode === 'agent' ? 'is-selected' : ''}
                  onClick={() => setRegenerateMode('agent')}
                >
                  Agent 深度读源码
                </button>
                <button
                  type="button"
                  className={regenerateMode === 'workflow' ? 'is-selected' : ''}
                  onClick={() => setRegenerateMode('workflow')}
                >
                  标准快速模式
                </button>
              </div>
            </div>
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                className="action-button"
                onClick={() => downloadDraft()}
              >
                下载备份
              </button>
              <button
                className="action-button"
                onClick={() => setRegenerateConfirm(false)}
              >
                保留当前笔记
              </button>
              <button
                className="button-primary h-9"
                onClick={() => void run(regenerate)}
              >
                确认重新生成
              </button>
            </div>
          </div>
        </Dialog>
      )}

      <SourceSnippetModal
        slug={slug}
        target={sourceModalTarget}
        onClose={() => setSourceModalTarget(null)}
      />
    </section>
  )
}
