from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient

from paper_wiki.assets.builder import PaperAssetsBuilder
from paper_wiki.core.config import Settings
from paper_wiki.discovery import search as discovery_search
from paper_wiki.discovery.models import SearchCandidate
from paper_wiki.ingestion.agent.qa_agent import QACitation, QAExchange
from paper_wiki.web.app import create_app
from paper_wiki.web.services.job_manager import JobManager


class _StubQAAgent:
    def answer(self, bundle, *, raw_dir, question, selected_excerpt=None, history=None, model_override=None):
        return QAExchange(
            question=question,
            selected_excerpt=selected_excerpt,
            answer="实验表格显示 F1=91.2% [raw/main.tex:L1-L5]。",
            citations=[QACitation(raw_tag="[raw/main.tex:L1-L5]", path="raw/main.tex", line_start=1, line_end=5)],
            model=model_override or "stub-model",
        )


def _setup_client(tmp_path: Path):
    settings = Settings(
        project_root=Path.cwd(),
        raw_dir=Path("tests/fixtures"),
        artifacts_dir=tmp_path,
        prompts_dir=Path("prompts"),
        api_key="test",
    )
    PaperAssetsBuilder(settings).build("sample_paper", overwrite=True)
    (tmp_path / "sample_paper" / "summary.md").write_text(
        "# Sample Paper\n\n" + "内容概要说明。" * 80 + "\n",
        encoding="utf-8",
    )
    job_manager = JobManager(max_workers=1, storage_dir=tmp_path / ".jobs")
    app = create_app(
        settings=settings,
        qa_agent_factory=lambda: _StubQAAgent(),  # type: ignore[arg-type]
        job_manager=job_manager,
    )
    return TestClient(app), job_manager


def test_p0_p1_web_routes_end_to_end(tmp_path: Path, monkeypatch) -> None:
    client, job_manager = _setup_client(tmp_path)
    try:
        # 1. Instant arXiv lookup preview
        monkeypatch.setattr(
            discovery_search,
            "lookup_arxiv",
            lambda arxiv_id, settings=None: SearchCandidate(
                title="Attention Is All You Need",
                authors=["Vaswani"],
                year=2017,
                abstract="Transformer architecture.",
                url="https://arxiv.org/abs/1706.03762",
                arxiv_id="1706.03762",
            ),
        )
        lookup_res = client.get("/api/search/arxiv/1706.03762")
        assert lookup_res.status_code == 200
        assert lookup_res.json()["title"] == "Attention Is All You Need"

        # 2. Deterministic lint endpoint + embedded in paper detail + PDF endpoint
        detail_res = client.get("/api/papers/sample_paper")
        assert detail_res.status_code == 200
        assert detail_res.json()["lint"]["score"] >= 0
        assert detail_res.json()["has_pdf"] is False
        assert client.get("/api/papers/sample_paper/pdf").status_code == 404
        lint_res = client.get("/api/papers/sample_paper/lint")
        assert lint_res.status_code == 200
        assert "findings" in lint_res.json()

        # 3. Source snippet lookup + path traversal rejection
        src_res = client.get("/api/papers/sample_paper/source", params={"path": "raw/main.tex", "start_line": 1, "end_line": 5})
        assert src_res.status_code == 200
        assert src_res.json()["path"] == "raw/main.tex"
        assert len(src_res.json()["lines"]) >= 1
        bad_src = client.get("/api/papers/sample_paper/source", params={"path": "../secret.txt"})
        assert bad_src.status_code in {400, 422}

        # 4. Paper Copilot QA job + SSE stream + history persistence
        ask_res = client.post("/api/papers/sample_paper/ask", json={"question": "F1 是多少？"})
        assert ask_res.status_code == 202
        job_id = ask_res.json()["job_id"]
        for _ in range(50):
            job_res = client.get(f"/api/jobs/{job_id}").json()
            if job_res["status"] == "succeeded":
                break
            time.sleep(0.02)
        assert job_res["status"] == "succeeded"

        events_res = client.get(f"/api/jobs/{job_id}/events")
        assert events_res.status_code == 200
        assert any(ev["type"] == "job.succeeded" for ev in events_res.json())

        stream_res = client.get(f"/api/jobs/{job_id}/stream")
        assert stream_res.status_code == 200
        assert "text/event-stream" in stream_res.headers["content-type"]
        assert "event: job.succeeded" in stream_res.text

        qa_res = client.get("/api/papers/sample_paper/qa")
        assert qa_res.status_code == 200
        assert len(qa_res.json()["exchanges"]) == 1
        assert qa_res.json()["exchanges"][0]["citations"][0]["path"] == "raw/main.tex"

        clear_res = client.delete("/api/papers/sample_paper/qa")
        assert clear_res.status_code == 200
        assert clear_res.json()["exchanges"] == []

        # 5. Recommendations preferences & dismiss endpoints
        pref_put = client.put(
            "/api/recommendations/preferences",
            json={"content": "## Focus Topics\n- graph rag\n## Exclude Topics\n- survey\n"},
        )
        assert pref_put.status_code == 200
        assert pref_put.json()["focus_keywords"] == ["graph rag"]

        dismiss_res = client.post("/api/recommendations/dismiss", json={"arxiv_id": "2501.99999"})
        assert dismiss_res.status_code == 200
        assert "2501.99999" in dismiss_res.json()["dismissed_ids"]

        undismiss_res = client.delete("/api/recommendations/dismiss/2501.99999")
        assert undismiss_res.status_code == 200
        assert "2501.99999" not in undismiss_res.json()["dismissed_ids"]
    finally:
        job_manager.shutdown()


def test_selected_model_is_per_question(tmp_path: Path, monkeypatch) -> None:
    from paper_wiki.web.services import qa_models

    monkeypatch.setattr(qa_models, "_discover", lambda _: ["gemini-2.5-flash"])
    client, _ = _setup_client(tmp_path)
    with client:
        for payload in ({"model": "gemini-2.5-flash"}, {}):
            job = client.post("/api/papers/sample_paper/ask", json={"question": "F1?", **payload}).json()
            for _ in range(50):
                status = client.get(f"/api/jobs/{job['job_id']}").json()["status"]
                if status == "succeeded":
                    break
                time.sleep(0.02)
            assert status == "succeeded"
        history = client.get("/api/papers/sample_paper/qa").json()["exchanges"]
        assert [turn["model"] for turn in history] == ["gemini-2.5-flash", "stub-model"]
