from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from paper_wiki.assets.lint import PaperLintReport
from paper_wiki.assets.reader import AssetsReader
from paper_wiki.core.config import Settings
from paper_wiki.core.progress import StepSpec
from paper_wiki.core.validation import validate_slug
from paper_wiki.discovery import search as discovery_search
from paper_wiki.ingestion.agent.qa_agent import DEFAULT_SESSION_ID, PaperQAAgent
from paper_wiki.ingestion.pipeline import IngestPipeline
from paper_wiki.web.dependencies import (
    get_job_manager,
    get_paper_repository,
    get_pipeline_factory,
    get_qa_agent_factory,
    get_qa_models,
    get_settings,
)
from paper_wiki.web.schemas.discovery import BatchIngestRequest, FetchRequest
from paper_wiki.web.schemas.job import JobResponse
from paper_wiki.web.schemas.paper import (
    BatchReadRequest,
    BatchReviewRequest,
    BatchTagsRequest,
    IngestRequest,
    PaperAskRequest,
    PaperDetail,
    PaperListItem,
    PaperMetaPatch,
    PaperQAHistoryResponse,
    PaperQAModels,
    PriorWorksPatch,
    SourceSnippetResponse,
    SummaryPatch,
)
from paper_wiki.web.services.job_manager import JobManager
from paper_wiki.web.services.paper_repository import PaperRepository
from paper_wiki.web.services.progress_messages import ingest_step_specs
from paper_wiki.web.services.qa_models import QAModelCatalog

router = APIRouter(prefix="/api/papers", tags=["papers"])


@router.get("", response_model=list[PaperListItem])
def list_papers(
    is_read: Annotated[bool | None, Query()] = None,
    reviewed: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    repository: PaperRepository = Depends(get_paper_repository),
) -> list[PaperListItem]:
    return repository.list_papers(is_read=is_read, reviewed=reviewed, query=q)


@router.post("/batch-review", response_model=list[PaperDetail])
def batch_review(
    payload: BatchReviewRequest,
    repository: PaperRepository = Depends(get_paper_repository),
) -> list[PaperDetail]:
    return repository.set_reviewed(payload.slugs, reviewed=payload.reviewed)


@router.post("/batch-read", response_model=list[PaperListItem])
def batch_read(
    payload: BatchReadRequest,
    repository: PaperRepository = Depends(get_paper_repository),
) -> list[PaperListItem]:
    return repository.set_read(payload.slugs, is_read=payload.is_read)


@router.post("/batch-tags", response_model=list[PaperListItem])
def batch_tags(
    payload: BatchTagsRequest,
    repository: PaperRepository = Depends(get_paper_repository),
) -> list[PaperListItem]:
    return repository.change_tags(payload.slugs, add=payload.add, remove=payload.remove)


@router.get("/{slug}", response_model=PaperDetail)
def get_paper(slug: str, repository: PaperRepository = Depends(get_paper_repository)) -> PaperDetail:
    return repository.get_paper(validate_slug(slug))


@router.get("/{slug}/lint", response_model=PaperLintReport)
def get_paper_lint(slug: str, repository: PaperRepository = Depends(get_paper_repository)) -> PaperLintReport:
    return repository.lint_paper_by_slug(validate_slug(slug))


@router.get("/{slug}/source", response_model=SourceSnippetResponse)
def get_paper_source_snippet(
    slug: str,
    path: Annotated[str, Query(min_length=1)],
    start_line: Annotated[int, Query(ge=1)] = 1,
    end_line: Annotated[int | None, Query(ge=1)] = None,
    context_padding: Annotated[int, Query(ge=0, le=30)] = 5,
    repository: PaperRepository = Depends(get_paper_repository),
) -> SourceSnippetResponse:
    return repository.read_source_snippet(
        validate_slug(slug),
        path=path,
        start_line=start_line,
        end_line=end_line,
        context_padding=context_padding,
    )


@router.get("/qa/models", response_model=PaperQAModels)
def list_qa_models(catalog: QAModelCatalog = Depends(get_qa_models)) -> PaperQAModels:
    return catalog.get()


