from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from paper_wiki.web.dependencies import get_job_manager
from paper_wiki.web.schemas.job import JobEventResponse, JobResponse
from paper_wiki.web.services.job_manager import JobManager

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("", response_model=list[JobResponse])
def list_jobs(
    slug: Annotated[str | None, Query()] = None,
    target: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    job_manager: JobManager = Depends(get_job_manager),
) -> list[JobResponse]:
    return [
        JobResponse.model_validate(job.model_dump())
        for job in job_manager.list(slug=slug, target=target, status=status, limit=limit)
    ]


@router.get("/{job_id}", response_model=JobResponse)
def get_job(job_id: str, job_manager: JobManager = Depends(get_job_manager)) -> JobResponse:
    return JobResponse.model_validate(job_manager.get(job_id).model_dump())


@router.get("/{job_id}/events", response_model=list[JobEventResponse])
def get_job_events(
    job_id: str,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    job_manager: JobManager = Depends(get_job_manager),
) -> list[JobEventResponse]:
    return [
        JobEventResponse.model_validate(event.model_dump())
        for event in job_manager.events(job_id, after_seq=after_seq)
    ]


@router.get("/{job_id}/stream")
def stream_job(
    job_id: str,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    job_manager: JobManager = Depends(get_job_manager),
) -> StreamingResponse:
    # Validate job exists before opening the stream so unknown IDs return 404 JSON.
    job_manager.get(job_id)

    def event_stream():
        for event in job_manager.subscribe(job_id, after_seq=after_seq):
            if event is None:
                yield ": keepalive\n\n"
                continue
            payload = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
            yield f"id: {event.seq}\nevent: {event.type}\ndata: {payload}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job(job_id: str, job_manager: JobManager = Depends(get_job_manager)) -> JobResponse:
    return JobResponse.model_validate(job_manager.cancel(job_id).model_dump())
