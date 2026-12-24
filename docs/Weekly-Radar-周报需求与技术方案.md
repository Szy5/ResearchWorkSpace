# Paper-Wiki 周度前沿雷达（Weekly Frontier Radar）需求与技术方案

> 创建：2026-12-13 | 状态：CLI + AgentLoop + 蓝色学术图表 Skill + Web 工作台全链路已实现 | 范围：arXiv 周度全量元数据采集、EoG/FoG 蓝调统计绘图、顶级实验室 & 核心学术课题组追踪、AgentLoop 探索式周报撰写、Web 雷达视图与公众号发布

---

## 一、背景与产品定位

Paper-Wiki 已有「单篇精读 + 公众号发布」与「每日论文推荐」两条主线。在此基础上，周度前沿雷达秉持**利他主义**原则，面向 AI / NLP / LLM Agent / 知识图谱方向的博士生与一线科研工作者，解决三大痛点：

1. **看不到宏观全貌与变化率**：单看每日推荐无法掌握某学科分类一整周的新增体量、环比波动、细分赛道冷暖与开源率。
2. **高校按机构抓噪音爆炸**：按“某大学”全校抓取每周会产生上百篇无关论文，而按**核心课题组通讯/末位 PI（Principal Investigator）**追踪才能精准捕捉前沿脉络。
3. **市面周报质量参差（AI Slop 摘要机翻）**：仅靠摘要堆砌 50 篇列表会制造 FOMO 焦虑；高质量周报应克制篇幅、过滤水文、对入围核心论文做正文验真，并在 10 分钟内看清本周真正值得关注的工作。

### 三段式周报结构（无重叠、天然互补）

| 板块 | 定位 | 核心内容 |
| :--- | :--- | :--- |
| **一、本周 arXiv 宏观大盘与更新趋势** | 看全局与变化率 | 总更新篇数（v1 新投稿 vs v2+ 修订）、环比上周、开源代码/模型占比、细分赛道分布表、高频突现新词 + 2 张深海军蓝高清统计图（更新量与赛道趋势图、话题体量-热度四象限图） |
| **二、顶级实验室与核心学术组风向标** | 权威前沿阵地 | **2.1 一线工业界 AI 实验室**（OpenAI / Anthropic / Google DeepMind / Meta / xAI / NVIDIA / MSR / Apple / Ai2 / DeepSeek / Qwen / ByteDance Seed / Moonshot / Zhipu / MiniMax / Tencent / StepFun / Shanghai AI Lab / BAAI）+ **2.2 核心学术课题组**（按 NLP / Agent / 知识图谱领域 ~30 个国内外顶尖组通讯/末位 PI 精准追踪）；高产大户由 Jev 裁判排序后每家最多详写 Top 3 篇，其余折叠为一行索引 |
| **三、Hugging Face 本周社区热榜** | 开源社区与独立黑马 | 聚合过去 7 天 HF Daily Papers 按周度 Upvotes + Jev 质量排序取 Top 10；已在第二部分详写的论文自动改为一行跨板块引用，把篇幅留给真正出圈的独立团队/高校黑马 |

---

## 二、功能与非功能需求状态

