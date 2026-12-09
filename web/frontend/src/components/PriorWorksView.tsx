import {
  ArrowUpRight,
  Check,
  ExternalLink,
  GitBranch,
  Loader2,
  Plus,
  Trash2
} from 'lucide-react'
import { PaperLineage, PriorWorksPayload, UpstreamPriorWork } from '../api/client'
import { normalizeQuotes } from '../utils/textFormat'

const VALID_ARXIV_RE = /^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?\/\d{7})(?:v\d+)?$/i

function cleanClientArxivId(raw?: string | null): string | null {
  if (!raw) return null
  const stripped = raw
    .trim()
    .replace(/^https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf)\//i, '')
    .replace(/^arxiv(?::|-|\s)+/i, '')
    .replace(/\.pdf(?:[?#].*)?$/i, '')
    .replace(/v\d+$/i, '')
  return VALID_ARXIV_RE.test(stripped) ? stripped : null
}

function matchUpstream(
  work: PriorWorksPayload['prior_works'][number],
  index: number,
  upstream?: UpstreamPriorWork[]
): UpstreamPriorWork | undefined {
  if (!upstream?.length) return undefined
  if (upstream[index] && upstream[index].title === work.title) {
    return upstream[index]
  }
  const lowered = work.title.trim().toLowerCase()
  return upstream.find((item) => item.title.trim().toLowerCase() === lowered)
}

type Props = {
  value: PriorWorksPayload | null
  editing?: boolean
  onChange?: (value: PriorWorksPayload) => void
  lineage?: PaperLineage | null
  onOpenPaper?: (slug: string) => void
  onQuickIngest?: (arxivId: string) => void
  ingestingIds?: Set<string>
  submittedIds?: Set<string>
}

export default function PriorWorksView({
  value,
  editing,
  onChange,
  lineage,
  onOpenPaper,
  onQuickIngest,
  ingestingIds,
  submittedIds
}: Props) {
  const doc = value || { prior_works: [], synthesis_narrative: '' }
  function change(
    index: number,
    patch: Partial<PriorWorksPayload['prior_works'][number]>
  ) {
    onChange?.({
      ...doc,
      prior_works: doc.prior_works.map((work, i) =>
        i === index ? { ...work, ...patch } : work
      )
    })
  }
  return (
    <div className="prior-list">
      {editing ? (
        <label className="field">
          <span className="field-label">前作综合分析</span>
          <textarea
            className="field-textarea min-h-28"
            aria-label="前作综合分析"
            value={doc.synthesis_narrative}
            onChange={(e) =>
              onChange?.({ ...doc, synthesis_narrative: e.target.value })
            }
          />
        </label>
      ) : (
        doc.synthesis_narrative && (
          <p className="prior-synthesis">
            {normalizeQuotes(doc.synthesis_narrative)}
          </p>
        )
      )}
      {!doc.prior_works.length && (
        <p className="py-4 text-sm text-body">暂无前作分析。</p>
      )}
      {doc.prior_works.map((work, index) => {
        const enriched = editing
          ? undefined
          : matchUpstream(work, index, lineage?.upstream)
        const arxivId = enriched?.arxiv_id || cleanClientArxivId(work.arxiv_id)
        const inLibrary = Boolean(enriched?.in_library && enriched.library_slug)
        const isIngesting = Boolean(arxivId && ingestingIds?.has(arxivId))
        const isSubmitted = Boolean(arxivId && submittedIds?.has(arxivId))
        const alsoCited = enriched?.also_cited_by || []

        return (
          <article className="prior-card" key={index}>
            {editing ? (
              <>
                <div className="flex items-start gap-2">
                  <label className="field flex-1">
                    <span className="field-label">论文标题</span>
                    <input
                      className="field-input"
                      aria-label={`前作 ${index + 1} 标题`}
                      value={work.title}
                      onChange={(e) => change(index, { title: e.target.value })}
                    />
                  </label>
                  <button
                    className="icon-button mt-6"
                    aria-label={`移除前作 ${index + 1}`}
                    onClick={() =>
                      onChange?.({
                        ...doc,
                        prior_works: doc.prior_works.filter(
                          (_, i) => i !== index
                        )
                      })
                    }
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
                <label className="field mt-3">
                  <span className="field-label">作者</span>
                  <input
                    className="field-input"
                    value={work.authors}
                    onChange={(e) => change(index, { authors: e.target.value })}
                  />
                </label>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <label className="field">
                    <span className="field-label">年份</span>
                    <input
                      className="field-input"
                      type="number"
                      value={work.year || ''}
                      onChange={(e) =>
                        change(index, {
                          year: e.target.value ? Number(e.target.value) : null
                        })
                      }
                    />
                  </label>
                  <label className="field">
                    <span className="field-label">arXiv ID</span>
                    <input
                      className="field-input"
                      value={work.arxiv_id}
                      onChange={(e) =>
                        change(index, { arxiv_id: e.target.value })
                      }
                    />
                  </label>
                </div>
                <label className="field mt-3">
                  <span className="field-label">前作角色</span>
                  <select
                    className="field-select"
                    value={work.role}
                    onChange={(e) => change(index, { role: e.target.value })}
                  >
                    {[
                      'Baseline',
                      'Inspiration',
                      'Gap Identification',
                      'Foundation',
                      'Extension',
                      'Related Problem'
                    ].map((role) => (
                      <option key={role}>{role}</option>
                    ))}
                  </select>
                </label>
                <label className="field mt-3">
                  <span className="field-label">与当前论文的关系</span>
                  <textarea
                    className="field-textarea"
                    value={work.relationship_sentence}
                    onChange={(e) =>
                      change(index, { relationship_sentence: e.target.value })
                    }
                  />
                </label>
              </>
            ) : (
              <>
                <div className="flex items-start gap-2.5">
                  <h3 className="flex-1">{work.title}</h3>
                  <span className="role-badge">{work.role}</span>
                </div>
                <p className="prior-meta">
                  {work.authors}
                  {work.year ? ` · ${work.year}` : ''}
                  {arxivId ? ` · ${arxivId}` : ''}
                </p>
                <p className="prior-relationship">
                  {normalizeQuotes(work.relationship_sentence)}
                </p>

                {/* Live Lineage Actions */}
                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  {inLibrary && enriched?.library_slug && onOpenPaper ? (
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 rounded-full border border-moss/30 bg-moss-soft px-2.5 py-1 text-[11px] font-medium text-moss transition hover:bg-moss hover:text-white"
                      onClick={() => onOpenPaper(enriched.library_slug!)}
                    >
                      已收录 · 打开
                      <ArrowUpRight size={11} />
                    </button>
                  ) : arxivId && onQuickIngest ? (
                    <button
                      type="button"
                      disabled={isIngesting || isSubmitted}
                      className="inline-flex items-center gap-1 rounded-full border border-line bg-fog px-2.5 py-1 text-[11px] font-medium text-ink-soft transition hover:border-moss/40 hover:bg-moss-soft hover:text-moss disabled:opacity-70"
                      onClick={() => onQuickIngest(arxivId)}
                    >
                      {isIngesting ? (
                        <>
                          <Loader2 size={11} className="animate-spin" />
                          提交中…
                        </>
                      ) : isSubmitted ? (
                        <>
                          <Check size={11} className="text-moss" />
                          已加入生成
                        </>
                      ) : (
                        <>
                          <Plus size={11} />
                          一键补课生成摘要
                        </>
                      )}
                    </button>
                  ) : null}

                  {arxivId && (
                    <a
                      className="inline-flex items-center gap-1 text-[11px] text-muted transition-colors hover:text-moss"
                      href={`https://arxiv.org/abs/${arxivId}`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      arXiv <ExternalLink size={11} />
                    </a>
                  )}
                </div>

                {/* Cross-library Co-citations */}
                {alsoCited.length > 0 && (
                  <div className="mt-2.5 border-t border-line/70 pt-2 text-[11px] text-muted">
                    <span className="inline-flex items-center gap-1 font-medium text-ink-soft">
                      <GitBranch size={11} className="text-moss" />
                      库内还有 {alsoCited.length} 篇依赖它：
                    </span>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {alsoCited.slice(0, 4).map((ref) => (
                        <button
                          key={ref.slug}
                          type="button"
                          className="max-w-full truncate rounded-md border border-line bg-fog px-2 py-0.5 text-left text-[11px] text-body transition-colors hover:border-moss/40 hover:text-moss"
                          title={`${ref.title}（${ref.role}）`}
                          onClick={() => onOpenPaper?.(ref.slug)}
                        >
                          {ref.title.length > 34
                            ? `${ref.title.slice(0, 34)}…`
                            : ref.title}
                        </button>
                      ))}
                      {alsoCited.length > 4 && (
                        <span className="px-1 py-0.5 text-[10.5px] text-muted">
                          +{alsoCited.length - 4} 篇
                        </span>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
          </article>
        )
      })}
      {editing && (
        <button
          className="action-button w-full justify-center"
          onClick={() =>
            onChange?.({
              ...doc,
              prior_works: [
                ...doc.prior_works,
                {
                  title: '',
                  authors: '',
                  year: null,
                  arxiv_id: '',
                  role: 'Baseline',
                  relationship_sentence: ''
                }
              ]
            })
          }
        >
          <Plus size={14} />
          添加前作
        </button>
      )}
    </div>
  )
}