@router.get("/{slug}/qa", response_model=PaperQAHistoryResponse)
def get_paper_qa_history(
    slug: str,
    repository: PaperRepository = Depends(get_paper_repository),
) -> PaperQAHistoryResponse:
    doc = repository.get_qa_history(validate_slug(slug))
    return PaperQAHistoryResponse.model_validate(doc.model_dump())


@router.delete("/{slug}/qa", response_model=PaperQAHistoryResponse)
def clear_paper_qa_history(
    slug: str,
    session_id: Annotated[str | None, Query()] = None,
    repository: PaperRepository = Depends(get_paper_repository),
) -> PaperQAHistoryResponse:
    doc = repository.clear_qa_history(validate_slug(slug), session_id=session_id)
    return PaperQAHistoryResponse.model_validate(doc.model_dump())


@router.post("/{slug}/ask", response_model=JobResponse, status_code=202)
def ask_paper(
    slug: str,
    payload: PaperAskRequest,
    repository: PaperRepository = Depends(get_paper_repository),
    job_manager: JobManager = Depends(get_job_manager),
    catalog: QAModelCatalog = Depends(get_qa_models),
    qa_agent_factory: Callable[[], PaperQAAgent] = Depends(get_qa_agent_factory),
    settings: Settings = Depends(get_settings),
) -> JobResponse:
    clean_slug = validate_slug(slug)
    target_session_id = (payload.session_id or "").strip() or DEFAULT_SESSION_ID
    # Fail fast with 404 if paper doesn't exist.
    history_doc = repository.get_qa_history(clean_slug)
    model = (payload.model or "").strip() or None
    if model and model != settings.model_name and model not in catalog.get().models:
        raise ValueError("所选模型暂不可用，请重新选择伴读模型。")
    session_exchanges = [
        item for item in history_doc.exchanges if (item.session_id or DEFAULT_SESSION_ID) == target_session_id
    ]
    prior_turns: list[dict[str, str]] = []
    for item in session_exchanges[-4:]:
        prior_turns.append({"role": "user", "content": item.question})
        prior_turns.append({"role": "assistant", "content": item.answer})

    def task() -> dict[str, Any]:
        bundle = AssetsReader(settings).load(clean_slug)
        raw_dir = settings.resolved_raw_dir() / clean_slug
        agent = qa_agent_factory()
        exchange = agent.answer(
            bundle,
            raw_dir=raw_dir,
            question=payload.question,
            selected_excerpt=payload.selected_excerpt,
            history=prior_turns,
            model_override=model,
        )
        exchange.session_id = target_session_id
        repository.append_qa_exchange(clean_slug, exchange)
        return exchange.model_dump(mode="json")

    job = job_manager.submit(
        slug=clean_slug,
        target="paper_qa",
        task=task,
        steps=[StepSpec("qa", "检索论文原文并回答", "LLM")],
    )
    return JobResponse.model_validate(job.model_dump())


@router.get("/{slug}/pdf")
def get_paper_pdf(
    slug: str,
    repository: PaperRepository = Depends(get_paper_repository),
) -> FileResponse:
    path = repository.resolve_raw_pdf(validate_slug(slug))
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{validate_slug(slug)}.pdf"'},
    )


@router.get("/{slug}/files/{relative_path:path}")
def get_artifact_file(
    slug: str,
    relative_path: str,
    repository: PaperRepository = Depends(get_paper_repository),
) -> FileResponse:
    path = repository.resolve_artifact_file(validate_slug(slug), relative_path)
    return FileResponse(path)


@router.patch("/{slug}/meta", response_model=PaperDetail)
def update_meta(
    slug: str,
    payload: PaperMetaPatch,
    repository: PaperRepository = Depends(get_paper_repository),
) -> PaperDetail:
    patch = payload.model_dump(exclude={"expected_updated_at"}, exclude_unset=True)
    return repository.update_meta(validate_slug(slug), patch, expected_updated_at=payload.expected_updated_at)


@router.patch("/{slug}/summary", response_model=PaperDetail)
def update_summary(
    slug: str,
    payload: SummaryPatch,
    repository: PaperRepository = Depends(get_paper_repository),
) -> PaperDetail:
    return repository.update_summary(validate_slug(slug), payload.summary, expected_updated_at=payload.expected_updated_at)


