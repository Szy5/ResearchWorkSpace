from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
import yaml

from paper_wiki.core.config import Settings
from paper_wiki.core.progress import StepSpec
from paper_wiki.radar import service as radar_service
from paper_wiki.radar.charts import format_zh_date_range, zh_entity_label, zh_track_label
from paper_wiki.radar.exceptions import RadarError
from paper_wiki.radar.models import RadarWatchlist
from paper_wiki.radar.store import RadarStore, current_iso_week_id, resolve_week_window
from paper_wiki.radar.verifier import is_valid_paper_code_url
from paper_wiki.radar.watchlist import load_watchlist, save_watchlist, watchlist_path
from paper_wiki.web.dependencies import get_job_manager, get_settings
from paper_wiki.web.schemas.job import JobResponse
from paper_wiki.web.services.job_manager import JobManager

router = APIRouter(prefix="/api/radar", tags=["radar"])

SAFE_PNG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,80}\.png$")


class RadarRunRequest(BaseModel):
    week_id: str | None = None
    categories: str | None = None
    mode: Literal["agent", "workflow"] = "agent"
    backfill_weeks: int = Field(default=1, ge=1, le=8)
    enable_openalex: bool = True
    enable_hf: bool = True
    use_jev: bool = True
    use_html_verify: bool = True
    use_llm: bool = True
    harvest: bool = True


class RadarReportSaveRequest(BaseModel):
    markdown: str


class RadarWatchlistSaveRequest(BaseModel):
    yaml_content: str


class RadarWeChatPrepareRequest(BaseModel):
    renderer: Literal["cursor", "local"] = "cursor"
    theme: str | None = None
    title: str | None = None
    author: str | None = None
    digest: str | None = None


class RadarWeChatPublishRequest(BaseModel):
    renderer: Literal["cursor", "local"] = "cursor"
    theme: str | None = None
    title: str | None = None
    author: str | None = None
    digest: str | None = None
    reuse_existing_html: bool = True


