import {
  FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Bookmark,
  Shapes,
  ScanFace,
  ThumbsUp,
  ThumbsDown,
  ExternalLink,
  Flame,
  Loader2,
  RefreshCw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Undo2,
  X,
  Zap
} from 'lucide-react'
import {
  PaperListItem,
  RankedCandidate,
  RecommendationPreferences,
  RecommendationSnapshot,
  RecommendationState,
  SavedCandidate,
  SearchCandidate,
  dismissRecommendation,
  fetchPaper,
  getRecommendationPreferences,
  getRecommendationState,
  getRecommendationsToday,
  getTrendingPapers,
  likeRecommendation,
  listJobs,
  lookupArxivPaper,
  pollJob,
  refreshRecommendations,
  removeSavedPaper,
  savePaperForLater,
  searchPapers,
  undismissRecommendation,
  unlikeRecommendation,
  updateRecommendationPreferences
} from '../api/client'
import DiscoveryBanner from '../components/DiscoveryBanner'
import LibraryOverview from '../components/LibraryOverview'
import CandidateCard from '../components/CandidateCard'
import Dialog from '../components/Dialog'
import ToolCallCard from '../components/ToolCallCard'
import { JobState, StagedCandidate } from '../hooks/useBatchGeneration'
import { useJobStream } from '../hooks/useJobStream'
import { isTerminalJobStatus } from '../utils/jobEventReducer'
import { readStored, writeStored } from '../utils/storage'

type Props = {
  stagedKeys: Set<string>
  onStage: (items: StagedCandidate[]) => void
  onIngested: (slug: string) => void
  onUnstage?: (key: string) => void
  jobStatus?: Record<string, JobState>
  papers?: PaperListItem[]
  onOpenPaper?: (slug: string) => void
  onOpenLibrary?: (isRead?: boolean) => void
  recentSlug?: string | null
  externalQuery?: { query: string; nonce: number } | null
}

type SearchSnapshot = {
  query: string
  startYear: number
  endYear: number
  results: SearchCandidate[]
  completedQuery: string
  searched: boolean
}

const SEARCH_KEY = 'paper-wiki.discovery.v2'

const AI_CS_CATEGORIES = [
  'cs.AI',
  'cs.CL',
  'cs.LG',
  'cs.CV',
  'cs.IR',
  'cs.RO',
  'cs.SE',
  'cs.HC'
]

const PAPER_TYPE_DISPLAY: Record<string, string> = {
  method: 'Method',
  benchmark: 'Benchmark',
  system: 'System',
  theory: 'Theory',
  survey: 'Survey'
}

export function arxivIdFromInput(value: string): string | null {
  const trimmed = value
    .trim()
    .replace(/^arxiv:/i, '')
    .replace(/\.pdf(?:\?.*)?$/i, '')
  const match = trimmed.match(
    /^(?:https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf)\/)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?\/\d{7}(?:v\d+)?)(?:[?#].*)?$/i
  )
  return match?.[1] || null
}

function normalizeArxivKey(id: string): string {
  return id
    .trim()
    .replace(/^arXiv-/i, '')
    .replace(/^arxiv:/i, '')
    .replace(/v\d+$/i, '')
    .toLowerCase()
}

function serializePreferences(fields: {
  profile: string
  categories: string[]
  focusText: string
  excludeText: string
}): string {
  const focus = fields.focusText
    .split(/[\n,，]/)
    .map((s) => s.trim())
    .filter(Boolean)
  const exclude = fields.excludeText
    .split(/[\n,，]/)
    .map((s) => s.trim())
    .filter(Boolean)
  const lines: string[] = ['# 论文透镜 · 研究画像与推荐偏好', '']
  lines.push('## Research Profile')
  lines.push(fields.profile.trim() || 'AI / CS 方向前沿研究')
  lines.push('')
  lines.push('## arXiv Categories')
  for (const cat of fields.categories.length
    ? fields.categories
    : ['cs.AI', 'cs.CL', 'cs.LG']) {
    lines.push(`- ${cat}`)
  }
  lines.push('')
  lines.push('## Focus Topics')
  for (const kw of focus) lines.push(`- ${kw}`)
  lines.push('')
  lines.push('## Exclude Topics')
  for (const kw of exclude) lines.push(`- ${kw}`)
  lines.push('')
  return lines.join('\n')
}

