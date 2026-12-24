from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# 包安装位置向上 3 层即仓库根目录（src/paper_wiki/core/config.py -> 项目根）。
_PACKAGE_ROOT = Path(__file__).resolve().parents[3]
_PACKAGE_ROOT_ENV_FILE = str(_PACKAGE_ROOT / ".env")


def _has_project_markers(candidate: Path) -> bool:
    """识别仓库根：docs/ + (KnowledgeBase/ | src/paper_wiki | 旧版根目录 raw/)。"""
    has_docs = (candidate / "docs").is_dir()
    has_src = (candidate / "src" / "paper_wiki").is_dir()
    has_kb = (candidate / "KnowledgeBase").is_dir()
    has_legacy_raw = (candidate / "raw").is_dir()
    return has_docs and (has_src or has_kb or has_legacy_raw)


def find_project_root(start: Path | None = None) -> Path:
    """从当前目录向上寻找项目根目录。

    若从 cwd 向上找不到（例如后端进程启动时的 cwd 与仓库不在同一棵目录树，
    如 systemd/pm2 等场景），回退到包安装位置推出的仓库根目录，避免静默用错路径。
    """
    current = (start or Path.cwd()).resolve()
    for candidate in [current, *current.parents]:
        if _has_project_markers(candidate):
            return candidate
    if _has_project_markers(_PACKAGE_ROOT):
        return _PACKAGE_ROOT
    return current


