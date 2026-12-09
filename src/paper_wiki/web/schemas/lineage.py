from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LineagePaperRef(BaseModel):
    slug: str
    title: str
    year: int | None = None
    role: str = ""
    relationship_sentence: str = ""


class UpstreamPriorWork(BaseModel):
    key: str
    title: str
    authors: str = ""
    year: int | None = None
    arxiv_id: str | None = None
    role: str = ""
    relationship_sentence: str = ""
    in_library: bool = False
    library_slug: str | None = None
    also_cited_by: list[LineagePaperRef] = Field(default_factory=list)


class SharedPriorWorkBrief(BaseModel):
    key: str
    title: str
    arxiv_id: str | None = None
    in_library: bool = False
    library_slug: str | None = None


class RelatedLibraryPaper(BaseModel):
    slug: str
    title: str
    year: int | None = None
    primary_pattern: str = ""
    shared_count: int = 0
    shared_prior_works: list[SharedPriorWorkBrief] = Field(default_factory=list)


class PaperLineageResponse(BaseModel):
    slug: str
    title: str
    upstream: list[UpstreamPriorWork] = Field(default_factory=list)
    downstream: list[LineagePaperRef] = Field(default_factory=list)
    related: list[RelatedLibraryPaper] = Field(default_factory=list)


class FoundationPaperItem(BaseModel):
    key: str
    title: str
    authors: str = ""
    year: int | None = None
    arxiv_id: str | None = None
    in_library: bool = False
    library_slug: str | None = None
    cited_count: int = 0
    authority_score: float = 0.0
    roles: dict[str, int] = Field(default_factory=dict)
    citing_papers: list[LineagePaperRef] = Field(default_factory=list)


class FoundationsResponse(BaseModel):
    total_papers: int = 0
    total_relations: int = 0
    total_foundations: int = 0
    foundations: list[FoundationPaperItem] = Field(default_factory=list)


class ClusterPaperItem(BaseModel):
    slug: str
    title: str
    year: int | None = None
    primary_pattern: str = ""
    connection_count: int = 0


class ClusterFoundationBrief(BaseModel):
    key: str
    title: str
    arxiv_id: str | None = None
    in_library: bool = False
    library_slug: str | None = None
    cited_count: int = 0


class ResearchCluster(BaseModel):
    cluster_id: int
    label: str
    paper_count: int
    top_foundations: list[ClusterFoundationBrief] = Field(default_factory=list)
    papers: list[ClusterPaperItem] = Field(default_factory=list)


class ClustersResponse(BaseModel):
    total_papers: int = 0
    clustered_papers: int = 0
    unclustered_count: int = 0
    clusters: list[ResearchCluster] = Field(default_factory=list)


class EgoGraphNode(BaseModel):
    id: str
    label: str
    title: str
    kind: Literal["center", "upstream", "downstream", "peer"]
    year: int | None = None
    arxiv_id: str | None = None
    slug: str | None = None
    in_library: bool = False
    role: str = ""
    cited_count: int = 0


class EgoGraphEdge(BaseModel):
    source: str
    target: str
    kind: Literal["cites", "co_cited"]
    role: str = ""
    label: str = ""


class PaperEgoGraphResponse(BaseModel):
    slug: str
    title: str
    nodes: list[EgoGraphNode] = Field(default_factory=list)
    edges: list[EgoGraphEdge] = Field(default_factory=list)


class ClusterGraphNode(BaseModel):
    id: str
    label: str
    title: str
    year: int | None = None
    arxiv_id: str | None = None
    slug: str | None = None
    in_library: bool = False
    primary_pattern: str = ""
    cited_count: int = 0
    authority_score: float = 0.0


class ClusterGraphEdge(BaseModel):
    source: str
    target: str
    role: str = ""
    relationship_sentence: str = ""


class ClusterGraphResponse(BaseModel):
    cluster_id: int
    label: str
    paper_count: int
    nodes: list[ClusterGraphNode] = Field(default_factory=list)
    edges: list[ClusterGraphEdge] = Field(default_factory=list)
