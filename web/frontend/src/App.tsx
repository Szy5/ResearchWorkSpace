import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Compass,
  GitBranch,
  Search,
  Send,
  Settings,
  Sparkles,
  X
} from 'lucide-react'
import { listPapers, PaperListItem } from './api/client'
import Dashboard from './pages/Dashboard'
import PaperDetail from './pages/PaperDetail'
import Home, { arxivIdFromInput } from './pages/Home'
import LineageExplorer from './pages/LineageExplorer'
import Management from './pages/Management'
import WeChatStudio from './pages/WeChatStudio'
import SideNav from './components/SideNav'
import ActivityDrawer from './components/ActivityDrawer'
import { useBatchGeneration } from './hooks/useBatchGeneration'
import { useActivityJobs } from './hooks/useActivityJobs'
import useWorkspaceRoute, { WorkspaceRoute } from './hooks/useWorkspaceRoute'
import {
  NavigationGuardProvider,
  useNavigationGuard
} from './context/NavigationGuard'
import useScrollMemory from './hooks/useScrollMemory'
import { readStored, writeStored } from './utils/storage'

export default function App() {
  return (
    <NavigationGuardProvider>
      <Workspace />
    </NavigationGuardProvider>
  )
}

function Workspace() {
  const { route, navigate } = useWorkspaceRoute()
  const { request: requestNavigation } = useNavigationGuard()
  const [readerRefresh, setReaderRefresh] = useState(0)
  const [papers, setPapers] = useState<PaperListItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activityOpen, setActivityOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() =>
    readStored('paper-wiki.sidebar-collapsed', false)
  )
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const saved = readStored<string>('paper-wiki.theme', 'light')
    return saved === 'dark' ? 'dark' : 'light'
  })
  const [readingSidebarOverride, setReadingSidebarOverride] = useState<
    boolean | null
  >(null)

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    writeStored('paper-wiki.theme', theme)
  }, [theme])
  const [libraryDrawerOpen, setLibraryDrawerOpen] = useState(false)
  const [recentSlug, setRecentSlug] = useState<string | null>(() =>
    readStored('paper-wiki.recent-paper', null)
  )
  const [quickJump, setQuickJump] = useState('')
  const [injectedDiscoveryQuery, setInjectedDiscoveryQuery] = useState<{
    query: string
    nonce: number
  } | null>(null)
  const main = useRef<HTMLElement>(null)
  const requestId = useRef(0)
  const batch = useBatchGeneration()
  const jobs = useActivityJobs()
  const libraryContext = useRef<WorkspaceRoute>({ view: 'papers' })
  if (route.view === 'papers') libraryContext.current = route
  useScrollMemory(main, `paper-wiki.page-scroll.${route.view}`)

  const isReadingPaper = route.view === 'papers' && Boolean(route.slug)

  useEffect(() => {
    if (!isReadingPaper) {
      setLibraryDrawerOpen(false)
      setReadingSidebarOverride(null)
    }
  }, [isReadingPaper])

  useEffect(() => {
    if (!libraryDrawerOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLibraryDrawerOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [libraryDrawerOpen])

  const loadPapers = useCallback(async () => {
    const id = ++requestId.current
    setLoading(true)
    try {
      const next = await listPapers()
      if (id === requestId.current) {
        setPapers(next)
        setError(null)
      }
    } catch (err) {
      if (id === requestId.current)
        setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (id === requestId.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadPapers()
  }, [loadPapers])

  const finished = Object.values(batch.jobStatus).filter(
    (state) => state.status === 'succeeded'
  ).length
  useEffect(() => {
    if (finished) void loadPapers()
  }, [finished, loadPapers])

  useEffect(() => {
    if (batch.generating) void jobs.refresh()
  }, [batch.generating, jobs.refresh])

  useEffect(() => {
    if (route.view === 'papers' && route.slug) {
      setRecentSlug(route.slug)
      writeStored('paper-wiki.recent-paper', route.slug)
    }
  }, [route.view, route.slug])

  const query = route.q || ''
  const visiblePapers = useMemo(
    () =>
      papers.filter((paper) => {
        const matches =
          route.reviewed === undefined || paper.reviewed === route.reviewed
        return (
          matches &&
          (!query ||
            `${paper.title} ${paper.authors.join(' ')} ${paper.slug} ${paper.arxiv_id || ''}`
              .toLowerCase()
              .includes(query.toLowerCase()))
        )
      }),
    [papers, route.reviewed, query]
  )

  function go(next: WorkspaceRoute) {
    navigate(next)
    setActivityOpen(false)
  }

  function openPaper(slug: string) {
    setLibraryDrawerOpen(false)
    go({ ...libraryContext.current, view: 'papers', slug })
  }

  function handleQuickJump(event: FormEvent) {
    event.preventDefault()
    const raw = quickJump.trim()
    if (!raw) return
    const id = arxivIdFromInput(raw)
    if (id) {
      const normalized = id.replace(/v\d+$/, '')
      const existing = papers.find(
        (paper) =>
          (paper.arxiv_id || paper.slug)
            .replace(/^arXiv-/i, '')
            .replace(/v\d+$/, '') === normalized
      )
      setQuickJump('')
      if (existing) {
        openPaper(existing.slug)
        return
      }
      setInjectedDiscoveryQuery({ query: id, nonce: Date.now() })
      go({ view: 'home' })
      return
    }
    setQuickJump('')
    go({ view: 'papers', q: raw })
  }

  const selectable = batch.staged.filter(
    (item) =>
      !['pending', 'running', 'succeeded'].includes(
        batch.jobStatus[item.key]?.status ?? 'idle'
      )
  )
  const activeIds = new Set([
    ...jobs.activeJobs.map((job) => job.job_id),
    ...Object.entries(batch.jobIds)
      .filter(([key]) =>
        ['pending', 'running'].includes(batch.jobStatus[key]?.status)
      )
      .map(([, id]) => id)
  ])

  const effectiveSidebarCollapsed = isReadingPaper
    ? readingSidebarOverride !== null
      ? readingSidebarOverride
      : true
    : sidebarCollapsed

  const navItems = [
    {
      key: 'home',
      label: '发现',
      icon: <Compass size={18} />,
      active: route.view === 'home',
      onClick: () => go({ view: 'home' })
    },
    {
      key: 'papers',
      label: '论文库',
      icon: <BookOpen size={18} />,
      active: route.view === 'papers',
      onClick: () =>
        go({ ...libraryContext.current, view: 'papers', reviewed: undefined })
    },
    {
      key: 'lineage',
      label: '脉络图谱',
      icon: <GitBranch size={17} />,
      active: route.view === 'lineage',
      onClick: () => go({ view: 'lineage' })
    },
    {
      key: 'publish',
      label: '写作与发布',
      icon: <Send size={17} />,
      active: route.view === 'publish',
      onClick: () =>
        go({
          view: 'publish',
          slug: route.view === 'papers' ? route.slug : undefined
        })
    },
    {
      key: 'manage',
      label: '管理',
      icon: <Settings size={17} />,
      active: route.view === 'manage',
      onClick: () => go({ view: 'manage' })
    }
  ]

  return (
    <div className="app-shell">
      <SideNav
        items={navItems}
        onBrandClick={() => go({ view: 'home' })}
        activityCount={activeIds.size + selectable.length}
        activityActive={activeIds.size > 0}
        onOpenActivity={() => setActivityOpen(true)}
        collapsed={effectiveSidebarCollapsed}
        theme={theme}
        onToggleTheme={() =>
          setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))
        }
        onToggle={() => {
          if (isReadingPaper) {
            setReadingSidebarOverride(!effectiveSidebarCollapsed)
          } else {
            setSidebarCollapsed((prev) => {
              writeStored('paper-wiki.sidebar-collapsed', !prev)
              return !prev
            })
          }
        }}
      />
      <div className="workspace-body">
        {!isReadingPaper && (
          <header className="workspace-topbar">
            <div className="flex min-w-0 items-center gap-2 text-xs text-body">
              <span className="hidden sm:inline">论文透镜</span>
              <span className="hidden text-line-strong sm:inline">/</span>
              <span className="truncate font-medium text-ink">
                {
                  {
                    home: '探索与发现',
                    papers: '论文库',
                    lineage: '脉络图谱',
                    publish: '写作与发布',
                    manage: '管理'
                  }[route.view]
                }
              </span>
            </div>
            {route.view !== 'home' && (
              <form onSubmit={handleQuickJump} className="topbar-search">
                <Search size={13} className="flex-none text-muted" />
                <input
                  aria-label="全局直达 arXiv ID 或搜索论文库"
                  placeholder="输入 arXiv ID 直达，或搜索已收录论文…"
                  value={quickJump}
                  onChange={(e) => setQuickJump(e.target.value)}
                />
              </form>
            )}
            <button
              className="topbar-task"
              onClick={() => setActivityOpen(true)}
            >
              {activeIds.size ? (
                <>
                  <span className="status-dot" />
                  {activeIds.size} 个任务进行中
                </>
              ) : (
                <>
                  任务中心 <ArrowRight size={12} />
                </>
              )}
            </button>
          </header>
        )}
        <main
          ref={main}
          className={`workspace-main ${route.view === 'papers' || route.view === 'lineage' ? 'is-library' : ''}`}
          id="main-content"
        >
          <div hidden={route.view !== 'home'}>
            {error && (
              <p role="alert" className="alert-warn mx-6 mt-4">
                论文库暂时无法同步，已入库状态可能不完整。
                <button
                  className="ml-3 underline"
                  onClick={() => void loadPapers()}
                >
                  重新同步
                </button>
              </p>
            )}
            <Home
              stagedKeys={batch.stagedKeys}
              jobStatus={batch.jobStatus}
              papers={papers}
              recentSlug={recentSlug}
              externalQuery={injectedDiscoveryQuery}
              onStage={batch.stage}
              onUnstage={batch.unstage}
              onIngested={(slug) => {
                void loadPapers()
                openPaper(slug)
              }}
              onOpenPaper={openPaper}
              onOpenReviewQueue={() => go({ view: 'papers', reviewed: false })}
              onOpenLibrary={() => go({ view: 'papers', reviewed: undefined })}
            />
          </div>

          {route.view === 'papers' && (
            <div
              className={`library-workspace ${route.slug ? 'has-paper is-reading-focus' : 'is-library-gallery'}`}
            >
              {!route.slug ? (
                <div className="library-gallery-scroll">
                  <Dashboard
                    layout="page"
                    papers={visiblePapers}
                    selectedSlug={null}
                    loading={loading}
                    error={error}
                    reviewedFilter={route.reviewed}
                    onSelect={openPaper}
                    onReviewedFilter={(reviewed) => go({ ...route, reviewed })}
                    query={query}
                    onQuery={(q) =>
                      navigate({ ...route, q: q || undefined }, true)
                    }
                    onRetry={() => void loadPapers()}
                    onSearchInDiscovery={(q) => {
                      setInjectedDiscoveryQuery({ query: q, nonce: Date.now() })
                      go({ view: 'home' })
                    }}
                  />
                </div>
              ) : (
                <div className="reader-column">
                  <PaperDetail
                    refreshKey={readerRefresh}
                    slug={route.slug}
                    onChanged={() => void loadPapers()}
                    onOpenPaper={openPaper}
                    onOpenPublish={(slug) => go({ view: 'publish', slug })}
                    onTogglePaperDrawer={() =>
                      setLibraryDrawerOpen((prev) => !prev)
                    }
                    onBackToLibrary={() => go({ ...route, slug: undefined })}
                    onOpenActivity={() => setActivityOpen(true)}
                    activeTaskCount={activeIds.size}
                  />
                </div>
              )}

              {route.slug && libraryDrawerOpen && (
                <div
                  className="library-drawer-backdrop"
                  onMouseDown={(e) => {
                    if (e.target === e.currentTarget) setLibraryDrawerOpen(false)
                  }}
                >
                  <div
                    className="library-drawer-panel"
                    role="dialog"
                    aria-label="切换论文"
                  >
                    <div className="library-drawer-top">
                      <span className="text-xs font-semibold text-ink">
                        切换论文
                      </span>
                      <button
                        type="button"
                        className="icon-button h-7 w-7 border-0"
                        aria-label="关闭论文列表"
                        onClick={() => setLibraryDrawerOpen(false)}
                      >
                        <X size={14} />
                      </button>
                    </div>
                    <div className="min-h-0 flex-1 overflow-hidden">
                      <Dashboard
                        layout="drawer"
                        papers={visiblePapers}
                        selectedSlug={route.slug}
                        loading={loading}
                        error={error}
                        reviewedFilter={route.reviewed}
                        onSelect={openPaper}
                        onReviewedFilter={(reviewed) =>
                          go({ ...route, reviewed })
                        }
                        query={query}
                        onQuery={(q) =>
                          navigate({ ...route, q: q || undefined }, true)
                        }
                        onRetry={() => void loadPapers()}
                      />
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {route.view === 'lineage' && (
            <div className="h-full min-h-0 flex-1 overflow-hidden">
              <LineageExplorer
                onOpenPaper={openPaper}
                onSearchInDiscovery={(q) => {
                  setInjectedDiscoveryQuery({ query: q, nonce: Date.now() })
                  go({ view: 'home' })
                }}
              />
            </div>
          )}

          {route.view === 'publish' && (
            <div className="workspace-page">
              {route.slug && (
                <button
                  className="action-button mb-5"
                  onClick={() => openPaper(route.slug!)}
                >
                  <ArrowLeft size={14} />
                  返回来源论文
                </button>
              )}
              <WeChatStudio
                key={route.slug || route.document || 'studio'}
                initialSlug={route.slug || null}
                initialDocumentId={route.document}
              />
            </div>
          )}

          {route.view === 'manage' && (
            <div className="workspace-page">
              <Management
                onChanged={() => void loadPapers()}
                onOpenPaper={openPaper}
              />
            </div>
          )}
        </main>

        {route.view === 'home' && batch.staged.length > 0 && (
          <div className="selection-bar" role="status">
            <span>
              <strong>{batch.staged.length}</strong> 篇已选
              <span className="ml-2 hidden text-muted sm:inline">
                {selectable.length
                  ? '准备生成摘要与分析'
                  : '查看生成进度与结果'}
              </span>
            </span>
            <div className="flex items-center gap-2">
              <button
                className="action-button"
                onClick={() => setActivityOpen(true)}
              >
                查看已选
              </button>
              <button
                className="button-primary h-9"
                disabled={batch.sending || !selectable.length}
                onClick={() => {
                  void batch.generate(() => void jobs.refresh())
                }}
              >
                <Sparkles size={14} />
                {batch.sending
                  ? '提交中…'
                  : `生成摘要${selectable.length ? ` (${selectable.length})` : ''}`}
              </button>
            </div>
          </div>
        )}
      </div>

      <ActivityDrawer
        open={activityOpen}
        onClose={() => setActivityOpen(false)}
        {...batch}
        activeJobs={jobs.activeJobs}
        recentJobs={jobs.recentJobs}
        connectionError={batch.connectionError || jobs.error}
        onUnstage={batch.unstage}
        onGenerate={() => void batch.generate(() => void jobs.refresh())}
        onRetry={(key) => void batch.generate(() => void jobs.refresh(), key)}
        onDismissJob={jobs.dismissJob}
        onDismissAllRecent={jobs.dismissAllRecent}
        onOpenManage={() => go({ view: 'manage' })}
        onOpenResult={(slug, target) => {
          setActivityOpen(false)
          requestNavigation(() => {
            if (target === 'recommend_refresh' || target === 'fetch')
              go({ view: 'home' })
            else if (target === 'markdown_publish')
              go({ view: 'publish', document: slug })
            else if (
              target?.includes('wechat') ||
              target === 'render_blog_html'
            )
              go({ view: 'publish', slug })
            else {
              setReaderRefresh((value) => value + 1)
              openPaper(slug)
            }
          })
        }}
      />
    </div>
  )
}
