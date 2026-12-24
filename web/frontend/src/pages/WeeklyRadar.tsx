import PageHeading from '../components/PageHeading'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Radar,
  BarChart3,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Code2,
  Edit3,
  ExternalLink,
  Eye,
  FileText,
  Flame,
  Loader2,
  Play,
  RefreshCw,
  Save,
  Search,
  Send,
  Settings2,
  Sparkles,
  Wand2
} from 'lucide-react'
import {
  JobResponse,
  RadarLabGroup,
  RadarPaperSummary,
  RadarWeekDetail,
  RadarWeekSummary,
  fetchPaper,
  getRadarWatchlist,
  getRadarWeekDetail,
  listJobs,
  listRadarWeeks,
  pollJob,
  prepareRadarWeChat,
  publishRadarWeChat,
  runRadarJob,
  saveRadarReport,
  saveRadarWatchlist
} from '../api/client'
import Dialog from '../components/Dialog'
import JobSteps from '../components/JobSteps'
import MarkdownView from '../components/MarkdownView'

type Props = {
  onOpenPaper: (slug: string) => void
  onLibraryChanged: () => void
  onJobStarted?: () => void
}

type SubTab = 'overview' | 'labs' | 'report' | 'publish'
type PaperCamp = 'industry' | 'academic' | 'hf'

const RADAR_JOB_TARGETS = new Set([
  'radar_run',
  'radar_wechat_prepare',
  'radar_wechat_publish'
])

const CHART_META: Record<string, { title: string; hint: string }> = {
  weekly_volume_trend: {
    title: '图 1 · 本周论文体量与前沿信号筛选漏斗',
    hint: '对比各主分类更新体量，以及从全量论文筛选至开源、头部实验室与社区热榜的比例。'
  },
  track_distribution_donut: {
    title: '图 2 · 细分研究方向占比分布',
    hint: '一眼看清本周各核心研究方向的论文分布结构。'
  },
  topic_quadrant: {
    title: '图 3 · 新兴研究话题：论文体量 vs 前沿关注度',
    hint: '左上象限为「低产高潜蓝海方向」，右上象限为「高产高热主线方向」。'
  },
  top_labs_activity: {
    title: '图 4 · 活跃 AI 实验室与高校核心课题组产出对比',
    hint: '深蓝斜线为一线企业与独立 AI 实验室，钢蓝点纹为高校核心课题组。'
  }
}

function formatZhDateRange(
  startDate?: string,
  endDate?: string,
  fallback?: string
): string {
  if (startDate && endDate) {
    const s = startDate.split('-')
    const e = endDate.split('-')
    if (s.length === 3 && e.length === 3) {
      if (s[0] === e[0]) {
        return `${s[0]}年${s[1]}月${s[2]}日～${e[1]}月${e[2]}日`
      }
      return `${s[0]}年${s[1]}月${s[2]}日～${e[0]}年${e[1]}月${e[2]}日`
    }
  }
  return fallback || ''
}

