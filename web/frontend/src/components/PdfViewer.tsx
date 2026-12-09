import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  FileText,
  Loader2,
  Maximize,
  ZoomIn,
  ZoomOut
} from 'lucide-react'
import SelectionPopover from './SelectionPopover'

type Props = {
  slug: string
  title: string
  hasPdf: boolean
  arxivId?: string
  targetPage?: number | null
  onAskSelection?: (text: string) => void
  onExplainSelection?: (text: string) => void
}

type PdfDocHandle = {
  numPages: number
  getPage: (pageNumber: number) => Promise<PdfPageHandle>
  destroy?: () => Promise<void>
}

type PdfViewport = {
  width: number
  height: number
}

type PdfPageHandle = {
  getViewport: (opts: { scale: number }) => PdfViewport
  render: (opts: {
    canvasContext: CanvasRenderingContext2D
    viewport: PdfViewport
  }) => { promise: Promise<void>; cancel?: () => void }
  getTextContent: () => Promise<{
    items: Array<{ str?: string; transform?: number[]; height?: number }>
  }>
}

function PdfPageCanvas({
  doc,
  pageNumber,
  scale
}: {
  doc: PdfDocHandle
  pageNumber: number
  scale: number
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textLayerRef = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<{ w: number; h: number } | null>(null)

  useEffect(() => {
    let cancelled = false
    let renderTask: { promise: Promise<void>; cancel?: () => void } | null = null

    async function draw() {
      try {
        const page = await doc.getPage(pageNumber)
        if (cancelled) return
        const dpr = Math.min(window.devicePixelRatio || 1, 2)
        const viewport = page.getViewport({ scale })
        setSize({ w: viewport.width, h: viewport.height })

        const canvas = canvasRef.current
        if (!canvas) return
        const ctx = canvas.getContext('2d')
        if (!ctx) return

        canvas.width = Math.floor(viewport.width * dpr)
        canvas.height = Math.floor(viewport.height * dpr)
        canvas.style.width = `${viewport.width}px`
        canvas.style.height = `${viewport.height}px`
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

        renderTask = page.render({ canvasContext: ctx, viewport })
        await renderTask.promise
        if (cancelled) return

        const textHost = textLayerRef.current
        if (textHost) {
          textHost.innerHTML = ''
          const textContent = await page.getTextContent()
          if (cancelled) return
          const baseViewport = page.getViewport({ scale: 1 })
          const frag = document.createDocumentFragment()
          for (const item of textContent.items) {
            if (!item.str) continue
            const span = document.createElement('span')
            span.textContent = item.str
            const tx = item.transform
            if (tx && tx.length >= 6) {
              const fontSize = Math.hypot(tx[2], tx[3]) || item.height || 10
              const left = tx[4] * scale
              const top = (baseViewport.height - tx[5] - fontSize * 0.85) * scale
              span.style.left = `${left}px`
              span.style.top = `${top}px`
              span.style.fontSize = `${fontSize * scale}px`
            }
            frag.appendChild(span)
          }
          textHost.appendChild(frag)
        }
      } catch {
        // Render cancelled or page unavailable; ignore cleanly.
      }
    }

    void draw()
    return () => {
      cancelled = true
      renderTask?.cancel?.()
    }
  }, [doc, pageNumber, scale])

  return (
    <div
      className="pdf-page-sheet"
      data-page-number={pageNumber}
      style={size ? { width: `${size.w}px`, height: `${size.h}px` } : undefined}
    >
      <canvas ref={canvasRef} className="block" />
      <div ref={textLayerRef} className="pdf-text-layer" />
    </div>
  )
}

export default function PdfViewer({
  slug,
  title,
  hasPdf,
  arxivId,
  targetPage,
  onAskSelection,
  onExplainSelection
}: Props) {
  const pdfUrl = `/api/papers/${encodeURIComponent(slug)}/pdf`
  const [pdfDoc, setPdfDoc] = useState<PdfDocHandle | null>(null)
  const [numPages, setNumPages] = useState(0)
  const [currentPage, setCurrentPage] = useState(1)
  const [pageInput, setPageInput] = useState('1')
  const [scale, setScale] = useState(1.15)
  const [loading, setLoading] = useState(true)
  const [useIframeFallback, setUseIframeFallback] = useState(false)

  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!hasPdf) {
      setLoading(false)
      return
    }
    let cancelled = false
    let loadedDoc: PdfDocHandle | null = null
    setLoading(true)
    setUseIframeFallback(false)
    setPdfDoc(null)
    setNumPages(0)
    setCurrentPage(1)
    setPageInput('1')

    async function load() {
      try {
        // Detect jsdom / headless without Canvas 2D support and fall back cleanly.
        const testCanvas = document.createElement('canvas')
        if (!testCanvas.getContext || !testCanvas.getContext('2d')) {
          if (!cancelled) {
            setUseIframeFallback(true)
            setLoading(false)
          }
          return
        }
        const pdfjs = await import('pdfjs-dist')
        const workerMod = await import('pdfjs-dist/build/pdf.worker.min.mjs?url')
        pdfjs.GlobalWorkerOptions.workerSrc = workerMod.default

        const loadingTask = pdfjs.getDocument({ url: pdfUrl })
        const doc = (await loadingTask.promise) as unknown as PdfDocHandle
        if (cancelled) {
          void doc.destroy?.()
          return
        }
        loadedDoc = doc
        setPdfDoc(doc)
        setNumPages(doc.numPages)
        setLoading(false)
      } catch {
        if (!cancelled) {
          setUseIframeFallback(true)
          setLoading(false)
        }
      }
    }

    void load()
    return () => {
      cancelled = true
      void loadedDoc?.destroy?.()
    }
  }, [hasPdf, pdfUrl])

  const jumpToPage = useCallback(
    (page: number) => {
      if (!numPages) return
      const clamped = Math.max(1, Math.min(numPages, Math.round(page)))
      setCurrentPage(clamped)
      setPageInput(String(clamped))
      const sheet = scrollRef.current?.querySelector(
        `[data-page-number="${clamped}"]`
      )
      sheet?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    },
    [numPages]
  )

  useEffect(() => {
    if (targetPage && numPages > 0) {
      jumpToPage(targetPage)
    }
  }, [targetPage, numPages, jumpToPage])

  const fitWidth = useCallback(async () => {
    if (!pdfDoc || !scrollRef.current) return
    try {
      const firstPage = await pdfDoc.getPage(1)
      const base = firstPage.getViewport({ scale: 1 })
      const available = Math.max(320, scrollRef.current.clientWidth - 48)
      const next = Math.max(0.6, Math.min(2.4, available / base.width))
      setScale(Number(next.toFixed(2)))
    } catch {
      // ignore
    }
  }, [pdfDoc])

  if (!hasPdf) {
    return (
      <div className="pdf-pane" aria-label="原论文 PDF 视图">
        <div className="empty-state m-8 bg-canvas">
          <FileText size={24} className="mx-auto mb-3 text-muted" />
          <h3>本地未找到 paper.pdf</h3>
          <p className="mt-2 text-xs text-body">
            这篇论文暂未包含本地 PDF 文件，可切换回「摘要」或在右侧 AI 伴读中直接检索原文源码。
          </p>
          {arxivId && (
            <a
              className="action-button mt-4"
              href={`https://arxiv.org/pdf/${arxivId}`}
              target="_blank"
              rel="noreferrer"
            >
              打开 arXiv PDF <ExternalLink size={12} />
            </a>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="pdf-pane" aria-label="原论文 PDF 视图">
      <div className="pdf-pane-bar">
        <div className="flex items-center gap-1.5">
          {!useIframeFallback && numPages > 0 ? (
            <>
              <button
                type="button"
                className="pdf-tool-btn"
                aria-label="上一页"
                disabled={currentPage <= 1}
                onClick={() => jumpToPage(currentPage - 1)}
              >
                <ChevronLeft size={14} />
              </button>
              <form
                className="flex items-center gap-1 text-[11px]"
                onSubmit={(e) => {
                  e.preventDefault()
                  const parsed = Number(pageInput)
                  if (Number.isFinite(parsed)) jumpToPage(parsed)
                }}
              >
                <input
                  aria-label="页码"
                  className="pdf-page-input"
                  value={pageInput}
                  onChange={(e) => setPageInput(e.target.value)}
                />
                <span className="text-muted">/ {numPages}</span>
              </form>
              <button
                type="button"
                className="pdf-tool-btn"
                aria-label="下一页"
                disabled={currentPage >= numPages}
                onClick={() => jumpToPage(currentPage + 1)}
              >
                <ChevronRight size={14} />
              </button>
            </>
          ) : (
            <span className="truncate text-[11px] text-body">
              原论文 PDF · {slug}.pdf
            </span>
          )}
        </div>

        <div className="flex items-center gap-1">
          {!useIframeFallback && numPages > 0 && (
            <>
              <button
                type="button"
                className="pdf-tool-btn"
                aria-label="缩小"
                onClick={() =>
                  setScale((s) => Math.max(0.6, Number((s - 0.15).toFixed(2))))
                }
              >
                <ZoomOut size={13} />
              </button>
              <span className="min-w-[40px] text-center text-[11px] tabular-nums text-body">
                {Math.round(scale * 100)}%
              </span>
              <button
                type="button"
                className="pdf-tool-btn"
                aria-label="放大"
                onClick={() =>
                  setScale((s) => Math.min(2.4, Number((s + 0.15).toFixed(2))))
                }
              >
                <ZoomIn size={13} />
              </button>
              <button
                type="button"
                className="pdf-tool-btn"
                aria-label="适应宽度"
                title="适应宽度"
                onClick={() => void fitWidth()}
              >
                <Maximize size={12} />
              </button>
              <span className="mx-1 h-3.5 w-px bg-line" />
            </>
          )}
          <a
            className="pdf-tool-btn"
            href={pdfUrl}
            download={`${slug}.pdf`}
            aria-label="下载 PDF"
            title="下载 PDF"
          >
            <Download size={13} />
          </a>
          <a
            className="pdf-tool-btn"
            href={pdfUrl}
            target="_blank"
            rel="noreferrer"
            aria-label="独立标签页打开 PDF"
            title="独立标签页打开"
          >
            <ExternalLink size={13} />
          </a>
        </div>
      </div>

      {useIframeFallback ? (
        <iframe title={`${title} PDF`} src={pdfUrl} className="pdf-frame" />
      ) : (
        <div
          ref={scrollRef}
          className="pdf-canvas-scroll"
          onScroll={() => {
            const container = scrollRef.current
            if (!container || !numPages) return
            const top = container.getBoundingClientRect().top + 120
            const sheets = container.querySelectorAll<HTMLElement>('[data-page-number]')
            for (const sheet of sheets) {
              const rect = sheet.getBoundingClientRect()
              if (rect.bottom > top) {
                const n = Number(sheet.dataset.pageNumber || 1)
                setCurrentPage(n)
                setPageInput(String(n))
                break
              }
            }
          }}
        >
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-xs text-body">
              <Loader2 size={15} className="animate-spin text-moss" />
              正在加载 PDF 文档…
            </div>
          ) : pdfDoc ? (
            <div className="pdf-pages-column">
              {Array.from({ length: numPages }, (_, idx) => (
                <PdfPageCanvas
                  key={`${slug}-p-${idx + 1}`}
                  doc={pdfDoc}
                  pageNumber={idx + 1}
                  scale={scale}
                />
              ))}
            </div>
          ) : null}

          {onAskSelection && onExplainSelection && (
            <SelectionPopover
              containerRef={scrollRef}
              disabled={loading}
              onAsk={onAskSelection}
              onExplain={onExplainSelection}
            />
          )}
        </div>
      )}
    </div>
  )
}
