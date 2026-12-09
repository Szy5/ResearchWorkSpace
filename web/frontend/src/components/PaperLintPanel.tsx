import { useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Info,
  XCircle
} from 'lucide-react'
import { LintFinding, PaperLintReport } from '../api/client'

type Props = {
  report: PaperLintReport | null | undefined
  onAction?: (finding: LintFinding) => void
}

function actionLabel(target: LintFinding['action_target']): string {
  switch (target) {
    case 'summary':
      return '编辑摘要'
    case 'meta':
      return '编辑元信息'
    case 'prior_works':
      return '查看前作'
    case 'source':
      return '对照原文'
    default:
      return ''
  }
}

export default function PaperLintPanel({ report, onAction }: Props) {
  const [showPassed, setShowPassed] = useState(false)
  if (!report) return null

  const badgeClass =
    report.status === 'pass'
      ? 'border-moss/30 bg-moss-soft text-moss'
      : report.status === 'warn'
        ? 'border-copper/30 bg-copper-soft text-copper'
        : 'border-error-line bg-error-soft text-error'
  const statusText =
    report.status === 'pass'
      ? '体检通过'
      : report.status === 'warn'
        ? '需人工复核'
        : '存在错误'

  return (
    <section
      className="mb-5 rounded-xl border border-line bg-fog/50 p-3.5"
      aria-label="自动质检红旗摘要"
    >
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="panel-title">自动质检 · LINT</p>
          <p className="mt-1 text-xs text-body">
            零模型成本确定性检查，帮你优先定位可疑项。
          </p>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-medium ${badgeClass}`}
        >
          {statusText} · {report.score}
        </span>
      </div>

      {report.findings.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {report.findings.map((finding, idx) => {
            const Icon =
              finding.severity === 'error'
                ? XCircle
                : finding.severity === 'warn'
                  ? AlertTriangle
                  : Info
            const tone =
              finding.severity === 'error'
                ? 'text-error'
                : finding.severity === 'warn'
                  ? 'text-copper'
                  : 'text-muted'
            const label = actionLabel(finding.action_target)
            return (
              <li
                key={`${finding.code}-${idx}`}
                className="rounded-lg border border-line bg-canvas p-2.5 text-xs"
              >
                <div className="flex items-start gap-2">
                  <Icon size={14} className={`mt-0.5 flex-none ${tone}`} />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-ink">{finding.title}</p>
                    <p className="mt-1 leading-5 text-body">{finding.detail}</p>
                    {label && onAction && (
                      <button
                        type="button"
                        className="mt-1.5 text-[11px] font-medium text-moss hover:underline"
                        onClick={() => onAction(finding)}
                      >
                        {label} →
                      </button>
                    )}
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-moss">
          <CheckCircle2 size={14} />
          未发现异常或红旗项，可直接复核确认。
        </p>
      )}

      {report.passed_checks.length > 0 && (
        <div className="mt-3 border-t border-line/70 pt-2">
          <button
            type="button"
            className="flex items-center gap-1 text-[11px] text-muted hover:text-ink"
            onClick={() => setShowPassed((prev) => !prev)}
            aria-expanded={showPassed}
          >
            {showPassed ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
            已通过检查项（{report.passed_checks.length}）
          </button>
          {showPassed && (
            <ul className="mt-2 space-y-1 pl-4 text-[11px] text-body">
              {report.passed_checks.map((check) => (
                <li key={check} className="list-disc">
                  {check}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
