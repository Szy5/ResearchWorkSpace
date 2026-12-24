from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from paper_wiki.core.config import Settings
from paper_wiki.ingestion.agent.loop import PaperAgentLoop
from paper_wiki.radar.agent_reporter import RadarAgentReporter
from paper_wiki.radar.analyzer import build_weekly_analysis
from paper_wiki.radar.charts import render_weekly_charts
from paper_wiki.radar.models import RadarPaper
from paper_wiki.radar.sandbox import RadarSandbox, export_week_workspace
from paper_wiki.radar.service import analyze_week, prepare_weekly_wechat
from paper_wiki.radar.store import RadarStore
from paper_wiki.radar.watchlist import default_watchlist
from paper_wiki.web.app import create_app


class _FakeToolCall:
    def __init__(self, call_id: str, name: str, arguments: dict) -> None:
        self.id = call_id
        self.type = "function"
        self.function = SimpleNamespace(name=name, arguments=json.dumps(arguments, ensure_ascii=False))


class _FakeOpenAIClient:
    """Two-turn mock OpenAI client exercising RadarSandbox tools (read_skill + render_chart + write report)."""

    def __init__(self) -> None:
        self.turn = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.turn += 1
        if self.turn == 1:
            msg = SimpleNamespace(
                content="",
                tool_calls=[
                    _FakeToolCall("tc_1", "read_skill", {"name": "academic-blue-charts"}),
                    _FakeToolCall("tc_2", "read_lines", {"path": "workspace/stats.json", "start_line": 1, "end_line": 40}),
                    _FakeToolCall(
                        "tc_3",
                        "render_chart",
                        {
                            "chart_type": "bar",
                            "title": "Top Labs Snapshot",
                            "filename": "custom_labs.png",
                            "labels": ["OpenAI", "OSU NLP"],
                            "values": [3, 2],
                        },
                    ),
                ],
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=msg)],
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40, total_tokens=140),
            )
        final_md = (
            "# 论文透镜周报｜2026-W50 arXiv 前沿雷达（2026-12-07 ~ 2026-12-13）\n\n"
            "## 一、本周 arXiv 宏观大盘与更新趋势\n\n"
            "本周共统计 **2 篇**论文，并按蓝色学术风格生成定制图：\n\n"
            "![定制蓝调统计图](charts/custom_labs.png)\n\n"
            "## 二、顶级实验室与核心学术组风向标\n\n"
            "- **[GraphMemory Agents](https://arxiv.org/abs/2612.00001)** (`arXiv:2612.00001`)\n\n"
            "## 三、Hugging Face 本周社区热榜\n\n"
            "- **#1 [Sparse KV Cache](https://arxiv.org/abs/2612.00002)** (`arXiv:2612.00002`)\n"
        )
        msg = SimpleNamespace(content=final_md, tool_calls=[])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=msg)],
            usage=SimpleNamespace(prompt_tokens=200, completion_tokens=120, total_tokens=320),
        )


def _seed_week(tmp_path: Path) -> tuple[Settings, Path, list[RadarPaper]]:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    store = RadarStore(settings.resolved_radar_dir())
    papers = [
        RadarPaper(
            arxiv_id="2612.00001",
            title="GraphMemory Agents",
            abstract="Hierarchical graph memory improves multi-turn agent reasoning.",
            authors=["Alice", "Yu Su"],
            primary_category="cs.CL",
            categories=["cs.CL", "cs.AI"],
            url="https://arxiv.org/abs/2612.00001",
            institutions=["The Ohio State University"],
            code_urls=["https://github.com/osu/graphmem"],
            hf_upvotes=60,
            week_id="2026-W50",
        ),
        RadarPaper(
            arxiv_id="2612.00002",
            title="Sparse KV Cache",
            abstract="Sparse attention and KV quantization speed up long-context inference.",
            authors=["Bob"],
            primary_category="cs.LG",
            categories=["cs.LG"],
            url="https://arxiv.org/abs/2612.00002",
            hf_upvotes=95,
            week_id="2026-W50",
        ),
    ]
    store.save_week_papers("2026-W50", date(2026, 12, 7), date(2026, 12, 13), ["cs.CL", "cs.LG"], papers)
    return settings, store.week_dir("2026-W50"), papers


