# Macro Strategy & Anti-Incrementalism Protocol (Lemvo v2.2)

当实验陷入局部微调平台期时，继续依靠“最小改动 + 单步接力”会在同一方法家族里反复消耗预算。本协议把**干预层级、可比指标锚点、噪声带隔离、正交探索保护、结构化家族闭环与错例第一性原理诊断**接入主控工作单元（`templates/research-strategy.py` 与 `templates/work-unit.py`）。

## 1. 干预层级（Intervention Tiers: `T0`–`T3`）

每次实验与方案建议必须在台账（`logs/experiments.jsonl` 或 `results.tsv`）显式标注层级：

| 层级 | 定义 | 示例 | 对 `incremental_streak` 的影响 |
|---|---|---|---|
| **T0** | 复现、seed 复测、纯算力/步数加倍（`2x`/`3x`）、工程修 bug / baseline | `seedvar`, `budget2x`, `backbone512` | 计入非突破增量计数（除非首轮 baseline 或有效突破） |
| **T1** | 超参、loss 系数、权重重排、课程顺序、checkpoint soup / 投票、小 trick | `lambda=0.1`, `order-last`, `soup3`, `margin` | 若未突破 `noise_band` / 有利显著性，`incremental_streak + 1` |
| **T2** | 新机制、新目标函数结构、改变有效输入或反馈的数据构造、新的搜索或校验算法 | `new_mechanism`, `verifier`, `counterfactual_gen`, `incubate` | 按同口径锚点和家族孵化状态记账（见第 2、5 节） |
| **T3** | 架构级重构、表征/介入空间切换、多阶段问题重建模 | `arch`, `representation`, `steer_vec`, `leap` | 按同口径锚点和家族孵化状态记账（见第 2、5 节） |

## 2. 噪声带 vs 突破判定（方向敏感 + 保留 `r29 A7`）

- **保留小正信号记录（r29 A7）**：处于随机种子噪声带（`noise_band`）内的同向微小正波动，或未校准 `noise_band` 时的微弱正偏移，仍可按科学诚实性记为开发正信号/keep；**禁止抹除微弱证据**。
- **突破严格门槛（同指标可比作用域内）**：所有锚点按 `(eval_contract, split, metric_name, direction)` 作用域独立比较（辅助/延迟指标不覆盖主指标最佳值与优化方向）；判定 `breakthrough` 必须同时满足：
  1. **有利方向（`direction`）**：指标必须严格优于当前同作用域锚点 `best_so_far`（`maximize` 时 `delta > 0`，`minimize` 时 `delta < 0`），且主终点不得伴随 `rejected`/`null`/`discard`/`duplicate` 等负向结论（次要终点 `secondary endpoint NULL` 不否决主终点正信号）；**退步结果或已撤回记录（`retracted: true`）绝不判为突破**。
  2. **校准幅度或统计显著**：存在匹配基准或当前锚点的同向排除 `0` 配对置信区间（`maximize` 时 `ci_low > 0`，`minimize` 时 `ci_high < 0`）、明确同向 `significant=true`，或严格超过已校准的 `noise_band > 0`；当 `noise_band` 未校准且无置信区间/显著性依据时，不将任意微涨误判为突破。
- 目的：**既不错把退步或次要指标当作突破，也不靠随机噪声或未收尾 `T2` 家族无限续命**；当 `T2`/`T3` 家族超出 `incubation_budget` 仍无突破时，后续失败试次同样推进 `incremental_streak` 与 `SATURATED` 判定。

## 3. 平台期宏观评审策略（默认 `advisory` + 可选 `gate` + 完整冷却周期）

`work-unit.py prepare` 在每次派发前调用 `research-strategy.py analyze`：

