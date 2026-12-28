# Lemvo 研究决策与方向管理

开放探索时，研究者根据新证据选择下一步。程序负责可靠交接、可比性提示、授权边界和故障恢复。`guided` 在约定交接点等回复，`unattended` 在现有授权内直接执行。两种模式使用同一份项目状态与研究方法。下面的例子可按任务选用。

## 新课题怎样起步

已有明确任务时，按目标复现、做对照、改善方法或续跑。对开放问题，用公开英文学术检索词联合查询最新论文、Lemvo Lens 机制卡片与（配置了本地目录时的）往年顶会已录用同行（Lemvo Peers，`lemvo-peers.py`），尽早寻找有用的差异，包括最接近方案的适用前提、还缺的信息、反例和可以移植的机制。阅读关键原文或摘要，绝不凭标题脑补同行方法，区分原文观察与自己的猜想。相似研究提供直接对照。仅在相关工作已覆盖具体主张时收窄主张或改变机制。原始观察也可以直接产生可检验的想法。

如果课题还很开放，可以先用 survey 摸清领域。用公开英文词从至多四个角度检索，每个角度默认至多二十条。书单按论文编号去重并交错取样。先从目标和观测提出自己的方法与预测，再用 scout 比对机制，核对读到的段落。默认优先考虑十二篇，可用 `--focus` 调整。`--read` 超出优先列表时会从其余书目补足，显式 `--papers` 仍限制候选总数。正文摘录保留出处。Peers 将题名命中、部分或元数据线索、经书单找到的跨领域启发分开展示。题名相似本身无法证明方法可比。正文无法获取时会单独标明摘要或概览。找到关键词仍需核对方法与条件。已有明确疑点时直接用 `scout "<public topic>" --brief` 即可，日常结果回流无需反复做整轮调研。

从项目目录调用模板中的工具。`T` 指向当前安装的 `research-orchestrator/templates` 目录。

```bash
python3 "$T/lemvo-lens.py" survey "bird species recognition" --angle "background bias image classification" --angle "birdsong acoustic classification" --angle "audio domain generalization" --save literature/survey.json
python3 "$T/lemvo-lens.py" scout "birdsong background bias" --survey literature/survey.json --read 12 --brief --save literature/scout.md
python3 "$T/lemvo-peers.py" search "public english terms" --venue NeurIPS --venue ICLR --limit 6 --enrich 2
python3 "$T/research-strategy.py" direction-add --root . --id A --status probing \
  --title "Test the missing signal" --public-query "public english academic terms" \
  --hypothesis "A matched intervention changes the error pattern"
python3 "$T/research-strategy.py" direction-list --root . --json
```

按需要保留有价值的备选，避免用不同名称重复同一做法。检索失败、覆盖不全、未查到、中文查询无英文匹配、已查到分别记录。离线时使用可用材料。**只向外部服务发送允许公开的英文学术检索词**（建议在方向或 `research-state.yaml` 中维护 `public_query`），保护未公开假设、实验日志与私密信息。

## 下一步围绕原问题

看新结果与已有对照一起改变了哪个判断，并把最强支持证据与最强竞争解释或最接近的已录用同行放在一起权衡。定位影响目标的瓶颈，再把想法落实成改变信息、结构、训练信号、干预条件或测量的操作。判断方法价值时考虑收益、代价、适用条件与能排除的解释。允许少量改动直接解决大问题，也允许离开当前脚手架，采用真正不同的机制。

- **已有可信趋势**。追踪同一口径下的变化，选择能把趋势变成可信结论的下一步。可补公平对照、测试适用边界、放大训练或做减法。证据足以支持用户要求的贡献时可提议写作。
- **连续微调只产生噪声**。保留已有最佳结果，把同一假说的变体放在一起看。根据失效条件选另一种可区分的解释或更有信息量的实验。改名、调单个比例或整理更多日志本身不能证明进步。
- **诊断有价值时继续**。例如两个机制都能解释现象，因子拆分可以决定保留哪一个。若连续排查只反复确认相同事实，回到原问题，选择能改变实现或结论的动作。工程修复可单独记录，能测量后接回原定比较。
- **没有提升时收窄结论**。区分测量无力、实现偏差、真实负效应和成本权衡。只排除被数据直接检验的假说和适用条件。旧的正面证据继续可见，换了关键前提可以重开。已有完整证据时直接交付，不为了维持循环追加无意义的试验。

## 证据与记账

`logs/experiments.jsonl`、`results.tsv` 和作业回执保留可追溯来源。不必为了交接复制一遍台账。用唯一运行标识，区分实际执行与计划参数，保留比较臂、数据集、划分、评测协议、主指标与方向、模型和成本。多轮比较可记录 `baseline_exp_id`。已知冲突的条件不能直接比，未知条件仍需核实。撤回错误运行时同步纠正引用、笔记与结论。

- `KEEP` 表示保留版本。开发趋势、超出 `noise_band` 的观测和正式确认各有用途。单次涨分、次指标变好、输入检查通过都不能直接推出论文主张成立。
- 对照、简化、吞吐提升、明确反例和定性发现也有信息价值。评估开销变化时看实测，区分估计、代价转移、速度与准确率。单项优势不能掩盖其他指标严重退化。
- 短摘要展示有限个可比组、最近观测、已知基线与代价。未显示的实验仍可查原账。没有显式对照时不要把第一条记录当成基线。仅凭描述相似无法判断实验等价。
- `check-dup` 可以查重复配置。命中后核实是否有意复现、修复重跑或另一个种子。`T0–T3`、探针数、模型大小和未破纪录次数是历史辅助信号。用户明确指定的复现与确认协议继续适用。

