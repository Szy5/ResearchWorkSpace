import { RefObject, useEffect, useState } from 'react'

export type ReadingHeading = {
  id: string
  title: string
  level: number
}

type Props = {
  headings: ReadingHeading[]
  containerRef: RefObject<HTMLDivElement | null>
  mode?: 'sticky' | 'popover'
  onSelect?: () => void
}

export default function ReadingOutline({
  headings,
  containerRef,
  mode = 'sticky',
  onSelect
}: Props) {
  const [activeId, setActiveId] = useState<string>(headings[0]?.id || '')

  useEffect(() => {
    setActiveId(headings[0]?.id || '')
  }, [headings])

  useEffect(() => {
    const container = containerRef.current
    if (!container || !headings.length) return

    let frame = 0
    const updateActive = () => {
      frame = 0
      const topOffset = container.getBoundingClientRect().top + 80
      let current = headings[0]?.id || ''
      for (const h of headings) {
        const el = container.querySelector(`#${CSS.escape(h.id)}`)
        if (!el) continue
        if (el.getBoundingClientRect().top <= topOffset) {
          current = h.id
        } else {
          break
        }
      }
      setActiveId(current)
    }

    const onScroll = () => {
      if (!frame) frame = window.requestAnimationFrame(updateActive)
    }

    container.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      container.removeEventListener('scroll', onScroll)
      if (frame) window.cancelAnimationFrame(frame)
    }
  }, [containerRef, headings])

  function jumpTo(id: string) {
    const el = containerRef.current?.querySelector(`#${CSS.escape(id)}`)
    if (el) {
      el.scrollIntoView({
        block: 'start',
        behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
          ? 'auto'
          : 'smooth'
      })
      setActiveId(id)
    }
    onSelect?.()
  }

  if (!headings.length) {
    return mode === 'popover' ? (
      <p className="px-3 py-4 text-xs text-muted">这篇笔记暂无章节目录。</p>
    ) : null
  }

  return (
    <nav
      aria-label="文章目录"
      className={mode === 'sticky' ? 'reading-outline-sticky' : 'reading-outline-popover'}
    >
      <p className="outline-heading">目录</p>
      <ul className="outline-list">
        {headings.map((heading) => {
          const isActive = heading.id === activeId
          return (
            <li key={heading.id}>
              <button
                type="button"
                className={`outline-item level-${heading.level} ${isActive ? 'is-active' : ''}`}
                aria-current={isActive ? 'location' : undefined}
                onClick={() => jumpTo(heading.id)}
              >
                <span className="truncate">{heading.title}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
