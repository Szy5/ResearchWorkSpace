from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic import field_validator, model_validator

from paper_wiki.assets.lint import PaperLintReport
from paper_wiki.core.enums import ContributionType, PriorWorkRole
from paper_wiki.ingestion.agent.qa_agent import QAExchange, QASession
from paper_wiki.ingestion.pipeline import TARGET_ALIASES


class PaperMetaDTO(BaseModel):
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    year: int | None = None
    venue: str = ""
    arxiv_id: str = ""
    url: str = ""
    code_url: str = ""
    tags: list[str] = Field(default_factory=list)
    contribution_type: ContributionType | None = None
    is_read: bool = False
    reviewed: bool = False
    meta_reviewed: bool = False
    prior_works_reviewed: bool = False
    added_date: str = ""
    blog_html_path: str | None = None
    blog_html_generated_at: str | None = None


class PaperListItem(BaseModel):
    arxiv_id: str = ""
    created_at: str = ""
    summary_preview: str = ""
    tags: list[str] = Field(default_factory=list)
    slug: str
    title: str
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    year: int | None = None
    venue: str = ""
    is_read: bool = False
    reviewed: bool = False
    updated_at: str
    has_summary: bool = False
    has_prior_works: bool = False
    has_sci_pattern: bool = False
    primary_pattern: str = ""
    primary_pattern_name: str = ""
    wechat_published_at: str | None = None


class PaperDetail(BaseModel):
    slug: str
    updated_at: str
    meta: PaperMetaDTO
    summary: str = ""
    prior_works: dict[str, Any] | None = None
    sci_pattern: dict[str, Any] | None = None
    references_count: int = 0
    figures_count: int = 0
    sections_count: int = 0
    has_pdf: bool = False
    lint: PaperLintReport | None = None


class SourceLineDTO(BaseModel):
    line: int
    text: str


class SourceSnippetResponse(BaseModel):
    path: str
    line_start: int
    line_end: int
    highlight_start: int
    highlight_end: int
    total_lines: int
    lines: list[SourceLineDTO] = Field(default_factory=list)


class PaperQAModels(BaseModel):
    default: str
    models: list[str]
    stale: bool = False


class PaperAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    selected_excerpt: str | None = None
    model: str | None = None
    session_id: str | None = None


class PaperQAHistoryResponse(BaseModel):
    slug: str
    exchanges: list[QAExchange] = Field(default_factory=list)
    sessions: list[QASession] = Field(default_factory=list)


class PaperMetaPatch(BaseModel):
    expected_updated_at: str
    title: str | None = None
    authors: list[str] | None = None
    abstract: str | None = None
    year: int | None = None
    venue: str | None = None
    arxiv_id: str | None = None
    url: str | None = None
    code_url: str | None = None
    tags: list[str] | None = None
    contribution_type: ContributionType | None = None
    is_read: bool = Field(default=False, strict=True)
    meta_reviewed: bool | None = None
    prior_works_reviewed: bool | None = None


class SummaryPatch(BaseModel):
    expected_updated_at: str
    summary: str


class PriorWorkEntryDTO(BaseModel):
    title: str
    authors: str
    year: int | None = None
    arxiv_id: str = ""
    role: PriorWorkRole
    relationship_sentence: str


class PriorWorksPatch(BaseModel):
    expected_updated_at: str
    prior_works: list[PriorWorkEntryDTO]
    synthesis_narrative: str


class IngestRequest(BaseModel):
    expected_updated_at: str | None = None
    overwrite: bool = False
    only: list[str] | None = None
    mode: Literal["workflow", "agent"] | None = None
    summary_prompt: str | None = None
    prior_works_prompt: str | None = "prior_work_prompt.py"
    sci_pattern_prompt: str | None = "sci_pattern_classify_prompt.py"

    @field_validator("only")
    @classmethod
    def validate_only_targets(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        invalid = [target for target in value if target.strip().lower() not in TARGET_ALIASES]
        if invalid:
            allowed = ", ".join(sorted(TARGET_ALIASES))
            raise ValueError(f"Unknown semantic artifact target(s): {', '.join(invalid)}. Allowed values: {allowed}")
        return value


class BatchReviewRequest(BaseModel):
    slugs: list[str] = Field(min_length=1, max_length=500)
    reviewed: bool


class BatchReadRequest(BaseModel):
    slugs: list[str] = Field(min_length=1, max_length=500)
    is_read: bool = Field(strict=True)


class BatchTagsRequest(BaseModel):
    slugs: list[str] = Field(min_length=1, max_length=500)
    add: list[str] = Field(default_factory=list, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("add", "remove")
    @classmethod
    def clean_tags(cls, values: list[str]) -> list[str]:
        tags = list(dict.fromkeys(value.strip() for value in values))
        if any(not tag or len(tag) > 40 or not tag.isprintable() for tag in tags):
            raise ValueError("分类名应为 1–40 个可打印字符")
        return tags

    @model_validator(mode="after")
    def check_changes(self) -> "BatchTagsRequest":
        if not (self.add or self.remove) or set(self.add).intersection(self.remove):
            raise ValueError("请指定要添加或移除的分类，且不能同时添加和移除同一分类")
        return self


class RenderBlogHtmlRequest(BaseModel):
    theme: str | None = None


class RenderBlogHtmlResult(BaseModel):
    slug: str
    html_path: str


class PublishWeChatRequest(BaseModel):
    html_path: str
    title: str | None = None
    author: str | None = None
    digest: str | None = None
    cover_path: str | None = None
    thumb_media_id: str | None = None
    save_rendered: bool = False


class PublishWeChatResponse(BaseModel):
    slug: str
    title: str
    media_id: str
    html_path: str
    thumb_media_id: str
    uploaded_image_count: int = 0
    rendered_html_path: str | None = None
