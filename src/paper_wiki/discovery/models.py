from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class SearchCandidate(BaseModel):
    """Unified external paper candidate schema."""

    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    abstract: str = ""
    url: str = ""
    venue: str = ""
    arxiv_id: str = ""
    citation_count: int | None = None
    publication_date: date | None = None
    source: str = "arxiv"
    score: float | None = None
    upvotes: int | None = None
    num_comments: int | None = None
    organization: str = ""
    github_repo: str = ""
    github_stars: int | None = None
    project_page: str = ""


class FetchResult(BaseModel):
    """Location information for a fetched paper under raw/{slug}/."""

    slug: str
    raw_dir: Path
    entry_file: str
    has_pdf: bool
    source_file_count: int


class TasteEntry(BaseModel):
    """One local taste signal entry (research profile, liked paper, or library paper)."""

    title: str
    abstract: str
    date_added: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = "library"
    weight: float = 1.0
    collections: list[str] = Field(default_factory=list)


# Backward-compatible alias for any legacy imports.
ZoteroCorpusEntry = TasteEntry


class RankedCandidate(SearchCandidate):
    """SearchCandidate with recommendation metadata."""

    reason: str = ""
    display_summary: str = ""
    paper_type: str = ""
    jev_relevance: float | None = None
    jev_quality: float | None = None
    jev_must_read: float | None = None


class FeedbackItem(BaseModel):
    """Explicit 👍 / 👎 paper feedback stored for preference learning."""

    arxiv_id: str
    title: str = ""
    abstract: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SavedCandidate(SearchCandidate):
    """Paper saved to the user's Read Later ('稍后读') inbox."""

    saved_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    display_summary: str = ""
    reason: str = ""
    paper_type: str = ""


class SourceHealth(BaseModel):
    """Explicit per-source readability report (distinguishing unreadable from quiet)."""

    source: str
    status: Literal["ok", "degraded", "unreadable"]
    message: str = ""
    item_count: int = 0
    bookmark: str | None = None


class RecommendationState(BaseModel):
    """Persistent bookmark, feedback, read-later, and deduplication ledger."""

    bookmarks: dict[str, str] = Field(default_factory=dict)
    seen_ids: dict[str, str] = Field(default_factory=dict)
    dismissed_ids: dict[str, str] = Field(default_factory=dict)
    liked_ids: dict[str, str] = Field(default_factory=dict)
    liked_items: dict[str, FeedbackItem] = Field(default_factory=dict)
    dismissed_items: dict[str, FeedbackItem] = Field(default_factory=dict)
    saved_later: list[SavedCandidate] = Field(default_factory=list)


class RecommendationPreferences(BaseModel):
    """Human-readable preference profile stored at artifacts/.recommendations/preferences.md."""

    content: str = ""
    research_profile: str = ""
    focus_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    arxiv_categories: list[str] = Field(default_factory=list)


class RecommendationSnapshot(BaseModel):
    """Daily recommendation snapshot written to artifacts/.recommendations/."""

    date: date
    generated_at: datetime
    corpus_size: int
    candidate_pool_size: int
    candidates: list[RankedCandidate]
    trending_candidates: list[RankedCandidate] = Field(default_factory=list)
    degraded: bool = False
    jev_used: bool = False
    jev_evaluated_count: int = 0
    source_statuses: list[SourceHealth] = Field(default_factory=list)
    filtered_counts: dict[str, int] = Field(default_factory=dict)
    preferences_applied: bool = False
