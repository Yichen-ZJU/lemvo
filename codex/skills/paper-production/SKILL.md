---
name: paper-production
description: End-to-end paper production pipeline fusing the best writing skills — idea gate (idea-evaluator), skeleton (tech/benchmark-paper-template), Introduction logic chain (intro-drafter), evidence arc (paper-narrative), figure design (figure-style/figure-composer/academic-plotting), drafting with citations (paper-writing + ml-paper-writing venue templates), dual review (reviewer agent + pre-submission-reviewer). Use when the user wants to write a paper from research results, structure a manuscript for a specific venue, or run a full idea-to-submission pipeline.
argument-hint: <topic-or-results-dir> [--venue <venue>] [--type technique|benchmark|new-problem]
---

# Paper Production（论文生产总装线）

融合各来源最强写作 skills 的端到端论文管线。每个阶段一个最强工具，阶段间有质量门——不过门不进入下一阶段。

产物落盘遵循全局约定：`papers/<slug>.md`（或 LaTeX 项目目录）、计划入 `outputs/.plans/`、关键阶段留 provenance。

## 管线

### Stage 0 — 选题闸门（适用性对齐后建议）

调 `idea-evaluator`：五维（Higher/Faster/Stronger/Cheaper/Broader）+ 想法生命周期 + 能力匹配 + 致命缺陷审计，输出 reviewer 式判决。**适用性对齐**：idea-evaluator 不适用于"已实现、正在写论文"的任务（其 When-NOT 条款）——已有结果从 Stage 1 开始，本阶段自动跳过，不做二次拒绝闸门；仅有初步构想、未动工时本 stage 强烈建议。

**质量门**：判决为"不值得做"或存在致命缺陷 → 停下来把判决交给用户，不硬写。判决按 idea-evaluator 的 verdict scope 解读——Reject 只覆盖当前表述（formulation），不等于整个课题/方向不可写；探索阶段的未确认信号不进入论文主张，论文只陈述 confirmation 阶段锁定的证据范围。

### Stage 1 — 逻辑骨架

- 技术/新方法论文 → `tech-paper-template`（思考模板表：背景→局限→关键思想→挑战→方法模块→贡献，Technique vs New Problem/Setting 定位，四点自洽检查）
- Benchmark/评测论文 → `benchmark-paper-template`（五支柱：Research Gap / Construction Pipeline / Evaluation Framework / Empirical Findings / Companion Method）
- **当届会议与官方模板（`paper-pipeline.py`）**：进入写作前，用 `python3 "$T/paper-pipeline.py" venues --domain ml --refresh` 核查当届官方截止日期、页数、匿名与 AI 披露要求（自动过滤已截止会议，未公布日期保持 `unknown`，绝不沿用上届日期；支持 `--lock <VENUE> --year <Y>` 锁定目标会议），并用 `python3 "$T/paper-pipeline.py" fetch-template --venue <V> --year <Y> --url <official_zip>` 隔离解包官方 TeX 样式。
- **Lemvo Peers · 同行参照（可选）**：若本机已配置同行目录（`LEMVO_PEER_CATALOG_DIR`），用公开英文词运行 `python3 "$T/lemvo-peers.py" compare-local "<english topic>" --venue <V> --year <Y> --enrich 2`（或 `search`）。T 指向已安装的 `research-orchestrator/templates`，Y 取目标投稿年的前一年。用 `lemvo-peers.py status` 核查目录、全文与 `p-accept` 后端状态；仅标题/摘要检索时明确标为初筛，不标为盲审、不输出录用概率。缺少目录时继续常规检索。

**质量门**：四点自洽检查通过（挑战↔方法模块↔贡献一一对应）。

### Stage 1.5 — 叙事主线（逻辑骨架之后、Introduction 之前）

