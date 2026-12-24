"""AgentLoop-based weekly report writer reusing PaperAgentLoop + RadarSandbox."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic import BaseModel, Field

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.agent.loop import AgentUsage, PaperAgentLoop
from paper_wiki.ingestion.prompt_loader import load_prompt_module, resolve_prompt_path
from paper_wiki.radar.models import RadarPaper, WeeklyRadarAnalysis
from paper_wiki.radar.sandbox import RADAR_TOOL_SCHEMAS, RadarSandbox, export_week_workspace

logger = logging.getLogger(__name__)

DEFAULT_RADAR_AGENT_PROMPT = "radar_weekly_agent_v1.py"


class RadarAgentReportOutput(BaseModel):
    markdown: str
    steps: int
    usage: AgentUsage = Field(default_factory=AgentUsage)
    trace_id: str | None = None
    custom_charts: dict[str, Path] = Field(default_factory=dict)


class RadarAgentReporter:
    """Explore a prepared weekly radar folder via PaperAgentLoop and write weekly_report.md."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        agent_loop: PaperAgentLoop | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.agent_loop = agent_loop or PaperAgentLoop(
            self.settings,
            max_steps=max(12, self.settings.agent_max_steps),
        )

    def generate(
        self,
        *,
        week_dir: Path,
        analysis: WeeklyRadarAnalysis,
        papers: list[RadarPaper],
        prompt_file: str | None = None,
    ) -> RadarAgentReportOutput:
        export_week_workspace(week_dir, analysis, papers)
        prompt_name = prompt_file or DEFAULT_RADAR_AGENT_PROMPT
        prompt_path = resolve_prompt_path(self.settings.resolved_prompts_dir(), prompt_name)
        prompt_vars = load_prompt_module(prompt_path)

        system_prompt = prompt_vars["radar_weekly_agent_system_prompt"].strip()
        user_template = prompt_vars["radar_weekly_agent_user_prompt"]

        sandbox = RadarSandbox(
            week_dir=week_dir,
            papers=papers,
            project_root=self.settings.project_root,
            max_read_lines=max(260, self.settings.agent_max_read_lines),
            max_read_chars=max(18000, self.settings.agent_max_read_chars),
            max_grep_matches=self.settings.agent_max_grep_matches,
        )
        week_map = sandbox.build_initial_map(analysis)
        initial_user = user_template.replace("{WEEK_MAP}", week_map)

        run_result = self.agent_loop.run(
            slug=f"radar-{analysis.week_id}",
            system_prompt=system_prompt,
            initial_user_prompt=initial_user,
            sandbox=sandbox,
            tool_schemas=RADAR_TOOL_SCHEMAS,
            max_tokens=16000,
            tags=["weekly-radar", "radar-agent"],
            metadata={
                "week_id": analysis.week_id,
                "total_papers": analysis.stats.total_papers,
                "industry_groups": len(analysis.industry_groups),
                "academic_groups": len(analysis.academic_groups),
                "hf_highlights": len(analysis.hf_highlights),
            },
            final_step_instruction=(
                "你已达到最大探索步数，请立即基于已读取的工作区数据直接输出最终完整的三段式周报 Markdown"
                "（以 `# 论文透镜周报｜...` 开头，不要再调用任何工具）。"
            ),
        )

        raw = run_result.content.lstrip()
        h1_idx = raw.find("\n# ")
        if not raw.startswith("# ") and 0 <= h1_idx <= 300:
            raw = raw[h1_idx + 1 :]

        logger.info(
            "Radar Agent 周报生成完成：week=%s, chars=%d, steps=%d, custom_charts=%d",
            analysis.week_id,
            len(raw),
            run_result.steps,
            len(sandbox.rendered_custom_charts),
        )
        return RadarAgentReportOutput(
            markdown=raw.strip() + "\n",
            steps=run_result.steps,
            usage=run_result.usage,
            trace_id=run_result.trace_id,
            custom_charts=sandbox.rendered_custom_charts,
        )
