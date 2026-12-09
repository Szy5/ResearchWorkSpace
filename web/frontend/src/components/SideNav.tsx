import { ReactElement } from 'react'
import {
  Aperture,
  ListTodo,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun
} from 'lucide-react'

export type SideNavItem = {
  key: string
  label: string
  icon: ReactElement
  active: boolean
  onClick: () => void
}

type Props = {
  items: SideNavItem[]
  onBrandClick: () => void
  activityCount?: number
  activityActive?: boolean
  onOpenActivity?: () => void
  collapsed?: boolean
  onToggle?: () => void
  theme?: 'light' | 'dark'
  onToggleTheme?: () => void
}

export default function SideNav({
  items,
  onBrandClick,
  activityCount = 0,
  activityActive,
  onOpenActivity,
  collapsed,
  onToggle,
  theme = 'light',
  onToggleTheme
}: Props) {
  return (
    <nav
      className={`app-sidebar ${collapsed ? 'is-compact' : ''}`}
      aria-label="主导航"
    >
      <button
        className="brand"
        onClick={onBrandClick}
        aria-label="论文透镜 发现页"
      >
        <span className="brand-mark" aria-hidden="true">
          <Aperture size={17} strokeWidth={2.2} />
        </span>
        <span className="nav-label brand-wordmark">
          论文<span className="text-moss">透镜</span>
        </span>
      </button>

      <div className="nav-items">
        {items
          .filter((item) => item.key !== 'manage')
          .map((item) => (
            <button
              key={item.key}
              className={`side-nav-button ${item.active ? 'is-active' : ''}`}
              title={item.label}
              aria-label={item.label}
              aria-current={item.active ? 'page' : undefined}
              onClick={item.onClick}
            >
              {item.icon}
              <span className="nav-label">{item.label}</span>
            </button>
          ))}
      </div>

      <div className="nav-footer">
        {onOpenActivity && (
          <button
            className="side-nav-button"
            title="任务中心"
            aria-label="任务中心"
            onClick={onOpenActivity}
          >
            <span className="relative flex items-center justify-center">
              <ListTodo size={17} />
              {activityActive && <i className="task-dot" />}
            </span>
            <span className="nav-label">任务中心</span>
            {activityCount > 0 && (
              <span className="nav-count">{activityCount}</span>
            )}
          </button>
        )}
        {items
          .filter((item) => item.key === 'manage')
          .map((item) => (
            <button
              key={item.key}
              title={item.label}
              aria-label={item.label}
              className={`side-nav-button ${item.active ? 'is-active' : ''}`}
              onClick={item.onClick}
            >
              {item.icon}
              <span className="nav-label">{item.label}</span>
            </button>
          ))}
        {onToggleTheme && (
          <button
            className="side-nav-button"
            onClick={onToggleTheme}
            title={theme === 'dark' ? '切换浅色外观' : '切换深色外观'}
            aria-label={theme === 'dark' ? '切换浅色外观' : '切换深色外观'}
          >
            {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
            <span className="nav-label">
              {theme === 'dark' ? '浅色模式' : '深色模式'}
            </span>
          </button>
        )}
        <button
          className="side-nav-button sidebar-toggle"
          onClick={onToggle}
          title={collapsed ? '展开导航' : '收起导航'}
          aria-label={collapsed ? '展开导航' : '收起导航'}
        >
          {collapsed ? (
            <PanelLeftOpen size={17} />
          ) : (
            <PanelLeftClose size={17} />
          )}
          <span className="nav-label">收起导航</span>
        </button>
      </div>
    </nav>
  )
}
