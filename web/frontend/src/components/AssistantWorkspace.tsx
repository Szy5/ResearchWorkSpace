import { ReactNode, useEffect, useRef, useState } from 'react'
import {
  Info,
  Maximize2,
  MessageSquare,
  Minimize2,
  PanelLeft,
  PanelRight,
  PictureInPicture2,
  X
} from 'lucide-react'
import { readStored, writeStored } from '../utils/storage'

export type AssistantMode =
  | 'dock-right'
  | 'dock-left'
  | 'floating'
  | 'fullscreen'

type Props = {
  narrow?: boolean
  open: boolean
  mode: AssistantMode
  infoBadgeCount?: number
  infoOpen?: boolean
  onOpenChange: (open: boolean) => void
  onModeChange: (mode: AssistantMode) => void
  onToggleInfo: () => void
  children: ReactNode
}

type FloatingBox = {
  x: number
  y: number
  width: number
  height: number
}

function defaultFloatingBox(): FloatingBox {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440
  const vh = typeof window !== 'undefined' ? window.innerHeight : 900
  const width = Math.min(520, Math.max(360, vw - 48))
  const height = Math.min(620, Math.max(420, vh - 120))
  return {
    x: Math.max(16, vw - width - 24),
    y: Math.max(60, vh - height - 24),
    width,
    height
  }
}

