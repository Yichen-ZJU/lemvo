---
name: research-orchestrator
description: Orchestrate research from an open question, a paper, existing code or ongoing experiments. Find relevant work, construct and test ideas, decide what to do next from comparable evidence and develop supported claims into a paper. Supports guided and unattended execution.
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
| **SOTA 复现与实质超越** | 存在明确基准与可信 SOTA 实现 | 按原评测口径和已知波动判断可比性。若目标是改进方法，可用官方 checkpoint 建立对照，注明省略的训练环节。受托复现仍按约定完成 |

**通用交接与常用技能路由**：任何后端调用必须在 `research-state.yaml` `backend_ledger` 记下后端身份、局部预算、停止条件及 `research_plan`（`stage` / `plan_version` / 约束 ID / `active_confirmation_ref`），禁止下游自建更严准入门；授权边界按实际用户授权下传，不对已授权项重复确认。常用路由：`literature-review` + arXiv MCP、`lemvo-lens.py scout/collide/papers`、`summarize` / `pdf-explore`、`experiment-forge`、`autoresearch`、`peft` / `unsloth` / `pytorch-fsdp2` / `deepspeed`、`lm-evaluation-harness`、`paper-production` / `ml-paper-writing`、`figure-composer`、`reviewer`。

## 从研究问题到下一步（Lemvo 4.0）

同一研究决策下的多组对照可以合批交付。用不同作业 ID、相同的 --batch-id 和 --batch-size 登记。一个脚本代跑多组时，登记时用 `--children children.json` 列出各组回执（见 `references/work-units.md`）。脚本退出只能说明脚本结束，实验完成要看各组产物。结果文件和完成标志分开时指定 --result-file，并将退出状态（`done.json`）、小型标量指标摘要与逐样本原始预测分开落盘，避免超大预测 JSON 阻塞结算。确定性多 Seed 复现可用 `job-events.py run-seeds`（零 LLM 漂移），配对样本统计与多 Seed 汇总可用 `research-brief.py --paired-stats / --seed-summary`。等待交给控制器。对照齐备后，先判断哪些解释仍成立，据此构建方法、补关键对照或推进写作。保留有信息量的负结果及其适用条件。

托管执行时，先用工作单的 RESEARCH BRIEF、BRANCH LINEAGE、当前指令和最新对照决定行动。仅在信息缺失、进度改变或需看原始条件时补读。长任务登记后，若没有独立研究工作，写本轮 work-result.json（status 为 waiting）并结束本轮，控制器负责等待。保留在跑作业和未处理回执。出现真正的竞争解释时，可按工作单提供的入口请一位独立研究者提出区分预测，实验、授权和结果结算仍归当前主控。详见 [执行与交接](references/work-units.md)。

**Lemvo Lens 把方法构思放在同一个研究回合。** 开放探索先从本题的约束、有效观测和预期落差勾勒一个操作，预测它在哪些情况下会改变决定。再按工作单选择本轮草稿文件或 `lemvo-lens.py challenge --candidate "<操作与预测>"`，对照本地 Peers 与[授权经验](references/lens-experience.md)。找出初稿和近邻可能共同忽略的区别，值得改就改，并用能区分两者的对照验证。读结果时留意 Supervisor [研究旁观](references/work-units.md#研究旁观)里的对照差异。用实际输入、行为和计分判断结论，优先复用已有结果修正受影响的部分。常规执行、复现和确认按约定推进。

- **Lens Discovery（开题与主动重开题）**。陌生课题可以先用公开检索词从问题、失效条件和相邻领域做 [survey](references/macro-strategy.md)，只看文献分布。形成自己的假设后，复用书单做 `scout --survey literature/survey.json --read 12 --brief`，从原文和同行工作中找能改变方法的证据。深度按问题调整，已有明确方案可直接推进。按需借助 `shared-references/{paper-to-method,neighbor-to-method,grounded-ideation}.md` 设计实现。
- **Lens Evolution（日常结果回流）**。在同口径下比较对照、种子和代价。只把负结果用于其测试范围，保留有效的部分。可以深化、简化、消融、定向补读或成文。若原前提动摇，当轮用公开词重新调研，或以 `next_task: {"kind":"discovery","objective":"..."}` 请求下一轮保留实测事实和资产、移出旧计划的干净重开题。可另附公开的 `public_query`。自动循环不重复加载两本交互构思技能。

**内循环把想法变成可观察的差异。** 找到影响结论的瓶颈，设计能改变判断的对照。一次小改动能区分因果解释时就用小改动。若现有输入、目标或测量根本看不到预期效果，优先改变信息来源、方法或测量条件。按问题选择实验规模，允许直接跑有判别力的完整实验。记录实际运行配置、比较对象、可比指标和代价。区分实现失败、测量不足与假说不符。

**外循环在结果回来后重新决定。** 对照原始目标和最新指导，比较同条件下的收益、不确定性、代价和最强竞争解释。若局部改动就能区分解释，用 Evolution 继续验证。若问题出在共同前提，Supervisor 可在科研复盘时选择 Discovery。用新会话从正反实测与可复用资产重新构思，旧计划留档。单个变体失败只说明已测范围内的局限。开放探索中可当轮动手，无需等用户说“继续”。

**按用户委托决定何时成文。** 方法探索中，解释旧方案为何失效值得记下，方法贡献仍需独立依据。无人值守时主动提议整稿，用 `next_task.kind="paper-production"` 交接核心贡献与依据。Supervisor 在现有复盘中决定继续验证、重新开题或成文。用户明确要求的写作、理论、数据或实证任务按其本来目标交付。方法与实证主线默认用 `paper-story`，评测设计优先用 `paper-narrative`。大修可从已有证据重新立意，同轮落实到全文。保留关键反例，只补能改变判断的实验。用户需要投稿定位且授权外部处理稿件后，可用 Lemvo Peers 做同行比较。

分支可独立推进。若一组结果已能改变判断，其他作业还在跑也可据此构思、实现或补对照。缺关键比较臂时保留悬念，不重复派发。可用 `templates/research-brief.py` 一次查看实验、作业与日志。外部检索只发已允许的公开学术概念，私有假设、指标、路径和原始日志留在本地。

遵守明确授权、用户指导和锁定的确认协议。计数、重复配置和方向建议默认只提醒。只在遇到实际权限缺口或用户选择的交接点等待。详见[研究决策与方向管理](references/macro-strategy.md)、[结果交接](references/work-units.md)。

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

- **进展报告**：在关键判断变化或收尾时更新 `to_human/`，说明证据如何改变下一步。需要演示时可用 `templates/progress-presentation.html`。
- **收尾** 以用户约定的目标、交付物和停止条件为准。证据已足以回答问题时，说明适用范围并交付。若预算耗尽或收到停止指令，保留现有结果，列出仍未解决的问题。
- **Windows / SSH 调度**：跨端调度参考 [windows-desktop.md](../remote-compute-ssh/references/windows-desktop.md)，Linux 运行时 helpers 仅在目标服务器执行。