- **冷却周期重算**：只统计**自上次已结算评审（`last_macro_review_exp_count`）之后新增**的低层级无突破实验数（`streak_since_last_review`）；完成评审后，不会因仅多完成 1 条确认实验就立刻再次触发，而需重新累计满 `macro_review_threshold`（默认 `5`）。
- **默认 `advisory` 模式（不劫持既定派工）**：当 `streak_since_last_review >= macro_review_threshold` 且非用户消息 / 等待 / 阻塞作业时，保持原定的复现、随机种子复测或有依据的研究步骤正常推进（不覆盖 `kind` 或 `objective`），同时向工作单元注入 `PLATEAU ADVISORY` 与 `RESEARCH STRATEGY LEDGER`，并将探索 `T2`/`T3` 与错例诊断列为清晰选项；该轮 `rc=0` 结算后通过 `mark_macro_review` 进入下一冷却周期。
- **显式 `gate` 模式与可选自动升级**：在 v3.3+ 默认模式下，`advisory` 只注入 `PLATEAU ADVISORY` 与 `RESEARCH STRATEGY LEDGER` 并保留既定复现/对照路线（默认**不会**在累计 `incremental_streak` 后自动升级为强门，防止中途强制切轮）；仅当项目显式配置 `"macro_review_mode": "gate"`（或 `LEMVO_MACRO_REVIEW_MODE=gate`），或显式开启环境变量 `LEMVO_MACRO_REVIEW_AUTO_ESCALATE=1` 且满足累计条件（存在 `SATURATED` 非 `T0` 家族且 `incremental_streak >= max(8, 2 * thr)`，或存在非 `T0` 实验且 `incremental_streak >= max(12, 3 * thr)`）时，才升级为强制 `gate`。可用 `macro_review_threshold: 0` 关闭平台期提醒。
- **层级反通胀审计（Tier Audit）**：`BASELINE_CONTROL`、`CONTROL`、`EXPLORATORY_TRAIN_FOLD_MEMBER`、`FIXED_FOLD_COMPLETED` 及 `fold[1-9]` 复测即使自报 `T2/T3` 也会审计降级为 `T0`；冻结特征线性探针/缓存 readout（`frozen_probe`、`cached-spatial-readout`、`linear_probe`、`program-readout-cv`）自报 `T2/T3` 时审计降级为 `T1`；同一 `T2` 家族在超出 `incubation_budget + family_saturation_runs` 且 `0` 突破后的后续非突破变体自动审计为 `T1` 饱和滞留。

## 4. 错例驱动的第一性原理诊断（Error-Driven Design）

平台期复审可从一个会改变选题或方法的观察开始。证据的形式取决于问题。

1. 分析目标条件下的典型失败、一个有区分力的反例，或在什么负载下观察到瓶颈。
2. 归纳失败根因分布（如信息缺失、表征坍缩、训练-推理目标错配、监督冲突、边界脆弱性等），落盘记录：
   ```bash
   python3 <templates>/research-strategy.py record-failure-taxonomy \
     --root . --turn-id <turn_id> \
     --summary "主失败模式集中在..." \
     --modes-json '[{"mode":"representation_bleed","count":18,"fraction":0.45}]'
   ```
3. 借鉴文献时选择能帮助解释现象或改变设计的来源，从原文还原实际操作、所需条件及其在当前问题中的作用。按需更新已有 `literature/` 与 `transfer_map`（见 `shared-references/grounded-ideation.md` 与 `shared-references/neighbor-to-method.md`）。可用 `alphaxiv`/`arxiv` MCP 或现有脚本：
   ```bash
   python3 <templates>/paper-search.py search "<bottleneck keywords>" --limit 5
   python3 <templates>/paper-search.py read <arxiv_id> --mode full --section "Method|Loss|Algorithm" --query "<keywords>" --save literature/<slug>.md
   python3 <templates>/paper-search.py similar <arxiv_id> --limit 5
   ```
   **硬红线**：文献仅用于借鉴思想与机制构造，**不做突破后查新，不得因局部相似或重叠而否定有效路线**。
4. 用能区分解释的比较、推导或实现推进关键问题。低频但代价高的失败也值得研究。可暂存当前版本，家族级结论仍限于证据覆盖的条件。

## 5. 双槽组合探索、成长期保护与家族级关闭边界

- **单次配置否决与自然语言猜测绝不关闭整个家族**：某次实验失败或 `rejected`（例如 `"this variant rejected; family remains open"`）、或条件式阻塞文本（例如 `"Before declaring the family closed, repair the parser"`）**不会**关闭家族或撤除剩余孵化保护；只有**显式结构化决定**（`portfolio-set --status closed`、`log-experiment --family-status closed`、`close_family: true`、`family_decision: closed` 或终态 `[CLOSE_FAMILY]` 标记）才将家族标为 `CLOSED`，且可通过 `--status active` / `reopen_family: true` 显式重开。
- 维护正交双槽 `.lemvo-portfolio.json`：
  - **`exploit` 槽**：守住当前已验证最稳妥的主线基线（不盲目丢失已验证成果）；
  - **`explore` 槽**：开启**机制正交**的 `T2`/`T3` 新家族；
  ```bash
  python3 <templates>/research-strategy.py portfolio-set \
    --root . --slot explore --family latent_intervention --tier T3 \
    --incubation-budget 3 --hypothesis "以表征解耦替代输出端表面正则"
  ```
