from __future__ import annotations

from datetime import date
import logging
from pathlib import Path
import re

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
from matplotlib.patches import Patch
import matplotlib.pyplot as plt
import numpy as np

from paper_wiki.radar.models import WeeklyRadarAnalysis

logger = logging.getLogger(__name__)
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

# EoG (2610.35598) & FoG (2610.37405) Academic Blue Palette
BLUE_NAVY = "#0D2B52"
BLUE_ROYAL = "#1D5CD6"
BLUE_DONUT_MAIN = "#1D63B8"
BLUE_HATCH_DARK = "#155B9C"
BLUE_STEEL = "#4A77A8"
BLUE_HATCH_LIGHT = "#4D96C9"
BLUE_CERULEAN = "#64A0DC"
BLUE_SKY = "#89B4F8"
BLUE_ICE = "#D6E4F5"

CORAL_HIGHLIGHT = "#EB6B7A"
CRIMSON_THRESHOLD = "#A81224"
BORDER_INK = "#111827"
SLATE_MUTED = "#475569"
GRID_BLUE_GRAY = "#E6ECF5"

LINE_SERIES_COLORS = [BLUE_NAVY, BLUE_ROYAL, BLUE_SKY, BLUE_STEEL, CORAL_HIGHLIGHT]
LINE_MARKERS = ["D", "s", "o", "^", "v"]
DONUT_BLUE_GRADIENT = [
    "#1D63B8",
    "#4C8FD6",
    "#64A0DC",
    "#1E5CA8",
    "#5A9BD4",
    "#1B569D",
    "#2864B0",
    "#488AD2",
]

# Clean Chinese track labels for Chinese social media (WeChat / Xiaohongshu)
TRACK_ZH_LABELS: dict[str, str] = {
    "Agent & Tool Use": "智能体与工具",
    "Reasoning & Post-Training RL": "推理与强化学习",
    "KG, RAG & Memory": "知识图谱与记忆",
    "Multimodal & Vision-Language": "多模态视觉",
    "Efficiency & Systems": "高效推理与系统",
    "Evaluation & Benchmarks": "评测与基准",
    "Safety, Alignment & Interpretability": "安全与对齐",
    "Other": "其他方向",
}

CATEGORY_ZH_LABELS: dict[str, str] = {
    "cs.LG": "机器学习 (cs.LG)",
    "cs.AI": "人工智能 (cs.AI)",
    "cs.CL": "自然语言 (cs.CL)",
    "cs.CV": "计算机视觉 (cs.CV)",
    "cs.RO": "机器人 (cs.RO)",
    "cs.CR": "安全隐私 (cs.CR)",
    "cs.IR": "信息检索 (cs.IR)",
    "cs.SE": "软件工程 (cs.SE)",
    "stat.ML": "统计学习 (stat.ML)",
    "HF-External": "HF 跨类热榜",
}

LAB_SHORT_ZH_LABELS: dict[str, str] = {
    "google_deepmind": "Google DeepMind",
    "meta_fair": "Meta FAIR / GenAI",
    "microsoft_research": "微软研究院 MSR",
    "nvidia": "英伟达 NVIDIA",
    "apple_ml": "苹果 ML",
    "ai2": "艾伦研究院 Ai2",
    "alibaba_qwen": "阿里通义 Qwen",
    "bytedance_seed": "字节跳动 Seed",
    "moonshot": "月之暗面 Kimi",
    "zhipu": "智谱 AI",
    "tencent": "腾讯混元 / AI Lab",
    "stepfun": "阶跃星辰",
    "shanghai_ai_lab": "上海 AI Lab",
    "baai": "北京智源 BAAI",
    "berkeley_bair": "UC Berkeley BAIR",
    "cmu_aviral": "CMU (Aviral Kumar)",
    "cmu_neulab": "CMU NeuLab",
    "stanford_nlp": "Stanford NLP/SAIL",
    "stanford_snap": "Stanford SNAP",
    "princeton_nlp": "Princeton NLP",
    "uw_nlp": "UW NLP / Ai2",
    "uiuc_kg_agent": "UIUC 图谱/Agent",
    "osu_nlp": "OSU NLP (Yu Su)",
    "hku_xlang": "港大 XLANG",
    "zju_kg": "浙大知识引擎组",
    "tsinghua_thunlp": "清华 THUNLP",
    "tsinghua_keg": "清华 KEG",
    "tsinghua_coai": "清华 CoAI",
    "pku_nlp": "北大 PKU NLP",
    "ruc_aibox": "人大 AI Box",
    "fudan_nlp": "复旦 Fudan NLP",
    "fudan_kw": "复旦知识工场",
    "sjtu_apex": "上交 APEX Lab",
    "hit_scir": "哈工大 SCIR",
    "casia_kg": "中科院自动化所",
}


