import { RefObject, useEffect, useState } from 'react'
import { Check, Copy, Lightbulb, MessageSquare } from 'lucide-react'

type Props = {
  containerRef: RefObject<HTMLElement | null>
  disabled?: boolean
  onAsk: (text: string) => void
  onExplain: (text: string) => void
}

type PopoverState = {
  text: string
  left: number
  top: number
  placement: 'above' | 'below'
}

export default function SelectionPopover({
  containerRef,
  disabled = false,
  onAsk,
  onExplain
}: Props) {
  const [popover, setPopover] = useState<PopoverState | null>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (disabled) {
      setPopover(null)
      return
    }
    const container = containerRef.current
    if (!container) return

    const updateSelection = () => {
      const sel = window.getSelection()
      if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
        setPopover(null)
        return
      }
      const text = sel.toString().trim()
      if (text.length < 6) {
        setPopover(null)
        return
      }
      const range = sel.getRangeAt(0)
      const anchor = range.commonAncestorContainer
      const node = anchor.nodeType === Node.TEXT_NODE ? anchor.parentNode : anchor
      if (!node || !container.contains(node)) {
        setPopover(null)
        return
      }
      const rect = range.getBoundingClientRect()
      if (!rect.width && !rect.height) {
        setPopover(null)
        return
      }
      const centerX = rect.left + rect.width / 2
      const clampedX = Math.max(
        130,
        Math.min(window.innerWidth - 130, centerX)
      )
      const preferAbove = rect.top > 90
      setCopied(false)
      setPopover({
        text: text.slice(0, 800),
        left: clampedX,
        top: preferAbove ? rect.top - 10 : rect.bottom + 10,
        placement: preferAbove ? 'above' : 'below'
      })
    }

    const handleMouseUp = () => {
      window.setTimeout(updateSelection, 10)
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPopover(null)
    }
    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null
      if (target?.closest('.selection-popover')) return
      setPopover(null)
    }
    const handleScroll = () => {
      setPopover(null)
    }

    container.addEventListener('mouseup', handleMouseUp)
    container.addEventListener('keyup', handleMouseUp)
    container.addEventListener('scroll', handleScroll, { passive: true })
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      container.removeEventListener('mouseup', handleMouseUp)
      container.removeEventListener('keyup', handleMouseUp)
      container.removeEventListener('scroll', handleScroll)
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [containerRef, disabled])

  if (!popover) return null

  async function handleCopy() {
    if (!popover) return
    try {
      await navigator.clipboard.writeText(popover.text)
      setCopied(true)
      window.setTimeout(() => {
        setCopied(false)
        setPopover(null)
      }, 650)
    } catch {
      setPopover(null)
    }
  }

  return (
    <div
      role="toolbar"
      aria-label="选中文本快捷操作"
      className={`selection-popover ${popover.placement === 'below' ? 'is-below' : ''}`}
      style={{ left: `${popover.left}px`, top: `${popover.top}px` }}
      onMouseDown={(e) => e.preventDefault()}
    >
      <button
        type="button"
        className="selection-popover-btn is-primary"
        onClick={() => {
          const selected = popover.text
          setPopover(null)
          window.getSelection()?.removeAllRanges()
          onAsk(selected)
        }}
      >
        <MessageSquare size={12} />
        追问 AI
      </button>
      <button
        type="button"
        className="selection-popover-btn"
        onClick={() => {
          const selected = popover.text
          setPopover(null)
          window.getSelection()?.removeAllRanges()
          onExplain(selected)
        }}
      >
        <Lightbulb size={12} />
        解释这段
      </button>
      <button
        type="button"
        className="selection-popover-btn"
        onClick={() => void handleCopy()}
      >
        {copied ? <Check size={12} className="text-moss" /> : <Copy size={12} />}
        {copied ? '已复制' : '复制'}
      </button>
    </div>
  )
}