- **成长期保护（Incubation Protection）**：新开启的 `T2`/`T3` 家族前 `incubation_budget`（默认 `3`）轮标记为 `INCUBATING`。保护期内允许粗糙初版指标低于精调老 champion——评估重点在于**工程打通 + 诊断信号斜率 + 失败根因是否缓解**，不因单次变体失败而提前扼杀整个方向。

## 6. 提交前配置去重检查

在提交耗时的 GPU/训练实验前，务必运行标准化配置指纹检查，杜绝同配置重跑：

```bash
python3 <templates>/research-strategy.py check-dup \
  --root . --family <family_id> --config-json '{"recipe":"...","seed":20261117}'
# 返回 0 = 新配置；返回 2 = 与已有实验重复（打印 matched_exp_id）

python3 <templates>/research-strategy.py log-experiment \
  --root . --exp-id <exp_id> --family <family_id> --tier T2 \
  --config-json '{"recipe":"..."}' --metric 0.65 --outcome KEEP --significant true
```

## 7. 反玩具沙盒滞留与真实基准毕业门（Anti-Toy-Sandbox & Real-Scale Graduation Gate）

先判断当前设置能否支持打算主张的结论。受控环境可直接研究一个机制。若主张涉及真实部署、跨域迁移或端到端行为，就在保留这些条件的设置中取得证据。比较时保持同一估计对象和口径。转向新的问题可另建比较并保留原记录。

运行时 `classify_fidelity()` 根据可见元数据（含 `scenes`、`pairs`、`reviewed_targets`、`n_pairs`、`max_steps`/`updates <= 20` 及 `pilot12`/`16-step` 等标记）区分 `toy_or_micro` 与 `real_or_standard`。`effective_toy_streak` 滑动窗口追踪连续微缩运行（穿插单次 `T0` 保留性评测或诊断不再洗白微缩滞留；仅当完成非微缩且非诊断的 `T2`/`T3` 实验或连续两次真实常规非 `T0` 实验时清零）。达到 `max_consecutive_toy_runs`（默认 `6`）时，`work-unit.py` 派发 `SANDBOX_GRADUATION_GATE`，未毕业又新增 `>= 2` 次微缩运行则再次强制介入；以合成条件本身为目标的课题可设 `allow_synthetic_campaign: true`。

## 8. 模型规模升级门、反诊断空转门与未记账作业兜底（v3.0.7）

- **结构化台账必填**：每次 GPU/训练实验完成后，必须在同轮写入 `logs/experiments.jsonl`（含 `exp_id`、`family_id`、`intervention_tier`、`model`、`eval_contract`、`split` 与实测数值指标）。若 `completed_experiments == 0` 而 `.lemvo-jobs-history.jsonl` 已有 `>= 3` 条已成功作业，运行时自动从作业历史与轻量结果 JSON 回填规模、保真度与诊断遥测并注入 `UNLOGGED JOB TELEMETRY WARNING`，防止“不写台账即绕过策略门”。
- **模型规模升级门（`MODEL_SCALE_GRADUATION_GATE`）**：`analyze()` 从配置/实验名与 `CHARTER.md` 显存预算解析参数量（忽略 git hex 哈希）。当 `CHARTER.md` 声明了显存可容纳的 `>= target_min_model_b`（默认 `2.0B`）模型，且连续 `< 2.0B` 代理实验达到 `max_small_model_runs`（默认 `5`）时，触发 `MODEL_SCALE_GRADUATION_GATE` 强制升级至目标规模模型（`allow_small_model_campaign: true` 可针对确属超小模型课题豁免）。
- **反无限诊断空转与指标轮换闭环（`DIAGNOSTIC_CHURN_GATE`）**：`move: diagnose`、`T0` 微缩探针以及含 `diag`/`factorial`/`audit`/`smoke`/`probe`/`retention`/`wording`/`sensitivity`/`margin_dist` 的已完成运行计入 `consecutive_diagnostic_runs`。达到 `max_consecutive_diagnostic_runs`（默认 `8`）时触发 `DIAGNOSTIC_CHURN_GATE`，要求将已有证据收敛为一项可证伪的 `T2`/`T3` 实质方法改动并锁定主基准；同时，微缩实验、诊断实验及轮换新指标作用域不再因 `cur_anchor is None` 或标为 `T2` 而清零 `incremental_streak`。

