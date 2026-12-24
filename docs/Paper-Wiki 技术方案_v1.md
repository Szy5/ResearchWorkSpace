# Paper-Wiki 技术方案 v1.6

> 作者：架构设计草稿 | 创建：2026-06-24 | 最后更新：2026-12-24 | 状态：持续维护

---

## 零、当前实现状态

**2026-12-24 · React 阅读工作台**

- `WorkspaceHeader` 统一桌面导航和移动菜单。发现页保持挂载以保留检索和勾选结果。`DiscoveryBanner` 使用本地 SVG 绘制背景，`LibraryOverview` 根据论文列表计算阅读统计，最近访问的 slug 存在 localStorage。精读、周度雷达、图谱、发布和管理页通过 React.lazy 与 Suspense 按需加载。
- `QuickFinder` 使用 cmdk 和已有 Dialog 的焦点管理，复用 `libraryResults` 展示最多七条匹配项。可以跳转到完整检索结果，或把未收录的 arXiv ID 交给发现页预览。路由切换沿用未保存草稿保护。
- `ReadingProgress` 监听正文滚动和尺寸变化，进度仅用于显示。`useScrollMemory` 在阅读布局切换时重新绑定容器，按论文和内容指纹保存 sessionStorage 滚动位置。宽度小于 960px 时伴读全屏显示，保留桌面停靠偏好。

**2026-12-24 · 阅读状态与单篇伴读模型**

- `manifest.paper.is_read` 是独立布尔值，兼容缺字段的历史论文，默认为 `false`。重建 Assets 时继承。列表返回 `is_read`，详情返回 `meta.is_read`。列表接口和路由 Hash 支持 `is_read=true|false`，可与 `reviewed` 组合。
- 列表和卡片通过 `POST /api/papers/batch-read` 提交 `slugs`（1–500 篇）和布尔值 `is_read`。与批量分类共用路径预检、去重、逐篇加锁和原子替换，重复标记跳过写入。精读页通过 `PATCH /api/papers/{slug}/meta` 仅提交 `is_read` 和 `expected_updated_at`，保留本地编辑草稿。Sonner 展示保存结果。
- `GET /api/papers/qa/models` 返回 `default`、`models` 和 `stale`。每个应用实例的 `QAModelCatalog` 使用伴读客户端请求网关的 `/models`，成功缓存 300 秒，失败保留上次结果或配置默认值，15 秒后可重试。只查询目录，无推理请求。候选限 Claude、Gemini、GPT 对话型号，qiqi 另与 `web/services/qa_models.py` 的实测集合取交集。增加 qiqi 型号前需验证流式工具调用及回传工具结果后的回答。配置默认值始终保留。
- `ModelPicker` 用 cmdk 搜索、Floating UI 定位。浏览器按 `paper-wiki.qa-model.{slug}` 记住选择。`POST /api/papers/{slug}/ask` 的可选 `model` 仅作用于该次问答，默认请求无需查询目录。未列出的非默认值在排队前返回 400。手动提问、快捷提问、重试与划词追问共用提交逻辑，按原会话续接，`qa_history.json` 的 `QAExchange.model` 记录每条回答使用的请求型号。

**2026-12-17 · 论文库与 arXiv 出站策略**

- `GET /api/papers` 增加 `created_at`、`tags`、`summary_preview`。导读取已有公众号题名与摘要，缺摘要时读取 `summary.md` 开头的首段，合计不超过 240 字符。列表不调用 LLM、不创建索引。`POST /api/papers/batch-tags` 接收 `slugs`（最多 500 篇）与 `add`、`remove`（分类名 1–40 字符）；预检路径后按篇加锁，从最新 manifest 增量修改 `paper.tags`，原子替换单个文件。重复操作不改时间戳，不提供跨论文事务。资产重建沿用原有标签保留逻辑。
- `LibraryBrowser` 复用全量列表，浏览器端完成跨字段多词 AND、排序及过滤，默认先匹配精确标题/ID，再按标题、元信息与摘要命中加权，同分按 `created_at` 倒序。论文时间优先从现代 arXiv ID 推算首发年月、同月按编号排，无编号回退 `year`，无时间放末尾。`q / category / year / is_read / reviewed / sort` 写入 Hash，空 `category=` 代表未分类；布局偏好存 localStorage。
- `redeploy-web.sh` 默认清除继承的代理变量及 proxychains 注入，只启用 `PAPER_WIKI_AUTO_PROXY=1`。`discovery/sources/arxiv_source.py` 每次操作按需探测 IPv6、IPv4 SSH 转发及中继，传输失败后在既有重试预算内切换，保留直连机会。HTTP 状态码按原镜像/退避策略处理；不改进程环境或 TLS 校验。显式代理和 `NO_PROXY` 优先，端口和开关见 [DEPLOY.md](../DEPLOY.md)。

5. **发现页前沿推荐重构：去 Zotero 化 + HF Daily Papers + Jev System-One 精排（2026-12-05，已实现）**：
   - 新增 `discovery/sources/hf_daily_source.py`（免鉴权拉取 Hugging Face Daily Papers 每日精选与社区 Upvotes）与 `discovery/jev_reranker.py`（并发调用 TypeSafe AI `POST https://api.typesafe.ai/v1/systemone`，单次并行评估 `relevance` / `quality` / `paper_type` / `must_read` 四个结构化决策原语）。
   - `discovery/recommend.py` 彻底移除 Zotero 依赖，改由本地研究画像（`preferences.md` 支持 `Research Profile`、`arXiv Categories`、`Focus Topics`、`Exclude Topics`）+ 本地已收录论文库 + `state.json` 中的 `👍` 正样本 / `👎` 负样本共同驱动本地粗排与 Jev 精排，并维护 `saved_later`（稍后读）列表。
   - `web/routers/recommendations.py` 新增 `GET /api/recommendations/trending`、`POST|DELETE /api/recommendations/like`、`POST|DELETE /api/recommendations/saved`；`web/services/candidate_summary.py` 并发去重为推荐与今日热门生成中文一句话亮点。
   - 前端 `Home.tsx` 与 `CandidateCard.tsx` 重构为「为你推荐｜今日热门｜稍后读」三频道 + 结构化研究画像编辑器 + 论文类型/必读/HF 赞数徽章与 `👍 / ★ / 👎` 快速分诊。

### 阅读工作区与 AI 伴读交互重做（对标 alphaXiv，2026-12-05，已实现）

围绕单篇论文阅读效率与伴读流畅度，在保持 Layer 0/Layer 1 产物边界不变的前提下完成前后端协同改造：

1. **后端多会话 QA 向后兼容扩展（`ingestion/agent/qa_agent.py`、`web/schemas/paper.py`、`web/services/paper_repository.py`、`web/routers/papers.py`）**：
   - `QAExchange` 新增可选 `session_id: str = "default"`，`QAHistoryDoc` 新增 `sessions: list[QASession]`；通过 `sync_qa_sessions()` 在读取旧版 `qa_history.json` 时自动推导并回填默认会话元数据。
   - `POST /api/papers/{slug}/ask` 接受可选 `session_id`，组装 `prior_turns` 时严格按会话隔离上下文；`DELETE /api/papers/{slug}/qa` 支持可选查询参数 `?session_id=...` 单会话删除（不传则清空全部）。
2. **沉浸式阅读壳层与信息架构解耦（`App.tsx`、`PaperDetail.tsx`、`ReadingOutline.tsx`、`PaperInfoDrawer.tsx`）**：
   - 单篇阅读时顶部导航默认紧凑显示，论文列表通过「切换论文」抽屉按需打开。具体操作集中在阅读工具栏，论文标题、作者与操作按钮在 `.reading-scroll` 内随正文滚动。
   - 拆出独立 `ReadingOutline`（宽屏 Sticky + ScrollSpy 高亮，窄屏下拉浮层）与 `PaperInfoDrawer`（合并「前作与范式」和「核验与元信息」），彻底消除工具栏与侧栏重复 Tab。
3. **可变形 AI 伴读工作台（`AssistantWorkspace.tsx`、`PaperCopilotPanel.tsx`、`MarkdownView.tsx`）**：
   - 桌面端默认收起为右下角 FAB 组（主按钮 AI 伴读 + 次按钮论文信息，支持 `⌘J` / `Ctrl+J` 快捷键）；展开默认**右侧停靠**（`dock-right`），支持在 `dock-right` / `dock-left`（`react-resizable-panels` 拖拽调宽）/ `floating`（可拖拽移动与调尺寸）/ `fullscreen`（`Esc` 还原）间自由切换并持久化到 `localStorage`。
   - 伴读回答接入 `MarkdownView`（`compact` 模式）完整渲染 Markdown、表格与 KaTeX 公式；工具检索轨迹默认折叠为单行胶囊可按需展开；新增多会话历史下拉、新建对话、单会话确认删除、自动滚底与复制/重试/追加笔记操作栏。
4. **原地划词浮层与 PDF.js 交互阅读器（`SelectionPopover.tsx`、`PdfViewer.tsx`）**：
   - 引入 `pdfjs-dist` 按需异步加载渲染 PDF Canvas 与可选中文本层，提供分页、缩放、适应宽度、下载与新窗口打开工具栏，无 Canvas 环境下自动降级 `<iframe>`；双栏对照接入 `react-resizable-panels` 支持自由拖拉比例。
   - 精读正文与 PDF 文本层统一接入 `SelectionPopover`，划选文本后在选区附近原地弹出「追问 AI / 解释这段 / 复制」快捷气泡。

### P0/P1 全链路体验重构：SSE 事件流、协作式中断、单篇伴读 QA、确定性 Lint 与推荐可靠性（2026-11-30，已实现）

借鉴 `anthropics/claude-quickstarts`（`roadtrip-planner`、`assistant-ui`、`knowledge-wiki`、`daily-brief`）中已验证的工程模式，在不引入重型外部托管框架、不破坏 Layer 0/Layer 1 边界的前提下完成以下重构：