def zh_track_label(track: str) -> str:
    return TRACK_ZH_LABELS.get(track, track)


def zh_category_label(cat: str) -> str:
    return CATEGORY_ZH_LABELS.get(cat, cat)


def zh_entity_label(entity_id: str, entity_name: str) -> str:
    return LAB_SHORT_ZH_LABELS.get(entity_id, entity_name)


def format_zh_date_range(start_date: date, end_date: date) -> str:
    """Format an ISO date span into human-friendly Chinese dates without Www codes."""
    if start_date.year == end_date.year:
        return f"{start_date.year}年{start_date.month:02d}月{start_date.day:02d}日～{end_date.month:02d}月{end_date.day:02d}日"
    return (
        f"{start_date.year}年{start_date.month:02d}月{start_date.day:02d}日～"
        f"{end_date.year}年{end_date.month:02d}月{end_date.day:02d}日"
    )


def format_zh_date_short(start_date: date, end_date: date) -> str:
    """Compact human-readable date range for chart center callouts and badges."""
    if start_date.year == end_date.year:
        return f"{start_date.month:02d}.{start_date.day:02d}–{end_date.month:02d}.{end_date.day:02d}"
    return f"{start_date.year}.{start_date.month:02d}.{start_date.day:02d}–{end_date.month:02d}.{end_date.day:02d}"


CLUSTER_TOPIC_RULES: list[tuple[set[str], str]] = [
    ({"robot", "embodied", "manipulation", "grasp", "humanoid", "locomotion"}, "具身智能与机器人策略"),
    ({"memory", "kv", "cache", "context", "attention", "tokens"}, "长程记忆与注意力推理"),
    ({"video", "generation", "render", "world", "editing", "motion"}, "视频与图像生成"),
    ({"image", "generation", "visual", "synthesis"}, "图像与视频生成"),
    ({"visual", "multimodal", "vision", "vlm", "mllm", "perception"}, "多模态视觉理解"),
    ({"agents", "agent", "benchmark", "tool", "coding", "software"}, "智能体与评测基准"),
    ({"agents", "agent", "workflow", "multi-agent", "planning"}, "智能体与自主规划"),
    ({"reinforcement", "policy", "reward", "grpo", "ppo", "optimization"}, "强化学习与策略优化"),
    ({"diffusion", "gaussian", "3d", "splatting", "flow", "denoising"}, "扩散模型与三维表征"),
    ({"reasoning", "math", "proof", "formal", "evaluation", "benchmarks"}, "推理能力与模型评测"),
    ({"speech", "audio", "voice", "clinical", "medical", "health"}, "语音与临床多模态"),
    ({"medical", "clinical", "biomedical", "healthcare", "radiology"}, "医疗与临床 AI"),
    ({"speech", "audio", "asr", "tts", "voice", "music"}, "语音与音频理解"),
    ({"forecasting", "series", "temporal", "tabular", "prediction"}, "时序预测与表格建模"),
    ({"graph", "knowledge", "rag", "retrieval", "ontology", "kg"}, "知识图谱与检索增强"),
    ({"safety", "alignment", "privacy", "jailbreak", "attack", "defense", "bias"}, "安全对齐与隐私保护"),
    ({"quantization", "pruning", "compression", "sparse", "moe", "serving"}, "模型压缩与高效推理"),
    ({"code", "coding", "program", "repository", "debugging", "compiler"}, "代码生成与软件工程"),
]

