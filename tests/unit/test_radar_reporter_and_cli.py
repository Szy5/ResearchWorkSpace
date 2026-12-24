from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from unittest.mock import MagicMock

from typer.testing import CliRunner

from paper_wiki.cli.main import app
from paper_wiki.core.config import Settings
from paper_wiki.ingestion.llm_client import LLMClient
from paper_wiki.radar.analyzer import build_weekly_analysis
from paper_wiki.radar.charts import render_weekly_charts
from paper_wiki.radar.models import RadarPaper
from paper_wiki.radar.reporter import compose_weekly_report_markdown, lint_weekly_report
from paper_wiki.radar.service import analyze_week, publish_weekly_report
from paper_wiki.radar.store import RadarStore
from paper_wiki.radar.verifier import parse_arxiv_html
from paper_wiki.radar.watchlist import default_watchlist


class _MockLLMClient(LLMClient):
    def complete(self, system: str, user: str) -> str:
        if "结构化中文速览 JSON" in user:
            return json.dumps(
                {
                    "briefs": [
                        {
                            "arxiv_id": "2612.00001",
                            "title_zh": "图记忆增强智能体推理",
                            "what_it_does": "提出分层图记忆机制，解决长程多轮工具调用中的上下文遗忘问题。",
                            "key_result": "在长程 Agent 基准上成功率提升 11.2%。",
                            "limitation": "高并发图更新带来额外检索延迟。",
                            "tag": "新方法",
                        },
                        {
                            "arxiv_id": "2612.00002",
                            "title_zh": "稀疏 KV 缓存量化加速",
                            "what_it_does": "结合稀疏注意力与混合精度 KV 量化，显著降低长上下文推理显存占用。",
                            "key_result": "128K 上下文显存下降 4 倍，吞吐提升 2.3 倍。",
                            "limitation": "极短序列下量化开销略高于收益。",
                            "tag": "新系统",
                        },
                    ]
                },
                ensure_ascii=False,
            )
        return "本周大盘整体聚焦 Agent 记忆与推理加速两大主线，顶级实验室与开源社区均呈现高开源率特征。"


def test_parse_arxiv_html_extracts_affiliations_and_sections() -> None:
    html = """
    <html><body>
      <div class="ltx_authors">
        <span class="ltx_contact">alice@deepmind.com</span>
        <span class="ltx_role_affiliation">Google DeepMind</span>
      </div>
      <section class="ltx_section">
        <h2>1 Introduction</h2>
        <p>Long-horizon LLM agents struggle with memory retention across multi-turn environments and tool calls. See https://github.com/deepmind/agentmem.</p>
        <a href="https://github.com/deepmind/agentmem">Code</a>
      </section>
      <section class="ltx_section">
        <h2>4 Experiments</h2>
        <p>Our method improves SWE-bench Verified accuracy from 48.2% to 56.4% while cutting token cost by 35%.</p>
      </section>
      <section class="ltx_section">
        <h2>6 Limitations and Conclusion</h2>
        <p>Current graph indexing assumes static tool schemas and incurs extra latency on ultra-short tasks.</p>
      </section>
    </body></html>
    """
    res = parse_arxiv_html("2612.00001", html)
    assert "Google DeepMind" in res.verified_affiliations
    assert "alice@deepmind.com" in res.verified_affiliations
    assert "https://github.com/deepmind/agentmem" in res.code_urls
    assert "56.4%" in res.experiment_highlights
    assert "static tool schemas" in res.limitations_snippet