1. **追加式任务事件流（SSE）与协作式中断（`core/progress.py`、`web/services/job_manager.py`、`web/routers/jobs.py`、`ingestion/agent/loop.py`）**：
   - `JobRecord` 新增 `events: list[JobEvent]`（结构化序号事件，保留最近 300 条持久化事件；`agent.message_delta` 仅向实时订阅者扇出，不膨胀磁盘 JSON）与 `usage`（Token/缓存/工具统计），状态新增 `cancelled`。
   - `PaperAgentLoop` 在执行过程中主动发射 `agent.step_started`、`agent.thinking`、`agent.tool_use`、`agent.tool_result`、`agent.message_delta`、`agent.message`、`agent.usage` 事件，并在每步及流式分片循环中检查 `progress.is_cancelled()`，收到中断请求后抛出 `JobCancelledError` 安全收尾。
   - 新增接口：`GET /api/jobs/{job_id}/events`（全量/增量回放）、`GET /api/jobs/{job_id}/stream`（SSE 实时流 + 心跳）、`POST /api/jobs/{job_id}/cancel`（停止排队或运行中任务）。
   - 前端新增纯函数事件折叠器 `web/frontend/src/utils/jobEventReducer.ts` 与 `useJobStream.ts` Hook：同一纯函数处理历史回放与 SSE 实时增量，断线/重连自动 `resync`，在无 `EventSource` 环境下自动回退轮询。
2. **入口零摩擦化（`discovery/sources/arxiv_source.py`、`web/routers/search.py`、`web/frontend/src/pages/Home.tsx`）**：
   - 新增 `GET /api/search/arxiv/{arxiv_id}` 即时元信息查询接口；粘贴 arXiv ID/URL 后立即展示标题/作者/摘要预览卡，默认开启「下载后立即生成精读（一键入库并精读）」，支持就地切换 `agent` / `workflow` 模式并直接展示实时 `ToolCallCard` 与停止按钮。
3. **单篇伴读 QA 与原文行级溯源（`ingestion/agent/qa_agent.py`、`prompts/paper_qa_agent_v1.py`、`ingestion/agent/sandbox.py`、`web/routers/papers.py`）**：
   - 复用只读 `PaperSandbox` + `PaperAgentLoop` 实现 `PaperQAAgent`，强制每条关键事实附 `[raw/...:Lstart-Lend]` 或 `[assets/...:Lstart-Lend]` 源码锚点，缺失信息必须显式回答“论文未披露（Not in the paper）”。
   - 问答作为 `paper_qa` 后台任务通过同一 SSE 管道流式返回，结果持久化至单篇产物目录 `KnowledgeBase/artifacts/{slug}/qa_history.json`。
   - 新增接口：`POST /api/papers/{slug}/ask`、`GET/DELETE /api/papers/{slug}/qa`、`GET /api/papers/{slug}/source`（基于 `PaperSandbox.read_snippet()` 的安全行号片段读取，严格防路径穿越）。
   - 前端 `PaperDetail` 新增第 4 个辅助面板「问这篇」（`PaperCopilotPanel.tsx`），支持正文划词追问、点击引用芯片弹出 `SourceSnippetModal` 高亮对照原文、以及一键将 Q&A 追加到精读草稿。
4. **零模型成本确定性 `paper_lint()` 核验体检（`assets/lint.py`、`web/services/paper_repository.py`、`web/frontend/src/components/PaperLintPanel.tsx`）**：
   - 新增纯 Python `lint_paper()`：在零 LLM 调用前提下检查元信息完整性、精读篇幅、LaTeX 残留、配图路径有效性/重复性、指标数字是否能在 `raw/` + `assets/paper.md` 命中、以及 `prior_works.json` 与 `references.json` 的对齐情况，输出 `PaperLintReport`（`status` / `score` / `passed_checks` / `findings`）。
   - 暴露 `GET /api/papers/{slug}/lint` 并嵌入 `PaperDetail.lint`，前端核验面板顶部展示红旗摘要并支持一键跳转原文/编辑区。
5. **每日推荐无人值守可靠性升级（`discovery/recommend.py`、`discovery/models.py`、`web/routers/recommendations.py`）**：
   - 在 `artifacts/.recommendations/` 新增 `state.json`（每源独立 `bookmarks`、已推荐 `seen_ids`、已忽略 `dismissed_ids`）与 `preferences.md`（可编辑 `Focus Topics` / `Exclude Topics`）。
   - 任一数据源（Zotero / arXiv）读取异常时绝不推进该源游标，而是在 `RecommendationSnapshot.source_statuses` 中显式标记 `unreadable`；自动过滤已忽略/已在库/偏好排除论文，并对命中 `Focus Topics` 的候选加权且在 `reason` 中标明原因。
   - 新增接口：`POST /api/recommendations/dismiss`、`DELETE /api/recommendations/dismiss/{arxiv_id}`、`GET/PUT /api/recommendations/preferences`、`GET /api/recommendations/state`。

### 单篇论文文件夹 Agent Loop 与 LangSmith Agent Lake 轨迹存储（2026-11-27，已实现）

- 新增 `src/paper_wiki/ingestion/agent/` 子包，在不改动默认单轮 `workflow` 流水线的前提下，为 Layer 1 精读生成新增 `--mode agent` 选项及 `.env` 开关 `INGEST_MODE=agent`（同时作用于 CLI 与 Web 后台生成任务，默认 prompt 为 `prompts/paper_summary_agent_v1.py`）。
- **只读 `raw/` 源码优先沙箱（`sandbox.py`）**：将单篇论文的 `raw/{slug}/`（原始 `.tex` / `tables/*.tex` / `appendix*.tex` / `.bib`，主读区）与 `artifacts/{slug}/assets/`（辅助区，含已转码配图路径）暴露为受控虚拟路径，提供 `list_files`、`read_lines`、`grep_files` 三个只读工具（默认作用域均为 `raw/`），强制过滤样式/二进制噪音、禁止路径穿越与符号链接逃逸，并对单次返回行数/字符数/匹配数设硬上限（`AGENT_MAX_READ_LINES` / `AGENT_MAX_READ_CHARS` / `AGENT_MAX_GREP_MATCHES`）。Turn 0 注入确定性「论文源码环境地图」（`raw/` 文件清单、主 `.tex` 入口与 `\section`/`\input` 行号索引、以及 `assets/figures/` 可用配图清单）。
- **轻量 Append-Only Agent Loop（`loop.py` + `summary_agent.py`）**：基于现有 OpenAI-compatible SDK 手写受控循环（默认 `AGENT_MAX_STEPS=8`），支持单轮并行工具调用、严格 Append-Only 消息历史以最大化前缀 Prompt Caching（同时兼容 OpenAI `prompt_tokens_details.cached_tokens` 与 DeepSeek `prompt_cache_hit_tokens`），并在最后一步自动关闭工具强制收口；最终 Markdown 复用 `SummaryGenerator` 现有去重、路径重写与图注编号后处理。
- **LangChain Agent Lake 接入（`tracing.py`）**：新增 `langsmith>=0.3.0` 依赖，通过 `wrap_openai`、`@traceable` 与 `tracing_context` 将完整阅读轨迹（根链 + 每轮 LLM 调用 + 每次沙箱工具调用 + tags/metadata）异步上报到 LangSmith（SmithDB），并在 `manifest.json` 新增可选字段 `last_trace_id` 关联最近一次 Agent 轨迹（`LANGSMITH_TRACING` 未开启时完全无外发请求）。
- **当前范围边界**：Phase 1 的 Agent Loop 聚焦单篇文件夹内的 `summary.md` 精读与轨迹落盘；`prior_works`/`sci_pattern` 共享上下文、Web 人工 Review Diff 自动通过 `create_feedback` 回传 LangSmith 以及离线 RSI Playbook 演化留待 Phase 2。

### Web 阅读工作台增量（2026-11-03，已实现）

- 前端继续使用 React/Vite/Tailwind，颜色与间距统一为轻量阅读样式。`App` 维护长期存在的发现页、批量选择与任务订阅；不引入新全局状态库。
- `useWorkspaceRoute` 使用 `#/home`、`#/papers/{slug}?q=...&reviewed=false`、`#/publish/{slug}`、`#/publish?document=...`、`#/manage`，适配现有 FastAPI 静态目录挂载。论文库搜索输入替换当前历史项，打开论文/切页写入历史；浏览器前进后退走同一离开保护。
- `NavigationGuardProvider` 注册各编辑区域的脏状态，提供保存/放弃/继续编辑和 beforeunload 提醒；`Dialog` 统一焦点约束、Esc 与关闭后焦点返回。
- `useScrollMemory` 与带版本/内容指纹的 sessionStorage 保存页面、列表、正文位置；检索快照及笔记草稿同样属于当前浏览器会话。localStorage 保留布局偏好、已选论文与 job ID。存储不可用时应用仍可使用，但恢复能力降级。
- `PaperDetail` 按 slug 独立实例化、忽略过期异步加载；正文滚动与辅助面板分离。笔记首个同名标题仅在展示时去重；目录与数学规范化后的 Markdown 使用相同章节位置。
- 保存元信息仍使用 `PATCH /api/papers/{slug}/meta`，不再隐式发送 `meta_reviewed=true`。核验动作单独设置 `meta_reviewed` 或 `prior_works_reviewed`，继续由服务端派生整体 reviewed。前作编辑改为受控表单，纳入同一草稿保护。
- `PaperListItem` 新增默认空字符串的 `arxiv_id`，支持自定义 slug 论文与 arXiv 候选去重。`IngestRequest` 新增可选 `expected_updated_at`，阅读页重跑发送当前版本。
- `useBatchGeneration` 保留 v1 本地选择存储键，逐篇提交以隔离部分失败；持 job ID 重连轮询、失败项单独重试。失去网络仅报告同步异常；没有 ID 的中断提交从任务列表核对。HTTP 提交去重限于当前客户端，不等同于服务端全局幂等。
- 通用 `pollJob` 改为串行请求，避免定时器叠加请求。公众号流程先预览再显式创建草稿，禁止过期包提交；同一表单的连续点击去重，状态不确定时引导核对后台结果。
- Vite API 代理可用 `PAPER_WIKI_API_PROXY` 覆盖，默认仍为 `http://127.0.0.1:8000`。未新增运行依赖。

### Layer 1 重跑提交保护（2026-11-03，已实现）

