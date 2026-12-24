from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class IndustryLabRule(BaseModel):
    """Industry / independent AI research lab matching rule."""

    id: str
    name: str
    region: Literal["global", "china"] = "global"
    aliases: list[str] = Field(default_factory=list)
    email_domains: list[str] = Field(default_factory=list)
    hf_orgs: list[str] = Field(default_factory=list)
    max_featured: int = 3


class AcademicGroupRule(BaseModel):
    """Academic PI / research group matching rule based on senior/last authors."""

    id: str
    name: str
    institution: str
    region: Literal["global", "china"] = "global"
    domains: list[str] = Field(default_factory=list)
    pis: list[str] = Field(default_factory=list)
    pi_aliases: dict[str, list[str]] = Field(default_factory=dict)
    last_n_authors: int = 3
    disambiguate: bool = False
    allowed_categories: list[str] = Field(default_factory=lambda: ["cs.CL", "cs.AI", "cs.LG", "cs.IR", "cs.CV"])
    affiliation_keywords: list[str] = Field(default_factory=list)
    max_featured: int = 3


class TrackRule(BaseModel):
    """Fixed research track definition for longitudinal trend charts."""

    id: str
    label: str
    description: str
    keywords: list[str] = Field(default_factory=list)


class RadarWatchlist(BaseModel):
    """Configurable watchlist combining industry labs, academic PI groups, and tracks."""

    industry_labs: list[IndustryLabRule] = Field(default_factory=list)
    academic_groups: list[AcademicGroupRule] = Field(default_factory=list)
    tracks: list[TrackRule] = Field(default_factory=list)


class PaperHtmlVerification(BaseModel):
    """Lightweight verification snippet extracted from arXiv HTML version."""

    arxiv_id: str
    source_url: str = ""
    verified_affiliations: list[str] = Field(default_factory=list)
    intro_highlights: str = ""
    experiment_highlights: str = ""
    limitations_snippet: str = ""
    code_urls: list[str] = Field(default_factory=list)


class RadarPaper(BaseModel):
    """Normalized weekly radar paper record combining arXiv, HF, OpenAlex, and Jev signals."""

    arxiv_id: str
    version: int = 1
    title: str
    abstract: str = ""
    authors: list[str] = Field(default_factory=list)
    primary_category: str = ""
    categories: list[str] = Field(default_factory=list)
    submitted_at: datetime | None = None
    updated_at: datetime | None = None
    url: str = ""
    comment: str = ""

    # Extracted deterministic resource & venue signals
    code_urls: list[str] = Field(default_factory=list)
    model_urls: list[str] = Field(default_factory=list)
    project_page: str = ""
    accepted_venue: str | None = None

    # Hugging Face community signals
    hf_upvotes: int = 0
    hf_comments: int = 0
    hf_organization: str = ""
    github_stars: int | None = None

    # OpenAlex / HTML affiliation enrichment
    institutions: list[str] = Field(default_factory=list)

    # Watchlist match results
    matched_industry_labs: list[str] = Field(default_factory=list)
    matched_academic_groups: list[str] = Field(default_factory=list)
    matched_pis: list[str] = Field(default_factory=list)
    disambiguation_pending: bool = False

    # Semantic & Jev evaluation signals
    track: str = "Other"
    cluster_id: str | None = None
    paper_type: str = ""
    jev_quality: float | None = None
    jev_novelty: float | None = None
    jev_must_read: float | None = None
    jev_confidence: float | None = None
    jev_track: str = ""
    composite_score: float = 0.0

    # Context metadata
    week_id: str = ""
    in_library: bool = False
    html_verification: PaperHtmlVerification | None = None


class CategoryPairStat(BaseModel):
    primary: str
    secondary: str
    count: int


class BurstTermStat(BaseModel):
    term: str
    current_count: int
    baseline_avg: float
    burst_score: float


class TrackVolumeStat(BaseModel):
    track: str
    count: int
    share_pct: float
    prev_week_count: int | None = None
    wow_delta_pct: float | None = None


class TopicCluster(BaseModel):
    cluster_id: str
    label: str
    zh_label: str = ""
    keywords: list[str] = Field(default_factory=list)
    paper_ids: list[str] = Field(default_factory=list)
    representative_ids: list[str] = Field(default_factory=list)
    paper_count: int = 0
    hf_hit_count: int = 0
    hf_total_upvotes: int = 0
    avg_jev_quality: float | None = None
    code_rate: float = 0.0
    breakout_score: float = 0.0


