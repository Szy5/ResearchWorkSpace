import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import Home, { arxivIdFromInput } from './Home'
const candidate = {
  title: 'Attention Is All You Need',
  authors: ['Vaswani'],
  year: 2017,
  abstract: 'A simple architecture.',
  url: '',
  venue: '',
  arxiv_id: '1706.03762',
  citation_count: null,
  publication_date: null,
  source: 'arxiv',
  score: 9
}
const snapshot = {
  date: '2020-01-01',
  generated_at: '',
  corpus_size: 5,
  candidate_pool_size: 1,
  candidates: [
    {
      ...candidate,
      display_summary: '一句话讲清注意力',
      reason: '与《Deep Learning》相似度92%'
    }
  ],
  degraded: true
}
describe('Discovery interactions', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) => {
        const path = String(url)
        if (path.startsWith('/api/recommendations/today'))
          return Response.json(snapshot)
        if (path === '/api/recommendations/state')
          return Response.json({
            bookmarks: {},
            seen_ids: {},
            dismissed_ids: {},
            liked_ids: {},
            saved_later: []
          })
        if (path.startsWith('/api/recommendations/trending'))
          return Response.json([
            {
              ...candidate,
              arxiv_id: '2612.99999',
              title: 'Trending Frontier Paper',
              source: 'hf_daily',
              upvotes: 142,
              reason: 'HF 今日热门 · 142 赞'
            }
          ])
        if (path.startsWith('/api/jobs?')) return Response.json([])
        if (path.startsWith('/api/search')) return Response.json([candidate])
        return Response.json({ detail: 'not found' }, { status: 404 })
      })
    )
  })
  test('selected papers remain visible and can be unselected', async () => {
    const user = userEvent.setup()
    const onUnstage = vi.fn()
    render(
      <Home
        stagedKeys={new Set(['1706.03762'])}
        onStage={vi.fn()}
        onUnstage={onUnstage}
        onIngested={vi.fn()}
      />
    )
    const checkbox = await screen.findByRole('checkbox', { name: /取消选择/ })
    expect(checkbox).toBeChecked()
    await user.click(checkbox)
    expect(onUnstage).toHaveBeenCalledWith('1706.03762')
    expect(
      screen.getByRole('button', { name: candidate.title })
    ).toBeInTheDocument()
  })
  test('explains stale snapshots and degraded ranking without unrelated thumbnails', async () => {
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )
    await screen.findByRole('heading', { name: '最近推荐' })
    expect(screen.getByText(/尚未更新到今天/)).toBeInTheDocument()
    expect(screen.getByText(/未经兴趣相似度排序/)).toBeInTheDocument()
    expect(screen.getByText(/与"Deep Learning"相似度92%/)).toBeInTheDocument()
    expect(screen.getByText('一句话讲清注意力')).toBeInTheDocument()
    expect(document.querySelector('img')).toBeNull()
  })
  test('invalid years do not submit requests', async () => {
    const user = userEvent.setup()
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )
    await user.type(screen.getByRole('textbox'), 'attention')
    await user.click(screen.getByRole('button', { name: /年份/ }))
    await user.clear(screen.getByLabelText('起始年份'))
    await user.type(screen.getByLabelText('起始年份'), '2099')
    await user.click(screen.getByRole('button', { name: '搜索' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('请输入有效年份')
    expect(
      vi
        .mocked(fetch)
        .mock.calls.some(([url]) => String(url).startsWith('/api/search'))
    ).toBe(false)
  })
  test('failed search preserves previous results and labels their query', async () => {
    const user = userEvent.setup()
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )
    await user.type(screen.getByRole('textbox'), 'attention')
    await user.click(screen.getByRole('button', { name: '搜索' }))
    await screen.findByRole('heading', { name: /检索结果/ })
    vi.mocked(fetch).mockImplementation(async () =>
      Response.json({ detail: 'Network unavailable' }, { status: 503 })
    )
    await user.clear(screen.getByRole('textbox'))
    await user.type(screen.getByRole('textbox'), 'memory')
    await user.click(screen.getByRole('button', { name: '搜索' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      '上次成功检索“attention”'
    )
    expect(
      screen.getByRole('heading', { name: /检索结果/ })
    ).toBeInTheDocument()
  })
  test('known papers open directly instead of being generated twice', async () => {
    const user = userEvent.setup()
    const onOpenPaper = vi.fn()
    render(
      <Home
        stagedKeys={new Set()}
        onStage={vi.fn()}
        onIngested={vi.fn()}
        onOpenPaper={onOpenPaper}
        papers={[{ slug: '1706.03762', title: candidate.title } as never]}
      />
    )
    await user.click(await screen.findByRole('button', { name: '打开论文' }))
    expect(onOpenPaper).toHaveBeenCalledWith('1706.03762')
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })
  test('arxiv URLs default to one-click ingest and show instant preview', async () => {
    const base = fetch
    const onIngested = vi.fn()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        if (String(url) === '/api/search/arxiv/1706.03762') {
          return Response.json(candidate)
        }
        if (String(url) === '/api/papers/fetch') {
          expect(JSON.parse(String(init?.body))).toMatchObject({
            arxiv_id: '1706.03762',
            and_ingest: true,
            mode: 'agent'
          })
          return Response.json({ job_id: 'fetch-1', status: 'running' })
        }
        if (String(url) === '/api/jobs/fetch-1')
          return Response.json({
            job_id: 'fetch-1',
            status: 'succeeded',
            result: { slug: '1706.03762' }
          })
        return base(url, init)
      })
    )
    const user = userEvent.setup()
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={onIngested} />
    )
    await user.type(
      screen.getByRole('textbox'),
      'https://arxiv.org/abs/1706.03762'
    )
    await screen.findByLabelText('arXiv 论文即时预览')
    expect(screen.getByLabelText(/下载后立即生成/)).toBeChecked()
    await user.click(screen.getByRole('button', { name: '一键入库并生成摘要' }))
    await waitFor(() => expect(onIngested).toHaveBeenCalledWith('1706.03762'))
  })
  test('dismissing a recommendation removes it and surfaces undo', async () => {
    const base = fetch
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        if (String(url) === '/api/recommendations/dismiss') {
          return Response.json({
            bookmarks: {},
            seen_ids: {},
            dismissed_ids: { '1706.03762': '2026-11-30T00:00:00Z' }
          })
        }
        return base(url, init)
      })
    )
    const user = userEvent.setup()
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )
    await user.click(
      await screen.findByRole('button', { name: /不感兴趣 Attention Is All You Need/ })
    )
    expect(await screen.findByText(/标记为不感兴趣/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '撤销' })).toBeInTheDocument()
  })
  test('displays unreadable source health alert explicitly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) => {
        const path = String(url)
        if (path.startsWith('/api/recommendations/today'))
          return Response.json({
            ...snapshot,
            candidates: [],
            source_statuses: [
              {
                source: 'arxiv',
                status: 'unreadable',
                message: 'arXiv timeout',
                item_count: 0
              }
            ]
          })
        if (path.startsWith('/api/jobs?')) return Response.json([])
        return Response.json({ detail: 'not found' }, { status: 404 })
      })
    )
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )
    expect(await screen.findByText(/部分数据源本次不可读/)).toBeInTheDocument()
    expect(screen.getByText(/arXiv timeout/)).toBeInTheDocument()
  })
  test('switches between For You, Trending, and Read Later channels with like and save actions', async () => {
    const base = fetch
    let savedLater: unknown[] = []
    let likedIds: Record<string, string> = {}
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url)
        if (path === '/api/recommendations/like' && init?.method === 'POST') {
          likedIds = { '1706.03762': '2026-12-05T00:00:00Z' }
          return Response.json({
            bookmarks: {},
            seen_ids: {},
            dismissed_ids: {},
            liked_ids: likedIds,
            saved_later: savedLater
          })
        }
        if (path === '/api/recommendations/saved' && init?.method === 'POST') {
          const body = JSON.parse(String(init.body))
          savedLater = [{ ...body, saved_at: '2026-12-05T00:00:00Z' }]
          return Response.json({
            bookmarks: {},
            seen_ids: {},
            dismissed_ids: {},
            liked_ids: likedIds,
            saved_later: savedLater
          })
        }
        return base(url, init)
      })
    )

    const user = userEvent.setup()
    render(
      <Home stagedKeys={new Set()} onStage={vi.fn()} onIngested={vi.fn()} />
    )

    await user.click(
      await screen.findByRole('button', { name: /相关 Attention Is All You Need/ })
    )
    expect(
      screen.getByRole('button', { name: /相关 Attention Is All You Need/ })
    ).toHaveAttribute('aria-pressed', 'true')

    await user.click(
      screen.getByRole('button', { name: /稍后读 Attention Is All You Need/ })
    )

    await user.click(screen.getByRole('tab', { name: /今日热门/ }))
    expect(await screen.findByText('Trending Frontier Paper')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /稍后读/ }))
    expect(
      await screen.findByRole('button', { name: 'Attention Is All You Need' })
    ).toBeInTheDocument()
  })
  test.each([
    ['1706.03762', '1706.03762'],
    ['https://arxiv.org/pdf/2401.12345v2.pdf', '2401.12345v2'],
    ['arXiv:hep-th/9901001', 'hep-th/9901001'],
    ['graph retrieval', null],
    ['https://evil.example/1706.03762', null]
  ])('recognizes paper input %s', (value, expected) => {
    expect(arxivIdFromInput(value)).toBe(expected)
  })
})