## 连续运行与换向

新回执优先于开放探索时预写的计划。局部任务完成后，把结果用于父问题。若项目没有候选池，从原有目标、证据与未决问题继续。需要时再保存方向与备选，不重置课题。方向切换时记录此前学到的内容和重开条件。使用已知的方向版本可以避免覆盖更新后的选择。

```bash
python3 "$T/research-strategy.py" analyze --root . --json
python3 "$T/research-strategy.py" direction-pivot --root . --from A --to B \
  --from-status parked --reason "Matched control isolates a different bottleneck" \
  --reopen-when "A new source of signal becomes available"
```

自动建议带有 `--frontier-revision` 时沿用该值，方向登记已变则基于最新记录重选。已登记的派发按激活期区分，旧作业迟到与撤回不会消耗重开方向的新尝试。缺少可关联身份的历史记录只能按已有信息恢复。显式换向不会终止在跑的训练。

默认 `macro_review_mode` 与 `idea_checkpoint_mode` 为 `advisory`，`pi_arbiter_mode` 为 `off`，锦标赛关闭。保留旧项目显式启用的严格设置。事件监督器针对未解决问题、反复阻塞和明显停滞提供一次行动建议，结合实际证据决定继续、改变做法或补缺口。单次推理不授予资源权限。真正的授权缺口交由用户决定。等待训练、资源或答复时交给运行器。完整成稿且用户需要投稿定位时，可在 `paper-production` / `pre-submission-reviewer` 旁按需调用Lemvo Peers 做授权后的外部同行比较，将其具体证据缺口作为修改参考，绝不把录用概率设为自动淘汰、换向或停机门槛。

详见[工作单元](work-units.md)和[运行恢复](runtime-recovery.md)。

## 文献与同行工具来源

- **Lemvo Lens** 将论文查询与 [InsightPro](https://github.com/Einsia/InsightPro) 提供的机制卡片整合到研究工作单中。网络查询只用可公开的词。离线时继续使用已有材料。
- **Lemvo Peers** 在本地检索 [P-Accept](https://github.com/mikutyan4/P-Accept) 格式的已录用论文目录。默认搜索无需联网。`--enrich` 会向论文检索服务查询公开题名或编号。仅在用户授权外部处理稿件后，`lemvo-peers.py evaluate` 可调用另行安装的 `p-accept`，参数和退出码沿用外部程序。自动预取不会提交稿件。
- 旧版 `insightpro-client.py` 与 `peer-catalog.py` 命令继续可用。旧项目的配置、证据账本和方向记录无需迁移。

## Lemvo 4.0 · Discovery / Evolution, Branch Lineage & Deterministic Stats

- **方法构思**。先用本项目的证据提出一个会改变决策的操作和预测。再用工作单的 `challenge` 在本地查近邻机制、适用边界与反例。让不同解释在同一条件下做出可区分的预测，保留经得起比较的部分。跨项目经验需要[显式授权](lens-experience.md)。
- **Lens Discovery 与 Evolution**。日常结果回流由 Evolution 处理。科研复盘时，Supervisor 可用 Discovery 独立构思一条备选，交给 Evolution 比较。比较本身不重开课题。若数据表明多个变体共享的前提值得重审，Supervisor 可在科研复盘时选择 Discovery，研究者也可用 `next_task: {"kind":"discovery","objective":"..."}` 请求重开题。可选的 `public_query` 只填允许公开的学术检索词。新会话继承原始问题、有效约束、实测正反证据、资产与分支谱系，移出旧计划。结合 `shared-references/{paper-to-method,neighbor-to-method,grounded-ideation}.md` 将有用的机制落到代码。
- **无锚定单次反思与方向指针一致**：同一段停滞由主动重开题、方向监督复盘或一次 `fresh` 反思中的一种处理，成功交接后共用记录。追加种子和其他分支的新结果仍交给 Evolution。方向重新激活、取得正信号后再次停滞或进入原有升级阶段时可重新判断。权限、作业异常与真实阻塞仍独立处理。更新或搁置方向时保持 `active_direction_id` 与真实活跃状态一致。
- **大结果文件与零 LLM 工具**：作业包装器分离 `done.json`（退出码）、紧凑 `summary.json` 与原始逐样本预测 JSON；多 Seed 复现可用 `job-events.py run-seeds`，样本级 McNemar / Bootstrap CI 与多 Seed 统计直接用 `research-brief.py --paired-stats` / `--seed-summary`。

## Lemvo 3.7 · Results and decisions

Keep the implementation in flight until relevant evidence changes its premise. Group repeated measures of a method by stable method_signature and arm_id when available. Label baseline observations with role=baseline. Include actual evaluation data, split, regime, sample identity and protocol in effective_config. Missing metadata remains a limitation, never a launch veto. Compare alternative explanations using a discriminating intervention when useful. Carry useful negatives forward with their scope.

Use lemvo-run.sh pause PROJECT to defer new dispatch at a safe boundary. Existing work continues. For an owned multi-stage script use bash "$RUNNER" stage-ready "$PROJECT" || exit 75 before starting each queued stage, with the caller retaining the pending step for resubmission. Unpause with lemvo-run.sh unpause PROJECT. External jobs, independent schedulers and existing uninstrumented chains remain outside this control. No memory release or process suspension is implied.
