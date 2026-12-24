"""Read/chart sandbox allowing PaperAgentLoop to explore a weekly radar folder and invoke chart skills."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from paper_wiki.radar.charts import (
    format_zh_date_range,
    render_custom_blue_chart,
    zh_cluster_label,
    zh_entity_label,
    zh_track_label,
)
from paper_wiki.radar.models import RadarPaper, WeeklyRadarAnalysis
from paper_wiki.radar.verifier import is_valid_paper_code_url

SAFE_CHART_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,64}\.png$")

RADAR_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "列出本周雷达工作目录内的全部数据文件、已生成的蓝色学术风格图表以及可读取的 Skill。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_lines",
            "description": (
                "按行号读取本周工作区内的 JSON/Markdown 文件片段（1-indexed，闭区间），"
                "例如 workspace/stats.json、workspace/industry_labs.json、workspace/academic_groups.json、workspace/hf_top.json。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对路径，如 workspace/industry_labs.json"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_files",
            "description": "在本周工作区 JSON 文件中按关键词或正则搜索论文、机构、PI 或方法名。",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "搜索词或正则表达式"},
                    "path": {"type": "string", "description": "可选，限定搜索单个文件相对路径"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_paper",
            "description": "按 arXiv ID 精确读取单篇论文的完整元信息、摘要、Jev 评估分、开源链接与 arXiv HTML 验真片段。",
            "parameters": {
                "type": "object",
                "properties": {
                    "arxiv_id": {"type": "string", "description": "arXiv ID，如 2612.01234"},
                },
                "required": ["arxiv_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill",
            "description": "读取项目沉淀的 Skill 规范文档（如 academic-blue-charts 蓝色学术图表规范）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill 名称，默认 academic-blue-charts"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "render_chart",
            "description": (
                "严格遵循 academic-blue-charts（EoG/FoG 蓝色学术图风）在 charts/ 下绘制一张自定义统计图，"
                "适合在探索发现额外亮眼统计维度时按需补图。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "chart_type": {
                        "type": "string",
                        "enum": ["bar", "donut", "line"],
                        "description": "图表类型：bar（蓝调纹理横柱）、donut（蓝调梯度甜甜圈）、line（蓝调白边折线）。",
                    },
                    "title": {"type": "string", "description": "图表标题"},
                    "filename": {"type": "string", "description": "输出文件名，必须以 .png 结尾，如 custom_focus.png"},
                    "labels": {"type": "array", "items": {"type": "string"}, "description": "类目或横轴标签"},
                    "values": {"type": "array", "items": {"type": "number"}, "description": "对应数值"},
                    "ylabel": {"type": "string", "description": "坐标轴说明，默认 Count"},
                },
                "required": ["chart_type", "title", "filename", "labels", "values"],
            },
        },
    },
]


def _serialize_paper_for_workspace(paper: RadarPaper) -> dict[str, Any]:
    data: dict[str, Any] = {
        "arxiv_id": paper.arxiv_id,
        "title": paper.title,
        "url": paper.url,
        "authors": paper.authors[:8],
        "primary_category": paper.primary_category,
        "categories": paper.categories,
        "track": paper.track,
        "paper_type": paper.paper_type,
        "hf_upvotes": paper.hf_upvotes,
        "hf_comments": paper.hf_comments,
        "hf_organization": paper.hf_organization,
        "github_stars": paper.github_stars,
        "code_urls": [u for u in paper.code_urls if is_valid_paper_code_url(u)],
        "model_urls": paper.model_urls,
        "accepted_venue": paper.accepted_venue,
        "matched_industry_labs": paper.matched_industry_labs,
        "matched_academic_groups": paper.matched_academic_groups,
        "matched_pis": paper.matched_pis,
        "jev_quality": paper.jev_quality,
        "jev_novelty": paper.jev_novelty,
        "jev_must_read": paper.jev_must_read,
        "composite_score": paper.composite_score,
        "in_library": paper.in_library,
        "abstract": paper.abstract,
    }
    if paper.html_verification:
        data["html_verification"] = paper.html_verification.model_dump(mode="json")
    return data


def _compact_paper_for_briefing(paper: RadarPaper) -> dict[str, Any]:
    item: dict[str, Any] = {
        "arxiv_id": paper.arxiv_id,
        "title": paper.title,
        "url": paper.url,
        "authors": paper.authors[:5],
        "matched_pis": paper.matched_pis,
        "track_zh": zh_track_label(paper.track),
        "paper_type": paper.paper_type,
        "hf_upvotes": paper.hf_upvotes,
        "github_stars": paper.github_stars,
        "code_url": next((u for u in paper.code_urls if is_valid_paper_code_url(u)), ""),
        "model_url": paper.model_urls[0] if paper.model_urls else "",
        "accepted_venue": paper.accepted_venue,
        "abstract": (paper.abstract or "")[:400],
    }
    if paper.jev_quality is not None and paper.jev_quality > 0.05:
        item["jev_quality"] = paper.jev_quality
    if paper.html_verification:
        if paper.html_verification.experiment_highlights:
            item["verified_results"] = paper.html_verification.experiment_highlights[:260]
        if paper.html_verification.limitations_snippet:
            item["verified_limitations"] = paper.html_verification.limitations_snippet[:180]
    return item


def export_week_workspace(
    week_dir: Path,
    analysis: WeeklyRadarAnalysis,
    papers: list[RadarPaper],
) -> Path:
    """Materialize clean exploration files (including compact briefing_pack.json) for AgentLoop."""
    workspace_dir = week_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    by_id = {p.arxiv_id: p for p in papers}

    def _dump(name: str, payload: object) -> None:
        target = workspace_dir / name
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)

    stats_payload = analysis.stats.model_dump(mode="json")
    stats_payload["track_stats_zh"] = [
        {
            "track_zh": zh_track_label(t.track),
            "track_en": t.track,
            "count": t.count,
            "share_pct": t.share_pct,
            "wow_delta_pct": t.wow_delta_pct,
        }
        for t in analysis.stats.track_stats
    ]
    _dump("stats.json", stats_payload)

    industry_payload = []
    for group in analysis.industry_groups:
        industry_payload.append(
            {
                **group.model_dump(mode="json"),
                "display_name": zh_entity_label(group.entity_id, group.entity_name),
                "featured_papers": [_serialize_paper_for_workspace(by_id[aid]) for aid in group.featured_ids if aid in by_id],
                "overflow_papers": [
                    {"arxiv_id": aid, "title": by_id[aid].title, "url": by_id[aid].url}
                    for aid in group.overflow_ids[:10]
                    if aid in by_id
                ],
            }
        )
    _dump("industry_labs.json", industry_payload)

    academic_payload = []
    for group in analysis.academic_groups:
        academic_payload.append(
            {
                **group.model_dump(mode="json"),
                "display_name": zh_entity_label(group.entity_id, group.entity_name),
                "featured_papers": [_serialize_paper_for_workspace(by_id[aid]) for aid in group.featured_ids if aid in by_id],
                "overflow_papers": [
                    {"arxiv_id": aid, "title": by_id[aid].title, "url": by_id[aid].url}
                    for aid in group.overflow_ids[:10]
                    if aid in by_id
                ],
            }
        )
    _dump("academic_groups.json", academic_payload)

    hf_payload = []
    for item in analysis.hf_highlights:
        paper = by_id.get(item.arxiv_id)
        if paper is None:
            continue
        entry = {
            **item.model_dump(mode="json"),
            "title": paper.title,
            "url": paper.url,
        }
        if not item.covered_in_part2:
            entry["paper"] = _serialize_paper_for_workspace(paper)
        hf_payload.append(entry)
    _dump("hf_top.json", hf_payload)

    clusters_payload = [c.model_dump(mode="json") for c in analysis.clusters]
    _dump("clusters.json", clusters_payload)

    # Compact all-in-one briefing pack (~250-350 lines) so AgentLoop reads 100% in 1-2 turns without truncation
    featured_ind = []
    other_ind = []
    for idx, group in enumerate(analysis.industry_groups):
        disp = zh_entity_label(group.entity_id, group.entity_name)
        if idx < 5:
            featured_ind.append(
                {
                    "lab": disp,
                    "total_papers": group.total_papers,
                    "top_papers": [_compact_paper_for_briefing(by_id[aid]) for aid in group.featured_ids[:2] if aid in by_id],
                }
            )
        else:
            rep = by_id.get(group.featured_ids[0]) if group.featured_ids else None
            other_ind.append(
                {
                    "lab": disp,
                    "total_papers": group.total_papers,
                    "representative": {"arxiv_id": rep.arxiv_id, "title": rep.title, "url": rep.url} if rep else None,
                }
            )

    featured_acad = []
    other_acad = []
    for idx, group in enumerate(analysis.academic_groups):
        disp = zh_entity_label(group.entity_id, group.entity_name)
        if idx < 5:
            featured_acad.append(
                {
                    "group": disp,
                    "subtitle": group.subtitle,
                    "total_papers": group.total_papers,
                    "top_papers": [_compact_paper_for_briefing(by_id[aid]) for aid in group.featured_ids[:1] if aid in by_id],
                }
            )
        else:
            rep = by_id.get(group.featured_ids[0]) if group.featured_ids else None
            other_acad.append(
                {
                    "group": disp,
                    "subtitle": group.subtitle,
                    "total_papers": group.total_papers,
                    "representative": {"arxiv_id": rep.arxiv_id, "title": rep.title, "url": rep.url} if rep else None,
                }
            )

    hf_compact = []
    for item in analysis.hf_highlights:
        paper = by_id.get(item.arxiv_id)
        if not paper:
            continue
        if item.covered_in_part2:
            hf_compact.append(
                {
                    "rank": item.rank,
                    "arxiv_id": item.arxiv_id,
                    "title": paper.title,
                    "url": paper.url,
                    "upvotes": item.upvotes,
                    "covered_in_part2": True,
                    "part2_entity": item.part2_entity,
                }
            )
        else:
            hf_compact.append(
                {
                    "rank": item.rank,
                    "upvotes": item.upvotes,
                    "covered_in_part2": False,
                    **_compact_paper_for_briefing(paper),
                }
            )

    used_topic_labels: set[str] = set()
    top_topics = [
        {
            "topic_zh": c.zh_label or zh_cluster_label(c.keywords, c.label, used_labels=used_topic_labels),
            "paper_count": c.paper_count,
            "hf_hit_count": c.hf_hit_count,
            "hf_total_upvotes": c.hf_total_upvotes,
            "breakout_score": c.breakout_score,
        }
        for c in analysis.clusters[:8]
    ]

    briefing_pack = {
        "date_range_zh": format_zh_date_range(analysis.stats.start_date, analysis.stats.end_date),
        "categories": analysis.stats.categories,
        "is_first_week_baseline": analysis.stats.prev_week_total is None,
        "stats": {
            "total_papers": analysis.stats.total_papers,
            "new_v1_count": analysis.stats.new_v1_count,
            "updated_v2_count": analysis.stats.updated_v2_count,
            "wow_delta_pct": analysis.stats.wow_delta_pct,
            "code_paper_count": analysis.stats.code_paper_count,
            "code_rate_pct": analysis.stats.code_rate_pct,
            "model_paper_count": analysis.stats.model_paper_count,
            "hf_hit_count": analysis.stats.hf_hit_count,
            "industry_lab_hit_count": analysis.stats.industry_lab_hit_count,
            "academic_group_hit_count": analysis.stats.academic_group_hit_count,
            "primary_category_counts": analysis.stats.primary_category_counts,
            "tracks_zh": stats_payload["track_stats_zh"],
        },
        "charts": analysis.chart_files,
        "top_topics": top_topics,
        "featured_industry_labs": featured_ind,
        "other_active_industry_labs": other_ind,
        "featured_academic_groups": featured_acad,
        "other_active_academic_groups": other_acad,
        "hf_top": hf_compact,
    }
    _dump("briefing_pack.json", briefing_pack)
    return workspace_dir


class RadarSandbox:
    """Safe folder sandbox for exploring a week's radar workspace and rendering Academic Blue charts."""

    def __init__(
        self,
        *,
        week_dir: Path,
        papers: list[RadarPaper],
        project_root: Path,
        max_read_lines: int = 160,
        max_read_chars: int = 10000,
        max_grep_matches: int = 25,
    ) -> None:
        self.week_dir = week_dir.resolve()
        self.workspace_dir = (self.week_dir / "workspace").resolve()
        self.charts_dir = (self.week_dir / "charts").resolve()
        self.project_root = project_root.resolve()
        self.papers_by_id = {p.arxiv_id: p for p in papers}
        self.max_read_lines = max_read_lines
        self.max_read_chars = max_read_chars
        self.max_grep_matches = max_grep_matches
        self.rendered_custom_charts: dict[str, Path] = {}

    def build_initial_map(self, analysis: WeeklyRadarAnalysis) -> str:
        stats = analysis.stats
        date_range_zh = format_zh_date_range(stats.start_date, stats.end_date)
        chart_lines = [f"- `{rel}` ({key})" for key, rel in analysis.chart_files.items()]
        ind_preview = ", ".join(f"{zh_entity_label(g.entity_id, g.entity_name)}({g.total_papers})" for g in analysis.industry_groups[:10]) or "无"
        acad_preview = ", ".join(f"{zh_entity_label(g.entity_id, g.entity_name)}({g.total_papers})" for g in analysis.academic_groups[:10]) or "无"
        return "\n".join(
            [
                f"周期：{date_range_zh}",
                f"分类：{' + '.join(stats.categories)}",
                f"总量：{stats.total_papers} 篇（v1 新投稿 {stats.new_v1_count} 篇，开源代码占比 {stats.code_rate_pct:.1f}%）",
                f"一线实验室命中：{stats.industry_lab_hit_count} 篇（{len(analysis.industry_groups)} 家：{ind_preview}）",
                f"高校核心课题组命中：{stats.academic_group_hit_count} 篇（{len(analysis.academic_groups)} 组：{acad_preview}）",
                f"HF 周榜入围：{len(analysis.hf_highlights)} 篇",
                "",
                "工作区文件（推荐先读 workspace/briefing_pack.json，1~2 轮即可全量掌握）：",
                "- workspace/briefing_pack.json（浓缩全量周报素材包：宏观统计 + 核心实验室与学术组精选 + 其余活跃机构速览 + HF Top 10）",
                "- workspace/stats.json",
                "- workspace/industry_labs.json",
                "- workspace/academic_groups.json",
                "- workspace/hf_top.json",
                "- workspace/clusters.json",
                "",
                "已按 academic-blue-charts（EoG/FoG 蓝色学术图风）预渲染的图表：",
                *(chart_lines or ["- （暂无图表）"]),
            ]
        )

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "list_files":
            return self._list_files()
        if name == "read_lines":
            return self._read_lines(
                path=str(arguments.get("path") or ""),
                start_line=int(arguments.get("start_line") or 1),
                end_line=int(arguments["end_line"]) if arguments.get("end_line") is not None else None,
            )
        if name == "grep_files":
            return self._grep_files(
                pattern=str(arguments.get("pattern") or ""),
                path=str(arguments.get("path") or "") or None,
            )
        if name == "get_paper":
            return self._get_paper(str(arguments.get("arxiv_id") or ""))
        if name == "read_skill":
            return self._read_skill(str(arguments.get("name") or "academic-blue-charts"))
        if name == "render_chart":
            return self._render_chart(arguments)
        return f"Error: unknown tool '{name}'"

    def _resolve_readable(self, rel_path: str) -> Path | None:
        cleaned = (rel_path or "").strip().lstrip("/")
        if not cleaned or ".." in Path(cleaned).parts:
            return None
        candidate = (self.week_dir / cleaned).resolve()
        if not candidate.is_relative_to(self.week_dir) or not candidate.is_file():
            return None
        if candidate.suffix.lower() not in {".json", ".md", ".txt", ".yaml", ".yml"}:
            return None
        return candidate

    def _list_files(self) -> str:
        lines: list[str] = ["[Workspace Files]"]
        if self.workspace_dir.is_dir():
            for path in sorted(self.workspace_dir.glob("*.json")):
                line_count = len(path.read_text(encoding="utf-8", errors="ignore").splitlines())
                lines.append(f"- workspace/{path.name} ({line_count} lines, {path.stat().st_size} bytes)")
        lines.append("\n[Rendered Charts]")
        if self.charts_dir.is_dir():
            for img in sorted(self.charts_dir.glob("*.png")):
                lines.append(f"- charts/{img.name} ({img.stat().st_size} bytes)")
        lines.append("\n[Available Skills]")
        lines.append("- academic-blue-charts (EoG/FoG 蓝色学术图表规范)")
        return "\n".join(lines)

    def _read_lines(self, *, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        target = self._resolve_readable(path)
        if target is None:
            return f"Error: file not found or not readable: {path}"
        all_lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        total = len(all_lines)
        start = max(1, start_line)
        limit_end = start + self.max_read_lines - 1
        end = min(total, end_line if end_line is not None else limit_end, limit_end)
        if start > total:
            return f"{path}: start_line {start} exceeds total lines ({total})."
        chunk = [f"{idx}: {all_lines[idx - 1]}" for idx in range(start, end + 1)]
        text = "\n".join(chunk)
        if len(text) > self.max_read_chars:
            text = text[: self.max_read_chars] + "\n...[truncated by char limit]"
        return f"[{path} lines {start}-{end} / {total}]\n{text}"

    def _grep_files(self, *, pattern: str, path: str | None = None) -> str:
        if not pattern.strip():
            return "Error: empty grep pattern"
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(pattern), re.IGNORECASE)

        targets: list[Path] = []
        if path:
            resolved = self._resolve_readable(path)
            if resolved is None:
                return f"Error: file not found: {path}"
            targets = [resolved]
        elif self.workspace_dir.is_dir():
            targets = sorted(self.workspace_dir.glob("*.json"))

        hits: list[str] = []
        for file_path in targets:
            rel = str(file_path.relative_to(self.week_dir))
            for idx, line in enumerate(file_path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if regex.search(line):
                    hits.append(f"{rel}:{idx}: {line.strip()[:260]}")
                    if len(hits) >= self.max_grep_matches:
                        return "\n".join(hits) + "\n...[match limit reached]"
        return "\n".join(hits) if hits else f"No matches for '{pattern}'."

    def _get_paper(self, arxiv_id: str) -> str:
        clean_id = (arxiv_id or "").strip().removeprefix("arXiv:").removeprefix("arxiv:")
        paper = self.papers_by_id.get(clean_id)
        if paper is None:
            return f"Error: paper '{clean_id}' not found in this week's dataset."
        return json.dumps(_serialize_paper_for_workspace(paper), ensure_ascii=False, indent=2)

    def _read_skill(self, name: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9._-]", "", (name or "").strip())
        if not clean:
            return "Error: invalid skill name"
        candidates = [
            self.project_root / "skills" / clean / "SKILL.md",
            Path.home() / ".agents" / "skills" / clean / "SKILL.md",
        ]
        for path in candidates:
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="ignore")
                return text[: self.max_read_chars]
        return f"Error: skill '{clean}' not found."

    def _render_chart(self, arguments: dict[str, Any]) -> str:
        filename = str(arguments.get("filename") or "").strip()
        if not SAFE_CHART_NAME_RE.fullmatch(filename):
            return "Error: filename must match [a-zA-Z0-9._-]+.png"
        labels = [str(x) for x in (arguments.get("labels") or [])]
        values = [float(x) for x in (arguments.get("values") or [])]
        if not labels or len(labels) != len(values):
            return "Error: labels and values must be non-empty arrays of equal length"
        out_path = self.charts_dir / filename
        render_custom_blue_chart(
            chart_type=str(arguments.get("chart_type") or "bar"),
            title=str(arguments.get("title") or filename),
            labels=labels,
            values=values,
            ylabel=str(arguments.get("ylabel") or "Count"),
            out_path=out_path,
        )
        rel = f"charts/{filename}"
        self.rendered_custom_charts[Path(filename).stem] = out_path
        return f"OK: rendered Academic Blue chart at `{rel}` (embed with `![{arguments.get('title', filename)}]({rel})`)"