class Settings(BaseSettings):
    """全局配置入口，统一从 .env 和环境变量读取路径与模型配置。"""

    model_config = SettingsConfigDict(
        env_file=(_PACKAGE_ROOT_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    project_root: Path = Field(default_factory=find_project_root)
    knowledge_base_dir: Path | None = None
    raw_dir: Path | None = None
    artifacts_dir: Path | None = None
    prompts_dir: Path | None = None

    # 兼容用户当前 .env 的 API_KEY/BASE_URL/MODEL_NAME，也兼容 OpenAI 官方命名。
    llm_provider: str = Field(default="openai", validation_alias=AliasChoices("LLM_PROVIDER", "PROVIDER"))
    model_name: str = Field(default="gpt-4o-mini", validation_alias=AliasChoices("MODEL_NAME", "OPENAI_MODEL"))
    base_url: str | None = Field(default=None, validation_alias=AliasChoices("BASE_URL", "OPENAI_BASE_URL"))
    api_key: str | None = Field(default=None, validation_alias=AliasChoices("API_KEY", "OPENAI_API_KEY"))
    wechat_appid: str | None = Field(default=None, validation_alias=AliasChoices("WECHAT_APPID"))
    wechat_secret: str | None = Field(default=None, validation_alias=AliasChoices("WECHAT_SECRET", "WECHAT_APPSECRET"))
    wechat_author: str | None = Field(default=None, validation_alias=AliasChoices("WECHAT_AUTHOR"))
    wechat_cover_path: Path | None = Field(default=None, validation_alias=AliasChoices("WECHAT_COVER_PATH"))
    wechat_thumb_media_id: str | None = Field(default=None, validation_alias=AliasChoices("WECHAT_THUMB_MEDIA_ID"))
    wechat_request_timeout_seconds: float = Field(
        default=30.0,
        validation_alias=AliasChoices("WECHAT_REQUEST_TIMEOUT_SECONDS"),
    )
    wechat_headline_prompt_path: str = Field(
        default="wechat_headline_v1.py",
        validation_alias=AliasChoices("WECHAT_HEADLINE_PROMPT_PATH"),
    )
    wechat_article_prompt_path: str = Field(
        default="wechat_article_v1.py",
        validation_alias=AliasChoices("WECHAT_ARTICLE_PROMPT_PATH"),
    )
    wechat_article_target_chars: int = Field(
        default=3000,
        validation_alias=AliasChoices("WECHAT_ARTICLE_TARGET_CHARS"),
    )
    wechat_proxy: str | None = Field(default=None, validation_alias=AliasChoices("WECHAT_PROXY"))
    cursor_headless_binary: str = Field(default="agent", validation_alias=AliasChoices("CURSOR_HEADLESS_BINARY"))
    cursor_headless_timeout_seconds: float = Field(
        default=600.0,
        validation_alias=AliasChoices("CURSOR_HEADLESS_TIMEOUT_SECONDS"),
        description="agent -p wall timeout; plugin sync + gzh-design often needs 3~8 minutes.",
    )
    cursor_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("CURSOR_API_KEY"),
        description="Cursor headless (-p) API key; browser `agent login` is not enough for print mode.",
    )
    cursor_render_theme: str = Field(default="论文透镜", validation_alias=AliasChoices("CURSOR_RENDER_THEME"))
    cursor_render_prompt_path: str = Field(
        default="blog_html_render_v1.py",
        validation_alias=AliasChoices("CURSOR_RENDER_PROMPT_PATH"),
    )
    arxiv_min_interval: float = Field(default=4.0, validation_alias=AliasChoices("ARXIV_MIN_INTERVAL"))
    search_max_results: int = Field(default=10, validation_alias=AliasChoices("SEARCH_MAX_RESULTS"))
    fetch_download_timeout_seconds: float = Field(
        default=60.0,
        validation_alias=AliasChoices("FETCH_DOWNLOAD_TIMEOUT_SECONDS"),
    )
    zotero_id: str | None = Field(default=None, validation_alias=AliasChoices("ZOTERO_ID"))
    zotero_key: str | None = Field(default=None, validation_alias=AliasChoices("ZOTERO_KEY"))
    zotero_library_type: str = Field(default="user", validation_alias=AliasChoices("ZOTERO_LIBRARY_TYPE"))
    zotero_ignore: str | None = Field(default=None, validation_alias=AliasChoices("ZOTERO_IGNORE"))
    arxiv_query: str = Field(default="cs.AI+cs.LG+cs.CL+cs.IR", validation_alias=AliasChoices("ARXIV_QUERY"))
    max_paper_num: int = Field(default=15, validation_alias=AliasChoices("MAX_PAPER_NUM"))
    recommend_candidate_pool_size: int = Field(
        default=200,
        validation_alias=AliasChoices("RECOMMEND_CANDIDATE_POOL_SIZE"),
    )
    recommend_embedding_model: str = Field(
        default="avsolatorio/GIST-small-Embedding-v0",
        validation_alias=AliasChoices("RECOMMEND_EMBEDDING_MODEL"),
    )
    typesafe_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("TYPESAFE_API_KEY", "JEV_API_KEY"),
    )
    typesafe_base_url: str = Field(
        default="https://api.typesafe.ai/v1/systemone",
        validation_alias=AliasChoices("TYPESAFE_BASE_URL", "JEV_BASE_URL"),
    )
    jev_model_name: str = Field(
        default="jev-1.14.0",
        validation_alias=AliasChoices("JEV_MODEL_NAME"),
    )
    jev_timeout_seconds: float = Field(
        default=15.0,
        validation_alias=AliasChoices("JEV_TIMEOUT_SECONDS"),
    )
    jev_max_candidates: int = Field(
        default=40,
        validation_alias=AliasChoices("JEV_MAX_CANDIDATES"),
    )
    jev_max_workers: int = Field(
        default=8,
        validation_alias=AliasChoices("JEV_MAX_WORKERS"),
    )
    max_llm_retries: int = 3
    request_timeout_seconds: float = Field(
        default=300.0,
        validation_alias=AliasChoices("REQUEST_TIMEOUT_SECONDS"),
        description="LLM HTTP read/write timeout in seconds (long summary/prior-works calls).",
    )
    llm_connect_timeout_seconds: float = Field(
        default=15.0,
        validation_alias=AliasChoices("LLM_CONNECT_TIMEOUT_SECONDS"),
        description="LLM HTTP connect timeout; fail fast when the API host is unreachable without proxy.",
    )
    llm_http_proxy: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LLM_HTTP_PROXY"),
        description="Optional proxy only for LLM calls. If unset, httpx trusts HTTP(S)_PROXY from the process env.",
    )
    max_parse_chars: int = 32000
    summary_max_context_chars: int = Field(default=60000, validation_alias=AliasChoices("SUMMARY_MAX_CONTEXT_CHARS"))

    # LangSmith (LangChain Agent Lake) 轨迹采集配置；默认关闭，避免单测外发请求。
    langsmith_tracing: bool = Field(
        default=False,
        validation_alias=AliasChoices("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"),
    )
    langsmith_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"),
    )
    langsmith_project: str = Field(
        default="paper-wiki-reader",
        validation_alias=AliasChoices("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT"),
    )
    langsmith_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT"),
    )

    # 单篇论文 Agent Loop 预算与工具限流配置。
    ingest_mode: str = Field(default="workflow", validation_alias=AliasChoices("INGEST_MODE"))
    agent_max_steps: int = Field(default=8, validation_alias=AliasChoices("AGENT_MAX_STEPS"))
    agent_max_read_lines: int = Field(default=150, validation_alias=AliasChoices("AGENT_MAX_READ_LINES"))
    agent_max_read_chars: int = Field(default=8000, validation_alias=AliasChoices("AGENT_MAX_READ_CHARS"))
    agent_max_grep_matches: int = Field(default=25, validation_alias=AliasChoices("AGENT_MAX_GREP_MATCHES"))

    # arXiv 周度前沿雷达（Weekly Radar）配置。
    radar_dir: Path | None = Field(default=None, validation_alias=AliasChoices("RADAR_DIR"))
    radar_categories: str = Field(
        default="cs.AI+cs.CL+cs.LG",
        validation_alias=AliasChoices("RADAR_CATEGORIES"),
    )
    radar_openalex_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("RADAR_OPENALEX_ENABLED"),
    )
    radar_openalex_mailto: str | None = Field(
        default=None,
        validation_alias=AliasChoices("RADAR_OPENALEX_MAILTO"),
    )
    radar_max_papers_per_lab: int = Field(
        default=3,
        validation_alias=AliasChoices("RADAR_MAX_PAPERS_PER_LAB"),
    )
    radar_hf_top_n: int = Field(
        default=10,
        validation_alias=AliasChoices("RADAR_HF_TOP_N"),
    )
    radar_max_jev_candidates: int = Field(
        default=150,
        validation_alias=AliasChoices("RADAR_MAX_JEV_CANDIDATES"),
    )
    radar_html_verify_limit: int = Field(
        default=25,
        validation_alias=AliasChoices("RADAR_HTML_VERIFY_LIMIT"),
    )
    radar_report_prompt_path: str = Field(
        default="radar_weekly_report_v1.py",
        validation_alias=AliasChoices("RADAR_REPORT_PROMPT_PATH"),
    )
    radar_html_render_prompt_path: str = Field(
        default="radar_html_render_v1.py",
        validation_alias=AliasChoices("RADAR_HTML_RENDER_PROMPT_PATH"),
    )

    def resolved_knowledge_base_dir(self) -> Path:
        """返回知识库根目录；默认 `KnowledgeBase/`，集中存放 raw / artifacts / graph。"""
        return (self.knowledge_base_dir or self.project_root / "KnowledgeBase").resolve()

    def resolved_raw_dir(self) -> Path:
        """返回 raw 目录的绝对路径，未显式配置时使用 KnowledgeBase/raw/。"""
        return (self.raw_dir or self.resolved_knowledge_base_dir() / "raw").resolve()

    def resolved_artifacts_dir(self) -> Path:
        """返回 artifacts 目录的绝对路径，Layer1 assets 和语义产物会写入这里。"""
        return (self.artifacts_dir or self.resolved_knowledge_base_dir() / "artifacts").resolve()

    def resolved_radar_dir(self) -> Path:
        """返回周度前沿雷达存储目录，默认位于 artifacts/.radar/。"""
        return (self.radar_dir or self.resolved_artifacts_dir() / ".radar").resolve()

    def resolved_prompts_dir(self) -> Path:
        """返回 prompts 目录的绝对路径，生成器从这里读取 prompt 模板。"""
        return (self.prompts_dir or self.project_root / "prompts").resolve()


@lru_cache
def get_settings() -> Settings:
    """缓存 Settings，避免一次命令内重复解析 .env。"""
    return Settings()
