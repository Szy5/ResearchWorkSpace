from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from paper_wiki.core.config import Settings
from paper_wiki.discovery import jev_reranker, recommend
from paper_wiki.discovery.models import SearchCandidate, TasteEntry


def test_time_decay_weights_sum_to_one() -> None:
    weights = recommend._time_decay_weights(3)

    assert round(sum(weights), 10) == 1
    assert weights[0] > weights[1] > weights[2]


def test_rerank_degrades_when_model_fails(monkeypatch) -> None:
    candidates = [
        SearchCandidate(title="A", abstract="alpha"),
        SearchCandidate(title="B", abstract="beta"),
    ]
    corpus = [TasteEntry(title="C", abstract="corpus", date_added=datetime.now(timezone.utc))]

    class BrokenModel:
        def __init__(self, model_name: str) -> None:
            raise RuntimeError("missing torch")

    monkeypatch.setitem(
        __import__("sys").modules,
        "sentence_transformers",
        type("M", (), {"SentenceTransformer": BrokenModel}),
    )

    ranked, degraded = recommend._rerank(candidates, corpus)

    assert degraded is True
    assert [candidate.title for candidate in ranked] == ["A", "B"]
    assert [candidate.score for candidate in ranked] == [0.0, 0.0]


def test_rerank_reason_wraps_title_in_quotes_not_book_marks(monkeypatch) -> None:
    candidates = [SearchCandidate(title="Candidate", abstract="graph reasoning")]
    corpus = [TasteEntry(title="Best Match", abstract="graph reasoning", date_added=datetime.now(timezone.utc))]

    class FakeModel:
        def __init__(self, model_name: str) -> None:
            pass

        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0] for _ in texts]

    monkeypatch.setitem(
        __import__("sys").modules,
        "sentence_transformers",
        type("M", (), {"SentenceTransformer": FakeModel}),
    )

    ranked, degraded = recommend._rerank(candidates, corpus, model_name="does-not-matter")

    assert degraded is False
    assert '"Best Match"' in ranked[0].reason
    assert "《" not in ranked[0].reason
    assert "》" not in ranked[0].reason


def test_run_writes_recommendation_snapshot_with_jev_and_hf(monkeypatch, tmp_path: Path) -> None:
    settings = Settings(
        project_root=tmp_path,
        raw_dir=tmp_path / "raw",
        artifacts_dir=tmp_path / "artifacts",
        typesafe_api_key="test-jev-key",
    )
    arxiv_cands = [
        SearchCandidate(title="ArXiv Method Paper", abstract="agent memory", arxiv_id="2612.00001"),
        SearchCandidate(title="HF Overlap Paper", abstract="long context reasoning", arxiv_id="2612.00002"),
    ]
    hf_cands = [
        SearchCandidate(
            title="HF Overlap Paper",
            abstract="long context reasoning",
            arxiv_id="2612.00002",
            source="hf_daily",
            venue="HF Daily",
            upvotes=88,
        )
    ]

    monkeypatch.setattr(recommend.search_facade, "daily_candidates", lambda *args, **kwargs: arxiv_cands)
    monkeypatch.setattr(recommend.search_facade, "hf_daily_candidates", lambda *args, **kwargs: hf_cands)
    monkeypatch.setattr(
        recommend,
        "_rerank",
        lambda cands, corpus, **kwargs: ([recommend._ranked(c, 5.0, "") for c in cands], False),
    )

    def fake_eval(candidate, **kwargs):
        if candidate.arxiv_id == "2612.00002":
            return jev_reranker.JevEvalResult(
                relevance=0.95, quality=0.88, must_read=0.82, paper_type="method", confidence=0.95
            )
        return jev_reranker.JevEvalResult(
            relevance=0.55, quality=0.60, must_read=0.30, paper_type="survey", confidence=0.85
        )

    monkeypatch.setattr(jev_reranker, "evaluate_paper_with_jev", fake_eval)

    snapshot = recommend.run(max_papers=5, settings=settings)

    latest = tmp_path / "artifacts" / ".recommendations" / "latest.json"
    assert latest.exists()
    assert snapshot.jev_used is True
    assert snapshot.jev_evaluated_count == 2
    assert snapshot.candidates[0].arxiv_id == "2612.00002"
    assert snapshot.candidates[0].paper_type == "method"
    assert snapshot.candidates[0].upvotes == 88
    assert "Jev 匹配 95%" in snapshot.candidates[0].reason
    assert len(snapshot.trending_candidates) == 1
    assert snapshot.trending_candidates[0].arxiv_id == "2612.00002"
