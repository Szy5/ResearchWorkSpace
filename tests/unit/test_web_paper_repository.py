from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import pytest

from paper_wiki.assets.models import (
    AssetCounts,
    AssetsManifest,
    PaperAssetMeta,
    SourceProvenance,
)
from paper_wiki.core.config import Settings
from paper_wiki.web.services.paper_repository import PaperConflictError, PaperRepository


def _write_demo_artifact(artifacts_dir: Path, slug: str = "demo-paper") -> None:
    artifact_dir = artifacts_dir / slug
    (artifact_dir / "assets" / "figures").mkdir(parents=True)
    manifest = AssetsManifest(
        slug=slug,
        created_at="2026-07-14T00:00:00+00:00",
        updated_at="2026-07-14T00:00:00+00:00",
        paper=PaperAssetMeta(
            title="Demo Paper",
            authors=["Ada Lovelace"],
            abstract="A compact demo artifact.",
            year=2026,
            venue="DemoConf",
            reviewed=False,
            added_date=date(2026, 7, 14),
        ),
        source=SourceProvenance(raw_dir=f"raw/{slug}", entry_file="main.tex"),
        counts=AssetCounts(sections=1, figures=0, references=1),
    )
    (artifact_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    (artifact_dir / "assets" / "paper.md").write_text("# Demo Paper\n", encoding="utf-8")
    (artifact_dir / "assets" / "sections.json").write_text('{"sections": []}', encoding="utf-8")
    (artifact_dir / "assets" / "figures" / "demo.png").write_bytes(b"demo-image")
    (artifact_dir / "assets" / "figures" / "manifest.json").write_text('{"figures": []}', encoding="utf-8")
    (artifact_dir / "assets" / "references.json").write_text(
        '{"references": [{"key": "demo", "title": "Demo Reference"}]}',
        encoding="utf-8",
    )
    (artifact_dir / "summary.md").write_text("# Summary\n", encoding="utf-8")
    (artifact_dir / "prior_works.json").write_text(
        """
{
  "prior_works": [
    {
      "title": "Prior Demo",
      "authors": "Turing",
      "year": 2024,
      "arxiv_id": "",
      "role": "Foundation",
      "relationship_sentence": "It frames the demo."
    }
  ],
  "synthesis_narrative": "Prior Demo frames the demo."
}
""".strip(),
        encoding="utf-8",
    )
    (artifact_dir / "sci_pattern.json").write_text(
        '{"primary_pattern": "P05", "primary_pattern_name": "Data & Evaluation Engineering", '
        '"confidence": "high", "reasoning": "It builds data."}',
        encoding="utf-8",
    )


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        raw_dir=tmp_path / "raw",
        artifacts_dir=tmp_path / "artifacts",
        prompts_dir=Path("prompts"),
        api_key="test",
    )