TOKEN_ZH_GLOSSARY: dict[str, str] = {
    "reasoning": "推理",
    "evaluation": "评测",
    "benchmark": "基准",
    "benchmarks": "基准",
    "agent": "智能体",
    "agents": "智能体",
    "robot": "机器人",
    "policy": "策略",
    "action": "动作",
    "diffusion": "扩散",
    "gaussian": "高斯表征",
    "reinforcement": "强化学习",
    "optimization": "优化",
    "image": "图像",
    "video": "视频",
    "generation": "生成",
    "visual": "视觉",
    "multimodal": "多模态",
    "memory": "记忆",
    "tokens": "Token",
    "attention": "注意力",
    "forecasting": "时序预测",
    "series": "时间序列",
    "speech": "语音",
    "clinical": "临床医疗",
    "graph": "图结构",
    "retrieval": "检索",
    "safety": "安全",
    "privacy": "隐私",
    "quantization": "量化",
    "linear": "线性建模",
}


def zh_cluster_label(keywords: list[str], fallback_label: str = "", *, used_labels: set[str] | None = None) -> str:
    """Convert raw clustering keywords into a crisp, human-readable Chinese topic name."""
    raw_tokens = [k.strip().lower() for k in keywords if k.strip()]
    if not raw_tokens and fallback_label:
        raw_tokens = [tok.strip().lower() for tok in re.split(r"[/,·\s]+", fallback_label) if tok.strip()]
    token_set = set(raw_tokens)

    best_label = ""
    best_score = 0
    for rule_tokens, zh_name in CLUSTER_TOPIC_RULES:
        # Weight earlier keywords higher so the dominant theme wins cleanly
        score = 0
        for idx, tok in enumerate(raw_tokens[:6]):
            if tok in rule_tokens:
                score += max(1, 4 - idx)
        if score > best_score:
            best_score = score
            best_label = zh_name

    if not best_label:
        translated = [TOKEN_ZH_GLOSSARY[t] for t in raw_tokens if t in TOKEN_ZH_GLOSSARY]
        deduped = list(dict.fromkeys(translated))
        if deduped:
            best_label = "与".join(deduped[:2])
        else:
            best_label = " / ".join(raw_tokens[:2]) if raw_tokens else (fallback_label or "其他热点话题")

    if used_labels is not None:
        candidate = best_label
        if candidate in used_labels:
            # Disambiguate using a distinctive translated keyword rather than C01/C02
            for tok in raw_tokens:
                zh_tok = TOKEN_ZH_GLOSSARY.get(tok, "")
                if zh_tok and zh_tok not in candidate:
                    candidate = f"{best_label}（{zh_tok}）"
                    if candidate not in used_labels:
                        break
        used_labels.add(candidate)
        return candidate
    return best_label


def _configure_matplotlib_style() -> bool:
    """Configure EoG/FoG Academic Blue styling with true per-glyph CJK+Latin fallback."""
    font_candidates = (
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
    )
    for font_path in font_candidates:
        if font_path.is_file():
            try:
                fm.fontManager.addfont(str(font_path))
            except Exception:  # noqa: BLE001
                pass

    full_cjk_fonts = [
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "WenQuanYi Zen Hei",
        "WenQuanYi Micro Hei",
        "Source Han Sans SC",
        "SimHei",
        "Microsoft YaHei",
        "PingFang SC",
    ]
    available = {f.name for f in fm.fontManager.ttflist}
    chosen_full = [name for name in full_cjk_fonts if name in available]
    has_droid = "Droid Sans Fallback" in available

    # Passing a list to `font.family` enables Matplotlib 3.6+ per-glyph fallback so Latin uses
    # crisp DejaVu Sans while CJK glyphs seamlessly render via Noto/Droid without tofu boxes.
    if chosen_full:
        plt.rcParams["font.family"] = [*chosen_full, "DejaVu Sans"]
    elif has_droid:
        plt.rcParams["font.family"] = ["DejaVu Sans", "Droid Sans Fallback"]
    else:
        plt.rcParams["font.family"] = ["DejaVu Sans"]

    # Silence benign "Failed to find font weight bold for Droid Sans Fallback" info logs
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "#FFFFFF"
    plt.rcParams["axes.facecolor"] = "#FFFFFF"
    plt.rcParams["hatch.linewidth"] = 0.85
    return bool(chosen_full or has_droid)


def _apply_academic_blue_frame(ax: plt.Axes, *, grid_axis: str = "both") -> None:
    """Signature EoG/FoG crisp full black 1.5pt frame + pale blue-gray grid."""
    ax.set_facecolor("#FFFFFF")
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color(BORDER_INK)
        spine.set_linewidth(1.5)
    ax.tick_params(colors=BORDER_INK, width=1.2, length=4, labelsize=9.0)
    ax.grid(True, axis=grid_axis, linestyle="-", linewidth=0.85, color=GRID_BLUE_GRAY)
    ax.set_axisbelow(True)