export default function Home({
  stagedKeys,
  onStage,
  onIngested,
  onUnstage,
  jobStatus = {},
  papers = [],
  onOpenPaper,
  onOpenLibrary,
  recentSlug,
  externalQuery
}: Props) {
  /* ── Search & Instant arXiv Import State ── */
  const [search, setSearch] = useState<SearchSnapshot>(() =>
    readStored(
      SEARCH_KEY,
      {
        query: '',
        startYear: 2020,
        endYear: new Date().getFullYear(),
        results: [],
        completedQuery: '',
        searched: false
      },
      true
    )
  )
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [andIngest, setAndIngest] = useState(true)
  const [ingestMode, setIngestMode] = useState<'agent' | 'workflow'>('agent')
  const [preview, setPreview] = useState<SearchCandidate | null>(null)
  const [instantPreview, setInstantPreview] = useState<SearchCandidate | null>(
    null
  )
  const [instantLoading, setInstantLoading] = useState(false)
  const [activeImport, setActiveImport] = useState<{
    jobId: string
    arxivId: string
    andIngest: boolean
    meta: SearchCandidate | null
  } | null>(null)
  const sequence = useRef(0)
  const importing = useRef(false)

  /* ── Discovery Feed & Research Profile State ── */
  const [channel, setChannel] = useState<'for-you' | 'trending' | 'saved'>(
    'for-you'
  )
  const [snapshot, setSnapshot] = useState<RecommendationSnapshot | null>(null)
  const [trendingFallback, setTrendingFallback] = useState<RankedCandidate[]>(
    []
  )
  const [trendingLoading, setTrendingLoading] = useState(false)
  const [trendingSort, setTrendingSort] = useState<'hot' | 'match'>('hot')
  const searchForm = useRef<HTMLFormElement>(null)
  const [typeFilter, setTypeFilter] = useState<string>('all')
  const [recState, setRecState] = useState<RecommendationState>({
    bookmarks: {},
    seen_ids: {},
    dismissed_ids: {},
    liked_ids: {},
    saved_later: []
  })
  const [feedLoading, setFeedLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [feedError, setFeedError] = useState('')
  const [progress, setProgress] = useState('')
  const [dismissedUndo, setDismissedUndo] = useState<SearchCandidate | null>(
    null
  )

  const [prefsOpen, setPrefsOpen] = useState(false)
  const [prefs, setPrefs] = useState<RecommendationPreferences | null>(null)
  const [profileText, setProfileText] = useState('')
  const [selectedCats, setSelectedCats] = useState<string[]>([
    'cs.AI',
    'cs.CL',
    'cs.LG',
    'cs.CV'
  ])
  const [focusInput, setFocusInput] = useState('')
  const [excludeInput, setExcludeInput] = useState('')
  const [prefsSaving, setPrefsSaving] = useState(false)
  const [prefsNotice, setPrefsNotice] = useState('')

  const locked = useRef(false)
  const mounted = useRef(true)
  const trendingFetched = useRef(false)

  useEffect(() => {
    writeStored(SEARCH_KEY, search, true)
  }, [search])

  useEffect(() => {
    if (externalQuery?.query) {
      searchForm.current?.scrollIntoView({ block: 'start' })
      setSearch((prev) => ({ ...prev, query: externalQuery.query }))
    }
  }, [externalQuery?.nonce, externalQuery?.query])

  const inputId = arxivIdFromInput(search.query)
  const recent = papers.find((paper) => paper.slug === recentSlug)
  const findKnown = (candidate: { arxiv_id: string }) =>
    papers.find(
      (paper) =>
        (paper.arxiv_id || paper.slug)
          .replace(/^arXiv-/i, '')
          .replace(/v\d+$/, '') === candidate.arxiv_id.replace(/v\d+$/, '')
    )
  const knownInputPaper = inputId ? findKnown({ arxiv_id: inputId }) : undefined

  // Instant metadata preview when pasting an arXiv ID or URL.
  useEffect(() => {
    if (!inputId || knownInputPaper) {
      setInstantPreview(null)
      setInstantLoading(false)
      return
    }
    let cancelled = false
    setInstantLoading(true)
    const timer = window.setTimeout(() => {
      void lookupArxivPaper(inputId)
        .then((meta) => {
          if (!cancelled) setInstantPreview(meta)
        })
        .catch(() => {
          if (!cancelled) setInstantPreview(null)
        })
        .finally(() => {
          if (!cancelled) setInstantLoading(false)
        })
    }, 220)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [inputId, knownInputPaper])

  const importStream = useJobStream(activeImport?.jobId ?? null, {
    onTerminal: (settled) => {
      const current = activeImport
      setActiveImport(null)
      importing.current = false
      setLoading(false)
      if (!current) return
      if (settled.status === 'failed') {
        setError(settled.error || '添加失败，请在任务面板查看原因')
        setNotice('')
        return
      }
      if (settled.status === 'cancelled') {
        setNotice('已停止本次入库与摘要生成任务。')
        return
      }
      const slug = String(settled.result?.slug || current.arxivId)
      if (current.andIngest) {
        setNotice('论文摘要已生成')
        onIngested(slug)
      } else {
        onStage([
          {
            key: current.arxivId,
            slug,
            candidate: current.meta ?? {
              title: current.arxivId,
              arxiv_id: current.arxivId,
              authors: [],
              year: null,
              abstract: '',
              venue: '',
              url: `https://arxiv.org/abs/${current.arxivId}`,
              citation_count: null,
              publication_date: null,
              source: 'arxiv',
              score: null
            }
          }
        ])
        setNotice('论文已添加并选中，点击「生成摘要」继续。')
      }
    }
  })

  const hydratePrefs = useCallback((loaded: RecommendationPreferences) => {
    setPrefs(loaded)
    setProfileText(loaded.research_profile || '')
    setSelectedCats(
      loaded.arxiv_categories && loaded.arxiv_categories.length > 0
        ? loaded.arxiv_categories
        : ['cs.AI', 'cs.CL', 'cs.LG', 'cs.CV']
    )
    setFocusInput(loaded.focus_keywords.join(', '))
    setExcludeInput(loaded.exclude_keywords.join(', '))
  }, [])

  const watch = useCallback(async (jobId: string) => {
    locked.current = true
    setRefreshing(true)
    try {
      const settled = await pollJob(jobId, (update) => {
        if (mounted.current) setProgress(update.progress || '正在更新…')
      })
      if (settled.status === 'failed')
        throw new Error(settled.error || '更新推荐失败')
      const next = await getRecommendationsToday()
      if (mounted.current) setSnapshot(next)
    } catch (err) {
      if (mounted.current)
        setFeedError(
          err instanceof Error ? err.message : '同步失败，请稍后查看任务面板'
        )
    } finally {
      locked.current = false
      if (mounted.current) {
        setRefreshing(false)
        setProgress('')
      }
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    void getRecommendationsToday()
      .then((next) => {
        if (mounted.current) setSnapshot(next)
      })
      .catch((err) => {
        if (mounted.current) setFeedError(String(err.message))
      })
      .finally(() => {
        if (mounted.current) setFeedLoading(false)
      })

    void getRecommendationState()
      .then((st) => {
        if (mounted.current && st) setRecState(st)
      })
      .catch(() => undefined)

    void getRecommendationPreferences()
      .then((loaded) => {
        if (mounted.current && loaded) hydratePrefs(loaded)
      })
      .catch(() => undefined)

    void listJobs({ target: 'recommend_refresh', limit: 1 })
      .then(async (jobs) => {
        if (!mounted.current || locked.current) return
        const active = jobs.find((job) =>
          ['pending', 'running'].includes(job.status)
        )
        if (active) await watch(active.job_id)
      })
      .catch(() => undefined)

    return () => {
      mounted.current = false
    }
  }, [watch, hydratePrefs])

  useEffect(() => {
    if (channel !== 'trending') return
    if (
      trendingFetched.current ||
      (snapshot?.trending_candidates && snapshot.trending_candidates.length > 0)
    ) {
      return
    }
    trendingFetched.current = true
    let cancelled = false
    setTrendingLoading(true)
    void getTrendingPapers({ limit: 20 })
      .then((items) => {
        if (!cancelled) setTrendingFallback(items)
      })
      .catch(() => {
        trendingFetched.current = false
      })
      .finally(() => {
        if (!cancelled) setTrendingLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [channel, snapshot?.trending_candidates])

  function toggle(candidate: SearchCandidate) {
    if (stagedKeys.has(candidate.arxiv_id)) onUnstage?.(candidate.arxiv_id)
    else onStage([{ key: candidate.arxiv_id, candidate, slug: undefined }])
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const query = search.query.trim()
    if (!query || importing.current) return
    const requestId = ++sequence.current
    setError('')
    setNotice('')
    const id = arxivIdFromInput(query)
    if (!id && /arxiv\.org|^arxiv:/i.test(query)) {
      setError('这个 arXiv 链接无法识别，请输入完整链接或论文 ID。')
      return
    }
    if (
      !id &&
      (!Number.isInteger(search.startYear) ||
        !Number.isInteger(search.endYear) ||
        search.startYear < 1991 ||
        search.startYear > search.endYear ||
        search.endYear > new Date().getFullYear())
    ) {
      setFiltersOpen(true)
      setError(
        '请输入有效年份：起始年份不得晚于结束年份，结束年份不得超过今年。'
      )
      return
    }
    setLoading(true)
    try {
      if (id) {
        const known = findKnown({ arxiv_id: id })
        if (known && onOpenPaper) {
          setLoading(false)
          onOpenPaper(known.slug)
          return
        }
        importing.current = true
        setNotice(
          andIngest
            ? '正在下载源码并生成摘要，下方可实时查看检索步骤或随时停止…'
            : '正在下载论文源码…'
        )
        const job = await fetchPaper(id, {
          andIngest,
          mode: andIngest ? ingestMode : undefined
        })
        setActiveImport({
          jobId: job.job_id,
          arxivId: id,
          andIngest,
          meta: instantPreview
        })
      } else {
        const results = await searchPapers({
          q: query,
          start_year: search.startYear,
          end_year: search.endYear
        })
        if (requestId === sequence.current)
          setSearch((prev) => ({
            ...prev,
            results,
            completedQuery: query,
            searched: true
          }))
        if (requestId === sequence.current) setLoading(false)
      }
    } catch (err) {
      importing.current = false
      if (requestId === sequence.current) {
        setError(err instanceof Error ? err.message : '请求失败，请重试')
        setLoading(false)
      }
    }
  }

  async function refresh() {
    if (locked.current) return
    locked.current = true
    setRefreshing(true)
    setFeedError('')
    try {
      const jobs = await listJobs({ target: 'recommend_refresh', limit: 5 })
      const running = jobs.find((job) =>
        ['pending', 'running'].includes(job.status)
      )
      const job = running || (await refreshRecommendations())
      await watch(job.job_id)
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '更新失败')
      locked.current = false
      setRefreshing(false)
    }
  }

  const likedSet = useMemo(
    () => new Set(Object.keys(recState.liked_ids || {})),
    [recState.liked_ids]
  )
  const savedSet = useMemo(
    () =>
      new Set(
        (recState.saved_later || []).map((item) =>
          normalizeArxivKey(item.arxiv_id)
        )
      ),
    [recState.saved_later]
  )

  async function handleToggleLike(candidate: SearchCandidate) {
    const key = normalizeArxivKey(candidate.arxiv_id)
    const isLiked = likedSet.has(key)
    try {
      const next = isLiked
        ? await unlikeRecommendation(candidate.arxiv_id)
        : await likeRecommendation(candidate.arxiv_id, {
            title: candidate.title,
            abstract: candidate.abstract
          })
      setRecState(next)
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '保存反馈失败')
    }
  }

  async function handleToggleSave(
    candidate: SearchCandidate | RankedCandidate
  ) {
    const key = normalizeArxivKey(candidate.arxiv_id)
    const isSaved = savedSet.has(key)
    try {
      const next = isSaved
        ? await removeSavedPaper(candidate.arxiv_id)
        : await savePaperForLater(candidate)
      setRecState(next)
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '更新稍后读失败')
    }
  }

  async function handleDismiss(candidate: SearchCandidate) {
    setFeedError('')
    try {
      const nextState = await dismissRecommendation(candidate.arxiv_id, {
        title: candidate.title,
        abstract: candidate.abstract
      })
      setRecState(nextState)
      setSnapshot((prev) =>
        prev
          ? {
              ...prev,
              candidates: prev.candidates.filter(
                (item) => item.arxiv_id !== candidate.arxiv_id
              ),
              trending_candidates: (prev.trending_candidates || []).filter(
                (item) => item.arxiv_id !== candidate.arxiv_id
              )
            }
          : prev
      )
      setTrendingFallback((prev) =>
        prev.filter((item) => item.arxiv_id !== candidate.arxiv_id)
      )
      setDismissedUndo(candidate)
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '标记不感兴趣失败')
    }
  }

  async function handleUndoDismiss() {
    if (!dismissedUndo) return
    const target = dismissedUndo
    setDismissedUndo(null)
    try {
      const nextState = await undismissRecommendation(target.arxiv_id)
      setRecState(nextState)
      const next = await getRecommendationsToday()
      if (mounted.current && next) {
        const exists = next.candidates.some(
          (item) => item.arxiv_id === target.arxiv_id
        )
        setSnapshot(
          exists
            ? next
            : {
                ...next,
                candidates: [
                  {
                    ...target,
                    reason: 'reason' in target ? String(target.reason) : ''
                  },
                  ...next.candidates
                ]
              }
        )
      }
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '撤销失败')
    }
  }

  async function openPreferencesModal() {
    setPrefsOpen(true)
    setPrefsNotice('')
    if (!prefs) {
      try {
        const loaded = await getRecommendationPreferences()
        hydratePrefs(loaded)
      } catch (err) {
        setFeedError(err instanceof Error ? err.message : '加载研究画像失败')
      }
    }
  }

  async function savePreferences(andRefresh = false) {
    setPrefsSaving(true)
    setPrefsNotice('')
    try {
      const markdown = serializePreferences({
        profile: profileText,
        categories: selectedCats,
        focusText: focusInput,
        excludeText: excludeInput
      })
      const saved = await updateRecommendationPreferences(markdown)
      hydratePrefs(saved)
      if (andRefresh) {
        setPrefsOpen(false)
        void refresh()
      } else {
        setPrefsNotice(
          `画像已保存（${saved.arxiv_categories?.length || selectedCats.length} 个分类 · 关注 ${saved.focus_keywords.length} 项 · 屏蔽 ${saved.exclude_keywords.length} 项）`
        )
      }
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : '保存研究画像失败')
    } finally {
      setPrefsSaving(false)
    }
  }

  const renderCandidate = (
    candidate: SearchCandidate | RankedCandidate,
    extra?: {
      liked?: boolean
      saved?: boolean
      onToggleLike?: () => void
      onToggleSave?: () => void
      onDismiss?: () => void
    }
  ) => {
    const known = findKnown(candidate)
    return (
      <CandidateCard
        key={candidate.arxiv_id}
        candidate={candidate}
        selected={stagedKeys.has(candidate.arxiv_id)}
        liked={extra?.liked}
        saved={extra?.saved}
        status={jobStatus[candidate.arxiv_id]?.status}
        onToggleSelect={() => toggle(candidate)}
        onToggleLike={extra?.onToggleLike}
        onToggleSave={extra?.onToggleSave}
        onPreview={() => setPreview(candidate)}
        onOpenPaper={
          known && onOpenPaper ? () => onOpenPaper(known.slug) : undefined
        }
        onDismiss={extra?.onDismiss}
      />
    )
  }

  function renderWithTriage(
    candidate: SearchCandidate | RankedCandidate,
    allowDismiss = true
  ) {
    const key = normalizeArxivKey(candidate.arxiv_id)
    return renderCandidate(candidate, {
      liked: likedSet.has(key),
      saved: savedSet.has(key),
      onToggleLike: () => void handleToggleLike(candidate),
      onToggleSave: () => void handleToggleSave(candidate),
      onDismiss: allowDismiss ? () => void handleDismiss(candidate) : undefined
    })
  }

  const today = new Date().toLocaleDateString('sv-SE')
  const fresh = snapshot?.date === today
  const unreadableSources = (snapshot?.source_statuses ?? []).filter(
    (item) => item.status === 'unreadable'
  )

  const trendingItems = useMemo(() => {
    const raw =
      snapshot?.trending_candidates && snapshot.trending_candidates.length > 0
        ? snapshot.trending_candidates
        : trendingFallback
    if (trendingSort === 'match') {
      return [...raw].sort(
        (a, b) =>
          (b.jev_relevance ?? b.score ?? 0) - (a.jev_relevance ?? a.score ?? 0)
      )
    }
    return [...raw].sort((a, b) => (b.upvotes || 0) - (a.upvotes || 0))
  }, [snapshot?.trending_candidates, trendingFallback, trendingSort])

  const typeCounts = useMemo(() => {
    const map = new Map<string, number>()
    for (const item of snapshot?.candidates || []) {
      const t = (item.paper_type || '').toLowerCase()
      if (t) map.set(t, (map.get(t) || 0) + 1)
    }
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1])
  }, [snapshot?.candidates])

  const mustReadCount = useMemo(
    () =>
      (snapshot?.candidates || []).filter(
        (c) => typeof c.jev_must_read === 'number' && c.jev_must_read >= 0.65
      ).length,
    [snapshot?.candidates]
  )

  const visibleRecommended = useMemo(() => {
    const items = snapshot?.candidates || []
    if (typeFilter === 'all') return items
    return items.filter(
      (item) => (item.paper_type || '').toLowerCase() === typeFilter
    )
  }, [snapshot?.candidates, typeFilter])

  const savedItems: SavedCandidate[] = recState.saved_later || []
  const likedCount = Object.keys(recState.liked_ids || {}).length
  const dismissedCount = Object.keys(recState.dismissed_ids || {}).length

  const importRunning = Boolean(
    activeImport && !isTerminalJobStatus(importStream.projection.status)
  )

  const activeCategories =
    prefs?.arxiv_categories && prefs.arxiv_categories.length > 0
      ? prefs.arxiv_categories
      : selectedCats

  return (
    <section className="discovery-page">
      <form ref={searchForm} onSubmit={submit} className="discovery-search">
        <DiscoveryBanner>
          <div className="search-shell">
            <Search size={17} className="flex-none text-muted" />
            <input
              aria-label="搜索 arXiv 或添加论文"
              value={search.query}
              onChange={(event) =>
                setSearch((prev) => ({ ...prev, query: event.target.value }))
              }
              placeholder="搜索 arXiv 论文，或粘贴链接 / ID 入库"
            />
            {search.query && (
              <button
                type="button"
                className="rounded-full p-1 text-muted hover:bg-fog hover:text-ink"
                aria-label="清空输入"
                onClick={() =>
                  setSearch((prev) => ({
                    ...prev,
                    query: '',
                    searched: false,
                    results: [],
                    completedQuery: ''
                  }))
                }
              >
                <X size={14} />
              </button>
            )}
            {!inputId && (
              <button
                type="button"
                className={`search-year-trigger ${filtersOpen ? 'is-open' : ''}`}
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen(!filtersOpen)}
                aria-label="筛选 arXiv 发表年份"
                title="筛选 arXiv 发表年份"
              >
                <SlidersHorizontal size={12} />
                <span>
                  年份 {search.startYear}–{search.endYear}
                </span>
              </button>
            )}
            <button
              className="button-primary search-submit"
              disabled={loading || !search.query.trim()}
            >
              {loading ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <ArrowRight size={14} />
              )}
              {inputId
                ? knownInputPaper
                  ? '打开论文'
                  : andIngest
                    ? '一键入库并生成摘要'
                    : '添加论文'
                : '搜索'}
            </button>
          </div>
        </DiscoveryBanner>
        {filtersOpen && !inputId && (
          <div className="mt-2.5 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-canvas px-4 py-2.5 text-xs text-body">
            <span className="text-muted">arXiv 发表年份：</span>
            <label>
              起始年份
              <input
                className="year-input"
                aria-label="起始年份"
                type="number"
                min={1991}
                value={search.startYear || ''}
                onChange={(e) =>
                  setSearch((prev) => ({
                    ...prev,
                    startYear: Number(e.target.value)
                  }))
                }
              />
            </label>
            <label>
              结束年份
              <input
                className="year-input"
                aria-label="结束年份"
                type="number"
                max={new Date().getFullYear()}
                value={search.endYear || ''}
                onChange={(e) =>
                  setSearch((prev) => ({
                    ...prev,
                    endYear: Number(e.target.value)
                  }))
                }
              />
            </label>
          </div>
        )}

        {inputId && !knownInputPaper && (
          <div className="mt-3 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 px-1">
              <label className="check-row text-xs">
                <input
                  type="checkbox"
                  className="check"
                  checked={andIngest}
                  onChange={(e) => setAndIngest(e.target.checked)}
                />
                下载后立即生成论文摘要、前作分析与创新范式
              </label>
              {andIngest && (
                <div className="segmented-control compact">
                  <button
                    type="button"
                    className={ingestMode === 'agent' ? 'is-selected' : ''}
                    onClick={() => setIngestMode('agent')}
                  >
                    Agent 深度摘要
                  </button>
                  <button
                    type="button"
                    className={ingestMode === 'workflow' ? 'is-selected' : ''}
                    onClick={() => setIngestMode('workflow')}
                  >
                    快速摘要
                  </button>
                </div>
              )}
            </div>
            {(instantLoading || instantPreview) && (
              <div
                className="rounded-xl border border-line bg-canvas p-3.5 text-xs shadow-soft"
                aria-label="arXiv 论文即时预览"
              >
                {instantLoading && !instantPreview ? (
                  <p className="flex items-center gap-2 text-muted">
                    <Loader2 size={13} className="animate-spin text-moss" />
                    正在拉取 arXiv:{inputId} 元信息预览…
                  </p>
                ) : instantPreview ? (
                  <>
                    <div className="flex items-start justify-between gap-3">
                      <p className="text-sm font-semibold text-ink">
                        {instantPreview.title}
                      </p>
                      <span className="badge flex-none font-mono">
                        {instantPreview.arxiv_id || inputId}
                      </span>
                    </div>
                    <p className="mt-1 truncate text-muted">
                      {instantPreview.authors.slice(0, 6).join(', ')}
                      {instantPreview.year ? ` · ${instantPreview.year}` : ''}
                    </p>
                    {instantPreview.abstract && (
                      <p className="mt-2 line-clamp-2 leading-5 text-body">
                        {instantPreview.abstract}
                      </p>
                    )}
                  </>
                ) : null}
              </div>
            )}
          </div>
        )}
      </form>
      <div className="explore-grid">
        <div className="explore-main">
          {importRunning && (
            <section
              className="mt-3 rounded-xl border border-moss/35 bg-canvas p-4 text-xs shadow-soft"
              aria-live="polite"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-medium text-ink">
                  <Loader2 size={14} className="animate-spin text-moss" />
                  <span>
                    {importStream.projection.progress ||
                      `正在处理 ${activeImport?.arxivId}…`}
                  </span>
                </div>
                <button
                  type="button"
                  className="inline-flex items-center gap-1 rounded border border-error-line bg-error-soft px-2.5 py-1 text-xs text-error"
                  disabled={importStream.cancelling}
                  onClick={() => void importStream.cancel()}
                >
                  <Square size={10} />
                  {importStream.cancelling ? '停止中…' : '停止任务'}
                </button>
              </div>
              {importStream.projection.toolCalls.length > 0 && (
                <div className="mt-3 space-y-1.5">
                  {importStream.projection.toolCalls.map((call) => (
                    <ToolCallCard key={call.toolCallId} call={call} />
                  ))}
                </div>
              )}
              {importStream.projection.usage &&
                importStream.projection.usage.total_tokens > 0 && (
                  <p className="mt-2.5 text-[11px] text-muted">
                    已用{' '}
                    {importStream.projection.usage.total_tokens.toLocaleString()}{' '}
                    tokens（缓存命中{' '}
                    {importStream.projection.usage.cached_tokens.toLocaleString()}{' '}
                    · 工具调用 {importStream.projection.usage.tool_calls} 次）
                  </p>
                )}
            </section>
          )}

          {error && (
            <div role="alert" className="alert-error mt-3">
              {error}
              {search.searched && (
                <p className="mt-1 text-xs">
                  下方仍显示上次成功检索“{search.completedQuery}”的结果。
                </p>
              )}
            </div>
          )}

          {notice && !importRunning && (
            <p role="status" className="alert-success mt-3">
              {notice}
            </p>
          )}

          {/* ── Clean Switch: Search Results OR Frontier Feed ── */}
          {search.searched ? (
            <section className="mt-5">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2.5">
                <div className="flex items-baseline gap-2">
                  <h2 className="text-[15px] font-semibold text-ink">
                    检索结果
                  </h2>
                  <span className="text-xs text-muted">
                    “{search.completedQuery}” · {search.results.length} 篇
                  </span>
                </div>
                <button
                  type="button"
                  className="inline-flex items-center gap-1 text-xs font-medium text-body transition-colors hover:text-moss"
                  onClick={() =>
                    setSearch((prev) => ({
                      ...prev,
                      searched: false,
                      results: [],
                      completedQuery: ''
                    }))
                  }
                >
                  <ArrowLeft size={13} />
                  返回推荐流
                </button>
              </div>
              {search.results.length ? (
                <div className="candidate-list">
                  {search.results.map((item) => renderCandidate(item))}
                </div>
              ) : (
                <div className="empty-state">
                  <h3 className="text-sm font-semibold text-ink">
                    没有找到匹配的论文
                  </h3>
                  <p className="mt-1.5 text-xs text-body">
                    尝试更短的关键词，或点击搜索框内的年份按钮扩大范围。
                  </p>
                </div>
              )}
            </section>
          ) : (
            <section className="discovery-feed">
              <div className="channel-bar">
                <div
                  className="channel-tabs"
                  role="tablist"
                  aria-label="前沿发现频道"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={channel === 'for-you'}
                    className={`channel-tab ${channel === 'for-you' ? 'is-active' : ''}`}
                    onClick={() => setChannel('for-you')}
                  >
                    <Sparkles size={13} />
                    <span>为你推荐</span>
                    {snapshot && (
                      <span className="channel-count">
                        {snapshot.candidates.length}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={channel === 'trending'}
                    className={`channel-tab ${channel === 'trending' ? 'is-active' : ''}`}
                    onClick={() => setChannel('trending')}
                  >
                    <Flame size={13} />
                    <span>今日热门</span>
                    {trendingItems.length > 0 && (
                      <span className="channel-count">
                        {trendingItems.length}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={channel === 'saved'}
                    className={`channel-tab ${channel === 'saved' ? 'is-active' : ''}`}
                    onClick={() => setChannel('saved')}
                  >
                    <Bookmark size={13} />
                    <span>稍后读</span>
                    {savedItems.length > 0 && (
                      <span className="channel-count">{savedItems.length}</span>
                    )}
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  {channel === 'trending' && (
                    <div className="library-filters-pill">
                      <button
                        type="button"
                        className={trendingSort === 'hot' ? 'is-selected' : ''}
                        onClick={() => setTrendingSort('hot')}
                      >
                        热度
                      </button>
                      <button
                        type="button"
                        className={
                          trendingSort === 'match' ? 'is-selected' : ''
                        }
                        onClick={() => setTrendingSort('match')}
                      >
                        相关度
                      </button>
                    </div>
                  )}
                  <button
                    type="button"
                    className="channel-action-btn profile-action"
                    onClick={() => void openPreferencesModal()}
                    title="编辑研究画像"
                  >
                    <SlidersHorizontal size={13} />
                    <span>画像</span>
                  </button>
                  <button
                    type="button"
                    className="channel-action-btn"
                    disabled={refreshing}
                    onClick={() => void refresh()}
                    title="拉取最新 arXiv 与 HF 热门并重排"
                  >
                    <RefreshCw
                      size={13}
                      className={refreshing ? 'animate-spin' : ''}
                    />
                    <span>{refreshing ? '更新中' : '更新'}</span>
                  </button>
                </div>
              </div>

              {/* Quiet Single-Line Status Strip */}
              <div className="feed-status">
                {channel === 'for-you' && (
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-medium text-ink-soft">
                      {snapshot && !fresh ? '最近推荐' : '今日推荐'}
                    </h2>
                    {snapshot && (
                      <>
                        <span>·</span>
                        <span>{snapshot.date}</span>
                        {!fresh && (
                          <span className="snapshot-age">尚未更新到今天</span>
                        )}
                        {snapshot.jev_used && (
                          <span className="ranking-info inline-flex items-center gap-1 text-moss">
                            <Zap size={11} />
                            Jev 精排{' '}
                            {snapshot.jev_evaluated_count ||
                              snapshot.candidates.length}{' '}
                            篇
                          </span>
                        )}
                      </>
                    )}
                  </div>
                )}
                {channel === 'trending' && (
                  <div className="flex items-center gap-2">
                    <h2 className="font-medium text-ink-soft">
                      Hugging Face Daily Papers
                    </h2>
                    <span>· 社区今日热议 AI/CS 论文</span>
                  </div>
                )}
                {channel === 'saved' && (
                  <div className="flex items-center gap-2">
                    <h2 className="font-medium text-ink-soft">稍后读清单</h2>
                    <span>· 持久保存，不随每日刷新丢失</span>
                  </div>
                )}

                {channel === 'for-you' && typeCounts.length > 0 && (
                  <select
                    className="mobile-type-select"
                    value={typeFilter}
                    aria-label="筛选推荐论文类型"
                    onChange={(e) => setTypeFilter(e.target.value)}
                  >
                    <option value="all">全部类型</option>
                    {typeCounts.map(([type, count]) => (
                      <option key={type} value={type}>
                        {PAPER_TYPE_DISPLAY[type] || type} · {count}
                      </option>
                    ))}
                  </select>
                )}
                {channel === 'for-you' && typeFilter !== 'all' && (
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 text-moss hover:underline"
                    onClick={() => setTypeFilter('all')}
                  >
                    筛选：{PAPER_TYPE_DISPLAY[typeFilter] || typeFilter}
                    <X size={11} />
                  </button>
                )}
              </div>

              {dismissedUndo && (
                <div
                  role="status"
                  className="mb-3 flex items-center justify-between gap-3 rounded-xl border border-line bg-canvas px-3.5 py-2 text-xs text-body"
                >
                  <span className="truncate">
                    已将“{dismissedUndo.title}
                    ”标记为不感兴趣，后续将压低同类方向。
                  </span>
                  <button
                    type="button"
                    className="inline-flex flex-none items-center gap-1 font-medium text-moss hover:underline"
                    onClick={() => void handleUndoDismiss()}
                  >
                    <Undo2 size={12} />
                    撤销
                  </button>
                </div>
              )}

              {feedError && (
                <div role="alert" className="alert-error mb-3">
                  {feedError}
                  <button
                    type="button"
                    className="ml-3 underline"
                    onClick={() => void refresh()}
                  >
                    重试更新
                  </button>
                </div>
              )}

              {progress && (
                <p
                  role="status"
                  className="mb-3 flex items-center gap-2 text-xs text-moss"
                >
                  <Loader2 size={13} className="animate-spin" />
                  {progress}
                </p>
              )}

              {/* Channel 1: For You */}
              {channel === 'for-you' && (
                <>
                  {unreadableSources.length > 0 && (
                    <div
                      role="alert"
                      className="alert-warn mb-3 space-y-1 text-xs"
                    >
                      <p className="flex items-center gap-1.5 font-medium">
                        <AlertTriangle size={13} />
                        部分数据源本次不可读（已保留原抓取游标，不视为无新论文）：
                      </p>
                      {unreadableSources.map((src) => (
                        <p key={src.source} className="pl-5">
                          {src.source.toUpperCase()}：{src.message}
                        </p>
                      ))}
                    </div>
                  )}

                  {snapshot?.degraded && unreadableSources.length === 0 && (
                    <p className="feed-notice">
                      个性化排序暂不可用，当前按候选原始顺序展示；以下论文未经兴趣相似度排序。
                    </p>
                  )}

                  {feedLoading ? (
                    <div className="space-y-3" aria-label="加载推荐中">
                      <div className="loading-skeleton h-28 rounded-xl" />
                      <div className="loading-skeleton h-28 rounded-xl" />
                      <div className="loading-skeleton h-28 rounded-xl" />
                    </div>
                  ) : visibleRecommended.length ? (
                    <div className="candidate-list">
                      {visibleRecommended.map((candidate) =>
                        renderWithTriage(candidate, true)
                      )}
                    </div>
                  ) : (
                    <div className="empty-state">
                      <Sparkles
                        size={22}
                        className="mx-auto mb-2.5 text-muted"
                      />
                      <h3 className="text-sm font-semibold text-ink">
                        {unreadableSources.length > 0
                          ? '数据源暂不可达，请稍后重试'
                          : snapshot
                            ? '当前类型筛选下没有匹配论文'
                            : '还没有今日推荐，点击「更新」开始发现'}
                      </h3>
                      <p className="mt-1.5 text-xs text-body">
                        同步 arXiv 与 Hugging Face
                        最新论文，按你的研究画像精排。
                      </p>
                      <button
                        type="button"
                        className="action-button mt-4"
                        disabled={refreshing}
                        onClick={() => void refresh()}
                      >
                        生成推荐 <ArrowRight size={13} />
                      </button>
                    </div>
                  )}
                </>
              )}

              {/* Channel 2: Today's Trending */}
              {channel === 'trending' &&
                (trendingLoading ? (
                  <div className="space-y-3">
                    <div className="loading-skeleton h-28 rounded-xl" />
                    <div className="loading-skeleton h-28 rounded-xl" />
                  </div>
                ) : trendingItems.length ? (
                  <div className="candidate-list">
                    {trendingItems.map((candidate) =>
                      renderWithTriage(candidate, true)
                    )}
                  </div>
                ) : (
                  <div className="empty-state">
                    <Flame size={22} className="mx-auto mb-2.5 text-muted" />
                    <h3 className="text-sm font-semibold text-ink">
                      暂无今日热门数据
                    </h3>
                    <p className="mt-1.5 text-xs text-body">
                      点击「更新」即可同步 Hugging Face
                      今日热榜与中文一句话亮点。
                    </p>
                  </div>
                ))}

              {/* Channel 3: Read Later */}
              {channel === 'saved' &&
                (savedItems.length ? (
                  <div className="candidate-list">
                    {savedItems.map((candidate) =>
                      renderWithTriage(candidate, false)
                    )}
                  </div>
                ) : (
                  <div className="empty-state">
                    <Bookmark size={22} className="mx-auto mb-2.5 text-muted" />
                    <h3 className="text-sm font-semibold text-ink">
                      稍后读还是空的
                    </h3>
                    <p className="mt-1.5 text-xs text-body">
                      在任意推荐卡片右下角点击书签图标，即可加入稍后读清单。
                    </p>
                  </div>
                ))}
            </section>
          )}
        </div>

        {/* ── Right Sticky Rail (Dynamic, High-Value Only) ── */}
        <aside className="explore-rail" aria-label="探索辅助栏">
          {onOpenLibrary && (
            <LibraryOverview
              papers={papers}
              recent={recent}
              onOpenLibrary={onOpenLibrary}
              onOpenPaper={onOpenPaper}
            />
          )}
          {/* Research Profile Summary Card */}
          <div className="explore-rail-card">
            <div className="flex items-center justify-between gap-2">
              <h2 className="rail-heading">
                <ScanFace size={17} />
                研究画像
              </h2>
              <button
                type="button"
                className="text-xs font-medium text-moss hover:underline"
                onClick={() => void openPreferencesModal()}
              >
                编辑
              </button>
            </div>
            <p className="mt-3 line-clamp-3 text-[13px] leading-6 text-body">
              {prefs?.research_profile?.trim() ||
                '添加关注的研究方向，帮助系统筛选更相关的论文。'}
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {activeCategories.map((cat) => (
                <span key={cat} className="topic-code">
                  {cat}
                </span>
              ))}
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-line pt-2.5 text-[11px] text-muted">
              <span className="inline-flex items-center gap-1.5">
                <ThumbsUp size={13} />
                相关 {likedCount}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <ThumbsDown size={13} />
                不感兴趣 {dismissedCount}
              </span>
            </div>
          </div>

          {/* Paper Type Quick Filter & Today's Digest */}
          {channel === 'for-you' &&
            typeCounts.length > 0 &&
            !search.searched && (
              <div className="explore-rail-card type-summary">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="rail-heading">
                    <Shapes size={17} />
                    论文类型
                  </h2>
                  {mustReadCount > 0 && (
                    <span className="text-[11px] font-medium text-moss">
                      必读 {mustReadCount} 篇
                    </span>
                  )}
                </div>
                <div className="type-breakdown">
                  {[
                    ['all', snapshot?.candidates.length || 0] as const,
                    ...typeCounts
                  ].map(([t, count]) => (
                    <button
                      key={t}
                      type="button"
                      aria-pressed={typeFilter === t}
                      onClick={() => setTypeFilter(t)}
                    >
                      <span>
                        {t === 'all' ? '全部' : PAPER_TYPE_DISPLAY[t] || t}
                      </span>
                      <span className="type-track" aria-hidden="true">
                        <i
                          style={{
                            width:
                              (100 * count) /
                                (snapshot?.candidates.length || 1) +
                              '%'
                          }}
                        />
                      </span>
                      {count}
                    </button>
                  ))}
                </div>
              </div>
            )}
        </aside>
      </div>

      {/* Research Profile Editor Modal */}
      {prefsOpen && (
        <Dialog
          title="我的研究画像与推荐偏好"
          className="candidate-preview"
          onClose={() => setPrefsOpen(false)}
        >
          <div className="space-y-4 p-6 text-xs">
            <p className="text-body">
              结合下方自然语言画像、你的本地论文库以及卡片上的 👍/👎
              反馈，驱动本地向量粗排与 Jev 多维精排。
            </p>
            <label className="field">
              <span className="field-label">
                当前关注方向（越具体，Jev 匹配越准）
              </span>
              <textarea
                aria-label="研究画像描述"
                rows={3}
                className="field-textarea text-xs"
                placeholder="例如：我是一名 AI/CS 博士生，重点关注多模态 Agent、长期记忆、强化学习后训练与工具调用，不太关心医学图像和纯综述。"
                value={profileText}
                onChange={(e) => setProfileText(e.target.value)}
              />
            </label>

            <div>
              <span className="field-label">arXiv 订阅分类</span>
              <div className="flex flex-wrap gap-1.5">
                {AI_CS_CATEGORIES.map((cat) => {
                  const active = selectedCats.includes(cat)
                  return (
                    <button
                      key={cat}
                      type="button"
                      className={`cat-chip ${active ? 'is-active' : ''}`}
                      aria-pressed={active}
                      onClick={() =>
                        setSelectedCats((prev) =>
                          prev.includes(cat)
                            ? prev.filter((c) => c !== cat)
                            : [...prev, cat]
                        )
                      }
                    >
                      {cat}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="field">
                <span className="field-label">关注加权词（逗号分隔）</span>
                <input
                  className="field-input h-9 text-xs"
                  placeholder="agent, memory, RL, multimodal"
                  value={focusInput}
                  onChange={(e) => setFocusInput(e.target.value)}
                />
              </label>
              <label className="field">
                <span className="field-label">屏蔽关键词（逗号分隔）</span>
                <input
                  className="field-input h-9 text-xs"
                  placeholder="medical imaging, radiology, survey"
                  value={excludeInput}
                  onChange={(e) => setExcludeInput(e.target.value)}
                />
              </label>
            </div>

            {prefsNotice && (
              <p role="status" className="text-moss">
                {prefsNotice}
              </p>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
              <button
                type="button"
                className="action-button h-9 text-xs"
                disabled={prefsSaving}
                onClick={() => void savePreferences(false)}
              >
                <Save size={13} />
                {prefsSaving ? '保存中…' : '仅保存'}
              </button>
              <button
                type="button"
                className="button-primary h-9 text-xs"
                disabled={prefsSaving}
                onClick={() => void savePreferences(true)}
              >
                <RefreshCw size={13} />
                保存并立即重排
              </button>
            </div>
          </div>
        </Dialog>
      )}

      {/* Paper Abstract Preview Modal */}
      {preview && (
        <Dialog
          title="论文预览"
          className="candidate-preview"
          onClose={() => setPreview(null)}
        >
          <div className="p-6">
            <p className="eyebrow">ARXIV · {preview.arxiv_id}</p>
            <h3 className="mt-2.5 text-xl font-semibold leading-snug text-ink">
              {preview.title}
            </h3>
            <p className="mt-2 text-xs text-muted">
              {preview.authors.join(', ')}
              {preview.year ? ` · ${preview.year}` : ''}
            </p>
            {preview.display_summary && (
              <p className="mt-4 rounded-xl bg-fog px-3.5 py-2.5 text-sm leading-6 text-ink-soft">
                {preview.display_summary}
              </p>
            )}
            <p className="my-5 whitespace-pre-wrap text-sm leading-7 text-body">
              {preview.abstract ||
                preview.display_summary ||
                '暂无摘要，请查看原文。'}
            </p>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <a
                className="action-button"
                href={`https://arxiv.org/abs/${preview.arxiv_id}`}
                target="_blank"
                rel="noreferrer"
              >
                查看原文 <ExternalLink size={13} />
              </a>
              {findKnown(preview) && onOpenPaper ? (
                <button
                  type="button"
                  className="button-primary h-9"
                  onClick={() => {
                    setPreview(null)
                    onOpenPaper(findKnown(preview)!.slug)
                  }}
                >
                  打开论文
                </button>
              ) : (
                <button
                  type="button"
                  className="button-primary h-9"
                  disabled={['pending', 'running', 'succeeded'].includes(
                    jobStatus[preview.arxiv_id]?.status
                  )}
                  onClick={() => toggle(preview)}
                >
                  {stagedKeys.has(preview.arxiv_id)
                    ? '取消选择'
                    : '选择这篇论文'}
                </button>
              )}
            </div>
          </div>
        </Dialog>
      )}
    </section>
  )
}
