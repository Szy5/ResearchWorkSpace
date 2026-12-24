from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Literal

from paper_wiki.core import progress
from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.agent.loop import PaperAgentLoop
from paper_wiki.ingestion.llm_client import LLMClient
from paper_wiki.publishing.cover_generator import default_wechat_title, generate_wechat_cover
from paper_wiki.publishing.cursor_render import render_markdown_html
from paper_wiki.publishing.markdown_renderer import render_markdown_for_wechat
from paper_wiki.publishing.wechat_client import WeChatClient
from paper_wiki.publishing.wechat_limits import DIGEST_LIMIT, fit_wechat_length
from paper_wiki.publishing.wechat_publisher import publish_html_file_to_wechat
from paper_wiki.radar.agent_reporter import RadarAgentReporter
from paper_wiki.radar.analyzer import build_weekly_analysis, spotlight_arxiv_ids
from paper_wiki.radar.charts import render_weekly_charts
from paper_wiki.radar.exceptions import RadarError, RadarReportError
from paper_wiki.radar.harvester import (
    enrich_with_openalex,
    harvest_arxiv_week,
    harvest_hf_week,
    mark_existing_library_papers,
    match_watchlist,
    merge_hf_signals,
    parse_categories,
)
from paper_wiki.radar.models import (
    RadarWeekSummary,
    WeeklyHarvestResult,
    WeeklyPublishResult,
    WeeklyRadarReportResult,
    WeeklyReportLintResult,
)
from paper_wiki.radar.referee import evaluate_weekly_papers_with_jev, select_jev_candidates
from paper_wiki.radar.reporter import (
    compose_weekly_report_markdown,
    generate_tracked_paper_briefs,
    lint_weekly_report,
)
from paper_wiki.radar.sandbox import export_week_workspace
from paper_wiki.radar.store import RadarStore, previous_week_ids, resolve_week_window
from paper_wiki.radar.verifier import verify_papers_via_arxiv_html
from paper_wiki.radar.watchlist import load_watchlist, save_watchlist

logger = logging.getLogger(__name__)


def init_watchlist(settings: Settings | None = None, *, overwrite: bool = False) -> Path:
    """Create or inspect KnowledgeBase/artifacts/.radar/watchlist.yaml."""
    settings = settings or get_settings()
    radar_dir = settings.resolved_radar_dir()
    path = radar_dir / "watchlist.yaml"
    if path.is_file() and not overwrite:
        return path
    watchlist = load_watchlist(radar_dir, ensure_file=False)
    return save_watchlist(watchlist, radar_dir)


def harvest_week(
    *,
    week_id: str | None = None,
    categories: str | list[str] | None = None,
    enable_openalex: bool | None = None,
    enable_hf: bool = True,
    verify_disambiguation: bool = True,
    settings: Settings | None = None,
    today: date | None = None,
) -> WeeklyHarvestResult:
    """Deterministically harvest one ISO week of arXiv + HF Daily + OpenAlex metadata."""
    settings = settings or get_settings()
    resolved_week, start_date, end_date = resolve_week_window(week_id, today=today)
    cats = parse_categories(categories if categories is not None else settings.radar_categories)

    store = RadarStore(settings.resolved_radar_dir())
    watchlist = load_watchlist(settings.resolved_radar_dir(), ensure_file=True)
    warnings: list[str] = []

    with progress.step("radar_arxiv", f"拉取 {resolved_week} arXiv 全量元数据", external="arXiv API"):
        papers = harvest_arxiv_week(
            cats,
            start_date,
            end_date,
            week_id=resolved_week,
            settings=settings,
        )

    hf_matched = 0
    if enable_hf:
        with progress.step("radar_hf", "聚合本周 Hugging Face Daily 热榜", external="HF API"):
            hf_map, hf_warnings = harvest_hf_week(start_date, end_date, settings=settings)
            warnings.extend(hf_warnings)
            papers, hf_matched = merge_hf_signals(papers, hf_map, week_id=resolved_week)

    openalex_enriched = 0
    use_openalex = settings.radar_openalex_enabled if enable_openalex is None else enable_openalex
    if use_openalex and papers:
        with progress.step("radar_openalex", "OpenAlex 批量补全作者机构", external="OpenAlex API"):
            oa_settings = settings.model_copy(update={"radar_openalex_enabled": True})
            papers, openalex_enriched, oa_warnings = enrich_with_openalex(papers, settings=oa_settings)
            warnings.extend(oa_warnings)

    papers = match_watchlist(papers, watchlist)

    # Disambiguate high-collision PI hits via lightweight arXiv HTML header check when affiliation is missing
    if verify_disambiguation:
        pending_ids = [p.arxiv_id for p in papers if p.disambiguation_pending]
        if pending_ids:
            with progress.step("radar_disambiguate", f"核验 {len(pending_ids)} 篇同名学者单位", external="arXiv HTML"):
                papers, _ = verify_papers_via_arxiv_html(papers, pending_ids, settings=settings, limit=min(20, len(pending_ids)))
                papers = match_watchlist(papers, watchlist)

    papers = mark_existing_library_papers(papers, settings)
    papers_path = store.save_week_papers(resolved_week, start_date, end_date, cats, papers)

    return WeeklyHarvestResult(
        week_id=resolved_week,
        start_date=start_date,
        end_date=end_date,
        categories=cats,
        total_papers=len(papers),
        hf_matched_count=hf_matched,
        openalex_enriched_count=openalex_enriched,
        industry_hit_count=sum(1 for p in papers if p.matched_industry_labs),
        academic_hit_count=sum(1 for p in papers if p.matched_academic_groups),
        papers_path=papers_path,
        warnings=warnings,
    )