`IngestPipeline.run` 对已有 manifest 复用 canonical Assets，经 `AssetsReader` 加载；`overwrite` 允许覆盖所选语义产物，显式重建 Assets 仍走 assets 命令。生成内容先写单篇 artifacts 下的临时目录并完成语义附录拼接；生成与验证失败时不替换旧产物。

提交使用与 Web 编辑相同的 `.paper-wiki.lock`，比较生成开始时 manifest.updated_at 与最新版本。可选 expected_updated_at 还用于开始前检查；发生并发编辑则终止覆盖。每个输出以 `os.replace` 替换，manifest 最后更新版本；这是单文件原子替换，不保证多个文件在进程崩溃时作为整体事务提交。

元信息保持原值；summary 重跑重置 meta_reviewed，prior_works 重跑重置 prior_works_reviewed，再派生整体 reviewed。此更改不触发图谱、wiki、嵌入或检索索引更新。


本文档是长期维护文档，既记录已经落地的工程设计，也保留后续 Layer 2/Layer 3 的规划。每次功能实现、架构调整或范围变更后，都应同步更新本节与相关设计章节。Web v1 原型现在作为本地审查工作站入口存在，但不等同于 Layer 3 检索 API。

**路径约定（2026-08-05）**：运行时论文数据统一落在仓库根下的 `KnowledgeBase/`（可用 `KNOWLEDGE_BASE_DIR` / `RAW_DIR` / `ARTIFACTS_DIR` / `GRAPH_*_DIR` 覆盖）。默认布局为 `KnowledgeBase/raw/`、`KnowledgeBase/artifacts/`（含 `.jobs` / `.recommendations` / `.publishing`）、`KnowledgeBase/graph_state/`、`KnowledgeBase/graph_updates/`。`prompts/` 仍在仓库根（代码资产，非论文数据）。下文中的 `raw/{slug}/`、`artifacts/{slug}/` 等相对路径均指该 KnowledgeBase 子树。

| 层次 | 当前状态 | 已落地内容 | 尚未落地内容 |
| ---- | -------- | ---------- | ------------ |
| Layer 0 | 已实现 | `LaTeXParser`、入口文件识别、`\input` / `\include` 内联、核心章节抽取、`paper-wiki parse` | 更复杂 LaTeX 语义解析、PDF OCR/正文回退 |
| Layer 1 | 已实现 | `assets/` 包、`PaperAssetsBuilder`、`AssetsReader`、`PaperAssetsBundle` canonical input、最小 assets contract、`paper-wiki assets <slug...>`、`IngestPipeline` 先构建/复用 assets 再按独立 step 生成 `summary.md`、`prior_works.json`、`sci_pattern.json`，并在 summary 新生成后追加 JSON 语义产物派生的范式/前作综合补充；`SummaryGenerator`、`PriorWorksGenerator`、`PatternGenerator`、**单篇论文文件夹 Agent Loop（`ingestion/agent/`，`--mode agent` + LangSmith Agent Lake 轨迹上报与 `manifest.last_trace_id`）**、Pydantic 校验、prompt 切换、单篇/多篇 `paper-wiki ingest`、`--only` 单语义产物重跑、raw 扫描式 `paper-wiki ingest-all`，并将主论文元信息和 review 状态统一保存在 `manifest.json` 的 `paper` 字段 | 正式 review 命令、`prior_works`/`sci_pattern` 共享 Agent 阅读上下文、Review Diff 自动回传 LangSmith feedback 与离线 RSI Playbook 演化 |
| 发现层 | 已实现 | `discovery/` 包、`paper-wiki search`、`paper-wiki fetch`、`paper-wiki recommend run`、arXiv export API 检索、按 arXiv ID 下载源码/PDF 到 `raw/{slug}/`、RSS 优先且 export API submittedDate fallback 的每日候选池（`normalize_arxiv_id` 已剥离 RSS `oai:arXiv.org:` 前缀）、Zotero 语料、sentence-transformers 重排序、`.recommendations/{date}.json` / `latest.json` 快照、Web 接入（`/api/recommendations/*`、`/api/search`、`/api/papers/fetch`） | 多源检索、本地 reviewed 论文语料源 |
| Layer 2 | 部分实现 | `graph/` 包、reviewed artifacts 读取、Paper 节点与 typed prior-work 关系建模、`graph_state/` 快照、`graph_updates.jsonl` 事件日志、`paper-wiki graph plan/apply`、Neo4j 幂等入库；详见 [Neo4j 科学发现图谱需求与技术方案](./Neo4j%20科学发现图谱需求与技术方案.md) | `wiki/` 包、全局目录、概念页、日志、更多图谱查询 |
| 发布扩展 | 已实现 | `publishing/` 包、`paper-wiki publish wechat`、artifact HTML 定位、图片上传替换、草稿创建；确定性 Markdown→摸鱼绿公众号 HTML 渲染器，输出保存在 `artifacts/.publishing/` 并通过 Web 预览/后台发布；精读笔记一键发布（LLM 标题摘要、封面、公式图片，产物在 `artifacts/{slug}/wechat/`）与任务步骤可视化 | 自动群发、多平台发布、发布统计 |
| Web 原型 | 已实现 | FastAPI + React 工作站；推荐/检索、论文审查、Paper 管理（筛选/批量审查）、Markdown 公众号发布；`JobManager` 使用线程池并将任务落盘到 `artifacts/.jobs/`，`GET /api/jobs` 支持恢复与历史查询，前端批量暂存写入 localStorage | 图谱管理、论文删除/回收站、失败任务一键重试、鉴权、可跨进程恢复执行的队列 |
| Layer 3 | 未实现 | 无 | `retrieval/` 包、向量库、GraphRAG、FastAPI API |
| 测试 | 部分实现 | parser、assets builder、models、mock LLM pipeline、**单篇 Agent 沙箱与 Agent Loop 单元测试**、CLI 多 slug ingest/assets/`--mode agent`、raw 待处理发现、discovery 单元/集成测试（含 RSS `oai:` id 归一化回归测试）、Web discovery 路由单元测试、graph planner 增量事件、微信公众号发布 mock 测试；当前 `pytest` 179 passed | graph/retrieval/api/e2e 测试、真实微信 API smoke test |

当前实现范围必须继续遵守 Layer 0/Layer 1 边界：assets 与 ingest 只生成 `artifacts/{paper-slug}/` 下的 deterministic assets 和独立语义产物，不写入 `wiki/`、图谱、embedding 或检索索引。

## 一、技术选型


| 层次           | 选型                         | 理由                         |
| ------------ | -------------------------- | -------------------------- |
| 语言           | Python 3.11+               | 生态最丰富，LLM/向量库均有一流支持        |
| LLM API      | OpenAI-compatible API（已实现 OpenAI/DeepSeek 配置分支） | 通过统一 SDK 与 `.env` 支持模型切换 |
| Agent 轨迹与可观测性 | LangSmith Python SDK（`langsmith>=0.3.0`，`wrap_openai` + `@traceable`） | 零框架侵入接入 LangChain Agent Lake（SmithDB），存储单篇 Agent Loop 完整阅读轨迹 |
| LaTeX 解析     | 自实现预处理（正则 + 文件拼接）          | 轻量，负责入口识别、`\input` / `\include` 内联、章节与 assets 抽取 |
| LaTeX → Markdown 正文规范化 | Pandoc via `pypandoc_binary`，失败时回退到本地规则 | 普通段落、列表、引用、行内样式由 Pandoc 统一转换；图片落盘、references、复杂表格/算法块仍由 assets builder 控制 |
| 向量库          | ChromaDB（规划）              | 本地持久化、内置元数据过滤、无需部署         |
| Embedding 模型 | BGE / OpenAI embedding（规划） | 精度与成本平衡                    |
| 图谱存储         | 本地 `graph_state/` + `graph_updates.jsonl`，Neo4j 增量入库（部分实现） | 本地快照便于审计，Neo4j 支撑后续图查询 |
| HTTP API     | FastAPI（Web v1 已用于本地审查工作站；Layer 3 检索 API 仍规划中） | 异步、自动 OpenAPI 文档、类型安全      |
| 数据模型         | Pydantic v2                | 验证 + 序列化 + JSON schema 一体化 |
| CLI          | Typer                      | 基于 Pydantic，与 FastAPI 风格统一 |
| 配置管理         | pydantic-settings + `.env` | 统一管理 API Key 和路径配置         |
| HTTP Client      | requests                   | 调用微信公众号 token、素材、草稿箱 API |
| HTML 处理        | BeautifulSoup              | 解析并替换 artifact HTML 中的本地图片引用 |
| 测试           | pytest + pytest-asyncio    | 标准，支持异步测试                  |
| 依赖管理         | conda                      | 速度快，现代 Python 标准           |


---

## 二、系统架构总览

```mermaid
graph TB
    subgraph "用户操作"
        U1[放入论文文件<br/>raw/slug/]
        U2[人工审查<br/>modified artifacts]
        U3[发起查询]
    end

    subgraph "Layer 0: 原始资料"
        L0[LaTeX + PDF<br/>只读存储]
    end

    subgraph "Layer 1: 论文产物 (ingestion/)"
        LP[LaTeXParser<br/>预处理]
        AB[PaperAssetsBuilder<br/>deterministic assets]
        AM[manifest.json<br/>assets/paper.md<br/>sections/references/figures]
        LLM[LLMClient<br/>API 抽象层]
        G1[SummaryGenerator]
        G2[PriorWorksGenerator]
        G3[PatternGenerator]
        A1[summary.md]
        A2[prior_works.json]
        A3[sci_pattern.json]
    end

    subgraph "Layer 2: Wiki 知识层 (wiki/)"
        GR[GraphManager<br/>科学发现图谱]
        IDX[IndexManager<br/>全局目录]
        LOG[LogManager<br/>操作日志]
        CON[ConceptManager<br/>概念页]
    end

    subgraph "Layer 3: 检索接口 (retrieval/ + api/)"
        EMB[Embedder<br/>向量化]
        VS[VectorStore<br/>ChromaDB]
        GQ[GraphQuery<br/>图谱查询]
        API[FastAPI<br/>HTTP 接口]
    end

    U1 --> L0
    L0 --> LP
    LP --> AB
    AB --> AM
    AM --> G1 & G2 & G3
    LLM --> G1 & G2 & G3
    G1 --> A1
    G2 --> A2
    G3 --> A3

    U2 -->|manifest.paper.reviewed=true| AM

    A1 & A2 & A3 --> GR & IDX & LOG & CON
    A1 --> EMB
    EMB --> VS

    U3 --> API
    API --> VS & GQ
    GR --> GQ
```