class LabHighlightGroup(BaseModel):
    """Curated spotlight group for either an industry lab or an academic PI group."""

    entity_id: str
    entity_name: str
    entity_kind: Literal["industry", "academic"]
    region: Literal["global", "china"] = "global"
    subtitle: str = ""
    total_papers: int = 0
    featured_ids: list[str] = Field(default_factory=list)
    overflow_ids: list[str] = Field(default_factory=list)


class HfHighlightItem(BaseModel):
    rank: int
    arxiv_id: str
    upvotes: int = 0
    num_comments: int = 0
    covered_in_part2: bool = False
    part2_entity: str = ""


class WeeklyRadarStats(BaseModel):
    week_id: str
    start_date: date
    end_date: date
    categories: list[str] = Field(default_factory=list)
    total_papers: int = 0
    new_v1_count: int = 0
    updated_v2_count: int = 0
    prev_week_id: str | None = None
    prev_week_total: int | None = None
    wow_delta_pct: float | None = None
    code_paper_count: int = 0
    code_rate_pct: float = 0.0
    model_paper_count: int = 0
    hf_hit_count: int = 0
    industry_lab_hit_count: int = 0
    academic_group_hit_count: int = 0
    primary_category_counts: dict[str, int] = Field(default_factory=dict)
    cross_category_pairs: list[CategoryPairStat] = Field(default_factory=list)
    accepted_venue_counts: dict[str, int] = Field(default_factory=dict)
    paper_type_counts: dict[str, int] = Field(default_factory=dict)
    track_stats: list[TrackVolumeStat] = Field(default_factory=list)
    burst_terms: list[BurstTermStat] = Field(default_factory=list)
    historical_weeks: list[dict[str, object]] = Field(default_factory=list)


class PaperBrief(BaseModel):
    """Structured Chinese brief generated by LLM for a tracked or spotlight paper."""

    arxiv_id: str
    title_zh: str = ""
    summary_zh: str = ""
    what_it_does: str = ""
    key_result: str = ""
    limitation: str = ""
    tag: str = ""


class PaperBriefBatch(BaseModel):
    briefs: list[PaperBrief] = Field(default_factory=list)


class WeeklyRadarAnalysis(BaseModel):
    week_id: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    stats: WeeklyRadarStats
    clusters: list[TopicCluster] = Field(default_factory=list)
    industry_groups: list[LabHighlightGroup] = Field(default_factory=list)
    academic_groups: list[LabHighlightGroup] = Field(default_factory=list)
    hf_highlights: list[HfHighlightItem] = Field(default_factory=list)
    jev_evaluated_count: int = 0
    html_verified_count: int = 0
    chart_files: dict[str, str] = Field(default_factory=dict)
    paper_briefs: dict[str, PaperBrief] = Field(default_factory=dict)


class WeeklyHarvestResult(BaseModel):
    week_id: str
    start_date: date
    end_date: date
    categories: list[str]
    total_papers: int
    hf_matched_count: int
    openalex_enriched_count: int
    industry_hit_count: int
    academic_hit_count: int
    papers_path: Path
    warnings: list[str] = Field(default_factory=list)


class WeeklyReportLintResult(BaseModel):
    ok: bool
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    cited_arxiv_ids: list[str] = Field(default_factory=list)
    char_count: int = 0


class WeeklyRadarReportResult(BaseModel):
    week_id: str
    analysis_path: Path
    report_path: Path
    chart_paths: dict[str, Path] = Field(default_factory=dict)
    used_llm: bool = False
    used_jev: bool = False
    lint: WeeklyReportLintResult


class WeeklyPublishResult(BaseModel):
    week_id: str
    title: str
    html_path: Path
    media_id: str
    thumb_media_id: str
    uploaded_image_count: int = 0
    rendered_html_path: Path | None = None


class RadarWeekSummary(BaseModel):
    week_id: str
    start_date: date
    end_date: date
    categories: list[str] = Field(default_factory=list)
    total_papers: int = 0
    industry_hit_count: int = 0
    academic_hit_count: int = 0
    hf_hit_count: int = 0
    has_analysis: bool = False
    has_report: bool = False
    updated_at: str = ""
