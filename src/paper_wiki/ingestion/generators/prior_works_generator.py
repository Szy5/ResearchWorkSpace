from __future__ import annotations

import difflib
import logging
import re
from pathlib import Path

from pydantic import BaseModel, Field

from paper_wiki.assets.models import PaperAssetsBundle, ReferenceEntry
from paper_wiki.core.models import PriorWorkEntry, PriorWorksDoc
from paper_wiki.ingestion.llm_client import LLMClient
from paper_wiki.ingestion.prompt_loader import load_prompt_module, resolve_prompt_path
from paper_wiki.web.services.lineage_service import clean_arxiv_id, normalize_title

logger = logging.getLogger(__name__)

_MAX_PROMPT_REFERENCES = 140
_REF_TITLE_FUZZY_THRESHOLD = 0.86


class _PriorWorkRawEntry(PriorWorkEntry):
    """LLM 原始条目；允许附带参考文献清单里的 ref_key 以便确定性回填元数据。"""

    ref_key: str = ""


class _PriorWorksLLMResponse(BaseModel):
    """模型原始 JSON 形状；主论文元信息由 manifest.json 维护。"""

    prior_works: list[_PriorWorkRawEntry] = Field(default_factory=list)
    synthesis_narrative: str


def extract_reference_entries(raw: object) -> list[ReferenceEntry]:
    """Safely unwrap either a ReferencesIndex model or a plain list of ReferenceEntry."""
    if raw is None:
        return []
    inner = getattr(raw, "references", None)
    if inner is not None:
        return list(inner)
    if isinstance(raw, list):
        return list(raw)
    return []


def format_references_catalog(references: list[ReferenceEntry], max_items: int = _MAX_PROMPT_REFERENCES) -> str:
    """将 assets/references.json 压缩为紧凑的带 key 参考文献表，供 LLM 受约束选号。"""
    lines: list[str] = []
    for ref in references[:max_items]:
        title = " ".join((ref.title or "").split())
        if not title:
            continue
        key = (ref.key or "").strip()
        year = f" ({ref.year})" if ref.year else ""
        aid = clean_arxiv_id(ref.arxiv_id) or clean_arxiv_id(ref.url)
        aid_part = f" [arXiv:{aid}]" if aid else ""
        first_author = ref.authors[0] if ref.authors else ""
        author_part = f" — {first_author} et al." if len(ref.authors) > 1 else (f" — {first_author}" if first_author else "")
        prefix = f"[{key}] " if key else "- "
        lines.append(f"{prefix}{title}{author_part}{year}{aid_part}")
    return "\n".join(lines)


def _format_ref_authors(authors: list[str]) -> str:
    cleaned = [a.strip() for a in authors if a and a.strip()]
    if not cleaned:
        return ""
    if len(cleaned) <= 3:
        return ", ".join(cleaned)
    return f"{cleaned[0]} et al."


def match_reference_entry(
    *,
    ref_key: str = "",
    title: str = "",
    raw_arxiv_id: str = "",
    references: list[ReferenceEntry],
) -> ReferenceEntry | None:
    """按 ref_key / 误填的 BibTeX key / 规范化标题 / 高阈值模糊标题匹配本论文参考文献。"""
    if not references:
        return None
    by_key = {(r.key or "").strip().lower(): r for r in references if (r.key or "").strip()}
    for candidate_key in (ref_key, raw_arxiv_id):
        k = (candidate_key or "").strip().lower()
        if k and k in by_key:
            return by_key[k]

    nt = normalize_title(title)
    if not nt:
        return None

    for ref in references:
        if normalize_title(ref.title) == nt:
            return ref

    best_ref: ReferenceEntry | None = None
    best_ratio = 0.0
    for ref in references:
        r_nt = normalize_title(ref.title)
        if not r_nt or len(r_nt) < 10:
            continue
        ratio = difflib.SequenceMatcher(None, nt, r_nt).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_ref = ref
    if best_ref is not None and best_ratio >= _REF_TITLE_FUZZY_THRESHOLD:
        return best_ref
    return None


