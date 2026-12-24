from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

from paper_wiki.core.config import Settings
from paper_wiki.discovery.models import SearchCandidate
from paper_wiki.radar.harvester import (
    enrich_with_openalex,
    harvest_arxiv_week,
    merge_hf_signals,
    parse_arxiv_atom_entries,
)

SAMPLE_ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2612.01234v2</id>
    <updated>2026-12-09T12:00:00Z</updated>
    <published>2026-12-08T08:00:00Z</published>
    <title>GraphMemory: Agentic Reasoning on Knowledge Graphs</title>
    <summary>We present GraphMemory for LLM agents. Code at https://github.com/acme/graphmemory.</summary>
    <author><name>Jane Doe</name></author>
    <author><name>Jure Leskovec</name></author>
    <arxiv:comment>Accepted at ICLR 2026. Models: https://huggingface.co/acme/graphmemory</arxiv:comment>
    <arxiv:primary_category term="cs.CL"/>
    <category term="cs.CL"/>
    <category term="cs.AI"/>
  </entry>
</feed>
"""


def test_parse_arxiv_atom_entries_extracts_rich_fields() -> None:
    papers = parse_arxiv_atom_entries(SAMPLE_ATOM_XML, week_id="2026-W50")
    assert len(papers) == 1
    paper = papers[0]
    assert paper.arxiv_id == "2612.01234"
    assert paper.version == 2
    assert paper.primary_category == "cs.CL"
    assert paper.categories == ["cs.CL", "cs.AI"]
    assert paper.accepted_venue == "ICLR 2026"
    assert paper.code_urls == ["https://github.com/acme/graphmemory"]
    assert paper.model_urls == ["https://huggingface.co/acme/graphmemory"]
    assert paper.authors == ["Jane Doe", "Jure Leskovec"]


def test_harvest_arxiv_week_paginates_and_deduplicates(monkeypatch) -> None:
    empty_xml = '<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    responses = [SAMPLE_ATOM_XML, empty_xml]
    calls: list[dict] = []

    def fake_get(url: str, *, params: dict, headers: dict, timeout: float):
        calls.append(params)
        resp = MagicMock()
        resp.status_code = 200
        resp.text = responses.pop(0)
        resp.raise_for_status = MagicMock()
        return resp

    monkeypatch.setattr("paper_wiki.radar.harvester.requests.get", fake_get)
    settings = Settings(arxiv_min_interval=0.0)
    papers = harvest_arxiv_week(
        ["cs.CL", "cs.AI"],
        date(2026, 12, 7),
        date(2026, 12, 13),
        week_id="2026-W50",
        settings=settings,
        page_size=1,
    )
    assert len(papers) == 1
    assert len(calls) == 2
    assert calls[0]["start"] == 0
    assert calls[1]["start"] == 1
    assert "submittedDate:[202612070000 TO 202612132359]" in calls[0]["search_query"]


def test_merge_hf_signals_and_openalex_enrichment(monkeypatch) -> None:
    papers = parse_arxiv_atom_entries(SAMPLE_ATOM_XML, week_id="2026-W50")
    hf_map = {
        "2612.01234": SearchCandidate(
            title="GraphMemory",
            arxiv_id="2612.01234",
            upvotes=88,
            num_comments=14,
            organization="Stanford University",
            github_repo="https://github.com/acme/graphmemory",
            github_stars=450,
            source="hf_daily",
        ),
        "2612.99999": SearchCandidate(
            title="HF Exclusive Multimodal Breakthrough",
            arxiv_id="2612.99999",
            abstract="Novel vision-language model.",
            upvotes=120,
            num_comments=20,
            organization="OpenAI",
            source="hf_daily",
        ),
    }

    merged, matched_count = merge_hf_signals(papers, hf_map, week_id="2026-W50")
    assert matched_count == 2
    assert len(merged) == 2
    by_id = {p.arxiv_id: p for p in merged}
    assert by_id["2612.01234"].hf_upvotes == 88
    assert by_id["2612.01234"].github_stars == 450
    assert by_id["2612.99999"].hf_organization == "OpenAI"

    def fake_openalex_get(url: str, *, params: dict, headers: dict, timeout: float):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {
            "results": [
                {
                    "ids": {"arxiv": "https://arxiv.org/abs/2612.01234"},
                    "authorships": [
                        {"institutions": [{"display_name": "Stanford University"}]}
                    ],
                }
            ]
        }
        return resp

    monkeypatch.setattr("paper_wiki.radar.harvester.requests.get", fake_openalex_get)
    enriched, count, warnings = enrich_with_openalex(merged, settings=Settings(radar_openalex_enabled=True))
    assert count == 1
    assert warnings == []
    assert "Stanford University" in {p.arxiv_id: p for p in enriched}["2612.01234"].institutions


def test_harvest_arxiv_week_retries_transient_error(monkeypatch) -> None:
    import requests as req

    attempts = 0

    def fake_get(url: str, *, params: dict, headers: dict, timeout):
        nonlocal attempts
        attempts += 1
        assert headers.get("Connection") == "close"
        assert isinstance(timeout, tuple)
        if attempts == 1:
            raise req.exceptions.ReadTimeout("transient timeout")
        resp = MagicMock()
        resp.status_code = 200
        resp.text = SAMPLE_ATOM_XML
        resp.raise_for_status = MagicMock()
        return resp

    monkeypatch.setattr("paper_wiki.radar.harvester.requests.get", fake_get)
    monkeypatch.setattr("paper_wiki.radar.harvester.time.sleep", lambda _s: None)

    settings = Settings(arxiv_min_interval=0.0, fetch_download_timeout_seconds=30.0)
    papers = harvest_arxiv_week(
        ["cs.CL"],
        date(2026, 12, 7),
        date(2026, 12, 13),
        week_id="2026-W50",
        settings=settings,
        page_size=50,
    )
    assert len(papers) == 1
    assert attempts == 2


def test_harvest_arxiv_week_shrinks_page_size_on_timeout(monkeypatch) -> None:
    import requests as req

    seen_max_results: list[int] = []

    def fake_get(url: str, *, params: dict, headers: dict, timeout):
        seen_max_results.append(int(params["max_results"]))
        if int(params["max_results"]) > 100:
            raise req.exceptions.ReadTimeout("slow 200-entry page")
        resp = MagicMock()
        resp.status_code = 200
        resp.text = SAMPLE_ATOM_XML
        resp.raise_for_status = MagicMock()
        return resp

    monkeypatch.setattr("paper_wiki.radar.harvester.requests.get", fake_get)
    monkeypatch.setattr("paper_wiki.radar.harvester.time.sleep", lambda _s: None)

    settings = Settings(arxiv_min_interval=0.0, fetch_download_timeout_seconds=30.0)
    papers = harvest_arxiv_week(
        ["cs.CL"],
        date(2026, 12, 7),
        date(2026, 12, 13),
        week_id="2026-W50",
        settings=settings,
        page_size=200,
    )
    assert len(papers) == 1
    assert seen_max_results == [200, 200, 200, 100]