调 `paper-narrative`：按贡献的真实形态从六种科学叙事范式中选择（或确认）全文主线，把轻量叙事计划写入 `outputs/.plans/<slug>.md`（核心问题/缺口/发现/贡献意义/主线选择/主张—证据对应/章节推进与结尾落点）。范式细节见 paper-narrative 的 `references/story-patterns.md`。

- **已有 Introduction 的任务**：跳过起草，改为检查现有 Intro 与主线的对齐并修订，不重启流程。
- 此后 Stage 2–6 共用这一份主线；后续核心发现变化时，先更新叙事计划再修订对应章节。

**质量门**：主线能一句话说清"本文让读者新知道了什么"；每个关键主张都有对应证据（可以是待检验的，但必须标明）。

### Stage 2 — Introduction

调 `intro-drafter`（其 Step 0 先对接 Stage 1.5 的叙事计划；注意 intro-drafter 不适用于 benchmark 论文——benchmark 类型改用 `benchmark-paper-template` 自带的六段 Introduction 逻辑链，同样服从 Stage 1.5 主线）：从结构化 Flowchart 产六段大纲（背景+running example → 现有局限 → 问题本质与目标 → 关键挑战 → 方案总览 → 贡献列表），贡献与挑战对齐。

**质量门**：六段逻辑链能一口气讲通；每段都能在骨架里找到对应。

### Stage 3 — 证据弧与图规划（主线已定）

在 Stage 1.5 的叙事计划之上，调 `paper-narrative` 细化：中心 claim、证据链、图的顺序（每张图支撑哪个决策），标出"图 claim 超出数据证据"的危险点。与 Stage 1.5 共用同一份计划，不另起故事。
图的设计与绘制走 `figure-style` / `figure-composer` / `academic-plotting`。

**质量门**：每张图有明确的"它证明什么"；没有无数据支撑的图。

### Stage 4 — 初稿

走 `paper-writing` 工作流（交接时声明任务类型 paper——writer/verifier 契约区分简报与论文，论文的证据台账/删改记录独立落盘不进正文）：`writer` agent 按 Stage 1.5 的叙事计划从研究文件起草（不编造结果，缺证据留 TODO）→ `verifier` agent 逐条加引用、核验 URL、删无源声明。
排版模板：优先使用 `paper-pipeline.py fetch-template` 获取的当届官方 TeX 模板（或 `ml-paper-writing` / `systems-paper-writing`）；用 `python3 "$T/paper-pipeline.py" build-tables` 从 `logs/experiments.jsonl` 确定性生成 Markdown/LaTeX 数据表，用 `audit-manuscript` 零 Token 核查引用、运行 ID 有效性、匿名泄漏与 AI 披露，用 `compile <draft.tex>` 以 `-no-shell-escape` 安全本地编译（无 TeX 工具链时照常写正文，永不自动投稿）。
**文笔**：段落和句子层面遵循 `research-paper-writing`（彭思达方法论：一段一信息、首句点题、句间流转），各节 prose 指导读它的 `references/{abstract,introduction,related-work,method,experiments,conclusion}.md`。若 `outputs/style-profile-<author>.md` 存在（由 `style-calibration` 建立），writer 起草时把它作为软约束贴合作者声纹。

**质量门**：verifier 的 result-provenance 审计无残留无源数字/图/表；每节写完做 reverse outlining 检验（topic sentence → thesis 映射干净）。

### Stage 5 — 双审查（两个都要过）+ 可选外部同行定标