## 9. 边际价值评估、可执行替代方案与并行选择权（v3.0.9）

- **看清沉没成本与剩余成本**：`assess_proposal_marginal_value()` 与 PI 仲裁包明确区分“对**已训好**检查点/适配器做低成本匹配评估（如十几分钟完结既有 `seed43` 对照并决定去留）”与“新开多 seed 全量重训/跨基准扫描”。**不设刚性的“单 seed 未赢即硬封锁多 seed”一刀切规则**；当存在统计方差估计、效率优势、用户锁定协议或跨域主问题时允许扩展，但**禁止靠多 seed 抽奖挑偶然赢家并用同一 dev 验证有效**。
- **可执行替代方案与在途遥测并陈**：`audit_workspace_execution()` 汇总在途作业 ETA、未收割磁盘评测、零沉没成本的未启动队列项（`unstarted_queue_items`），以及当长基线在跑时已编写却零运行的候选脚本（`unvalidated_candidate_scripts`），供主控与 PI 并列权衡——**不因耗时长或慢实现告警自动杀作业**，GPU 小时默认仅作统计字段。
- **并行选择权（Optionality）**：项目章程区分“最多可使用的授权 GPU”与“必须同时塞满所有 seed/arm/benchmark”。允许保留空闲 GPU，也允许将空卡先用于一个正交候选或新方法首轮有界验证，同时保留有价值的在途基线。
- **PI 仲裁缓存与决策点一致性**：PI 缓存指纹纳入活跃作业、未消费终态/里程碑回执与未启动队列摘要；任何新回执到达或活跃作业/提案变化时，旧的 `WAIT_INFLIGHT` 裁决自动失效。

## 10. Lemvo v3.1 主动构思检查点、InsightPro 两跳碰撞与确定性门禁（v3.1.0）

- **本地经验压缩卡（`.lemvo-cards.jsonl`）与去锚定思考上下文**：每次进思考轮自动由 `research-strategy.py distill-cards` 将实测结论压缩为 `<4K` tokens 的 `EMPIRICAL_INSIGHT` 与 `ANOMALY_PROBLEM` 短卡；思考轮仅提供 `CHARTER.md` + `.lemvo-cards.jsonl` + `.lemvo-active-blueprint.json` + `literature/*.md`，隔离 94KB 历史流水账以打破护旧保守偏置。
- **四信号主动唤醒与 `advisory` 防洗白**：
  1. `idea_cadence_logical_runs`（默认每 4 个非 `T0` 非诊断逻辑实验、且未处于 `INCUBATING` 保护期时唤醒一轮零 GPU `idea_checkpoint`）；
  2. `tension_anomaly_armed`（主指标提升但护栏/Retention/Swap/Recall 显著下跌时立即触发 `G04` 反常重归因）；
  3. `t1_quota_gate_armed`（近 4 个非 `T0` 实验里 `>=3` 个为 `T1` 调参且 `0` 突破时锁死 `EXPLOIT_BOUNDED`，强制 `hard_pivot` 进 `T2/T3` 且须含 `>=1` 个 `T3` 候选）；
  4. `paper_matrix_armed`（已有 `verified_pass_runs` 而尚无 `paper/EVIDENCE_MATRIX.md` 时自动转向 `PAPER_MATRIX_CHECKPOINT` 补齐跨底座/多基准/SOTA 对照/消融矩阵）。
  同时普通 `advisory` 提醒结算时传 `advisory_only=True`，只推进 `last_macro_review_exp_count`，绝不洗白 `v3.1` 构思冷却计数。
