from __future__ import annotations

from pathlib import Path

from paper_wiki.assets.builder import PaperAssetsBuilder
from paper_wiki.assets.lint import lint_paper
from paper_wiki.assets.reader import AssetsReader
from paper_wiki.core.config import Settings


def _build_fixture_bundle(tmp_path: Path):
    settings = Settings(
        project_root=Path.cwd(),
        raw_dir=Path("tests/fixtures"),
        artifacts_dir=tmp_path,
        prompts_dir=Path("prompts"),
        api_key="test",
    )
    PaperAssetsBuilder(settings).build("sample_paper", overwrite=True)
    bundle = AssetsReader(settings).load("sample_paper")
    return settings, bundle


def test_lint_paper_passes_on_clean_grounded_summary(tmp_path: Path) -> None:
    settings, bundle = _build_fixture_bundle(tmp_path)
    bundle.manifest.paper.title = "Sample Graph Paper"
    bundle.manifest.paper.authors = ["Alice", "Bob"]
    bundle.manifest.paper.year = 2024
    bundle.manifest.paper.arxiv_id = "2401.12345"

    clean_summary = (
        "# Sample Graph Paper\n\n"
        + "训练成本仅 $12~$88（平均 $51），本文围绕图检索与多跳推理展开，提出了一种确定性路径规划方法，在多个公开数据集上取得了稳定提升。" * 10
    )
    report = lint_paper(
        bundle,
        raw_dir=settings.resolved_raw_dir() / "sample_paper",
        summary=clean_summary,
        prior_works={"prior_works": [], "synthesis_narrative": "ok"},
    )
    assert report.status == "pass"
    assert report.score == 100
    assert report.stats["errors"] == 0
    assert report.stats["warnings"] == 0


def test_lint_paper_flags_latex_broken_figures_and_ungrounded_numbers(tmp_path: Path) -> None:
    settings, bundle = _build_fixture_bundle(tmp_path)
    fig_dir = bundle.artifact_dir / "assets" / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    (fig_dir / "arch.png").write_bytes(b"\x89PNG\r\n")

    bad_summary = (
        "# Sample\n\n"
        "方法使用公式 $x = \\frac{1}{2}$ 并提升了 99.87% 和 77.65%。\n\n"
        "![图 1](assets/figures/arch.png)\n"
        "![图 2](assets/figures/arch.png)\n"
        "![图 3](assets/figures/missing.png)\n"
        + "背景说明文本。" * 60
    )
    prior_works = {
        "prior_works": [
            {
                "title": "Completely Unrelated Phantom Paper XYZ",
                "authors": "Ghost",
                "year": 2020,
                "arxiv_id": "",
                "role": "baseline",
                "relationship_sentence": "Test",
            }
        ],
        "synthesis_narrative": "Narrative",
    }

    report = lint_paper(
        bundle,
        raw_dir=settings.resolved_raw_dir() / "sample_paper",
        summary=bad_summary,
        prior_works=prior_works,
    )
    codes = {item.code for item in report.findings}
    assert report.status == "error"
    assert "broken_figures" in codes
    assert "duplicate_figures" in codes
    assert "latex_artifacts" in codes
    assert "ungrounded_numbers" in codes
    if bundle.references.references:
        assert "unaligned_prior_works" in codes
