import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  GitBranch,
  Layers,
  Loader2,
  Plus,
  Search
} from 'lucide-react'
import {
  ClustersResponse,
  FoundationPaperItem,
  FoundationsResponse,
  PaperListItem,
  fetchPaper,
  getLineageClusters,
  getLineageFoundations
} from '../api/client'
import useScrollMemory from '../hooks/useScrollMemory'

type Props = {
  papers: PaperListItem[]
  selectedSlug: string | null
  loading: boolean
  error: string | null
  reviewedFilter: boolean | undefined
  onSelect: (slug: string) => void
  onReviewedFilter: (reviewed: boolean | undefined) => void
  query?: string
  onQuery?: (query: string) => void
  onRetry?: () => void
  onSearchInDiscovery?: (query: string) => void
  layout?: 'page' | 'drawer'
}

export default function Dashboard({
  papers,
  selectedSlug,
  loading,
  error,
  reviewedFilter,
  onSelect,
  onReviewedFilter,
  query = '',
  onQuery,
  onRetry,
  onSearchInDiscovery,
  layout = 'drawer'
}: Props) {
  const list = useRef<HTMLDivElement>(null)
  const isPage = layout === 'page'

  const [tab, setTab] = useState<'papers' | 'clusters' | 'foundations'>('papers')
  const [onlyUnread, setOnlyUnread] = useState(true)
  const [foundationsData, setFoundationsData] =
    useState<FoundationsResponse | null>(null)
  const [clustersData, setClustersData] = useState<ClustersResponse | null>(null)
  const [clustersLoading, setClustersLoading] = useState(false)
  const [unreadCount, setUnreadCount] = useState<number | null>(null)
  const [clusterCount, setClusterCount] = useState<number | null>(null)
  const [foundationsLoading, setFoundationsLoading] = useState(false)
  const [foundationsError, setFoundationsError] = useState('')
  const [foundationQuery, setFoundationQuery] = useState('')
  const [ingestingIds, setIngestingIds] = useState<Set<string>>(() => new Set())
  const [submittedIds, setSubmittedIds] = useState<Set<string>>(() => new Set())
  const [ingestNotice, setIngestNotice] = useState('')

  useScrollMemory(
    list,
    `paper-wiki.library-scroll.${layout}.${tab}.${query}.${reviewedFilter}`,
    !loading
  )

  // Prefetch unread foundations & cluster counts in page mode so tab badges stay live.
  useEffect(() => {
    if (!isPage) return
    let cancelled = false
    void getLineageFoundations({ limit: 50, only_unread: true, min_citations: 2 })
      .then((res) => {
        if (!cancelled) {
          setUnreadCount(res.total_foundations)
          if (onlyUnread) setFoundationsData(res)
        }
      })
      .catch(() => undefined)
    void getLineageClusters(2)
      .then((res) => {
        if (!cancelled) {
          setClustersData(res)
          setClusterCount(res.clusters.length)
        }
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [isPage, papers.length])

  // Load clusters if user switches to clusters tab before prefetch completes.
  useEffect(() => {
    if (!isPage || tab !== 'clusters' || clustersData) return
    let cancelled = false
    setClustersLoading(true)
    void getLineageClusters(2)
      .then((res) => {
        if (!cancelled) {
          setClustersData(res)
          setClusterCount(res.clusters.length)
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setClustersLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isPage, tab, clustersData])

  // Load foundations list whenever switching tab or toggling onlyUnread.
  useEffect(() => {
    if (!isPage || tab !== 'foundations') return
    let cancelled = false
    setFoundationsLoading(true)
    setFoundationsError('')
    void getLineageFoundations({
      limit: 60,
      only_unread: onlyUnread,
      min_citations: 2
    })
      .then((res) => {
        if (!cancelled) {
          setFoundationsData(res)
          if (onlyUnread) setUnreadCount(res.total_foundations)
        }
      })
      .catch((err) => {
        if (!cancelled)
          setFoundationsError(
            err instanceof Error ? err.message : '加载高频基石失败'
          )
      })
      .finally(() => {
        if (!cancelled) setFoundationsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isPage, tab, onlyUnread])

  const filteredFoundations = useMemo(() => {
    const items = foundationsData?.foundations || []
    const needle = foundationQuery.trim().toLowerCase()
    if (!needle) return items
    return items.filter(
      (item) =>
        item.title.toLowerCase().includes(needle) ||
        item.authors.toLowerCase().includes(needle) ||
        (item.arxiv_id || '').toLowerCase().includes(needle) ||
        item.citing_papers.some((p) => p.title.toLowerCase().includes(needle))
    )
  }, [foundationsData?.foundations, foundationQuery])

  async function handleQuickIngest(item: FoundationPaperItem) {
    const aid = item.arxiv_id
    if (!aid || ingestingIds.has(aid) || submittedIds.has(aid)) return
    setIngestingIds((prev) => new Set(prev).add(aid))
    setFoundationsError('')
    try {
      await fetchPaper(aid, { andIngest: true, mode: 'agent' })
      setSubmittedIds((prev) => new Set(prev).add(aid))
      setIngestNotice(
        `已提交「${item.title}」(${aid}) 入库与摘要生成任务，可在右上角任务中心查看进度。`
      )
    } catch (err) {
      setFoundationsError(
        err instanceof Error ? err.message : `提交 ${aid} 入库失败`
      )
    } finally {
      setIngestingIds((prev) => {
        const next = new Set(prev)
        next.delete(aid)
        return next
      })
    }
  }

  return (
    <section
      className={isPage ? 'library-page' : 'library-panel'}
      aria-label="论文库"
    >
      <header className={isPage ? 'library-page-header' : 'library-header'}>
        {isPage ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="eyebrow">YOUR LIBRARY &amp; LINEAGE</p>
                <div className="mt-1.5 flex flex-wrap items-center gap-3">
                  <h1 className="library-page-title">论文库</h1>
                  <div
                    className="channel-tabs"
                    role="tablist"
                    aria-label="论文库视图切换"
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === 'papers'}
                      className={`channel-tab ${tab === 'papers' ? 'is-active' : ''}`}
                      onClick={() => setTab('papers')}
                    >
                      <BookOpen size={13} />
                      <span>已收录论文</span>
                      <span className="channel-count">{papers.length}</span>
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === 'clusters'}
                      className={`channel-tab ${tab === 'clusters' ? 'is-active' : ''}`}
                      onClick={() => setTab('clusters')}
                    >
                      <Layers size={13} />
                      <span>研究脉络簇</span>
                      {clusterCount !== null && (
                        <span className="channel-count">{clusterCount}</span>
                      )}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === 'foundations'}
                      className={`channel-tab ${tab === 'foundations' ? 'is-active' : ''}`}
                      onClick={() => setTab('foundations')}
                    >
                      <GitBranch size={13} />
                      <span>高频基石 · 待补课</span>
                      {unreadCount !== null && (
                        <span className="channel-count">{unreadCount}</span>
                      )}
                    </button>
                  </div>
                </div>
              </div>

              {tab === 'papers' ? (
                <div className="flex flex-wrap items-center gap-3">
                  <label className="library-search library-search-page">
                    <Search size={15} />
                    <input
                      aria-label="搜索我的论文"
                      placeholder="搜索标题、作者或 arXiv ID…"
                      value={query}
                      onChange={(e) => onQuery?.(e.target.value)}
                    />
                  </label>
                  <div className="library-filters-pill" aria-label="核验筛选">
                    {[
                      { label: '全部', value: undefined },
                      { label: '待核验', value: false },
                      { label: '已核验', value: true }
                    ].map((item) => (
                      <button
                        key={item.label}
                        type="button"
                        aria-pressed={reviewedFilter === item.value}
                        className={
                          reviewedFilter === item.value ? 'is-selected' : ''
                        }
                        onClick={() => onReviewedFilter(item.value)}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                </div>
              ) : tab === 'foundations' ? (
                <div className="flex flex-wrap items-center gap-3">
                  <label className="library-search library-search-page">
                    <Search size={15} />
                    <input
                      aria-label="筛选高频基石论文"
                      placeholder="搜索基石论文或关联论文…"
                      value={foundationQuery}
                      onChange={(e) => setFoundationQuery(e.target.value)}
                    />
                  </label>
                  <div className="library-filters-pill" aria-label="基石收录筛选">
                    <button
                      type="button"
                      aria-pressed={onlyUnread}
                      className={onlyUnread ? 'is-selected' : ''}
                      onClick={() => setOnlyUnread(true)}
                    >
                      仅看未收录
                    </button>
                    <button
                      type="button"
                      aria-pressed={!onlyUnread}
                      className={!onlyUnread ? 'is-selected' : ''}
                      onClick={() => setOnlyUnread(false)}
                    >
                      全部高频基石
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        ) : (
          <>
            <label className="library-search">
              <Search size={14} />
              <input
                aria-label="搜索我的论文"
                placeholder="搜索标题、作者或 ID"
                value={query}
                onChange={(e) => onQuery?.(e.target.value)}
              />
            </label>
            <div className="library-filters" aria-label="核验筛选">
              {[
                { label: '全部', value: undefined },
                { label: '待核验', value: false },
                { label: '已核验', value: true }
              ].map((item) => (
                <button
                  key={item.label}
                  type="button"
                  aria-pressed={reviewedFilter === item.value}
                  className={reviewedFilter === item.value ? 'is-selected' : ''}
                  onClick={() => onReviewedFilter(item.value)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </>
        )}
      </header>

      {error && tab === 'papers' && (
        <div role="alert" className="alert-error m-3">
          {error}
          <button className="ml-2 underline" onClick={onRetry}>
            重试
          </button>
        </div>
      )}

      {isPage && tab === 'clusters' ? (
        <div ref={list} className="library-page-grid-wrap">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
            <p>
              由 NetworkX 内存图基于直接引用与共引前作自动社区发现：已将{' '}
              <strong className="text-ink">
                {clustersData?.clustered_papers ?? 0} /{' '}
                {clustersData?.total_papers ?? papers.length}
              </strong>{' '}
              篇论文归入{' '}
              <strong className="text-ink">
                {clustersData?.clusters.length ?? 0}
              </strong>{' '}
              个自然研究脉络簇（零人工打标）。
            </p>
          </div>

          {clustersLoading && !clustersData ? (
            <div className="space-y-3">
              <div className="loading-skeleton h-36 rounded-2xl" />
              <div className="loading-skeleton h-36 rounded-2xl" />
            </div>
          ) : !clustersData?.clusters.length ? (
            <div className="empty-state my-8">
              <Layers size={24} className="mx-auto mb-3 text-muted" />
              <p className="text-sm font-medium text-ink">
                暂未形成明显的研究脉络簇
              </p>
              <p className="mt-1.5 text-xs text-body">
                随着收录更多相关方向论文，系统会自动把共享前作的论文聚合成簇。
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {clustersData.clusters.map((cluster) => (
                <article key={cluster.cluster_id} className="candidate-card">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center rounded-md bg-moss-soft px-2 py-0.5 text-xs font-semibold text-moss">
                        簇 #{cluster.cluster_id}
                      </span>
                      <h2 className="text-base font-semibold text-ink">
                        {cluster.label}
                      </h2>
                    </div>
                    <span className="text-xs text-muted">
                      {cluster.paper_count} 篇论文
                    </span>
                  </div>

                  {cluster.top_foundations.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span className="text-muted">核心共同基石：</span>
                      {cluster.top_foundations.map((f) =>
                        f.in_library && f.library_slug ? (
                          <button
                            key={f.key}
                            type="button"
                            className="rounded-md border border-moss/30 bg-moss-soft px-2 py-0.5 font-medium text-moss hover:bg-moss hover:text-white"
                            onClick={() => onSelect(f.library_slug!)}
                          >
                            {f.title.length > 32
                              ? `${f.title.slice(0, 32)}…`
                              : f.title}{' '}
                            ({f.cited_count})
                          </button>
                        ) : f.arxiv_id ? (
                          <a
                            key={f.key}
                            href={`https://arxiv.org/abs/${f.arxiv_id}`}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-md bg-fog px-2 py-0.5 text-ink-soft hover:text-moss"
                          >
                            {f.title.length > 32
                              ? `${f.title.slice(0, 32)}…`
                              : f.title}{' '}
                            ({f.cited_count})
                            <ExternalLink size={10} />
                          </a>
                        ) : (
                          <span
                            key={f.key}
                            className="rounded-md bg-fog px-2 py-0.5 text-ink-soft"
                          >
                            {f.title.length > 32
                              ? `${f.title.slice(0, 32)}…`
                              : f.title}{' '}
                            ({f.cited_count})
                          </span>
                        )
                      )}
                    </div>
                  )}

                  <div className="mt-3 grid gap-2 border-t border-line/70 pt-3 sm:grid-cols-2 lg:grid-cols-3">
                    {cluster.papers.map((paper) => (
                      <button
                        key={paper.slug}
                        type="button"
                        className="group flex flex-col rounded-xl border border-line bg-fog/40 p-3 text-left transition hover:border-moss/40 hover:bg-canvas"
                        onClick={() => onSelect(paper.slug)}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="line-clamp-2 text-xs font-semibold leading-snug text-ink group-hover:text-moss">
                            {paper.title}
                          </span>
                          <ArrowUpRight
                            size={12}
                            className="mt-0.5 flex-none text-muted group-hover:text-moss"
                          />
                        </div>
                        <span className="mt-1.5 text-[11px] text-muted">
                          {paper.year || '—'}
                          {paper.primary_pattern
                            ? ` · ${paper.primary_pattern}`
                            : ''}
                          {paper.connection_count > 0
                            ? ` · ${paper.connection_count} 关联`
                            : ''}
                        </span>
                      </button>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      ) : isPage && tab === 'foundations' ? (
        <div ref={list} className="library-page-grid-wrap">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
            <p>
              自动从库内{' '}
              <strong className="text-ink">
                {foundationsData?.total_papers ?? papers.length}
              </strong>{' '}
              篇论文的{' '}
              <strong className="text-ink">
                {foundationsData?.total_relations ?? 0}
              </strong>{' '}
              条前作脉络实时聚合，无需人工核验即可发现最值得补课的核心基石工作。
            </p>
          </div>

          {ingestNotice && (
            <p role="status" className="alert-success mb-4 text-xs">
              {ingestNotice}
            </p>
          )}
          {foundationsError && (
            <div role="alert" className="alert-error mb-4 text-xs">
              {foundationsError}
            </div>
          )}

          {foundationsLoading && !foundationsData ? (
            <div className="space-y-3">
              <div className="loading-skeleton h-28 rounded-2xl" />
              <div className="loading-skeleton h-28 rounded-2xl" />
              <div className="loading-skeleton h-28 rounded-2xl" />
            </div>
          ) : !filteredFoundations.length ? (
            <div className="empty-state my-8">
              <GitBranch size={24} className="mx-auto mb-3 text-muted" />
              <p className="text-sm font-medium text-ink">
                {foundationQuery
                  ? '没有匹配的高频基石论文'
                  : '暂无被多篇论文共同依赖的基石论文'}
              </p>
              <p className="mt-1.5 text-xs text-body">
                随着收录更多带前作分析的论文，这里会自动浮现你的研究树主干。
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {filteredFoundations.map((item) => {
                const isIngesting = Boolean(
                  item.arxiv_id && ingestingIds.has(item.arxiv_id)
                )
                const isSubmitted = Boolean(
                  item.arxiv_id && submittedIds.has(item.arxiv_id)
                )
                const roleEntries = Object.entries(item.roles)
                return (
                  <article key={item.key} className="candidate-card">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="inline-flex items-center rounded-md bg-moss-soft px-2 py-0.5 text-xs font-semibold text-moss">
                            {item.cited_count} 篇依赖
                          </span>
                          {typeof item.authority_score === 'number' &&
                            item.authority_score > 0 && (
                              <span
                                className="inline-flex items-center rounded-md bg-fog px-1.5 py-0.5 text-[11px] font-medium text-ink-soft"
                                title="基于 NetworkX PageRank 计算的库内引文核心度（满分 100）"
                              >
                                核心度 {Math.round(item.authority_score)}
                              </span>
                            )}
                          <h2 className="text-[15.5px] font-semibold leading-snug text-ink">
                            {item.title}
                          </h2>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                          {item.authors && (
                            <span className="max-w-md truncate">
                              {item.authors}
                            </span>
                          )}
                          {item.year && (
                            <>
                              {item.authors && <span>·</span>}
                              <span>{item.year}</span>
                            </>
                          )}
                          {item.arxiv_id && (
                            <>
                              <span>·</span>
                              <a
                                className="inline-flex items-center gap-0.5 font-mono text-[11px] hover:text-moss"
                                href={`https://arxiv.org/abs/${item.arxiv_id}`}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {item.arxiv_id}
                                <ExternalLink size={10} />
                              </a>
                            </>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-none items-center gap-2">
                        {item.in_library && item.library_slug ? (
                          <button
                            type="button"
                            className="candidate-open-pill"
                            onClick={() => onSelect(item.library_slug!)}
                          >
                            已收录 · 打开
                            <ArrowUpRight size={12} />
                          </button>
                        ) : item.arxiv_id ? (
                          <button
                            type="button"
                            disabled={isIngesting || isSubmitted}
                            className={`candidate-stage-pill h-8 px-3 text-xs ${isSubmitted ? 'is-selected' : ''}`}
                            onClick={() => void handleQuickIngest(item)}
                          >
                            {isIngesting ? (
                              <>
                                <Loader2 size={12} className="animate-spin" />
                                提交中…
                              </>
                            ) : isSubmitted ? (
                              <>
                                <Check size={12} />
                                已加入生成
                              </>
                            ) : (
                              <>
                                <Plus size={12} />
                                一键补课生成摘要
                              </>
                            )}
                          </button>
                        ) : onSearchInDiscovery ? (
                          <button
                            type="button"
                            className="action-button h-8 px-3 text-xs"
                            onClick={() => onSearchInDiscovery(item.title)}
                          >
                            <Search size={12} />
                            去发现页搜索
                          </button>
                        ) : null}
                      </div>
                    </div>

                    {roleEntries.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                        {roleEntries.map(([role, count]) => (
                          <span
                            key={role}
                            className="rounded-md bg-fog px-2 py-0.5 text-[11px] text-ink-soft"
                          >
                            {role} ×{count}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="mt-3 border-t border-line/70 pt-2.5">
                      <p className="mb-1.5 text-[11px] font-medium text-muted">
                        库内依赖此工作的论文（点击跳转）：
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {item.citing_papers.map((ref) => (
                          <button
                            key={`${ref.slug}-${ref.role}`}
                            type="button"
                            className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-line bg-fog/70 px-2.5 py-1 text-left text-[11.5px] text-ink-soft transition-colors hover:border-moss/40 hover:text-moss"
                            title={
                              ref.relationship_sentence ||
                              `${ref.title}（${ref.role}）`
                            }
                            onClick={() => onSelect(ref.slug)}
                          >
                            <span className="max-w-[240px] truncate">
                              {ref.title}
                            </span>
                            {ref.role && (
                              <span className="flex-none text-[10px] text-muted">
                                · {ref.role}
                              </span>
                            )}
                          </button>
                        ))}
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </div>
      ) : (
        <div
          ref={list}
          className={isPage ? 'library-page-grid-wrap' : 'library-list'}
          aria-busy={loading}
        >
          {loading && !papers.length ? (
            <div className={isPage ? 'library-grid' : 'space-y-3 p-4'}>
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="loading-skeleton h-36 rounded-2xl" />
              ))}
            </div>
          ) : !papers.length ? (
            <div className="empty-state my-10">
              <FileText size={26} className="mx-auto mb-3 text-muted" />
              <p className="text-sm font-medium text-ink">
                {query || reviewedFilter !== undefined
                  ? '没有符合条件的论文'
                  : '从第一篇论文开始'}
              </p>
              <p className="mt-2 text-xs leading-6 text-body">
                {query || reviewedFilter !== undefined
                  ? '调整搜索词或核验筛选后再试。'
                  : '去发现页搜索或粘贴 arXiv ID 添加论文。'}
              </p>
            </div>
          ) : isPage ? (
            <div className="library-grid">
              {papers.map((paper) => (
                <button
                  key={paper.slug}
                  type="button"
                  className={`library-card group ${selectedSlug === paper.slug ? 'is-selected' : ''}`}
                  aria-current={selectedSlug === paper.slug ? 'true' : undefined}
                  onClick={() => onSelect(paper.slug)}
                >
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="meta-chip">
                        {paper.venue || 'arXiv'}
                        {paper.year ? ` · ${paper.year}` : ''}
                      </span>
                      {paper.primary_pattern && (
                        <span className="meta-chip is-amber">
                          {paper.primary_pattern_name || paper.primary_pattern}
                        </span>
                      )}
                    </div>
                    <span
                      className={`inline-flex flex-none items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        paper.reviewed
                          ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                          : 'bg-fog text-muted'
                      }`}
                    >
                      {paper.reviewed ? (
                        <>
                          <CheckCircle2 size={11} aria-label="已核验" />
                          已核验
                        </>
                      ) : (
                        <>
                          <Clock size={11} />
                          待核验
                        </>
                      )}
                    </span>
                  </div>

                  <h2 className="library-card-title">{paper.title}</h2>

                  <p className="mt-1.5 truncate text-xs text-muted">
                    {paper.authors.slice(0, 3).join(', ') || paper.slug}
                    {paper.authors.length > 3 ? ' et al.' : ''}
                  </p>

                  <p className="mt-2.5 line-clamp-2 text-[13px] leading-6 text-body">
                    {paper.abstract || '打开查看论文摘要与原文对照'}
                  </p>

                  <div className="mt-auto flex items-center justify-between pt-4 text-[11px] text-muted">
                    <span className="font-mono">
                      {paper.arxiv_id || paper.slug}
                    </span>
                    <span className="inline-flex items-center gap-1 font-medium text-moss opacity-0 transition-opacity group-hover:opacity-100">
                      查看摘要 <ArrowUpRight size={12} />
                    </span>
                  </div>
                </button>
              ))}
            </div>
          ) : (
            papers.map((paper) => (
              <button
                key={paper.slug}
                type="button"
                className={`library-item ${selectedSlug === paper.slug ? 'is-selected' : ''}`}
                aria-current={selectedSlug === paper.slug ? 'true' : undefined}
                onClick={() => onSelect(paper.slug)}
              >
                <div className="flex items-start gap-2">
                  <h2>{paper.title}</h2>
                  {paper.reviewed && (
                    <CheckCircle2
                      className="mt-1 flex-none text-emerald-600 dark:text-emerald-400"
                      size={13}
                      aria-label="已核验"
                    />
                  )}
                </div>
                <p className="mt-1.5 truncate text-xs text-muted">
                  {paper.authors.slice(0, 2).join(', ') || paper.slug}
                  {paper.year ? ` · ${paper.year}` : ''}
                </p>
                <div className="mt-2 flex items-center gap-2 text-[10px] text-muted">
                  {paper.venue && <span>{paper.venue}</span>}
                  <span>{paper.reviewed ? '已核验' : '待核验'}</span>
                  {paper.primary_pattern && (
                    <span className="ml-auto font-medium text-copper">
                      {paper.primary_pattern}
                    </span>
                  )}
                </div>
              </button>
            ))
          )}
        </div>
      )}
    </section>
  )
}