| 编号 | 需求描述 | 状态 |
| :--- | :--- | :---: |
| R-RADAR-1 | 按 ISO 周（`YYYY-Www`）分页全量拉取指定 arXiv 分类论文，补采 `primary_category`、`categories`、`version`、`comment`、代码/模型链接与顶会录用 | ✅ 已实现 |
| R-RADAR-2 | 聚合本周 7 天 Hugging Face Daily Papers（含 `upvotes`、`num_comments`、`organization`、`githubRepo`、`githubStars`） | ✅ 已实现 |
| R-RADAR-3 | 批量调用 OpenAlex API 补全作者机构，失败优雅降级不阻断主流程 | ✅ 已实现 |
| R-RADAR-4 | 支持可编辑 `watchlist.yaml`：工业界 Lab 按多源别名/域名/HF 组织匹配；学术课题组按末位 `last_n_authors`（默认 3）匹配 PI，并对高重名中文拼音做分类 + 机构二次消歧（缺机构时自动查 `arxiv.org/html/{id}` 头部） | ✅ 已实现 |
| R-RADAR-5 | 零外部服务本地存储（SQLite `radar.db` + 不可变周度 JSON 快照），支持回溯多周基线计算环比与突现词 | ✅ 已实现 |
| R-RADAR-6 | 确定性 L1 统计 + 零重依赖 L2 话题聚类（`sentence-transformers` 本地缓存或纯 NumPy TF-IDF → 余弦 kNN 图 → `networkx` Louvain 社区发现） | ✅ 已实现 |
| R-RADAR-7 | 复用 TypeSafe AI **Jev System-One** 并发裁判高信号候选池（评估 `quality / novelty / phd_must_read / paper_type / research_track`），未配置 Key 时平滑降级 | ✅ 已实现 |
| R-RADAR-8 | 对最终入围精选（Top 15–25 篇）轻量抓取 `arxiv.org/html/{id}` 提取真实单位、实验量化结果与 Limitations，并导出 `workspace/*.json` 供 **AgentLoop（`RadarAgentReporter` + `RadarSandbox`）** 探索撰写周报（亦支持 `--mode workflow` 与 `--no-llm` 确定性模式） | ✅ 已实现 |
| R-RADAR-9 | 沉淀 **`academic-blue-charts`（EoG/FoG 蓝色学术图风）Skill**，自动渲染全黑框蓝调趋势图、蓝调梯度甜甜圈赛道占比图、斜线/点状纹理实验室柱状图与四象限图，通过 `lint_weekly_report()` 零幻觉校验，并复用现有排版与微信草稿箱链路一键发布 | ✅ 已实现 |
| R-RADAR-10 | Web 工作台「周度雷达」视图（`WeeklyRadar.tsx` + `/api/radar/*`），支持后台任务 SSE 进度、查看蓝调图表、编辑 `watchlist.yaml`、编辑周报 Markdown、公众号 HTML 实时预览推送以及论文卡片一键入库精读 | ✅ 已实现 |

---

## 三、架构设计与代码复用

### 3.1 数据流与分工

```text
arXiv 分页全量 + HF 7天聚合 + OpenAlex 批量补全    ──▶  [确定性 Python · 零 LLM]
                        │
                        ▼
        SQLite (radar.db) + 周度快照 (papers.json)
        + 固定赛道归类 + kNN 图 Louvain 聚类        ──▶  [确定性数学统计 + 趋势/图表]
                        │
                        ▼
     4 通道召回高信号池 (~150 篇) ──▶ Jev 并发裁判   ──▶  [TypeSafe Jev · 过滤水文/排序]
                        │
                        ▼
    最终入围精选 (~15–25 篇) 拉取 arXiv HTML 验真   ──▶  [核实机构 / 量化结果 / 局限]
                        │
                        ▼
   分模块 LLM 生成 + lint 质检 + 论文透镜公众号发布  ──▶  [weekly_report.md → 微信草稿箱]
```

### 3.2 与现有模块的复用边界（零新增第三方依赖）

- **配置与路径**：统一落盘于 `KnowledgeBase/artifacts/.radar/`（受 `ARTIFACTS_DIR` 或 `RADAR_DIR` 控制），不触碰 Layer 0 `raw/` 与单篇 `ingest` 主路径。
- **arXiv & HF 源**：直接复用 `discovery/rate_limit.py`（`ArxivThrottle`）、`discovery/sources/arxiv_source.py`（`normalize_arxiv_id` / `infer_arxiv_id_from_slug` / XML 命名空间）及增强后的 `discovery/sources/hf_daily_source.py`（新增 `organization` / `github_repo` / `github_stars` / `project_page` 字段）。
- **Jev 裁判**：复用了抽离到 `discovery/jev_reranker.py` 的底层 `call_jev_system_one()` 函数。
- **LLM & Prompt**：复用 `ingestion/llm_client.py`（`build_llm_client` + `complete_json` Pydantic 强校验）与 `ingestion/prompt_loader.py`；Prompt 模板按任务彻底隔离，存放于仓库根目录：
  - `prompts/radar_weekly_agent_v1.py`：周报 AgentLoop 专属中文主编 Prompt（自然中文叙事、一图一解读、零内部字段泄漏）；
  - `prompts/radar_weekly_report_v1.py`：确定性/Workflow 分段模式周报 Prompt；
  - `prompts/radar_html_render_v1.py`：周报专属「论文透镜 · PaperLens」公众号 HTML 排版 Prompt（期刊卷首卡片 + 趋势摘要卡片 + 论文简报卡片，完全不复用单篇论文精读的「问题/思路/结果」卡片）。
