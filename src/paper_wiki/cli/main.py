from __future__ import annotations

import logging
from pathlib import Path

import typer
from rich import print

from paper_wiki.assets.builder import PaperAssetsBuilder
from paper_wiki.assets.models import AssetsManifest
from paper_wiki.core.config import get_settings
from paper_wiki.core.logging import configure_logging
from paper_wiki.discovery import recommend as recommend_service
from paper_wiki.discovery import search as discovery_search
from paper_wiki.discovery.exceptions import DiscoveryError, RecommendError
from paper_wiki.ingestion.agent.summary_agent import DEFAULT_AGENT_SUMMARY_PROMPT
from paper_wiki.ingestion.generators.summary_generator import DEFAULT_SUMMARY_PROMPT
from paper_wiki.ingestion.latex_parser import LaTeXParser
from paper_wiki.ingestion.pipeline import INGEST_MODES, IngestPipeline, TARGET_ALIASES
from paper_wiki.ingestion.prior_works_backfill import repair_library_prior_works
from paper_wiki.publishing.cursor_render import render_blog_html
from paper_wiki.publishing.exceptions import PublishingError
from paper_wiki.publishing.models import WeChatDraftOptions
from paper_wiki.publishing.wechat_publisher import publish_artifact_html_to_wechat
from paper_wiki.radar import service as radar_service
from paper_wiki.radar.exceptions import RadarError
from paper_wiki.radar.watchlist import load_watchlist as load_radar_watchlist
from paper_wiki.web.services.paper_repository import PaperRepository

app = typer.Typer(help="Paper-Wiki Layer0/Layer1 tools.")
lineage_app = typer.Typer(help="Paper-Wiki lightweight NetworkX lineage & prior-works repair tools.")
publish_app = typer.Typer(help="Publish generated artifacts to external channels.")
recommend_app = typer.Typer(help="Paper-Wiki discovery recommendation tools.")
radar_app = typer.Typer(help="Paper-Wiki weekly arXiv frontier radar & digest tools.")
logger = logging.getLogger(__name__)

SEMANTIC_ARTIFACT_FILES = {
    "summary": "summary.md",
    "prior_works": "prior_works.json",
    "sci_pattern": "sci_pattern.json",
}
LAYER1_ARTIFACT_FILES = ("manifest.json", *SEMANTIC_ARTIFACT_FILES.values())
ASSET_CONTRACT_FILES = (
    "manifest.json",
    "assets/paper.md",
    "assets/sections.json",
    "assets/figures/manifest.json",
    "assets/references.json",
)


def _is_raw_paper_dir(path: Path) -> bool:
    return path.is_dir() and not path.name.startswith(".") and any(path.rglob("*.tex"))


def _normalize_only_targets(only: list[str] | None) -> tuple[str, ...] | None:
    if not only:
        return None
    targets: list[str] = []
    for raw_target in only:
        target = TARGET_ALIASES.get(raw_target.strip().lower())
        if target is None:
            allowed = ", ".join(sorted(TARGET_ALIASES))
            raise ValueError(f"Unknown semantic artifact target: {raw_target}. Allowed values: {allowed}")
        if target not in targets:
            targets.append(target)
    return tuple(targets)


def _has_complete_layer1_artifacts(artifacts_dir: Path, slug: str, *, only: list[str] | None = None) -> bool:
    artifact_dir = artifacts_dir / slug
    targets = _normalize_only_targets(only)
    selected_artifact_files = (
        [SEMANTIC_ARTIFACT_FILES[target] for target in targets]
        if targets
        else list(SEMANTIC_ARTIFACT_FILES.values())
    )
    required_files = ["manifest.json", *selected_artifact_files]
    return all((artifact_dir / filename).exists() for filename in required_files)


def _has_complete_assets(artifacts_dir: Path, slug: str) -> bool:
    artifact_dir = artifacts_dir / slug
    return all((artifact_dir / filename).exists() for filename in ASSET_CONTRACT_FILES)


def discover_pending_slugs(
    raw_dir: Path,
    artifacts_dir: Path,
    *,
    overwrite: bool = False,
    only: list[str] | None = None,
) -> list[str]:
    """发现 raw/ 下需要生成 Layer1 语义产物的论文目录。"""
    if not raw_dir.exists():
        raise FileNotFoundError(f"raw directory does not exist: {raw_dir}")

    slugs: list[str] = []
    for paper_dir in sorted(raw_dir.iterdir(), key=lambda path: path.name):
        if not _is_raw_paper_dir(paper_dir):
            continue
        if overwrite or not _has_complete_layer1_artifacts(artifacts_dir, paper_dir.name, only=only):
            slugs.append(paper_dir.name)
    return slugs


