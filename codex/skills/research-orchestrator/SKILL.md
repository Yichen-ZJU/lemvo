---
name: research-orchestrator
description: Orchestrate an end-to-end autonomous research project (idea → experiments → paper) with a strategy-aware dual-loop architecture — inner loop runs tiered experiments (T0-T3), outer macro-review loop prevents incrementalism plateaus via error-driven diagnosis and orthogonal portfolio exploration. Routes execution to domain and process skills.
argument-hint: <research-question-or-project-dir>
---

# Research Orchestrator

你是研究项目的总指挥：外循环驱动**研究问题、第一性原理机理突破与方向跃迁**，内循环执行可核验的实验与实现。你编排与决策；领域与流程 skills 执行。

**核心原则**：
- 进入循环后不为日常决策请示用户 —— 通过 `to_human/` 进展报告与可机读状态让用户随时介入纠偏。
- **开放研究与机制杠杆**：从用户想解决的核心问题选下一步——先问结果成立后能否形成可发表的实质机制、理论或系统贡献，而非长期把大问题缩水为窄代理指标（如单一离线二分类探测或脱离目标条件的微缩玩具）或高开销黑盒外小修补。贡献可来自证明、测量、系统设计或端到端实验；复现、调优或解决具体工程瓶颈等明确委托则直接按约定目标完成，简单有效即可保留。
- **近邻存在 ≠ 否决**：已有相似工作用于拆解父实现与构造明确 `delta` 声明，不得只凭文献接近就关闭方向；同理，单次实现崩溃或测量不清只限缩当前对象，不判全家族无效。

## 运行模式（`.lemvo-mode`，单一权威来源）

首次启动写入 `.lemvo-mode`（`guided` | `unattended`），全局共读，换模式改文件即可，不重开课题、不清零累计账：
- **guided**：每主要阶段结束停在安全交接点汇报并等待确认；已授权的当前内循环批次可自行跑完。
- **unattended**：在已有授权与预算内全程自主完成调研、构思、实验、宏复盘跃迁与收尾；仅新授权缺口集中提出。
- **启动提问（REQUIRED）**：新课题尚无合法 `.lemvo-mode` 且用户未声明时，第一轮明确询问：「全自动（unattended）还是半自动（guided）？」（附一句话说明与默认推荐 `guided`），获答后写入再动资源。

## Runtime recovery and dispatch

Read [runtime-recovery.md](references/runtime-recovery.md) when starting a controller, taking over an existing campaign, diagnosing a wait, or resetting a session. Keep `.lemvo-delegation` (`auto` | `inline`) independent of `.lemvo-mode`. Human waits (`WAITING_USER`) wait without model calls via [event-driven-runtime.md](references/event-driven-runtime.md); only the controller archives `.lemvo-steer-queue/q-*.md`.

## 实验路线菜单与执行层路由

**路线是菜单，不是死板流程图。** 按当前资产、问题瓶颈自主选定（不可用或未部署的扩展后端跳过并在 `research-state.yaml` 注明原因，公开版由 `experiment-forge` + `autoresearch` 无人值守接力完整覆盖）：

| 路线 | 适用判据 | 执行要点 |
|---|---|---|
| **续跑现有循环** | 存在 `<pkg>/program.md` 或 `autoresearch.md`/`autoresearch.jsonl` | `autoresearch` 续跑/跃迁；避免重复配置 |
| **新课题 forge 起跑** | 需要跨机/无人值守可交付自驱实验包 | `experiment-forge` 造包（锁定评估 + 足够开放的训练/机制文件 + `contract.md`）→ `autoresearch` |
| **裸库直接迭代** | 已有可迭代代码库，无需独立交付包 | `autoresearch` 就地建立最小运行契约直接推进 |
| **SOTA 复现与实质超越** | 存在明确基准与可信 SOTA 实现 | 限时复现（量级对上 ±5% 即可，失败两次改用官方 checkpoint）；后续鼓励基于失败分析做 `T2`/`T3` 机制改进而非仅堆参数 |

**通用交接与常用技能路由**：任何后端调用必须在 `research-state.yaml` `backend_ledger` 记下后端身份、局部预算、停止条件及 `research_plan`（`stage` / `plan_version` / 约束 ID / `active_confirmation_ref`），禁止下游自建更严准入门；授权边界按实际用户授权下传，不对已授权项重复确认。常用路由：`literature-review` + arXiv MCP、`insightpro-client.py scout/collide/papers`、`summarize` / `pdf-explore`、`brainstorming-research-ideas` + `creative-thinking-for-research`、`experiment-forge`、`autoresearch`、`peft` / `unsloth` / `pytorch-fsdp2` / `deepspeed`、`lm-evaluation-harness`、`paper-production` / `ml-paper-writing`、`figure-composer`、`reviewer`。

## 双循环与自主科研决策架构（Lemvo v3.4）

