---
name: academic-blue-charts
description: 面向顶级 AI 学术论文与科研周报（论文透镜 · PaperLens）的蓝色学术风格图表绘制 Skill（提炼自 EoG 2610.35598 与 FoG 2610.37405 论文图风）。涵盖深海蓝/钴蓝/钢蓝/天蓝梯度配色、1.5pt 全黑外框、淡蓝灰网格、白边几何标记点、曲线末端同行直标、蓝色梯度甜甜圈分布图以及带斜线/点状纹理的蓝调柱状图。
---

# 蓝色学术风格图表绘制 Skill（EoG / FoG Academic Blue）

> 本文件为仓库内镜像副本（与 `~/.agents/skills/academic-blue-charts/SKILL.md` 同步），供 Paper-Wiki Weekly Radar AgentLoop 通过 `read_skill("academic-blue-charts")` 在沙箱内直接读取复用。

## 1. 标准蓝调主色板
- **Midnight Navy（深海蓝）**：`#0D2B52` — 最强主曲线、Top 1 重点柱、核心文字
- **Royal Cobalt（学术钴蓝）**：`#1D5CD6` / `#1D63B8` — 主方法曲线、最大占比扇区
- **Deep Hatch Blue（深纹蓝）**：`#155B9C` — 带 `'///'` 斜线纹理的工业界/主类柱
- **Steel Blue（钢蓝）**：`#4A77A8` / `#4D96C9` — 分布直方图、带 `'...'` 点状纹理的学术组/次类柱
- **Cerulean / Sky Blue（天青蓝）**：`#64A0DC` / `#89B4F8` — 次级对照曲线、中小型环形扇区
- **Ice Blue Tint（冰蓝浅底）**：`#D6E4F5` — 辅助背景或原始轨迹
- **Coral Highlight / Crimson Threshold（克制点缀）**：`#EB6B7A` / `#A81224` — 仅用于高热突破气泡或阈值参考线

## 2. 视觉铁律
1. **1.5pt 全黑封闭外框**（除甜甜圈图外，`top/right/bottom/left` 四条轴线全部保留）。
2. **纯白画布 + `#E6ECF5` 淡蓝灰细网格**置于数据底层。
3. **白边几何标记点**（`markeredgecolor="white"`，`D / s / o` 区分曲线）+ 末端同行同色直标。
4. **蓝色梯度甜甜圈分布图**：白色 `1.8pt` 扇区分割线 + 环内白色加粗 `名称 + 百分比`。
5. **带几何纹理蓝调柱状图**：黑边 `1.2pt` + 工业界 `'///'` / 学术组 `'...'` 纹理区分 + 紧贴数值直标。
6. **标签全面中文化**：面向中文社交媒体时，图表标题、坐标轴、图例、赛道名与国内机构名必须使用直观中文（保留 `arXiv / cs.AI / HF / Agent / RAG / RL` 等专业简称）。
7. **一图一解读，禁止连贴多图**：每篇周报控制在 3–4 张图，每张图必须归属独立小节，先有 2–3 句文字引出再插图，严禁多张图表连续堆叠；数据 100% 来自 `stats.json` / `analysis.json`，图片存放在 `charts/*.png` 并使用相对路径引用。
