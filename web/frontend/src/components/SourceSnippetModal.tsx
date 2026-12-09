import { useEffect, useState } from 'react'
import { FileCode2, Loader2 } from 'lucide-react'
import { SourceSnippet, getPaperSourceSnippet } from '../api/client'
import Dialog from './Dialog'

type Props = {
  slug: string
  target: { path: string; lineStart: number; lineEnd?: number } | null
  onClose: () => void
}

export default function SourceSnippetModal({ slug, target, onClose }: Props) {
  const [snippet, setSnippet] = useState<SourceSnippet | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!target) {
      setSnippet(null)
      setError('')
      return
    }
    let cancelled = false
    setLoading(true)
    setError('')
    void getPaperSourceSnippet(slug, target.path, target.lineStart, target.lineEnd)
      .then((data) => {
        if (!cancelled) setSnippet(data)
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : '无法加载源码片段')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [slug, target])

  if (!target) return null

  return (
    <Dialog
      title={`原文溯源 · ${target.path}`}
      className="max-w-3xl"
      onClose={onClose}
    >
      <div className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-body">
          <span className="inline-flex items-center gap-1.5 font-mono">
            <FileCode2 size={14} className="text-moss" />
            {target.path}
            {target.lineStart
              ? `:L${target.lineStart}${target.lineEnd && target.lineEnd !== target.lineStart ? `-L${target.lineEnd}` : ''}`
              : ''}
          </span>
          {snippet && (
            <span className="text-muted">
              显示第 {snippet.line_start}–{snippet.line_end} 行 / 共{' '}
              {snippet.total_lines} 行
            </span>
          )}
        </div>
        {loading && (
          <div className="flex items-center gap-2 py-8 text-sm text-body">
            <Loader2 size={15} className="animate-spin text-moss" />
            正在加载论文原文片段…
          </div>
        )}
        {error && (
          <p role="alert" className="alert-error">
            {error}
          </p>
        )}
        {!loading && !error && snippet && (
          <div className="max-h-[65vh] overflow-auto rounded-lg border border-line bg-fog/50 font-mono text-xs leading-6">
            {snippet.lines.map((row) => {
              const highlighted =
                row.line >= snippet.highlight_start &&
                row.line <= snippet.highlight_end
              return (
                <div
                  key={row.line}
                  className={`flex gap-3 px-3 py-0.5 ${
                    highlighted
                      ? 'border-l-2 border-moss bg-moss-soft/60 text-ink'
                      : 'text-body'
                  }`}
                >
                  <span className="w-10 flex-none select-none text-right text-muted">
                    {row.line}
                  </span>
                  <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">
                    {row.text || ' '}
                  </span>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </Dialog>
  )
}
