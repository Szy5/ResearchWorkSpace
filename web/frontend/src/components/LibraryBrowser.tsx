import { useMemo, useRef, useState } from 'react'
import { FileText, FolderPlus, LayoutGrid, List, Search, X } from 'lucide-react'
import { toast } from 'sonner'
import ReadButton from './ReadButton'
import { batchRead, type PaperListItem } from '../api/client'
import useScrollMemory from '../hooks/useScrollMemory'
import {
  LibraryFilters,
  libraryId,
  libraryPreview,
  libraryResults,
  librarySorts,
  paperTime
} from '../utils/library'
import { readStored, writeStored } from '../utils/storage'
import CategoryDialog from './CategoryDialog'

export type LibraryBrowserProps = {
  papers: PaperListItem[]
  selectedSlug: string | null
  loading: boolean
  error: string | null
  layout: 'page' | 'drawer'
  filters: LibraryFilters
  onFilter: (patch: LibraryFilters) => void
  onSelect: (slug: string) => void
  onPapersSaved?: (papers: PaperListItem[]) => void
}

const viewKey = 'paper-wiki.library-cards'

export default function LibraryBrowser({
  papers,
  layout,
  loading,
  selectedSlug,
  filters,
  onFilter,
  onSelect,
  onPapersSaved
}: LibraryBrowserProps) {
  const drawer = layout === 'drawer'
  const [cards, setCards] = useState(
    () => !drawer && readStored<boolean>(viewKey, false)
  )
  const [selected, setSelected] = useState(new Set<string>())
  const [editing, setEditing] = useState<PaperListItem[]>([])
  const [savingRead, setSavingRead] = useState(false)
  const {
    q = '',
    category,
    year,
    is_read,
    reviewed,
    sort = 'default'
  } = filters
  const active =
    !!q ||
    category !== undefined ||
    !!year ||
    is_read !== undefined ||
    reviewed !== undefined
  const reset = () =>
    onFilter({
      q: undefined,
      category: undefined,
      is_read: undefined,
      reviewed: undefined,
      year: undefined
    })
  const list = useRef<HTMLDivElement>(null)
  useScrollMemory(
    list,
    `paper-wiki.drawer.${JSON.stringify([q, category, year, is_read, reviewed, sort])}`,
    drawer && !loading
  )

  const { categories, counts, years } = useMemo(() => {
    const counts = new Map<string, number>()
    const years = new Set<string>()
    for (const paper of papers) {
      const year = paperTime(paper).year
      if (year) years.add(year)
      for (const tag of new Set(paper.tags?.length ? paper.tags : [''])) {
        counts.set(tag, (counts.get(tag) || 0) + 1)
      }
    }
    const categories = [...counts.keys()]
      .filter(Boolean)
      .sort((a, b) => a.localeCompare(b, 'zh-CN'))
    return { categories, counts, years: [...years].sort().reverse() }
  }, [papers])

  const visible = useMemo(
    () =>
      libraryResults(papers, { q, category, year, is_read, reviewed, sort }),
    [papers, q, category, year, is_read, reviewed, sort]
  )
  const chosen = visible.filter((p) => selected.has(p.slug))
  const all = !!visible.length && chosen.length === visible.length

  function toggle(slug: string) {
    const next = new Set(chosen.map((p) => p.slug))
    if (next.has(slug)) next.delete(slug)
    else next.add(slug)
    setSelected(next)
  }

  async function markRead(
    targets: PaperListItem[],
    read: boolean,
    batch = false
  ) {
    setSavingRead(true)
    try {
      const changed = await batchRead(
        targets.map((p) => p.slug),
        read
      )
      onPapersSaved?.(changed)
      if (batch) setSelected(new Set())
      toast.success(
        `已将 ${changed.length} 篇论文标为${read ? '已读' : '未读'}`,
        { id: 'library-read' }
      )
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '阅读状态保存失败')
    } finally {
      setSavingRead(false)
    }
  }

  return (
    <>
      <div className={drawer ? 'library-header' : 'library-toolbar'}>
        <div className="flex flex-wrap items-center gap-2">
          <div className="library-search min-w-0 flex-1 basis-56">
            <Search size={16} className="shrink-0" />
            <input
              aria-label="搜索我的论文"
              value={q}
              placeholder="搜标题、作者、中文导读、摘要、分类或 arXiv 链接…"
              onChange={(event) =>
                onFilter({ q: event.target.value || undefined })
              }
            />
            {q && (
              <button
                aria-label="清空搜索"
                onClick={() => onFilter({ q: undefined })}
              >
                <X size={14} />
              </button>
            )}
          </div>
          <select
            className="library-select"
            aria-label="按分类筛选"
            value={category === undefined ? '' : `:${category}`}
            onChange={(event) =>
              onFilter({
                category: event.target.value
                  ? event.target.value.slice(1)
                  : undefined
              })
            }
          >
            <option value="">全部分类</option>
            <option value=":">未分类 ({counts.get('') || 0})</option>
            {category && !counts.has(category) && (
              <option value={`:${category}`}>{category} (0)</option>
            )}
            {categories.map((name) => (
              <option key={name} value={`:${name}`}>
                {name} ({counts.get(name)})
              </option>
            ))}
          </select>
          <select
            className="library-select"
            aria-label="按论文年份筛选"
            value={year || ''}
            onChange={(event) =>
              onFilter({ year: event.target.value || undefined })
            }
          >
            <option value="">全部年份</option>
            {year && !years.includes(year) && <option>{year}</option>}
            {years.map((y) => (
              <option key={y}>{y}</option>
            ))}
          </select>
          <select
            className="library-select"
            aria-label="按阅读状态筛选"
            value={is_read === undefined ? '' : String(is_read)}
            onChange={(event) =>
              onFilter({
                is_read: event.target.value
                  ? event.target.value === 'true'
                  : undefined
              })
            }
          >
            <option value="">全部阅读状态</option>
            <option value="false">未读</option>
            <option value="true">已读</option>
          </select>
          <select
            className="library-select"
            aria-label="按核验状态筛选"
            value={reviewed === undefined ? '' : String(reviewed)}
            onChange={(event) =>
              onFilter({
                reviewed: event.target.value
                  ? event.target.value === 'true'
                  : undefined
              })
            }
          >
            <option value="">全部核验状态</option>
            <option value="false">待核验</option>
            <option value="true">已核验</option>
          </select>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-body">
          {!drawer && (
            <label className="flex items-center gap-2 py-1">
              <input
                type="checkbox"
                className="check"
                aria-label="全选当前结果"
                checked={all}
                disabled={!visible.length || visible.length > 500}
                onChange={() =>
                  setSelected(new Set(all ? [] : visible.map((p) => p.slug)))
                }
              />
              全选
            </label>
          )}
          <span aria-live="polite" className="tabular-nums">
            {visible.length} / {papers.length} 篇
          </span>
          {active && (
            <button className="text-moss hover:underline" onClick={reset}>
              清除筛选
            </button>
          )}
          <select
            aria-label="论文排序"
            className="library-select ml-auto"
            value={sort}
            onChange={(event) =>
              onFilter({ sort: event.target.value as LibraryFilters['sort'] })
            }
          >
            {Object.entries(librarySorts).map(([key, label]) => (
              <option key={key} value={key}>
                {key === 'default' && q.trim() ? '默认 · 相关度' : label}
              </option>
            ))}
          </select>
          {!drawer && (
            <div className="library-filters-pill" aria-label="布局">
              {[false, true].map((grid) => (
                <button
                  key={String(grid)}
                  aria-label={grid ? '卡片视图' : '列表视图'}
                  aria-pressed={cards === grid}
                  className={cards === grid ? 'is-selected' : ''}
                  onClick={() => {
                    setCards(grid)
                    writeStored(viewKey, grid)
                  }}
                >
                  {grid ? <LayoutGrid size={15} /> : <List size={15} />}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      {!!chosen.length && !drawer && (
        <div className="library-bulk sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b border-line bg-canvas py-3 text-xs">
          <span>已选 {chosen.length} 篇</span>
          <button
            className="button-primary h-9"
            onClick={() => setEditing(chosen)}
            disabled={savingRead || chosen.length > 500}
          >
            <FolderPlus size={15} />
            批量分类
          </button>
          {[true, false].map((read) => (
            <button
              key={String(read)}
              className="font-medium text-moss disabled:opacity-40"
              disabled={
                savingRead ||
                chosen.length > 500 ||
                chosen.every((p) => !!p.is_read === read)
              }
              onClick={() => void markRead(chosen, read, true)}
            >
              标为{read ? '已读' : '未读'}
            </button>
          ))}
          <button onClick={() => setSelected(new Set())}>取消选择</button>
        </div>
      )}
      <div
        ref={list}
        className={
          drawer ? 'library-list' : cards ? 'library-grid' : 'library-rows'
        }
        aria-busy={loading}
      >
        {loading && !papers.length ? (
          <div className="loading-skeleton h-36 rounded-xl" />
        ) : !visible.length ? (
          <div className="empty-state col-span-full my-10">
            <FileText size={26} className="mx-auto mb-3 text-muted" />
            {active ? (
              <>
                <p>没有符合条件的论文</p>
                <button className="mt-3 text-sm text-moss" onClick={reset}>
                  查看全部论文
                </button>
              </>
            ) : (
              <p>去发现页搜索或粘贴 arXiv ID 添加论文。</p>
            )}
          </div>
        ) : (
          visible.map((paper) => {
            const date = paperTime(paper).label
            const expanded = cards || !!q.trim()
            const preview = expanded
              ? libraryPreview(paper, q)
              : paper.summary_preview
            const isSelected = drawer
              ? selectedSlug === paper.slug
              : selected.has(paper.slug)
            const tags = paper.tags || []
            const stamp =
              sort === 'updated' ? paper.updated_at : paper.created_at
            return (
              <article
                key={paper.slug}
                className={`${drawer ? 'library-item' : cards ? 'library-card' : 'library-row'} ${isSelected ? 'is-selected' : ''}`}
              >
                {!drawer && (
                  <input
                    type="checkbox"
                    className="check"
                    aria-label={`选择 ${paper.title}`}
                    checked={isSelected}
                    onChange={() => toggle(paper.slug)}
                  />
                )}
                <button
                  type="button"
                  className="library-open"
                  aria-current={paper.slug === selectedSlug || undefined}
                  onClick={() => onSelect(paper.slug)}
                >
                  <h2 className="library-card-title">{paper.title}</h2>
                  {paper.authors.length > 0 && (
                    <p className="mt-1 truncate text-xs text-body">
                      {paper.authors.slice(0, 4).join(', ')}
                      {paper.authors.length > 4 ? ' et al.' : ''}
                    </p>
                  )}
                  {!drawer && preview && (
                    <p
                      className={`mt-2 text-[13px] leading-5 text-body ${expanded ? 'line-clamp-2' : 'truncate'}`}
                    >
                      {preview}
                    </p>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted">
                    {date && (
                      <span className="font-medium text-ink-soft">{date}</span>
                    )}
                    {paper.venue && <span>{paper.venue}</span>}
                    <span className="font-mono">{libraryId(paper)}</span>
                    {paper.primary_pattern && (
                      <span className="text-copper">
                        {paper.primary_pattern_name || paper.primary_pattern}
                      </span>
                    )}
                    {drawer && (
                      <span className="text-moss">
                        {paper.is_read ? '已读' : '未读'}
                      </span>
                    )}
                    <span>{paper.reviewed ? '已核验' : '待核验'}</span>
                    {!drawer && stamp && (
                      <span>
                        {sort === 'updated' ? '更新' : '入库'}{' '}
                        {stamp.slice(0, 10)}
                      </span>
                    )}
                  </div>
                </button>
                {!drawer && (
                  <div className="library-categories">
                    <ReadButton
                      title={libraryId(paper)}
                      read={!!paper.is_read}
                      disabled={savingRead}
                      onClick={() => void markRead([paper], !paper.is_read)}
                    />
                    {tags.map((name) => (
                      <button
                        key={name}
                        className="library-tag"
                        title={name}
                        onClick={() => onFilter({ category: name })}
                      >
                        {name}
                      </button>
                    ))}
                    <button
                      className="inline-flex items-center gap-1 py-1 text-xs text-body hover:text-moss"
                      aria-label={`编辑分类：${libraryId(paper)}`}
                      title={`编辑分类：${paper.title}`}
                      disabled={savingRead}
                      onClick={() => setEditing([paper])}
                    >
                      <FolderPlus size={14} />
                      {tags.length ? '编辑' : '分类'}
                    </button>
                  </div>
                )}
              </article>
            )
          })
        )}
      </div>
      {editing.length > 0 && (
        <CategoryDialog
          papers={editing}
          categories={categories}
          onClose={() => setEditing([])}
          onSaved={(updated) => {
            onPapersSaved?.(updated)
            setEditing([])
            setSelected(new Set())
            toast.success(`已保存 ${updated.length} 篇论文的分类`, {
              id: 'library-tags'
            })
          }}
        />
      )}
    </>
  )
}
