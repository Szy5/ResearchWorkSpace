import { useMemo, useState } from 'react'
import { Command } from 'cmdk'
import { ArrowUpRight, FileText, Search } from 'lucide-react'
import type { PaperListItem } from '../api/client'
import { libraryId, libraryResults } from '../utils/library'
import Dialog from './Dialog'

type Props = {
  papers: PaperListItem[]
  onClose: () => void
  onOpen: (slug: string) => void
  onSearch: (query: string) => void
}

export default function QuickFinder({
  papers,
  onClose,
  onOpen,
  onSearch
}: Props) {
  const [input, setInput] = useState('')
  const q = input.trim()
  const hits = useMemo(
    () => libraryResults(papers, { q }).slice(0, 7),
    [papers, q]
  )
  return (
    <Dialog title="快速查找论文" className="quick-finder" onClose={onClose}>
      <Command label="全局直达 arXiv ID 或搜索论文库" shouldFilter={false} loop>
        <div className="finder-query">
          <Search size={19} />
          <Command.Input
            data-autofocus=""
            placeholder="输入标题、作者、关键词或 arXiv 链接"
            value={input}
            onValueChange={setInput}
          />
        </div>
        <Command.List>
          <Command.Group heading={q ? '论文库匹配结果' : '最近入库'}>
            {hits.map((paper) => (
              <Command.Item
                key={paper.slug}
                value={paper.slug}
                onSelect={() => onOpen(paper.slug)}
              >
                <FileText size={17} />
                <span className="line-clamp-2 flex-1">{paper.title}</span>
                <small>{libraryId(paper)}</small>
              </Command.Item>
            ))}
          </Command.Group>
          {q && (
            <Command.Item value=":search" onSelect={() => onSearch(q)}>
              <ArrowUpRight size={17} />
              <span className="truncate">搜索全部结果或直达 arXiv · {q}</span>
            </Command.Item>
          )}
          <Command.Empty>暂无论文，去发现页添加第一篇。</Command.Empty>
        </Command.List>
        <footer>↑ ↓ 选择　 Enter 打开　 Esc 关闭</footer>
      </Command>
    </Dialog>
  )
}
