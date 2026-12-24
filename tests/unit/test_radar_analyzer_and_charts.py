from __future__ import annotations

from datetime import date
from pathlib import Path

from paper_wiki.core.config import Settings
from paper_wiki.radar.analyzer import build_weekly_analysis, spotlight_arxiv_ids
from paper_wiki.radar.charts import render_weekly_charts
from paper_wiki.radar.models import RadarPaper
from paper_wiki.radar.referee import evaluate_weekly_papers_with_jev
from paper_wiki.radar.watchlist import default_watchlist


def _make_sample_papers(week_id: str, prefix: str = "2612") -> list[RadarPaper]:
    return [
        RadarPaper(
            arxiv_id=f"{prefix}.00001",
            title="GRPO Reasoning for Agentic Tool Use",
            abstract="Reinforcement learning with verifiable rewards improves multi-turn tool use agents on SWE-bench.",
            authors=["Alice", "Karthik Narasimhan"],
            primary_category="cs.CL",
            categories=["cs.CL", "cs.AI"],
            code_urls=["https://github.com/org/grpo-agent"],
            matched_industry_labs=["Google DeepMind / Google Research"],
            matched_academic_groups=["Princeton NLP / PLI"],
            matched_pis=["Karthik Narasimhan"],
            hf_upvotes=95,
            week_id=week_id,
        ),
        RadarPaper(
            arxiv_id=f"{prefix}.00002",
            title="Test-Time Scaling for Verifiable Math Reasoning",
            abstract="Test-time compute scaling with GRPO and verifiable rewards boosts reasoning accuracy.",
            authors=["Bob", "Researcher Y"],
            primary_category="cs.LG",
            categories=["cs.LG", "cs.AI"],
            matched_industry_labs=["Google DeepMind / Google Research"],
            hf_upvotes=60,
            week_id=week_id,
        ),
        RadarPaper(
            arxiv_id=f"{prefix}.00003",
            title="GraphRAG Memory Compression for Long-Horizon Agents",
            abstract="Knowledge graph episodic memory and retrieval-augmented generation reduce agent hallucinations.",
            authors=["Carol", "Yu Su"],
            primary_category="cs.CL",
            categories=["cs.CL", "cs.IR"],
            code_urls=["https://github.com/osu/graphrag-mem"],
            matched_academic_groups=["OSU NLP (Yu Su)"],
            matched_pis=["Yu Su"],
            hf_upvotes=40,
            week_id=week_id,
        ),
        RadarPaper(
            arxiv_id=f"{prefix}.00004",
            title="Knowledge Graph Neuro-Symbolic Reasoning at Scale",
            abstract="Structured knowledge graph reasoning with neuro-symbolic memory improves entity linking.",
            authors=["Dave", "Huajun Chen"],
            primary_category="cs.AI",
            categories=["cs.AI", "cs.CL"],
            matched_academic_groups=["浙大 知识引擎实验室 (ZJUNLP)"],
            matched_pis=["Huajun Chen"],
            hf_upvotes=15,
            week_id=week_id,
        ),
        RadarPaper(
            arxiv_id=f"{prefix}.00005",
            title="Independent Breakout: Sparse KV-Cache Quantization",
            abstract="Sparse attention and KV cache quantization cut long-context LLM inference memory by 4x.",
            authors=["Eve", "Frank"],
            primary_category="cs.LG",
            categories=["cs.LG"],
            code_urls=["https://github.com/indie/kv-quant"],
            hf_upvotes=110,
            week_id=week_id,
        ),
        RadarPaper(
            arxiv_id=f"{prefix}.00006",
            title="Efficient MoE Serving with Speculative Decoding",
            abstract="Mixture of experts serving combined with speculative decoding accelerates inference.",
            authors=["Grace"],
            primary_category="cs.LG",
            categories=["cs.LG"],
            week_id=week_id,
        ),
    ]


def test_jev_referee_scores_candidates_concurrently(monkeypatch) -> None:
    wl = default_watchlist()
    papers = _make_sample_papers("2026-W50")

    def fake_call_jev(state: str, questions: dict, *, settings: Settings) -> dict:
        return {
            "quality": {"score": 2.7, "confidence": 0.9},
            "novelty": {"score": 2.4, "confidence": 0.85},
            "phd_must_read": {"noul": 0.82},
            "paper_type": {"choice": "method"},
            "research_track": {"choice": "agent"},
        }

    monkeypatch.setattr("paper_wiki.radar.referee.call_jev_system_one", fake_call_jev)
    settings = Settings(typesafe_api_key="test-key", jev_max_workers=2)
    scored, count = evaluate_weekly_papers_with_jev(papers, wl, settings=settings, enabled=True)
    # 5 high-signal papers (HF / lab / academic / code) are recalled; the 6th low-signal paper is skipped
    assert count == 5
    by_id = {p.arxiv_id: p for p in scored}
    assert by_id["2612.00001"].jev_quality == 0.9
    assert by_id["2612.00001"].paper_type == "Method"
    assert by_id["2612.00001"].composite_score > 7.0
    assert by_id["2612.00006"].jev_quality is None
    assert by_id["2612.00006"].composite_score > 0.0


def test_weekly_analysis_deduplication_and_chart_rendering(tmp_path: Path) -> None:
    wl = default_watchlist()
    curr_papers = _make_sample_papers("2026-W50", "2612")
    prev_papers = _make_sample_papers("2026-W49", "2611")[:4]
    settings = Settings(radar_max_papers_per_lab=2, radar_hf_top_n=5)

    updated_papers, analysis = build_weekly_analysis(
        week_id="2026-W50",
        start_date=date(2026, 12, 7),
        end_date=date(2026, 12, 13),
        categories=["cs.AI", "cs.CL", "cs.LG"],
        papers=curr_papers,
        watchlist=wl,
        historical_by_week={"2026-W49": prev_papers},
        ordered_prev_week_ids=["2026-W49"],
        settings=settings,
        use_cached_embeddings=False,
    )

    assert len(updated_papers) == 6
    assert analysis.stats.total_papers == 6
    assert analysis.stats.prev_week_total == 4
    assert analysis.stats.wow_delta_pct == 50.0
    assert analysis.stats.code_paper_count == 3
    assert len(analysis.industry_groups) == 1
    assert len(analysis.academic_groups) == 3

    # Paper 2612.00001 is featured in Part 2 -> Part 3 HF list marks it as covered_in_part2
    hf_by_id = {item.arxiv_id: item for item in analysis.hf_highlights}
    assert hf_by_id["2612.00005"].rank == 1
    assert not hf_by_id["2612.00005"].covered_in_part2
    assert hf_by_id["2612.00001"].covered_in_part2 is True

    spotlights = spotlight_arxiv_ids(analysis)
    assert "2612.00005" in spotlights
    assert len(spotlights) == len(set(spotlights))

    charts = render_weekly_charts(analysis, tmp_path / "charts")
    assert "weekly_volume_trend" in charts
    assert "top_labs_activity" in charts
    for chart_path in charts.values():
        assert chart_path.is_file()
        assert chart_path.stat().st_size > 1000