def test_compose_report_with_mock_llm_and_lint_gate(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    wl = default_watchlist()
    papers = [
        RadarPaper(
            arxiv_id="2612.00001",
            title="GraphMemory Agents",
            abstract="Hierarchical graph memory improves multi-turn agent reasoning.",
            authors=["Alice", "Karthik Narasimhan"],
            primary_category="cs.CL",
            categories=["cs.CL", "cs.AI"],
            url="https://arxiv.org/abs/2612.00001",
            code_urls=["https://github.com/org/graphmem"],
            matched_industry_labs=["Google DeepMind / Google Research"],
            matched_academic_groups=["Princeton NLP / PLI"],
            matched_pis=["Karthik Narasimhan"],
            hf_upvotes=85,
            week_id="2026-W50",
        ),
        RadarPaper(
            arxiv_id="2612.00002",
            title="Sparse KV Quantization",
            abstract="Sparse attention and KV quantization speed up long-context LLM inference.",
            authors=["Bob"],
            primary_category="cs.LG",
            categories=["cs.LG"],
            url="https://arxiv.org/abs/2612.00002",
            hf_upvotes=120,
            week_id="2026-W50",
        ),
    ]

    papers, analysis = build_weekly_analysis(
        week_id="2026-W50",
        start_date=date(2026, 12, 7),
        end_date=date(2026, 12, 13),
        categories=["cs.CL", "cs.LG"],
        papers=papers,
        watchlist=wl,
        historical_by_week={},
        ordered_prev_week_ids=[],
        settings=settings,
        use_cached_embeddings=False,
    )
    week_dir = tmp_path / "artifacts" / ".radar" / "weeks" / "2026-W50"
    charts = render_weekly_charts(analysis, week_dir / "charts")
    analysis = analysis.model_copy(
        update={"chart_files": {k: str(v.relative_to(week_dir)) for k, v in charts.items()}}
    )

    md, used_llm = compose_weekly_report_markdown(
        analysis,
        papers,
        settings=settings,
        llm_client=_MockLLMClient(),
        use_llm=True,
    )
    assert used_llm is True
    assert "## 一、本周 AI 论文全景与研究热点" in md
    assert "## 二、顶级 AI 实验室与高校核心课题组新作" in md
    assert "## 三、Hugging Face 本周热门论文" in md
    assert "2026年12月07日～12月13日" in md
    assert "2026-W50" not in md.splitlines()[0]
    assert "图记忆增强智能体推理" in md
    assert "详见上文第二部分" in md  # 2612.00001 deduplicated in Part 3

    lint = lint_weekly_report(md, analysis, papers, report_dir=week_dir)
    assert lint.ok is True
    assert lint.errors == []
    assert "2612.00001" in lint.cited_arxiv_ids
    assert "2612.00002" in lint.cited_arxiv_ids

    # Verify strict lint catches leaked internal terms and truncated endings
    bad_lint = lint_weekly_report(md + "\n因 prev_week_total 为 null\n- 第 2 名｜", analysis, papers, report_dir=week_dir)
    assert bad_lint.ok is False
    assert any("内部工程术语" in err for err in bad_lint.errors)
    assert any("疑似输出截断" in err for err in bad_lint.errors)


def test_radar_cli_and_local_publish_end_to_end(tmp_path: Path, monkeypatch) -> None:
    artifacts_dir = tmp_path / "artifacts"
    settings = Settings(
        artifacts_dir=artifacts_dir,
        wechat_appid="wx-test",
        wechat_secret="secret-test",
        wechat_author="论文透镜",
    )
    monkeypatch.setattr("paper_wiki.cli.main.get_settings", lambda: settings)

    # Seed one week directly in RadarStore and run CLI commands
    store = RadarStore(settings.resolved_radar_dir())
    store.save_week_papers(
        "2026-W50",
        date(2026, 12, 7),
        date(2026, 12, 13),
        ["cs.CL", "cs.AI"],
        [
            RadarPaper(
                arxiv_id="2612.11111",
                title="Autonomous Knowledge Graph Agents",
                abstract="Agents over dynamic knowledge graphs for complex reasoning.",
                authors=["Alice", "Yu Su"],
                primary_category="cs.CL",
                categories=["cs.CL", "cs.AI"],
                url="https://arxiv.org/abs/2612.11111",
                institutions=["The Ohio State University"],
                hf_upvotes=66,
                week_id="2026-W50",
            )
        ],
    )

    runner = CliRunner()
    res_wl = runner.invoke(app, ["radar", "watchlist", "--init"])
    assert res_wl.exit_code == 0, res_wl.stdout
    assert (settings.resolved_radar_dir() / "watchlist.yaml").is_file()

    res_analyze = runner.invoke(
        app,
        ["radar", "analyze", "--week", "2026-W50", "--no-jev", "--no-html-verify", "--no-llm"],
    )
    assert res_analyze.exit_code == 0, res_analyze.stdout
    assert (settings.resolved_radar_dir() / "weeks" / "2026-W50" / "weekly_report.md").is_file()

    res_list = runner.invoke(app, ["radar", "list"])
    assert res_list.exit_code == 0, res_list.stdout
    assert "2026-W50" in res_list.stdout
    assert "status=report" in res_list.stdout

    # Test local WeChat publish via mocked WeChatClient
    fake_wechat = MagicMock()
    fake_wechat.upload_permanent_image.return_value = "thumb-media-123"
    fake_wechat.upload_article_image.return_value = "https://mmbiz.qpic.cn/chart.png"
    fake_wechat.create_draft.return_value = {"media_id": "draft-media-456"}

    pub_res = publish_weekly_report(
        week_id="2026-W50",
        renderer="local",
        settings=settings,
        wechat_client=fake_wechat,
    )
    assert pub_res.media_id == "draft-media-456"
    assert pub_res.uploaded_image_count >= 1
    assert pub_res.html_path.is_file()
    fake_wechat.create_draft.assert_called_once()