- **InsightPro 两跳机制碰撞 + `idea-gate.py` 确定性校验**：通过免 Key `templates/insightpro-client.py`（写入 `.lemvo-evidence/ledger.jsonl` 与 SHA-256 快照）用实测 `ANOMALY_PROBLEM` 做 `collide` 跨域机制检索，再由 `paper-search.py read` 读全文方法段；`hard_pivot` 轮外层拉起双隔离 Explorer（`G02 跨域迁移` vs `G03/G05 必选 T3 推翻前提`）与反保守 PI Selector（40% 瓶颈杠杆 / 40% 结构新颖度 / 20% 最小剂量）；`settle()` 调 `idea-gate.py` 校验 `operator_diff` 反换皮 `T1`、瓶颈层-干预层对齐、`minimum_viable_dose` 剂量下限与 `delta_vs_neighbor`（无后置新颖度否决），失败不崩进程、退回下一轮 `IDEA_GATE_REJECTION` 强制补正。
- **Lemvo v3.1.1 闭环修正**：
  - **蓝图直派闭环**：`settle()` 对 `INCUBATE_T2_T3`/`PIVOT_ARCHITECTURE`/`CAUSAL_DIAGNOSE`/`ENTER_PAPER_MATRIX` 统一写入带 `status=pending_execution` 与 `derived_next_task` 的 `.lemvo-active-blueprint.json`；下一轮自动从蓝图派生可执行实验并随附蓝图上下文（无需模型手动复述 `next_task`），执行完自动标为 `executed`，用户指导或新结果可随时改派；同分支在跑公平对照仍严格等待，仅无重叠旁支在跑时不误卡空闲分支构思。
  - **预检索前移与证据分层**：`prepare()` 在进 Explorer/PI 选案前先用 `.lemvo-cards.jsonl` 与本地 `literature/*.md` 自动预检并抓取 2–4 张真实论文卡（`mechanism`/`works_when`/`fails_when`/`prior_attempts`）放进 `clean_packet`；账本区分“条目引用论文(`referenced_paper_ids`)”与“实际打开的论文卡(`paper_ids_returned`)”，同时放行本地高质量文献笔记直接参与构思。
  - **策略信号校准与主张驱动主表**：同一方法多种子归回单逻辑次计数避免误锁 `T1` 配额；`_detect_tension_anomaly` 补充主指标重跌与时延/开销等 lower-is-better 恶化告警；`_CHARTER_PASS_RE` 排除未来目标/否定语境并尊重显式 `false`；`paper_matrix` 检验实质内容、防空 `.tex` 屏蔽与超限自动释放，允许用 `direct_parent_comparator` + `missing_critical_comparison` 拆分整套增益与直接父方法增量并直接派生下一关键对照。
- **Lemvo v3.1.2 闭环修正**：
  - **休眠保留从句过滤**：`_strip_negative_proposal_clauses()` 增加对 `preserving/retaining/maintaining/respecting ... hold/dormant/frozen` 及 `continuation-selection hold` 等保护从句的剥离（同时保留 `reopen/reactivate/revive/unfreeze/lift` 显式重开动词与 `held-out/hold-out`），避免每轮 `PI_DORMANT_HOLD` 自回声死循环。
  - **跨家族烟雾空转熔断（`smoke_churn_armed`）**：追踪连续非对照组（排除 `T0`/`off`/`control`/`collect`）候选 `smoke` 失败运行（按 `_logical_run_key` 去重，并在真实非诊断 `T1`/`T2`/`T3` 基准评测完成后清零），累计达 `max_consecutive_smoke_failures`（默认 `4`）且未在当前构思冷却窗口内时自动触发 `hard_pivot` 与 `SMOKE_CHURN_BREAK` 自审（检查锁死基线自身在 smoke 子集上是否同样触发截断/上限，严禁无配对基线对照的绝对零缺陷否决），防止轮换新 `family_id` 在 5 样本 smoke 门无限早退。

## 11. Lemvo v3.2 承诺结算、约束治理联动与事件驱动监督闭环（v3.2.0）