---

## 三、包结构设计

本节同时展示已实现包与规划包。当前代码仓库已经落地 `core/`、`assets/`、`ingestion/`、`discovery/`、`cli/`、`graph/`、`publishing/`；`wiki/`、`retrieval/`、`api/` 仍属于后续阶段，不应在非相关任务中提前实现。

```
paper_wiki/                         # 主 Python 包
│
├── core/                           # 核心领域模型（无外部依赖）
│   ├── __init__.py
│   ├── models.py                   # 所有 Pydantic 数据模型
│   ├── enums.py                    # 枚举：角色、范式、贡献类型
│   └── config.py                   # 全局配置（路径、API Key）
│
├── assets/                         # Layer 0 → Layer 1 deterministic assets（已实现）
│   ├── __init__.py
│   ├── builder.py                  # 构建 manifest/paper.md/sections/figures/references
│   └── models.py                   # AssetsManifest、SectionsDoc、FiguresDoc、ReferencesDoc
│
├── ingestion/                      # Layer 0 → Layer 1
│   ├── __init__.py
│   ├── latex_parser.py             # LaTeX 预处理与拼接
│   ├── llm_client.py               # LLM API 抽象接口
│   ├── generators/
│   │   ├── summary_generator.py    # 生成 summary.md
│   │   ├── prior_works_generator.py # 生成 prior_works.json
│   │   └── pattern_generator.py    # 生成 sci_pattern.json
│   └── pipeline.py                 # Ingest 流程编排入口
│
├── graph/                          # Layer 1 → Layer 2（已部分实现）
│   ├── __init__.py
│   ├── artifact_reader.py          # 读取 reviewed artifacts
│   ├── models.py                   # 图谱节点、关系、事件与状态模型
│   ├── planner.py                  # artifact -> graph state / JSONL events
│   ├── neo4j_store.py              # Neo4j 幂等写入与查询
│   └── state_store.py              # graph_state / graph_updates 持久化
│
├── publishing/                      # Layer 1 artifact → 外部渠道（已实现）
│   ├── __init__.py
│   ├── artifact_html.py             # 定位和读取 artifacts/{slug}/ 下的 HTML
│   ├── html_processor.py            # HTML 基础校验、本地图片发现与 src 替换
│   ├── models.py                    # WeChatDraftOptions、WeChatDraftResult 等模型
│   ├── wechat_client.py             # 微信 token、图片上传、草稿创建 API client
│   ├── paper_wechat.py              # summary.md → 公众号发布包（标题/摘要/封面/图片/公式）准备与发布
│   ├── math_render.py               # LaTeX → 内联 HTML 或 matplotlib mathtext PNG
│   ├── wechat_limits.py             # 公众号编辑器字数规则（标题 32 / 摘要 120 / 作者 8）
│   ├── cover_generator.py           # 1800×766 封面：标题 + 方法框架图，中英混排字体回退
│   ├── markdown_renderer.py         # Markdown → 摸鱼绿公众号 HTML（公式占位替换为图片/内联 HTML）
│   └── wechat_publisher.py          # 读取 HTML -> 上传图片 -> 创建草稿的编排入口
│
├── discovery/                       # 发现层（已实现）
│   ├── __init__.py
│   ├── models.py                    # SearchCandidate、FetchResult、RecommendationSnapshot 等
│   ├── exceptions.py                # DiscoveryError / Search / Fetch / Recommend 相关异常
│   ├── rate_limit.py                # arXiv 跨进程节流
│   ├── search.py                    # Paper2Search 门面：search/fetch/daily_candidates/zotero_corpus
│   ├── recommend.py                 # Paper2Recommend：Zotero语料 + arXiv候选 + embedding重排序
│   └── sources/
│       ├── arxiv_source.py          # arXiv export API、RSS fallback、源码/PDF下载
│       └── zotero_source.py         # Zotero API 语料拉取与 ID 归一化
│
├── wiki/                           # Layer 1 → Layer 2 wiki 页面层（规划，未实现）
│   ├── __init__.py
│   ├── index.py                    # wiki/index.md 维护
│   ├── concepts.py                 # wiki/concepts/ 维护
│   └── log.py                      # wiki/log.md 维护
│
├── retrieval/                      # Layer 2 → Layer 3（规划，未实现）
│   ├── __init__.py
│   ├── embedder.py                 # 向量化文档，写入 ChromaDB
│   ├── vector_store.py             # ChromaDB 封装
│   ├── graph_query.py              # 图谱遍历查询（溯源、路径、邻居）
│   └── search.py                   # 统一检索入口（向量 + 图谱混合）
│
├── api/                            # HTTP API（规划，未实现）
│   ├── __init__.py
│   ├── app.py                      # FastAPI 应用入口
│   └── routes/
│       ├── papers.py               # /papers 路由
│       ├── search.py               # /search 路由
│       └── graph.py                # /graph 路由
│
└── cli/                            # 命令行工具
    ├── __init__.py
    └── main.py                     # typer CLI 入口

tests/
├── unit/                           # 单元测试（无 LLM 调用）
│   ├── test_latex_parser.py
│   ├── test_assets_builder.py
│   ├── test_models.py
│   └── test_cli.py
├── integration/                    # 集成测试（Mock LLM）
│   └── test_pipeline.py
└── fixtures/
    ├── sample_paper/               # 测试用论文片段
    │   ├── main.tex
    │   └── sections/
    └── expected/                   # 期望输出（快照测试）
        ├── summary.md
        ├── prior_works.json
        └── sci_pattern.json

prompts/                            # Prompt 模板（与代码解耦）
├── paper_summary.py
├── paper_summary_v2.py
├── paper_summary_v3.py
├── paper_summary_v4.py
├── paper_summary_v5.py              # 当前默认 summary prompt（5 分钟粗读；无公式、配图优先；中文图注/表题）
├── wechat_headline_v1.py            # 公众号标题/摘要生成 prompt
├── prior_work_prompt.py
├── sci_pattern_classify_prompt.py
└── pattern_taxonomy.json

pyproject.toml
.env.example
AGENTS.md                           # LLM 操作规范
```

### 包依赖关系

```mermaid
graph LR
    core["core<br/>(models, enums, config)"]
    assets["assets<br/>(builder, manifest, deterministic bundle)"]
    ingestion["ingestion<br/>(llm, generators, pipeline)"]
    wiki["wiki<br/>(graph, index, concepts)"]
    retrieval["retrieval<br/>(embed, search, graph_query)"]
    api["api<br/>(FastAPI routes)"]
    cli["cli<br/>(typer commands)"]

    core --> assets
    core --> ingestion
    assets --> ingestion
    core --> wiki
    core --> retrieval
    ingestion --> wiki
    wiki --> retrieval
    retrieval --> api
    retrieval --> cli
    wiki --> api
    wiki --> cli
```



`core` 是零依赖的纯领域模型层，所有其他模块单向依赖它，不允许循环依赖。

---

## 四、数据模型设计

### 4.1 核心枚举

```python
# core/enums.py

class PriorWorkRole(str, Enum):
    BASELINE = "Baseline"
    INSPIRATION = "Inspiration"
    GAP_IDENTIFICATION = "Gap Identification"
    FOUNDATION = "Foundation"
    EXTENSION = "Extension"
    RELATED_PROBLEM = "Related Problem"

class ContributionType(str, Enum):
    PROBLEM_DEFINITION = "问题定义型"
    MECHANISM_EXPLANATION = "机制解释型"
    METHOD_IMPROVEMENT = "方法改进型"
    BENCHMARK = "评测基准型"

class PatternID(str, Enum):
    P01 = "P01"  # Gap-Driven Reframing
    P02 = "P02"  # Cross-Domain Synthesis
    # ... P03-P15
```

### 4.2 Paper Assets 模型

`assets/models.py` 定义最小 paper assets contract。所有 JSON assets 在写入前都需要通过 Pydantic 校验。

```mermaid
erDiagram
    AssetsManifest {
        str schema_version "paper-wiki-assets-v1"
        str slug PK
        str created_at
        str updated_at
        PaperAssetMeta paper
        SourceProvenance source
        AssetFileIndex files
        AssetCounts counts
        ParserInfo parser
        list warnings
    }
    SectionsDoc {
        list sections
    }
    SectionAsset {
        str id PK
        str type
        str title
        int level
        int order
        str parent_id
        str text
        list labels
        list citations
        list figure_ids
    }
    FiguresDoc {
        list figures
    }
    FigureAsset {
        str id PK
        str label
        str caption
        str source_path
        str asset_path
        str section_id
        str status
        str media_type
    }
    ReferencesDoc {
        list references
    }
    ReferenceEntry {
        str key PK
        str title
        list authors
        int year
        str venue
        str doi
        str arxiv_id
        str url
        list citation_contexts
    }
```

当前文件 contract：

| 文件 | 模型 | 说明 |
| ---- | ---- | ---- |
| `manifest.json` | `AssetsManifest` | bundle 入口、source provenance、文件索引、计数和 warnings |
| `assets/paper.md` | Markdown 文本 | 规范化主文，供 LLM 和人工 debug 复用 |
| `assets/sections.json` | `SectionsDoc` | section 粒度结构，不拆 paragraph/block |
| `assets/figures/manifest.json` | `FiguresDoc` | 图片源路径、asset 路径、caption、label 和状态 |
| `assets/references.json` | `ReferencesDoc` | `.bib` / `.bbl` / citation context 的 structured references |

当前 `AssetFileIndex` 只允许索引上述 assets contract 文件；`summary.md`、`prior_works.json`、`sci_pattern.json` 是 assets 的下游产物，不出现在 assets manifest 的文件索引中。

### 4.3 论文元数据（YAML Frontmatter）

