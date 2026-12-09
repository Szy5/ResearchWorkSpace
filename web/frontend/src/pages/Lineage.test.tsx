import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test, vi } from 'vitest'
import Dashboard from './Dashboard'
import LineageExplorer from './LineageExplorer'
import LineageMiniGraph from '../components/LineageMiniGraph'
import PriorWorksView from '../components/PriorWorksView'

describe('Live lineage UI', () => {
  test('PriorWorksView links in-library prior works, enables one-click ingest, and shows co-citations', async () => {
    const user = userEvent.setup()
    const onOpenPaper = vi.fn()
    const onQuickIngest = vi.fn()

    render(
      <PriorWorksView
        value={{
          synthesis_narrative: '综合分析。',
          prior_works: [
            {
              title: 'In-Library Foundation',
              authors: 'Alice et al.',
              year: 2024,
              arxiv_id: '2401.00001',
              role: 'Foundation',
              relationship_sentence: 'Direct base.'
            },
            {
              title: 'Unread Classic',
              authors: 'Bob et al.',
              year: 2023,
              arxiv_id: '未知',
              role: 'Baseline',
              relationship_sentence: 'Key baseline.'
            }
          ]
        }}
        lineage={{
          slug: 'current-paper',
          title: 'Current Paper',
          upstream: [
            {
              key: 'arxiv:2401.00001',
              title: 'In-Library Foundation',
              authors: 'Alice et al.',
              year: 2024,
              arxiv_id: '2401.00001',
              role: 'Foundation',
              relationship_sentence: 'Direct base.',
              in_library: true,
              library_slug: 'in-lib-slug',
              also_cited_by: []
            },
            {
              key: 'arxiv:2210.03629',
              title: 'Unread Classic',
              authors: 'Bob et al.',
              year: 2023,
              arxiv_id: '2210.03629',
              role: 'Baseline',
              relationship_sentence: 'Key baseline.',
              in_library: false,
              library_slug: null,
              also_cited_by: [
                {
                  slug: 'peer-paper',
                  title: 'Peer Library Paper',
                  year: 2026,
                  role: 'Inspiration',
                  relationship_sentence: 'Uses it too.'
                }
              ]
            }
          ],
          downstream: [],
          related: []
        }}
        onOpenPaper={onOpenPaper}
        onQuickIngest={onQuickIngest}
      />
    )

    await user.click(screen.getByRole('button', { name: /已收录 · 打开/ }))
    expect(onOpenPaper).toHaveBeenCalledWith('in-lib-slug')

    await user.click(screen.getByRole('button', { name: /一键补课生成摘要/ }))
    expect(onQuickIngest).toHaveBeenCalledWith('2210.03629')

    await user.click(screen.getByRole('button', { name: 'Peer Library Paper' }))
    expect(onOpenPaper).toHaveBeenCalledWith('peer-paper')
  })

  test('Dashboard switches to Foundations tab and triggers quick ingest or paper navigation', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url)
      if (path.startsWith('/api/lineage/foundations')) {
        return Response.json({
          total_papers: 76,
          total_relations: 476,
          total_foundations: 1,
          foundations: [
            {
              key: 'arxiv:2210.03629',
              title: 'ReAct: Synergizing Reasoning and Acting',
              authors: 'Yao et al.',
              year: 2022,
              arxiv_id: '2210.03629',
              in_library: false,
              library_slug: null,
              cited_count: 14,
              roles: { Foundation: 9, Inspiration: 5 },
              citing_papers: [
                {
                  slug: 'search-agent',
                  title: 'SearchArt Agent',
                  year: 2026,
                  role: 'Foundation',
                  relationship_sentence: 'Builds on ReAct.'
                }
              ]
            }
          ]
        })
      }
      if (path.startsWith('/api/lineage/clusters')) {
        return Response.json({
          total_papers: 76,
          clustered_papers: 58,
          unclustered_count: 18,
          clusters: [
            {
              cluster_id: 1,
              label: 'Reflexion · Voyager 脉络',
              paper_count: 14,
              top_foundations: [
                {
                  key: 'arxiv:2303.11366',
                  title: 'Reflexion: Language Agents',
                  arxiv_id: '2303.11366',
                  in_library: false,
                  library_slug: null,
                  cited_count: 8
                }
              ],
              papers: [
                {
                  slug: 'search-agent',
                  title: 'SearchArt Agent',
                  year: 2026,
                  primary_pattern: 'P01',
                  connection_count: 6
                }
              ]
            }
          ]
        })
      }
      if (path === '/api/papers/fetch' && init?.method === 'POST') {
        return Response.json({ job_id: 'job-react', status: 'running' })
      }
      return Response.json({ detail: 'not found' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <Dashboard
        layout="page"
        papers={[]}
        selectedSlug={null}
        loading={false}
        error={null}
        reviewedFilter={undefined}
        onSelect={onSelect}
        onReviewedFilter={vi.fn()}
      />
    )

    await user.click(screen.getByRole('tab', { name: /研究脉络簇/ }))
    expect(
      await screen.findByText('Reflexion · Voyager 脉络')
    ).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /高频基石/ }))
    expect(
      await screen.findByText('ReAct: Synergizing Reasoning and Acting')
    ).toBeInTheDocument()
    expect(screen.getByText('14 篇依赖')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /SearchArt Agent/ }))
    expect(onSelect).toHaveBeenCalledWith('search-agent')

    await user.click(screen.getByRole('button', { name: /一键补课生成摘要/ }))
    expect(
      await screen.findByText(/已加入生成/)
    ).toBeInTheDocument()
  })

  test('LineageMiniGraph renders 2-hop SVG nodes and opens in-library papers on click', async () => {
    const user = userEvent.setup()
    const onOpenPaper = vi.fn()
    render(
      <LineageMiniGraph
        graph={{
          slug: 'center-paper',
          title: 'Center Paper',
          nodes: [
            {
              id: 'lib:center-paper',
              label: 'Center Paper',
              title: 'Center Paper',
              kind: 'center',
              slug: 'center-paper',
              in_library: true,
              role: '',
              cited_count: 0
            },
            {
              id: 'arxiv:2210.03629',
              label: 'ReAct',
              title: 'ReAct: Synergizing Reasoning and Acting',
              kind: 'upstream',
              arxiv_id: '2210.03629',
              in_library: false,
              role: 'Foundation',
              cited_count: 14
            },
            {
              id: 'lib:peer-a',
              label: 'Peer Agent',
              title: 'Peer Agent Paper',
              kind: 'peer',
              slug: 'peer-a',
              in_library: true,
              role: '共引 2 篇',
              cited_count: 0
            }
          ],
          edges: [
            {
              source: 'arxiv:2210.03629',
              target: 'lib:center-paper',
              kind: 'cites',
              role: 'Foundation',
              label: 'Foundation'
            },
            {
              source: 'lib:center-paper',
              target: 'lib:peer-a',
              kind: 'co_cited',
              role: '',
              label: '共引 2 篇'
            }
          ]
        }}
        onOpenPaper={onOpenPaper}
      />
    )
    expect(screen.getByText('2-Hop 脉络小图')).toBeInTheDocument()
    await user.click(screen.getByText('Peer Agent'))
    expect(onOpenPaper).toHaveBeenCalledWith('peer-a')
  })

  test('LineageExplorer renders cluster timeline graph and opens selected paper', async () => {
    const user = userEvent.setup()
    const onOpenPaper = vi.fn()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) => {
        const path = String(url)
        if (path.startsWith('/api/lineage/clusters/1/graph')) {
          return Response.json({
            cluster_id: 1,
            label: 'Reflexion · Voyager 脉络',
            paper_count: 2,
            nodes: [
              {
                id: 'arxiv:2303.11366',
                label: 'Reflexion',
                title: 'Reflexion: Language Agents',
                year: 2023,
                arxiv_id: '2303.11366',
                slug: null,
                in_library: false,
                primary_pattern: '',
                cited_count: 8,
                authority_score: 71.3
              },
              {
                id: 'lib:search-agent',
                label: 'SearchArt',
                title: 'SearchArt: Long-Horizon Agent',
                year: 2026,
                arxiv_id: '2607.24850',
                slug: 'search-agent',
                in_library: true,
                primary_pattern: 'P01',
                cited_count: 0,
                authority_score: 12.0
              }
            ],
            edges: [
              {
                source: 'arxiv:2303.11366',
                target: 'lib:search-agent',
                role: 'Foundation',
                relationship_sentence: 'Extends Reflexion memory.'
              }
            ]
          })
        }
        if (path.startsWith('/api/lineage/clusters')) {
          return Response.json({
            total_papers: 77,
            clustered_papers: 58,
            unclustered_count: 19,
            clusters: [
              {
                cluster_id: 1,
                label: 'Reflexion · Voyager 脉络',
                paper_count: 2,
                top_foundations: [],
                papers: []
              }
            ]
          })
        }
        if (path.startsWith('/api/lineage/foundations')) {
          return Response.json({
            total_papers: 77,
            total_relations: 476,
            total_foundations: 1,
            foundations: []
          })
        }
        return Response.json({ detail: 'not found' }, { status: 404 })
      })
    )

    render(<LineageExplorer onOpenPaper={onOpenPaper} />)

    expect(
      await screen.findByText('Reflexion · Voyager 脉络')
    ).toBeInTheDocument()
    const nodeText = await screen.findByText('SearchArt')
    await user.click(nodeText)
    await user.click(
      await screen.findByRole('button', { name: /打开论文阅读/ })
    )
    expect(onOpenPaper).toHaveBeenCalledWith('search-agent')
  })
})
