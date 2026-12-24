from __future__ import annotations

from collections.abc import Callable

from fastapi import Request

from paper_wiki.core.config import Settings
from paper_wiki.ingestion.agent.qa_agent import PaperQAAgent
from paper_wiki.ingestion.pipeline import IngestPipeline
from paper_wiki.web.services.job_manager import JobManager
from paper_wiki.web.services.lineage_service import LiveLineageService
from paper_wiki.web.services.paper_repository import PaperRepository
from paper_wiki.web.services.qa_models import QAModelCatalog


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_paper_repository(request: Request) -> PaperRepository:
    return request.app.state.paper_repository


def get_lineage_service(request: Request) -> LiveLineageService:
    return request.app.state.lineage_service


def get_job_manager(request: Request) -> JobManager:
    return request.app.state.job_manager


def get_pipeline_factory(request: Request) -> Callable[[], IngestPipeline]:
    return request.app.state.pipeline_factory


def get_qa_models(request: Request) -> QAModelCatalog:
    return request.app.state.qa_models


def get_qa_agent_factory(request: Request) -> Callable[[], PaperQAAgent]:
    return request.app.state.qa_agent_factory
