"""Deterministic quality lint checks for Layer 1 paper artifacts (zero LLM calls).

Inspired by Anthropic's knowledge-wiki deterministic lint checks: surfaces broken
figures, ungrounded numeric claims, unaligned prior works, leftover LaTeX syntax,
and missing metadata as actionable red flags before human review.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from paper_wiki.assets.models import PaperAssetsBundle

FIGURE_LINK_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
LATEX_ARTIFACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Match LaTeX inline math ($x = 1$, $\alpha$, $M_t$) while ignoring dollar currency like $0.12~$0.88.
    ("inline_math", re.compile(r"(?<!\\)\$(?!\s*\d)(?:[^$\n]*[A-Za-z\\_^={}])[^$\n]{0,119}(?<!\\)\$")),
    ("display_math", re.compile(r"\$\$[\s\S]{1,400}\$\$")),
    ("latex_cmd", re.compile(r"\\(?:frac|cite|citep|citet|ref|eqref|begin|end|mathbf|mathcal|mathbb|operatorname)\b")),
)
# Capture salient numeric metrics (e.g. 91.9%, 0.842, 46.50, 12.3x, 70B) while ignoring plain years/section ints.
METRIC_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_./-])(\d+\.\d+%?|\d{1,3}%)(?![A-Za-z0-9_])")
TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")
STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "using",
        "via",
        "towards",
        "toward",
        "large",
        "language",
        "model",
        "models",
        "learning",
        "neural",
        "based",
        "paper",
        "study",
    }
)


class LintSourceHint(BaseModel):
    path: str
    line_start: int = 1
    line_end: int | None = None


class LintFinding(BaseModel):
    code: str
    severity: Literal["error", "warn", "info"]
    title: str
    detail: str
    action_target: Literal["summary", "meta", "prior_works", "source", "none"] = "none"
    source_hint: LintSourceHint | None = None


class PaperLintReport(BaseModel):
    status: Literal["pass", "warn", "error"]
    score: int
    passed_checks: list[str] = Field(default_factory=list)
    findings: list[LintFinding] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)


APPENDIX_HEADING_RE = re.compile(r"\n##\s+(?:科学发现范式|先前工作分析)\b")


def _strip_code_and_appendix(markdown: str) -> str:
    """Keep the main reading note body and strip trailing semantic appendix and code spans."""
    body = APPENDIX_HEADING_RE.split(markdown, maxsplit=1)[0]
    body = re.sub(r"```[\s\S]*?```", " ", body)
    body = re.sub(r"`[^`\n]*`", " ", body)
    return body


def _load_source_corpus(bundle: PaperAssetsBundle, raw_dir: Path | None) -> str:
    """Collect raw .tex/.bib text plus assets/paper.md for deterministic grounding checks."""
    chunks: list[str] = []
    if bundle.paper_markdown:
        chunks.append(bundle.paper_markdown)
    if raw_dir is not None and raw_dir.is_dir():
        for path in sorted(raw_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".tex", ".bib", ".bbl", ".txt", ".md"}:
                continue
            try:
                if path.stat().st_size > 1_500_000:
                    continue
                chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
    return "\n".join(chunks)


def _normalize_number_variants(token: str) -> list[str]:
    clean = token.rstrip("%")
    variants = [token, clean]
    if clean.endswith(".0"):
        variants.append(clean[:-2])
    if "." in clean:
        trimmed = clean.rstrip("0").rstrip(".")
        if trimmed:
            variants.append(trimmed)
    return list(dict.fromkeys(v for v in variants if v))


def _title_tokens(title: str) -> set[str]:
    return {tok for tok in TOKEN_RE.findall(title.lower()) if tok not in STOPWORDS}


def _match_prior_work_in_refs(entry: dict[str, Any], bundle: PaperAssetsBundle) -> bool:
    title = str(entry.get("title") or "").strip()
    arxiv_id = str(entry.get("arxiv_id") or "").strip()
    entry_arxiv = ARXIV_ID_RE.search(arxiv_id)
    entry_arxiv_base = entry_arxiv.group(1) if entry_arxiv else ""
    entry_tokens = _title_tokens(title)

    for ref in bundle.references.references:
        if entry_arxiv_base and ref.arxiv_id:
            ref_match = ARXIV_ID_RE.search(ref.arxiv_id)
            if ref_match and ref_match.group(1) == entry_arxiv_base:
                return True
        ref_title = (ref.title or "").strip()
        if not ref_title or not title:
            continue
        if title.lower() in ref_title.lower() or ref_title.lower() in title.lower():
            return True
        ref_tokens = _title_tokens(ref_title)
        if entry_tokens and ref_tokens:
            overlap = len(entry_tokens & ref_tokens) / max(1, min(len(entry_tokens), len(ref_tokens)))
            if overlap >= 0.6:
                return True
    return False


def lint_paper(
    bundle: PaperAssetsBundle,
    *,
    raw_dir: Path | None = None,
    summary: str = "",
    prior_works: dict[str, Any] | None = None,
) -> PaperLintReport:
    """Run deterministic quality checks across Layer 1 artifacts."""
    findings: list[LintFinding] = []
    passed: list[str] = []

    meta = bundle.manifest.paper
    # 1. Metadata completeness
    missing_meta: list[str] = []
    if not meta.title.strip():
        missing_meta.append("标题")
    if not meta.authors:
        missing_meta.append("作者")
    if meta.year is None:
        missing_meta.append("年份")
    if not (meta.arxiv_id.strip() or meta.url.strip()):
        missing_meta.append("arXiv ID / 链接")
    if missing_meta:
        findings.append(
            LintFinding(
                code="missing_metadata",
                severity="warn",
                title="元信息不完整",
                detail=f"缺少字段：{'、'.join(missing_meta)}，建议在核验前补全。",
                action_target="meta",
            )
        )
    else:
        passed.append("元信息字段完整")

    # 2. Summary presence & length
    clean_summary = summary.strip()
    if not clean_summary:
        findings.append(
            LintFinding(
                code="missing_summary",
                severity="error",
                title="尚未生成精读笔记",
                detail="当前论文缺少 summary.md，无法完成人工核验或发布。",
                action_target="summary",
            )
        )
    else:
        body = _strip_code_and_appendix(clean_summary)
        char_count = len(body)
        if char_count < 400:
            findings.append(
                LintFinding(
                    code="short_summary",
                    severity="warn",
                    title="精读正文偏短",
                    detail=f"正文仅 {char_count} 字符，可能信息提取不充分，建议对照原文检查。",
                    action_target="summary",
                )
            )
        else:
            passed.append(f"精读篇幅正常（{char_count} 字符）")

        # 3. Leftover LaTeX commands / formulas
        latex_hits: list[str] = []
        for _, pattern in LATEX_ARTIFACT_PATTERNS:
            for match in pattern.findall(body):
                snippet = match.strip()
                if snippet and snippet not in latex_hits:
                    latex_hits.append(snippet[:40])
                if len(latex_hits) >= 4:
                    break
            if len(latex_hits) >= 4:
                break
        if latex_hits:
            findings.append(
                LintFinding(
                    code="latex_artifacts",
                    severity="warn",
                    title="正文存在未清理的 LaTeX 语法",
                    detail=f"检测到疑似公式或 LaTeX 命令：{', '.join(latex_hits)}。",
                    action_target="summary",
                )
            )
        else:
            passed.append("正文无残留 LaTeX 命令")

        # 4. Figure links integrity & deduplication
        figure_refs = [m.strip() for m in FIGURE_LINK_RE.findall(clean_summary)]
        broken_figs: list[str] = []
        duplicate_figs: list[str] = []
        seen_figs: set[str] = set()
        for ref in figure_refs:
            if ref.startswith(("http://", "https://")):
                continue
            if ref in seen_figs and ref not in duplicate_figs:
                duplicate_figs.append(ref)
            seen_figs.add(ref)
            candidate_path = (bundle.artifact_dir / ref).resolve()
            try:
                candidate_path.relative_to(bundle.artifact_dir.resolve())
            except ValueError:
                broken_figs.append(ref)
                continue
            if not candidate_path.is_file():
                broken_figs.append(ref)

        if broken_figs:
            findings.append(
                LintFinding(
                    code="broken_figures",
                    severity="error",
                    title="存在失效配图路径",
                    detail=f"以下图片文件在本地不存在：{', '.join(broken_figs[:4])}。",
                    action_target="summary",
                )
            )
        elif figure_refs:
            passed.append(f"配图路径全部有效（共 {len(seen_figs)} 张）")

        if duplicate_figs:
            findings.append(
                LintFinding(
                    code="duplicate_figures",
                    severity="warn",
                    title="存在重复插入的配图",
                    detail=f"以下图片在正文中被多次引用：{', '.join(duplicate_figs[:4])}。",
                    action_target="summary",
                )
            )
        elif figure_refs:
            passed.append("配图无重复引用")

        available_rendered = [fig for fig in bundle.figures.figures if fig.asset_path]
        if available_rendered and not figure_refs:
            findings.append(
                LintFinding(
                    code="unused_figures",
                    severity="info",
                    title="未插入可用配图",
                    detail=f"资产目录已有 {len(available_rendered)} 张可用图，但精读正文未引用任何配图。",
                    action_target="summary",
                )
            )

        # 5. Numeric grounding check against raw/ + assets/paper.md
        source_corpus = _load_source_corpus(bundle, raw_dir)
        # Filter out figure numbering ("图 1") and obvious non-metric numbers via regex requiring decimal or %.
        metric_candidates = list(dict.fromkeys(METRIC_NUMBER_RE.findall(body)))
        ungrounded: list[str] = []
        if source_corpus and metric_candidates:
            for num in metric_candidates:
                variants = _normalize_number_variants(num)
                if not any(v in source_corpus for v in variants):
                    ungrounded.append(num)
        if ungrounded:
            entry_path = f"raw/{bundle.entry_file}" if bundle.entry_file else "assets/paper.md"
            findings.append(
                LintFinding(
                    code="ungrounded_numbers",
                    severity="warn",
                    title=f"发现 {len(ungrounded)} 处待核对指标数字",
                    detail=(
                        f"以下指标未在源码中按字面原样命中（可能是四舍五入、换算或幻觉）："
                        f"{', '.join(ungrounded[:8])}"
                        + (f" 等共 {len(ungrounded)} 处" if len(ungrounded) > 8 else "")
                        + "。"
                    ),
                    action_target="source",
                    source_hint=LintSourceHint(path=entry_path, line_start=1, line_end=120),
                )
            )
        elif metric_candidates:
            passed.append(f"关键指标数字已全部在原文命中（{len(metric_candidates)} 处）")

    # 6. Prior works alignment with references.json
    if prior_works and isinstance(prior_works.get("prior_works"), list):
        entries = [item for item in prior_works["prior_works"] if isinstance(item, dict)]
        if entries and bundle.references.references:
            unmatched = [
                str(entry.get("title") or "未命名")
                for entry in entries
                if not _match_prior_work_in_refs(entry, bundle)
            ]
            if unmatched:
                findings.append(
                    LintFinding(
                        code="unaligned_prior_works",
                        severity="warn",
                        title=f"{len(unmatched)} 篇前作未在参考文献清单中匹配",
                        detail=f"请核实是否为别名或外部补充文献：{'; '.join(unmatched[:4])}。",
                        action_target="prior_works",
                    )
                )
            else:
                passed.append(f"前作分析全部与参考文献对齐（{len(entries)} 篇）")
    elif prior_works is None:
        findings.append(
            LintFinding(
                code="missing_prior_works",
                severity="info",
                title="尚未生成前作分析",
                detail="缺少 prior_works.json，生成后才能完成前作核验与图谱入库。",
                action_target="prior_works",
            )
        )

    error_count = sum(1 for item in findings if item.severity == "error")
    warn_count = sum(1 for item in findings if item.severity == "warn")
    info_count = sum(1 for item in findings if item.severity == "info")
    score = max(0, 100 - error_count * 30 - warn_count * 12 - info_count * 4)
    status: Literal["pass", "warn", "error"] = "error" if error_count else ("warn" if warn_count else "pass")

    return PaperLintReport(
        status=status,
        score=score,
        passed_checks=passed,
        findings=findings,
        stats={
            "errors": error_count,
            "warnings": warn_count,
            "infos": info_count,
            "passed": len(passed),
        },
    )
