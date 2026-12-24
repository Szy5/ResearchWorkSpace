import { useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import type { PaperListItem } from '../api/client'
import { parseRoute, routeHash } from '../hooks/useWorkspaceRoute'
import { LibraryFilters, libraryResults } from '../utils/library'
import { Toaster } from 'sonner'
import LibraryBrowser from './LibraryBrowser'

const oldest: PaperListItem = {
  slug: 'older',
  title: 'Graph-Based Retrieval',
  authors: ['Ada Li'],
  arxiv_id: 'https://arxiv.org/abs/2401.12345v2',
  year: 1995,
  abstract: 'Grounded QA',
  venue: 'ACL',
  primary_pattern: 'P01',
  primary_pattern_name: '数据',
  reviewed: true,
  tags: ['知识图谱'],
  created_at: '2026-09-09',
  updated_at: '2026-09-09',
  has_summary: true,
  has_prior_works: true,
  has_sci_pattern: true
}
const newest = {
  ...oldest,
  slug: 'newer',
  title: 'Reasoning',
  authors: ['Ben'],
  arxiv_id: '2610.08327',
  year: null,
  abstract: 'A graph based retrieval method',
  summary_preview: '智能体如何验证答案',
  tags: [],
  reviewed: false,
  created_at: '2026-08-08',
  updated_at: '2026-10-10'
}
const items = [newest, oldest]

function Library() {
  const [papers, setPapers] = useState(items)
  const [filters, setFilters] = useState<LibraryFilters>({})
  return (
    <>
      <Toaster />
      <LibraryBrowser
        layout="page"
        loading={false}
        error={null}
        papers={papers}
        selectedSlug={null}
        onSelect={vi.fn()}
        filters={filters}
        onFilter={(patch) => setFilters((prev) => ({ ...prev, ...patch }))}
        onPapersSaved={(updated) =>
          setPapers((prev) =>
            prev.map((p) => updated.find((x) => x.slug === p.slug) || p)
          )
        }
      />
    </>
  )
}

test('library separates submission month, creation time and edits; missing dates stay last', () => {
  const unknown = { ...newest, slug: 'unknown', arxiv_id: '' }
  const sameMonth = { ...newest, slug: 'early', arxiv_id: '2610.00312v3' }
  const sample = [...items, unknown, sameMonth]
  expect(libraryResults(items, {})).toEqual([oldest, newest])
  expect(libraryResults(items, { sort: 'updated' })).toEqual([newest, oldest])
  expect(libraryResults(sample, { sort: 'oldest' })).toEqual([
    oldest,
    sameMonth,
    newest,
    unknown
  ])
  expect(libraryResults(sample, { sort: 'newest' })).toEqual([
    newest,
    sameMonth,
    oldest,
    unknown
  ])
  expect(
    libraryResults(items, { q: 'https://arxiv.org/pdf/2401.12345v4.pdf' })
  ).toEqual([oldest])
  expect(libraryResults(items, { q: 'QA ada ACL 数据 知识图谱' })).toEqual([
    oldest
  ])
  expect(libraryResults(items, { q: 'graph based retrieval' })[0]).toBe(oldest)
  expect(libraryResults(items, { q: '验证答案 Ben' })).toEqual([newest])
  expect(
    libraryResults(items, { q: 'graph based retrieval', sort: 'newest' })[0]
  ).toBe(newest)
  expect(items[0]).toBe(newest)
})

test('library preserves named and unfiled filters in reader links', () => {
  for (const category of ['', 'A & B / 模型']) {
    const route = {
      view: 'papers',
      slug: 'older',
      year: '2024',
      q: 'QA',
      category,
      is_read: true,
      reviewed: false,
      sort: 'title'
    } as const
    expect(parseRoute(routeHash(route))).toMatchObject(route)
  }
})

test('filters combine, reset and limit batch selection to visible papers', async () => {
  const user = userEvent.setup()
  const fetchMock = vi
    .fn()
    .mockResolvedValue(Response.json([{ ...newest, tags: ['待读'] }]))
  vi.stubGlobal('fetch', fetchMock)
  render(<Library />)
  await user.selectOptions(screen.getByLabelText('论文排序'), 'newest')
  expect(screen.getAllByRole('heading')[0]).toHaveTextContent('Reasoning')
  await user.click(screen.getByLabelText('全选当前结果'))
  await user.selectOptions(screen.getByLabelText('按论文年份筛选'), '2026')
  await user.selectOptions(screen.getByLabelText('按分类筛选'), ':')
  await user.click(screen.getByText('批量分类'))
  await user.type(screen.getByLabelText('新分类名称'), '待读')
  await user.click(screen.getByText('保存分类'))
  await screen.findByText('已保存 1 篇论文的分类')
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
    slugs: ['newer'],
    add: ['待读'],
    remove: []
  })
  expect(screen.getByText('没有符合条件的论文')).toBeInTheDocument()
  await user.click(screen.getByText('清除筛选'))
  await user.click(screen.getByRole('button', { name: '待读' }))
  expect(screen.getAllByRole('article')).toHaveLength(1)
  await user.click(screen.getByLabelText('卡片视图'))
  expect(screen.getByRole('article')).toHaveClass('library-card')
})

test('category editing retains the draft on failure and removes only requested tags', async () => {
  const user = userEvent.setup()
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({ detail: '写入失败' }, { status: 500 })
    )
    .mockResolvedValueOnce(Response.json([{ ...oldest, tags: ['RAG'] }]))
  vi.stubGlobal('fetch', fetchMock)
  render(<Library />)
  await user.click(screen.getByLabelText('编辑分类：2401.12345'))
  const dialog = within(screen.getByRole('dialog'))
  await user.click(dialog.getByLabelText('知识图谱'))
  await user.type(dialog.getByLabelText('新分类名称'), 'RAG{Enter}')
  await user.click(dialog.getByText('保存分类'))
  expect(await dialog.findByRole('alert')).toHaveTextContent('写入失败')
  expect(dialog.getByLabelText('RAG')).toBeChecked()
  await user.click(dialog.getByText('保存分类'))
  await screen.findByText('已保存 1 篇论文的分类')
  expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
    slugs: ['older'],
    add: ['RAG'],
    remove: ['知识图谱']
  })
})

test('single and batch read changes respect the current filters and leave verification alone', async () => {
  const user = userEvent.setup()
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(Response.json([{ ...oldest, is_read: true }]))
    .mockResolvedValueOnce(Response.json([{ ...oldest, is_read: false }]))
    .mockResolvedValueOnce(
      Response.json({ detail: '保存出错' }, { status: 409 })
    )
  vi.stubGlobal('fetch', fetchMock)
  render(<Library />)
  await user.click(screen.getByLabelText('标为已读：2401.12345'))
  await screen.findByLabelText('标为未读：2401.12345')
  expect(fetchMock.mock.calls[0][0]).toBe('/api/papers/batch-read')
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
    slugs: ['older'],
    is_read: true
  })
  await user.click(screen.getByLabelText('全选当前结果'))
  await user.selectOptions(screen.getByLabelText('按阅读状态筛选'), 'true')
  expect(screen.getAllByRole('article')).toHaveLength(1)
  expect(
    within(screen.getByRole('article')).getByText('已核验')
  ).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '标为未读' }))
  await screen.findByText('没有符合条件的论文')
  expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
    slugs: ['older'],
    is_read: false
  })
  await user.click(screen.getByText('清除筛选'))
  await user.click(screen.getByLabelText('标为已读：2401.12345'))
  await screen.findByText('保存出错')
  expect(screen.getByLabelText('标为已读：2401.12345')).toBeEnabled()
})