```mermaid
erDiagram
    PaperMeta {
        str slug PK "唯一标识符，如 controlnet-2023"
        str title
        list authors
        int year
        str venue
        str arxiv_id
        list tags
        PatternID primary_pattern FK
        list secondary_patterns
        ContributionType contribution_type
        bool reviewed "人工审查状态"
        date added_date
    }
```



### 4.4 先前工作文档

```mermaid
erDiagram
    PriorWorksDoc {
        str target_slug FK
        str target_title
        str target_venue
        int target_year
        list prior_works
        str synthesis_narrative
    }
    PriorWorkEntry {
        str title
        str authors
        int year
        str arxiv_id "可空"
        PriorWorkRole role
        str relationship_sentence
    }
    PriorWorksDoc ||--o{ PriorWorkEntry : "contains"
```

**已实现：arXiv 静默回填**（`src/paper_wiki/ingestion/prior_works_backfill.py`）——`PriorWorksGenerator` 生成的 `prior_works.json` 里，LLM 只能从论文正文/参考文献抽取 `title`/`authors`/`year`，`arxiv_id` 恒为空。`IngestPipeline.run()` 在写入 `prior_works.json` 之前，会对每条 `arxiv_id` 为空的 `PriorWorkEntry`，用其 `title` 调用与检索页相同的 `discovery_search.search()`，在候选里找标题相似度（`difflib` 归一化后 ratio ≥ 0.82）足够高的第一条，把 `title`/`authors`/`year`/`arxiv_id` 回填成 arXiv 的规范值；找不到可信匹配或检索失败时保留 LLM 原始抽取结果，不中断 ingest。已有 `arxiv_id`（例如人工审查后保留的）不会被覆盖。整个过程是生成流程的一环，对用户无感知，人工审查阶段看到的就是回填后的数据，仍需人工确认匹配是否正确。



### 4.5 科学范式分类文档

```mermaid
erDiagram
    SciPatternDoc {
        str target_slug FK
        str target_title
        PatternID primary_pattern
        str primary_pattern_name
        list secondary_patterns
        list secondary_pattern_names
        str confidence "high | medium | low"
        str reasoning
    }
```



### 4.6 图谱节点与边

```mermaid
erDiagram
    GraphNode {
        str id PK "slug（已收录）或 title-hash（外部节点）"
        str title
        int year
        str venue
        str arxiv_id
        PatternID primary_pattern
        list tags
        bool is_external "true 表示尚未完整收录"
    }
    GraphEdge {
        str source FK "源论文 id（当前论文）"
        str target FK "目标论文 id（前作）"
        PriorWorkRole role
        str relationship_sentence
    }
    GraphNode ||--o{ GraphEdge : "source"
    GraphNode ||--o{ GraphEdge : "target"
```



### 4.7 完整数据流 ER 图

```mermaid
erDiagram
    PaperMeta ||--|| PriorWorksDoc : "slug"
    PaperMeta ||--|| SciPatternDoc : "slug"
    PaperMeta ||--o{ GraphNode : "becomes"
    PriorWorksDoc ||--o{ GraphEdge : "generates"
    GraphNode ||--o{ GraphEdge : "source/target"
```



---

## 五、核心模块详细设计

### 5.1 `assets/builder.py`

**职责**：从 `raw/{slug}/` 构建 `artifacts/{slug}/` 下的 deterministic assets bundle，不调用 LLM。

输出文件：

```text
artifacts/{slug}/
├── manifest.json
└── assets/
    ├── paper.md
    ├── sections.json
    ├── figures/
    │   ├── manifest.json
    │   └── ...
    └── references.json
```

当前接口：

```python
class PaperAssetsBuilder:
    def build(self, slug: str, *, overwrite: bool = False) -> AssetsBuildResult: ...

class AssetsReader:
    def load(self, slug: str) -> PaperAssetsBundle: ...
```

**当前已实现关键设计**：

- `build()` 只做 deterministic 解析、文件复制/渲染、JSON 写入和 Pydantic 校验，不调用 LLM
- 默认不覆盖已有 assets；传入 `--overwrite` / `overwrite=True` 时才允许重写
- `manifest.json` 记录 schema 版本、slug、source provenance、文件索引、计数、parser 信息和 warnings
- 所有产物只写入 `artifacts/{slug}/`，不修改 `raw/`
- 普通 LaTeX 正文优先经 Pandoc 转 Markdown；若 Pandoc 不可用或转换失败，则自动回退到本地正则规则
- Pandoc 只用于文本层规范化，不负责 assets contract 本身：图片路径仍以 `assets/figures/manifest.json` 为准；复杂表格、算法、prompt、代码块等作为 fenced LaTeX block 保留，避免 `\multirow`、`\shortstack`、`\cmark` 等论文宏在转换中丢信息

**Assets-first canonical input 设计**：

- `src/paper_wiki/assets/reader.py` 提供 `AssetsReader`
- `assets/models.py` 提供 `PaperAssetsBundle`
- `assets` 层不再导入或返回 `ParsedPaper`；`ParsedPaper` 只保留给 `paper-wiki parse` 调试入口
- `PaperAssetsBuilder.build()` 只返回 `AssetsBuildResult` 路径和计数，不携带下游 prompt 输入对象
- `AssetsReader.load(slug)` 读取 `manifest.json`、`assets/paper.md`、`assets/sections.json`、`assets/figures/manifest.json`、`assets/references.json`，返回统一的 `PaperAssetsBundle`
- `PaperAssetsBundle` 是所有 Layer 1 下游的唯一 canonical input；summary、prior works、sci pattern、公众号/blog/RAG 预备流程不得重新解析 `raw/`
- `AssetFileIndex` 只索引 assets contract 文件，不再混入 `summary.md`、`prior_works.json`、`sci_pattern.json` 等 LLM 下游产物
- summary 中的图片引用应直接来自 `assets/figures/manifest.json` 的 `asset_path`，不再走 raw 图片路径改写或 summary PDF 后处理

`PaperAssetsBundle` 推荐结构：

```python
class PaperAssetsBundle(BaseModel):
    slug: str
    artifact_dir: Path
    manifest: AssetsManifest
    paper_markdown: str
    sections: SectionsDoc
    figures: FiguresDoc
    references: ReferencesDoc

    def llm_context(self, targets: list[str] | None = None, max_chars: int | None = None) -> str: ...
    def figure_markdown_paths(self) -> dict[str, str]: ...
    def citation_contexts(self) -> dict[str, list[CitationContext]]: ...
```

`llm_context()` 可以保留现有按核心章节组装 prompt 的策略，但它属于 assets bundle 的读取视图，不应再通过 `ParsedPaper.raw_text` 传递。

**summary 专用上下文（2026-10-24）**：`llm_context()` 每类章节只取第一个匹配的一级章节文本，不含子章节，也不含配图信息。`SummaryGenerator` 现在改用 `ingestion/generators/summary_context.py: build_summary_context(bundle, max_chars)`：按 `order` 遍历 sections，取结论之前的全部一级章节及其子章节（结论后只保留 Limitations / Broader Impact，遇到 Appendix/References 标题即停止）；把 ```latex 中的 `tabular` 压缩为 `[TABLE] 原表标题` + 逐行标注格式（`方法名: 多级表头=值; …`，跨整行的分组行变为 `【分组】`，展开 `\multicolumn`，保留 `\textbf` 为 `**x**`），避免小模型把交错列（如 F1/EM）读错；正文中原图的图片行与英文图注行替换为同位置的 `[FIGURE: assets/figures/…]` 标记；末尾追加正文配图清单（`path | 所在章节 | 原图注`）。生成后 `SummaryGenerator` 还会做确定性后处理：表格前补空行、把"我们"统一改为"作者"、把图片后的 `*图：…*` 行并入 alt 并按出现顺序编号为 `图 1、图 2…`。若正文配图少于 5 张（且论文正文有更多可用图），会额外调用一次 `complete_json`，只让模型从未使用的正文图中挑图并给出放置小节与中文图注（`_FigurePlacements`），再由代码确定性地插入到该小节末尾；path 不在候选列表或小节标题不存在的结果直接丢弃，失败时保留原文。`SummaryGenerator` 未指定 prompt 时的兜底默认值为 `DEFAULT_SUMMARY_PROMPT = paper_summary_v5.py`，因此 CLI、Web ingest 与 discovery「抓取并入库」三个入口都使用 v5。预算为 `Settings.summary_max_context_chars`（`SUMMARY_MAX_CONTEXT_CHARS`，默认 60000），超出时按章节权重（实验 1.3、方法等 1.0、引言 0.8、结论/局限 0.7、相关工作/背景 0.5）二分求统一缩放系数逐节裁剪，每节至少保留 600 字符，表格段落不参与裁剪。prior works / pattern 生成器仍使用 `llm_context(max_parse_chars)`。

### 5.2 `ingestion/latex_parser.py`

**职责**：将 `raw/{slug}/` 目录下的 LaTeX 文件预处理为适合 LLM 消费的纯文本。

#### 核心问题

LaTeX 论文有两种常见组织形式，Parser 需要同时支持：

```latex
% 方式 A：内容全写在 main.tex
\section{Introduction}
正文内容直接写在这里...

% 方式 B：main.tex 通过 \input / \include 引用子文件
\input{sections/introduction}
\include{method}
\input{experiments.tex}
```

因此处理分为两个阶段：**先把所有文件合并**，再**按 `\section` 定位目标章节**。

#### 完整处理流程

```mermaid
flowchart TD
    A["raw/{slug}/ 目录"] --> B[读取 main.tex]
    B --> C["递归内联 \\input / \\include\n遇到引用则读取目标文件内容替换"]
    C --> D{目标文件中\n还有 \\input?}
    D -->|是| C
    D -->|否| E[完整合并文本]

    E --> F["提取 \\begin{abstract}...\\end{abstract}"]
    E --> G["正则切分所有 \\section 块\n得到 章节名->内容 映射"]

    G --> H["关键词模糊匹配\n将章节名归类为\nIntro / RelatedWork / Method / Experiments"]
    H --> I{命中目标章节?}
    I -->|是| J[加入目标内容]
    I -->|否| K[丢弃]

    F --> L["去噪处理\n- 去除 figure/algorithm 环境（保留 caption）\n- 去除注释行（% 开头）\n- 去除纯格式命令（vspace/hspace 等）\n- 保留 equation / table / 正文"]
    J --> L

    L --> M["按优先级拼接\nAbstract → Intro → Method\n→ RelatedWork → Experiments"]
    M --> N{超出 32k 字符?}
    N -->|是| O["按优先级裁剪\n保留 Method 和 Intro\n截断 Experiments"]
    N -->|否| P["返回章节文本视图"]
    O --> P
    P --> Q["供 PaperAssetsBundle.llm_context() 使用"]