def render_weekly_charts(analysis: WeeklyRadarAnalysis, charts_dir: Path) -> dict[str, Path]:
    """Render high-DPI Chinese-labeled EoG/FoG Academic Blue PNG charts for the weekly report."""
    charts_dir.mkdir(parents=True, exist_ok=True)
    _configure_matplotlib_style()

    generated: dict[str, Path] = {}

    trend_path = charts_dir / "weekly_volume_trend.png"
    if _render_volume_and_tracks_chart(analysis, trend_path):
        generated["weekly_volume_trend"] = trend_path

    donut_path = charts_dir / "track_distribution_donut.png"
    if _render_track_donut_chart(analysis, donut_path):
        generated["track_distribution_donut"] = donut_path

    labs_path = charts_dir / "top_labs_activity.png"
    if _render_labs_activity_chart(analysis, labs_path):
        generated["top_labs_activity"] = labs_path

    quadrant_path = charts_dir / "topic_quadrant.png"
    if _render_topic_quadrant_chart(analysis, quadrant_path):
        generated["topic_quadrant"] = quadrant_path

    return generated


def _render_volume_and_tracks_chart(analysis: WeeklyRadarAnalysis, out_path: Path) -> bool:
    stats = analysis.stats
    if stats.total_papers == 0:
        return False

    hist = stats.historical_weeks
    if len(hist) >= 2:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.8, 4.8), dpi=240)
        weeks = [str(item["week_id"]) for item in hist]
        totals = [int(item["total"]) for item in hist]
        x = np.arange(len(weeks))

        bar_colors = [BLUE_STEEL] * (len(weeks) - 1) + [BLUE_HATCH_DARK]
        bars = ax1.bar(
            x,
            totals,
            color=bar_colors,
            width=0.56,
            edgecolor=BORDER_INK,
            linewidth=1.2,
        )
        bars[-1].set_hatch("///")
        max_tot = max(totals) or 1
        for rect, val in zip(bars, totals):
            ax1.text(
                rect.get_x() + rect.get_width() / 2,
                val + max_tot * 0.025,
                str(val),
                ha="center",
                va="bottom",
                fontsize=9.2,
                fontweight="bold",
                color=BLUE_NAVY,
            )
        ax1.set_ylim(0, max_tot * 1.18)
        ax1.set_xticks(x)
        ax1.set_xticklabels(weeks, rotation=18, fontsize=8.8)
        ax1.set_title(
            f"近 {len(weeks)} 周 arXiv 论文更新总量（{stats.week_id}）",
            fontsize=11.5,
            fontweight="bold",
            color=BORDER_INK,
            pad=10,
        )
        ax1.set_ylabel("论文数（篇）", fontsize=9.8, color=BORDER_INK)
        _apply_academic_blue_frame(ax1, grid_axis="y")

        # Right panel: EoG frontier.jpg blue multi-line trend with white-edged markers & inline Chinese labels
        top_tracks = [t.track for t in stats.track_stats if t.track != "Other"][:4]
        max_y = 1
        for idx, track in enumerate(top_tracks):
            series = [int((item.get("tracks") or {}).get(track, 0)) for item in hist]
            max_y = max(max_y, max(series, default=0))
            color = LINE_SERIES_COLORS[idx % len(LINE_SERIES_COLORS)]
            marker = LINE_MARKERS[idx % len(LINE_MARKERS)]
            ax2.plot(
                x,
                series,
                color=color,
                linewidth=2.5,
                marker=marker,
                markersize=6.8,
                markeredgecolor="white",
                markeredgewidth=1.0,
            )
            ax2.annotate(
                f"{zh_track_label(track)} {series[-1]}",
                (x[-1], series[-1]),
                xytext=(7, 0),
                textcoords="offset points",
                va="center",
                fontsize=8.6,
                fontweight="bold",
                color=color,
            )
        ax2.set_xlim(-0.25, len(weeks) - 1 + max(1.05, len(weeks) * 0.42))
        ax2.set_ylim(0, max_y * 1.18)
        ax2.set_xticks(x)
        ax2.set_xticklabels(weeks, rotation=18, fontsize=8.8)
        ax2.set_title(
            "核心细分赛道周度走势",
            fontsize=11.5,
            fontweight="bold",
            color=BORDER_INK,
            pad=10,
        )
        ax2.set_ylabel("周更新量（篇）", fontsize=9.8, color=BORDER_INK)
        _apply_academic_blue_frame(ax2, grid_axis="both")
    else:
        # Cold-start single week: Chinese primary categories + Chinese weekly signal funnel
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.8, 4.8), dpi=240)
        cats = list(stats.primary_category_counts.items())[:8]
        cat_labels = [zh_category_label(c[0]) for c in reversed(cats)]
        cat_counts = [c[1] for c in reversed(cats)]
        cy = np.arange(len(cat_labels))
        max_c = max(cat_counts) or 1
        cbars = ax1.barh(
            cy,
            cat_counts,
            color=BLUE_HATCH_DARK,
            edgecolor=BORDER_INK,
            linewidth=1.2,
            height=0.58,
            hatch="///",
        )
        for rect, val in zip(cbars, cat_counts):
            ax1.text(
                val + max_c * 0.025,
                rect.get_y() + rect.get_height() / 2,
                f"{val} 篇",
                va="center",
                fontsize=8.8,
                fontweight="bold",
                color=BLUE_NAVY,
            )
        ax1.set_xlim(0, max_c * 1.24)
        ax1.set_yticks(cy)
        ax1.set_yticklabels(cat_labels, fontsize=9.0)
        ax1.set_title(
            f"arXiv 主分类论文分布（{format_zh_date_range(stats.start_date, stats.end_date)}）",
            fontsize=11.0,
            fontweight="bold",
            color=BORDER_INK,
            pad=10,
        )
        ax1.set_xlabel("论文数（篇）", fontsize=9.5, color=BORDER_INK)
        _apply_academic_blue_frame(ax1, grid_axis="x")

        funnel_labels = [
            "本周总收录",
            "首次投稿 (v1)",
            "附带开源代码",
            "HF 社区命中",
            "工业界一线 Lab",
            "核心学术 PI 组",
        ]
        funnel_vals = [
            stats.total_papers,
            stats.new_v1_count,
            stats.code_paper_count,
            stats.hf_hit_count,
            stats.industry_lab_hit_count,
            stats.academic_group_hit_count,
        ]
        fy = np.arange(len(funnel_labels))
        max_f = max(funnel_vals) or 1
        f_colors = [BLUE_NAVY, BLUE_ROYAL, BLUE_HATCH_LIGHT, CORAL_HIGHLIGHT, BLUE_HATCH_DARK, BLUE_STEEL]
        fbars = ax2.barh(
            fy,
            list(reversed(funnel_vals)),
            color=list(reversed(f_colors)),
            edgecolor=BORDER_INK,
            linewidth=1.2,
            height=0.58,
        )
        for rect, val in zip(fbars, reversed(funnel_vals)):
            ax2.text(
                val + max_f * 0.025,
                rect.get_y() + rect.get_height() / 2,
                f"{val} 篇",
                va="center",
                fontsize=8.8,
                fontweight="bold",
                color=BLUE_NAVY,
            )
        ax2.set_xlim(0, max_f * 1.24)
        ax2.set_yticks(fy)
        ax2.set_yticklabels(list(reversed(funnel_labels)), fontsize=9.0)
        ax2.set_title(
            "本周前沿信号筛选漏斗",
            fontsize=11.5,
            fontweight="bold",
            color=BORDER_INK,
            pad=10,
        )
        ax2.set_xlabel("命中篇数（篇）", fontsize=9.5, color=BORDER_INK)
        _apply_academic_blue_frame(ax2, grid_axis="x")

    fig.tight_layout(pad=1.6)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)
    return True


