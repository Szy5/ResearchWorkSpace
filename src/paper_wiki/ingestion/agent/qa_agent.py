"""Single-paper read-only Copilot QA Agent powered by PaperSandbox + PaperAgentLoop."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
import uuid

from pydantic import BaseModel, Field

from paper_wiki.assets.models import PaperAssetsBundle
from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.agent.loop import AgentUsage, PaperAgentLoop
from paper_wiki.ingestion.agent.sandbox import PaperSandbox
from paper_wiki.ingestion.prompt_loader import load_prompt_module, resolve_prompt_path

DEFAULT_QA_PROMPT = "paper_qa_agent_v1.py"
DEFAULT_SESSION_ID = "default"
CITATION_RE = re.compile(
    r"\[((?:raw|assets)/[^\]\s:]+):L?(\d+)(?:-L?(\d+))?\]"
)


class QACitation(BaseModel):
    raw_tag: str
    path: str
    line_start: int
    line_end: int


class QAToolTrace(BaseModel):
    step: int
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    output_chars: int = 0


class QASession(BaseModel):
    session_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    title: str = "新对话"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class QAExchange(BaseModel):
    exchange_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    session_id: str = DEFAULT_SESSION_ID
    question: str
    selected_excerpt: str | None = None
    answer: str
    citations: list[QACitation] = Field(default_factory=list)
    tool_history: list[QAToolTrace] = Field(default_factory=list)
    usage: AgentUsage = Field(default_factory=AgentUsage)
    trace_id: str | None = None
    model: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class QAHistoryDoc(BaseModel):
    slug: str
    exchanges: list[QAExchange] = Field(default_factory=list)
    sessions: list[QASession] = Field(default_factory=list)


def derive_session_title(question: str, max_len: int = 36) -> str:
    compact = " ".join(question.strip().split())
    if not compact:
        return "新对话"
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def sync_qa_sessions(doc: QAHistoryDoc) -> QAHistoryDoc:
    """Ensure sessions metadata stays in sync with exchanges (including legacy files)."""
    existing_by_id: dict[str, QASession] = {s.session_id: s for s in doc.sessions}
    grouped: dict[str, list[QAExchange]] = {}
    for ex in doc.exchanges:
        sid = (ex.session_id or "").strip() or DEFAULT_SESSION_ID
        ex.session_id = sid
        grouped.setdefault(sid, []).append(ex)

    synced: list[QASession] = []
    for sid, items in grouped.items():
        first = items[0]
        last = items[-1]
        prev = existing_by_id.get(sid)
        title = prev.title if (prev and prev.title.strip() and prev.title != "新对话") else derive_session_title(first.question)
        synced.append(
            QASession(
                session_id=sid,
                title=title,
                created_at=prev.created_at if prev else first.created_at,
                updated_at=last.created_at,
            )
        )

    synced.sort(key=lambda s: s.updated_at, reverse=True)
    doc.sessions = synced
    return doc


def extract_citations(markdown: str) -> list[QACitation]:
    """Parse ``[raw/file.tex:L10-L25]`` style citations in order of appearance."""
    seen: set[tuple[str, int, int]] = set()
    citations: list[QACitation] = []
    for match in CITATION_RE.finditer(markdown):
        path = match.group(1).strip()
        start = int(match.group(2))
        end = int(match.group(3)) if match.group(3) else start
        if end < start:
            start, end = end, start
        key = (path, start, end)
        if key in seen:
            continue
        seen.add(key)
        citations.append(
            QACitation(
                raw_tag=match.group(0),
                path=path,
                line_start=start,
                line_end=end,
            )
        )
    return citations


def load_qa_history(artifact_dir: Path, slug: str) -> QAHistoryDoc:
    path = artifact_dir / "qa_history.json"
    if not path.is_file():
        return QAHistoryDoc(slug=slug, exchanges=[], sessions=[])
    try:
        doc = QAHistoryDoc.model_validate_json(path.read_text(encoding="utf-8"))
        return sync_qa_sessions(doc)
    except Exception:
        return QAHistoryDoc(slug=slug, exchanges=[], sessions=[])


def save_qa_history(artifact_dir: Path, doc: QAHistoryDoc) -> None:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / "qa_history.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


class PaperQAAgent:
    """Interactive read-only single-paper Q&A agent reusing PaperSandbox."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        agent_loop: PaperAgentLoop | None = None,
        prompt_file: str = DEFAULT_QA_PROMPT,
    ) -> None:
        self.settings = settings or get_settings()
        self.agent_loop = agent_loop or PaperAgentLoop(self.settings, max_steps=min(6, self.settings.agent_max_steps))
        self.prompt_file = prompt_file

    def answer(
        self,
        bundle: PaperAssetsBundle,
        *,
        raw_dir: Path,
        question: str,
        selected_excerpt: str | None = None,
        history: list[dict[str, str]] | None = None,
        model_override: str | None = None,
        session_id: str | None = None,
    ) -> QAExchange:
        prompt_path = resolve_prompt_path(self.settings.resolved_prompts_dir(), self.prompt_file)
        prompt_vars = load_prompt_module(prompt_path)
        system = prompt_vars["paper_qa_agent_system_prompt"].strip()
        user_template = prompt_vars["paper_qa_agent_user_prompt"]

        sandbox = PaperSandbox(
            raw_dir=raw_dir,
            artifact_dir=bundle.artifact_dir,
            max_read_lines=self.settings.agent_max_read_lines,
            max_read_chars=self.settings.agent_max_read_chars,
            max_grep_matches=self.settings.agent_max_grep_matches,
        )
        paper_map = sandbox.build_initial_map(bundle)
        excerpt_block = ""
        if selected_excerpt and selected_excerpt.strip():
            excerpt_block = f"用户在精读笔记中选中的片段：\n> {selected_excerpt.strip()[:1200]}\n"

        user_prompt = (
            user_template.replace("{PAPER_MAP}", paper_map)
            .replace("{EXCERPT_BLOCK}", excerpt_block)
            .replace("{QUESTION}", question.strip())
        )

        trimmed_history = (history or [])[-8:]
        active_model = (model_override or "").strip() or self.settings.model_name
        run_result = self.agent_loop.run(
            slug=bundle.slug,
            system_prompt=system,
            initial_user_prompt=user_prompt,
            sandbox=sandbox,
            history=trimmed_history,
            tags=["paper-qa", "source:raw"],
            metadata={"mode": "single-paper-qa", "has_excerpt": bool(selected_excerpt)},
            model_override=model_override,
            final_step_instruction="你已达到最大检索步数，请立即基于已查到的原文直接回答用户问题并附带 [path:Lstart-Lend] 源码引用；未查到的信息请明确写出“论文未披露（Not in the paper）”。",
        )
        resolved_session_id = (session_id or "").strip() or DEFAULT_SESSION_ID
        return QAExchange(
            session_id=resolved_session_id,
            question=question.strip(),
            selected_excerpt=selected_excerpt.strip() if selected_excerpt and selected_excerpt.strip() else None,
            answer=run_result.content,
            citations=extract_citations(run_result.content),
            tool_history=[
                QAToolTrace(
                    step=rec.step,
                    name=rec.name,
                    arguments=rec.arguments,
                    output_chars=rec.output_chars,
                )
                for rec in run_result.tool_history
            ],
            usage=run_result.usage,
            trace_id=run_result.trace_id,
            model=active_model,
        )
