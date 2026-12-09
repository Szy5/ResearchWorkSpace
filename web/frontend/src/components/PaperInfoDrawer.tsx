import {
  ArrowUpRight,
  Check,
  GitBranch,
  Link2,
  ShieldCheck,
  Sparkles,
  X
} from 'lucide-react'
import {
  LintFinding,
  PaperDetail,
  PaperEgoGraph,
  PaperLineage,
  PaperMetaEdits,
  PriorWorksPayload
} from '../api/client'
import LineageMiniGraph from './LineageMiniGraph'
import PaperLintPanel from './PaperLintPanel'
import PriorWorksView from './PriorWorksView'

export type PaperInfoTab = 'analysis' | 'review'

type Props = {
  open: boolean
  tab: PaperInfoTab
  detail: PaperDetail
  lineage?: PaperLineage | null
  egoGraph?: PaperEgoGraph | null
  metaDraft: PaperMetaEdits
  priorDraft: PriorWorksPayload | null
  busy: boolean
  dirty: boolean
  metaEditing: boolean
  priorEditing: boolean
  onTabChange: (tab: PaperInfoTab) => void
  onClose: () => void
  onMetaChange: (patch: Partial<PaperMetaEdits>) => void
  onPriorChange: (prior: PriorWorksPayload) => void
  onToggleMetaEditing: () => void
  onTogglePriorEditing: () => void
  onSave: () => void
  onVerify: (prior: boolean) => void
  onLintAction: (finding: LintFinding) => void
  onOpenPaper?: (slug: string) => void
  onQuickIngest?: (arxivId: string) => void
  ingestingIds?: Set<string>
  submittedIds?: Set<string>
}