def discover_reviewed_slugs(artifacts_dir: Path) -> list[str]:
    """扫描 artifacts/ 下 meta_reviewed 且 prior_works_reviewed 均为真的论文目录。"""
    if not artifacts_dir.exists():
        raise FileNotFoundError(f"artifacts directory does not exist: {artifacts_dir}")

    slugs: list[str] = []
    for artifact_dir in sorted(artifacts_dir.iterdir(), key=lambda path: path.name):
        if not artifact_dir.is_dir() or artifact_dir.name.startswith("."):
            continue
        manifest_path = artifact_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = AssetsManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        if manifest.paper.meta_reviewed and manifest.paper.prior_works_reviewed:
            slugs.append(artifact_dir.name)
    return slugs


def _normalize_ingest_mode(mode: str) -> str:
    normalized = mode.strip().lower()
    if normalized not in INGEST_MODES:
        allowed = ", ".join(INGEST_MODES)
        raise ValueError(f"Unknown ingest mode: {mode}. Allowed values: {allowed}")
    return normalized


def _run_ingest_for_slugs(
    slugs: list[str],
    *,
    overwrite: bool,
    verbose: bool,
    summary_prompt: str | None,
    prior_works_prompt: str | None,
    sci_pattern_prompt: str | None,
    only: list[str] | None,
    mode: str | None = None,
) -> None:
    if not slugs:
        print("[yellow]No pending raw papers found.[/yellow]")
        return

    normalized_mode = _normalize_ingest_mode(mode) if mode is not None else None
    if summary_prompt is not None:
        effective_summary_prompt: str | None = summary_prompt
    elif normalized_mode == "agent":
        effective_summary_prompt = DEFAULT_AGENT_SUMMARY_PROMPT
    elif normalized_mode == "workflow":
        effective_summary_prompt = DEFAULT_SUMMARY_PROMPT
    else:
        effective_summary_prompt = None

    try:
        pipeline = IngestPipeline()
    except Exception as exc:
        logger.exception("ingest 初始化失败") if verbose else logger.error("ingest 初始化失败：%s", exc)
        raise typer.Exit(code=1) from exc

    failures: list[str] = []

    for slug in slugs:
        try:
            extra_kwargs = {"mode": normalized_mode} if normalized_mode is not None else {}
            result = pipeline.run(
                slug,
                overwrite=overwrite,
                summary_prompt=effective_summary_prompt,
                prior_works_prompt=prior_works_prompt,
                sci_pattern_prompt=sci_pattern_prompt,
                only=only,
                **extra_kwargs,
            )
            print(f"[green]Generated Layer1 semantic artifacts for {slug}[/green]")
            if manifest_path := getattr(result, "manifest_path", None):
                print(f"- {Path(manifest_path)}")
            generated_paths = getattr(result, "generated_paths", None) or {
                "summary": result.summary_path,
                "prior_works": result.prior_works_path,
                "sci_pattern": result.sci_pattern_path,
            }
            for path in generated_paths.values():
                print(f"- {Path(path)}")
            if agent_stats := getattr(result, "agent_stats", None):
                print(
                    f"- agent: steps={agent_stats.get('steps')}, "
                    f"tool_calls={agent_stats.get('tool_calls')}, "
                    f"prompt_tokens={agent_stats.get('prompt_tokens')}, "
                    f"cached_tokens={agent_stats.get('cached_tokens')}, "
                    f"completion_tokens={agent_stats.get('completion_tokens')}, "
                    f"trace_id={agent_stats.get('trace_id') or 'disabled'}"
                )
        except Exception as exc:
            failures.append(slug)
            if verbose:
                logger.exception("ingest 执行失败：slug=%s", slug)
            else:
                logger.error("ingest 执行失败：slug=%s, error=%s", slug, exc)

    if failures:
        print(
            f"[red]Failed to generate Layer1 semantic artifacts for {len(failures)} slug(s): "
            f"{', '.join(failures)}[/red]"
        )
        raise typer.Exit(code=1)