function todayIsoDate(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export default function WeeklyRadar({
  onOpenPaper,
  onLibraryChanged,
  onJobStarted
}: Props) {
  const [weeks, setWeeks] = useState<RadarWeekSummary[]>([])
  const [selectedWeek, setSelectedWeek] = useState('')
  const [runDate, setRunDate] = useState(() => todayIsoDate())
  const [categories, setCategories] = useState('cs.AI+cs.CL+cs.LG')
  const [mode, setMode] = useState<'agent' | 'workflow'>('agent')
  const [backfillWeeks, setBackfillWeeks] = useState(1)
  const [detail, setDetail] = useState<RadarWeekDetail | null>(null)
  const [tab, setTab] = useState<SubTab>('labs')
  const [reportViewMode, setReportViewMode] = useState<'preview' | 'edit'>(
    'preview'
  )
  const [loading, setLoading] = useState(true)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [activeJob, setActiveJob] = useState<JobResponse | null>(null)
  const [ingestingIds, setIngestingIds] = useState<Record<string, boolean>>({})
  const [expandedChart, setExpandedChart] = useState<{
    src: string
    title: string
  } | null>(null)

  // Interactive tracked paper browser state (top filter bar — no endless scrolling)
  const [paperCamp, setPaperCamp] = useState<PaperCamp>('industry')
  const [selectedEntity, setSelectedEntity] = useState<string>('__featured__')
  const [searchQuery, setSearchQuery] = useState('')
  const [onlyCode, setOnlyCode] = useState(false)
  const [onlyHf, setOnlyHf] = useState(false)
  const [expandedAbstracts, setExpandedAbstracts] = useState<
    Record<string, boolean>
  >({})

  // Report editor state
  const [reportDraft, setReportDraft] = useState('')
  const [savingReport, setSavingReport] = useState(false)

  // WeChat publish state
  const [renderer, setRenderer] = useState<'cursor' | 'local'>('cursor')
  const [wcTitle, setWcTitle] = useState('')
  const [wcAuthor, setWcAuthor] = useState('论文透镜')
  const [wcDigest, setWcDigest] = useState('')
  const [previewNonce, setPreviewNonce] = useState(() => Date.now())

  // Watchlist modal drawer
  const [watchlistOpen, setWatchlistOpen] = useState(false)
  const [watchlistYaml, setWatchlistYaml] = useState('')
  const [watchlistMeta, setWatchlistMeta] = useState('')
  const [savingWatchlist, setSavingWatchlist] = useState(false)

  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const loadWeeks = useCallback(async (preferredWeek?: string) => {
    setLoading(true)
    try {
      const res = await listRadarWeeks()
      if (!mountedRef.current) return
      setWeeks(res.weeks)
      setCategories((prev) => prev || res.default_categories)
      const nextWeek =
        preferredWeek ||
        (res.weeks.length > 0 ? res.weeks[0].week_id : res.default_week)
      setSelectedWeek((prev) => preferredWeek || prev || nextWeek)
      if (res.weeks.length > 0) {
        const matched = res.weeks.find((w) => w.week_id === nextWeek) || res.weeks[0]
        if (matched?.end_date) {
          setRunDate((prev) => prev || matched.end_date)
        }
      }
      setError(null)
    } catch (err) {
      if (!mountedRef.current) return
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (mountedRef.current) setLoading(false)
    }
  }, [])

  const loadWeekDetail = useCallback(async (weekId: string) => {
    if (!weekId) return
    setLoadingDetail(true)
    try {
      const data = await getRadarWeekDetail(weekId)
      if (!mountedRef.current) return
      setDetail(data)
      setReportDraft(data.report_markdown || '')
      const dateZh =
        data.date_range_zh ||
        formatZhDateRange(data.start_date, data.end_date, data.week_id)
      const pkg = data.wechat_package
      setWcTitle(
        pkg?.title ||
          `论文透镜 AI 学术周报（${dateZh}）：arXiv 论文趋势、顶级实验室新作与 HF 热榜`
      )
      setWcAuthor(pkg?.author || '论文透镜')
      setWcDigest(
        pkg?.digest ||
          `${dateZh} arXiv 论文全景趋势、一线 AI 实验室与高校核心课题组新作、Hugging Face 热门论文速览。`
      )
      setPreviewNonce(Date.now())
      setError(null)
    } catch {
      if (!mountedRef.current) return
      setDetail(null)
    } finally {
      if (mountedRef.current) setLoadingDetail(false)
    }
  }, [])

  // Initial load + resume any active radar background job if user navigated away and returned
  useEffect(() => {
    void loadWeeks()
    let cancelled = false
    void listJobs({ limit: 40 })
      .then(async (jobs) => {
        if (cancelled || !mountedRef.current) return
        const runningJob = jobs.find(
          (j) =>
            RADAR_JOB_TARGETS.has(j.target) &&
            (j.status === 'pending' || j.status === 'running')
        )
        if (!runningJob) return
        setActiveJob(runningJob)
        const done = await pollJob(runningJob.job_id, (updated) => {
          if (mountedRef.current) setActiveJob(updated)
        })
        if (!mountedRef.current) return
        if (done.status === 'succeeded') {
          const targetWeek = runningJob.slug.replace(/^radar-/, '')
          await loadWeeks(targetWeek || undefined)
          if (targetWeek) await loadWeekDetail(targetWeek)
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [loadWeeks, loadWeekDetail])

  useEffect(() => {
    if (selectedWeek && weeks.some((w) => w.week_id === selectedWeek)) {
      void loadWeekDetail(selectedWeek)
    }
  }, [selectedWeek, weeks, loadWeekDetail])

  // Reset entity selection cleanly when switching camp or week
  useEffect(() => {
    setSelectedEntity('__featured__')
    setSearchQuery('')
  }, [paperCamp, selectedWeek])

  async function handleRunRadar(harvest: boolean) {
    const target = harvest ? runDate.trim() : selectedWeek || runDate.trim()
    setError(null)
    setNotice(null)
    try {
      const job = await runRadarJob({
        week_id: target || undefined,
        categories: categories.trim() || undefined,
        mode,
        backfill_weeks: harvest ? backfillWeeks : 1,
        harvest,
        use_jev: true,
        use_html_verify: true,
        use_llm: true
      })
      setActiveJob(job)
      onJobStarted?.()
      const done = await pollJob(job.job_id, (updated) => {
        if (mountedRef.current) setActiveJob(updated)
      })
      if (!mountedRef.current) return
      if (done.status === 'succeeded') {
        const finalWeek =
          (typeof done.result?.week_id === 'string' && done.result.week_id) ||
          selectedWeek
        setNotice('本期 AI 学术周报、中文统计图与全部实验室中文简介已生成完成。')
        await loadWeeks(finalWeek || undefined)
        if (finalWeek) await loadWeekDetail(finalWeek)
      } else if (done.status === 'failed') {
        setError(done.error || '周报任务执行失败')
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : String(err))
      }
    }
  }

  async function handleIngestPaper(arxivId: string) {
    setIngestingIds((prev) => ({ ...prev, [arxivId]: true }))
    setError(null)
    try {
      const job = await fetchPaper(arxivId, { andIngest: true })
      onJobStarted?.()
      const done = await pollJob(job.job_id)
      if (!mountedRef.current) return
      if (done.status === 'succeeded') {
        onLibraryChanged()
        setNotice(`论文 arXiv:${arxivId} 已入库并完成精读。`)
        if (selectedWeek) await loadWeekDetail(selectedWeek)
      } else {
        setError(done.error || `论文 ${arxivId} 入库失败`)
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : String(err))
      }
    } finally {
      if (mountedRef.current) {
        setIngestingIds((prev) => ({ ...prev, [arxivId]: false }))
      }
    }
  }

  async function handleSaveReport() {
    if (!detail) return
    setSavingReport(true)
    setError(null)
    try {
      const res = await saveRadarReport(detail.week_id, reportDraft)
      setNotice(
        res.lint.ok
          ? `周报已保存（${res.lint.char_count} 字，自动体检通过）。`
          : `周报已保存，校验提示：${res.lint.errors.join('；')}`
      )
      await loadWeekDetail(detail.week_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSavingReport(false)
    }
  }

  async function handlePrepareWeChat() {
    if (!detail) return
    setError(null)
    setNotice(null)
    try {
      const job = await prepareRadarWeChat(detail.week_id, {
        renderer,
        title: wcTitle.trim() || undefined,
        author: wcAuthor.trim() || undefined,
        digest: wcDigest.trim() || undefined
      })
      setActiveJob(job)
      onJobStarted?.()
      const done = await pollJob(job.job_id, (updated) => {
        if (mountedRef.current) setActiveJob(updated)
      })
      if (!mountedRef.current) return
      if (done.status === 'succeeded') {
        setPreviewNonce(Date.now())
        setNotice('周报专属公众号 HTML 预览已生成。')
        await loadWeekDetail(detail.week_id)
      } else {
        setError(done.error || 'HTML 排版失败')
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : String(err))
      }
    }
  }

  async function handlePublishWeChat() {
    if (!detail) return
    setError(null)
    setNotice(null)
    try {
      const job = await publishRadarWeChat(detail.week_id, {
        renderer,
        title: wcTitle.trim() || undefined,
        author: wcAuthor.trim() || undefined,
        digest: wcDigest.trim() || undefined,
        reuse_existing_html: Boolean(detail.has_html)
      })
      setActiveJob(job)
      onJobStarted?.()
      const done = await pollJob(job.job_id, (updated) => {
        if (mountedRef.current) setActiveJob(updated)
      })
      if (!mountedRef.current) return
      if (done.status === 'succeeded') {
        setNotice('周报已成功推送至微信公众号草稿箱！')
        await loadWeekDetail(detail.week_id)
      } else {
        setError(done.error || '推送微信公众号草稿失败')
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : String(err))
      }
    }
  }

  async function openWatchlistEditor() {
    setWatchlistOpen(true)
    try {
      const data = await getRadarWatchlist()
      setWatchlistYaml(data.yaml_content)
      setWatchlistMeta(
        `一线 AI 实验室 ${data.industry_lab_count} 家 · 高校核心课题组 ${data.academic_group_count} 组 · 细分方向 ${data.track_count} 个`
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  async function handleSaveWatchlist() {
    setSavingWatchlist(true)
    setError(null)
    try {
      const saved = await saveRadarWatchlist(watchlistYaml)
      setWatchlistMeta(
        `已保存：一线 AI 实验室 ${saved.industry_lab_count} 家 · 高校核心课题组 ${saved.academic_group_count} 组`
      )
      setNotice('关注名单已保存；点击「仅重跑分析/成文」即可按新名单刷新。')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSavingWatchlist(false)
    }
  }

  const previewMarkdown = useMemo(() => {
    if (!detail) return reportDraft
    const wid = encodeURIComponent(detail.week_id)
    return reportDraft.replace(
      /(!\[[^\]]*\]\()(?:\.\/)?charts\/([a-zA-Z0-9._-]+\.png)(\))/g,
      `$1/api/radar/weeks/${wid}/charts/$2?v=${previewNonce}$3`
    )
  }, [detail, reportDraft, previewNonce])

  const running =
    activeJob?.status === 'pending' || activeJob?.status === 'running'
  const stats = detail?.analysis?.stats
  const currentDateRangeZh = detail
    ? detail.date_range_zh ||
      formatZhDateRange(detail.start_date, detail.end_date, detail.week_id)
    : ''

  const orderedCharts = useMemo(() => {
    if (!detail) return []
    const order = [
      'weekly_volume_trend',
      'track_distribution_donut',
      'topic_quadrant',
      'top_labs_activity'
    ]
    const keys = [
      ...order.filter((k) => Boolean(detail.charts[k])),
      ...Object.keys(detail.charts).filter((k) => !order.includes(k))
    ]
    return keys.map((key) => ({
      key,
      url: `${detail.charts[key]}?v=${previewNonce}`,
      title: CHART_META[key]?.title || key,
      hint: CHART_META[key]?.hint || '蓝色学术风格周度统计图。'
    }))
  }, [detail, previewNonce])

  // Compute filtered list of papers for the top-selector interactive browser
  const activeGroups: RadarLabGroup[] = useMemo(() => {
    if (!detail?.analysis) return []
    if (paperCamp === 'industry') return detail.analysis.industry_groups
    if (paperCamp === 'academic') return detail.analysis.academic_groups
    return []
  }, [detail, paperCamp])

  const campPaperCount = useMemo(() => {
    if (!detail?.analysis) return { industry: 0, academic: 0, hf: 0 }
    const indIds = new Set<string>()
    for (const g of detail.analysis.industry_groups) {
      g.featured_ids.forEach((id) => indIds.add(id))
      g.overflow_ids.forEach((id) => indIds.add(id))
    }
    const acadIds = new Set<string>()
    for (const g of detail.analysis.academic_groups) {
      g.featured_ids.forEach((id) => acadIds.add(id))
      g.overflow_ids.forEach((id) => acadIds.add(id))
    }
    const hfLen =
      detail.hf_top_ids?.length || detail.analysis.hf_highlights.length
    return { industry: indIds.size, academic: acadIds.size, hf: hfLen }
  }, [detail])

  const displayedItems = useMemo(() => {
    if (!detail?.analysis) return [] as Array<{
      paper: RadarPaperSummary
      groupLabel: string
      extraBadge?: string | null
    }>

    const rawList: Array<{
      paper: RadarPaperSummary
      groupLabel: string
      extraBadge?: string | null
    }> = []
    const seen = new Set<string>()

    if (paperCamp === 'hf') {
      const ids =
        detail.hf_top_ids && detail.hf_top_ids.length > 0
          ? detail.hf_top_ids
          : detail.analysis.hf_highlights.map((h) => h.arxiv_id)
      ids.forEach((aid, idx) => {
        const p = detail.papers_by_id[aid]
        if (!p || seen.has(aid)) return
        seen.add(aid)
        const org =
          p.matched_industry_labs[0] ||
          p.matched_academic_groups[0] ||
          p.hf_organization ||
          '社区独立团队'
        rawList.push({
          paper: p,
          groupLabel: org,
          extraBadge: `#${idx + 1} HF 热榜`
        })
      })
    } else if (selectedEntity === '__featured__') {
      for (const grp of activeGroups) {
        const gName = grp.display_name || grp.entity_name
        for (const aid of grp.featured_ids.slice(0, 2)) {
          const p = detail.papers_by_id[aid]
          if (!p || seen.has(aid)) continue
          seen.add(aid)
          rawList.push({ paper: p, groupLabel: gName, extraBadge: '精选代表作' })
        }
      }
    } else if (selectedEntity === '__all__') {
      for (const grp of activeGroups) {
        const gName = grp.display_name || grp.entity_name
        for (const aid of [...grp.featured_ids, ...grp.overflow_ids]) {
          const p = detail.papers_by_id[aid]
          if (!p || seen.has(aid)) continue
          seen.add(aid)
          rawList.push({ paper: p, groupLabel: gName })
        }
      }
    } else {
      const grp = activeGroups.find((g) => g.entity_id === selectedEntity)
      if (grp) {
        const gName = grp.display_name || grp.entity_name
        const featuredSet = new Set(grp.featured_ids)
        for (const aid of [...grp.featured_ids, ...grp.overflow_ids]) {
          const p = detail.papers_by_id[aid]
          if (!p || seen.has(aid)) continue
          seen.add(aid)
          rawList.push({
            paper: p,
            groupLabel: gName,
            extraBadge: featuredSet.has(aid) ? '本周精选' : null
          })
        }
      }
    }

    const q = searchQuery.trim().toLowerCase()
    return rawList.filter(({ paper, groupLabel }) => {
      if (onlyCode && paper.code_urls.length === 0) return false
      if (onlyHf && paper.hf_upvotes <= 0) return false
      if (!q) return true
      const hay = [
        paper.title,
        paper.title_zh || '',
        paper.summary_zh || '',
        paper.abstract,
        paper.arxiv_id,
        groupLabel,
        paper.track_zh || paper.track,
        ...paper.authors,
        ...paper.matched_pis
      ]
        .join(' ')
        .toLowerCase()
      return hay.includes(q)
    })
  }, [
    detail,
    paperCamp,
    selectedEntity,
    activeGroups,
    searchQuery,
    onlyCode,
    onlyHf
  ])

  function renderPaperCard(
    paper: RadarPaperSummary,
    groupLabel: string,
    extraBadge?: string | null
  ) {
    const busy = Boolean(ingestingIds[paper.arxiv_id])
    const showRaw = Boolean(expandedAbstracts[paper.arxiv_id])
    const hasZhSummary = Boolean(paper.summary_zh && paper.summary_zh.trim())

    return (
      <article
        key={paper.arxiv_id}
        className="surface-card flex flex-col gap-2.5 p-4 transition hover:border-line-strong"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1">
            {paper.title_zh ? (
              <>
                <div className="text-[15px] font-semibold leading-snug text-ink">
                  {paper.title_zh}
                </div>
                <a
                  href={paper.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-xs font-medium text-muted hover:text-moss"
                >
                  <span>{paper.title}</span>
                  <ExternalLink size={11} className="flex-none" />
                </a>
              </>
            ) : (
              <a
                href={paper.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-[15px] font-semibold leading-snug text-ink hover:text-moss"
              >
                <span>{paper.title}</span>
                <ExternalLink size={12} className="flex-none text-muted" />
              </a>
            )}

            <div className="flex flex-wrap items-center gap-1.5 pt-0.5 text-xs">
              <span className="meta-chip is-brand">{groupLabel}</span>
              {paper.track_zh && (
                <span className="meta-chip">{paper.track_zh}</span>
              )}
              {paper.brief_tag && (
                <span className="meta-chip">{paper.brief_tag}</span>
              )}
              <span className="meta-chip font-mono">arXiv:{paper.arxiv_id}</span>
              {paper.matched_pis.length > 0 && (
                <span className="meta-chip is-brand">
                  PI: {paper.matched_pis.join(', ')}
                </span>
              )}
              {paper.hf_upvotes > 0 && (
                <span className="meta-chip is-amber">
                  <Flame size={11} /> HF {paper.hf_upvotes} 赞
                </span>
              )}
              {paper.accepted_venue && (
                <span className="meta-chip">{paper.accepted_venue}</span>
              )}
              {paper.code_urls[0] && (
                <a
                  href={paper.code_urls[0]}
                  target="_blank"
                  rel="noreferrer"
                  className="meta-chip text-moss hover:underline"
                >
                  <Code2 size={11} /> 开源代码
                  {paper.github_stars ? ` (${paper.github_stars}★)` : ''}
                </a>
              )}
              {extraBadge && <span className="meta-chip">{extraBadge}</span>}
            </div>
          </div>

          <div className="flex-none">
            {paper.in_library ? (
              <button
                type="button"
                className="action-button h-8 px-3 text-xs"
                onClick={() => onOpenPaper(paper.arxiv_id)}
              >
                <BookOpen size={13} /> 打开精读
              </button>
            ) : (
              <button
                type="button"
                className="button-primary h-8 px-3 text-xs"
                disabled={busy}
                onClick={() => void handleIngestPaper(paper.arxiv_id)}
              >
                {busy ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <Sparkles size={13} />
                )}
                一键精读
              </button>
            )}
          </div>
        </div>

        {hasZhSummary ? (
          <p className="text-sm leading-relaxed text-body">
            {paper.summary_zh}
          </p>
        ) : (
          paper.abstract && (
            <p className="line-clamp-3 text-xs leading-relaxed text-body">
              {paper.abstract}
            </p>
          )
        )}

        {hasZhSummary && paper.abstract && (
          <div>
            <button
              type="button"
              className="inline-flex items-center gap-1 text-[11px] text-muted hover:text-ink"
              onClick={() =>
                setExpandedAbstracts((prev) => ({
                  ...prev,
                  [paper.arxiv_id]: !prev[paper.arxiv_id]
                }))
              }
            >
              {showRaw ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              {showRaw ? '收起英文原文摘要' : '查看英文原文摘要'}
            </button>
            {showRaw && (
              <p className="mt-1.5 rounded-md border border-line/60 bg-canvas/70 p-2.5 text-xs leading-relaxed text-muted">
                {paper.abstract}
              </p>
            )}
          </div>
        )}
      </article>
    )
  }

  return (
    <section className="workspace-page radar-page space-y-6 animate-fade-up">
      {/* Header */}
      <PageHeading icon={Radar} title="周度雷达" description="按周追踪实验室和高校新作，查看热门论文与研究趋势。">
        <button
          type="button"
          className="action-button h-9"
          onClick={openWatchlistEditor}
        >
          <Settings2 size={15} /> 编辑关注名单
        </button>
      </PageHeading>

      {/* Run & Period Selector Card */}
      <section className="surface-card radar-controls space-y-4 p-4">
        <div className="flex flex-wrap items-end gap-3">
          {weeks.length > 0 && (
            <label className="flex flex-col gap-1 text-xs font-medium text-body">
              选择已归档周期
              <select
                aria-label="选择已归档周期"
                className="field-input h-9 min-w-[16rem] text-xs"
                value={selectedWeek}
                onChange={(e) => {
                  setSelectedWeek(e.target.value)
                  const found = weeks.find((w) => w.week_id === e.target.value)
                  if (found?.end_date) setRunDate(found.end_date)
                }}
              >
                {weeks.map((w) => (
                  <option key={w.week_id} value={w.week_id}>
                    {w.date_range_zh ||
                      formatZhDateRange(w.start_date, w.end_date, w.week_id)}
                    （{w.total_papers} 篇）
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="flex flex-col gap-1 text-xs font-medium text-body">
            拉取目标日期（自动定位该周）
            <input
              type="date"
              className="field-input h-9 w-36 text-xs"
              value={runDate}
              onChange={(e) => setRunDate(e.target.value)}
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-medium text-body">
            arXiv 分类
            <input
              className="field-input h-9 w-40 font-mono text-xs"
              value={categories}
              onChange={(e) => setCategories(e.target.value)}
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-medium text-body">
            周报成文模式
            <select
              className="field-input h-9 text-xs"
              value={mode}
              onChange={(e) => setMode(e.target.value as 'agent' | 'workflow')}
            >
              <option value="agent">AgentLoop 探索模式</option>
              <option value="workflow">Workflow 分段模式</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs font-medium text-body">
            回溯周数
            <input
              type="number"
              min={1}
              max={8}
              className="field-input h-9 w-16 text-xs"
              value={backfillWeeks}
              onChange={(e) =>
                setBackfillWeeks(
                  Math.max(1, Math.min(8, Number(e.target.value) || 1))
                )
              }
            />
          </label>

          <div className="ml-auto flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="button-primary h-9"
              disabled={running}
              onClick={() => void handleRunRadar(true)}
            >
              {running ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Play size={14} />
              )}
              拉取并生成周报
            </button>
            {detail && (
              <button
                type="button"
                className="action-button h-9"
                disabled={running}
                onClick={() => void handleRunRadar(false)}
              >
                <RefreshCw size={14} /> 仅重跑分析/成文
              </button>
            )}
          </div>
        </div>
      </section>

      {error && (
        <div role="alert" className="alert-error">
          {error}
        </div>
      )}
      {notice && (
        <div className="alert-success flex items-center gap-2">
          <CheckCircle2 size={15} className="flex-none" />
          <span>{notice}</span>
        </div>
      )}

      {activeJob && (
        <section className="surface-card space-y-2 p-4">
          <div className="flex items-center justify-between text-xs font-medium text-ink">
            <span>
              后台任务：{activeJob.target}（{activeJob.status}）
            </span>
            {running && (
              <span className="inline-flex items-center gap-1 text-moss">
                <Loader2 size={12} className="animate-spin" /> 运行中，可自由切换页面
              </span>
            )}
          </div>
          <JobSteps steps={activeJob.steps ?? []} />
        </section>
      )}

      {watchlistOpen && (
        <Dialog
          title="关注名单配置（watchlist.yaml）"
          onClose={() => setWatchlistOpen(false)}
        >
          <div className="space-y-3">
            <p className="text-xs text-muted">{watchlistMeta}</p>
            <textarea
              className="field-input h-80 w-full font-mono text-xs leading-relaxed"
              value={watchlistYaml}
              onChange={(e) => setWatchlistYaml(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="action-button h-9"
                onClick={() => setWatchlistOpen(false)}
              >
                关闭
              </button>
              <button
                type="button"
                className="button-primary h-9"
                disabled={savingWatchlist}
                onClick={() => void handleSaveWatchlist()}
              >
                {savingWatchlist ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <Save size={13} />
                )}
                保存配置
              </button>
            </div>
          </div>
        </Dialog>
      )}

      {loading || (loadingDetail && !detail) ? (
        <div className="empty-state flex items-center justify-center py-16">
          <Loader2 size={16} className="mr-2 animate-spin" /> 正在加载本周数据…
        </div>
      ) : !detail ? (
        <div className="empty-state py-14 text-center">
          当前尚未生成该周期的学术周报。选择目标日期与分类后，点击「拉取并生成周报」即可开始。
        </div>
      ) : (
        <div className="space-y-5">
          {/* Sub-navigation */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="segmented-control radar-tabs">
              {(
                [
                  ['labs', '热门论文', <Flame key="l" size={14} />],
                  ['overview', '趋势图表', <BarChart3 key="o" size={14} />],
                  ['report', '编辑周报', <FileText key="r" size={14} />],
                  ['publish', '排版发布', <Send key="p" size={14} />]
                ] as const
              ).map(([key, label, icon]) => (
                <button
                  key={key}
                  type="button"
                  className={tab === key ? 'is-selected' : ''}
                  onClick={() => setTab(key)}
                >
                  <span className="inline-flex items-center gap-1.5">
                    {icon}
                    {label}
                  </span>
                </button>
              ))}
            </div>
            <span className="text-xs text-muted">
              当前周期：<strong>{currentDateRangeZh}</strong>
            </span>
          </div>

          {/* TAB 1: Interactive Tracked Labs / Academic Groups / HF Paper Library */}
          {tab === 'labs' && detail.analysis && (
            <div className="space-y-4">
              {/* Top Sticky Filter & Direct Lab Selector */}
              <div className="surface-card space-y-3.5 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="segmented-control compact radar-camps">
                    <button
                      type="button"
                      className={paperCamp === 'industry' ? 'is-selected' : ''}
                      onClick={() => setPaperCamp('industry')}
                    >
                      实验室 · {campPaperCount.industry} 篇
                    </button>
                    <button
                      type="button"
                      className={paperCamp === 'academic' ? 'is-selected' : ''}
                      onClick={() => setPaperCamp('academic')}
                    >
                      高校 · {campPaperCount.academic} 篇
                    </button>
                    <button
                      type="button"
                      className={paperCamp === 'hf' ? 'is-selected' : ''}
                      onClick={() => setPaperCamp('hf')}
                    >
                      HF 热榜 · {campPaperCount.hf} 篇
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                      <Search
                        size={13}
                        className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
                      />
                      <input
                        className="field-input h-8 w-52 pl-8 text-xs"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        placeholder="搜索标题、简介、作者或方向…"
                      />
                    </div>
                    <button
                      type="button"
                      className={`action-button h-8 px-2.5 text-xs ${
                        onlyCode ? 'border-moss bg-moss/10 text-moss' : ''
                      }`}
                      onClick={() => setOnlyCode((v) => !v)}
                    >
                      <Code2 size={12} /> 仅看开源
                    </button>
                    {paperCamp !== 'hf' && (
                      <button
                        type="button"
                        className={`action-button h-8 px-2.5 text-xs ${
                          onlyHf ? 'border-moss bg-moss/10 text-moss' : ''
                        }`}
                        onClick={() => setOnlyHf((v) => !v)}
                      >
                        <Flame size={12} /> 仅看 HF 命中
                      </button>
                    )}
                  </div>
                </div>

                {/* Direct Lab / Academic Group Selector Pills (click any to view 100% of its papers immediately) */}
                {paperCamp !== 'hf' && activeGroups.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 pt-3">
                    <button
                      type="button"
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                        selectedEntity === '__featured__'
                          ? 'border-moss bg-moss text-white'
                          : 'border-line bg-canvas text-body hover:border-line-strong'
                      }`}
                      onClick={() => setSelectedEntity('__featured__')}
                    >
                      各家精选（Top 2/家）
                    </button>
                    <button
                      type="button"
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                        selectedEntity === '__all__'
                          ? 'border-moss bg-moss text-white'
                          : 'border-line bg-canvas text-body hover:border-line-strong'
                      }`}
                      onClick={() => setSelectedEntity('__all__')}
                    >
                      全部展开（
                      {paperCamp === 'industry'
                        ? campPaperCount.industry
                        : campPaperCount.academic}
                      ）
                    </button>
                    {activeGroups.map((grp) => {
                      const active = selectedEntity === grp.entity_id
                      return (
                        <button
                          key={grp.entity_id}
                          type="button"
                          className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                            active
                              ? 'border-moss bg-moss text-white'
                              : 'border-line bg-panel text-body hover:border-moss/60 hover:text-ink'
                          }`}
                          onClick={() => setSelectedEntity(grp.entity_id)}
                        >
                          {grp.display_name || grp.entity_name}（{grp.total_papers}）
                        </button>
                      )
                    })}
                  </div>
                )}

                <div className="flex items-center justify-between text-xs text-muted">
                  <span>
                    当前展示 <strong>{displayedItems.length}</strong> 篇论文
                    {paperCamp !== 'hf' && selectedEntity !== '__featured__' && selectedEntity !== '__all__'
                      ? '（该机构本周全部命中论文，含中文简介）'
                      : '（点击上方任意实验室/课题组胶囊即可直达该组全部论文）'}
                  </span>
                </div>
              </div>

              {displayedItems.length === 0 ? (
                <div className="empty-state py-12 text-center">
                  当前筛选条件下暂无论文，可尝试清空关键词或切换其他实验室。
                </div>
              ) : (
                <div className="space-y-3">
                  {displayedItems.map(({ paper, groupLabel, extraBadge }) =>
                    renderPaperCard(paper, groupLabel, extraBadge)
                  )}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: Macro Overview & Academic Blue Charts */}
          {tab === 'overview' && stats && (
            <div className="space-y-5">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                {[
                  [
                    '本周总更新',
                    String(stats.total_papers),
                    `首次投稿 v1 ${stats.new_v1_count} 篇`
                  ],
                  [
                    '开源代码率',
                    `${stats.code_rate_pct.toFixed(1)}%`,
                    `${stats.code_paper_count} 篇附代码`
                  ],
                  [
                    '一线 AI 实验室',
                    String(stats.industry_lab_hit_count),
                    `${detail.analysis?.industry_groups.length ?? 0} 家活跃`
                  ],
                  [
                    '高校核心课题组',
                    String(stats.academic_group_hit_count),
                    `${detail.analysis?.academic_groups.length ?? 0} 个课题组`
                  ],
                  [
                    'HF 本周命中',
                    String(stats.hf_hit_count),
                    `聚合过去 7 天热榜`
                  ]
                ].map(([title, value, sub]) => (
                  <div key={title} className="metric">
                    <span className="text-xs text-muted">{title}</span>
                    <strong className="mt-1 block text-2xl text-ink">
                      {value}
                    </strong>
                    <span className="mt-0.5 block text-[11px] text-body">
                      {sub}
                    </span>
                  </div>
                ))}
              </div>

              {orderedCharts.length > 0 && (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  {orderedCharts.map((chart) => (
                    <figure
                      key={chart.key}
                      className="surface-card flex flex-col overflow-hidden p-4"
                    >
                      <div className="mb-2">
                        <div className="text-xs font-semibold text-ink">
                          {chart.title}
                        </div>
                        <p className="mt-0.5 text-[11px] text-muted">
                          {chart.hint}
                        </p>
                      </div>
                      <button
                        type="button"
                        className="mt-auto cursor-zoom-in overflow-hidden rounded-lg border border-line/60 bg-white p-2 text-left transition hover:border-moss"
                        onClick={() =>
                          setExpandedChart({
                            src: chart.url,
                            title: chart.title
                          })
                        }
                      >
                        <img
                          src={chart.url}
                          alt={chart.title}
                          className="w-full object-contain"
                        />
                      </button>
                    </figure>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 3: Weekly Report Reader & Editor */}
          {tab === 'report' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="segmented-control compact">
                  <button
                    type="button"
                    className={
                      reportViewMode === 'preview' ? 'is-selected' : ''
                    }
                    onClick={() => setReportViewMode('preview')}
                  >
                    <span className="inline-flex items-center gap-1">
                      <Eye size={13} /> 排版阅读
                    </span>
                  </button>
                  <button
                    type="button"
                    className={reportViewMode === 'edit' ? 'is-selected' : ''}
                    onClick={() => setReportViewMode('edit')}
                  >
                    <span className="inline-flex items-center gap-1">
                      <Edit3 size={13} /> 编辑 Markdown
                    </span>
                  </button>
                </div>
                {reportViewMode === 'edit' && (
                  <button
                    type="button"
                    className="button-primary h-9"
                    disabled={savingReport}
                    onClick={() => void handleSaveReport()}
                  >
                    {savingReport ? (
                      <Loader2 size={13} className="animate-spin" />
                    ) : (
                      <Save size={13} />
                    )}
                    保存周报
                  </button>
                )}
              </div>

              {reportViewMode === 'preview' ? (
                <article className="surface-card p-6 sm:p-8">
                  <MarkdownView markdown={previewMarkdown} />
                </article>
              ) : (
                <textarea
                  className="field-input h-[620px] w-full font-mono text-xs leading-relaxed"
                  value={reportDraft}
                  onChange={(e) => setReportDraft(e.target.value)}
                />
              )}
            </div>
          )}

          {/* TAB 4: WeChat HTML Preview & Draft Publish */}
          {tab === 'publish' && (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
              <div className="surface-card space-y-3.5 p-4 lg:col-span-2">
                <h3 className="text-sm font-semibold text-ink">
                  论文透镜 AI 学术周报 · 公众号排版与发布
                </h3>
                <p className="text-xs leading-relaxed text-muted">
                  使用<strong>周报专属排版模板</strong>（刊头卡 + 三大看点 +
                  图文穿插 + 3 句话自然论文卡片），自动将本地统计图上传微信素材库并推送草稿箱。
                </p>
                <label className="flex flex-col gap-1 text-xs font-medium text-body">
                  排版引擎
                  <select
                    className="field-input h-9 text-xs"
                    value={renderer}
                    onChange={(e) =>
                      setRenderer(e.target.value as 'cursor' | 'local')
                    }
                  >
                    <option value="cursor">
                      Cursor 无头排版（论文透镜深海军蓝周报主题）
                    </option>
                    <option value="local">内置轻量 HTML 排版（秒级离线）</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs font-medium text-body">
                  草稿标题
                  <input
                    className="field-input h-9 text-xs"
                    value={wcTitle}
                    onChange={(e) => setWcTitle(e.target.value)}
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs font-medium text-body">
                  作者
                  <input
                    className="field-input h-9 text-xs"
                    value={wcAuthor}
                    onChange={(e) => setWcAuthor(e.target.value)}
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs font-medium text-body">
                  摘要
                  <textarea
                    className="field-input h-20 text-xs"
                    value={wcDigest}
                    onChange={(e) => setWcDigest(e.target.value)}
                  />
                </label>
                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    className="action-button h-9"
                    disabled={running}
                    onClick={() => void handlePrepareWeChat()}
                  >
                    <Wand2 size={14} /> 生成 HTML 预览
                  </button>
                  <button
                    type="button"
                    className="button-primary h-9"
                    disabled={running}
                    onClick={() => void handlePublishWeChat()}
                  >
                    <Send size={14} /> 推送公众号草稿箱
                  </button>
                </div>
                {detail.wechat_package?.last_media_id && (
                  <p className="text-xs text-moss">
                    最近推送草稿 ID：
                    <code className="font-mono">
                      {detail.wechat_package.last_media_id}
                    </code>
                  </p>
                )}
              </div>

              <div className="surface-card overflow-hidden bg-white lg:col-span-3">
                {detail.has_html ? (
                  <iframe
                    title="周报公众号排版预览"
                    src={`/api/radar/weeks/${encodeURIComponent(detail.week_id)}/html?v=${previewNonce}`}
                    className="h-[680px] w-full border-0"
                  />
                ) : (
                  <div className="empty-state flex h-[420px] items-center justify-center">
                    点击左侧「生成 HTML 预览」即可在此查看最终公众号排版效果。
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {expandedChart && (
        <Dialog
          title={expandedChart.title}
          className="image-lightbox-backdrop"
          onClose={() => setExpandedChart(null)}
        >
          <img src={expandedChart.src} alt={expandedChart.title} />
        </Dialog>
      )}
    </section>
  )
}
