from __future__ import annotations

from pathlib import Path
import ssl
import threading
import time
from types import SimpleNamespace

from paper_wiki.assets.builder import PaperAssetsBuilder
from paper_wiki.assets.reader import AssetsReader
from paper_wiki.core import progress
from paper_wiki.core.config import Settings
from paper_wiki.ingestion.agent.loop import PaperAgentLoop
from paper_wiki.ingestion.agent.qa_agent import PaperQAAgent, extract_citations
from paper_wiki.ingestion.agent.sandbox import PaperSandbox
from paper_wiki.web.services.job_manager import JobManager


class _FakeCompletions:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        return self._responses.pop(0)


class _FakeOpenAIClient:
    def __init__(self, responses: list[object]) -> None:
        self.chat = SimpleNamespace(completions=_FakeCompletions(responses))


def _make_response(content: str, tool_calls: list[object] | None = None, prompt_tokens: int = 120, completion_tokens: int = 40):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tool_calls or []),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            prompt_tokens_details=SimpleNamespace(cached_tokens=20),
        ),
    )


def _make_tool_call(call_id: str, name: str, arguments: str):
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def test_extract_citations_parses_and_deduplicates() -> None:
    text = (
        "实验结果显示准确率提升 [raw/main.tex:L12-L20]，并在附录 [assets/paper.md:L5] 说明。"
        "重复引用 [raw/main.tex:L12-L20] 与倒序 [raw/exp.tex:L30-L15]。"
    )
    cites = extract_citations(text)
    assert [(c.path, c.line_start, c.line_end) for c in cites] == [
        ("raw/main.tex", 12, 20),
        ("assets/paper.md", 5, 5),
        ("raw/exp.tex", 15, 30),
    ]


def test_agent_loop_emits_events_and_respects_cancellation(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "main.tex").write_text("\\section{Intro}\nHello world.\n", encoding="utf-8")
    artifact_dir = tmp_path / "artifacts"
    (artifact_dir / "assets").mkdir(parents=True)
    sandbox = PaperSandbox(raw_dir=raw_dir, artifact_dir=artifact_dir)

    settings = Settings(project_root=Path.cwd(), raw_dir=tmp_path, artifacts_dir=tmp_path, prompts_dir=Path("prompts"), api_key="test")
    client = _FakeOpenAIClient(
        [
            _make_response("", [_make_tool_call("tc-1", "read_lines", '{"path": "raw/main.tex", "start_line": 1, "end_line": 5}')]),
            _make_response("答案在这里 [raw/main.tex:L1-L2]。"),
        ]
    )
    loop = PaperAgentLoop(settings=settings, client=client, max_steps=4, stream=False)

    events: list[tuple[str, dict]] = []
    result = loop.run(
        slug="demo",
        system_prompt="sys",
        initial_user_prompt="user",
        sandbox=sandbox,
        on_event=lambda t, d: events.append((t, d)),
    )
    event_types = [t for t, _ in events]
    assert "agent.step_started" in event_types
    assert "agent.tool_use" in event_types
    assert "agent.tool_result" in event_types
    assert "agent.message" in event_types
    assert "agent.usage" in event_types
    assert result.usage.tool_calls == 1

    # Verify cancellation aborts before calling LLM.
    client2 = _FakeOpenAIClient([_make_response("should not run")])
    loop2 = PaperAgentLoop(settings=settings, client=client2, max_steps=4, stream=False)
    try:
        loop2.run(
            slug="demo",
            system_prompt="sys",
            initial_user_prompt="user",
            sandbox=sandbox,
            should_cancel=lambda: True,
        )
        assert False, "Expected JobCancelledError"
    except progress.JobCancelledError:
        assert client2.chat.completions.calls == 0


def test_qa_agent_answers_with_citations(tmp_path: Path) -> None:
    settings = Settings(
        project_root=Path.cwd(),
        raw_dir=Path("tests/fixtures"),
        artifacts_dir=tmp_path,
        prompts_dir=Path("prompts"),
        api_key="test",
    )
    PaperAssetsBuilder(settings).build("sample_paper", overwrite=True)
    bundle = AssetsReader(settings).load("sample_paper")

    client = _FakeOpenAIClient(
        [
            _make_response("", [_make_tool_call("tc-1", "list_files", '{"scope": "raw"}')]),
            _make_response("核心方法基于图游走 [raw/main.tex:L1-L10]。"),
        ]
    )
    qa_agent = PaperQAAgent(settings=settings, agent_loop=PaperAgentLoop(settings=settings, client=client, max_steps=4, stream=False))
    exchange = qa_agent.answer(
        bundle,
        raw_dir=settings.resolved_raw_dir() / "sample_paper",
        question="方法核心是什么？",
        selected_excerpt="核心思路片段",
    )
    assert "图游走" in exchange.answer
    assert len(exchange.citations) == 1
    assert exchange.citations[0].path == "raw/main.tex"
    assert exchange.tool_history[0].name == "list_files"


def test_job_manager_streams_events_and_cancels_running_job(tmp_path: Path) -> None:
    manager = JobManager(max_workers=1, storage_dir=tmp_path / ".jobs")
    started = threading.Event()
    try:
        def slow_task():
            started.set()
            progress.emit_event("agent.thinking", step=1)
            for _ in range(50):
                progress.check_cancelled()
                time.sleep(0.02)
            return {"ok": True}

        job = manager.submit(slug="demo", target="ingest", task=slow_task)
        assert started.wait(timeout=2.0)
        manager.cancel(job.job_id)

        streamed = [ev for ev in manager.subscribe(job.job_id, heartbeat_seconds=0.1) if ev is not None]
        types = [ev.type for ev in streamed]
        assert "job.created" in types
        assert "job.cancelled" in types
        final = manager.get(job.job_id)
        assert final.status == "cancelled"
    finally:
        manager.shutdown()


def test_agent_loop_retries_transient_ssl_error_mid_stream(tmp_path: Path, monkeypatch) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "main.tex").write_text("\\section{Intro}\nHello.\n", encoding="utf-8")
    artifact_dir = tmp_path / "artifacts"
    (artifact_dir / "assets").mkdir(parents=True)
    sandbox = PaperSandbox(raw_dir=raw_dir, artifact_dir=artifact_dir)
    settings = Settings(project_root=Path.cwd(), raw_dir=tmp_path, artifacts_dir=tmp_path, prompts_dir=Path("prompts"), api_key="test")

    class _FlakyStream:
        def __iter__(self):
            raise ssl.SSLError("[SSL] record layer failure")
            yield  # pragma: no cover

    client = _FakeOpenAIClient([_FlakyStream(), _make_response("重试后成功输出 [raw/main.tex:L1-L2]。")])
    monkeypatch.setattr("paper_wiki.ingestion.agent.loop.time.sleep", lambda _: None)
    loop = PaperAgentLoop(settings=settings, client=client, max_steps=3, stream=True)
    result = loop.run(slug="demo", system_prompt="sys", initial_user_prompt="user", sandbox=sandbox)
    assert "重试后成功输出" in result.content
    assert client.chat.completions.calls == 2