- **真实蓝图状态机（`pending_execution -> implementing / running_job / blocked_waiting -> executed`）**：`work-unit.py` 的 `_settle_active_blueprint()` 不再于 `partial` / `waiting` / `runtime-compatible-fallback` 或纯代码编辑无实验产物时将 `.lemvo-active-blueprint.json` 提前标为 `executed`；仅当关联 `bound_run_ids` 成功、匹配完成实验落盘、`metrics` 非空，或 `analysis` / `paper_matrix` 任务交付实质产物时标为 `executed`（`deliverable_verified` 记录核验依据），并跨轮跟踪未完成承诺。
- **跨轮未决问题与筹备/审计空转闭环**：`work-unit.py` 维护紧凑结构化 `.lemvo-commitment-state.json`（含 `state_version`、`goal`、`active_question`、`last_evidence_change`、`missing_answer`、`blocking_constraint`、`next_action`、`turns_without_decision_change`、`bound_run_ids`），在 `prepare()` 摘要与提示词中随附交接。`turns_without_decision_change` 跨真实工作轮（跳过纯等待作业轮次）且对文件名/`family_id` 改名归一化，在连续重复未决阻塞时触发 `repeated_blocker_armed`，而真实 CPU 实验、理论推导与推进问题的研究轮次正常清零、不设硬性无 GPU 转向阈值。
- **运行时约束权威治理联动（`constraint-governance.md`）**：`research-strategy.py` 的 `parse_research_constraints()` 从 `research-state.yaml` 解析 `research_plan.constraints`（`kind`/`authority`/`source_ref`/`scope`/`status`）及 `ready_blocker`，在提示与监督包中显式区分可于探索期附保留范围修订的 `agent_proposed` 自拟门槛与不可绕过的 `user_explicit` / `safety_boundary`。
- **事件驱动清洁监督者与版本合规校验**：仅在 `repeated_blocker_armed`、`severe_eta_deviation` 遥测告警或既定监督指令不合规升级（以及可选 `supervisor_periodic_work_turns > 0` 安全网）时唤醒隔离上下文监督者（正常长跑无模型调用），按 `event_fingerprint` 跨重启去重；采用 `state_version` 防工作摘要静默回滚；下一轮验证不合规则直接对底层阻塞约束升级处理（`REVISE_AGENT_CONSTRAINT` 或受保护约束转 `REQUEST_AUTHORIZATION`），不展开二阶套娃评审。
- **长作业精确进度遥测与双执行器看门狗对齐**：`job-events.py` 补全 `raw_result_file` 扫描、无 `total_units` 时的 JSONL 计数、清单行数推断与 `.lemvo-jobs-progress-history.json` 稳态 `recent_sec_per_unit` 滑动窗口（隔离模型加载/编译冷启动阶段），健康多日作业零模型唤醒、严重偏离严格单次 `severe_eta_deviation`；`native-event-owner.py` 在 `_run_owned()` 复用 `runtime-support.py` `watchdog_config()` 与 `attached_jobs()` 保护逻辑，仅按真实 stdout/stderr 字节增长追踪卡死 CLI 并安全隔离脱离式训练作业。
- **Lemvo v3.2.3 一致性、权限边界与两项维护决定闭环**：
  - 授权等待仅随研究目标/章程/约束语义哈希变化或明确用户应答失效，常规耗时与轮次记账不再重复唤醒 `REQUEST_AUTHORIZATION` 工人；`lemvo_common.attached_jobs_for_cli()` 统一看护、`native-event-owner`、`runtime-support` 与 `purge` 对原生/重试活作业的保护，`Owner.jobs()` 合入新作业保留 `byID` 既有条目，`adopt()` 对同 CLI 与旧未绑定偏移均回退行首；JSONL 增量计数落轻量跨进程文本缓存，重试范围键组合 `attempt_id`、`pid_start` 与 `started_epoch`。
  - 工作账拆分“本轮完成”、内容哈希 `engineering_progress`（修同路径改动不计进与措辞敏感）、同一未决阻塞屏蔽（`completed` 与非科研审计计数不再洗白停滞）与回答分支问题的 `scientific_evidence_changed`（保留单测刷数与调用降幅 `-45%` 效率结论的区分）；蓝图归属先排除显式 `blueprint_turn_id` 冲突、拒收未显式归因旁支作业，且 `paper_matrix` 核验交付物；监督动作对 `REVISE_AGENT_CONSTRAINT` 实施存在性及 `agent_proposed` 正向白名单，`research-strategy.py` 不再把方法否定句判成 `safety_boundary`，版本写回改用短提交锁 `.lemvo-commitment.lock` 消除 TOCTOU 竞态。
  - 落地两项拍板决定：① 无人值守原章程内安全开新分支（`FORK_CLEAN_BRANCH` / `lemvo-run.sh fork-branch`）：新目录与新会话承接研究目标、真实授权、已花费预算、可复用基线及带条件正负结果，旧工作区留原地继续收旧作业回执，受 `max_clean_branch_forks` 上限保护；② 长作业默认仅单次中途提醒（`interim_checkpoint_warning`），仅当启动期显式授权 `stop_policy`、存在同切分同条件可读对照、且核验到当前活试次真实 PID/生时时方允许执行 `job-authorized-stop`。
