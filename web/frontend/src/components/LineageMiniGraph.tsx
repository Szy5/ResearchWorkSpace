import { useMemo, useState } from 'react'
import { EgoGraphNode, PaperEgoGraph } from '../api/client'

type Props = {
  graph: PaperEgoGraph | null | undefined
  onOpenPaper?: (slug: string) => void
  size?: 'compact' | 'large'
}

type PositionedNode = EgoGraphNode & {
  x: number
  y: number
  w: number
  h: number
}

function truncateText(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text
  return `${text.slice(0, maxChars - 1)}…`
}

export default function LineageMiniGraph({
  graph,
  onOpenPaper,
  size = 'compact'
}: Props) {
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const isLarge = size === 'large'

  const layout = useMemo(() => {
    if (!graph || graph.nodes.length <= 1) return null
    const upstream = graph.nodes.filter((n) => n.kind === 'upstream')
    const center = graph.nodes.find((n) => n.kind === 'center')
    const right = graph.nodes.filter(
      (n) => n.kind === 'downstream' || n.kind === 'peer'
    )
    if (!center) return null

    const hasRight = right.length > 0
    const width = isLarge ? (hasRight ? 820 : 580) : hasRight ? 540 : 380
    const nodeW = isLarge ? 210 : 148
    const nodeH = isLarge ? 44 : 34
    const rowGap = isLarge ? 14 : 10
    const maxRows = Math.max(upstream.length, right.length, 1)
    const padY = isLarge ? 30 : 26
    const height = Math.max(
      isLarge ? 220 : 136,
      padY * 2 + maxRows * nodeH + (maxRows - 1) * rowGap
    )

    const colX = hasRight
      ? {
          left: isLarge ? 18 : 10,
          center: Math.round((width - nodeW) / 2),
          right: width - nodeW - (isLarge ? 18 : 10)
        }
      : { left: 20, center: width - nodeW - 20, right: width }

    const positioned = new Map<string, PositionedNode>()

    const placeColumn = (items: EgoGraphNode[], x: number) => {
      if (!items.length) return
      const colHeight = items.length * nodeH + (items.length - 1) * rowGap
      const startY = Math.round((height - colHeight) / 2)
      items.forEach((item, i) => {
        positioned.set(item.id, {
          ...item,
          x,
          y: startY + i * (nodeH + rowGap),
          w: nodeW,
          h: nodeH
        })
      })
    }

    placeColumn(upstream, colX.left)
    positioned.set(center.id, {
      ...center,
      x: colX.center,
      y: Math.round((height - (nodeH + 8)) / 2),
      w: nodeW,
      h: nodeH + 8
    })
    if (hasRight) placeColumn(right, colX.right)

    return {
      width,
      height,
      hasRight,
      positioned,
      nodes: Array.from(positioned.values())
    }
  }, [graph, isLarge])

  if (!layout || !graph) return null

  const hoveredNode = hoveredId ? layout.positioned.get(hoveredId) : null

  return (
    <section
      className="mb-5 rounded-xl border border-line bg-fog/50 p-3"
      aria-label="论文脉络关系图"
    >
      <div className="mb-1.5 flex items-center justify-between text-[11px] text-muted">
        <span className="font-semibold uppercase tracking-wider">
          2-Hop 脉络小图
        </span>
        <span className="flex items-center gap-2.5">
          <span>左：前作</span>
          {layout.hasRight && <span>右：同源 / 后续</span>}
        </span>
      </div>

      <svg
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        className="w-full select-none overflow-visible"
        role="img"
        aria-label={`${graph.title} 的上下游与同源脉络图`}
      >
        {/* Edges */}
        {graph.edges.map((edge, idx) => {
          const src = layout.positioned.get(edge.source)
          const dst = layout.positioned.get(edge.target)
          if (!src || !dst) return null
          const x1 = src.x + src.w
          const y1 = src.y + src.h / 2
          const x2 = dst.x
          const y2 = dst.y + dst.h / 2
          const dx = Math.max(24, (x2 - x1) * 0.5)
          const path = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
          const highlighted =
            hoveredId === edge.source || hoveredId === edge.target
          return (
            <path
              key={`${edge.source}-${edge.target}-${idx}`}
              d={path}
              fill="none"
              stroke="currentColor"
              strokeWidth={highlighted ? 1.8 : 1.15}
              strokeDasharray={edge.kind === 'co_cited' ? '3.5 3' : undefined}
              className={
                highlighted
                  ? 'text-moss transition-all'
                  : 'text-line-strong transition-all'
              }
            />
          )
        })}

        {/* Nodes */}
        {layout.nodes.map((node) => {
          const clickable = Boolean(
            (node.in_library && node.slug && node.kind !== 'center' && onOpenPaper) ||
              (!node.in_library && node.arxiv_id)
          )
          const isCenter = node.kind === 'center'
          const isHovered = hoveredId === node.id

          const rectClass = isCenter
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
              className={clickable ? 'cursor-pointer' : undefined}
              onMouseEnter={() => setHoveredId(node.id)}
              onMouseLeave={() => setHoveredId(null)}
              onClick={() => {
                if (node.kind === 'center') return
                if (node.in_library && node.slug && onOpenPaper) {
                  onOpenPaper(node.slug)
                } else if (node.arxiv_id) {
                  window.open(
                    `https://arxiv.org/abs/${node.arxiv_id}`,
                    '_blank',
                    'noopener,noreferrer'
                  )
                }
              }}
            >
              <title>
                {node.title}
                {node.role ? ` (${node.role})` : ''}
                {node.in_library ? ' · 点击跳转' : node.arxiv_id ? ` · arXiv:${node.arxiv_id}` : ''}
              </title>
              <rect
                width={node.w}
                height={node.h}
                rx={8}
                strokeWidth={isCenter ? 1.5 : 1}
                className={rectClass}
              />
              <text
                x={isLarge ? 10 : 8}
                y={
                  node.role
                    ? isLarge
                      ? 18
                      : 14
                    : node.h / 2 + 4
                }
                fontSize={isLarge ? 12 : 10.5}
                fontWeight={isCenter ? 650 : 500}
                className={isCenter ? 'fill-moss' : 'fill-ink'}
              >
                {truncateText(node.label, isLarge ? 25 : 19)}
              </text>
              {node.role && (
                <text
                  x={isLarge ? 10 : 8}
                  y={isLarge ? 34 : 27}
                  fontSize={isLarge ? 9.5 : 8.5}
                  className="fill-muted"
                >
                  {truncateText(
                    `${node.role}${node.in_library ? ' · 库内' : ''}`,
                    isLarge ? 28 : 22
                  )}
                </text>
              )}
            </g>
          )
        })}
      </svg>

      {hoveredNode && (
        <p className="mt-1.5 truncate border-t border-line/70 pt-1.5 text-[11px] text-body">
          <strong className="font-medium text-ink">{hoveredNode.title}</strong>
          {hoveredNode.role ? ` · ${hoveredNode.role}` : ''}
          {hoveredNode.year ? ` (${hoveredNode.year})` : ''}
        </p>
      )}
    </section>
  )
}
