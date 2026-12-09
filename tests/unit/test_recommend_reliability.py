from __future__ import annotations

from pathlib import Path

from paper_wiki.core.config import Settings
from paper_wiki.discovery import recommend
from paper_wiki.discovery.models import SavedCandidate, SearchCandidate


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        raw_dir=tmp_path / "raw",
        artifacts_dir=tmp_path / "artifacts",
        prompts_dir=Path("prompts"),
        api_key="test",
        typesafe_api_key=None,
    )


def _cand(arxiv_id: str, title: str, abstract: str = "") -> SearchCandidate:
    return SearchCandidate(
        title=title,
        authors=["Alice"],
        year=2026,
        abstract=abstract or title,
        url=f"https://arxiv.org/abs/{arxiv_id}",
        arxiv_id=arxiv_id,
    )


def test_preferences_parse_profile_categories_and_keywords(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    saved = recommend.save_preferences(
        "# 偏好\n"
        "## Research Profile\n"
        "LLM agents and post-training RL.\n"
        "## arXiv Categories\n"
        "- cs.AI\n"
        "- cs.CL\n"
        "## Focus Topics\n"
        "- knowledge graph\n"
        "- agentic retrieval\n"
        "## Exclude Topics\n"
        "- medical imaging\n",
        settings,
    )
    assert "LLM agents" in saved.research_profile
    assert saved.arxiv_categories == ["cs.AI", "cs.CL"]
    assert saved.focus_keywords == ["knowledge graph", "agentic retrieval"]
    assert saved.exclude_keywords == ["medical imaging"]
    loaded = recommend.load_preferences(settings)
    assert loaded.research_profile == saved.research_profile
    assert loaded.arxiv_categories == ["cs.AI", "cs.CL"]


def test_like_dislike_and_read_later_state_roundtrip(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)

    liked = recommend.like_candidate("2612.11111", settings, title="Great Agent Paper", abstract="agent memory")
    assert "2612.11111" in liked.liked_ids
    assert liked.liked_items["2612.11111"].title == "Great Agent Paper"

    # Disliking removes any prior like on the same paper.
    disliked = recommend.dismiss_candidate("2612.11111", settings, title="Great Agent Paper", abstract="agent memory")
    assert "2612.11111" not in disliked.liked_ids
    assert "2612.11111" in disliked.dismissed_ids
    assert "2612.11111" in disliked.dismissed_items

    # Read later persists independently.
    saved = recommend.save_for_later(
        SavedCandidate(arxiv_id="2612.22222", title="Read Me Later", abstract="cool method"),
        settings,
    )
    assert [item.arxiv_id for item in saved.saved_later] == ["2612.22222"]

    removed = recommend.remove_saved_later("2612.22222", settings)
    assert removed.saved_later == []


def test_recommend_filters_dismissed_excluded_and_boosts_focus_without_zotero(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _make_settings(tmp_path)
    recommend.save_preferences(
        "## Research Profile\nKnowledge graph agents.\n"
        "## Focus Topics\n- knowledge graph\n"
        "## Exclude Topics\n- radiology\n",
        settings,
    )
    recommend.dismiss_candidate("2501.00001", settings)

    monkeypatch.setattr(
        recommend.search_facade,
        "daily_candidates",
        lambda query, max_results=200, settings=None: [
            _cand("2501.00001", "Dismissed Paper"),
            _cand("2501.00002", "Radiology Vision Model", "radiology segmentation"),
            _cand("2501.00003", "Plain LLM Paper"),
            _cand("2501.00004", "Knowledge Graph Agent", "knowledge graph reasoning"),
        ],
    )
    monkeypatch.setattr(
        recommend.search_facade,
        "hf_daily_candidates",
        lambda limit=50, settings=None: [],
    )
    monkeypatch.setattr(
        recommend,
        "_rerank",
        lambda candidates, corpus, **kwargs: ([recommend._ranked(c, 5.0, "base") for c in candidates], False),
    )

    snapshot = recommend.run(max_papers=5, settings=settings)
    ids = [c.arxiv_id for c in snapshot.candidates]
    assert ids == ["2501.00004", "2501.00003"]
    assert snapshot.filtered_counts["dismissed"] == 1
    assert snapshot.filtered_counts["excluded_by_preference"] == 1
    assert snapshot.preferences_applied is True
    assert "命中关注：knowledge graph" in snapshot.candidates[0].reason
    assert snapshot.corpus_size >= 1

    state = recommend.load_state(settings)
    assert "arxiv" in state.bookmarks
    assert "profile" in state.bookmarks
    assert "zotero" not in state.bookmarks
    assert "2501.00004" in state.seen_ids

    # Dismissing removes paper from latest.json immediately.
    recommend.dismiss_candidate("2501.00004", settings)
    latest_path = recommend.recommendations_dir(settings) / "latest.json"
    reloaded = recommend.RecommendationSnapshot.model_validate_json(latest_path.read_text(encoding="utf-8"))
    assert [c.arxiv_id for c in reloaded.candidates] == ["2501.00003"]


def test_recommend_reports_unreadable_sources_without_advancing_bookmarks(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _make_settings(tmp_path)

    def fail_arxiv(query, max_results=200, settings=None):
        raise RuntimeError("arxiv timeout")

    def fail_hf(limit=50, settings=None):
        raise RuntimeError("hf 503")

    monkeypatch.setattr(recommend.search_facade, "daily_candidates", fail_arxiv)
    monkeypatch.setattr(recommend.search_facade, "hf_daily_candidates", fail_hf)

    snapshot = recommend.run(max_papers=5, settings=settings)
    statuses = {item.source: item for item in snapshot.source_statuses}
    assert statuses["arxiv"].status == "unreadable"
    assert "arxiv timeout" in statuses["arxiv"].message
    assert statuses["hf_daily"].status == "unreadable"
    assert "hf 503" in statuses["hf_daily"].message
    assert snapshot.degraded is True

    state = recommend.load_state(settings)
    assert "arxiv" not in state.bookmarks
    assert "hf_daily" not in state.bookmarks