def _render_track_donut_chart(analysis: WeeklyRadarAnalysis, out_path: Path) -> bool:
    """FoG (2610.37405) data-dist.jpg signature blue gradient donut chart with Chinese labels."""
    tracks = [t for t in analysis.stats.track_stats if t.count > 0]
    if len(tracks) < 2:
        return False

    top = tracks[:8]
    labels = [zh_track_label(t.track) for t in top]
    counts = [t.count for t in top]
    total = sum(counts) or 1
    colors = [DONUT_BLUE_GRADIENT[i % len(DONUT_BLUE_GRADIENT)] for i in range(len(counts))]

    fig, ax = plt.subplots(figsize=(7.0, 6.0), dpi=240)
    wedges, _ = ax.pie(
        counts,
        startangle=90,
        counterclock=False,
        colors=colors,
        wedgeprops={"width": 0.46, "edgecolor": "white", "linewidth": 2.0},
    )

    for wedge, label, count in zip(wedges, labels, counts):
        pct = (count / total) * 100.0
        ang = (wedge.theta2 + wedge.theta1) / 2.0
        rad = np.deg2rad(ang)
        if pct >= 6.0:
            r = 0.77
            ax.text(
                r * np.cos(rad),
                r * np.sin(rad),
                f"{label}\n{pct:.1f}%",
                ha="center",
                va="center",
                color="white",
                fontsize=8.8,
                fontweight="bold",
            )
        else:
            # Small slice gets a clean leader line outside the ring so no slice goes unlabeled
            x_edge, y_edge = 1.01 * np.cos(rad), 1.01 * np.sin(rad)
            x_txt, y_txt = 1.18 * np.cos(rad), 1.18 * np.sin(rad)
            ha = "left" if x_txt >= 0 else "right"
            ax.annotate(
                f"{label} {pct:.1f}%",
                xy=(x_edge, y_edge),
                xytext=(x_txt, y_txt),
                ha=ha,
                va="center",
                fontsize=8.5,
                fontweight="bold",
                color=BLUE_NAVY,
                arrowprops={"arrowstyle": "-", "color": BLUE_STEEL, "lw": 1.0},
            )

    date_short = format_zh_date_short(analysis.stats.start_date, analysis.stats.end_date)
    date_full = format_zh_date_range(analysis.stats.start_date, analysis.stats.end_date)
    ax.text(
        0,
        0,
        f"{date_short}\n共 {analysis.stats.total_papers} 篇",
        ha="center",
        va="center",
        color=BLUE_NAVY,
        fontsize=11.5,
        fontweight="bold",
    )
    ax.set_title(
        f"本周细分研究方向占比分布（{date_full}）",
        fontsize=11.8,
        fontweight="bold",
        color=BORDER_INK,
        pad=14,
    )
    ax.set_xlim(-1.42, 1.42)
    ax.set_ylim(-1.25, 1.25)
    ax.set_aspect("equal")
    fig.tight_layout(pad=1.0)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)
    return True