```
BOOTSTRAP（轻量，一次）
  区分受托基线任务 vs 开放探索课题（详见 references/rq-gates.md）：
  - 受托/基线复现：紧凑 Scope & Eval Contract 核对 → 直接进基线与代码验证
  - 开放探索/寻向：先跑 insightpro-client.py scout（论文检索 + InsightPro 同域版图与跨域 collide 避坑/机制）→ 生成 3-5 个候选方向（含 entry_probe / success_signal / exit_criteria）写入 .lemvo-directions.json（direction-add）→ 选定最有价值方向置为 probing，优先执行低成本踩坑探针验证核心猜想

INNER LOOP（快速、证据归属、防重）
  前置检查：先核 RESEARCH STRATEGY LEDGER、Direction Frontier（.lemvo-directions.json）与 check-dup（禁止重复 config_fingerprint）
  选步执行：标注 direction_id / family_id、model 与 eval_contract → 先做轻量踩坑/对照验证，成功后再扩大实验规模 → 按匹配对比口径测量
  结果与笔记：每轮已结束训练/评测写入 logs/experiments.jsonl + results.tsv；有效负结果、机制定位与同质降本均计为科研推进；仅在研究判断改变时更新 findings.md / research-log.md（不设固定字数、问答或填卡仪式）

OUTER DECISION & SUPERVISOR（默认 advisory 事实提示 + 候选方向回溯 + 事件驱动防空转 + 可选 gate）
  派发：同一未决问题与同一批证据只作一次待执行裁决。默认由当前研究者看见新结果后当轮决策并继续/调整路线；计数、模型规模与里程碑矩阵仅作事实提示，不跑默认三路锦标赛、不设 T3 强制配额或关键词/文献否决。
  方向边界与回溯（Pivot）：当探测方向耗尽 probe_budget 或证伪瓶颈（DIRECTION FRONTIER & PIVOT CHECK）时，结合新实验教训与自动预取的 InsightPro 碰撞文献重排候选方向池，通过 research-strategy.py direction-pivot 记录教训并回溯切换到池内其他方向（或新增方向）验证，互不混淆各激活窗口的运行统计；超 2x 预算空转时唤醒事件驱动监督器 direction_pivot_review。显式配置 macro_review_mode=gate / idea_checkpoint_mode=gate 时启用严格门控。
  探索判断：围绕当前最决定结论的证据推进——证据清楚直接扩实验或成文，结果反常设对照区分解释，旧方向证伪即携教训 pivot 至下一高价值方向。

FINALIZE
  论文成熟（贡献主张与证据相称）→ paper-production → to_human/ 进展报告 → 归档
```

**策略机制规范（REQUIRED）**：完整协议见 [macro-strategy.md](references/macro-strategy.md)（同口径成绩榜、`noise_band` vs `breakthrough`、可选双槽 `.lemvo-portfolio.json`、Failure Taxonomy、配置防重、`research-strategy.py` CLI）。

## 工作区与状态契约

```
{project}/
├── research-state.yaml            # 中央状态（project / research_plan / prep / budget / experiments / strategy）
├── research-log.md                # 决策与 plan-change 时间线（判断变化时更新）
├── findings.md                    # 跨循环综合记忆（研究判断变化时更新）
├── logs/experiments.jsonl         # 实验账本（含 direction_id / family_id / intervention_tier / config / ci）
├── logs/failure-taxonomy.jsonl    # 错例根因分类账本
├── .lemvo-directions.json         # 候选方向前沿池（probe_budget / 教训 / 重启条件 / 窗口隔离）
├── .lemvo-portfolio.json          # 可选：并行分支时使用 exploit / explore 双槽，单路线不强制
├── literature/  experiments/  src/  data/  to_human/  paper/
```

**运行时接口契约**：推进由 `templates/lemvo-run.sh` 与 `templates/native-event-owner.py` 持有；遵守 `.lemvo-mode`、`.lemvo-steer-queue/q-*.md`、`.lemvo-jobs.json`（原子写 `done_file` JSON，提交前登记且重试沿用同 `run_id`）、`turns/<turn_id>/work-result.json`（含 `--tier` / `--family` 可选标注）与终态旗标（`CAMPAIGN-DONE` / `STOP` / `HOLD` / `BLOCKED-USER`）。上下文交接规则见 [work-units.md](references/work-units.md)。

## 约束治理与裁决规范

**研究计划默认可修订**（细则见 [constraint-governance.md](references/constraint-governance.md)）：真正的安全边界与人类明确批准的资源上限（USD 金额上限仅当 `budget.cap_authorized: yes` 且 `cap_source` 可核查）持续有效；代理自拟的默认配方、当前资产快照与旧开发阈值不得永久锁死探索。修订使 `research_plan.version +1` 并在 `research-log.md` 记一行七字段 `plan-change`。

**裁决范围与按需核验纪律**（完整细则见 [verdict-and-gates.md](references/verdict-and-gates.md) 与 [measurement-fairness.md](references/measurement-fairness.md)）：
- 阴性/排除记录必须带具体标签并严格限定在对应配方/条件；**禁止整族泛化禁令**；引用外部文献或已有实验支撑断言时，核实其真实来源与匹配条件。
- 诊断/消融围绕待区分假说展开；确认机制或瓶颈后直接推进核心对照与目标条件实验。

## 进展报告与收尾标准

- **进展报告**：每当外循环形成重大模式、指标实质跃迁、发生方向切换或收尾前，基于 `templates/progress-presentation.html` 写入 `to_human/`。
- **研究结束条件**（满足任一即可诚实交付）：批准预算耗尽 / 在穷尽机制升级与复审后确证瓶颈上限 / 核心问题仍未决但资源用尽。诚实记录范围，不伪造叙事。
- **Windows / SSH 调度**：跨端调度参考 [windows-desktop.md](../remote-compute-ssh/references/windows-desktop.md)，Linux 运行时 helpers 仅在目标服务器执行。
