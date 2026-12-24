import { ReactNode } from 'react'
import {
  AlertCircle,
  ArrowUpRight,
  Bookmark,
  Check,
  ExternalLink,
  Loader2,
  Plus,
  Sparkles,
  ThumbsDown,
  ThumbsUp
} from 'lucide-react'
import { RankedCandidate, SearchCandidate } from '../api/client'
import { normalizeQuotes } from '../utils/textFormat'

export type CandidateStatus =
  | 'idle'
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

const PAPER_TYPE_LABELS: Record<string, string> = {
  method: 'Method',
  benchmark: 'Benchmark',
  system: 'System',
  theory: 'Theory',
  survey: 'Survey'
}

function compactReason(
  rawReason: string,
  { hasMustReadBadge, hasUpvotes }: { hasMustReadBadge: boolean; hasUpvotes: boolean }
): string {
  const normalized = normalizeQuotes(rawReason).trim()
  if (!normalized) return ''
  const parts = normalized
    .split(/\s*·\s*/)
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((part) => {
      if (hasMustReadBadge && part === '今日必读') return false
      if (hasUpvotes && /^HF(?:\s+今日热门|\s+\d+\s*赞)$/i.test(part)) return false
      if (hasUpvotes && /^\d+\s*赞$/.test(part)) return false
      return true
    })
  return parts.join(' · ')
}

type Props = {
  candidate: SearchCandidate | RankedCandidate
  selected?: boolean
  liked?: boolean
  saved?: boolean
  onToggleSelect?: () => void
  onToggleLike?: () => void
  onToggleSave?: () => void
  onPreview?: () => void
  onOpenPaper?: () => void
  onDismiss?: () => void
  status?: CandidateStatus
  statusError?: string | null
  statusProgress?: string | null
  footer?: ReactNode
}