def _render_labs_activity_chart(analysis: WeeklyRadarAnalysis, out_path: Path) -> bool:
    """FoG (2610.37405) model-scale.jpg hatched blue bar chart for Industry Labs vs Academic PIs."""
    combined = [
        *[(g.entity_id, g.entity_name, g.total_papers, "industry") for g in analysis.industry_groups[:8]],
        *[(g.entity_id, g.entity_name, g.total_papers, "academic") for g in analysis.academic_groups[:6]],
    ]
    if not combined:
        return False
    combined.sort(key=lambda item: item[2], reverse=True)
    top = combined[:12]

    fig, ax = plt.subplots(figsize=(10.6, max(4.0, 0.44 * len(top) + 1.5)), dpi=240)
    labels = [zh_entity_label(item[0], item[1]) for item in reversed(top)]
    counts = [item[2] for item in reversed(top)]
    kinds = [item[3] for item in reversed(top)]
    y = np.arange(len(labels))
    max_val = max(counts) or 1

    for idx, (val, kind) in enumerate(zip(counts, kinds)):
        is_ind = kind == "industry"
        ax.barh(
            y[idx],
            val,
            height=0.62,
            color=BLUE_HATCH_DARK if is_ind else BLUE_HATCH_LIGHT,
            edgecolor=BORDER_INK,
            linewidth=1.2,
            hatch="///" if is_ind else "...",
        )
        ax.text(
            val + max_val * 0.022,
            y[idx],
            f"{val} 篇",
            va="center",
            fontsize=8.8,
            fontweight="bold",
            color=BLUE_NAVY,
        )

    ax.set_xlim(0, max_val * 1.2)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.0)
    ax.set_xlabel("本周命中论文数（篇）", fontsize=9.8, color=BORDER_INK)
    date_full = format_zh_date_range(analysis.stats.start_date, analysis.stats.end_date)
    ax.set_title(
        f"活跃 AI 实验室与高校核心课题组产出对比（{date_full}）",
        fontsize=11.4,
        fontweight="bold",
        color=BORDER_INK,
        pad=10,
    )
    _apply_academic_blue_frame(ax, grid_axis="x")

    ax.legend(
        handles=[
            Patch(facecolor=BLUE_HATCH_DARK, edgecolor=BORDER_INK, hatch="///", label="一线工业界实验室"),
            Patch(facecolor=BLUE_HATCH_LIGHT, edgecolor=BORDER_INK, hatch="...", label="核心学术 PI 课题组"),
        ],
        frameon=True,
        facecolor="white",
        edgecolor=BORDER_INK,
        loc="lower right",
        fontsize=8.8,
    )

    fig.tight_layout(pad=1.4)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)
    return True