def test_repository_lists_and_loads_papers(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    repository = PaperRepository(settings)
    items = repository.list_papers()
    detail = repository.get_paper("demo-paper")

    assert [item.slug for item in items] == ["demo-paper"]
    assert items[0].primary_pattern == "P05"
    assert items[0].wechat_published_at is None
    assert detail.meta.title == "Demo Paper"
    assert detail.summary.startswith("# Summary")
    assert detail.references_count == 1


def test_repository_infers_arxiv_id_from_slug_when_blank(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    artifacts_dir = settings.resolved_artifacts_dir()
    _write_demo_artifact(artifacts_dir, slug="2601.12345")
    manifest_path = artifacts_dir / "2601.12345" / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["paper"]["arxiv_id"] = ""
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    repository = PaperRepository(settings)
    item = repository.list_papers()[0]
    detail = repository.get_paper("2601.12345")

    assert item.arxiv_id == "2601.12345"
    assert detail.meta.arxiv_id == "2601.12345"


def test_library_finds_chinese_guide_without_sending_full_note(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    root = settings.resolved_artifacts_dir()
    _write_demo_artifact(root)
    (root / "demo-paper" / "summary.md").write_text(
        "# Demo Paper\n\n> **一句话导读**：跨语言检索\n\n## 结论\n正文", encoding="utf-8"
    )
    item, = PaperRepository(settings).list_papers(query="跨语言")
    assert item.summary_preview == "跨语言检索"


def test_repository_exposes_wechat_published_at(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    artifacts_dir = settings.resolved_artifacts_dir()
    _write_demo_artifact(artifacts_dir)
    wechat_dir = artifacts_dir / "demo-paper" / "wechat"
    wechat_dir.mkdir(parents=True)
    (wechat_dir / "package.json").write_text(
        json.dumps(
            {
                "slug": "demo-paper",
                "title": "Demo",
                "digest": "智能体训练",
                "prepared_at": "2026-11-11T00:00:00+00:00",
                "published_at": "2026-11-11T12:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    items = PaperRepository(settings).list_papers()

    assert items[0].wechat_published_at == "2026-11-11T12:00:00+00:00"
    assert items[0].summary_preview == "Demo · 智能体训练"


def test_repository_rejects_stale_updates(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)

    with pytest.raises(PaperConflictError):
        repository.update_meta("demo-paper", {"reviewed": True}, expected_updated_at="stale")


def test_repository_marks_blog_html_generated(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)

    detail = repository.mark_blog_html_generated("demo-paper", "summary.html")

    assert detail.meta.blog_html_path == "summary.html"
    assert detail.meta.blog_html_generated_at is not None

    refreshed = repository.get_paper("demo-paper")
    assert refreshed.meta.blog_html_path == "summary.html"


def test_repository_validates_slug(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    with pytest.raises(ValueError):
        PaperRepository(settings).get_paper("../demo-paper")


def test_repository_updates_summary_and_manifest_timestamp(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)
    detail = repository.get_paper("demo-paper")

    updated = repository.update_summary("demo-paper", "New summary", expected_updated_at=detail.updated_at)

    assert updated.summary == "New summary\n"
    assert updated.updated_at != detail.updated_at


def test_repository_derives_reviewed_from_both_sub_flags(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)
    detail = repository.get_paper("demo-paper")
    assert detail.meta.reviewed is False

    after_meta = repository.update_meta(
        "demo-paper", {"meta_reviewed": True}, expected_updated_at=detail.updated_at
    )
    assert after_meta.meta.meta_reviewed is True
    assert after_meta.meta.reviewed is False, "only one of the two sub-flags is set so far"

    after_prior_works = repository.update_meta(
        "demo-paper", {"prior_works_reviewed": True}, expected_updated_at=after_meta.updated_at
    )
    assert after_prior_works.meta.prior_works_reviewed is True
    assert after_prior_works.meta.reviewed is True, "both sub-flags are now set"


def test_repository_batch_review_sets_both_review_gates(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)

    [reviewed] = repository.set_reviewed(["demo-paper"], reviewed=True)
    assert reviewed.meta.reviewed is True
    assert reviewed.meta.meta_reviewed is True
    assert reviewed.meta.prior_works_reviewed is True

    [pending] = repository.set_reviewed(["demo-paper"], reviewed=False)
    assert pending.meta.reviewed is False
    assert pending.meta.meta_reviewed is False
    assert pending.meta.prior_works_reviewed is False


def test_legacy_manifest_with_reviewed_true_implicitly_migrates_sub_flags(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    manifest_path = settings.resolved_artifacts_dir() / "demo-paper" / "manifest.json"
    legacy_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    legacy_manifest["paper"]["reviewed"] = True
    manifest_path.write_text(json.dumps(legacy_manifest), encoding="utf-8")

    detail = PaperRepository(settings).get_paper("demo-paper")

    assert detail.meta.reviewed is True
    assert detail.meta.meta_reviewed is True
    assert detail.meta.prior_works_reviewed is True


def test_library_exposes_arxiv_identity_for_candidate_deduplication(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    repository = PaperRepository(settings)
    current = repository.get_paper("demo-paper")
    repository.update_meta("demo-paper", {"arxiv_id": "2501.12345"}, expected_updated_at=current.updated_at)
    assert repository.list_papers()[0].arxiv_id == "2501.12345"


def test_qa_history_supports_multiple_sessions_legacy_migration_and_single_session_delete(tmp_path: Path) -> None:
    from paper_wiki.ingestion.agent.qa_agent import QAExchange

    settings = _settings(tmp_path)
    artifacts_dir = settings.resolved_artifacts_dir()
    _write_demo_artifact(artifacts_dir)
    repository = PaperRepository(settings)

    # Simulate a legacy qa_history.json without sessions or session_id fields.
    legacy_path = artifacts_dir / "demo-paper" / "qa_history.json"
    legacy_path.write_text(
        json.dumps(
            {
                "slug": "demo-paper",
                "exchanges": [
                    {
                        "exchange_id": "legacy-1",
                        "question": "What is the main contribution?",
                        "answer": "A compact demo.",
                        "created_at": "2026-07-14T00:00:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    migrated = repository.get_qa_history("demo-paper")
    assert len(migrated.sessions) == 1
    assert migrated.sessions[0].session_id == "default"
    assert migrated.sessions[0].title == "What is the main contribution?"

    # Append a second independent session.
    repository.append_qa_exchange(
        "demo-paper",
        QAExchange(
            exchange_id="ex-2",
            session_id="s-ablation",
            question="Which ablation matters most?",
            answer="Removing retrieval drops F1 by 6.1%.",
            created_at="2026-07-15T00:00:00+00:00",
        ),
    )

    doc = repository.get_qa_history("demo-paper")
    assert [s.session_id for s in doc.sessions] == ["s-ablation", "default"]
    assert len(doc.exchanges) == 2

    # Delete only the second session; default session remains intact.
    after_single_delete = repository.clear_qa_history("demo-paper", session_id="s-ablation")
    assert [s.session_id for s in after_single_delete.sessions] == ["default"]
    assert [ex.exchange_id for ex in after_single_delete.exchanges] == ["legacy-1"]

    # Full clear removes everything.
    after_full_clear = repository.clear_qa_history("demo-paper")
    assert after_full_clear.sessions == []
    assert after_full_clear.exchanges == []
