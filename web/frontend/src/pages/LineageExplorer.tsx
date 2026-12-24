import { useEffect, useMemo, useState } from 'react'
import {
  ArrowUpRight,
  Check,
  ExternalLink,
  GitBranch,
  Layers,
  Loader2,
  Minus,
  Plus,
  RotateCcw,
  Search
} from 'lucide-react'
import {
  ClusterGraph,
  ClusterGraphNode,
  ClustersResponse,
  FoundationPaperItem,
  FoundationsResponse,
  fetchPaper,
  getClusterGraph,
  getLineageClusters,
  getLineageFoundations
} from '../api/client'
import { normalizeQuotes } from '../utils/textFormat'

type Props = {
  onOpenPaper: (slug: string) => void
  onSearchInDiscovery?: (query: string) => void
}

type PositionedNode = ClusterGraphNode & {
  x: number
  y: number
  w: number
  h: number
  yearBucket: number
}

function truncateText(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text
  return `${text.slice(0, maxChars - 1)}…`
}

export default function LineageExplorer({
  onOpenPaper,
  onSearchInDiscovery
}: Props) {
  const [mode, setMode] = useState<'graph' | 'foundations'>('graph')
  const [clustersRes, setClustersRes] = useState<ClustersResponse | null>(null)
  const [selectedClusterId, setSelectedClusterId] = useState<number | null>(null)
  const [graph, setGraph] = useState<ClusterGraph | null>(null)
  const [loadingClusters, setLoadingClusters] = useState(true)
  const [loadingGraph, setLoadingGraph] = useState(false)
  const [error, setError] = useState('')

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)

  // Foundations tab state
  const [onlyUnread, setOnlyUnread] = useState(true)
  const [foundationsRes, setFoundationsRes] =
    useState<FoundationsResponse | null>(null)
  const [unreadCount, setUnreadCount] = useState<number | null>(null)
  const [foundationQuery, setFoundationQuery] = useState('')
  const [ingestingIds, setIngestingIds] = useState<Set<string>>(() => new Set())
  const [submittedIds, setSubmittedIds] = useState<Set<string>>(() => new Set())
  const [notice, setNotice] = useState('')

  // Initial load: clusters + unread foundation badge count
  useEffect(() => {
    let cancelled = false
    setLoadingClusters(true)
    void getLineageClusters(2)
      .then((res) => {
        if (cancelled) return
        setClustersRes(res)
        if (res.clusters.length > 0) {
          setSelectedClusterId((prev) => prev ?? res.clusters[0].cluster_id)
        }
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : '加载研究脉络失败')
      })
      .finally(() => {
        if (!cancelled) setLoadingClusters(false)
      })

    void getLineageFoundations({ limit: 60, only_unread: true, min_citations: 2 })
      .then((res) => {
        if (!cancelled) {
          setUnreadCount(res.total_foundations)
          setFoundationsRes(res)
        }
      })
      .catch(() => undefined)

    return () => {
      cancelled = true
    }
  }, [])

  // Fetch selected cluster graph
  useEffect(() => {
    if (selectedClusterId === null) return
    let cancelled = false
    setLoadingGraph(true)
    setError('')
    void getClusterGraph(selectedClusterId, 8)
      .then((res) => {
        if (cancelled) return
        setGraph(res)
        // Auto-select the highest-authority node so the right inspector is immediately useful
        const lead = [...res.nodes].sort(
          (a, b) =>
            b.authority_score - a.authority_score ||
            b.cited_count - a.cited_count
        )[0]
        setSelectedNodeId(lead?.id ?? null)
        setHoveredNodeId(null)
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : '加载脉络图失败')
      })
      .finally(() => {
        if (!cancelled) setLoadingGraph(false)
      })
    return () => {
      cancelled = true
    }
  }, [selectedClusterId])

  // Refresh foundations when toggling onlyUnread
  useEffect(() => {
    if (mode !== 'foundations') return
    let cancelled = false
    void getLineageFoundations({
      limit: 60,
      only_unread: onlyUnread,
      min_citations: 2
    })
      .then((res) => {
        if (!cancelled) {
          setFoundationsRes(res)
          if (onlyUnread) setUnreadCount(res.total_foundations)
        }
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : '加载高频基石失败')
      })
    return () => {
      cancelled = true
    }
  }, [mode, onlyUnread])

  // Compute chronological left-to-right timeline layout
  const timeline = useMemo(() => {
    if (!graph || !graph.nodes.length) return null

    // Assign year buckets (unknown years default to earliest known year or 2024)
    const knownYears = graph.nodes
      .map((n) => n.year)
      .filter((y): y is number => typeof y === 'number' && y >= 1990)
    const fallbackYear = knownYears.length ? Math.min(...knownYears) : 2024

    const byYear = new Map<number, ClusterGraphNode[]>()
    for (const node of graph.nodes) {
      const y =
        typeof node.year === 'number' && node.year >= 1990
          ? node.year
          : fallbackYear
      const bucket = byYear.get(y) || []
      bucket.push(node)
      byYear.set(y, bucket)
    }

    const years = Array.from(byYear.keys()).sort((a, b) => a - b)
    const nodeW = 184
    const nodeH = 48
    const colGap = 64
    const rowGap = 16
    const padX = 28
    const headerH = 44
    const padBottom = 28

    const maxRows = Math.max(
      ...years.map((y) => (byYear.get(y) || []).length),
      1
    )
    const width = Math.max(
      760,
      padX * 2 + years.length * nodeW + Math.max(0, years.length - 1) * colGap
    )
    const height = Math.max(
      420,
      headerH + padBottom + maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap
    )

    const positioned = new Map<string, PositionedNode>()
    const columns: Array<{ year: number; x: number; count: number }> = []

    years.forEach((year, colIdx) => {
      const items = [...(byYear.get(year) || [])].sort(
        (a, b) =>
          Number(b.in_library) - Number(a.in_library) ||
          b.authority_score - a.authority_score ||
          b.cited_count - a.cited_count ||
          a.title.localeCompare(b.title)
      )
      const x = padX + colIdx * (nodeW + colGap)
      columns.push({ year, x, count: items.length })

      const colHeight = items.length * nodeH + Math.max(0, items.length - 1) * rowGap
      const startY = headerH + Math.round((height - headerH - padBottom - colHeight) / 2)
      items.forEach((item, rowIdx) => {
        positioned.set(item.id, {
          ...item,
          x,
          y: startY + rowIdx * (nodeH + rowGap),
          w: nodeW,
          h: nodeH,
          yearBucket: year
        })
      })
    })

    return {
      width,
      height,
      columns,
      positioned,
      nodes: Array.from(positioned.values())
    }
  }, [graph])

  const focusNodeId = hoveredNodeId ?? selectedNodeId

  const neighborIds = useMemo(() => {
    const set = new Set<string>()
    if (!focusNodeId || !graph) return set
    set.add(focusNodeId)
    for (const edge of graph.edges) {
      if (edge.source === focusNodeId) set.add(edge.target)
      if (edge.target === focusNodeId) set.add(edge.source)
    }
    return set
  }, [focusNodeId, graph])

  const selectedNode = useMemo(
    () => graph?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [graph, selectedNodeId]
  )

  const selectedConnections = useMemo(() => {
    if (!selectedNode || !graph) return { incoming: [], outgoing: [] }
    const byId = new Map(graph.nodes.map((n) => [n.id, n]))
    const incoming = graph.edges
      .filter((e) => e.target === selectedNode.id)
      .map((e) => ({ edge: e, node: byId.get(e.source) }))
      .filter((x): x is { edge: typeof x.edge; node: ClusterGraphNode } =>
        Boolean(x.node)
      )
    const outgoing = graph.edges
      .filter((e) => e.source === selectedNode.id)
      .map((e) => ({ edge: e, node: byId.get(e.target) }))
      .filter((x): x is { edge: typeof x.edge; node: ClusterGraphNode } =>
        Boolean(x.node)
      )
    return { incoming, outgoing }
  }, [graph, selectedNode])

  const filteredFoundations = useMemo(() => {
    const items = foundationsRes?.foundations || []
    const needle = foundationQuery.trim().toLowerCase()
    if (!needle) return items
    return items.filter(
      (item) =>
        item.title.toLowerCase().includes(needle) ||
        item.authors.toLowerCase().includes(needle) ||
        (item.arxiv_id || '').toLowerCase().includes(needle) ||
        item.citing_papers.some((p) => p.title.toLowerCase().includes(needle))
    )
  }, [foundationsRes?.foundations, foundationQuery])

  async function handleQuickIngest(arxivId: string, title: string) {
    if (!arxivId || ingestingIds.has(arxivId) || submittedIds.has(arxivId)) return
    setIngestingIds((prev) => new Set(prev).add(arxivId))
    setError('')
    try {
      await fetchPaper(arxivId, { andIngest: true, mode: 'agent' })
      setSubmittedIds((prev) => new Set(prev).add(arxivId))
      setNotice(
        `已提交「${title}」(${arxivId}) 入库与摘要生成任务，可在右上角任务中心查看进度。`
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : `提交 ${arxivId} 入库失败`)
    } finally {
      setIngestingIds((prev) => {
        const next = new Set(prev)
        next.delete(arxivId)
        return next
      })
    }
  }

  return (
    <section
      className="flex h-full min-h-0 flex-col bg-paper"
      aria-label="脉络图谱"
    >
      {/* Top Toolbar */}
      <header className="flex flex-none flex-wrap items-center justify-between gap-3 border-b border-line bg-canvas px-6 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <GitBranch size={17} className="text-moss" />
            <h1 className="text-base font-bold text-ink">脉络图谱</h1>
          </div>
          <div
            className="channel-tabs"
            role="tablist"
            aria-label="脉络视图切换"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'graph'}
              className={`channel-tab ${mode === 'graph' ? 'is-active' : ''}`}
              onClick={() => setMode('graph')}
            >
              <Layers size={13} />
              <span>脉络时间轴图谱</span>
              {clustersRes && (
                <span className="channel-count">
                  {clustersRes.clusters.length}
                </span>
              )}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'foundations'}
              className={`channel-tab ${mode === 'foundations' ? 'is-active' : ''}`}
              onClick={() => setMode('foundations')}
            >
              <GitBranch size={13} />
              <span>高频基石 · 待补课</span>
              {unreadCount !== null && (
                <span className="channel-count">{unreadCount}</span>
              )}
            </button>
          </div>
        </div>

        {mode === 'graph' ? (
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <span className="hidden items-center gap-1.5 md:inline-flex">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-moss bg-moss-soft" />
              库内已收录
            </span>
            <span className="hidden items-center gap-1.5 md:inline-flex">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-dashed border-line-strong bg-canvas" />
              高频未读基石
            </span>
            <div className="flex items-center gap-1 rounded-lg border border-line bg-fog/60 p-0.5">
              <button
                type="button"
                className="rounded p-1 hover:bg-canvas hover:text-ink"
                aria-label="缩小画布"
                onClick={() => setZoom((z) => Math.max(0.7, +(z - 0.1).toFixed(2)))}
              >
                <Minus size={12} />
              </button>
              <span className="min-w-[42px] text-center font-mono text-[11px] text-ink">
                {Math.round(zoom * 100)}%
              </span>
              <button
                type="button"
                className="rounded p-1 hover:bg-canvas hover:text-ink"
                aria-label="放大画布"
                onClick={() => setZoom((z) => Math.min(1.5, +(z + 0.1).toFixed(2)))}
              >
                <Plus size={12} />
              </button>
              <button
                type="button"
                className="rounded p-1 hover:bg-canvas hover:text-ink"
                aria-label="重置缩放"
                onClick={() => setZoom(1)}
              >
                <RotateCcw size={12} />
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2.5">
            <label className="library-search h-8 w-56">
              <Search size={13} />
              <input
                aria-label="筛选高频基石"
                placeholder="搜索基石论文或关联论文…"
                value={foundationQuery}
                onChange={(e) => setFoundationQuery(e.target.value)}
              />
            </label>
            <div className="library-filters-pill">
              <button
                type="button"
                className={onlyUnread ? 'is-selected' : ''}
                onClick={() => setOnlyUnread(true)}
              >
                仅看未收录
              </button>
              <button
                type="button"
                className={!onlyUnread ? 'is-selected' : ''}
                onClick={() => setOnlyUnread(false)}
              >
                全部基石
              </button>
            </div>
          </div>
        )}
      </header>

      {notice && (
        <p role="status" className="alert-success mx-6 mt-3 flex-none text-xs">
          {notice}
        </p>
      )}
      {error && (
        <div role="alert" className="alert-error mx-6 mt-3 flex-none text-xs">
          {error}
        </div>
      )}

      {mode === 'graph' ? (
        <div className="timeline-layout flex min-h-0 flex-1 flex-col lg:flex-row">
          {/* Left Rail: Research Cluster Picker */}
          <aside
            className="w-full flex-none overflow-y-auto border-b border-line bg-canvas p-3 lg:w-64 lg:border-b-0 lg:border-r"
            aria-label="研究脉络簇列表"
          >
            <div className="mb-2 flex items-center justify-between px-1.5 text-[11px] text-muted">
              <span className="font-semibold uppercase tracking-wider">
                研究脉络簇
              </span>
              {clustersRes && (
                <span>
                  {clustersRes.clustered_papers}/{clustersRes.total_papers} 篇
                </span>
              )}
            </div>

            {loadingClusters ? (
              <div className="space-y-2 p-1">
                <div className="loading-skeleton h-14 rounded-xl" />
                <div className="loading-skeleton h-14 rounded-xl" />
                <div className="loading-skeleton h-14 rounded-xl" />
              </div>
            ) : !clustersRes?.clusters.length ? (
              <p className="px-2 py-6 text-xs text-body">
                暂无足够关联形成脉络簇，多收录几篇同方向论文后将自动生成。
              </p>
            ) : (
              <div className="flex gap-2 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible">
                {clustersRes.clusters.map((cluster) => {
                  const active = cluster.cluster_id === selectedClusterId
                  return (
                    <button
                      key={cluster.cluster_id}
                      type="button"
                      onClick={() => setSelectedClusterId(cluster.cluster_id)}
                      className={`flex-none rounded-xl border p-2.5 text-left transition lg:w-full ${
                        active
                          ? 'border-moss/45 bg-moss-soft'
                          : 'border-transparent bg-fog/50 hover:border-line hover:bg-fog'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`truncate text-xs font-semibold ${active ? 'text-moss' : 'text-ink'}`}
                        >
                          {cluster.label}
                        </span>
                        <span className="flex-none rounded-full bg-canvas px-1.5 py-0.5 text-[10px] font-semibold text-muted">
                          {cluster.paper_count}
                        </span>
                      </div>
                      {cluster.top_foundations.length > 0 && (
                        <p className="mt-1 truncate text-[10.5px] text-muted">
                          基石：
                          {cluster.top_foundations
                            .slice(0, 2)
                            .map((f) => f.title.split(':')[0])
                            .join(' · ')}
                        </p>
                      )}
                    </button>
                  )
                })}
              </div>
            )}
          </aside>

          {/* Center Interactive Timeline SVG Canvas */}
          <div className="relative min-h-[420px] min-w-0 flex-1 overflow-auto bg-paper p-5">
            {loadingGraph ? (
              <div className="flex h-full items-center justify-center text-xs text-muted">
                <Loader2 size={16} className="mr-2 animate-spin text-moss" />
                正在构建 NetworkX 时间轴脉络图…
              </div>
            ) : !timeline || !graph ? (
              <div className="flex h-full items-center justify-center text-xs text-muted">
                请选择左侧研究簇查看技术演进图谱。
              </div>
            ) : (
              <div
                style={{
                  width: Math.round(timeline.width * zoom),
                  height: Math.round(timeline.height * zoom),
                  minWidth: '100%'
                }}
              >
                <svg
                  viewBox={`0 0 ${timeline.width} ${timeline.height}`}
                  width={Math.round(timeline.width * zoom)}
                  height={Math.round(timeline.height * zoom)}
                  className="select-none overflow-visible"
                  role="img"
                  aria-label={`${graph.label} 时间轴脉络图`}
                >
                  <defs>
                    <marker
                      id="lineage-arrow"
                      viewBox="0 0 10 10"
                      refX="9"
                      refY="5"
                      markerWidth="5.5"
                      markerHeight="5.5"
                      orient="auto-start-reverse"
                    >
                      <path
                        d="M 0 1.5 L 10 5 L 0 8.5 z"
                        className="fill-line-strong"
                      />
                    </marker>
                    <marker
                      id="lineage-arrow-active"
                      viewBox="0 0 10 10"
                      refX="9"
                      refY="5"
                      markerWidth="6.5"
                      markerHeight="6.5"
                      orient="auto-start-reverse"
                    >
                      <path d="M 0 1.5 L 10 5 L 0 8.5 z" className="fill-moss" />
                    </marker>
                  </defs>

                  {/* Year Columns & Guides */}
                  {timeline.columns.map((col) => (
                    <g key={col.year}>
                      <line
                        x1={col.x + 92}
                        y1={34}
                        x2={col.x + 92}
                        y2={timeline.height - 12}
                        stroke="currentColor"
                        strokeDasharray="3 4"
                        strokeWidth={1}
                        className="text-line"
                      />
                      <rect
                        x={col.x + 62}
                        y={6}
                        width={60}
                        height={22}
                        rx={11}
                        className="fill-canvas stroke-line"
                        strokeWidth={1}
                      />
                      <text
                        x={col.x + 92}
                        y={20}
                        textAnchor="middle"
                        fontSize={11}
                        fontWeight={600}
                        className="fill-ink-soft font-mono"
                      >
                        {col.year}
                      </text>
                    </g>
                  ))}

                  {/* Directed Chronological Edges */}
                  {graph.edges.map((edge, idx) => {
                    const src = timeline.positioned.get(edge.source)
                    const dst = timeline.positioned.get(edge.target)
                    if (!src || !dst) return null

                    const sameColumn = src.yearBucket === dst.yearBucket
                    let d: string
                    if (sameColumn) {
                      const x = src.x + src.w
                      const y1 = src.y + src.h / 2
                      const y2 = dst.y + dst.h / 2
                      const curve = 28
                      d = `M ${x} ${y1} C ${x + curve} ${y1}, ${x + curve} ${y2}, ${x} ${y2}`
                    } else {
                      const x1 = src.x + src.w
                      const y1 = src.y + src.h / 2
                      const x2 = dst.x - 2
                      const y2 = dst.y + dst.h / 2
                      const dx = Math.max(30, Math.abs(x2 - x1) * 0.45)
                      d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
                    }

                    const isHighlighted =
                      focusNodeId === edge.source || focusNodeId === edge.target
                    const isDimmed = Boolean(focusNodeId && !isHighlighted)

                    return (
                      <path
                        key={`${edge.source}-${edge.target}-${idx}`}
                        d={d}
                        fill="none"
                        stroke="currentColor"
                        strokeWidth={isHighlighted ? 2 : 1.1}
                        opacity={isDimmed ? 0.16 : isHighlighted ? 0.95 : 0.6}
                        markerEnd={
                          isHighlighted
                            ? 'url(#lineage-arrow-active)'
                            : 'url(#lineage-arrow)'
                        }
                        className={
                          isHighlighted
                            ? 'text-moss transition-all'
                            : 'text-line-strong transition-all'
                        }
                      />
                    )
                  })}

                  {/* Paper Nodes */}
                  {timeline.nodes.map((node) => {
                    const isSelected = selectedNodeId === node.id
                    const isHovered = hoveredNodeId === node.id
                    const isRelated =
                      !focusNodeId || neighborIds.has(node.id)

                    const rectCls = isSelected
                      ? 'fill-moss-soft stroke-moss'
                      : node.in_library
                        ? isHovered
                          ? 'fill-moss-soft stroke-moss'
                          : 'fill-canvas stroke-moss/55'
                        : isHovered
                          ? 'fill-canvas stroke-ink-soft'
                          : 'fill-canvas stroke-line-strong'

                    return (
                      <g
                        key={node.id}
                        transform={`translate(${node.x}, ${node.y})`}
                        opacity={isRelated ? 1 : 0.28}
                        className="cursor-pointer transition-opacity"
                        onMouseEnter={() => setHoveredNodeId(node.id)}
                        onMouseLeave={() => setHoveredNodeId(null)}
                        onClick={() => setSelectedNodeId(node.id)}
                        onDoubleClick={() => {
                          if (node.in_library && node.slug) {
                            onOpenPaper(node.slug)
                          }
                        }}
                      >
                        <title>
                          {node.title}
                          {node.year ? ` (${node.year})` : ''}
                          {node.in_library
                            ? ' · 双击打开论文'
                            : ' · 点击查看并一键补课'}
                        </title>
                        <rect
                          width={node.w}
                          height={node.h}
                          rx={10}
                          strokeWidth={isSelected ? 2 : 1.2}
                          strokeDasharray={node.in_library ? undefined : '4 3'}
                          className={rectCls}
                        />
                        <text
                          x={10}
                          y={20}
                          fontSize={11.5}
                          fontWeight={isSelected || node.in_library ? 600 : 500}
                          className={
                            isSelected ? 'fill-moss' : 'fill-ink'
                          }
                        >
                          {truncateText(node.label, 22)}
                        </text>
                        <text
                          x={10}
                          y={36}
                          fontSize={9.5}
                          className="fill-muted"
                        >
                          {node.in_library ? '库内' : '基石'}
                          {node.cited_count > 0
                            ? ` · ${node.cited_count} 篇依赖`
                            : ''}
                          {node.authority_score > 0
                            ? ` · PR ${Math.round(node.authority_score)}`
                            : ''}
                        </text>
                      </g>
                    )
                  })}
                </svg>
              </div>
            )}
          </div>

          {/* Right Detail Inspector */}
          <aside
            className="w-full flex-none overflow-y-auto border-t border-line bg-canvas p-4 lg:w-80 lg:border-l lg:border-t-0"
            aria-label="选中论文节点详情"
          >
            {!selectedNode ? (
              <p className="py-8 text-center text-xs text-muted">
                点击画布中的任意论文节点，查看上下游关系并快速跳转或补课。
              </p>
            ) : (
              <div className="space-y-4">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span
                      className={`rounded-md px-2 py-0.5 font-semibold ${
                        selectedNode.in_library
                          ? 'bg-moss-soft text-moss'
                          : 'bg-fog text-ink-soft'
                      }`}
                    >
                      {selectedNode.in_library ? '库内已收录' : '高频未读基石'}
                    </span>
                    {selectedNode.year && (
                      <span className="rounded-md bg-fog px-2 py-0.5 font-mono text-muted">
                        {selectedNode.year}
                      </span>
                    )}
                    {selectedNode.authority_score > 0 && (
                      <span className="rounded-md bg-fog px-2 py-0.5 text-muted">
                        核心度 {Math.round(selectedNode.authority_score)}
                      </span>
                    )}
                  </div>

                  <h2 className="mt-2.5 text-sm font-semibold leading-snug text-ink">
                    {selectedNode.title}
                  </h2>

                  {selectedNode.primary_pattern && (
                    <p className="mt-1 text-[11px] text-copper">
                      创新范式：{selectedNode.primary_pattern}
                    </p>
                  )}

                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {selectedNode.in_library && selectedNode.slug ? (
                      <button
                        type="button"
                        className="button-primary h-8 px-3 text-xs"
                        onClick={() => onOpenPaper(selectedNode.slug!)}
                      >
                        打开论文阅读
                        <ArrowUpRight size={13} />
                      </button>
                    ) : selectedNode.arxiv_id ? (
                      <button
                        type="button"
                        disabled={
                          ingestingIds.has(selectedNode.arxiv_id) ||
                          submittedIds.has(selectedNode.arxiv_id)
                        }
                        className="button-primary h-8 px-3 text-xs"
                        onClick={() =>
                          void handleQuickIngest(
                            selectedNode.arxiv_id!,
                            selectedNode.title
                          )
                        }
                      >
                        {ingestingIds.has(selectedNode.arxiv_id) ? (
                          <>
                            <Loader2 size={12} className="animate-spin" />
                            提交中…
                          </>
                        ) : submittedIds.has(selectedNode.arxiv_id) ? (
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
                        onClick={() => onSearchInDiscovery(selectedNode.title)}
                      >
                        <Search size={12} />
                        去发现页搜索
                      </button>
                    ) : null}

                    {selectedNode.arxiv_id && (
                      <a
                        href={`https://arxiv.org/abs/${selectedNode.arxiv_id}`}
                        target="_blank"
                        rel="noreferrer"
                        className="action-button h-8 px-2.5 text-xs"
                      >
                        arXiv <ExternalLink size={11} />
                      </a>
                    )}
                  </div>
                </div>

                {selectedConnections.incoming.length > 0 && (
                  <div className="border-t border-line pt-3">
                    <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
                      依赖的上游前作 ({selectedConnections.incoming.length})
                    </p>
                    <div className="space-y-2">
                      {selectedConnections.incoming.map(({ edge, node }) => (
                        <button
                          key={`${edge.source}-${edge.role}`}
                          type="button"
                          className="block w-full rounded-xl border border-line bg-fog/50 p-2.5 text-left transition hover:border-moss/40"
                          onClick={() => setSelectedNodeId(node.id)}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="line-clamp-2 text-xs font-medium text-ink">
                              {node.title}
                            </span>
                            {edge.role && (
                              <span className="role-badge flex-none">
                                {edge.role}
                              </span>
                            )}
                          </div>
                          {edge.relationship_sentence && (
                            <p className="mt-1 line-clamp-2 text-[11px] leading-5 text-body">
                              {normalizeQuotes(edge.relationship_sentence)}
                            </p>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {selectedConnections.outgoing.length > 0 && (
                  <div className="border-t border-line pt-3">
                    <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
                      启发/支撑的后续工作 ({selectedConnections.outgoing.length})
                    </p>
                    <div className="space-y-2">
                      {selectedConnections.outgoing.map(({ edge, node }) => (
                        <button
                          key={`${edge.target}-${edge.role}`}
                          type="button"
                          className="block w-full rounded-xl border border-line bg-fog/50 p-2.5 text-left transition hover:border-moss/40"
                          onClick={() => setSelectedNodeId(node.id)}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="line-clamp-2 text-xs font-medium text-ink">
                              {node.title}
                            </span>
                            {edge.role && (
                              <span className="role-badge flex-none">
                                {edge.role}
                              </span>
                            )}
                          </div>
                          {edge.relationship_sentence && (
                            <p className="mt-1 line-clamp-2 text-[11px] leading-5 text-body">
                              {normalizeQuotes(edge.relationship_sentence)}
                            </p>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </aside>
        </div>
      ) : (
        /* Full-width Foundations Leaderboard */
        <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
          <div className="mx-auto max-w-5xl space-y-3">
            <p className="text-xs text-muted">
              由 NetworkX 内存图实时从{' '}
              <strong className="text-ink">
                {foundationsRes?.total_papers ?? 0}
              </strong>{' '}
              篇论文的{' '}
              <strong className="text-ink">
                {foundationsRes?.total_relations ?? 0}
              </strong>{' '}
              条前作脉络聚合，按依赖篇数与 PageRank 核心度排序。
            </p>
            {filteredFoundations.map((item: FoundationPaperItem) => {
              const isIngesting = Boolean(
                item.arxiv_id && ingestingIds.has(item.arxiv_id)
              )
              const isSubmitted = Boolean(
                item.arxiv_id && submittedIds.has(item.arxiv_id)
              )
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
                            <span className="rounded-md bg-fog px-1.5 py-0.5 text-[11px] font-medium text-ink-soft">
                              核心度 {Math.round(item.authority_score)}
                            </span>
                          )}
                        <h2 className="text-[15px] font-semibold text-ink">
                          {item.title}
                        </h2>
                      </div>
                      <p className="mt-1.5 text-xs text-muted">
                        {item.authors}
                        {item.year ? ` · ${item.year}` : ''}
                        {item.arxiv_id ? ` · ${item.arxiv_id}` : ''}
                      </p>
                    </div>
                    <div className="flex flex-none items-center gap-2">
                      {item.in_library && item.library_slug ? (
                        <button
                          type="button"
                          className="candidate-open-pill"
                          onClick={() => onOpenPaper(item.library_slug!)}
                        >
                          已收录 · 打开 <ArrowUpRight size={12} />
                        </button>
                      ) : item.arxiv_id ? (
                        <button
                          type="button"
                          disabled={isIngesting || isSubmitted}
                          className={`candidate-stage-pill h-8 px-3 text-xs ${isSubmitted ? 'is-selected' : ''}`}
                          onClick={() =>
                            void handleQuickIngest(item.arxiv_id!, item.title)
                          }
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
                      ) : null}
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5 border-t border-line/70 pt-2.5">
                    {item.citing_papers.map((ref) => (
                      <button
                        key={`${ref.slug}-${ref.role}`}
                        type="button"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-fog/70 px-2.5 py-1 text-[11.5px] text-ink-soft hover:border-moss/40 hover:text-moss"
                        onClick={() => onOpenPaper(ref.slug)}
                      >
                        <span className="max-w-[240px] truncate">{ref.title}</span>
                        {ref.role && (
                          <span className="text-[10px] text-muted">
                            · {ref.role}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                </article>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}
