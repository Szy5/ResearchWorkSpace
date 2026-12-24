from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
from pathlib import Path
import re

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.llm_client import LLMClient, build_llm_client
from paper_wiki.ingestion.prompt_loader import load_prompt_module, resolve_prompt_path
from paper_wiki.radar.analyzer import spotlight_arxiv_ids
from paper_wiki.radar.charts import (
    format_zh_date_range,
    zh_cluster_label,
    zh_entity_label,
    zh_track_label,
)
from paper_wiki.radar.verifier import is_valid_paper_code_url
from paper_wiki.radar.models import (
    LabHighlightGroup,
    PaperBrief,
    PaperBriefBatch,
    RadarPaper,
    WeeklyRadarAnalysis,
    WeeklyReportLintResult,
)

logger = logging.getLogger(__name__)

ARXIV_ID_IN_MD_RE = re.compile(r"\b(\d{4}\.\d{4,5})\b")
IMAGE_LINK_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


def _load_report_prompts(settings: Settings) -> dict[str, str]:
    prompt_path = resolve_prompt_path(settings.resolved_prompts_dir(), settings.radar_report_prompt_path)
    return load_prompt_module(prompt_path)


def _generate_macro_commentary(
    analysis: WeeklyRadarAnalysis,
    *,
    llm_client: LLMClient | None,
    prompts: dict[str, str],
) -> str:
    stats = analysis.stats
    if llm_client is None:
        return _deterministic_macro_commentary(analysis)

    payload = {
        "week_id": stats.week_id,
        "date_range": f"{stats.start_date.isoformat()} ~ {stats.end_date.isoformat()}",
        "categories": stats.categories,
        "total_papers": stats.total_papers,
        "new_v1_count": stats.new_v1_count,
        "wow_delta_pct": stats.wow_delta_pct,
        "code_rate_pct": stats.code_rate_pct,
        "hf_hit_count": stats.hf_hit_count,
        "industry_lab_hit_count": stats.industry_lab_hit_count,
        "academic_group_hit_count": stats.academic_group_hit_count,
        "top_tracks": [
            {"track_zh": zh_track_label(t.track), "count": t.count, "share_pct": t.share_pct}
            for t in stats.track_stats[:6]
        ],
        "burst_terms": [b.model_dump(mode="json") for b in stats.burst_terms[:8]],
        "top_clusters": [
            {
                "id": c.cluster_id,
                "label": c.label,
                "count": c.paper_count,
                "hf_upvotes": c.hf_total_upvotes,
                "breakout_score": c.breakout_score,
            }
            for c in analysis.clusters[:6]
        ],
        "active_industry_labs": [
            {"name": g.entity_name, "papers": g.total_papers} for g in analysis.industry_groups[:8]
        ],
        "active_academic_groups": [
            {"name": g.entity_name, "papers": g.total_papers} for g in analysis.academic_groups[:8]
        ],
    }
    user_prompt = (
        prompts["radar_macro_user_prompt"]
        .replace("{WEEK_ID}", stats.week_id)
        .replace("{DATE_RANGE}", f"{stats.start_date.isoformat()} ~ {stats.end_date.isoformat()}")
        .replace("{STATS_JSON}", json.dumps(payload, ensure_ascii=False, indent=2))
    )
    try:
        text = llm_client.complete(prompts["radar_macro_system_prompt"], user_prompt).strip()
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("周报大盘解读 LLM 生成失败，已回退确定性解读：%s", exc)
    return _deterministic_macro_commentary(analysis)