class PriorWorksGenerator:
    """生成 prior_works.json，捕捉当前论文直接依赖的前作谱系。"""

    def __init__(self, llm: LLMClient, prompts_dir: Path, max_context_chars: int | None = None) -> None:
        self.llm = llm
        self.prompts_dir = prompts_dir
        self.max_context_chars = max_context_chars

    def generate(self, bundle: PaperAssetsBundle, prompt_file: str | None = None) -> PriorWorksDoc:
        """调用 LLM 识别前作，并用 PriorWorksDoc 做 schema 校验。"""
        logger.info("开始生成 prior_works.json：slug=%s", bundle.slug)
        prompt_path = resolve_prompt_path(self.prompts_dir, prompt_file or "prior_work_prompt.py")
        logger.debug("使用 prior_works prompt：%s", prompt_path)
        prompt_vars = load_prompt_module(prompt_path)
        system = prompt_vars.get("prior_work_system_prompt", "").strip()
        if not system:
            system = prompt_path.read_text(encoding="utf-8", errors="ignore").strip()
        system += "\n\n请严格返回 JSON，不要返回 Markdown。"
        if prompt_file and prompt_vars.get("prior_work_user_prompt"):
            user = self._render_user_prompt(prompt_vars["prior_work_user_prompt"], bundle)
        else:
            user = self._default_user_prompt(bundle)
        # complete_json 会自动处理 JSON fence、格式错误重试和 Pydantic 校验。
        response = self.llm.complete_json(system, user, _PriorWorksLLMResponse)
        narrative = self.ensure_chinese_narrative(response.synthesis_narrative, slug=bundle.slug)
        cleaned_entries = self._normalize_prior_works(response.prior_works, bundle)
        doc = PriorWorksDoc(prior_works=cleaned_entries, synthesis_narrative=narrative)
        logger.info("prior_works.json 生成完成：slug=%s, prior_works=%d", bundle.slug, len(doc.prior_works))
        return doc

    def _normalize_prior_works(
        self, entries: list[_PriorWorkRawEntry], bundle: PaperAssetsBundle
    ) -> list[PriorWorkEntry]:
        """优先用本论文 references.json 确定性回填精确元数据，并清洗所有无效 arxiv_id。"""
        references = extract_reference_entries(getattr(bundle, "references", None))
        normalized: list[PriorWorkEntry] = []
        for entry in entries:
            matched_ref = match_reference_entry(
                ref_key=entry.ref_key,
                title=entry.title,
                raw_arxiv_id=entry.arxiv_id,
                references=references,
            )
            title = entry.title
            authors = entry.authors
            year = entry.year
            aid = clean_arxiv_id(entry.arxiv_id)

            if matched_ref is not None:
                ref_title = " ".join((matched_ref.title or "").split())
                if ref_title:
                    title = ref_title
                ref_authors = _format_ref_authors(matched_ref.authors)
                if ref_authors:
                    authors = ref_authors
                if matched_ref.year is not None:
                    year = matched_ref.year
                ref_aid = clean_arxiv_id(matched_ref.arxiv_id) or clean_arxiv_id(matched_ref.url)
                if ref_aid:
                    aid = ref_aid

            normalized.append(
                PriorWorkEntry(
                    title=title,
                    authors=authors,
                    year=year,
                    arxiv_id=aid or "",
                    role=entry.role,
                    relationship_sentence=entry.relationship_sentence,
                )
            )
        return normalized

    def ensure_chinese_narrative(self, narrative: str, *, slug: str = "") -> str:
        """Translate the narrative when the model answered in English despite the prompt."""
        text = narrative.strip()
        if not text or len(re.findall(r"[\u4e00-\u9fff]", text)) >= 0.2 * len(re.sub(r"\s", "", text)):
            return narrative
        try:
            translated = self.llm.complete(
                "你是学术翻译。把用户给出的段落翻译成流畅的简体中文学术叙述，论文、方法、模型、数据集名称保留英文原名，"
                "名称使用直引号，不要使用书名号。只输出译文，不要添加解释或标题。",
                text,
            ).strip()
        except Exception as exc:  # keep the original rather than failing the artifact
            logger.warning("先前工作叙述翻译失败，保留原文：slug=%s, error=%s", slug, exc)
            return narrative
        logger.info("先前工作叙述为英文，已翻译为中文：slug=%s", slug)
        return translated or narrative

    def _default_user_prompt(self, bundle: PaperAssetsBundle) -> str:
        catalog = format_references_catalog(extract_reference_entries(getattr(bundle, "references", None)))
        ref_section = (
            f"\n\n本论文参考文献清单（请优先直接填写对应 ref_key，程序会自动填充准确标题/作者/年份）：\n{catalog}"
            if catalog
            else ""
        )
        return f"""
分析这篇研究论文，并识别直接促成其核心创新的 5-7 篇关键前作。

论文标题：
{bundle.title}

作者：
{", ".join(bundle.authors) if bundle.authors else "未知"}

摘要：
{bundle.abstract or "未提取到摘要"}

论文正文节选：
{bundle.llm_context(max_chars=self.max_context_chars)}{ref_section}

JSON 字段必须为：
{{
  "prior_works": [
    {{
      "ref_key": "参考文献清单中的 key（若有）",
      "title": "准确论文标题",
      "authors": "第一作者 et al.",
      "year": 2023,
      "arxiv_id": "",
      "role": "Baseline|Inspiration|Gap Identification|Foundation|Extension|Related Problem",
      "relationship_sentence": "一句话说明它与当前论文核心创新的直接关系"
    }}
  ],
  "synthesis_narrative": "300-500 字的中文综合叙述（论文与方法名保留英文）"
}}
""".strip()

    def _render_user_prompt(self, template: str, bundle: PaperAssetsBundle) -> str:
        authors = ", ".join(bundle.authors) if bundle.authors else "未知"
        paper_text = bundle.llm_context(max_chars=self.max_context_chars) or "[PDF 提取不可用——请基于标题和摘要进行分析]"
        rendered = (
            template.replace("{paper_metadata['title']}", bundle.title)
            .replace("{', '.join(paper_metadata['authors'])}", authors)
            .replace("{paper_metadata['abstract']}", bundle.abstract or "未提取到摘要")
            .replace(
                "{paper_text if paper_text.strip() else \"[PDF 提取不可用——请基于标题和摘要进行分析]\"}",
                paper_text,
            )
        )
        catalog = format_references_catalog(extract_reference_entries(getattr(bundle, "references", None)))
        if catalog:
            rendered += (
                "\n\n本论文参考文献清单（优先从中选择并填写 ref_key，不要猜测或编造 arxiv_id）：\n"
                + catalog
            )
        return rendered