```

#### 章节名模糊匹配规则

论文章节名没有统一规范，使用关键词列表匹配：

```python
TARGET_SECTIONS: dict[str, list[str]] = {
    "introduction": ["introduction", "motivation", "overview"],
    "related_work": ["related work", "background", "prior work",
                     "literature review", "related"],
    "method":       ["method", "approach", "model", "framework",
                     "proposed", "our method", "methodology",
                     "technique", "algorithm"],
    "experiments":  ["experiment", "evaluation", "result",
                     "empirical", "analysis", "benchmark"],
}
# abstract 单独处理：走 \begin{abstract}...\end{abstract} 环境
```

匹配逻辑：章节名小写后，检查是否包含任意关键词。`\subsection` 也参与匹配，但优先级低于 `\section`（用于 Related Work 作为 Introduction 子节的情况）。

#### 边界情况处理

| 情况 | 处理方式 |
|------|---------|
| `\section[短标题]{完整标题}` | 提取 `{...}` 中的完整标题，忽略 `[...]` |
| `\input{method}` 无扩展名 | 自动补 `.tex` 后缀后在 `paper_dir` 下搜索 |
| `\input{sections/method}` 带路径 | 相对于 `paper_dir` 解析路径 |
| 循环 `\input` 引用 | 维护 `visited: set[Path]`，已访问文件跳过 |
| Related Work 是 Intro 的 `\subsection` | `\subsection` 也做关键词匹配，优先级低于 `\section` |
| 论文无 `main.tex` | 按文件大小降序取最大的 `.tex` 文件作为入口 |

#### 接口定义

```python
class LaTeXParser:
    def find_entry_file(self, paper_dir: Path) -> Path: ...
    def inline_inputs(self, tex_path: Path, base_dir: Path) -> str: ...
    def split_by_section(self, text: str) -> dict[str, str]: ...
    def match_target_sections(self, sections: dict[str, str]) -> dict[str, str]: ...

    def _inline_inputs(self, tex_path: Path, base_dir: Path,
                       visited: set[Path] | None = None) -> str:
        """递归内联 \\input / \\include，防止循环引用"""

    def _split_by_section(self, text: str) -> dict[str, str]:
        """用正则 r'\\section\\*?\\{([^}]+)\\}' 切分，返回 {章节名: 内容}"""

    def _match_target_sections(self, sections: dict[str, str]
                                ) -> dict[str, str]:
        """关键词模糊匹配，返回 {intro/method/... : content}"""

    def _strip_latex_noise(self, text: str) -> str:
        """去除 figure/algorithm 环境、注释行、格式命令"""

    def _assemble_and_truncate(self, abstract: str,
                                sections: dict[str, str],
                                max_chars: int = 32000) -> str:
        """为 PaperAssetsBundle.llm_context() 提供按优先级拼接并按需截断的视图"""
```

目标架构中，`LaTeXParser` 不再向 Layer 1 下游输出临时 `ParsedPaper`。它只提供入口识别、文件内联、基础清洗与章节定位能力；跨模块输入由 `AssetsReader.load()` 返回的 `PaperAssetsBundle` 承担。CLI `parse` 可保留为调试入口，但其展示内容应来自同一套 assets 构建/读取逻辑，避免形成第二条解析链路。

---

### 5.3 `ingestion/llm_client.py`

**职责**：抽象 LLM API 调用，屏蔽具体模型差异，支持 OpenAI-compatible 模型切换。

```mermaid
classDiagram
    class LLMClient {
        <<abstract>>
        +complete(system: str, user: str) str
        +complete_json(system: str, user: str, schema: type) BaseModel
    }
    class OpenAIClient {
        -api_key: str
        -model: str
        +complete()
        +complete_json()
    }
    LLMClient <|-- OpenAIClient
```



**关键设计**：

- `complete_json()` 内置 JSON 解析重试，处理 LLM 输出非法 JSON 的情况
- 通过 `API_KEY` / `BASE_URL` / `MODEL_NAME` 以及 OpenAI-style aliases 配置模型
- 当前已实现 OpenAI-compatible 客户端；token 用量与成本追踪仍未实现

---

### 5.4 `ingestion/pipeline.py`

**职责**：Ingest 流程的编排入口，当前协调 AssetsBuilder + 可独立执行的语义产物 Generator，并写入 Layer 1 artifacts。Wiki 更新属于后续 `review` 阶段，尚未实现。

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant Pipeline
    participant AssetsBuilder
    participant AssetsReader
    participant SummaryGen
    participant PriorWorksGen
    participant PatternGen
    participant WikiManager

    User->>CLI: paper-wiki ingest {slug} [slug ...] / ingest-all
    CLI->>Pipeline: run(slug, only=None)
    Pipeline->>AssetsBuilder: build(slug) only when assets manifest is missing
    AssetsBuilder-->>Pipeline: manifest.json + assets/
    Pipeline->>AssetsReader: load(slug)
    AssetsReader-->>Pipeline: PaperAssetsBundle

    Pipeline->>SummaryGen: generate(bundle)
    SummaryGen-->>Pipeline: summary.md

    Pipeline->>PriorWorksGen: generate(bundle)
    PriorWorksGen-->>Pipeline: prior_works.json

    Pipeline->>PatternGen: generate(bundle)
    PatternGen-->>Pipeline: sci_pattern.json

    Pipeline->>Pipeline: append summary semantic context when summary was generated
    Pipeline->>Pipeline: 写入 artifacts/{slug}/
    Pipeline-->>User: assets + 所选语义产物生成完毕，请人工审查

    Note over User,WikiManager: 以下为规划中的 review 入库阶段
    User->>CLI: paper-wiki review {slug}
    CLI->>WikiManager: update_all(slug)
    WikiManager->>WikiManager: 更新图谱、index.md、log.md
```



**已实现关键设计**：

- Pipeline 保持单篇论文职责，CLI 负责把单个或多个 slug 逐个送入 Pipeline
- Pipeline 在语义产物生成前先构建或复用 `manifest.json` 与 `assets/`
- CLI 的 `ingest-all` 会扫描 `raw/` 下包含 `.tex` 的论文目录，默认只选择缺少所选 Layer 1 产物的 slug；`--overwrite` 会选择全部 raw 论文
- 默认不覆盖已有 artifact，只有传入 `--overwrite` 时才允许重写所选语义产物
- 支持切换 summary、prior works、sci pattern 三类 prompt
- 支持 `--only summary|prior_works|sci_pattern`，可单独重跑某个语义产物；`prior-works` 和 `pattern` 是 CLI 别名
- 当本次生成了 `summary.md` 时，Pipeline 会在全部所选 step 完成后读取本次生成或磁盘已有的 `prior_works.json` / `sci_pattern.json`，把主要/次要科学发现范式和分类理由追加到 `## 科学发现范式`，把 `synthesis_narrative` 追加到 `## 先前工作分析`
- `prior_works` step 生成结果写盘前，会对每条缺 `arxiv_id` 的前作做一次 arXiv 标题回填（见 4.4 节），过程对用户无感知；单条检索失败或匹配度不足只跳过该条，不影响其余产物生成
- ingest 不写入 `wiki/`、图谱、embedding 或检索索引

**当前流程**：

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant Pipeline
    participant AssetsBuilder
    participant AssetsReader
    participant SummaryGen
    participant PriorWorksGen
    participant PatternGen

    User->>CLI: paper-wiki ingest {slug} [slug ...] / ingest-all
    CLI->>Pipeline: run(slug, only=selected targets)
    Pipeline->>AssetsBuilder: build(slug) only when assets manifest is missing
    AssetsBuilder-->>Pipeline: manifest.json + assets/
    Pipeline->>AssetsReader: load(slug)
    AssetsReader-->>Pipeline: PaperAssetsBundle

    Pipeline->>SummaryGen: generate(bundle)
    SummaryGen-->>Pipeline: summary.md

    Pipeline->>PriorWorksGen: generate(bundle)
    PriorWorksGen-->>Pipeline: prior_works.json (arxiv_id 均为空)
    Pipeline->>Pipeline: backfill_prior_works_from_arxiv（按标题搜索、相似度过滤、静默回填，best-effort）

    Pipeline->>PatternGen: generate(bundle)
    PatternGen-->>Pipeline: sci_pattern.json

    Pipeline->>Pipeline: append summary semantic context when summary was generated
    Pipeline->>Pipeline: 写入 artifacts/{slug}/
    Pipeline-->>User: assets + 所选语义产物生成完毕，请人工审查