def test_radar_sandbox_and_agent_reporter_loop(tmp_path: Path) -> None:
    settings, week_dir, papers = _seed_week(tmp_path)
    wl = default_watchlist()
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
    charts = render_weekly_charts(analysis, week_dir / "charts")
    analysis = analysis.model_copy(
        update={"chart_files": {k: str(v.relative_to(week_dir)) for k, v in charts.items()}}
    )
    export_week_workspace(week_dir, analysis, papers)

    sandbox = RadarSandbox(week_dir=week_dir, papers=papers, project_root=settings.project_root)
    assert "workspace/stats.json" in sandbox.dispatch("list_files", {})
    assert "academic-blue-charts" in sandbox.dispatch("read_skill", {"name": "academic-blue-charts"})
    assert "GraphMemory Agents" in sandbox.dispatch("get_paper", {"arxiv_id": "2612.00001"})
    assert "GraphMemory" in sandbox.dispatch("grep_files", {"pattern": "GraphMemory"})

    loop = PaperAgentLoop(settings, client=_FakeOpenAIClient(), max_steps=4, stream=False)
    reporter = RadarAgentReporter(settings=settings, agent_loop=loop)
    out = reporter.generate(week_dir=week_dir, analysis=analysis, papers=papers)
    assert out.steps == 2
    assert "论文透镜周报" in out.markdown
    assert "custom_labs" in out.custom_charts
    assert (week_dir / "charts" / "custom_labs.png").is_file()


def test_web_radar_router_endpoints(tmp_path: Path) -> None:
    settings, _, _ = _seed_week(tmp_path)
    analyze_week(
        week_id="2026-W50",
        mode="workflow",
        use_jev=False,
        use_html_verify=False,
        use_llm=False,
        use_cached_embeddings=False,
        settings=settings,
    )
    prepare_weekly_wechat(week_id="2026-W50", renderer="local", settings=settings)

    app = create_app(settings=settings)
    client = TestClient(app)

    weeks_resp = client.get("/api/radar/weeks")
    assert weeks_resp.status_code == 200
    assert weeks_resp.json()["weeks"][0]["week_id"] == "2026-W50"

    detail_resp = client.get("/api/radar/weeks/2026-W50")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["total_papers"] == 2
    assert detail["has_html"] is True
    assert "weekly_volume_trend" in detail["charts"]
    assert "track_distribution_donut" in detail["charts"]

    chart_url = detail["charts"]["weekly_volume_trend"]
    chart_resp = client.get(chart_url)
    assert chart_resp.status_code == 200
    assert chart_resp.headers["content-type"] == "image/png"

    html_resp = client.get("/api/radar/weeks/2026-W50/html")
    assert html_resp.status_code == 200
    assert "/api/radar/weeks/2026-W50/charts/" in html_resp.text

    wl_resp = client.get("/api/radar/watchlist")
    assert wl_resp.status_code == 200
    assert wl_resp.json()["industry_lab_count"] >= 15

    save_resp = client.put(
        "/api/radar/weeks/2026-W50/report",
        json={"markdown": detail["report_markdown"] + "\n<!-- edited -->\n"},
    )
    assert save_resp.status_code == 200
    assert save_resp.json()["lint"]["ok"] is True

    # Verify async job submission endpoints (StepSpec compatibility with JobManager)
    run_resp = client.post(
        "/api/radar/run",
        json={
            "week_id": "2026-W50",
            "harvest": False,
            "mode": "workflow",
            "use_jev": False,
            "use_html_verify": False,
            "use_llm": False,
        },
    )
    assert run_resp.status_code == 202
    assert run_resp.json()["target"] == "radar_run"

    prep_resp = client.post(
        "/api/radar/weeks/2026-W50/prepare-wechat",
        json={"renderer": "local"},
    )
    assert prep_resp.status_code == 202
    assert prep_resp.json()["target"] == "radar_wechat_prepare"