- **Lemvo v3.2.4 未决承诺外循环接线、干净分支真实接管与严格止损身份闭环**：
  - `work-unit.py` 追踪 `open_question_commitment`、`audit_or_prep_only_streak` 与 `same_single_file_streak`；当无在途活作业且仅修改审计/测试/准备文件连续满阈值（或显式到期轮次 `due_work_turns` 到期）却未产出能回答原问题的科学证据时，自动触发 `unanswered_commitment_review` 唤醒清洁监督器直接改派核心对照（负向实测结果同样结清承诺并清零科学停滞），而多文件正当模型/评测代码实现不受打断（并支持 `CONTINUE_ENGINEERING` 明确延续工程窗口）。
  - `FORK_CLEAN_BRANCH` 按 `baselines`、`positives`、`negatives`、`unadjudicated_observations` 四桶继承结果（仅 `completed` / 无对照读数不再误写为 `conditioned_negatives`），并经 `.lemvo-branch-handoff.json` / `.lemvo-branch-provenance.json` 与 `lemvo-run.sh fork-branch --start` / 无人值守主循环追踪子分支 `controller_launched -> active_first_turn_dispatched` 真实首轮接管。
  - `job-events.py` 严格要求 `stop_policy` 同时具备启动授权来源（`authorization_source`）与非空匹配 `split`/`condition`，缺少比较身份仅发单次 `interim_checkpoint_warning`，且自动发 `SIGTERM` 默认关闭（仅在 `LEMVO_INTERIM_AUTO_STOP=1` 显式开启且三门全过时允许）。

## 12. Lemvo v3.3.0 证据归属与自主科研决策精简（`v3.3.0`）

- **默认开放科研模式（`advisory` 默认 + 可选 `gate`）**：`DEFAULT_POLICY` 将 `idea_checkpoint_mode` 设为 `'advisory'`（`'auto'` 同样解析为 `'advisory'`）、`pi_arbiter_mode` 设为 `'off'`、`ideation_tournament_enabled` 设为 `False`，且默认不自动把 `advisory` 升级为 `gate`；`tension_anomaly_detected` / `paper_matrix_detected`、`consecutive_diagnostic_runs`、`consecutive_toy_runs`、`consecutive_small_model_runs` 均先作事实提示，不再强制打断研究或把首次达标强转为矩阵填表轮。显式配置 `macro_review_mode="gate"` / `idea_checkpoint_mode="gate"` 时仍可开启严格门控。
- **去除关键词、层级与强制文献否决权，保留来源真实性核验**：`idea-gate.py` 默认（`strict_legacy=False`）允许基于项目内部异常或实测直推的结构/梯度修复（如单行 `--detach-pref-lm` 对照）无需外部文献引用直接通过；但一旦引用 `insightpro_entry_ids`、`insightpro_paper_ids`、`literature_files`、`winning_comparator_runs` 或存在 `.lemvo-evidence/snapshots` 篡改，仍严格校验证据真实存在且未被篡改。
- **单一待执行决策与非冲突交接**：`work-unit.py` 先评估事件驱动监督器，再按需评估可选 PI 仲裁与构思门，同一未决问题与同一批证据只形成一份决定；非监督产生的旧蓝图在新回执到来或基于新实验提出 `next_task` 时合入 `previously_suggested_next_task.prior_blueprint` 并抑制互相打架的强制执行旧蓝图指令；单路线课题不强制维护双槽 `.lemvo-portfolio.json`，笔记仅在研究判断改变时更新。
- **成绩榜解耦与科学归属**：`anchors_by_scope` 与 `is_breakthrough` 保留为同口径对照成绩榜；匹配质量的效率/降本改善（无主指标崩溃）、有条件的阴性证伪和机理剥离对照一并纳入 `informative_scientific_signals`；`open_question_commitment` 仅在确实出现针对原对比目标（`_evidence_answers_target`）的完成实验/实测证据时结清。
- **Lemvo v3.3.1 独立复核闭环修正**：研究问题结清按行独立归属与反矛盾 split 校验（拦截 `train` 冒充评测，放行跨轮单臂与 `dev`/`heldout` 评测命名）、并与记录顺序无关且按同口径数值优先裁决；效率提取仅计入已完成实测（按 `us`/`ms`/`s`/`min` 统一折算并忽略 `next target`/未测速计划文字，不误杀含 `as expected` 的实测报告）；`ENTER_PAPER_MATRIX` 的 `winning_comparator_runs` 校验真实存在、未撤回、已完成且非负向/`DISCARD`（允许等精度效率提升进表）；`create_clean_branch_workspace` 拒绝将 `OOM`/`failed` 或已撤回基线放入 `reusable_baselines`；新实验入账或回执到达后 `research-state.yaml` 与固定确认任务不再被旧蓝图抢工或矛盾命令覆盖，且默认 `advisory` 下不再因无关 `REVIEW_REQUIRED` 家族或固定复现注入 `SHARED HYPOTHESIS BUDGET HOLD`。