def analyze_week(
    *,
    week_id: str | None = None,
    mode: Literal["agent", "workflow"] = "agent",
    use_jev: bool = True,
    use_html_verify: bool = True,
    use_llm: bool = True,
    use_cached_embeddings: bool = True,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    agent_loop: PaperAgentLoop | None = None,
    today: date | None = None,
) -> WeeklyRadarReportResult:
    """Run L1 stats, Louvain clustering, Jev referee, HTML verification, charts, and report generation."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id, today=today)
    store = RadarStore(settings.resolved_radar_dir())
    watchlist = load_watchlist(settings.resolved_radar_dir(), ensure_file=True)

    start_date, end_date, categories, papers = store.load_week_papers(resolved_week)
    prev_ids = previous_week_ids(resolved_week, 7)
    historical = store.load_historical_papers(prev_ids)

    # Re-apply current watchlist rules in case user edited watchlist.yaml after harvest
    papers = match_watchlist(papers, watchlist)
    papers = mark_existing_library_papers(papers, settings)

    # First pass clustering so Jev candidate recall can include cluster centroid representatives
    papers, preliminary_analysis = build_weekly_analysis(
        week_id=resolved_week,
        start_date=start_date,
        end_date=end_date,
        categories=categories,
        papers=papers,
        watchlist=watchlist,
        historical_by_week=historical,
        ordered_prev_week_ids=prev_ids,
        settings=settings,
        use_cached_embeddings=use_cached_embeddings,
    )

    rep_ids = [aid for cluster in preliminary_analysis.clusters for aid in cluster.representative_ids]
    jev_candidates = select_jev_candidates(
        papers,
        max_candidates=settings.radar_max_jev_candidates,
        cluster_representative_ids=rep_ids,
    )
    jev_count = 0
    if use_jev:
        with progress.step("radar_jev", f"Jev 学术裁判评估 {len(jev_candidates)} 篇候选", external="TypeSafe Jev"):
            papers, jev_count = evaluate_weekly_papers_with_jev(
                papers,
                watchlist,
                settings=settings,
                candidate_ids=jev_candidates,
                enabled=True,
            )

    # Rebuild analysis with Jev scores so Part 2 & Part 3 rankings reflect calibrated quality
    papers, analysis = build_weekly_analysis(
        week_id=resolved_week,
        start_date=start_date,
        end_date=end_date,
        categories=categories,
        papers=papers,
        watchlist=watchlist,
        historical_by_week=historical,
        ordered_prev_week_ids=prev_ids,
        jev_evaluated_count=jev_count,
        settings=settings,
        use_cached_embeddings=use_cached_embeddings,
    )

    # Lightweight HTML verification ONLY on final spotlight papers (~15-25 papers)
    html_verified_count = 0
    if use_html_verify:
        targets = spotlight_arxiv_ids(analysis)
        if targets:
            with progress.step(
                "radar_verify",
                f"轻量正文验真 Top {min(len(targets), settings.radar_html_verify_limit)} 篇",
                external="arXiv HTML",
            ):
                papers, html_verified_count = verify_papers_via_arxiv_html(papers, targets, settings=settings)
                if html_verified_count > 0:
                    papers = match_watchlist(papers, watchlist)
                    papers, analysis = build_weekly_analysis(
                        week_id=resolved_week,
                        start_date=start_date,
                        end_date=end_date,
                        categories=categories,
                        papers=papers,
                        watchlist=watchlist,
                        historical_by_week=historical,
                        ordered_prev_week_ids=prev_ids,
                        jev_evaluated_count=jev_count,
                        html_verified_count=html_verified_count,
                        settings=settings,
                        use_cached_embeddings=use_cached_embeddings,
                    )

    # Reuse previously cached Chinese paper briefs and generate missing ones for all tracked lab/academic/HF papers
    cached_briefs = {}
    try:
        prev_analysis = store.load_analysis(resolved_week)
    except RadarError:
        prev_analysis = None
    if prev_analysis is not None and prev_analysis.paper_briefs:
        cached_briefs = prev_analysis.paper_briefs

    tracked_briefs = dict(cached_briefs)
    if use_llm and (llm_client is not None or (agent_loop is None and (settings.api_key or "").strip())):
        with progress.step("radar_briefs", "为全部追踪实验室与热榜论文生成中文简介", external="LLM"):
            tracked_briefs = generate_tracked_paper_briefs(
                analysis,
                papers,
                settings=settings,
                llm_client=llm_client,
                existing_briefs=cached_briefs,
            )

    # Render high-DPI EoG/FoG Academic Blue charts
    charts_dir = store.charts_dir(resolved_week)
    with progress.step("radar_charts", "按蓝色学术图表规范绘制统计图"):
        chart_paths = render_weekly_charts(analysis, charts_dir)
    week_dir = store.week_dir(resolved_week)
    rel_charts = {key: str(path.relative_to(week_dir)) for key, path in chart_paths.items()}
    analysis = analysis.model_copy(
        update={
            "html_verified_count": html_verified_count,
            "chart_files": rel_charts,
            "paper_briefs": tracked_briefs,
        }
    )

    # Persist updated papers, analysis, and structured AgentLoop workspace folder
    store.save_week_papers(resolved_week, start_date, end_date, categories, papers)
    export_week_workspace(week_dir, analysis, papers)
    analysis_path = store.save_analysis(analysis)

    # Compose 3-part weekly Markdown report via AgentLoop (default) or Workflow mode + lint gate
    used_llm = False
    markdown_text = ""
    if use_llm and mode == "agent" and (agent_loop is not None or (settings.api_key or "").strip()):
        with progress.step("radar_report", "AgentLoop 探索周度数据文件夹并撰写周报", external="LLM Agent"):
            try:
                reporter = RadarAgentReporter(settings=settings, agent_loop=agent_loop)
                agent_out = reporter.generate(week_dir=week_dir, analysis=analysis, papers=papers)
                candidate_md = agent_out.markdown.strip()
                if candidate_md:
                    if agent_out.custom_charts:
                        chart_paths.update(agent_out.custom_charts)
                        rel_charts = {key: str(path.relative_to(week_dir)) for key, path in chart_paths.items()}
                        analysis = analysis.model_copy(update={"chart_files": rel_charts})
                        analysis_path = store.save_analysis(analysis)
                    agent_lint = lint_weekly_report(candidate_md, analysis, papers, report_dir=week_dir)
                    # Reject truncated or severely broken Agent output and gracefully fall back to workflow
                    if any("疑似输出截断" in e or "缺少第三部分" in e for e in agent_lint.errors):
                        logger.warning(
                            "Radar AgentLoop 输出不完整（%s），自动回退至 Workflow 完整成文模式",
                            "; ".join(agent_lint.errors),
                        )
                    else:
                        markdown_text = candidate_md + "\n"
                        used_llm = True
            except Exception as exc:  # noqa: BLE001
                logger.warning("Radar AgentLoop 生成失败，回退至 Workflow 模式：%s", exc)

    if not markdown_text:
        with progress.step("radar_report", "生成三段式前沿周报 Markdown"):
            markdown_text, used_llm = compose_weekly_report_markdown(
                analysis,
                papers,
                settings=settings,
                llm_client=llm_client,
                use_llm=use_llm,
            )

    report_path = store.save_report(resolved_week, markdown_text)
    lint = lint_weekly_report(markdown_text, analysis, papers, report_dir=week_dir)

    return WeeklyRadarReportResult(
        week_id=resolved_week,
        analysis_path=analysis_path,
        report_path=report_path,
        chart_paths=chart_paths,
        used_llm=used_llm,
        used_jev=jev_count > 0,
        lint=lint,
    )


def run_weekly_radar(
    *,
    week_id: str | None = None,
    categories: str | list[str] | None = None,
    mode: Literal["agent", "workflow"] = "agent",
    backfill_weeks: int = 1,
    enable_openalex: bool | None = None,
    enable_hf: bool = True,
    use_jev: bool = True,
    use_html_verify: bool = True,
    use_llm: bool = True,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    agent_loop: PaperAgentLoop | None = None,
    today: date | None = None,
) -> tuple[WeeklyHarvestResult, WeeklyRadarReportResult]:
    """End-to-end weekly radar run (optionally backfilling prior baseline weeks first)."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id, today=today)

    if backfill_weeks > 1:
        for hist_week in reversed(previous_week_ids(resolved_week, backfill_weeks - 1)):
            logger.info("回溯采集基线周次：%s", hist_week)
            harvest_week(
                week_id=hist_week,
                categories=categories,
                enable_openalex=enable_openalex,
                enable_hf=enable_hf,
                verify_disambiguation=False,
                settings=settings,
            )

    harvest_res = harvest_week(
        week_id=resolved_week,
        categories=categories,
        enable_openalex=enable_openalex,
        enable_hf=enable_hf,
        settings=settings,
        today=today,
    )
    report_res = analyze_week(
        week_id=resolved_week,
        mode=mode,
        use_jev=use_jev,
        use_html_verify=use_html_verify,
        use_llm=use_llm,
        settings=settings,
        llm_client=llm_client,
        agent_loop=agent_loop,
        today=today,
    )
    return harvest_res, report_res


