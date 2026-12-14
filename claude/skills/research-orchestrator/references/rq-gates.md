# Gate 0/1 协议：带证据的引导 + FINER 问题审判

> 改编自 ARS (academic-research-skills, Cheng-I Wu, CC-BY-NC 4.0) 的 research_question_agent 与 devils_advocate_agent Checkpoint 1，并按用户工作流改造：AI 先查证再提问，用户只做选择题。

## 任务路由：受托基线任务 vs 开放探索课题（必选分支）

启动 BOOTSTRAP 时先区分两类输入，不搞"一刀切 Gate 1 必过"：

- **A 类 — 受托任务 / 基线复现 / 明确方法起点**（存在明确 `CHARTER.md` / 任务书、既有基准、指定指标与**待验证的明确方法假设**或父实现）：
  **跳过 Gate 0 与多候选 RQ 发散循环**。只做一段紧凑 **Scope & Eval Contract 核对**（目标指标 + 方向、基线/parent 实现与数据源、资源/授权边界、明显风险），写入 `docs/<slug>-rq-brief.md` 后直接进入基线复现与代码验证。
- **B 类 — 模糊 / 开放探索 / 寻向课题**（用户输入研究大方向、仅给定数据集/代码资产希望寻找高价值方向与机制，或尚未锁定具体切入方法）：
  依次执行下方 Gate 0（Paper × Lemvo Lens 联合侦察与候选方向入池）与轻量 Gate 1 FINER 摸底，优先通过轻量踩坑验证筛选高价值方向。

## Gate 0 — Paper × Lemvo Lens 联合侦察与候选方向入池（探索寻向必走）

触发条件：用户输入大方向或仅有既有代码/数据资产、尚未锁定具体研究方法与首个验证切片（"我对 X 感兴趣"/"基于这份数据看什么方向最有价值"）。

```
1. AI 侦察（不问用户）：若当前会话具备 alphaxiv MCP / WebSearch / arXiv 等联网
   检索工具则先快速扫描（否则诚实基于本地代码与文献资产并说明限制，绝不伪造检索）
   —— 领域最近在做什么、什么已饱和、公开 gap 在哪
   同时用公开英文学术词运行 `lemvo-lens.py scout "<public english topic or bottleneck>" --peers 5 --save literature/scout-initial.md`（联合 arXiv/alphaXiv 新鲜论文搜索 + Lemvo Lens 论文卡/同域图谱/跨域 `collide` + 本机可选的 Lemvo Peers 已录用同行目录 `lemvo-peers.py`，落盘 `.lemvo-evidence/`；Lemvo Lens 或本地同行目录不可达时自动优雅降级并明示限制）
2. 结合论文（对命中的同行标题必读摘要/方法段，不凭标题脑补）与 Lemvo Lens 避坑/跨域机制提示，按需整理若干有实质差异的候选研究方向/问题（不强求凑满固定个数），每个附证据（相关论文、缺口、entry_probe、success_signal、exit_criteria 与风险），并写入 `.lemvo-directions.json`：
   `python3 templates/research-strategy.py direction-add --root . --id D1 --title "..." --priority 1 --status queued --public-query "<public english terms>" --hypothesis "..." --entry-probe "..." --success-signal "..." --exit-criteria "..."`（依此录入有实质差异的候选 `D1`..`Dk`）
3. AI 对每个候选做 FINER 打分（见下），选出最有价值方向，先标为探针态并用低成本踩坑实验验证核心猜想（而非盲目全量刷点）：
   `python3 templates/research-strategy.py direction-update --root . --id D1 --status probing --set-active`
4. 在 `guided` 模式下，给用户一张对比表（推荐首探方向 + 理由 + 其余入池备用方向与撤出判据），用户只需反应（"B 有意思"/"换 A"/"先探 D1"）；在已获授权的 `unattended` 模式下，直接按证据选定最高价值方向并启动首个验证实验，不因等待用户拍板停机
5. 若某一方向用尽 `probe_budget` 证伪或陷入局部瓶颈，结合新收获的实验教训与 `work-unit.py` 预取的 Lemvo Lens 碰撞/同行参照结果，通过 `direction-pivot` 记下教训与重启条件（`--from-status exhausted`），回溯重选池中既有方向（`parked`/`queued`）或补充新方向
   （`guided` 模式下最多 1-2 轮用户对齐 → 收敛；超过 3 轮不收敛 → 摆明分歧点请用户拍板；`unattended` 模式下自主按证据推进）
```

原则：能查证的 AI 先查，能推理的 AI 先推，只把品味判断和拍板留给用户。

可选教学变体（用户明确说"用苏格拉底模式引导我"时启用）：纯提问五层引导（问题框架→方法反思→证据设计→批判自省→意义贡献），每层≥2轮，绝不直接给答案。完整协议见 `socratic-protocol.md`。

## Gate 1 — FINER 问题摸底（仅 B 类开放探索课题触发）

```
1. 主题分解 → 按需整理有实质差异的候选 RQ（不强求凑满 3–5 个；描述/比较/因果/评估型混编）
2. FINER 打分（1-5 分/维，附一句理由）：
   | 维度 | 1 分 | 5 分 |
   | Feasible  | 现有方法/数据答不了 | 方法明确、数据可得 |
   | Interesting | 琐碎或已是共识 | 触及真正的谜题/矛盾 |
   | Novel | 纯重复前人 | 新视角/方法/证据 |
   | Ethical | 重大伦理问题 | 收益大于风险 |
   | Relevant | 无理论/实践意义 | 直接指导实践/理论 |
   打分用途是摸底与暴露弱点，**不是数值否决门**：不设分数线、不达标不循环
   重审。Novel/Relevant 属论文级维度，只影响写作路由与优先级，不作探索前置
   否决（约束语义见 constraint-governance.md）。Feasible 低分处理：区分真实
   执行障碍（给最小变更或资源申请）与尚未满足的最终主张要求（不阻塞探索）。
   弱点如实写进 RQ Brief，进内循环时携带。
3. Scope 边界：IN SCOPE / OUT OF SCOPE / ASSUMPTIONS
4. 方法论蓝图：范式、方法选择、数据策略、分析框架、效度标准
   （ML 实验类课题可精简为：评估指标、baseline、数据、oracle）
5. 魔鬼代言人 Checkpoint：RQ 可回答吗？方法配得上问题吗？scope 过宽/过窄？
   最强反对意见是什么？→ 记录反对意见与应对；**最多 1 轮 REVISE**（附具体
   修改意见回 step 1），仍不收敛则带着记录的弱点继续——REVISE 不是无限
   循环重审门，理论/基准/效率课题按其证据类型判断可回答性，不强加实验模板
6. 产出 RQ Brief 落盘到**项目工作区** `docs/<slug>-rq-brief.md`（orchestrator 工作区为项目根布局；不写到全局 outputs/.plans/，避免两套路径约定分叉），下游消费：
   - scope 边界 → literature-review 的检索约束
   - 方法论蓝图 → experiment-forge 的任务包输入
```

用户确认点（仅 `guided` 模式）：RQ Brief 给用户看一眼（一段话总结），无重大异议即继续——不为每个细节打断用户；已获授权的 `unattended` 模式记录 RQ Brief 后直接进入首个验证实验，不因等待确认停机。