1. **证据严谨** → `reviewer` agent：FATAL/MAJOR/MINOR，unsupported claims、zombie sections、单源关键声明。FATAL 必须修，修完再审一轮。
2. **写作品味** → `pre-submission-reviewer`（叙事力度遵循 `anti-defensive-writing`：贡献先行、必要 trade-off 准确交代、不选择性隐藏证据）：宏观逻辑/写作细节/语法/LaTeX/图质量 + AI 腔词汇 + 破折号滥用。段落流畅度存疑时，用 `research-paper-writing` 的 Paragraph Clarity Check（外部读者视角 + reverse outlining）复核。
3. **可选 Stage 5.3 — Lemvo Peers 同行比较（仅成稿后按需启用）**：完整 PDF 编译完成、通过 5.1/5.2 且用户需要目标顶会投稿站位与短板诊断，并已授权将稿件送入独立外部评审环境（需在 PATH 中提供 `p-accept`，Python ≥3.10，且由用户在环境中显式设置 `LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1`）时，可运行 `python3 "$T/lemvo-peers.py" evaluate --candidate paper.pdf --venue <V> --year <Y> --lang zh --out outputs/lemvo-peers-report.pdf`。随后用 `python3 "$T/paper-pipeline.py" ingest-review <report.json|md> --manuscript <draft>` 解析 `reference_pool`/`protocol_audit`/`ranking`/`dossier`/`pairwise`，先校验对照池相关性与盲审对称性，再把具体可行动质疑去重并回流到现有科研循环的四类桶（`factual_reply` / `method_change` / `experiment_gap` / `writing_fix`）；**严禁把 $P(\text{Accept})$ 数值设为自动淘汰、换向或拒稿门槛**，也不在证据或核心论证未变化时反复复评。若因闭源会议公开参考 PDF 不足 10 篇返回退出码 `2`，或未安装/未授权外发，向用户展示缺失清单并退回本地评审，不做自动重试或静默降级协议。

评审意见按来源和版本保存在 `.lemvo-review-history.json`。工作单分批展示未读问题，展示过的意见仍可查阅。答复时可在已有的 `work-result.json` 里填 `"review_responses": [{"fingerprint": "...", "note": "修改或保留原文的依据"}]`，也可用 `python3 "$T/paper-pipeline.py" respond-review <fingerprint> --note "..."`。追加 `--reopen` 可重开。已展示、已回复、有实测依据分别记录。计划或普通回复仍保留在待办。补实验后用 evidence_id 指向账本中唯一、有效的 observation_key 或运行 ID（命令行用 --evidence-id），这只证明测量存在，仍需判断是否回答了质疑。文字或事实修正可用 disposition=addressed，明确不采纳时用 declined 并说明理由（命令行用 --disposition）。严重度升级或证据撤回会重新打开问题。评审期间更新的意见保留到下一次交接。

数据表中的观测标识将数值、评测条件和原始记录关联起来。相同运行 ID 下的多组结果可分别引用。有效负结果（含 DISCARD）可用于对照，失败、撤回、来源不明和数值不匹配分别标注。更新账本后可重新生成表格。

**质量门**：内部双审无 FATAL、无 CRITICAL；MAJOR 已修或显式记录为 known limitation（Stage 5.3 仅为作者定标参考，不作为硬门禁）。

### Stage 5.5 — AI 披露（必做）

调 `ai-use-disclosure`：按目标 venue 政策生成 AI 使用声明（并记录政策检查日期）。披露范围 = 实际使用范围。缺这一步不交付。

### Stage 6 —（可选）演讲

`presenting-conference-talks`：Beamer  slides + 讲稿。

## 用法

- **全流程**："把 experiments/ 里的结果写成 NeurIPS 论文" → 从 Stage 1 开始（Stage 0 可选）
- **中途进入**：用户已有骨架/初稿 → 从对应阶段切入，之前的阶段视为已过门但需快速 sanity check；已有初稿必过 Stage 1.5 的对齐检查
- **单独阶段**：用户只要 intro / 只要审稿 → 直接调对应 skill，不必走全线

## 纪律

- 每个 Stage 完成时在 `outputs/.plans/<slug>-paper.md` 里记录：阶段、所用 skill、质量门结果、遗留问题。
- 诚实标注：blocked/unverified/inferred 不许粉饰（全局 provenance 约定）。
- AI 腔和模板腔是交付缺陷，不是风格问题 —— Stage 5.2 不过不许交付。