export default function AssistantWorkspace({
  open,
  narrow,
  mode,
  infoBadgeCount = 0,
  infoOpen = false,
  onOpenChange,
  onModeChange,
  onToggleInfo,
  children
}: Props) {
  const [prevMode, setPrevMode] = useState<
    Exclude<AssistantMode, 'fullscreen'>
  >(mode === 'fullscreen' ? 'dock-right' : mode)
  const [box, setBox] = useState<FloatingBox>(() =>
    readStored<FloatingBox>('paper-wiki.assistant-box', defaultFloatingBox())
  )
  const dragging = useRef<{
    startX: number
    startY: number
    originX: number
    originY: number
  } | null>(null)
  const resizing = useRef<{
    startX: number
    startY: number
    originBox: FloatingBox
  } | null>(null)

  useEffect(() => {
    if (mode !== 'fullscreen') setPrevMode(mode)
  }, [mode])

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.defaultPrevented ||
        document.querySelector('[aria-modal="true"], .model-picker')
      )
        return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'j') {
        e.preventDefault()
        onOpenChange(!open)
      } else if (e.key === 'Escape' && open && mode === 'fullscreen') {
        if (narrow) onOpenChange(false)
        else onModeChange(prevMode)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, narrow, mode, prevMode, onOpenChange, onModeChange])

  useEffect(() => {
    if (mode !== 'floating') return
    const onMouseMove = (e: MouseEvent) => {
      if (dragging.current) {
        const dx = e.clientX - dragging.current.startX
        const dy = e.clientY - dragging.current.startY
        setBox((prev) => {
          const next = {
            ...prev,
            x: Math.max(
              12,
              Math.min(
                window.innerWidth - prev.width - 12,
                dragging.current!.originX + dx
              )
            ),
            y: Math.max(
              52,
              Math.min(window.innerHeight - 120, dragging.current!.originY + dy)
            )
          }
          return next
        })
      } else if (resizing.current) {
        const dx = e.clientX - resizing.current.startX
        const dy = e.clientY - resizing.current.startY
        const ob = resizing.current.originBox
        const nextWidth = Math.max(
          340,
          Math.min(window.innerWidth - 32, ob.width - dx)
        )
        const nextHeight = Math.max(
          380,
          Math.min(window.innerHeight - 80, ob.height - dy)
        )
        const nextX = ob.x + (ob.width - nextWidth)
        const nextY = ob.y + (ob.height - nextHeight)
        setBox({
          x: Math.max(12, nextX),
          y: Math.max(52, nextY),
          width: nextWidth,
          height: nextHeight
        })
      }
    }
    const onMouseUp = () => {
      if (dragging.current || resizing.current) {
        dragging.current = null
        resizing.current = null
        setBox((curr) => {
          writeStored('paper-wiki.assistant-box', curr)
          return curr
        })
      }
    }
    window.addEventListener('mousemove', onMouseMove)
    window.addEventListener('mouseup', onMouseUp)
    return () => {
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', onMouseUp)
    }
  }, [mode])

  function switchMode(next: AssistantMode) {
    onModeChange(next)
    writeStored(
      'paper-wiki.assistant-mode',
      next === 'fullscreen' ? prevMode : next
    )
  }

  const header = (
    <header
      className={`assistant-chrome-header ${mode === 'floating' ? 'is-draggable' : ''}`}
      onMouseDown={(e) => {
        if (mode !== 'floating') return
        if ((e.target as HTMLElement).closest('button')) return
        dragging.current = {
          startX: e.clientX,
          startY: e.clientY,
          originX: box.x,
          originY: box.y
        }
      }}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="assistant-dot" />
        <h2 className="truncate text-xs font-semibold text-ink">AI 伴读</h2>
      </div>
      <div className="flex items-center gap-0.5">
        {!narrow && (
          <>
            <button
              type="button"
              className={`assistant-mode-btn ${mode === 'dock-left' ? 'is-active' : ''}`}
              aria-label="停靠在左侧"
              title="停靠在左侧"
              onClick={() => switchMode('dock-left')}
            >
              <PanelLeft size={13} />
            </button>
            <button
              type="button"
              className={`assistant-mode-btn ${mode === 'dock-right' ? 'is-active' : ''}`}
              aria-label="停靠在右侧"
              title="停靠在右侧"
              onClick={() => switchMode('dock-right')}
            >
              <PanelRight size={13} />
            </button>
            <button
              type="button"
              className={`assistant-mode-btn ${mode === 'floating' ? 'is-active' : ''}`}
              aria-label="浮动面板"
              title="浮动面板（可拖拽）"
              onClick={() => switchMode('floating')}
            >
              <PictureInPicture2 size={13} />
            </button>
            <button
              type="button"
              className={`assistant-mode-btn ${mode === 'fullscreen' ? 'is-active' : ''}`}
              aria-label={mode === 'fullscreen' ? '还原窗口' : '全屏展开'}
              title={mode === 'fullscreen' ? '还原窗口 (Esc)' : '全屏展开'}
              onClick={() =>
                switchMode(mode === 'fullscreen' ? prevMode : 'fullscreen')
              }
            >
              {mode === 'fullscreen' ? (
                <Minimize2 size={13} />
              ) : (
                <Maximize2 size={13} />
              )}
            </button>
          </>
        )}
        <button
          type="button"
          className="assistant-mode-btn"
          aria-label="收起 AI 伴读"
          title="收起 (⌘J)"
          onClick={() => onOpenChange(false)}
        >
          <X size={14} />
        </button>
      </div>
    </header>
  )

  if (!open) {
    return (
      <div className="assistant-fab-stack" aria-label="快捷辅助入口">
        <button
          type="button"
          className={`assistant-fab-secondary ${infoOpen ? 'is-active' : ''}`}
          aria-label="论文信息"
          title="论文信息（前作、范式、核验）"
          onClick={onToggleInfo}
        >
          <Info size={18} />
          {infoBadgeCount > 0 && (
            <span className="assistant-fab-badge">{infoBadgeCount}</span>
          )}
        </button>
        <button
          type="button"
          className="assistant-fab-primary"
          aria-label="打开 AI 伴读"
          title="AI 伴读 (⌘J)"
          onClick={() => onOpenChange(true)}
        >
          <MessageSquare size={20} />
        </button>
      </div>
    )
  }

  if (mode === 'floating') {
    const clampedX = Math.max(
      12,
      Math.min(
        (typeof window !== 'undefined' ? window.innerWidth : 1440) -
          box.width -
          12,
        box.x
      )
    )
    const clampedY = Math.max(
      52,
      Math.min(
        (typeof window !== 'undefined' ? window.innerHeight : 900) - 120,
        box.y
      )
    )
    return (
      <section
        className="assistant-floating-panel"
        aria-label="AI 伴读浮动工作台"
        style={{
          left: `${clampedX}px`,
          top: `${clampedY}px`,
          width: `${box.width}px`,
          height: `${box.height}px`
        }}
      >
        <div
          className="assistant-resize-nw"
          aria-hidden="true"
          onMouseDown={(e) => {
            e.preventDefault()
            resizing.current = {
              startX: e.clientX,
              startY: e.clientY,
              originBox: box
            }
          }}
        />
        {header}
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
      </section>
    )
  }

  if (mode === 'fullscreen') {
    return (
      <section
        className="assistant-fullscreen-panel"
        aria-label="AI 伴读全屏工作台"
      >
        {header}
        <div className="mx-auto flex min-h-0 w-full max-w-4xl flex-1 flex-col overflow-hidden">
          {children}
        </div>
      </section>
    )
  }

  return (
    <aside
      className={`assistant-docked-panel ${mode === 'dock-left' ? 'is-left' : 'is-right'}`}
      aria-label="AI 伴读停靠工作台"
    >
      {header}
      <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
    </aside>
  )
}