- **公众号发布**：复用 `publishing/cursor_render.py`（`render_markdown_html(..., prompt_path_override=settings.radar_html_render_prompt_path)`）、`publishing/markdown_renderer.py`（`render_markdown_for_wechat` 本地回退）及抽离的 `publishing/wechat_publisher.py`（`publish_html_file_to_wechat`）。

### 3.3 存储目录契约

```text
KnowledgeBase/artifacts/.radar/
├── radar.db                           # SQLite 跨周历史索引与聚合库
├── watchlist.yaml                     # 可自定义的工业界 Lab、学术 PI 组与固定赛道配置
└── weeks/
    └── 2026-W50/
        ├── papers.json                # 本周全量归一化论文快照（Pydantic 校验）
        ├── analysis.json              # L1 统计、L2 聚类、Part 2/3 入围与去重结果
        ├── workspace/                 # 供 AgentLoop 只读探索的紧凑 JSON 数据包
        │   ├── briefing_pack.json     # 一站式紧凑周报数据包（大盘 + 实验室 + 学术组 + HF Top10）
        │   ├── stats.json
        │   ├── industry_labs.json
        │   ├── academic_groups.json
        │   └── hf_top10.json
        ├── charts/                    # 中文标签 EoG/FoG 蓝色学术统计图（一图一小节穿插引用）
        │   ├── weekly_volume_trend.png
        │   ├── track_distribution_donut.png
        │   ├── top_labs_activity.png
        │   └── topic_quadrant.png
        ├── weekly_report.md           # 三段式前沿周报 Markdown
        └── weekly_report.html         # 周报专属公众号渲染产物（执行 publish / preview 后生成）
```

---

## 四、CLI 使用指南

```bash
# 1. 初始化并查看默认顶级实验室 + NLP/Agent/KG 学术 PI 名单
paper-wiki radar watchlist --init

# 2. 仅拉取本周（或指定周）全量数据，冷启动建议加 --backfill-weeks 4 建立趋势基线
paper-wiki radar harvest --week 2026-W50 --cats cs.AI+cs.CL+cs.LG --backfill-weeks 4

# 3. 基于已拉取数据执行统计、Jev 裁判、HTML 验真、出图与周报生成
paper-wiki radar analyze --week 2026-W50
# 纯确定性模式（不调 Jev/LLM/HTML 验真）：
paper-wiki radar analyze --week 2026-W50 --no-jev --no-html-verify --no-llm

# 4. 一键完成全流程（建议北京时间每周六中午执行）
paper-wiki radar run --cats cs.AI+cs.CL+cs.LG

# 5. 查看历史周次归档
paper-wiki radar list

# 6. 排版并推送至微信公众号草稿箱（默认 cursor 论文透镜主题，也支持 --renderer local）
paper-wiki radar publish --week 2026-W50 --theme 论文透镜
```

---

## 五、模块清单与测试覆盖

- 核心包 `src/paper_wiki/radar/`：
  - `models.py` / `exceptions.py` / `watchlist.py` / `store.py`
  - `harvester.py` / `verifier.py` / `referee.py` / `analyzer.py`
  - `charts.py` / `sandbox.py` / `agent_reporter.py` / `reporter.py` / `service.py`
- Web 后端与前端：
  - `src/paper_wiki/web/routers/radar.py`
  - `web/frontend/src/pages/WeeklyRadar.tsx`
- 确定性单元测试：
  - `tests/unit/test_radar_store_and_watchlist.py`
  - `tests/unit/test_radar_harvester.py`
  - `tests/unit/test_radar_analyzer_and_charts.py`
  - `tests/unit/test_radar_reporter_and_cli.py`
  - `tests/unit/test_radar_agent_and_web.py`