```

**规划设计**：

- `ingest` 和 `review` 是两个独立命令，强制分离"生成"与"入库"
- Pipeline 支持 `--only summary|prior_works|sci_pattern` flag，可单独重跑某一步
- review 阶段只接收 `manifest.paper.reviewed=true` 的 artifact，并触发 Wiki / Graph / Index 更新

---

### 5.4.1 Web 管理、Markdown 发布与任务生命周期（已实现）

- `web/services/job_manager.py` 仍用进程内线程池执行同步生成任务，但每次状态变化会原子写入 `artifacts/.jobs/{job_id}.json`。`GET /api/jobs` 支持按 `slug`、`target`、`status` 查询，供管理页展示历史和页面恢复轮询。
- 页面切换或浏览器刷新不会取消 worker。批量候选、状态和 job 映射保存在 `localStorage`；推荐刷新从任务列表找回。服务进程退出后不恢复执行，启动时把遗留 `pending/running` 标记为失败并保留原因。
- `POST /api/papers/batch-review` 同时设置 `meta_reviewed` 与 `prior_works_reviewed`；管理页以表格方式提供关键词、reviewed、primary pattern 过滤、多选和批量审查。删除、图谱纠错和失败任务重试仍未实现。
- `/api/publishing/markdown/*` 把 UTF-8 Markdown、可选正文图片/封面保存到 `artifacts/.publishing/{document_id}/`。`publishing/markdown_renderer.py` 确定性输出摸鱼绿主题正文片段，只使用内联样式和 `span leaf`，不包含脚本、外链 CSS 或文档外壳；草稿发布复用现有图片替换和 WeChat client，并作为后台 job 执行。未提供封面或 `thumb_media_id` 时，`publishing/cover_generator.py` 按标题生成 JPEG 封面并上传。
- **精读笔记一键发布（2026-10，排版策略 2026-10-31 更新）**：`web/routers/wechat.py` 提供 `GET /api/publishing/wechat/config`、`GET|PATCH /api/papers/{slug}/wechat`、`POST /api/papers/{slug}/wechat/prepare`（body 可带 `title/digest/author/regenerate_headline/publish`，`publish=true` 即一键发布）、`POST /api/papers/{slug}/wechat/publish`、`POST|DELETE /api/papers/{slug}/wechat/cover`、`GET /api/papers/{slug}/wechat/preview`。核心逻辑在 `publishing/paper_wechat.py`：读取 `summary.md`（剥离尾部语义附录后的正文只用于生成标题/摘要）→ 用 `prompts/wechat_headline_v1.py` 调用 LLM 生成标题/摘要，失败回退 → **正文不再 LLM 改写**，对全文做 `strip_formulas` 后作为底稿（v5 summary 本身已是约 5 分钟、无公式的粗读博客）→ 图片复制到 `wechat/images/` 并转 JPG（PDF 取首页、长边 ≤1280、<950KB），优先把 framework/overview/pipeline/model/框架/概览/流程/架构 类图作为封面与开头方法图；方法图经 `lead_figure_caption` 取图注后，与标题/作者/单位/来源信息块一并前置写入 `wechat/article.md`（方法章节原图保留）→ 调用 `publishing/cursor_render.render_markdown_html`（Cursor 无头 `agent -p --force --trust`，prompt `blog_html_render_v1.py`，默认主题「摸鱼绿」，走 gzh-design skill）生成 `wechat/article.html`，产物校验 `validate_wechat_html` → 生成封面 → 写 `package.json`。发布时复用 `wechat_publisher` 上传封面、正文图片并创建草稿。`markdown_renderer` 仍保留给「上传 Markdown」发布页使用。`PriorWorksGenerator.ensure_chinese_narrative` 与 `WECHAT_PROXY` 行为不变。
- **作者与单位（2026-10）**：`LaTeXParser._extract_authors` 改为读取所有 `\author` 块（含 authblk 多处 `\author[..]{}`、`\icmlauthor`），在有独立单位命令时把 `\author` 内所有行视为作者，否则每个 `\And` 分组取到第一条单位行之前的所有行；新增 `_extract_affiliations`，只保留匹配机构关键词的行。`PaperAssetMeta` 新增 `affiliations: list[str]`（默认空，旧 manifest 兼容），`paper-wiki assets` 写入该字段。
- **arXiv ID 回填与公众号标题会议前缀（2026-11-25）**：`PaperAssetsBuilder` 在写入 `manifest.json` 时用 `infer_arxiv_id_from_slug(slug)` 填充 `paper.arxiv_id`（重建时保留已有 venue/year/审查标记）；列表/详情/公众号 `_read_meta` 在字段为空时同样从 slug 推断。`prepare_paper_wechat` 生成标题后若元信息有会议名，自动加 `NeurIPS 2026 | ` 风格前缀（年份仅在 2015–2035 时拼接；标题已带前缀则不重复）。
- **任务步骤（2026-10）**：`core/progress.py` 用 ContextVar 提供 `plan/step/detail/skip`，业务代码在 job 线程外调用是 no-op。`JobManager.submit(..., steps=[StepSpec])` 预登记步骤，`_JobProgressSink` 更新 `JobRecord.steps`（`pending|running|succeeded|failed|skipped`、`external`、`detail`、起止时间）；ingest 不改管线代码，而由 `progress_messages.step_for_log` 把日志行映射到 fetch/assets/summary/prior_works/sci_pattern 步骤。前端 `components/JobSteps.tsx` 渲染步骤条与计时，`external` 非空且运行中时显示"正在请求 LLM / 微信 API"。微信错误码在 `publishing/exceptions.py` 中附中文提示。
- 今日推荐卡片使用固定两列布局：文本占剩余宽度，缩略图始终位于整个卡片的右侧。

---

### 5.5 `wiki/` 模块（规划，未实现）

**职责**：维护跨论文 wiki 页面层，包括 `wiki/index.md`、`wiki/concepts/` 与 `wiki/log.md`。科学发现图谱的规划与实现已经迁移到独立 `graph/` 包，不再新增旧式 `wiki/graph.py` 或 NetworkX/JSON 双轨实现。

**关键设计**：

- `wiki/` 只负责人可读知识页面，不负责图谱事件、Neo4j 写入或图查询
- 页面更新应发生在人工 review 之后，而不是 `ingest` 阶段
- 需要引用图谱关系时，通过已实现的 `graph/` 包或后续图查询接口读取，不直接维护第二份图结构

---

### 5.6 `retrieval/` 模块（规划，未实现）

**两种检索模式**：

```mermaid
graph TB
    Q[用户查询] --> R{查询类型}
    R -->|自然语言| VS[向量检索<br/>ChromaDB]
    R -->|结构化| GQ[图谱查询<br/>Neo4j / graph 包]

    VS --> C1[summaries collection<br/>按 H2 章节切块]
    VS --> C2[prior_works collection<br/>relationship_sentence 粒度]
    VS --> C3[concepts collection<br/>整篇概念页]

    GQ --> GQ1[溯源/影响力查询]
    GQ --> GQ2[范式聚类查询]
    GQ --> GQ3[路径查询]

    C1 & C2 & C3 --> MR[元数据过滤<br/>venue/year/pattern/tags]
    MR --> SR[SearchResult 列表]
    GQ1 & GQ2 & GQ3 --> SR
```



**ChromaDB Collections 设计**：


| Collection    | 文档单元                     | Metadata 字段                                            |
| ------------- | ------------------------ | ------------------------------------------------------ |
| `summaries`   | summary.md 按 H2 章节切分     | slug, year, venue, primary_pattern, tags, section_name |
| `prior_works` | 每条 relationship_sentence | slug, role, target_title                               |
| `concepts`    | 整篇概念 Markdown            | concept_name, related_slugs                            |


**关键设计**：只有 `manifest.json` 中 `paper.reviewed=true` 的 artifact 才会被 Embedder 索引。

---

## 六、API 设计（规划，未实现）

### 6.1 路由总览

```
POST   /assets/{slug}                   触发 deterministic assets 构建（不调用 LLM）
POST   /ingest/{slug}                   触发 Ingest（先构建/复用 assets，再生成所选语义产物）
PATCH  /papers/{slug}/review            标记为已审查，触发 Wiki 更新
GET    /papers/{slug}                   获取论文详情（assets manifest + 语义产物）
GET    /papers/{slug}/summary           获取 summary.md 内容
GET    /papers/{slug}/prior-works       获取 prior_works.json
GET    /papers/{slug}/pattern           获取 sci_pattern.json

GET    /search?q=&pattern=&year_min=&venue=   语义搜索 + 元数据过滤
GET    /graph/{slug}/ancestors?depth=2        溯源查询
GET    /graph/{slug}/descendants?depth=2      影响力查询
GET    /graph/path?from={slug}&to={slug}      路径查询
GET    /graph/pattern/{pattern_id}            范式聚类

GET    /wiki/index                      获取全局目录
GET    /wiki/concepts/{name}            获取概念页
GET    /wiki/log?limit=20              获取操作日志
```

### 6.2 统一响应格式

```python
class APIResponse(BaseModel, Generic[T]):
    data: T
    total: int | None = None
    message: str = "ok"

class SearchResult(BaseModel):
    slug: str
    title: str
    score: float
    source_type: str       # "summary" | "prior_works" | "concept"
    section: str | None    # 命中的章节名
    snippet: str           # 上下文片段
    metadata: PaperMeta
```

---

## 七、CLI 命令设计

```bash
# 已实现：Layer 0 / Layer 1
paper-wiki parse {slug}                       # 解析 LaTeX，打印 Layer 0 摘要
paper-wiki assets {slug} [slug ...]           # 构建 deterministic assets，不调用 LLM
paper-wiki ingest {slug}                      # 生成单篇 assets + 语义产物（不入库）
paper-wiki ingest {slug1} {slug2} --overwrite # 批量生成多篇 assets + 语义产物
paper-wiki ingest {slug} --only pattern -f    # 只重跑 sci_pattern.json
paper-wiki ingest-all                         # 扫描 raw/，生成未完成 Layer 1 产物的论文
paper-wiki search "RAG with graph"            # arXiv export API 检索候选论文
paper-wiki fetch 2406.00552                   # 下载 arXiv 源码/PDF 到 raw/{slug}/
paper-wiki fetch 2406.00552 --and-ingest      # 拉取后立即复用 IngestPipeline 生成 Layer 1
paper-wiki recommend run --max-papers 15      # 生成 artifacts/.recommendations 快照
paper-wiki graph plan {slug} [slug ...]      # 从 reviewed artifacts 生成图谱快照和 JSONL 事件
paper-wiki graph apply                        # 把未应用事件写入 Neo4j

# 规划：人工审查与入库
paper-wiki review {slug}              # 审查后入库（更新图谱+索引）

# 规划：查询
paper-wiki graph ancestors lora-2022 --depth 3
paper-wiki graph path gpt3-2020 rlhf-2022

# 规划：维护
paper-wiki lint                        # Wiki 健康检查
paper-wiki rebuild-index               # 重建向量索引
paper-wiki status                      # 显示库统计（论文数、图谱节点/边数等）

# 规划：服务
paper-wiki serve --port 8000           # 启动 HTTP API
```

当前环境尚未安装 console script 时，可用 `PYTHONPATH=src python -m paper_wiki.cli.main ...` 调用同一套入口。

---

## 八、测试策略

### 8.1 测试分层

```
tests/
├── unit/           纯逻辑测试，无 IO、无 LLM
├── integration/    含 IO，LLM 调用 Mock
└── e2e/            真实调用（仅 CI 偶尔运行，需要 API Key）
```

### 8.2 各层测试重点

**单元测试**（快速，始终运行）：


| 模块             | 测试内容                    |
| -------------- | ----------------------- |
| `latex_parser` | 噪声去除、章节提取、截断逻辑、多文件拼接    |
| `assets`       | manifest/sections/figures/references 写入、路径校验、复用已有 assets |
| `models`       | Pydantic 验证规则、序列化/反序列化  |
| `graph`        | 节点增删、路径查找、外部节点升级、模式分布统计 |
| `enums`        | 枚举值合法性                  |


**集成测试**（较慢，PR 时运行）：

```mermaid
sequenceDiagram
    participant Test
    participant Pipeline
    participant MockLLM
    participant FS as 文件系统

    Test->>MockLLM: 注册固定返回值（fixtures/expected/）
    Test->>Pipeline: run("test-paper")
    Pipeline->>MockLLM: complete_json(...)
    MockLLM-->>Pipeline: 返回预设 fixture
    Pipeline->>FS: 写入 artifacts/test-paper/
    Test->>FS: 读取产物
    Test->>Test: 断言与 expected/ 快照匹配
```



**快照测试**：`expected/` 目录保存期望的 artifact 内容，用于检测 Prompt 修改导致的输出变化是否符合预期（类似前端的 snapshot test）。

**E2E 测试**：使用真实小论文（~5 页），调用真实 LLM API，验证端到端流程不报错、产物结构合法。仅在 `CI_E2E=true` 时运行。

---

## 九、可维护性设计

### 9.1 Prompt 与代码完全解耦

所有 Prompt 存放在 `prompts/` 目录的独立文件中，生成器代码只负责加载 Prompt、填充变量、调用 API。**修改 Prompt 不需要改代码**，也不会触发代码层的测试失败。

```mermaid
graph LR
    P[prompts/paper_summary_v2.py] -->|读取| SG[SummaryGenerator]
    SG -->|调用| LLM[LLMClient]
```



### 9.2 LLM 可替换

通过 `LLMClient` 抽象层隔离模型调用。当前已实现 OpenAI-compatible 客户端，可通过 `.env` 中的 `API_KEY`、`BASE_URL`、`MODEL_NAME` 切换 OpenAI、DeepSeek 或兼容网关；Claude 等非 OpenAI-compatible 客户端仍属于规划。

### 9.3 Discovery 配置

发现层沿用 `core/config.py: Settings` 和 `.env`，不另起配置系统。Paper2Search 新增 `ARXIV_MIN_INTERVAL`、`SEARCH_MAX_RESULTS`、`FETCH_DOWNLOAD_TIMEOUT_SECONDS`；Paper2Recommend 新增 `ZOTERO_ID`、`ZOTERO_KEY`、`ZOTERO_LIBRARY_TYPE`、`ZOTERO_IGNORE`、`ARXIV_QUERY`、`MAX_PAPER_NUM`、`RECOMMEND_CANDIDATE_POOL_SIZE`、`RECOMMEND_EMBEDDING_MODEL`。`ZOTERO_ID` 会归一化纯数字 ID、`users/...` 和 `groups/...` URL 片段。

### 9.4 幂等设计

当前 Layer 1 写操作采用显式覆盖策略：`paper-wiki assets` 默认拒绝覆盖已有 assets，只有传入 `--overwrite` 时才重写 assets；`paper-wiki ingest` 默认拒绝覆盖已有语义产物，但会复用已存在的 assets，只有传入 `--overwrite` 时才重建 assets 并重写所选语义产物。`ingest-all` 默认通过所选 Layer 1 文件是否存在来跳过已处理论文，传入 `--overwrite` 时会把所有 raw 论文送入同一条 pipeline 重跑。后续重建索引应先清空目标 ChromaDB collection 再重新索引，保证失败后可以安全重试。

### 9.5 渐进式引入

系统各层相互独立，可以分阶段上线：

```mermaid
gantt
    title 渐进式交付计划
    dateFormat  YYYY-MM-DD
    section Phase 1 核心
    LaTeXParser + LLMClient         :p1a, 2026-06-25, 3d
    三个 Generator                   :p1b, after p1a, 3d
    CLI parse/assets/ingest 命令     :done, p1c, after p1b, 2d
    CLI review 命令                  :p1d, after p1c, 2d

    section Phase 2 Wiki
    GraphManager                    :p2a, after p1c, 3d
    IndexManager + LogManager       :p2b, after p2a, 2d
    CLI graph/lint 命令              :p2c, after p2b, 2d

    section Phase 3 检索
    Embedder + VectorStore          :p3a, after p2c, 3d
    SearchAPI + GraphQuery API      :p3b, after p3a, 3d
    FastAPI 服务                    :p3c, after p3b, 2d
```



### 9.6 日志与可观测性

- 所有 LLM 调用记录：模型名、token 用量、耗时、成本估算（写入 `wiki/log.md`）
- 所有失败的 JSON 解析记录原始 LLM 响应（写入 `logs/llm_errors/`），便于 Prompt 调试
- `paper-wiki status` 命令可实时查看库的健康状态

### 9.7 轻量活脉络层（已实现，基于 NetworkX 内存图，已彻底退役 Neo4j 同步）

为解决传统“人工双核验门禁 (`meta_reviewed && prior_works_reviewed`) + CLI 增量日志 + Neo4j 同步”在个人研究场景下维护成本过高且与 Web 阅读割裂的问题，Web 层采用零外部服务进程的内存 `NetworkX` 图谱引擎，并已彻底移除旧 `src/paper_wiki/graph/` 与 `KnowledgeBase/graph_state/`、`KnowledgeBase/graph_updates/`：

- **生成期源头纠偏与 3 级权威核验**：
  - `PriorWorksGenerator` 现将 `assets/references.json` 压缩为带 `ref_key` 的参考文献清单喂入 Prompt，优先按 `ref_key`/高阈值标题确定性回填精确标题、作者、年份与 arXiv ID。
  - `prior_works_backfill.py` 升级为 3 级核验：本地 `references.json` 对齐 → 批量 `export.arxiv.org` `id_list` 真伪校验（自动捕获并清除 LLM 编造的假 arXiv ID，同时支持结合官方摘要识别 `LLaVA`/`GraphRAG` 等别名论文并规范化官方标题）→ 标题反查补全；支持 `paper-wiki lineage repair [--dry-run]` 一键清洗存量库。
- **内存图引擎（`src/paper_wiki/web/services/lineage_service.py`）**：
  - 基于 `networkx.DiGraph` 与文件 mtime 指纹缓存，直接实时读取 `KnowledgeBase/artifacts/*/{manifest.json,prior_works.json,sci_pattern.json,assets/references.json}`，**取消 `reviewed` 硬门禁**。
  - 自动计算引文 **PageRank 核心度**（`nx.pagerank`）、**社区发现研究脉络簇**（`nx.community.greedy_modularity_communities`，结合直接引用与 IDF 加权共引边）与**单篇 2-Hop 聚焦子图**。
- **Web API**（`src/paper_wiki/web/routers/lineage.py`）：
  - `GET /api/papers/{slug}/lineage`：上游活前作（标注 `in_library` / `library_slug` / `also_cited_by`）、库内同源论文与库内后续引用。
  - `GET /api/papers/{slug}/ego-graph`：返回单篇 2-Hop 聚焦子图 `{nodes, edges}`，由前端 `LineageMiniGraph` 渲染可点击 SVG 脉络小图。
  - `GET /api/lineage/foundations`：按依赖次数与 PageRank 核心度排序的高频基石补课榜。
  - `GET /api/lineage/clusters`：自动聚类的研究脉络簇视图。

### 9.8 周度前沿雷达与统计周报（已实现，独立包 `src/paper_wiki/radar/`）

面向博士生与一线研究者的周度前沿追踪模块，详细设计与需求清单见 `docs/Weekly-Radar-周报需求与技术方案.md`：

- **独立隔离与最大化复用**：零新增第三方依赖；落盘边界严格限定于 `KnowledgeBase/artifacts/.radar/`（`radar.db` SQLite + `watchlist.yaml` + `weeks/YYYY-Www/` 不可变快照与图表）；复用 `ArxivThrottle`、`hf_daily_source`（扩展 `organization` / `github_repo` / `github_stars`）、`jev_reranker.call_jev_system_one`、`build_llm_client`、`render_markdown_html` 与 `wechat_publisher.publish_html_file_to_wechat`。
- **四级实验室/PI 追踪与三段式去重周报**：
  - 工业界一线 AI Lab 按多源机构/HF 组织/域名匹配；学术界按 NLP / Agent / 知识图谱 ~30 个核心组末位 PI（`authors[-3:]`）追踪，高重名拼音自动结合学科分类与 OpenAlex / `arxiv.org/html/{id}` 二段消歧。
  - 宏观确定性统计（总量、环比、赛道分布、突现词）+ `networkx` Louvain 话题聚类 + Jev 并发裁判过滤水文 + 精选 Top 论文 arXiv HTML 正文验真 + `matplotlib` 深海军蓝图表 + `lint_weekly_report()` 零幻觉校验 + 一键渲染推送公众号草稿箱。
- **CLI 命令组**：`paper-wiki radar watchlist|harvest|analyze|run|list|publish`。

---

## 十、待决策事项（留 Review 时讨论）


| 问题           | 选项 A                              | 选项 B                    | 建议                        |
| ------------ | --------------------------------- | ----------------------- | ------------------------- |
| LaTeX 截取策略   | 章节感知（取 Intro+Method+Related Work） |                         | 选 A，信息密度更高                |
| RAG 检索粒度     | H2 章节级（~300 tokens）               | 整篇 summary（~800 tokens） | 先做 H2 章节级，实测再调            |
| 概念页触发阈值      | ≥2 篇论文涉及时自动创建                     | 手动触发                    | 先手动触发，避免低质量自动创建           |
| Embedding 方案 | OpenAI `text-embedding-3-small`   | 本地 `bge-m3`             | 先用 OpenAI，有隐私需求再换本地       |


---
