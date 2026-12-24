from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from paper_wiki.radar.exceptions import RadarError
from paper_wiki.radar.harvester import match_watchlist
from paper_wiki.radar.models import RadarPaper
from paper_wiki.radar.store import RadarStore, previous_week_ids, resolve_week_window
from paper_wiki.radar.watchlist import default_watchlist, load_watchlist, save_watchlist


def test_week_window_and_shift() -> None:
    wid, start_d, end_d = resolve_week_window("2026-W50")
    assert wid == "2026-W50"
    assert start_d.weekday() == 0
    assert end_d.weekday() == 6
    assert (end_d - start_d).days == 6
    assert previous_week_ids("2026-W50", 3) == ["2026-W49", "2026-W48", "2026-W47"]

    with pytest.raises(RadarError):
        resolve_week_window("2026-50")


def test_watchlist_default_and_yaml_roundtrip(tmp_path: Path) -> None:
    wl = default_watchlist()
    assert len(wl.industry_labs) >= 15
    assert len(wl.academic_groups) >= 25
    assert any(g.id == "osu_nlp" and "Yu Su" in g.pis and g.disambiguate for g in wl.academic_groups)
    assert any(g.id == "zju_kg" and "Huajun Chen" in g.pis for g in wl.academic_groups)

    saved = save_watchlist(wl, tmp_path)
    assert saved.is_file()
    loaded = load_watchlist(tmp_path)
    assert len(loaded.industry_labs) == len(wl.industry_labs)
    assert len(loaded.academic_groups) == len(wl.academic_groups)


def test_watchlist_industry_and_academic_pi_matching_and_disambiguation() -> None:
    wl = default_watchlist()
    papers = [
        RadarPaper(
            arxiv_id="2612.00001",
            title="Reasoning with Graph Memory Agents",
            authors=["Alice Smith", "Bob Lee", "Karthik Narasimhan"],
            primary_category="cs.CL",
            categories=["cs.CL", "cs.AI"],
            institutions=["Princeton University"],
        ),
        RadarPaper(
            arxiv_id="2612.00002",
            title="HippoRAG v2 for Long-Term Agent Memory",
            authors=["Student A", "Yu Su"],
            primary_category="cs.CL",
            categories=["cs.CL"],
            institutions=["The Ohio State University"],
        ),
        RadarPaper(
            arxiv_id="2612.00003",
            title="Unrelated Collision Paper",
            authors=["Student B", "Yu Su"],
            primary_category="cs.CL",
            categories=["cs.CL"],
            institutions=["Unrelated Physics Lab"],
        ),
        RadarPaper(
            arxiv_id="2612.00004",
            title="Middle Author Non-PI Paper",
            authors=["Karthik Narasimhan", "A", "B", "C", "D"],
            primary_category="cs.CL",
            categories=["cs.CL"],
            institutions=["Princeton University"],
        ),
        RadarPaper(
            arxiv_id="2612.00005",
            title="DeepSeek Scaling RLVR",
            authors=["Researcher X"],
            primary_category="cs.LG",
            categories=["cs.LG"],
            hf_organization="deepseek-ai",
        ),
    ]

    matched = match_watchlist(papers, wl)
    by_id = {p.arxiv_id: p for p in matched}

    assert "Princeton NLP / PLI" in by_id["2612.00001"].matched_academic_groups
    assert "Karthik Narasimhan" in by_id["2612.00001"].matched_pis

    # High-collision PI confirmed by affiliation keyword
    assert "OSU NLP (Yu Su)" in by_id["2612.00002"].matched_academic_groups
    assert not by_id["2612.00002"].disambiguation_pending

    # High-collision PI rejected when affiliation clearly belongs elsewhere
    assert by_id["2612.00003"].matched_academic_groups == []

    # PI not in last 3 authors -> ignored
    assert by_id["2612.00004"].matched_academic_groups == []

    # Industry lab matched from HF organization
    assert "DeepSeek" in by_id["2612.00005"].matched_industry_labs


def test_radar_store_sqlite_and_snapshot_roundtrip(tmp_path: Path) -> None:
    store = RadarStore(tmp_path / ".radar")
    p1 = RadarPaper(
        arxiv_id="2612.10001",
        title="Agentic Knowledge Graphs",
        abstract="We build an agent over knowledge graphs.",
        authors=["Alice", "Huajun Chen"],
        primary_category="cs.AI",
        categories=["cs.AI", "cs.CL"],
        submitted_at=datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc),
        matched_academic_groups=["浙大 知识引擎实验室 (ZJUNLP)"],
        hf_upvotes=42,
        week_id="2026-W50",
    )
    path = store.save_week_papers(
        "2026-W50",
        date(2026, 12, 7),
        date(2026, 12, 13),
        ["cs.AI", "cs.CL"],
        [p1],
    )
    assert path.is_file()

    start_d, end_d, cats, loaded = store.load_week_papers("2026-W50")
    assert start_d == date(2026, 12, 7)
    assert end_d == date(2026, 12, 13)
    assert cats == ["cs.AI", "cs.CL"]
    assert len(loaded) == 1
    assert loaded[0].arxiv_id == "2612.10001"

    hist = store.load_historical_papers(["2026-W50", "2026-W49"])
    assert "2026-W50" in hist
    assert "2026-W49" not in hist

    weeks = store.list_weeks()
    assert len(weeks) == 1
    assert weeks[0].week_id == "2026-W50"
    assert weeks[0].academic_hit_count == 1
    assert weeks[0].hf_hit_count == 1
