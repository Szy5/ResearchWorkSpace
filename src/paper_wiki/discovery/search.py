from __future__ import annotations

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery.models import FetchResult, SearchCandidate
from paper_wiki.discovery.sources import arxiv_source, hf_daily_source


def search(
    query: str,
    start_year: int,
    end_year: int,
    max_results: int | None = None,
    *,
    settings: Settings | None = None,
) -> list[SearchCandidate]:
    """根据关键词检索 arXiv 论文。"""
    settings = settings or get_settings()
    return arxiv_source.search_by_query(
        query,
        start_year,
        end_year,
        max_results or settings.search_max_results,
        settings=settings,
    )


def fetch(
    arxiv_id: str,
    *,
    and_ingest: bool = False,
    overwrite: bool = False,
    mode: str | None = None,
    settings: Settings | None = None,
) -> FetchResult:
    """下载 arXiv 论文源码并提取主文件，可选立即运行 Layer1 ingest。"""
    settings = settings or get_settings()
    result = arxiv_source.fetch(arxiv_id, settings=settings, overwrite=overwrite)
    if and_ingest:
        from paper_wiki.ingestion.pipeline import IngestPipeline

        IngestPipeline(settings=settings).run(result.slug, overwrite=overwrite, mode=mode)
    return result


def lookup_arxiv(arxiv_id: str, *, settings: Settings | None = None) -> SearchCandidate:
    """按 arXiv ID 快速拉取单篇论文元数据，供入口粘贴即时预览。"""
    settings = settings or get_settings()
    return arxiv_source.lookup_by_id(arxiv_id, settings=settings)


def daily_candidates(
    category_query: str,
    max_results: int = 200,
    *,
    settings: Settings | None = None,
) -> list[SearchCandidate]:
    """根据分类查询 arXiv 每日候选论文。"""
    settings = settings or get_settings()
    return arxiv_source.daily_candidates(category_query, max_results=max_results, settings=settings)


def hf_daily_candidates(
    *,
    target_date: str | None = None,
    limit: int = 50,
    settings: Settings | None = None,
) -> list[SearchCandidate]:
    """拉取 Hugging Face Daily Papers 社区精选与热度数据。"""
    settings = settings or get_settings()
    return hf_daily_source.fetch_hf_daily_papers(target_date=target_date, limit=limit, settings=settings)
