import { ArrowUpRight, BookOpen, LibraryBig } from 'lucide-react'
import type { PaperListItem } from '../api/client'

type Props = {
  papers: PaperListItem[]
  recent?: PaperListItem
  onOpenLibrary: (read?: boolean) => void
  onOpenPaper?: (slug: string) => void
}

export default function LibraryOverview({
  papers,
  recent,
  onOpenLibrary,
  onOpenPaper
}: Props) {
  const readCount = papers.filter((p) => p.is_read).length
  const counts = [
    { label: '全部论文', count: papers.length, read: undefined },
    { label: '未读', count: papers.length - readCount, read: false },
    { label: '已读', count: readCount, read: true }
  ]
  return (
    <section className="explore-rail-card reading-overview">
      <button className="rail-heading w-full" onClick={() => onOpenLibrary()}>
        <LibraryBig size={17} />
        我的论文库
        <ArrowUpRight size={16} className="ml-auto" />
      </button>
      <div className="library-totals">
        {counts.map(({ label, count, read }) => (
          <button key={label} onClick={() => onOpenLibrary(read)}>
            <strong>{count}</strong>
            <span>{label}</span>
          </button>
        ))}
      </div>
      {recent && onOpenPaper && (
        <button
          className="recent-link"
          onClick={() => onOpenPaper(recent.slug)}
        >
          <span>
            <BookOpen size={14} />
            继续阅读
          </span>
          <strong className="line-clamp-2">{recent.title}</strong>
        </button>
      )}
    </section>
  )
}