def _wechat_package_path(week_dir: Path) -> Path:
    return week_dir / "wechat_package.json"


def load_weekly_wechat_package(week_id: str, settings: Settings | None = None) -> dict[str, Any] | None:
    """Load persisted WeChat preview/publish metadata for a radar week."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id)
    store = RadarStore(settings.resolved_radar_dir())
    pkg_path = _wechat_package_path(store.week_dir(resolved_week))
    if not pkg_path.is_file():
        return None
    try:
        return json.loads(pkg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_weekly_wechat_package(week_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    path = _wechat_package_path(week_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return payload


def save_weekly_report_markdown(
    week_id: str,
    markdown_text: str,
    *,
    settings: Settings | None = None,
) -> tuple[Path, WeeklyReportLintResult]:
    """Persist user-edited weekly_report.md and return fresh lint results."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id)
    store = RadarStore(settings.resolved_radar_dir())
    report_path = store.save_report(resolved_week, markdown_text)
    analysis = store.load_analysis(resolved_week)
    _, _, _, papers = store.load_week_papers(resolved_week)
    lint = lint_weekly_report(markdown_text, analysis, papers, report_dir=store.week_dir(resolved_week))
    return report_path, lint


def prepare_weekly_wechat(
    *,
    week_id: str | None = None,
    renderer: Literal["cursor", "local"] = "cursor",
    theme: str | None = None,
    title: str | None = None,
    author: str | None = None,
    digest: str | None = None,
    settings: Settings | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Render weekly_report.md into WeChat HTML + cover preview package (reusing existing publish stack)."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id, today=today)
    store = RadarStore(settings.resolved_radar_dir())
    report_path = store.report_path(resolved_week)
    if not report_path.is_file():
        raise RadarReportError(
            f"Weekly report not found for {resolved_week}: {report_path}. Run `paper-wiki radar analyze` first."
        )

    markdown_text = report_path.read_text(encoding="utf-8")
    week_dir = store.week_dir(resolved_week)
    resolved_title = default_wechat_title(
        title or _extract_h1_title(markdown_text) or f"论文透镜周报｜{resolved_week} arXiv 前沿雷达"
    )
    resolved_author = author if author is not None else (settings.wechat_author or "论文透镜")
    resolved_digest = fit_wechat_length(
        digest or f"{resolved_week} arXiv 宏观统计、顶级实验室与核心学术组新作、Hugging Face 周榜速览。",
        DIGEST_LIMIT,
    )

    with progress.step("radar_render_html", f"按周刊专属规范排版 HTML（{renderer}）"):
        if renderer == "cursor":
            html_path = render_markdown_html(
                report_path,
                settings,
                theme=theme,
                preferred_name="weekly_report.html",
                prompt_path_override=settings.radar_html_render_prompt_path,
            )
        else:
            rendered = render_markdown_for_wechat(
                markdown_text,
                fallback_title=resolved_title,
                asset_dir=week_dir,
            )
            html_path = week_dir / "weekly_report.html"
            html_path.write_text(rendered.html, encoding="utf-8")

    cover_path = week_dir / "weekly_report_wechat_cover.jpg"
    try:
        generate_wechat_cover(resolved_title, cover_path)
    except OSError:
        cover_path = None  # type: ignore[assignment]

    existing = load_weekly_wechat_package(resolved_week, settings) or {}
    pkg = {
        **existing,
        "week_id": resolved_week,
        "title": resolved_title,
        "author": resolved_author,
        "digest": resolved_digest,
        "renderer": renderer,
        "theme": theme or settings.cursor_render_theme,
        "html_file": html_path.name,
        "cover_file": cover_path.name if cover_path and cover_path.is_file() else None,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }
    return _save_weekly_wechat_package(week_dir, pkg)


def publish_weekly_report(
    *,
    week_id: str | None = None,
    renderer: Literal["cursor", "local"] = "cursor",
    theme: str | None = None,
    title: str | None = None,
    author: str | None = None,
    digest: str | None = None,
    cover_path: Path | None = None,
    thumb_media_id: str | None = None,
    save_rendered: bool = False,
    reuse_existing_html: bool = False,
    settings: Settings | None = None,
    wechat_client: WeChatClient | None = None,
    today: date | None = None,
) -> WeeklyPublishResult:
    """Render weekly_report.md (or reuse prepared HTML) and push a draft to WeChat Official Account."""
    settings = settings or get_settings()
    resolved_week, _, _ = resolve_week_window(week_id, today=today)
    store = RadarStore(settings.resolved_radar_dir())
    week_dir = store.week_dir(resolved_week)
    existing_html = week_dir / "weekly_report.html"
    pkg = load_weekly_wechat_package(resolved_week, settings) or {}

    if not (reuse_existing_html and existing_html.is_file()):
        pkg = prepare_weekly_wechat(
            week_id=resolved_week,
            renderer=renderer,
            theme=theme,
            title=title or pkg.get("title"),
            author=author if author is not None else pkg.get("author"),
            digest=digest or pkg.get("digest"),
            settings=settings,
            today=today,
        )

    html_path = week_dir / str(pkg.get("html_file") or "weekly_report.html")
    resolved_title = title or str(pkg.get("title") or f"论文透镜周报｜{resolved_week} arXiv 前沿雷达")
    resolved_author = author if author is not None else pkg.get("author")
    resolved_digest = digest or pkg.get("digest")
    resolved_cover = cover_path
    if resolved_cover is None and pkg.get("cover_file"):
        candidate_cover = week_dir / str(pkg["cover_file"])
        if candidate_cover.is_file():
            resolved_cover = candidate_cover

    draft = publish_html_file_to_wechat(
        settings,
        html_path=html_path,
        slug=f"radar-{resolved_week}",
        title=resolved_title,
        author=resolved_author,
        digest=resolved_digest,
        cover_path=resolved_cover,
        thumb_media_id=thumb_media_id,
        save_rendered=save_rendered,
        client=wechat_client,
    )
    _save_weekly_wechat_package(
        week_dir,
        {
            **pkg,
            "title": draft.title,
            "author": resolved_author,
            "digest": resolved_digest,
            "last_media_id": draft.media_id,
            "uploaded_image_count": draft.uploaded_image_count,
            "published_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return WeeklyPublishResult(
        week_id=resolved_week,
        title=draft.title,
        html_path=draft.html_path,
        media_id=draft.media_id,
        thumb_media_id=draft.thumb_media_id,
        uploaded_image_count=draft.uploaded_image_count,
        rendered_html_path=draft.rendered_html_path,
    )


def list_weeks(settings: Settings | None = None) -> list[RadarWeekSummary]:
    settings = settings or get_settings()
    store = RadarStore(settings.resolved_radar_dir())
    return store.list_weeks()


def _extract_h1_title(markdown_text: str) -> str:
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""