export default function PaperInfoDrawer({
  open,
  tab,
  detail,
  lineage,
  egoGraph,
  metaDraft,
  priorDraft,
  busy,
  dirty,
  metaEditing,
  priorEditing,
  onTabChange,
  onClose,
  onMetaChange,
  onPriorChange,
  onToggleMetaEditing,
  onTogglePriorEditing,
  onSave,
  onVerify,
  onLintAction,
  onOpenPaper,
  onQuickIngest,
  ingestingIds,
  submittedIds
}: Props) {
  if (!open) return null

  const lintCount = detail.lint?.findings.length ?? 0

  return (
    <aside className="info-drawer" aria-label="论文信息">
      <header className="info-drawer-header">
        <div
          className="inspector-tabs"
          role="tablist"
          aria-label="论文信息标签切换"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'analysis'}
            className={`inspector-tab ${tab === 'analysis' ? 'is-active' : ''}`}
            onClick={() => onTabChange('analysis')}
          >
            <Sparkles size={13} />
            前作与范式
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'review'}
            className={`inspector-tab ${tab === 'review' ? 'is-active' : ''}`}
            onClick={() => onTabChange('review')}
          >
            <ShieldCheck size={13} />
            核验与元信息
            {lintCount > 0 ? ` (${lintCount})` : ''}
          </button>
        </div>
        <button
          type="button"
          className="icon-button h-7 w-7 border-0"
          aria-label="关闭论文信息"
          onClick={onClose}
        >
          <X size={14} />
        </button>
      </header>

      <fieldset disabled={busy} className="inspector-content min-w-0">
        {tab === 'analysis' ? (
          <>
            <p className="eyebrow">创新范式</p>
            <h3 className="my-2.5 text-sm font-medium text-ink">
              {String(
                detail.sci_pattern?.primary_pattern_name ||
                  detail.sci_pattern?.primary_pattern ||
                  '尚未分类'
              )}
            </h3>
            <p className="mb-5 text-sm leading-7 text-body">
              {String(
                detail.sci_pattern?.reasoning || '生成分析后可在这里查看。'
              )}
            </p>
            {!priorEditing && (
              <LineageMiniGraph graph={egoGraph} onOpenPaper={onOpenPaper} />
            )}
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium text-ink">前作分析</h3>
              <button
                type="button"
                className="text-link text-xs"
                onClick={onTogglePriorEditing}
              >
                {priorEditing ? '查看预览' : '编辑前作'}
              </button>
            </div>
            <PriorWorksView
              value={priorDraft}
              editing={priorEditing}
              onChange={onPriorChange}
              lineage={lineage}
              onOpenPaper={onOpenPaper}
              onQuickIngest={onQuickIngest}
              ingestingIds={ingestingIds}
              submittedIds={submittedIds}
            />
            {priorEditing && (
              <button
                type="button"
                className="button-primary mt-4 h-9 w-full justify-center"
                disabled={!dirty || busy}
                onClick={onSave}
              >
                保存修改
              </button>
            )}

            {!priorEditing && lineage && lineage.related.length > 0 && (
              <section className="mt-6 border-t border-line pt-5">
                <div className="mb-2.5 flex items-center justify-between">
                  <h3 className="flex items-center gap-1.5 text-sm font-medium text-ink">
                    <Link2 size={14} className="text-moss" />
                    库内同源论文
                  </h3>
                  <span className="text-[11px] text-muted">
                    共享关键前作 · {lineage.related.length} 篇
                  </span>
                </div>
                <div className="space-y-2">
                  {lineage.related.map((item) => (
                    <button
                      key={item.slug}
                      type="button"
                      className="block w-full rounded-xl border border-line bg-canvas p-3 text-left transition hover:border-moss/40"
                      onClick={() => onOpenPaper?.(item.slug)}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-2 text-xs font-semibold leading-snug text-ink">
                          {item.title}
                        </span>
                        <ArrowUpRight
                          size={13}
                          className="mt-0.5 flex-none text-muted"
                        />
                      </div>
                      <p className="mt-1 text-[11px] text-muted">
                        共引 {item.shared_count} 篇前作
                        {item.year ? ` · ${item.year}` : ''}
                        {item.primary_pattern ? ` · ${item.primary_pattern}` : ''}
                      </p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {item.shared_prior_works.slice(0, 3).map((pw) => (
                          <span
                            key={pw.key}
                            className="max-w-full truncate rounded bg-fog px-1.5 py-0.5 text-[10.5px] text-body"
                          >
                            {pw.title.length > 28
                              ? `${pw.title.slice(0, 28)}…`
                              : pw.title}
                          </span>
                        ))}
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            )}

            {!priorEditing && lineage && lineage.downstream.length > 0 && (
              <section className="mt-6 border-t border-line pt-5">
                <div className="mb-2.5 flex items-center justify-between">
                  <h3 className="flex items-center gap-1.5 text-sm font-medium text-ink">
                    <GitBranch size={14} className="text-moss" />
                    库内后续引用
                  </h3>
                  <span className="text-[11px] text-muted">
                    {lineage.downstream.length} 篇基于本文
                  </span>
                </div>
                <div className="space-y-2">
                  {lineage.downstream.map((ref) => (
                    <button
                      key={`${ref.slug}-${ref.role}`}
                      type="button"
                      className="block w-full rounded-xl border border-line bg-canvas p-3 text-left transition hover:border-moss/40"
                      onClick={() => onOpenPaper?.(ref.slug)}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-2 text-xs font-semibold leading-snug text-ink">
                          {ref.title}
                        </span>
                        {ref.role && (
                          <span className="role-badge flex-none">
                            {ref.role}
                          </span>
                        )}
                      </div>
                      {ref.relationship_sentence && (
                        <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-5 text-body">
                          {ref.relationship_sentence}
                        </p>
                      )}
                    </button>
                  ))}
                </div>
              </section>
            )}
          </>
        ) : (
          <>
            <PaperLintPanel report={detail.lint} onAction={onLintAction} />
            <p className="mb-4 text-xs leading-6 text-body">
              核验表示你已检查内容与依据。保存修改后，再分别确认以下两项。
            </p>
            <section className="verification-card">
              <h3>元信息与论文摘要</h3>
              <p>{detail.meta.meta_reviewed ? '已核验通过' : '待核验'}</p>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="action-button text-xs"
                  onClick={onToggleMetaEditing}
                >
                  {metaEditing ? '收起元信息' : '编辑元信息'}
                </button>
                <button
                  type="button"
                  className="action-button text-xs"
                  disabled={busy || dirty || detail.meta.meta_reviewed}
                  onClick={() => onVerify(false)}
                >
                  <Check size={12} />
                  确认核验
                </button>
              </div>
            </section>

            {metaEditing && (
              <div className="my-4 space-y-3">
                <label className="field">
                  <span className="field-label">论文标题</span>
                  <input
                    className="field-input"
                    value={metaDraft.title}
                    onChange={(e) => onMetaChange({ title: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span className="field-label">作者（逗号分隔）</span>
                  <input
                    className="field-input"
                    value={metaDraft.authors.join(', ')}
                    onChange={(e) =>
                      onMetaChange({
                        authors: e.target.value
                          .split(',')
                          .map((s) => s.trim())
                      })
                    }
                  />
                </label>
                <label className="field">
                  <span className="field-label">年份</span>
                  <input
                    className="field-input"
                    type="number"
                    value={metaDraft.year || ''}
                    onChange={(e) =>
                      onMetaChange({
                        year: e.target.value ? Number(e.target.value) : null
                      })
                    }
                  />
                </label>
                <label className="field">
                  <span className="field-label">会议 / 期刊</span>
                  <input
                    className="field-input"
                    value={metaDraft.venue}
                    onChange={(e) => onMetaChange({ venue: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span className="field-label">arXiv ID</span>
                  <input
                    className="field-input"
                    value={metaDraft.arxiv_id}
                    onChange={(e) => onMetaChange({ arxiv_id: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span className="field-label">论文链接（URL）</span>
                  <input
                    className="field-input"
                    placeholder="https://arxiv.org/abs/..."
                    value={metaDraft.url}
                    onChange={(e) => onMetaChange({ url: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span className="field-label">代码仓库（Code）</span>
                  <input
                    className="field-input"
                    placeholder="https://github.com/..."
                    value={metaDraft.code_url}
                    onChange={(e) => onMetaChange({ code_url: e.target.value })}
                  />
                </label>
                <button
                  type="button"
                  className="button-primary h-9"
                  disabled={!dirty || busy}
                  onClick={onSave}
                >
                  保存元信息
                </button>
              </div>
            )}

            <section className="verification-card">
              <h3>前作分析</h3>
              <p>
                {detail.meta.prior_works_reviewed ? '已核验通过' : '待核验'}
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="action-button text-xs"
                  onClick={() => onTabChange('analysis')}
                >
                  查看前作
                </button>
                <button
                  type="button"
                  className="action-button text-xs"
                  disabled={
                    busy ||
                    dirty ||
                    detail.meta.prior_works_reviewed ||
                    !detail.prior_works
                  }
                  onClick={() => onVerify(true)}
                >
                  <Check size={12} />
                  确认核验
                </button>
              </div>
            </section>
            {dirty && (
              <p className="mt-4 text-xs text-copper">
                请先保存修改，再确认核验。
              </p>
            )}
          </>
        )}
      </fieldset>
    </aside>
  )
}