def _deterministic_macro_commentary(analysis: WeeklyRadarAnalysis) -> str:
    stats = analysis.stats
    wow_text = (
        f"，较上周（{stats.prev_week_id}，{stats.prev_week_total} 篇）"
        f"{'上升' if (stats.wow_delta_pct or 0) >= 0 else '下降'} {abs(stats.wow_delta_pct or 0):.1f}%"
        if stats.wow_delta_pct is not None and stats.prev_week_id
        else ""
    )
    top_track = next((t for t in stats.track_stats if t.track != "Other"), None)
    track_part = (
        f"细分方向中，**{top_track.track}** 产出最多（{top_track.count} 篇，占 {top_track.share_pct:.1f}%）。"
        if top_track
        else ""
    )
    burst_preview = "、".join(f"`{b.term}`" for b in stats.burst_terms[:5])
    burst_line = f"\n- **本周高频突现词**：{burst_preview}。" if burst_preview else ""
    return (
        f"本周（{stats.start_date.isoformat()} 至 {stats.end_date.isoformat()}）在 `{' / '.join(stats.categories)}` "
        f"共追踪到 **{stats.total_papers} 篇** 更新论文（其中 v1 新投稿 {stats.new_v1_count} 篇{wow_text}），"
        f"明确附带开源代码链接的占比 **{stats.code_rate_pct:.1f}%**。{track_part}\n"
        f"- **前沿阵地信号**：命中关注工业界实验室 **{stats.industry_lab_hit_count} 篇**、"
        f"核心学术课题组 **{stats.academic_group_hit_count} 篇**、Hugging Face Daily 热榜 **{stats.hf_hit_count} 篇**。"
        f"{burst_line}"
    )


def _generate_paper_briefs(
    papers_by_id: dict[str, RadarPaper],
    target_ids: list[str],
    *,
    week_id: str,
    llm_client: LLMClient | None,
    prompts: dict[str, str],
    batch_size: int = 12,
    existing_briefs: dict[str, PaperBrief] | None = None,
    max_workers: int = 4,
) -> dict[str, PaperBrief]:
    """Generate fluent 3-sentence Chinese briefs concurrently in JSON batches, reusing cached entries."""
    briefs: dict[str, PaperBrief] = {}
    if existing_briefs:
        for aid, brief in existing_briefs.items():
            if aid in papers_by_id and (brief.summary_zh.strip() or brief.what_it_does.strip()):
                # Only reuse genuine Chinese briefs (avoid locking in English deterministic fallbacks)
                text_probe = brief.summary_zh or brief.what_it_does
                if re.search(r"[\u4e00-\u9fff]", text_probe):
                    briefs[aid] = brief

    missing_ids = [aid for aid in target_ids if aid in papers_by_id and aid not in briefs]
    if llm_client is None or not missing_ids:
        for arxiv_id in missing_ids:
            briefs[arxiv_id] = _deterministic_paper_brief(papers_by_id[arxiv_id])
        return briefs

    chunks = [missing_ids[i : i + batch_size] for i in range(0, len(missing_ids), batch_size)]

    def _run_batch(batch_idx: int, chunk_ids: list[str]) -> list[PaperBrief]:
        batch_payload = []
        for aid in chunk_ids:
            paper = papers_by_id[aid]
            item: dict[str, object] = {
                "arxiv_id": paper.arxiv_id,
                "title": paper.title,
                "authors": paper.authors[:6],
                "matched_labs": paper.matched_industry_labs,
                "matched_academic_groups": paper.matched_academic_groups,
                "hf_upvotes": paper.hf_upvotes,
                "paper_type": paper.paper_type,
                "has_code": bool(paper.code_urls),
                "abstract": paper.abstract[:1200],
            }
            if paper.html_verification:
                item["verified_experiments"] = paper.html_verification.experiment_highlights[:400]
                item["verified_limitations"] = paper.html_verification.limitations_snippet[:300]
            batch_payload.append(item)

        user_prompt = (
            prompts["radar_briefs_user_prompt"]
            .replace("{COUNT}", str(len(batch_payload)))
            .replace("{WEEK_ID}", week_id)
            .replace("{PAPERS_JSON}", json.dumps(batch_payload, ensure_ascii=False, indent=2))
        )
        try:
            result = llm_client.complete_json(
                prompts["radar_briefs_system_prompt"],
                user_prompt,
                PaperBriefBatch,
            )
            return [b for b in result.briefs if b.arxiv_id in papers_by_id]
        except Exception as exc:  # noqa: BLE001
            logger.warning("周报论文简介批次生成失败（batch %d），回退确定性摘要：%s", batch_idx, exc)
            return []

    worker_count = min(max_workers, len(chunks)) if len(chunks) > 1 else 1
    if worker_count == 1:
        for idx, chunk in enumerate(chunks, start=1):
            for brief in _run_batch(idx, chunk):
                briefs[brief.arxiv_id] = brief
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {pool.submit(_run_batch, idx, chunk): idx for idx, chunk in enumerate(chunks, start=1)}
            for fut in as_completed(futures):
                for brief in fut.result():
                    briefs[brief.arxiv_id] = brief

    for arxiv_id in target_ids:
        if arxiv_id not in briefs and arxiv_id in papers_by_id:
            briefs[arxiv_id] = _deterministic_paper_brief(papers_by_id[arxiv_id])
    return briefs


