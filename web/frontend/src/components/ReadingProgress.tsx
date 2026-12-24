import { RefObject, useEffect, useRef } from 'react'

export default function ReadingProgress({
  reader
}: {
  reader: RefObject<HTMLDivElement>
}) {
  const bar = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const container = reader.current
    const indicator = bar.current
    if (!container || !indicator) return
    const update = () => {
      const range = container.scrollHeight - container.clientHeight
      const fraction =
        range > 0 ? Math.min(1, Math.max(0, container.scrollTop / range)) : 0
      indicator.style.transform = `scaleX(${fraction})`
    }
    const observer = new ResizeObserver(update)
    observer.observe(container)
    const body = container.querySelector('.reading-document')
    if (body) observer.observe(body)
    update()
    container.addEventListener('scroll', update, { passive: true })
    return () => {
      observer.disconnect()
      container.removeEventListener('scroll', update)
    }
  }, [reader])
  return <div className="reading-progress" ref={bar} aria-hidden="true" />
}
