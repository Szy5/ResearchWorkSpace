from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from paper_wiki.web.dependencies import get_lineage_service
from paper_wiki.web.schemas.lineage import (
    ClusterGraphResponse,
    ClustersResponse,
    FoundationsResponse,
    PaperEgoGraphResponse,
    PaperLineageResponse,
)
from paper_wiki.web.services.lineage_service import LiveLineageService

router = APIRouter(tags=["lineage"])


@router.get("/api/papers/{slug}/lineage", response_model=PaperLineageResponse)
def get_paper_lineage(
    slug: str,
    max_related: Annotated[int, Query(ge=1, le=30)] = 8,
    lineage: LiveLineageService = Depends(get_lineage_service),
) -> PaperLineageResponse:
    result = lineage.get_paper_lineage(slug, max_related=max_related)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Paper not found: {slug}")
    return result


@router.get("/api/papers/{slug}/ego-graph", response_model=PaperEgoGraphResponse)
def get_paper_ego_graph(
    slug: str,
    max_peers: Annotated[int, Query(ge=1, le=10)] = 4,
    lineage: LiveLineageService = Depends(get_lineage_service),
) -> PaperEgoGraphResponse:
    result = lineage.get_ego_graph(slug, max_peers=max_peers)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Paper not found: {slug}")
    return result


@router.get("/api/lineage/foundations", response_model=FoundationsResponse)
def get_foundations(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    only_unread: Annotated[bool, Query()] = True,
    min_citations: Annotated[int, Query(ge=1, le=20)] = 2,
    lineage: LiveLineageService = Depends(get_lineage_service),
) -> FoundationsResponse:
    return lineage.get_foundations(
        limit=limit,
        only_unread=only_unread,
        min_citations=min_citations,
    )


@router.get("/api/lineage/clusters", response_model=ClustersResponse)
def get_clusters(
    min_cluster_size: Annotated[int, Query(ge=2, le=20)] = 2,
    lineage: LiveLineageService = Depends(get_lineage_service),
) -> ClustersResponse:
    return lineage.get_clusters(min_cluster_size=min_cluster_size)


@router.get("/api/lineage/clusters/{cluster_id}/graph", response_model=ClusterGraphResponse)
def get_cluster_graph(
    cluster_id: int,
    min_cluster_size: Annotated[int, Query(ge=2, le=20)] = 2,
    max_external_foundations: Annotated[int, Query(ge=1, le=20)] = 8,
    lineage: LiveLineageService = Depends(get_lineage_service),
) -> ClusterGraphResponse:
    result = lineage.get_cluster_graph(
        cluster_id,
        min_cluster_size=min_cluster_size,
        max_external_foundations=max_external_foundations,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"Cluster not found: {cluster_id}")
    return result
