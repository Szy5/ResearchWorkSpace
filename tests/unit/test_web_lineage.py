from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from paper_wiki.core.config import Settings
from paper_wiki.web.app import create_app
from paper_wiki.web.services.lineage_service import LiveLineageService, clean_arxiv_id


def _write_paper(
    artifacts_dir: Path,
    slug: str,
    *,
    title: str,
    year: int = 2026,
    arxiv_id: str = "",
    reviewed: bool = False,
    prior_works: list[dict] | None = None,
    references: list[dict] | None = None,
    pattern: str = "P01",
) -> None:
    paper_dir = artifacts_dir / slug
    (paper_dir / "assets").mkdir(parents=True, exist_ok=True)
    (paper_dir / "manifest.json").write_text(
        json.dumps(
            {
                "slug": slug,
                "paper": {
                    "title": title,
                    "authors": ["Alice"],
                    "year": year,
                    "arxiv_id": arxiv_id,
                    "reviewed": reviewed,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    if prior_works is not None:
        (paper_dir / "prior_works.json").write_text(
            json.dumps(
                {
                    "prior_works": prior_works,
                    "synthesis_narrative": "中文叙述。",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    if references is not None:
        (paper_dir / "assets" / "references.json").write_text(
            json.dumps(references, ensure_ascii=False),
            encoding="utf-8",
        )
    (paper_dir / "sci_pattern.json").write_text(
        json.dumps({"primary_pattern": pattern, "primary_pattern_name": "Agentic Reasoning"}),
        encoding="utf-8",
    )


def test_clean_arxiv_id_normalizes_and_rejects_placeholders() -> None:
    assert clean_arxiv_id("arXiv:2210.03629v2") == "2210.03629"
    assert clean_arxiv_id("https://arxiv.org/pdf/2501.12948v1.pdf") == "2501.12948"
    assert clean_arxiv_id("hep-th/9901001v3") == "hep-th/9901001"
    assert clean_arxiv_id("未知") is None
    assert clean_arxiv_id("Unknown") is None
    assert clean_arxiv_id("N/A") is None
    assert clean_arxiv_id("") is None


def test_live_lineage_links_unreviewed_papers_and_repairs_ids(tmp_path: Path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    # Paper A: unreviewed, cites ReAct (with arxiv_id) and Paper B (in library!)
    _write_paper(
        artifacts_dir,
        "paper-a",
        title="Paper A: Search Agent",
        arxiv_id="2601.00001",
        reviewed=False,
        prior_works=[
            {
                "title": "ReAct: Synergizing Reasoning and Acting",
                "authors": "Yao et al.",
                "year": 2022,
                "arxiv_id": "2210.03629v1",
                "role": "Foundation",
                "relationship_sentence": "Extends ReAct loop.",
            },
            {
                "title": "Paper B: Base Memory",
                "authors": "Bob et al.",
                "year": 2025,
                "arxiv_id": "2506.00002",
                "role": "Baseline",
                "relationship_sentence": "Improves over Paper B.",
            },
        ],
    )
    # Paper B: unreviewed, cites ReAct with dirty "未知" arxiv_id -> should still merge via title & references.json!
    _write_paper(
        artifacts_dir,
        "paper-b",
        title="Paper B: Base Memory",
        arxiv_id="2506.00002",
        reviewed=False,
        prior_works=[
            {
                "title": "ReAct: Synergizing Reasoning and Acting",
                "authors": "Yao et al.",
                "year": 2022,
                "arxiv_id": "未知",
                "role": "Inspiration",
                "relationship_sentence": "Inspired by ReAct.",
            },
            {
                "title": "Reflexion: Verbal RL",
                "authors": "Shinn et al.",
                "year": 2023,
                "arxiv_id": "Unknown",
                "role": "Gap Identification",
                "relationship_sentence": "Addresses Reflexion gap.",
            },
        ],
        references=[
            {
                "title": "Reflexion: Verbal RL",
                "arxiv_id": "2303.11366v2",
                "year": 2023,
            }
        ],
    )

    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=artifacts_dir)
    service = LiveLineageService(settings)

    # Paper A lineage
    lin_a = service.get_paper_lineage("paper-a")
    assert lin_a is not None
    assert len(lin_a.upstream) == 2
    react = lin_a.upstream[0]
    assert react.arxiv_id == "2210.03629"
    assert react.in_library is False
    assert [r.slug for r in react.also_cited_by] == ["paper-b"]

    paper_b_up = lin_a.upstream[1]
    assert paper_b_up.in_library is True
    assert paper_b_up.library_slug == "paper-b"

    # Paper A and Paper B share ReAct -> related
    assert len(lin_a.related) == 1
    assert lin_a.related[0].slug == "paper-b"
    assert lin_a.related[0].shared_count == 1

    # Paper B lineage: downstream should contain Paper A, Reflexion arxiv_id repaired from references.json
    lin_b = service.get_paper_lineage("paper-b")
    assert lin_b is not None
    assert [d.slug for d in lin_b.downstream] == ["paper-a"]
    assert lin_b.upstream[0].arxiv_id == "2210.03629"
    assert lin_b.upstream[1].arxiv_id == "2303.11366"

    # Foundations: ReAct cited 2x (unread), Paper B cited 1x
    foundations = service.get_foundations(only_unread=True, min_citations=2)
    assert foundations.total_papers == 2
    assert foundations.total_foundations == 1
    assert foundations.foundations[0].arxiv_id == "2210.03629"
    assert foundations.foundations[0].cited_count == 2
    assert foundations.foundations[0].roles == {"Foundation": 1, "Inspiration": 1}


def test_lineage_http_endpoints(tmp_path: Path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    _write_paper(
        artifacts_dir,
        "p1",
        title="P1",
        arxiv_id="2601.10001",
        prior_works=[
            {
                "title": "DeepSeek-R1",
                "authors": "DeepSeek",
                "year": 2025,
                "arxiv_id": "2501.12948",
                "role": "Foundation",
                "relationship_sentence": "Uses GRPO.",
            }
        ],
    )
    _write_paper(
        artifacts_dir,
        "p2",
        title="P2",
        arxiv_id="2601.10002",
        prior_works=[
            {
                "title": "DeepSeek-R1",
                "authors": "DeepSeek",
                "year": 2025,
                "arxiv_id": "2501.12948",
                "role": "Baseline",
                "relationship_sentence": "Compares to R1.",
            }
        ],
    )

    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=artifacts_dir)
    app = create_app(settings=settings)
    client = TestClient(app)

    r_404 = client.get("/api/papers/missing-slug/lineage")
    assert r_404.status_code == 404

    r_lin = client.get("/api/papers/p1/lineage")
    assert r_lin.status_code == 200
    body = r_lin.json()
    assert body["slug"] == "p1"
    assert body["related"][0]["slug"] == "p2"

    r_found = client.get("/api/lineage/foundations?only_unread=true&min_citations=2")
    assert r_found.status_code == 200
    f_body = r_found.json()
    assert f_body["total_foundations"] == 1
    assert f_body["foundations"][0]["arxiv_id"] == "2501.12948"
    assert f_body["foundations"][0]["authority_score"] > 0

    r_clusters = client.get("/api/lineage/clusters?min_cluster_size=2")
    assert r_clusters.status_code == 200
    c_body = r_clusters.json()
    assert c_body["clustered_papers"] == 2
    assert len(c_body["clusters"]) == 1
    assert c_body["clusters"][0]["paper_count"] == 2

    r_ego = client.get("/api/papers/p1/ego-graph")
    assert r_ego.status_code == 200
    e_body = r_ego.json()
    assert e_body["slug"] == "p1"
    kinds = {n["kind"] for n in e_body["nodes"]}
    assert {"center", "upstream", "peer"} <= kinds

    r_cg = client.get("/api/lineage/clusters/1/graph")
    assert r_cg.status_code == 200
    cg = r_cg.json()
    assert cg["cluster_id"] == 1
    assert len(cg["nodes"]) == 3  # p1, p2, DeepSeek-R1
    assert len(cg["edges"]) == 2
    assert client.get("/api/lineage/clusters/999/graph").status_code == 404
