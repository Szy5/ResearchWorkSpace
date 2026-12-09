from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from paper_wiki.core.config import Settings
from paper_wiki.discovery import recommend as recommend_service
from paper_wiki.discovery import search as search_facade
from paper_wiki.discovery.models import (
    RankedCandidate,
    RecommendationPreferences,
    RecommendationSnapshot,
    RecommendationState,
    SavedCandidate,
)
from paper_wiki.web.dependencies import get_job_manager, get_settings
from paper_wiki.web.schemas.discovery import (
    DismissRecommendationRequest,
    LikeRecommendationRequest,
    RecommendationPreferencesPatch,
    RecommendationsRefreshRequest,
    SaveLaterRequest,
)
from paper_wiki.web.schemas.job import JobResponse
from paper_wiki.web.services import candidate_summary
from paper_wiki.web.services.job_manager import JobManager

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])

# Recommendation refreshes aren't tied to a single paper, so they use a fixed
# pseudo-slug label when submitted to the shared JobManager.
REFRESH_JOB_SLUG = "_recommendations"


@router.get("/today", response_model=RecommendationSnapshot | None)
def get_today(
    date: Annotated[str | None, Query()] = None,
    settings: Settings = Depends(get_settings),
) -> RecommendationSnapshot | None:
    output_dir = settings.resolved_artifacts_dir() / ".recommendations"
    snapshot_path = output_dir / (f"{date}.json" if date else "latest.json")
    if not snapshot_path.is_file():
        return None
    return RecommendationSnapshot.model_validate_json(snapshot_path.read_text(encoding="utf-8"))


@router.get("/trending", response_model=list[RankedCandidate])
def get_trending(
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    live: Annotated[bool, Query()] = False,
    settings: Settings = Depends(get_settings),
) -> list[RankedCandidate]:
    """Return today's Hugging Face Daily Papers (snapshot cache first, live fallback)."""
    output_dir = settings.resolved_artifacts_dir() / ".recommendations"
    latest_path = output_dir / "latest.json"
    if not live and latest_path.is_file():
        try:
            snap = RecommendationSnapshot.model_validate_json(latest_path.read_text(encoding="utf-8"))
            if snap.trending_candidates:
                return snap.trending_candidates[:limit]
        except Exception:
            pass
    try:
        items = search_facade.hf_daily_candidates(limit=limit, settings=settings)
    except Exception:
        return []
    return [
        RankedCandidate(
            **item.model_dump(),
            reason=f"HF 今日热门 · {item.upvotes} 赞" if item.upvotes else "HF 今日精选",
        )
        for item in items[:limit]
    ]


@router.post("/refresh", response_model=JobResponse, status_code=202)
def refresh(
    payload: RecommendationsRefreshRequest,
    job_manager: JobManager = Depends(get_job_manager),
    settings: Settings = Depends(get_settings),
) -> JobResponse:
    def task() -> dict[str, Any]:
        snapshot = recommend_service.run(
            max_papers=payload.max_papers,
            arxiv_query=payload.arxiv_query,
            settings=settings,
        )
        candidate_summary.enrich_with_display_summary(snapshot, settings)
        return snapshot.model_dump(mode="json")

    job = job_manager.submit(slug=REFRESH_JOB_SLUG, target="recommend_refresh", task=task)
    return JobResponse.model_validate(job.model_dump())


@router.get("/state", response_model=RecommendationState)
def get_state(settings: Settings = Depends(get_settings)) -> RecommendationState:
    return recommend_service.load_state(settings)


@router.post("/dismiss", response_model=RecommendationState)
def dismiss(
    payload: DismissRecommendationRequest,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    return recommend_service.dismiss_candidate(
        payload.arxiv_id,
        settings,
        title=payload.title,
        abstract=payload.abstract,
    )


@router.delete("/dismiss/{arxiv_id:path}", response_model=RecommendationState)
def undismiss(
    arxiv_id: str,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    return recommend_service.undismiss_candidate(arxiv_id, settings)


@router.post("/like", response_model=RecommendationState)
def like(
    payload: LikeRecommendationRequest,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    return recommend_service.like_candidate(
        payload.arxiv_id,
        settings,
        title=payload.title,
        abstract=payload.abstract,
    )


@router.delete("/like/{arxiv_id:path}", response_model=RecommendationState)
def unlike(
    arxiv_id: str,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    return recommend_service.unlike_candidate(arxiv_id, settings)


@router.post("/saved", response_model=RecommendationState)
def save_later(
    payload: SaveLaterRequest,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    candidate = SavedCandidate(
        arxiv_id=payload.arxiv_id,
        title=payload.title,
        authors=payload.authors,
        year=payload.year,
        abstract=payload.abstract,
        url=payload.url or f"https://arxiv.org/abs/{payload.arxiv_id}",
        venue=payload.venue,
        source=payload.source,
        upvotes=payload.upvotes,
        num_comments=payload.num_comments,
        display_summary=payload.display_summary,
        reason=payload.reason,
        paper_type=payload.paper_type,
    )
    return recommend_service.save_for_later(candidate, settings)


@router.delete("/saved/{arxiv_id:path}", response_model=RecommendationState)
def unsave_later(
    arxiv_id: str,
    settings: Settings = Depends(get_settings),
) -> RecommendationState:
    return recommend_service.remove_saved_later(arxiv_id, settings)


@router.get("/preferences", response_model=RecommendationPreferences)
def get_preferences(settings: Settings = Depends(get_settings)) -> RecommendationPreferences:
    return recommend_service.load_preferences(settings)


@router.put("/preferences", response_model=RecommendationPreferences)
def update_preferences(
    payload: RecommendationPreferencesPatch,
    settings: Settings = Depends(get_settings),
) -> RecommendationPreferences:
    return recommend_service.save_preferences(payload.content, settings)