## 13. Lemvo v3.4 Paper × InsightPro 联合开题、候选方向池与踩坑-回溯闭环（v3.4.0）

- **Paper × InsightPro 联合侦察（`insightpro-client.py scout`）**：针对开放探索（含默认 `stage: exploration`）或“给定领域/资产寻向”课题，通过单一命令串联 `paper-search.py`（arXiv/alphaXiv 相关性排序检索）、InsightPro `paper(by-arxiv)`（单篇 HTTP 404 未收录预印本记入 `unindexed_arxiv_ids`、单篇 400/422 仅记错误继续补卡后续论文，仅在传输/服务中断时早停）、`domains` 领域版图、以及 `collide`（合并保留语义/词法双通道及部分通道报错）+ `papers_batch`，报告显式区分 `[same-domain]` 与 `[cross-domain]` 碰撞卡并按 SHA-256 落盘 `.lemvo-evidence/`；InsightPro 离线时保留论文检索结果并明示退化原因，绝不以此否决研究或硬阻塞开工。
- **Probe-First 候选方向池（`.lemvo-directions.json`）**：在细粒度 `family_id` 之上增加宏观方向账本，每条方向显式定义 `direction_id`、`status`（`queued` / `probing` / `active` / `promoted` / `parked` / `exhausted`）、`entry_probe`、`success_signal`、`exit_criteria`、`probe_budget`（默认 3，可通过 `LEMVO_DIRECTION_PROBE_BUDGET` 覆盖）与 `linked_families`。支持先做轻量定性/定量机理探针验证（`probe_validated` 无论含 `KEEP` 或无标量分数均计为正向探针信号，不误记为 `unreadable_experiments`），并排除 `T0` 公共基线，不因无分数的探索探针卡死方向判断。
- **统一激活窗口隔离、回执轮必达反馈与诚实转向（Pivot）**：`research-strategy.py` 对显式 `direction_id`、家族绑定及无标签窗口均统一按 `[exp_count_at_activation, exp_count_at_deactivation)` 隔离当前激活窗口（切回并重开曾失败的旧方向时当前窗口从 `0` 起计，保留 `prior_window_runs` 与 `lessons`）；即使 `probing` 早期出现过 `probe_positive`，后续连续无正信号达到 `direction_pivot_threshold`（默认 `5`）同样触发 `probing_post_positive_stalled` 复盘并在 `2x` 时唤醒监督器。`work-unit.py` 在带已完成作业回执（`pending_receipts`）的结果回收轮仍照常交付 `direction_pivot_suggested` 与 `direction_pivot_review`（仅在仍有活作业或 `confirmation` 锁定时抑制），对同一瓶颈的 InsightPro 预取采用短时退避缓存（`.lemvo-pivot-prefetch-cache.json`）且断网时如实标注 `--insightpro-status unavailable`（不伪标 `--insightpro-checked`，`pivot_direction` 亦校验 `.lemvo-evidence/ledger.jsonl`）；`FORK_CLEAN_BRANCH` 创建干净子分支时自动将继承自父分支的方向激活偏移重基为 `0`。
- **v3.3.1 遗留核算边界同步加固**：`work-unit.py` 对跨轮对比单臂行自动配对历史同指标非矛盾 split 对手行作数值差裁决（防止落后结果因自标 `KEEP` 结清为正向）；`research-strategy.py` 在已实测成对时延（即使变慢）时禁止按文本虚拟语气预测（`would reduce` 等）误记提速；`idea-gate.py` `ENTER_PAPER_MATRIX` 在保留等精度高效胜出项（允许 `"No improvement in accuracy; measured latency fell..."`）的同时拦截主指标下跌且无效率胜出的 `winning_comparator_runs`。