@router.get("/weeks")
def get_radar_weeks(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    weeks = radar_service.list_weeks(settings)
    return {
        "default_week": current_iso_week_id(),
        "default_categories": settings.radar_categories,
        "weeks": [
            {
                **item.model_dump(mode="json"),
                "date_range_zh": format_zh_date_range(item.start_date, item.end_date),
            }
            for item in weeks
        ],
    }


@router.get("/weeks/{week_id}")
def get_radar_week_detail(week_id: str, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    try:
        resolved_week, _, _ = resolve_week_window(week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    store = RadarStore(settings.resolved_radar_dir())
    try:
        start_d, end_d, categories, papers = store.load_week_papers(resolved_week)
    except RadarError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    analysis = None
    try:
        analysis = store.load_analysis(resolved_week)
    except RadarError:
        analysis = None

    report_path = store.report_path(resolved_week)
    report_markdown = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    wechat_pkg = radar_service.load_weekly_wechat_package(resolved_week, settings)
    html_file = store.week_dir(resolved_week) / str((wechat_pkg or {}).get("html_file") or "weekly_report.html")

    charts: dict[str, str] = {}
    if analysis is not None:
        for key, rel in analysis.chart_files.items():
            fname = Path(rel).name
            if SAFE_PNG_RE.fullmatch(fname) and (store.charts_dir(resolved_week) / fname).is_file():
                charts[key] = f"/api/radar/weeks/{resolved_week}/charts/{fname}"

    briefs_map = analysis.paper_briefs if analysis is not None else {}

    def _brief_text(arxiv_id: str) -> tuple[str, str, str]:
        brief = briefs_map.get(arxiv_id)
        if brief is None:
            return "", "", ""
        summary = brief.summary_zh.strip()
        if not summary:
            summary = " ".join(
                part.strip()
                for part in (brief.what_it_does, brief.key_result, brief.limitation)
                if part and part.strip()
            )
        return brief.title_zh.strip(), summary, brief.tag.strip()

    papers_by_id: dict[str, dict[str, Any]] = {}
    for p in papers:
        zh_title, zh_summary, brief_tag = _brief_text(p.arxiv_id)
        valid_codes = [u for u in p.code_urls if is_valid_paper_code_url(u)]
        papers_by_id[p.arxiv_id] = {
            "arxiv_id": p.arxiv_id,
            "title": p.title,
            "title_zh": zh_title,
            "summary_zh": zh_summary,
            "brief_tag": brief_tag,
            "url": p.url,
            "authors": p.authors[:6],
            "primary_category": p.primary_category,
            "categories": p.categories,
            "track": p.track,
            "track_zh": zh_track_label(p.track),
            "paper_type": p.paper_type,
            "hf_upvotes": p.hf_upvotes,
            "hf_comments": p.hf_comments,
            "hf_organization": p.hf_organization,
            "github_stars": p.github_stars,
            "code_urls": valid_codes,
            "model_urls": p.model_urls,
            "accepted_venue": p.accepted_venue,
            "matched_industry_labs": p.matched_industry_labs,
            "matched_academic_groups": p.matched_academic_groups,
            "matched_pis": p.matched_pis,
            "jev_quality": p.jev_quality,
            "jev_must_read": p.jev_must_read,
            "composite_score": p.composite_score,
            "in_library": p.in_library,
            "abstract": p.abstract,
        }

    hf_top_ids = [
        p.arxiv_id
        for p in sorted(
            (p for p in papers if p.hf_upvotes > 0),
            key=lambda p: (p.hf_upvotes, p.composite_score, p.arxiv_id),
            reverse=True,
        )[:30]
    ]

    analysis_dump: dict[str, Any] | None = None
    if analysis is not None:
        analysis_dump = analysis.model_dump(mode="json")
        for grp in analysis_dump.get("industry_groups", []):
            grp["display_name"] = zh_entity_label(grp["entity_id"], grp["entity_name"])
        for grp in analysis_dump.get("academic_groups", []):
            grp["display_name"] = zh_entity_label(grp["entity_id"], grp["entity_name"])

    return {
        "week_id": resolved_week,
        "date_range_zh": format_zh_date_range(start_d, end_d),
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "categories": categories,
        "total_papers": len(papers),
        "analysis": analysis_dump,
        "charts": charts,
        "papers_by_id": papers_by_id,
        "hf_top_ids": hf_top_ids,
        "report_markdown": report_markdown,
        "has_html": html_file.is_file(),
        "wechat_package": wechat_pkg,
    }


@router.get("/weeks/{week_id}/charts/{filename}")
def get_radar_chart(week_id: str, filename: str, settings: Settings = Depends(get_settings)) -> FileResponse:
    try:
        resolved_week, _, _ = resolve_week_window(week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not SAFE_PNG_RE.fullmatch(filename):
        raise HTTPException(status_code=400, detail="Invalid chart filename")
    store = RadarStore(settings.resolved_radar_dir())
    chart_path = (store.charts_dir(resolved_week) / filename).resolve()
    if not chart_path.is_relative_to(store.charts_dir(resolved_week).resolve()) or not chart_path.is_file():
        raise HTTPException(status_code=404, detail="Chart not found")
    return FileResponse(chart_path, media_type="image/png")


@router.get("/weeks/{week_id}/html", response_class=HTMLResponse)
def get_radar_html_preview(week_id: str, settings: Settings = Depends(get_settings)) -> HTMLResponse:
    try:
        resolved_week, _, _ = resolve_week_window(week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store = RadarStore(settings.resolved_radar_dir())
    pkg = radar_service.load_weekly_wechat_package(resolved_week, settings) or {}
    html_path = store.week_dir(resolved_week) / str(pkg.get("html_file") or "weekly_report.html")
    if not html_path.is_file():
        raise HTTPException(status_code=404, detail="Rendered HTML preview not found")
    html = html_path.read_text(encoding="utf-8")
    # Rewrite relative charts/*.png to API URLs for clean iframe preview
    html = re.sub(
        r'src=["\'](?:\./)?charts/([a-zA-Z0-9._-]+\.png)["\']',
        rf'src="/api/radar/weeks/{resolved_week}/charts/\1"',
        html,
    )
    return HTMLResponse(content=html)


@router.get("/watchlist")
def get_radar_watchlist(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    radar_dir = settings.resolved_radar_dir()
    wl = load_watchlist(radar_dir, ensure_file=True)
    path = watchlist_path(radar_dir)
    return {
        "path": str(path),
        "yaml_content": path.read_text(encoding="utf-8"),
        "industry_lab_count": len(wl.industry_labs),
        "academic_group_count": len(wl.academic_groups),
        "track_count": len(wl.tracks),
    }


@router.put("/watchlist")
def update_radar_watchlist(
    payload: RadarWatchlistSaveRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(payload.yaml_content) or {}
        validated = RadarWatchlist.model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"watchlist.yaml 校验失败：{exc}") from exc
    path = save_watchlist(validated, settings.resolved_radar_dir())
    return {
        "path": str(path),
        "yaml_content": path.read_text(encoding="utf-8"),
        "industry_lab_count": len(validated.industry_labs),
        "academic_group_count": len(validated.academic_groups),
        "track_count": len(validated.tracks),
    }


@router.put("/weeks/{week_id}/report")
def save_radar_report(
    week_id: str,
    payload: RadarReportSaveRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        report_path, lint = radar_service.save_weekly_report_markdown(
            week_id,
            payload.markdown,
            settings=settings,
        )
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "week_id": week_id,
        "report_path": str(report_path),
        "lint": lint.model_dump(mode="json"),
    }


@router.post("/run", response_model=JobResponse, status_code=202)
def run_radar_job(
    payload: RadarRunRequest,
    settings: Settings = Depends(get_settings),
    job_manager: JobManager = Depends(get_job_manager),
) -> JobResponse:
    try:
        resolved_week, _, _ = resolve_week_window(payload.week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    steps: list[StepSpec] = []
    if payload.harvest:
        steps.append(StepSpec("radar_arxiv", f"拉取 {resolved_week} arXiv 全量元数据", external="arXiv API"))
        if payload.enable_hf:
            steps.append(StepSpec("radar_hf", "聚合本周 Hugging Face Daily 热榜", external="HF API"))
        if payload.enable_openalex:
            steps.append(StepSpec("radar_openalex", "OpenAlex 批量补全作者机构", external="OpenAlex API"))
    if payload.use_jev:
        steps.append(StepSpec("radar_jev", "Jev 学术裁判评估候选", external="TypeSafe Jev"))
    if payload.use_html_verify:
        steps.append(StepSpec("radar_verify", "轻量正文验真精选论文", external="arXiv HTML"))
    if payload.use_llm:
        steps.append(StepSpec("radar_briefs", "为全部追踪实验室与热榜论文生成中文简介", external="LLM"))
    steps.append(StepSpec("radar_charts", "按蓝色学术图表规范绘制统计图"))
    steps.append(
        StepSpec(
            "radar_report",
            "AgentLoop 探索周度数据文件夹并撰写周报" if payload.mode == "agent" else "生成三段式前沿周报 Markdown",
            external="LLM Agent" if payload.mode == "agent" else "LLM",
        )
    )

    def task() -> dict[str, Any]:
        if payload.harvest:
            harvest_res, report_res = radar_service.run_weekly_radar(
                week_id=resolved_week,
                categories=payload.categories,
                mode=payload.mode,
                backfill_weeks=payload.backfill_weeks,
                enable_openalex=payload.enable_openalex,
                enable_hf=payload.enable_hf,
                use_jev=payload.use_jev,
                use_html_verify=payload.use_html_verify,
                use_llm=payload.use_llm,
                settings=settings,
            )
            return {
                "week_id": resolved_week,
                "total_papers": harvest_res.total_papers,
                "report_path": str(report_res.report_path),
                "lint_ok": report_res.lint.ok,
            }
        report_res = radar_service.analyze_week(
            week_id=resolved_week,
            mode=payload.mode,
            use_jev=payload.use_jev,
            use_html_verify=payload.use_html_verify,
            use_llm=payload.use_llm,
            settings=settings,
        )
        return {
            "week_id": resolved_week,
            "report_path": str(report_res.report_path),
            "lint_ok": report_res.lint.ok,
        }

    job = job_manager.submit(
        slug=f"radar-{resolved_week}",
        target="radar_run",
        task=task,
        steps=steps,
    )
    return JobResponse.model_validate(job.model_dump())


@router.post("/weeks/{week_id}/prepare-wechat", response_model=JobResponse, status_code=202)
def prepare_radar_wechat_job(
    week_id: str,
    payload: RadarWeChatPrepareRequest,
    settings: Settings = Depends(get_settings),
    job_manager: JobManager = Depends(get_job_manager),
) -> JobResponse:
    try:
        resolved_week, _, _ = resolve_week_window(week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def task() -> dict[str, Any]:
        return radar_service.prepare_weekly_wechat(
            week_id=resolved_week,
            renderer=payload.renderer,
            theme=payload.theme,
            title=payload.title,
            author=payload.author,
            digest=payload.digest,
            settings=settings,
        )

    job = job_manager.submit(
        slug=f"radar-{resolved_week}",
        target="radar_wechat_prepare",
        task=task,
        steps=[StepSpec("radar_render_html", f"排版周报 HTML（{payload.renderer}）")],
    )
    return JobResponse.model_validate(job.model_dump())


@router.post("/weeks/{week_id}/publish-wechat", response_model=JobResponse, status_code=202)
def publish_radar_wechat_job(
    week_id: str,
    payload: RadarWeChatPublishRequest,
    settings: Settings = Depends(get_settings),
    job_manager: JobManager = Depends(get_job_manager),
) -> JobResponse:
    try:
        resolved_week, _, _ = resolve_week_window(week_id)
    except RadarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def task() -> dict[str, Any]:
        result = radar_service.publish_weekly_report(
            week_id=resolved_week,
            renderer=payload.renderer,
            theme=payload.theme,
            title=payload.title,
            author=payload.author,
            digest=payload.digest,
            reuse_existing_html=payload.reuse_existing_html,
            settings=settings,
        )
        return result.model_dump(mode="json")

    job = job_manager.submit(
        slug=f"radar-{resolved_week}",
        target="radar_wechat_publish",
        task=task,
        steps=[
            StepSpec("upload_cover", "上传封面", external="微信 API"),
            StepSpec("upload_images", "上传正文统计图", external="微信 API"),
            StepSpec("create_draft", "创建微信草稿", external="微信 API"),
        ],
    )
    return JobResponse.model_validate(job.model_dump())