def _render_topic_quadrant_chart(analysis: WeeklyRadarAnalysis, out_path: Path) -> bool:
    clusters = analysis.clusters[:10]
    if len(clusters) < 2:
        return False

    fig, ax = plt.subplots(figsize=(10.0, 5.4), dpi=240)
    xs = [c.paper_count for c in clusters]
    ys = [c.breakout_score for c in clusters]
    sizes = [130 + int(c.code_rate * 260) for c in clusters]
    colors = [CORAL_HIGHLIGHT if c.hf_hit_count > 0 else BLUE_ROYAL for c in clusters]

    ax.scatter(xs, ys, s=sizes, c=colors, alpha=0.88, edgecolors=BORDER_INK, linewidth=1.2)
    x_med = float(np.median(xs))
    y_med = float(np.median(ys))
    x_max = max(xs) or 1
    y_max = max(ys) or 1.0
    y_min = min(ys)

    used_cluster_labels: set[str] = set()
    for c, x_val, y_val in zip(clusters, xs, ys):
        human_label = c.zh_label.strip() or zh_cluster_label(c.keywords, c.label, used_labels=used_cluster_labels)
        offset_x = -8 if x_val > x_max * 0.80 else 8
        offset_y = 9
        ha = "right" if offset_x < 0 else "left"
        ax.annotate(
            human_label,
            (x_val, y_val),
            xytext=(offset_x, offset_y),
            textcoords="offset points",
            ha=ha,
            fontsize=8.6,
            fontweight="bold",
            color=BLUE_NAVY,
        )

    ax.axvline(x_med, linestyle="--", color=CRIMSON_THRESHOLD, linewidth=1.0, alpha=0.65)
    ax.axhline(y_med, linestyle="--", color=BLUE_STEEL, linewidth=1.0, alpha=0.65)

    # Quadrant hint labels pinned cleanly to top corners via axes coordinates
    ax.text(
        0.02,
        0.96,
        "高热蓝海区（低产高潜）",
        transform=ax.transAxes,
        fontsize=8.2,
        color=CRIMSON_THRESHOLD,
        alpha=0.85,
        va="top",
        ha="left",
    )
    ax.text(
        0.98,
        0.96,
        "高热主线区（高产高热）",
        transform=ax.transAxes,
        fontsize=8.2,
        color=BLUE_NAVY,
        alpha=0.85,
        va="top",
        ha="right",
    )

    y_span = max(y_max - y_min, 1.0)
    ax.set_xlim(min(xs) * 0.84, x_max * 1.14)
    ax.set_ylim(max(0.0, y_min - y_span * 0.16), y_max + y_span * 0.24)
    date_full = format_zh_date_range(analysis.stats.start_date, analysis.stats.end_date)
    ax.set_xlabel("话题本周论文数（篇）", fontsize=9.8, color=BORDER_INK)
    ax.set_ylabel("前沿关注度（HF 热度 + 质量 + 实验室信号）", fontsize=9.5, color=BORDER_INK)
    ax.set_title(
        f"新兴研究话题：论文体量 vs 前沿关注度（{date_full}）",
        fontsize=11.4,
        fontweight="bold",
        color=BORDER_INK,
        pad=10,
    )
    _apply_academic_blue_frame(ax, grid_axis="both")

    ax.legend(
        handles=[
            Patch(facecolor=CORAL_HIGHLIGHT, edgecolor=BORDER_INK, label="命中 HF 热榜聚落"),
            Patch(facecolor=BLUE_ROYAL, edgecolor=BORDER_INK, label="新兴研究聚落"),
        ],
        frameon=True,
        facecolor="white",
        edgecolor=BORDER_INK,
        loc="lower right",
        fontsize=8.5,
    )

    fig.tight_layout(pad=1.4)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)
    return True