@router.patch("/{slug}/prior-works", response_model=PaperDetail)
def update_prior_works(
    slug: str,
    payload: PriorWorksPatch,
    repository: PaperRepository = Depends(get_paper_repository),
) -> PaperDetail:
    return repository.update_prior_works(
        validate_slug(slug),
        payload.model_dump(exclude={"expected_updated_at"}),
        expected_updated_at=payload.expected_updated_at,
    )


@router.post("/{slug}/ingest", response_model=JobResponse, status_code=202)
def ingest_paper(
    slug: str,
    payload: IngestRequest,
    job_manager: JobManager = Depends(get_job_manager),
    pipeline_factory: Callable[[], IngestPipeline] = Depends(get_pipeline_factory),
) -> JobResponse:
    clean_slug = validate_slug(slug)
    target = ",".join(payload.only or ["summary", "prior_works", "sci_pattern"])
    job = job_manager.submit(
        slug=clean_slug,
        target=target,
        task=_ingest_task(clean_slug, payload, pipeline_factory),
        steps=ingest_step_specs(payload.only),
    )
    return JobResponse.model_validate(job.model_dump())


def _ingest_task(
    slug: str,
    payload: IngestRequest,
    pipeline_factory: Callable[[], IngestPipeline],
) -> Callable[[], dict[str, str]]:
    def task() -> dict[str, str]:
        pipeline = pipeline_factory()
        kwargs: dict[str, Any] = {
            "overwrite": payload.overwrite,
            "expected_updated_at": payload.expected_updated_at,
            "summary_prompt": payload.summary_prompt,
            "prior_works_prompt": payload.prior_works_prompt,
            "sci_pattern_prompt": payload.sci_pattern_prompt,
            "only": payload.only,
        }
        if payload.mode is not None:
            kwargs["mode"] = payload.mode
        pipeline.run(slug, **kwargs)
        return {"slug": slug}

    return task


@router.post("/fetch", response_model=JobResponse, status_code=202)
def fetch_paper(
    payload: FetchRequest,
    job_manager: JobManager = Depends(get_job_manager),
    settings: Settings = Depends(get_settings),
) -> JobResponse:
    def task() -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "and_ingest": payload.and_ingest,
            "overwrite": payload.overwrite,
            "settings": settings,
        }
        if payload.mode is not None:
            kwargs["mode"] = payload.mode
        result = discovery_search.fetch(payload.arxiv_id, **kwargs)
        return result.model_dump(mode="json")

    steps = ingest_step_specs(None, with_fetch=True) if payload.and_ingest else [StepSpec("fetch", "下载论文源码", "arXiv")]
    job = job_manager.submit(slug=payload.arxiv_id, target="fetch", task=task, steps=steps)
    return JobResponse.model_validate(job.model_dump())


@router.post("/batch-ingest", response_model=list[JobResponse], status_code=202)
def batch_ingest(
    payload: BatchIngestRequest,
    job_manager: JobManager = Depends(get_job_manager),
    pipeline_factory: Callable[[], IngestPipeline] = Depends(get_pipeline_factory),
    settings: Settings = Depends(get_settings),
) -> list[JobResponse]:
    jobs: list[JobResponse] = []
    for item in payload.items:
        if item.slug:
            clean_slug = validate_slug(item.slug)
            ingest_payload = IngestRequest(overwrite=payload.overwrite)
            job = job_manager.submit(
                slug=clean_slug,
                target="ingest",
                task=_ingest_task(clean_slug, ingest_payload, pipeline_factory),
                steps=ingest_step_specs(None),
            )
        else:

            def task(arxiv_id: str = item.arxiv_id) -> dict[str, Any]:
                result = discovery_search.fetch(
                    arxiv_id,
                    and_ingest=True,
                    overwrite=payload.overwrite,
                    settings=settings,
                )
                return result.model_dump(mode="json")

            job = job_manager.submit(
                slug=item.arxiv_id,
                target="fetch_and_ingest",
                task=task,
                steps=ingest_step_specs(None, with_fetch=True),
            )
        jobs.append(JobResponse.model_validate(job.model_dump()))
    return jobs