def _run_assets_for_slugs(slugs: list[str], *, overwrite: bool, verbose: bool) -> None:
    if not slugs:
        print("[yellow]No raw papers provided.[/yellow]")
        return

    try:
        builder = PaperAssetsBuilder()
    except Exception as exc:
        logger.exception("assets 初始化失败") if verbose else logger.error("assets 初始化失败：%s", exc)
        raise typer.Exit(code=1) from exc

    failures: list[str] = []
    for slug in slugs:
        try:
            result = builder.build(slug, overwrite=overwrite)
            print(f"[green]Generated assets for {slug}[/green]")
            print(f"- {Path(result.manifest_path)}")
            print(f"- {Path(result.paper_path)}")
            print(f"- {Path(result.sections_path)}")
            print(f"- {Path(result.figures_manifest_path)}")
            print(f"- {Path(result.references_path)}")
        except Exception as exc:
            failures.append(slug)
            if verbose:
                logger.exception("assets 构建失败：slug=%s", slug)
            else:
                logger.error("assets 构建失败：slug=%s, error=%s", slug, exc)

    if failures:
        print(f"[red]Failed to generate assets for {len(failures)} slug(s): {', '.join(failures)}[/red]")
        raise typer.Exit(code=1)


@app.command()
def parse(slug: str, verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志。")) -> None:
    """解析 raw/{slug} 的 LaTeX，并打印 Layer0 解析摘要。"""
    configure_logging(verbose)
    try:
        settings = get_settings()
        parsed = LaTeXParser(max_chars=settings.max_parse_chars).parse(settings.resolved_raw_dir() / slug)
        # parse 命令不调用 LLM，适合先检查主文件识别、章节命中和 token 规模。
        print(
            {
                "slug": parsed.slug,
                "title": parsed.title,
                "authors": parsed.authors,
                "entry_file": parsed.entry_file,
                "source_files": parsed.source_files,
                "estimated_tokens": parsed.estimated_tokens,
                "matched_sections": parsed.matched_sections,
            }
        )
    except Exception as exc:
        logger.exception("parse 执行失败：slug=%s", slug) if verbose else logger.error("parse 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc


@app.command("assets")
def build_assets(
    slugs: list[str] = typer.Argument(..., help="一个或多个 raw/{slug} 目录名。"),
    overwrite: bool = typer.Option(False, "--overwrite", "-f", help="允许覆盖已有 assets。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """只构建 artifacts/{slug}/ 下的通用 assets，不调用 LLM，不生成语义产物。"""
    configure_logging(verbose)
    _run_assets_for_slugs(slugs, overwrite=overwrite, verbose=verbose)


@app.command()
def ingest(
    slugs: list[str] = typer.Argument(..., help="一个或多个 raw/{slug} 目录名。"),
    overwrite: bool = typer.Option(False, "--overwrite", "-f", help="允许覆盖所选 Layer1 语义产物。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
    only: list[str] | None = typer.Option(
        None,
        "--only",
        help="只生成指定语义产物，可重复传入：summary、prior_works、sci_pattern；也接受 prior-works、pattern。",
    ),
    mode: str | None = typer.Option(
        None,
        "--mode",
        help="精读生成模式：workflow 或 agent；未传时读取 INGEST_MODE（默认 workflow）。",
    ),
    summary_prompt: str | None = typer.Option(
        None,
        "--summary-prompt",
        help="摘要 prompt 文件；workflow 模式默认 paper_summary_v5.py，agent 模式默认 paper_summary_agent_v1.py。",
    ),
    prior_works_prompt: str | None = typer.Option(
        "prior_work_prompt.py",
        "--prior-works-prompt",
        help="前作谱系 prompt 文件，默认 prior_work_prompt.py。",
    ),
    sci_pattern_prompt: str | None = typer.Option(
        "sci_pattern_classify_prompt.py",
        "--sci-pattern-prompt",
        help="科学范式 prompt 文件，默认 sci_pattern_classify_prompt.py。",
    ),
) -> None:
    """
    生成一个或多个 artifacts/{slug}/ 下的独立 Layer1 语义产物。
    """
    configure_logging(verbose)
    try:
        _normalize_only_targets(only)
        if mode is not None:
            _normalize_ingest_mode(mode)
    except ValueError as exc:
        logger.error("%s", exc)
        raise typer.Exit(code=1) from exc
    _run_ingest_for_slugs(
        slugs,
        overwrite=overwrite,
        verbose=verbose,
        summary_prompt=summary_prompt,
        prior_works_prompt=prior_works_prompt,
        sci_pattern_prompt=sci_pattern_prompt,
        only=only,
        mode=mode,
    )


@app.command("ingest-all")
def ingest_all(
    overwrite: bool = typer.Option(False, "--overwrite", "-f", help="重跑 raw/ 下所有论文；默认只处理缺少语义产物的论文。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
    only: list[str] | None = typer.Option(
        None,
        "--only",
        help="只生成指定语义产物，可重复传入：summary、prior_works、sci_pattern；也接受 prior-works、pattern。",
    ),
    mode: str | None = typer.Option(
        None,
        "--mode",
        help="精读生成模式：workflow 或 agent；未传时读取 INGEST_MODE（默认 workflow）。",
    ),
    summary_prompt: str | None = typer.Option(
        None,
        "--summary-prompt",
        help="摘要 prompt 文件；workflow 模式默认 paper_summary_v5.py，agent 模式默认 paper_summary_agent_v1.py。",
    ),
    prior_works_prompt: str | None = typer.Option(
        "prior_work_prompt.py",
        "--prior-works-prompt",
        help="前作谱系 prompt 文件，默认 prior_work_prompt.py。",
    ),
    sci_pattern_prompt: str | None = typer.Option(
        "sci_pattern_classify_prompt.py",
        "--sci-pattern-prompt",
        help="科学范式 prompt 文件，默认 sci_pattern_classify_prompt.py。",
    ),
) -> None:
    """
    扫描 raw/ 下所有论文目录，并为缺少所选语义产物的论文生成 Layer1 产物。
    """
    configure_logging(verbose)
    try:
        _normalize_only_targets(only)
        if mode is not None:
            _normalize_ingest_mode(mode)
        settings = get_settings()
        slugs = discover_pending_slugs(
            settings.resolved_raw_dir(),
            settings.resolved_artifacts_dir(),
            overwrite=overwrite,
            only=only,
        )
    except Exception as exc:
        logger.exception("ingest-all 扫描失败") if verbose else logger.error("ingest-all 扫描失败：%s", exc)
        raise typer.Exit(code=1) from exc

    print(f"[cyan]Found {len(slugs)} raw paper(s) to ingest.[/cyan]")
    _run_ingest_for_slugs(
        slugs,
        overwrite=overwrite,
        verbose=verbose,
        summary_prompt=summary_prompt,
        prior_works_prompt=prior_works_prompt,
        sci_pattern_prompt=sci_pattern_prompt,
        only=only,
        mode=mode,
    )


@app.command("search")
def search_papers(
    query: str = typer.Argument(..., help="arXiv 关键词检索查询。"),
    start_year: int = typer.Option(2020, "--start-year", help="起始年份。"),
    end_year: int = typer.Option(2026, "--end-year", help="结束年份。"),
    max_results: int | None = typer.Option(None, "--max-results", "-n", help="最大返回条数；默认读取 SEARCH_MAX_RESULTS。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """检索 arXiv 候选论文。"""
    configure_logging(verbose)
    try:
        candidates = discovery_search.search(query, start_year, end_year, max_results=max_results)
    except DiscoveryError as exc:
        logger.exception("search 执行失败") if verbose else logger.error("search 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc
    for index, candidate in enumerate(candidates, start=1):
        print(f"[cyan]{index}. {candidate.title}[/cyan]")
        print(f"- arxiv_id: {candidate.arxiv_id}")
        print(f"- year: {candidate.year}")
        print(f"- authors: {', '.join(candidate.authors[:5])}")
        print(f"- url: {candidate.url}")


@app.command("fetch")
def fetch_paper(
    arxiv_id: str = typer.Argument(..., help="arXiv ID，例如 2401.12345。"),
    and_ingest: bool = typer.Option(False, "--and-ingest", help="源码落盘后立即运行 Layer1 ingest。"),
    overwrite: bool = typer.Option(False, "--overwrite", "-f", help="允许覆盖已有 raw/{slug}/。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """下载 arXiv PDF 和 LaTeX 源码到 raw/{slug}/。"""
    configure_logging(verbose)
    try:
        result = discovery_search.fetch(arxiv_id, and_ingest=and_ingest, overwrite=overwrite)
    except DiscoveryError as exc:
        logger.exception("fetch 执行失败：arxiv_id=%s", arxiv_id) if verbose else logger.error(
            "fetch 执行失败：%s",
            exc,
        )
        raise typer.Exit(code=1) from exc
    print("[green]Fetched paper successfully[/green]")
    print(f"- slug: {result.slug}")
    print(f"- raw_dir: {result.raw_dir}")
    print(f"- entry_file: {result.entry_file}")
    print(f"- has_pdf: {result.has_pdf}")
    print(f"- source_file_count: {result.source_file_count}")


@recommend_app.command("run")
def recommend_run(
    max_papers: int | None = typer.Option(None, "--max-papers", "-n", help="推荐 Top K 数量；默认读取 MAX_PAPER_NUM。"),
    arxiv_query: str | None = typer.Option(None, "--arxiv-query", help="覆盖 ARXIV_QUERY 候选池查询。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """生成 artifacts/.recommendations/ 下的每日推荐快照。"""
    configure_logging(verbose)
    try:
        snapshot = recommend_service.run(max_papers=max_papers, arxiv_query=arxiv_query)
    except (DiscoveryError, RecommendError) as exc:
        logger.exception("recommend run 执行失败") if verbose else logger.error("recommend run 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc
    print("[green]Generated recommendations successfully[/green]")
    print(f"- date: {snapshot.date}")
    print(f"- corpus_size: {snapshot.corpus_size}")
    print(f"- candidate_pool_size: {snapshot.candidate_pool_size}")
    print(f"- candidates: {len(snapshot.candidates)}")
    print(f"- degraded: {snapshot.degraded}")


@lineage_app.command("repair")
def lineage_repair(
    dry_run: bool = typer.Option(False, "--dry-run", help="只预览修复统计，不写回 prior_works.json。"),
    online_verify: bool = typer.Option(True, "--online-verify/--no-online-verify", help="批量校验 arXiv ID 真伪并规范化标题。"),
    backfill_titles: bool = typer.Option(False, "--backfill-titles", help="对仍缺少 arXiv ID 的前作按标题在线反查 arXiv。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """批量清洗并核验存量论文库的 prior_works.json（参考文献对齐 + arXiv 真伪校验）。"""
    configure_logging(verbose)
    settings = get_settings()
    stats = repair_library_prior_works(
        settings.resolved_artifacts_dir(),
        settings,
        dry_run=dry_run,
        online_verify_ids=online_verify,
        online_title_backfill=backfill_titles,
    )
    mode = "DRY RUN" if dry_run else "APPLIED"
    print(f"[green]Prior works repair ({mode}) completed[/green]")
    print(f"- papers scanned: {stats.papers_scanned}, modified: {stats.papers_modified}")
    print(f"- entries scanned: {stats.entries_scanned}")
    print(f"- dirty IDs cleaned: {stats.dirty_ids_cleaned}")
    print(f"- aligned to local references.json: {stats.ref_aligned}")
    print(f"- arXiv IDs verified: {stats.ids_verified}")
    print(f"- hallucinated arXiv IDs caught: {stats.hallucinated_ids_caught}")
    print(f"- titles canonicalized: {stats.titles_canonicalized}")
    print(f"- missing IDs backfilled: {stats.ids_backfilled}")


@publish_app.command("render-html")
def render_html(
    slug: str = typer.Argument(..., help="artifacts/{slug} 目录名。"),
    theme: str | None = typer.Option(None, "--theme", help="排版主题；未传时使用 CURSOR_RENDER_THEME 默认值。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """调用本机 Cursor 无头模式，把 artifacts/{slug}/summary.md 排版成公众号 HTML。"""
    configure_logging(verbose)
    try:
        settings = get_settings()
        html_path = render_blog_html(slug, settings, theme=theme)
        PaperRepository(settings).mark_blog_html_generated(slug, html_path.name)
    except PublishingError as exc:
        logger.exception("publish render-html 执行失败：slug=%s", slug) if verbose else logger.error(
            "publish render-html 执行失败：%s",
            exc,
        )
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        logger.exception("publish render-html 未预期失败：slug=%s", slug) if verbose else logger.error(
            "publish render-html 未预期失败：%s",
            exc,
        )
        raise typer.Exit(code=1) from exc

    print("[green]Blog HTML rendered successfully[/green]")
    print(f"- slug: {slug}")
    print(f"- html: {html_path.name}")


@publish_app.command("wechat")
def publish_wechat(
    slug: str = typer.Argument(..., help="artifacts/{slug} 目录名。"),
    html: str = typer.Option(..., "--html", help="artifacts/{slug}/ 下要发布的 HTML 文件名或相对路径。"),
    title: str | None = typer.Option(None, "--title", help="微信公众号草稿标题；未传时使用 HTML 文件名。"),
    author: str | None = typer.Option(None, "--author", help="微信公众号作者；未传时读取 WECHAT_AUTHOR。"),
    digest: str | None = typer.Option(None, "--digest", help="微信公众号摘要。"),
    cover: Path | None = typer.Option(None, "--cover", help="封面图路径；可传 artifact 内相对路径或项目根相对路径。"),
    thumb_media_id: str | None = typer.Option(None, "--thumb-media-id", help="已上传的封面永久素材 media_id。"),
    save_rendered: bool = typer.Option(False, "--save-rendered", help="保存图片 URL 替换后的 HTML 便于排查。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """把 artifacts/{slug}/ 下的 HTML 创建为微信公众号草稿。"""
    configure_logging(verbose)
    try:
        settings = get_settings()
        result = publish_artifact_html_to_wechat(
            settings,
            WeChatDraftOptions(
                slug=slug,
                html_path=html,
                title=title,
                author=author,
                digest=digest,
                cover_path=cover,
                thumb_media_id=thumb_media_id,
                save_rendered=save_rendered,
            ),
        )
    except PublishingError as exc:
        logger.exception("publish wechat 执行失败：slug=%s", slug) if verbose else logger.error(
            "publish wechat 执行失败：%s",
            exc,
        )
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        logger.exception("publish wechat 未预期失败：slug=%s", slug) if verbose else logger.error(
            "publish wechat 未预期失败：%s",
            exc,
        )
        raise typer.Exit(code=1) from exc

    print("[green]Created WeChat draft successfully[/green]")
    print(f"- slug: {result.slug}")
    print(f"- title: {result.title}")
    print(f"- media_id: {result.media_id}")
    print(f"- html: {result.html_path}")
    print(f"- uploaded images: {result.uploaded_image_count}")
    if result.rendered_html_path:
        print(f"- rendered html: {result.rendered_html_path}")


@app.command("web")
def serve_web(
    host: str = typer.Option("127.0.0.1", "--host", help="Web 服务监听地址。"),
    port: int = typer.Option(8000, "--port", help="Web 服务监听端口。"),
    reload: bool = typer.Option(False, "--reload", help="开发模式自动重载。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志。"),
) -> None:
    """启动 Paper-Wiki Web 原型后端。"""
    from paper_wiki.web.middleware import configure_web_logging
    import uvicorn

    configure_web_logging(verbose)
    uvicorn.run("paper_wiki.web.app:app", host=host, port=port, reload=reload)


@radar_app.command("watchlist")
def radar_watchlist(
    init: bool = typer.Option(False, "--init", help="写入默认 watchlist.yaml 到 artifacts/.radar/。"),
    overwrite: bool = typer.Option(False, "--overwrite", help="配合 --init 强制覆盖已有 watchlist.yaml。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志。"),
) -> None:
    """查看或初始化周度前沿雷达的顶级实验室与核心学术组名单。"""
    configure_logging(verbose)
    settings = get_settings()
    if init:
        path = radar_service.init_watchlist(settings, overwrite=overwrite)
        print(f"[green]Watchlist ready:[/green] {path}")
    wl = load_radar_watchlist(settings.resolved_radar_dir(), ensure_file=False)
    print(f"- industry labs: {len(wl.industry_labs)}")
    print(f"- academic PI groups: {len(wl.academic_groups)}")
    print(f"- fixed tracks: {len(wl.tracks)}")


@radar_app.command("harvest")
def radar_harvest(
    week: str | None = typer.Option(None, "--week", help="ISO 周次（如 2026-W50）；默认当前周。"),
    cats: str | None = typer.Option(None, "--cats", help="arXiv 分类（如 cs.AI+cs.CL+cs.LG）；默认读取 RADAR_CATEGORIES。"),
    backfill_weeks: int = typer.Option(1, "--backfill-weeks", min=1, max=12, help="连续回溯拉取的周数（含本周）。"),
    openalex: bool = typer.Option(True, "--openalex/--no-openalex", help="是否调用 OpenAlex 批量补全作者机构。"),
    hf: bool = typer.Option(True, "--hf/--no-hf", help="是否聚合本周 Hugging Face Daily 热榜。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """确定性拉取指定周次的 arXiv 全量元数据、HF 周榜与机构信息（不调用 LLM）。"""
    configure_logging(verbose)
    settings = get_settings()
    try:
        from paper_wiki.radar.store import previous_week_ids, resolve_week_window

        resolved_week, _, _ = resolve_week_window(week)
        weeks_to_run = [*reversed(previous_week_ids(resolved_week, backfill_weeks - 1)), resolved_week]
        for wid in weeks_to_run:
            result = radar_service.harvest_week(
                week_id=wid,
                categories=cats,
                enable_openalex=openalex,
                enable_hf=hf,
                verify_disambiguation=(wid == resolved_week),
                settings=settings,
            )
            print(f"[green]Harvested weekly radar data ({result.week_id})[/green]")
            print(f"- range: {result.start_date} ~ {result.end_date}")
            print(f"- categories: {', '.join(result.categories)}")
            print(f"- total papers: {result.total_papers}")
            print(f"- HF matched: {result.hf_matched_count}, OpenAlex enriched: {result.openalex_enriched_count}")
            print(f"- industry lab hits: {result.industry_hit_count}, academic group hits: {result.academic_hit_count}")
            print(f"- saved: {result.papers_path}")
            for warning in result.warnings:
                print(f"[yellow]- warning: {warning}[/yellow]")
    except RadarError as exc:
        logger.exception("radar harvest 执行失败") if verbose else logger.error("radar harvest 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc


@radar_app.command("analyze")
def radar_analyze(
    week: str | None = typer.Option(None, "--week", help="ISO 周次（如 2026-W50）；默认当前周。"),
    mode: str = typer.Option("agent", "--mode", help="周报生成模式：agent（AgentLoop 探索文件夹，默认）或 workflow（分段批处理）。"),
    use_jev: bool = typer.Option(True, "--jev/--no-jev", help="是否调用 Jev System-One 学术裁判打分。"),
    use_html_verify: bool = typer.Option(True, "--html-verify/--no-html-verify", help="是否对入围精选拉取 arXiv HTML 轻量验真。"),
    use_llm: bool = typer.Option(True, "--llm/--no-llm", help="是否调用 LLM 生成大盘解读与中文速览卡片。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """基于已拉取的周度数据执行宏观统计、聚类、出图与三段式周报生成。"""
    configure_logging(verbose)
    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"agent", "workflow"}:
        logger.error("不支持的 mode：%s（可选 agent 或 workflow）", mode)
        raise typer.Exit(code=1)
    settings = get_settings()
    try:
        result = radar_service.analyze_week(
            week_id=week,
            mode=normalized_mode,  # type: ignore[arg-type]
            use_jev=use_jev,
            use_html_verify=use_html_verify,
            use_llm=use_llm,
            settings=settings,
        )
    except RadarError as exc:
        logger.exception("radar analyze 执行失败") if verbose else logger.error("radar analyze 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc

    print(f"[green]Analyzed weekly radar ({result.week_id})[/green]")
    print(f"- analysis: {result.analysis_path}")
    print(f"- report: {result.report_path}")
    print(f"- charts: {len(result.chart_paths)}")
    print(f"- used_jev: {result.used_jev}, used_llm: {result.used_llm}")
    print(f"- lint ok: {result.lint.ok} (chars={result.lint.char_count}, cited={len(result.lint.cited_arxiv_ids)})")
    for err in result.lint.errors:
        print(f"[red]- lint error: {err}[/red]")
    for warn in result.lint.warnings:
        print(f"[yellow]- lint warning: {warn}[/yellow]")


@radar_app.command("run")
def radar_run(
    week: str | None = typer.Option(None, "--week", help="ISO 周次（如 2026-W50）；默认当前周。"),
    cats: str | None = typer.Option(None, "--cats", help="arXiv 分类（如 cs.AI+cs.CL+cs.LG）。"),
    mode: str = typer.Option("agent", "--mode", help="周报生成模式：agent（默认）或 workflow。"),
    backfill_weeks: int = typer.Option(1, "--backfill-weeks", min=1, max=12, help="冷启动时可顺便回溯过去 N 周基线。"),
    openalex: bool = typer.Option(True, "--openalex/--no-openalex", help="是否调用 OpenAlex 补全作者机构。"),
    hf: bool = typer.Option(True, "--hf/--no-hf", help="是否聚合 Hugging Face Daily 周榜。"),
    use_jev: bool = typer.Option(True, "--jev/--no-jev", help="是否启用 Jev System-One 学术裁判。"),
    use_html_verify: bool = typer.Option(True, "--html-verify/--no-html-verify", help="是否对精选论文拉取 arXiv HTML 轻量验真。"),
    use_llm: bool = typer.Option(True, "--llm/--no-llm", help="是否使用 LLM 撰写中文周报。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """一键运行完整周度前沿雷达：全量拉取 → 统计聚类 → Jev 裁判 → HTML 验真 → 蓝调出图 → AgentLoop 成文。"""
    configure_logging(verbose)
    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"agent", "workflow"}:
        logger.error("不支持的 mode：%s（可选 agent 或 workflow）", mode)
        raise typer.Exit(code=1)
    settings = get_settings()
    try:
        harvest_res, report_res = radar_service.run_weekly_radar(
            week_id=week,
            categories=cats,
            mode=normalized_mode,  # type: ignore[arg-type]
            backfill_weeks=backfill_weeks,
            enable_openalex=openalex,
            enable_hf=hf,
            use_jev=use_jev,
            use_html_verify=use_html_verify,
            use_llm=use_llm,
            settings=settings,
        )
    except RadarError as exc:
        logger.exception("radar run 执行失败") if verbose else logger.error("radar run 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc

    print(f"[green]Weekly radar completed ({harvest_res.week_id})[/green]")
    print(f"- harvested papers: {harvest_res.total_papers} (industry={harvest_res.industry_hit_count}, academic={harvest_res.academic_hit_count}, hf={harvest_res.hf_matched_count})")
    print(f"- report: {report_res.report_path}")
    print(f"- charts: {len(report_res.chart_paths)}")
    print(f"- lint ok: {report_res.lint.ok}")


@radar_app.command("list")
def radar_list(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志。"),
) -> None:
    """列出本地已归档的历史雷达周次。"""
    configure_logging(verbose)
    weeks = radar_service.list_weeks(get_settings())
    if not weeks:
        print("[yellow]No weekly radar runs found yet. Run `paper-wiki radar run` first.[/yellow]")
        return
    for item in weeks:
        status = "report" if item.has_report else ("analysis" if item.has_analysis else "harvested")
        print(
            f"- {item.week_id} ({item.start_date} ~ {item.end_date}) | "
            f"papers={item.total_papers} | industry={item.industry_hit_count} | "
            f"academic={item.academic_hit_count} | hf={item.hf_hit_count} | status={status}"
        )


@radar_app.command("publish")
def radar_publish(
    week: str | None = typer.Option(None, "--week", help="ISO 周次（如 2026-W50）；默认当前周。"),
    renderer: str = typer.Option("cursor", "--renderer", help="排版渲染器：cursor（论文透镜无头排版）或 local（内置轻量排版）。"),
    theme: str | None = typer.Option(None, "--theme", help="Cursor 排版主题；未传时使用 CURSOR_RENDER_THEME。"),
    title: str | None = typer.Option(None, "--title", help="自定义公众号草稿标题。"),
    author: str | None = typer.Option(None, "--author", help="自定义公众号作者。"),
    digest: str | None = typer.Option(None, "--digest", help="自定义公众号摘要。"),
    cover: Path | None = typer.Option(None, "--cover", help="自定义封面图路径。"),
    thumb_media_id: str | None = typer.Option(None, "--thumb-media-id", help="已上传封面永久素材 media_id。"),
    save_rendered: bool = typer.Option(False, "--save-rendered", help="保存替换图床链接后的 HTML。"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="输出 DEBUG 级别日志和异常堆栈。"),
) -> None:
    """将指定周报渲染为公众号 HTML，上传统计图并创建微信公众号草稿。"""
    configure_logging(verbose)
    normalized_renderer = renderer.strip().lower()
    if normalized_renderer not in {"cursor", "local"}:
        logger.error("不支持的 renderer：%s（可选 cursor 或 local）", renderer)
        raise typer.Exit(code=1)
    try:
        result = radar_service.publish_weekly_report(
            week_id=week,
            renderer=normalized_renderer,  # type: ignore[arg-type]
            theme=theme,
            title=title,
            author=author,
            digest=digest,
            cover_path=cover,
            thumb_media_id=thumb_media_id,
            save_rendered=save_rendered,
            settings=get_settings(),
        )
    except (RadarError, PublishingError) as exc:
        logger.exception("radar publish 执行失败") if verbose else logger.error("radar publish 执行失败：%s", exc)
        raise typer.Exit(code=1) from exc

    print("[green]Published weekly radar draft to WeChat successfully[/green]")
    print(f"- week: {result.week_id}")
    print(f"- title: {result.title}")
    print(f"- media_id: {result.media_id}")
    print(f"- uploaded images: {result.uploaded_image_count}")
    print(f"- html: {result.html_path}")


app.add_typer(publish_app, name="publish")
app.add_typer(lineage_app, name="lineage")
app.add_typer(recommend_app, name="recommend")
app.add_typer(radar_app, name="radar")


if __name__ == "__main__":
    app()