def render_custom_blue_chart(
    *,
    chart_type: str,
    title: str,
    labels: list[str],
    values: list[float],
    out_path: Path,
    ylabel: str = "论文数（篇）",
    series: dict[str, list[float]] | None = None,
) -> Path:
    """On-demand Chinese-capable Academic Blue chart renderer callable by the Weekly Radar AgentLoop."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _configure_matplotlib_style()

    ctype = chart_type.strip().lower()
    if ctype == "donut":
        fig, ax = plt.subplots(figsize=(6.4, 5.8), dpi=240)
        colors = [DONUT_BLUE_GRADIENT[i % len(DONUT_BLUE_GRADIENT)] for i in range(len(values))]
        total = sum(values) or 1.0
        wedges, _ = ax.pie(
            values,
            startangle=90,
            counterclock=False,
            colors=colors,
            wedgeprops={"width": 0.46, "edgecolor": "white", "linewidth": 2.0},
        )
        for wedge, lbl, val in zip(wedges, labels, values):
            pct = (val / total) * 100.0
            if pct < 5.5:
                continue
            rad = np.deg2rad((wedge.theta2 + wedge.theta1) / 2.0)
            ax.text(
                0.77 * np.cos(rad),
                0.77 * np.sin(rad),
                f"{lbl}\n{pct:.1f}%",
                ha="center",
                va="center",
                color="white",
                fontsize=8.6,
                fontweight="bold",
            )
        ax.set_title(title, fontsize=11.8, fontweight="bold", color=BORDER_INK, pad=10)
        ax.set_aspect("equal")
    elif ctype == "line":
        fig, ax = plt.subplots(figsize=(8.8, 4.7), dpi=240)
        x = np.arange(len(labels))
        series_map: dict[str, list[float]] = series or {ylabel: values}
        for idx, (sname, svals) in enumerate(series_map.items()):
            color = LINE_SERIES_COLORS[idx % len(LINE_SERIES_COLORS)]
            marker = LINE_MARKERS[idx % len(LINE_MARKERS)]
            ax.plot(
                x[: len(svals)],
                svals,
                color=color,
                linewidth=2.5,
                marker=marker,
                markersize=6.5,
                markeredgecolor="white",
                markeredgewidth=1.0,
                label=sname,
            )
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=18, fontsize=8.8)
        ax.set_ylabel(ylabel, fontsize=9.5, color=BORDER_INK)
        ax.set_title(title, fontsize=11.8, fontweight="bold", color=BORDER_INK, pad=10)
        if len(series_map) > 1:
            ax.legend(frameon=True, facecolor="white", edgecolor=BORDER_INK, fontsize=8.5)
        _apply_academic_blue_frame(ax, grid_axis="both")
    else:
        fig, ax = plt.subplots(figsize=(9.4, max(3.8, 0.44 * len(labels) + 1.4)), dpi=240)
        y = np.arange(len(labels))
        max_v = max(values) if values else 1.0
        bars = ax.barh(
            y,
            list(reversed(values)),
            color=BLUE_HATCH_DARK,
            edgecolor=BORDER_INK,
            linewidth=1.2,
            height=0.6,
            hatch="///",
        )
        for rect, val in zip(bars, reversed(values)):
            ax.text(
                val + max_v * 0.025,
                rect.get_y() + rect.get_height() / 2,
                f"{val:g}",
                va="center",
                fontsize=8.6,
                fontweight="bold",
                color=BLUE_NAVY,
            )
        ax.set_xlim(0, max_v * 1.18)
        ax.set_yticks(y)
        ax.set_yticklabels(list(reversed(labels)), fontsize=8.8)
        ax.set_xlabel(ylabel, fontsize=9.5, color=BORDER_INK)
        ax.set_title(title, fontsize=11.8, fontweight="bold", color=BORDER_INK, pad=10)
        _apply_academic_blue_frame(ax, grid_axis="x")

    fig.tight_layout(pad=1.3)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)
    return out_path