export default function CandidateCard({
  candidate,
  selected,
  liked,
  saved,
  onToggleSelect,
  onToggleLike,
  onToggleSave,
  onPreview,
  onOpenPaper,
  onDismiss,
  status = 'idle',
  statusError,
  statusProgress,
  footer
}: Props) {
  const rawReason = 'reason' in candidate ? candidate.reason || '' : ''
  const paperType =
    'paper_type' in candidate && candidate.paper_type
      ? PAPER_TYPE_LABELS[candidate.paper_type.toLowerCase()] ||
        candidate.paper_type
      : ''
  const isMustRead =
    'jev_must_read' in candidate &&
    typeof candidate.jev_must_read === 'number' &&
    candidate.jev_must_read >= 0.65
  const upvotes =
    typeof candidate.upvotes === 'number' && candidate.upvotes > 0
      ? candidate.upvotes
      : 0
  const busy = status === 'pending' || status === 'running'
  const reasonLine = compactReason(rawReason, {
    hasMustReadBadge: isMustRead,
    hasUpvotes: upvotes > 0
  })

  const metaItems: string[] = []
  const authorsText =
    candidate.authors.slice(0, 4).join(', ') +
    (candidate.authors.length > 4 ? ' et al.' : '')
  if (authorsText) metaItems.push(authorsText)
  if (candidate.venue && candidate.venue !== 'HF Daily') {
    metaItems.push(candidate.venue)
  }
  if (paperType) metaItems.push(paperType)
  if (candidate.year) metaItems.push(String(candidate.year))

  return (
    <article
      className={`candidate-card ${selected ? 'candidate-card-selected' : ''} ${status === 'failed' ? 'candidate-card-failed' : ''}`}
    >
      {/* Layer 1: Clean Title + Status/Open Pill */}
      <div className="flex items-start justify-between gap-3">
        <h3 className="min-w-0 flex-1">
          <button
            type="button"
            className="candidate-title"
            onClick={onOpenPaper || onPreview}
          >
            {candidate.title}
          </button>
        </h3>
        {onOpenPaper ? (
          <button
            type="button"
            className="candidate-open-pill flex-none"
            onClick={onOpenPaper}
          >
            打开论文
            <ArrowUpRight size={12} />
          </button>
        ) : (
          <CandidateStatusBadge status={status} error={statusError} />
        )}
      </div>

      {/* Layer 2: Compact Metadata Line */}
      <div className="candidate-meta-row">
        {isMustRead && <span className="candidate-must-read">必读</span>}
        <span className="truncate">{metaItems.join(' · ') || '作者信息待补充'}</span>
        <span className="text-line-strong">·</span>
        <a
          className="flex-none font-mono text-[11px] text-muted transition-colors hover:text-moss"
          href={`https://arxiv.org/abs/${candidate.arxiv_id}`}
          target="_blank"
          rel="noreferrer"
          title="在 arXiv 打开原文"
        >
          {candidate.arxiv_id}
        </a>
        {candidate.source === 'hf_daily' && (
          <>
            <span className="text-line-strong">·</span>
            <a
              className="inline-flex flex-none items-center gap-0.5 text-[11px] text-muted transition-colors hover:text-moss"
              href={`https://huggingface.co/papers/${candidate.arxiv_id}`}
              target="_blank"
              rel="noreferrer"
              title="查看 Hugging Face 讨论"
            >
              HF <ExternalLink size={10} />
            </a>
          </>
        )}
      </div>

      {/* Layer 3: Chinese 1-Line Highlight / Abstract */}
      {candidate.display_summary ? (
        <p className="candidate-highlight">
          {normalizeQuotes(candidate.display_summary)}
        </p>
      ) : (
        <p className="mt-2.5 line-clamp-2 text-[13.5px] leading-6 text-body">
          {normalizeQuotes(
            candidate.abstract || '暂无摘要，点击标题预览或查看原文。'
          )}
        </p>
      )}

      {busy && statusProgress && (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-moss">
          <Loader2 size={12} className="animate-spin" />
          {statusProgress}
        </p>
      )}

      {/* Layer 4: Minimal Signal & Action Footer */}
      <div className="candidate-footer">
        <div
          className="flex min-w-0 flex-1 items-center gap-2 text-[11.5px] text-muted"
          title={rawReason ? normalizeQuotes(rawReason) : undefined}
        >
          {upvotes > 0 && (
            <span
              className="inline-flex flex-none items-center gap-0.5 font-medium text-ink-soft"
              title="Hugging Face Daily Papers 社区赞数"
            >
              ▲ {upvotes}
            </span>
          )}
          {reasonLine && (
            <span className="inline-flex min-w-0 items-center gap-1 truncate">
              <Sparkles size={11} className="flex-none text-moss/80" />
              <span className="truncate">{reasonLine}</span>
            </span>
          )}
        </div>

        <div className="flex flex-none items-center gap-1">
          {onToggleLike && !busy && (
            <button
              type="button"
              className={`triage-icon-btn ${liked ? 'is-liked' : ''}`}
              aria-pressed={Boolean(liked)}
              aria-label={`相关 ${candidate.title}`}
              title={liked ? '取消相关标记' : '标为相关（越点越懂你）'}
              onClick={onToggleLike}
            >
              <ThumbsUp size={13} />
            </button>
          )}
          {onToggleSave && !busy && (
            <button
              type="button"
              className={`triage-icon-btn ${saved ? 'is-saved' : ''}`}
              aria-pressed={Boolean(saved)}
              aria-label={`稍后读 ${candidate.title}`}
              title={saved ? '移出稍后读' : '加入稍后读'}
              onClick={onToggleSave}
            >
              <Bookmark size={13} className={saved ? 'fill-current' : ''} />
            </button>
          )}
          {onDismiss && !onOpenPaper && !busy && (
            <button
              type="button"
              className="triage-icon-btn"
              onClick={onDismiss}
              aria-label={`不感兴趣 ${candidate.title}`}
              title="不感兴趣（后续压低同类方向）"
            >
              <ThumbsDown size={13} />
            </button>
          )}
          {onToggleSelect && !onOpenPaper && (
            <button
              type="button"
              role="checkbox"
              aria-checked={Boolean(selected)}
              aria-label={`${selected ? '取消选择' : '选择'} ${candidate.title}`}
              disabled={busy || status === 'succeeded'}
              onClick={onToggleSelect}
              className={`candidate-stage-pill ${selected ? 'is-selected' : ''}`}
              title={selected ? '移出待生成列表' : '加入待生成摘要队列'}
            >
              {selected ? <Check size={12} /> : <Plus size={12} />}
              <span>{selected ? '已选' : '选入队列'}</span>
            </button>
          )}
        </div>
      </div>
      {footer}
    </article>
  )
}

export function CandidateStatusBadge({
  status,
  error
}: {
  status: CandidateStatus
  error?: string | null
}) {
  if (status === 'idle') return null
  return (
    <span
      className={`inline-flex flex-none items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium ${status === 'failed' ? 'bg-error-soft text-error' : 'bg-moss-soft text-moss'}`}
      title={error || undefined}
    >
      {status === 'pending' || status === 'running' ? (
        <Loader2 size={11} className="animate-spin" />
      ) : status === 'succeeded' ? (
        <Check size={11} />
      ) : (
        <AlertCircle size={11} />
      )}
      {
        {
          pending: '排队中',
          running: '生成中',
          succeeded: '已完成',
          failed: '失败',
          cancelled: '已停止'
        }[status]
      }
    </span>
  )
}
