import { ReactElement, useEffect, useState } from 'react'
import {
  ChevronDown,
  ChevronUp,
  ListTodo,
  Menu,
  Moon,
  Search,
  Sun
} from 'lucide-react'
import Dialog from './Dialog'

type Destination = {
  key: string
  label: string
  icon: ReactElement
  active: boolean
  onClick: () => void
}
type Props = {
  items: Destination[]
  onBrandClick: () => void
  activityCount: number
  activityActive: boolean
  onOpenActivity: () => void
  collapsed: boolean
  onToggle: () => void
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  onSearch: () => void
}

export default function WorkspaceHeader({
  items,
  onBrandClick,
  activityCount,
  activityActive,
  onOpenActivity,
  collapsed,
  onToggle,
  theme,
  onToggleTheme,
  onSearch
}: Props) {
  const [menu, setMenu] = useState(false)
  useEffect(() => {
    function handleKey(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k')
        return
      if (document.querySelector('[aria-modal="true"]')) return
      event.preventDefault()
      onSearch()
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [onSearch])

  const themeLabel = theme === 'dark' ? '切换浅色外观' : '切换深色外观'
  const toggleLabel = collapsed ? '展开导航' : '收起导航'
  const links = items.map((item) => (
    <button
      key={item.key}
      title={item.label}
      aria-label={item.label}
      aria-current={item.active ? 'page' : undefined}
      onClick={() => {
        setMenu(false)
        item.onClick()
      }}
    >
      {item.icon}
      <span>{item.label}</span>
    </button>
  ))

  return (
    <header className={`app-header ${collapsed ? 'is-compact' : ''}`}>
      <div className="header-inner">
        <button
          className="header-icon mobile-menu"
          onClick={() => setMenu(true)}
          aria-label="打开导航"
        >
          <Menu size={20} />
        </button>
        <button
          className="brand"
          onClick={onBrandClick}
          aria-label="论文透镜 发现页"
        >
          <img width="38" height="38" src="/lens.svg" alt="" />
          PaperLens
        </button>
        <nav className="header-links" aria-label="主导航">
          {links}
        </nav>
        <div className="header-actions">
          <button
            className="header-find"
            aria-label="快速查找论文"
            onClick={onSearch}
            title="快速查找论文 (Ctrl / ⌘ K)"
          >
            <Search size={16} />
            <span>快速查找</span>
            <kbd>{navigator.platform.includes('Mac') ? '⌘ K' : 'Ctrl K'}</kbd>
          </button>
          <button
            className="header-icon"
            title="任务中心"
            aria-label="任务中心"
            onClick={onOpenActivity}
          >
            <ListTodo size={19} />
            {activityCount > 0 && (
              <span className={`task-count ${activityActive ? 'running' : ''}`}>
                {activityCount}
              </span>
            )}
          </button>
          <button
            className="header-icon"
            onClick={onToggleTheme}
            title={themeLabel}
            aria-label={themeLabel}
          >
            {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <button
            className="header-icon header-density"
            onClick={onToggle}
            title={toggleLabel}
            aria-label={toggleLabel}
          >
            {collapsed ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
          </button>
        </div>
      </div>
      {menu && (
        <Dialog
          title="导航"
          className="mobile-navigation"
          onClose={() => setMenu(false)}
        >
          <nav aria-label="移动导航">{links}</nav>
        </Dialog>
      )}
    </header>
  )
}
