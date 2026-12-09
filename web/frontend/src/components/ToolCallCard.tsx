import { useState } from 'react'
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  FileText,
  FolderOpen,
  Loader2,
  Search
} from 'lucide-react'
import { ReducedToolCall } from '../utils/jobEventReducer'

type Props = {
  call: ReducedToolCall
  onOpenSource?: (path: string, startLine: number, endLine?: number) => void
}

function summarizeArgs(call: ReducedToolCall): string {
  const args = call.arguments || {}
  if (call.name === 'read_lines') {
    const path = String(args.path || '')
    const start = args.start_line ? `L${args.start_line}` : ''
    const end = args.end_line ? `-L${args.end_line}` : ''
    return `${path}${start ? `:${start}${end}` : ''}`
  }
  if (call.name === 'grep_files') {
    const pattern = String(args.pattern || '')
    const path = args.path ? ` @ ${String(args.path)}` : ''
    return `"${pattern}"${path}`
  }
  if (call.name === 'list_files') {
    return `scope=${String(args.scope || 'raw')}`
  }
  return JSON.stringify(args)
}

function toolLabel(name: string): string {
  switch (name) {
    case 'read_lines':
      return '读取原文'
    case 'grep_files':
      return '检索源码'
    case 'list_files':
      return '列出文件'
    default:
      return name
  }
}

export default function ToolCallCard({ call, onOpenSource }: Props) {
  const [expanded, setExpanded] = useState(false)
  const summary = summarizeArgs(call)
  const Icon =
    call.name === 'grep_files'
      ? Search
      : call.name === 'list_files'
        ? FolderOpen
        : FileText
  const canOpenFile =
    Boolean(onOpenSource) &&
    call.name === 'read_lines' &&
    typeof call.arguments?.path === 'string'

  return (
    <div className="rounded-lg border border-line bg-fog/70 px-3 py-2 text-xs">
      <div className="flex items-center gap-2">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-ink hover:text-moss"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
        >
          {expanded ? (
            <ChevronDown size={12} className="flex-none text-muted" />
          ) : (
            <ChevronRight size={12} className="flex-none text-muted" />
          )}
          <Icon size={12} className="flex-none text-moss" />
          <span className="flex-none font-medium">{toolLabel(call.name)}</span>
          <span className="min-w-0 truncate font-mono text-[11px] text-body">
            {summary}
          </span>
        </button>
        {canOpenFile && (
          <button
            type="button"
            className="flex-none text-[11px] text-moss hover:underline"
            onClick={() =>
              onOpenSource?.(
                String(call.arguments.path),
                Number(call.arguments.start_line || 1),
                call.arguments.end_line
                  ? Number(call.arguments.end_line)
                  : undefined
              )
            }
          >
            打开片段
          </button>
        )}
        <span className="flex-none">
          {call.status === 'running' ? (
            <Loader2 size={12} className="animate-spin text-moss" />
          ) : call.status === 'error' ? (
            <AlertCircle size={12} className="text-error" />
          ) : (
            <Check size={12} className="text-moss" />
          )}
        </span>
      </div>
      {expanded && (
        <div className="mt-2 border-t border-line/70 pt-2">
          {call.outputChars !== undefined && (
            <p className="mb-1 text-[11px] text-muted">
              返回 {call.outputChars} 字符
            </p>
          )}
          {call.preview ? (
            <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded bg-canvas p-2 font-mono text-[11px] leading-5 text-body">
              {call.preview}
            </pre>
          ) : (
            <p className="text-[11px] text-muted">执行中…</p>
          )}
        </div>
      )}
    </div>
  )
}