def collect_tracked_paper_ids(
    analysis: WeeklyRadarAnalysis,
    papers: list[RadarPaper],
    *,
    hf_limit: int = 30,
) -> list[str]:
    """Collect all papers from tracked industry labs, academic groups, and HF Top N for workbench Chinese briefs."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(aid: str) -> None:
        if aid and aid not in seen:
            seen.add(aid)
            ordered.append(aid)

    for grp in analysis.industry_groups:
        for aid in grp.featured_ids:
            _add(aid)
        for aid in grp.overflow_ids:
            _add(aid)
    for grp in analysis.academic_groups:
        for aid in grp.featured_ids:
            _add(aid)
        for aid in grp.overflow_ids:
            _add(aid)
    for item in analysis.hf_highlights:
        _add(item.arxiv_id)

    hf_sorted = sorted(
        (p for p in papers if p.hf_upvotes > 0),
        key=lambda p: (p.hf_upvotes, p.composite_score, p.arxiv_id),
        reverse=True,
    )
    for p in hf_sorted[:hf_limit]:
        _add(p.arxiv_id)
    return ordered


def generate_tracked_paper_briefs(
    analysis: WeeklyRadarAnalysis,
    papers: list[RadarPaper],
    *,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    existing_briefs: dict[str, PaperBrief] | None = None,
    hf_limit: int = 30,
) -> dict[str, PaperBrief]:
    """Generate and cache fluent 3-sentence Chinese briefs for all tracked lab/academic/HF papers."""
    settings = settings or get_settings()
    papers_by_id = {p.arxiv_id: p for p in papers}
    target_ids = collect_tracked_paper_ids(analysis, papers, hf_limit=hf_limit)
    if not target_ids:
        return {}

    resolved_client = llm_client
    prompts: dict[str, str] = {}
    if resolved_client is None and (settings.api_key or "").strip():
        try:
            resolved_client = build_llm_client(settings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("初始化论文简介 LLM 客户端失败，跳过中文批量简介：%s", exc)
            resolved_client = None
    if resolved_client is not None:
        prompts = _load_report_prompts(settings)

    return _generate_paper_briefs(
        papers_by_id,
        target_ids,
        week_id=analysis.week_id,
        llm_client=resolved_client,
        prompts=prompts,
        batch_size=12,
        existing_briefs=existing_briefs or analysis.paper_briefs,
        max_workers=4,
    )


def _deterministic_paper_brief(paper: RadarPaper) -> PaperBrief:
    # Take first 1-2 clean sentences from abstract as deterministic concise summary
    sentences = re.split(r"(?<=[.!?])\s+", (paper.abstract or "").strip())
    summary = " ".join(sentences[:2]).strip()
    if len(summary) > 260:
        summary = summary[:257].rstrip() + "..."
    tag_map = {
        "Method": "新方法",
        "System": "新系统",
        "Benchmark": "新基准",
        "Theory": "实证洞察",
        "Survey": "综述",
    }
    return PaperBrief(
        arxiv_id=paper.arxiv_id,
        title_zh="",
        what_it_does=summary or "详见原论文摘要。",
        key_result="",
        limitation="",
        tag=tag_map.get(paper.paper_type, ""),
    )


def _format_paper_card(
    paper: RadarPaper,
    brief: PaperBrief | None,
    *,
    rank_prefix: str = "",
) -> str:
    badges: list[str] = []
    if brief and brief.tag:
        badges.append(f"`{brief.tag}`")
    elif paper.paper_type:
        badges.append(f"`{paper.paper_type}`")
    if paper.hf_upvotes > 0:
        badges.append(f"🔥 HF {paper.hf_upvotes} 赞")
    if paper.accepted_venue:
        badges.append(f"🎓 {paper.accepted_venue}")
    valid_code_urls = [u for u in paper.code_urls if is_valid_paper_code_url(u)]
    if valid_code_urls:
        stars = f" ({paper.github_stars}★)" if paper.github_stars else ""
        badges.append(f"[Code{stars}]({valid_code_urls[0]})")
    elif paper.model_urls:
        badges.append(f"[Model/Data]({paper.model_urls[0]})")
    if paper.in_library:
        badges.append("📚 已入精读库")

    title_line = f"{rank_prefix}**[{paper.title}]({paper.url})**"
    if brief and brief.title_zh:
        title_line += f" — {brief.title_zh}"

    meta_parts: list[str] = [f"`arXiv:{paper.arxiv_id}`"]
    if paper.matched_pis:
        meta_parts.append("PI: " + ", ".join(paper.matched_pis))
    elif paper.authors:
        preview = ", ".join(paper.authors[:3]) + (" et al." if len(paper.authors) > 3 else "")
        meta_parts.append(preview)
    if badges:
        meta_parts.append(" · ".join(badges))

    lines = [
        f"- {title_line}",
        f"  - {' | '.join(meta_parts)}",
    ]
    if brief and brief.summary_zh.strip():
        lines.append(f"  - {brief.summary_zh.strip()}")
    else:
        prose_parts = [p.strip() for p in (brief.what_it_does if brief else "", brief.key_result if brief else "", brief.limitation if brief else "") if p and p.strip()]
        if prose_parts:
            lines.append(f"  - {' '.join(prose_parts)}")
    return "\n".join(lines)


def _format_lab_section(
    groups: list[LabHighlightGroup],
    papers_by_id: dict[str, RadarPaper],
    briefs: dict[str, PaperBrief],
    *,
    max_expanded_groups: int = 5,
    max_papers_per_group: int = 2,
) -> list[str]:
    if not groups:
        return ["_本周该板块暂无命中论文。_"]

    lines: list[str] = []
    expanded = groups[:max_expanded_groups]
    compact = groups[max_expanded_groups:]

    for group in expanded:
        disp_name = zh_entity_label(group.entity_id, group.entity_name)
        shown_ids = group.featured_ids[:max_papers_per_group]
        remaining_ids = group.featured_ids[max_papers_per_group:] + list(group.overflow_ids)
        heading_extra = f"（本周 {group.total_papers} 篇"
        if remaining_ids:
            heading_extra += f"，精选展开 {len(shown_ids)} 篇"
        heading_extra += "）"
        lines.append(f"#### {disp_name} {heading_extra}")
        if group.subtitle:
            lines.append(f"*{group.subtitle}*")
        lines.append("")
        for arxiv_id in shown_ids:
            paper = papers_by_id.get(arxiv_id)
            if paper:
                lines.append(_format_paper_card(paper, briefs.get(arxiv_id)))
        if remaining_ids:
            overflow_links = []
            for aid in remaining_ids[:4]:
                p = papers_by_id.get(aid)
                if p:
                    short_title = p.title if len(p.title) <= 60 else p.title[:57] + "..."
                    overflow_links.append(f"[{short_title}]({p.url})")
            if overflow_links:
                extra_more = f" 等共 {len(remaining_ids)} 篇" if len(remaining_ids) > 4 else ""
                lines.append(f"- *其余同期论文*：{'；'.join(overflow_links)}{extra_more}")
        lines.append("")

    if compact:
        lines.extend([
            "#### 其他活跃机构/课题组速览",
            "",
            "| 机构 / 课题组 | 本周篇数 | 代表作 |",
            "| :--- | :---: | :--- |",
        ])
        for group in compact:
            disp_name = zh_entity_label(group.entity_id, group.entity_name)
            rep_id = group.featured_ids[0] if group.featured_ids else ""
            rep = papers_by_id.get(rep_id)
            if rep:
                short_title = rep.title if len(rep.title) <= 62 else rep.title[:59] + "..."
                rep_cell = f"[{short_title}]({rep.url}) (`{rep.arxiv_id}`)"
            else:
                rep_cell = "—"
            lines.append(f"| {disp_name} | {group.total_papers} | {rep_cell} |")
        lines.append("")

    return lines


def compose_weekly_report_markdown(
    analysis: WeeklyRadarAnalysis,
    papers: list[RadarPaper],
    *,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    use_llm: bool = True,
) -> tuple[str, bool]:
    """Assemble the 3-part weekly frontier Markdown report (Macro -> Top Labs -> HF Weekly Top)."""
    settings = settings or get_settings()
    papers_by_id = {p.arxiv_id: p for p in papers}
    # Only generate full LLM briefs for papers actually expanded in the report (~20-25 papers)
    target_ids_ordered: list[str] = []
    seen_targets: set[str] = set()
    for grp in analysis.industry_groups[:5]:
        for aid in grp.featured_ids[:2]:
            if aid not in seen_targets:
                seen_targets.add(aid)
                target_ids_ordered.append(aid)
    for grp in analysis.academic_groups[:5]:
        for aid in grp.featured_ids[:1]:
            if aid not in seen_targets:
                seen_targets.add(aid)
                target_ids_ordered.append(aid)
    for item in analysis.hf_highlights:
        if not item.covered_in_part2 and item.arxiv_id not in seen_targets:
            seen_targets.add(item.arxiv_id)
            target_ids_ordered.append(item.arxiv_id)
    target_ids = target_ids_ordered or spotlight_arxiv_ids(analysis)

    resolved_client: LLMClient | None = llm_client
    used_llm = False
    prompts: dict[str, str] = {}

    if use_llm:
        try:
            prompts = _load_report_prompts(settings)
            if resolved_client is None:
                resolved_client = build_llm_client(settings)
            used_llm = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM 不可用，已降级为确定性周报模式：%s", exc)
            resolved_client = None
            used_llm = False

    macro_commentary = _generate_macro_commentary(analysis, llm_client=resolved_client, prompts=prompts)
    briefs = _generate_paper_briefs(
        papers_by_id,
        target_ids,
        week_id=analysis.week_id,
        llm_client=resolved_client,
        prompts=prompts,
        existing_briefs=analysis.paper_briefs,
    )

    stats = analysis.stats
    date_range_zh = format_zh_date_range(stats.start_date, stats.end_date)
    wow_str = (
        f"{'+' if stats.wow_delta_pct >= 0 else ''}{stats.wow_delta_pct:.1f}%（较上期）"
        if stats.wow_delta_pct is not None and stats.prev_week_id
        else "首期基线"
    )

    lines: list[str] = [
        f"# 论文透镜 AI 学术周报（{date_range_zh}）：arXiv 论文趋势、顶级实验室新作与 HF 热榜",
        "",
        f"> **本期导读**：本期（{date_range_zh}）共追踪 arXiv `{' / '.join(stats.categories)}` 领域 **{stats.total_papers} 篇** 更新论文（{wow_str}），开源代码占比 **{stats.code_rate_pct:.1f}%**；重点覆盖 {len(analysis.industry_groups)} 家一线 AI 实验室与 {len(analysis.academic_groups)} 个高校核心课题组最新动态。",
        f"> - **风向一**：本周首次投稿（v1）共 {stats.new_v1_count} 篇，附带开源代码仓库 {stats.code_paper_count} 篇。",
        f"> - **风向二**：顶级实验室与高校核心课题组共追踪到 {stats.industry_lab_hit_count + stats.academic_group_hit_count} 篇新作。",
        f"> - **风向三**：Hugging Face Daily 本周累计命中 {stats.hf_hit_count} 篇，下文精选 Top {len(analysis.hf_highlights)} 并自动去重。",
        "",
        "## 一、本周 AI 论文全景与研究热点",
        "",
        "### 1.1 本周论文体量与关键结论",
        "",
        macro_commentary,
        "",
    ]

    if "weekly_volume_trend" in analysis.chart_files:
        lines.extend([
            "如图 1 所示，左侧展示了本周各主分类的论文体量对比，右侧直观呈现从全量预印本逐层筛选到开源代码、顶级实验室与社区热榜的信号漏斗。",
            "",
            f"![图 1：本周 arXiv 论文体量与高信号筛选漏斗]({analysis.chart_files['weekly_volume_trend']})",
            "",
        ])

    if stats.track_stats:
        top3 = "、".join(
            f"**{zh_track_label(t.track)}**（{t.share_pct:.1f}%）"
            for t in stats.track_stats[:3]
        )
        lines.extend([
            "### 1.2 细分研究方向分布",
            "",
            f"从细分研究方向来看，本周产出最集中的三大方向依次为 {top3}，如图 2 所示。",
            "",
        ])
        if "track_distribution_donut" in analysis.chart_files:
            lines.extend([
                f"![图 2：本周细分研究方向占比分布]({analysis.chart_files['track_distribution_donut']})",
                "",
            ])
        lines.extend([
            "| 研究方向 | 本周篇数 | 占比 | 环比变化 |",
            "| :--- | :---: | :---: | :---: |",
        ])
        for t in stats.track_stats[:8]:
            delta = (
                f"{'+' if t.wow_delta_pct >= 0 else ''}{t.wow_delta_pct:.1f}%"
                if t.wow_delta_pct is not None
                else "—"
            )
            lines.append(f"| {zh_track_label(t.track)} | {t.count} | {t.share_pct:.1f}% | {delta} |")
        lines.append("")

    if "topic_quadrant" in analysis.chart_files:
        used_c: set[str] = set()
        top_topic_names = "、".join(
            f"「{c.zh_label or zh_cluster_label(c.keywords, c.label, used_labels=used_c)}」"
            for c in analysis.clusters[:3]
        )
        lines.extend([
            "### 1.3 值得关注的新兴研究话题",
            "",
            f"从语义聚类结果看，本周最具关注度的核心话题集中在 {top_topic_names} 等方向。如图 3 所示，左上象限对应“论文数量不多但社区与一线实验室高度关注”的新兴蓝海方向，右上象限对应高产高热主线。",
            "",
            f"![图 3：本周新兴研究话题的论文体量与前沿关注度]({analysis.chart_files['topic_quadrant']})",
            "",
        ])

    lines.extend([
        "---",
        "",
        "## 二、顶级 AI 实验室与高校核心课题组新作",
        "",
        f"本周共追踪到 {len(analysis.industry_groups)} 家一线企业与独立 AI 实验室及 {len(analysis.academic_groups)} 个国内外高校核心课题组的新作，活跃度对比如图 4 所示。",
        "",
    ])

    if "top_labs_activity" in analysis.chart_files:
        lines.extend([
            f"![图 4：活跃 AI 实验室与高校核心课题组产出对比]({analysis.chart_files['top_labs_activity']})",
            "",
        ])

    lines.extend(["### 2.1 一线企业与独立 AI 实验室", ""])
    lines.extend(
        _format_lab_section(
            analysis.industry_groups,
            papers_by_id,
            briefs,
            max_expanded_groups=5,
            max_papers_per_group=2,
        )
    )

    lines.extend(["### 2.2 高校核心课题组（NLP / Agent / 知识图谱）", ""])
    lines.extend(
        _format_lab_section(
            analysis.academic_groups,
            papers_by_id,
            briefs,
            max_expanded_groups=5,
            max_papers_per_group=1,
        )
    )

    lines.extend([
        "---",
        "",
        f"## 三、Hugging Face 本周热门论文（Top {len(analysis.hf_highlights)}）",
        "",
    ])

    if not analysis.hf_highlights:
        lines.append("_本周暂未采集到 Hugging Face Daily Papers 热榜数据。_")
        lines.append("")
    else:
        for item in analysis.hf_highlights:
            paper = papers_by_id.get(item.arxiv_id)
            if paper is None:
                continue
            if item.covered_in_part2:
                lines.append(
                    f"- **#{item.rank} [{paper.title}]({paper.url})** "
                    f"(`arXiv:{paper.arxiv_id}` · 🔥 {item.upvotes} 赞 · *{item.part2_entity}*，详见上文第二部分)"
                )
            else:
                lines.append(_format_paper_card(paper, briefs.get(item.arxiv_id), rank_prefix=f"#{item.rank} "))
        lines.append("")

    lines.extend([
        "---",
        "",
        "*Thank you to arXiv for use of its open access interoperability.*",
        "",
    ])

    return "\n".join(lines), used_llm


INTERNAL_JARGON_TOKENS = (
    "prev_week_total",
    "overflow_ids",
    "featured_ids",
    "burst_terms",
    "Jev 质量分",
    "industry_labs.json",
    "academic_groups.json",
    "briefing_pack.json",
    "未展开读取",
    "未覆盖其摘要",
    "读取窗口内未展开",
    "一句话结论",
)


def lint_weekly_report(
    markdown_text: str,
    analysis: WeeklyRadarAnalysis,
    papers: list[RadarPaper],
    *,
    report_dir: Path,
) -> WeeklyReportLintResult:
    """Zero-cost factual, readability, and link integrity check on the generated weekly report."""
    errors: list[str] = []
    warnings: list[str] = []

    known_ids = {p.arxiv_id for p in papers}
    cited_ids = list(dict.fromkeys(ARXIV_ID_IN_MD_RE.findall(markdown_text)))

    unknown_ids = [aid for aid in cited_ids if aid not in known_ids]
    if unknown_ids:
        errors.append(f"周报出现未在本周采集池中的 arXiv ID（疑似幻觉）：{', '.join(unknown_ids[:5])}")

    if str(analysis.stats.total_papers) not in markdown_text:
        errors.append(f"周报正文未包含本周总论文数 {analysis.stats.total_papers}")

    for raw_src in IMAGE_LINK_RE.findall(markdown_text):
        src = raw_src.strip()
        if src.startswith(("http://", "https://")):
            continue
        img_path = (report_dir / src).resolve()
        if not img_path.is_file():
            errors.append(f"周报引用的本地图表不存在：{src}")

    # Check for back-to-back stacked images with no explanatory prose between them
    non_empty_lines = [ln.strip() for ln in markdown_text.splitlines() if ln.strip()]
    for prev_line, curr_line in zip(non_empty_lines, non_empty_lines[1:]):
        if IMAGE_LINK_RE.fullmatch(prev_line) and IMAGE_LINK_RE.fullmatch(curr_line):
            warnings.append("存在连续堆叠的图片（中间缺少解读段落），建议每张图配独立小节说明")
            break

    # Check for leaked internal variable names, cluster IDs, or truncated placeholders
    leaked = [tok for tok in INTERNAL_JARGON_TOKENS if tok in markdown_text]
    if leaked:
        errors.append(f"周报正文中混入了内部工程术语或未展开占位：{', '.join(leaked[:4])}")
    if re.search(r"\bC0[1-9]\b|\bC1[0-4]\b", markdown_text):
        warnings.append("周报正文中出现了机器聚类编号（如 C01/C08），建议使用可读中文话题名")

    # Check structural completeness (not truncated mid-sentence or mid-markdown)
    if non_empty_lines:
        last_line = non_empty_lines[-1]
        if last_line.endswith(("｜", "|", "：", ":", "、", "，", "-")):
            errors.append("周报末尾疑似输出截断（以分隔符结尾）")
        if last_line.count("[") > last_line.count("]") or (last_line.count("**") % 2 == 1):
            errors.append("周报末尾出现未闭合的 Markdown 链接或加粗语法（疑似输出截断）")
    if "## 三、" not in markdown_text and "## 3" not in markdown_text:
        errors.append("周报缺少第三部分（Hugging Face 社区热榜）")
    if len(analysis.hf_highlights) >= 10 and "#10" not in markdown_text:
        errors.append("周报第三部分 HF 社区热榜未完整覆盖至 #10（疑似输出截断）")

    if len(markdown_text.strip()) < 300:
        warnings.append("周报内容偏短（少于 300 字），请检查上游采集数据是否为空")
    if len(markdown_text) > 16000:
        warnings.append(f"周报字数偏长（{len(markdown_text)} 字），公众号阅读体验可能下降")

    return WeeklyReportLintResult(
        ok=len(errors) == 0,
        warnings=warnings,
        errors=errors,
        cited_arxiv_ids=cited_ids,
        char_count=len(markdown_text),
    )
