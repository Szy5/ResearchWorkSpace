from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.agent.qa_agent import PaperQAAgent
from paper_wiki.ingestion.pipeline import IngestPipeline
from paper_wiki.web.error_handlers import register_error_handlers
from paper_wiki.web.middleware import RequestIDMiddleware
from paper_wiki.web.routers import jobs, lineage, markdown_publishing, papers, publish, radar, recommendations, search, wechat
from paper_wiki.web.services.job_manager import JobManager
from paper_wiki.web.services.lineage_service import LiveLineageService
from paper_wiki.web.services.paper_repository import PaperRepository
from paper_wiki.web.services.qa_models import QAModelCatalog


def create_app(
    *,
    settings: Settings | None = None,
    pipeline_factory: Callable[[], IngestPipeline] | None = None,
    qa_agent_factory: Callable[[], PaperQAAgent] | None = None,
    job_manager: JobManager | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    resolved_job_manager = job_manager or JobManager(
        storage_dir=resolved_settings.resolved_artifacts_dir() / ".jobs"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        resolved_job_manager.shutdown()

    app = FastAPI(title="Paper-Wiki Web", version="0.1.0", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.paper_repository = PaperRepository(resolved_settings)
    app.state.lineage_service = LiveLineageService(resolved_settings)
    app.state.job_manager = resolved_job_manager
    app.state.pipeline_factory = pipeline_factory or (lambda: IngestPipeline(settings=resolved_settings))
    app.state.qa_models = QAModelCatalog(resolved_settings)
    app.state.qa_agent_factory = qa_agent_factory or (lambda: PaperQAAgent(settings=resolved_settings))

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(papers.router)
    app.include_router(lineage.router)
    app.include_router(jobs.router)
    app.include_router(publish.router)
    app.include_router(recommendations.router)
    app.include_router(search.router)
    app.include_router(markdown_publishing.router)
    app.include_router(wechat.router)
    app.include_router(radar.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # 反代/无 root 部署场景下没有 nginx 时，由后端进程直接把前端构建产物也一起提供，
    # 挂在路由注册之后，避免 "/" 吞掉 /api/* 请求；前端不存在（未 build 或本地开发）时跳过。
    frontend_dist = resolved_settings.project_root / "web" / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


app = create_app()
