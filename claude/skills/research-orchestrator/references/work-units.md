# 工作单元、结果交接与上下文

这是一份运行方式说明，不是新的科研审核表。工作单元不改变七步深度调研、关键论据全文核查、探索与确认的区别，也不改变现有 guided / unattended 模式。

## 执行环境与交付核对

登记作业时可在原 `event-wait.py register` 命令后加 `--stage train --expected-delivery measurements`。阶段名由项目选择。仅需进程完成用 `process`，交付结果文件用 `artifacts` 并指明 `--result-file`，需在实验账本中找到对应测量用 `measurements`。请保留该次尝试的身份。未声明时沿用旧流程，无法确认归属的记录不会要求补写。这些提示不改变终态、授权或调度，不自动提交结果。

Linux 主机可从活进程读取当前目录和可执行文件。当绝对启动路径与实际二进制一致时保留原虚拟环境路径。外层 shell 的身份只代表它自己。工作单中的 `execution_handoff` 只提供本机参考。上次成功、找不到命令、缺包、脚本异常和工具拒绝各有不同含义。已拒绝的操作仍需原执行入口授权。

结算会确认进入本轮的回执。只对本轮内新完成且确实处理过的事件使用 `harvest`。迟到回执在停等复核时单列，等待下一次正式交付。仅补记尚未入账的测量，已核验入账的批次无需手抄。复核材料过长时可查本轮 `wait-review-state.json`，授权材料不会截断后送审。

## 从一项具体工作推进

在无人值守的开放研究中，主研究者首次从可执行状态提出 `WAITING_USER` 时，Supervisor 复核这次停等。若作业尚未结束，控制器保留本轮申请，对账完成后再复核。已有人工等待不会被自动重开。复核记录保存在该轮 `wait-review.json`。

若已交付结果可以在原权限和协议内继续处理，主研究者接回具体的执行步骤。若仅一条路线受阻，Supervisor 可以暂存它，交给 Lens Discovery 探索另一条获准的路线。真正需要授权、固定协议受阻或判断不清时继续等待。复核不会授予权限、伪造回复或反复重试被拒绝的操作。已随工作单交付的回执由控制器在结算时确认，无需再次执行 `harvest`。

Lens 在构思方法时先利用本题证据提出操作与预测。需要对照时按工作单运行 `lemvo-lens.py challenge --candidate "操作与预测"`。它可引用本机 Peers 材料和一条[授权经验](lens-experience.md)中的适用条件与区分性对照。跨项目经验默认关闭。工具不启动新模型，读到的内容占用当前会话的上下文。仅实际展示且交接成功的条目进入展示历史，普通等待与复现无需调用。

控制器仍负责 owner、作业对账、等待、指导队列与运行结算；Orchestrator 决定下一项科研工作，执行端负责这项工作。`templates/work-unit.py` 由适配层调用 `prepare` / `settle`，将本轮任务与结果写入既有 `turns/<turn_id>/`，不会另建科学状态机。

任务目标应是可以动手的内容，例如“修改已有选择器并运行已授权 A/B 对照”，而不是“重新审核整个方向”。用户指定的工作照常执行。开放研究中，上轮写下的下一步是建议：新结果改变了哪个解释、推导或方法更值得尝试，就直接改派。对当前问题仍有效的简单改进可以继续。交接沿用已有结果与字段。

一个工作单元可以涉及一轮构思、同一实现的多步调试、一个实验批次、结果分析或写作。它不要求每次都调用新代理；工作规模由问题与运行状态决定，不人为拆成大量微轮。

### 写作沿用同一个任务入口

下一步交接用现有的 `next_task.kind` 表明要交付什么。只讨论主线可选 `paper-story` 或 `paper-narrative`，整稿或大修用 `paper-production`，局部文字和只读审稿分别用 `paper-writing`、`pre-submission-reviewer`。`objective` 说明本稿最重要的材料与作者意图。整稿大修由本轮作者读取对应叙事入口，对照原稿与已有结果，沿用或更新同一主线并直接改稿。不要另起一轮交接来确认故事。研究实验仍用实验类型，提到论文主线不改变已指定的实验任务。

## 项目连续，聊天可以轮换

交接时按实际作业和观察记录合并最新结果。失败记录用于排错，撤回或更正前的数值只保留在原始记录里。两项测量有明确的基线关系、评测条件相容时才展示差值。缺少对照不会阻止继续做独立工作。

并行时沿用已有的 `next_task`。可选的 `branch` 和 `comparison_group` 标明所属分支和对照组，`depends_on` 列出要等的作业，`dag_independent: true` 表示当前实现可以独立继续。明确相关的结果优先于独立提示。修改项目目标正文或更新有效指导后，旧建议可以重新评估，无需重启项目。

- 连续修复同一实现时保留会话，复用工具上下文与缓存。
- 阶段/方法分支变化或上下文较大时，运行时可用当前任务包开启新会话；不把整个战役聊天作为唯一记忆。
- 新会话先获得当前目标、有效指导、相关结果与原件路径，再按需查看具体代码、论文或日志。
- 研究状态、实验结果、累计资源记录、用户授权、有效指令和活作业 `run_id` 始终沿用。新会话不是新研究，也不是重跑同一实验的授权。
- 在途训练继续；轮换发生在派发边界。已有 owner、恢复、作业去重与双模式语义保留。

`turns/<turn_id>/context-plan.json` 记录本轮为何 fresh 或 resume；`work-unit.json` 是本轮上下文快照，不取代 `research-state.yaml` / findings。完整历史留盘，读取窗口只控制默认工作集，不删除历史或科学事实。

## 结果首先是事实

适配层将本轮交接保存为 `work-result.json`；已有显式结果优先，缺省走兼容回传。结果不需要为了格式而创造实验或数字。

有意义的交接包括：做了什么改动、实际产物路径、哪些作业已完成/仍在跑、真实测量及其设置、工程异常、待解决问题和下一项方法动作。没有测量时标未知或未运行；实现失败不是方法家族被证伪；确认尚未成立不抹掉开发正信号。

例如下面是交接内容的说明，不是必须填满的模板：

> 已接好选择器接口并修复批处理；A/B 作业仍在跑，run_id 为现有登记值。当前没有新指标，不判方法失败。下轮读取该作业结果，再决定保留选择器还是修改路由条件。

进程退出码、运行结果、科学判断分开处理。`rc=0` 不能把未完成训练写成成功；`rc!=0` 不能自动把方向判为负。不存在或截断的结果继续按原有运行恢复处理，不伪造完整结果。

### 让实际运行的参数随结果返回

在实验进程解析默认值、构建实际模型或算法之后，可以用模板中的 `research-evidence.py` 发布结果。示例里的 `actual` 来自实际执行对象，`requested` 来自任务参数。让作业的 `result_file` 指向这个独立文件，每个运行使用自己的路径。

```python
import runpy
from pathlib import Path

writer = runpy.run_path(str(Path(templates) / "research-evidence.py"))["write_measurement"]
writer(result_file, exp_id=run_id, metrics={"accuracy": measured_accuracy},
       requested_config=requested, effective_config=actual, split="dev",
       metric_name="accuracy", baseline_exp_id=matched_control)
```

已知的配置冲突按实现问题处理，修好后可重测同一想法。缺参数的旧作业仍可读取，未记录的设置无法据此证明。用稳定的 `run_id` 关联派发和回执。跨轮对照可用 `baseline_exp_id` 指向实际对照，保留数据、划分、指标、单位与评测口径。结果缺失、已撤回或不同口径时，保留问题待解。

### 留住有用的实现

若本轮显式 `work-result.json` 的 `artifact_refs` 指向项目内的小型源码，控制器会在交接时尝试把它们保存在 `turns/<轮次>/implementation.json`，用 `source_at_settlement` 指向这个文件。可按 `files[相对路径].source` 恢复，并通过对应的 `sha256` 核对内容。下一轮只接收路径。此副本记录结算当时的代码，同一轮里已被覆盖的版本无法还原。需要精确复现时仍应在运行时保存实际参数和版本。

只保留受支持的源码，单个文件最多 256 KiB，每轮最多 12 个、合计 512 KiB。不会归档模型权重、数据集或环境。保留文件与项目同样私密，敏感路径写在 `.lemvo-snapshot-exclude`，或用 `LEMVO_KEEP_TURN_SOURCE=0` 关闭该功能。该设置只影响恢复副本，不改变实验规模、执行或结果。

## 少读重复材料，保留深入能力

完整训练日志、文献与代码保留在磁盘；默认交接当前配置差异、相关测量、必要错误摘要和原件路径。稳定角色说明与已读规则不需要每轮全文重读；新任务需要或证据不足时，仍读取相应章节和完整原件。

文件指纹只提示内容是否变化，不是科研有效性的判据。未知指标不能补零；程序不能猜单位或从一次失败推出整个方向无效。摘要保留条件性负结果、已有正信号、未决问题和来源位置。

普通作业等待用程序，不需模型反复报告“还没结束”。新指导、作业结束或可行动异常才唤醒下一项工作。调研请求依旧走现有调研管线，实验工作单元不反复重开综述或全局审判。

### 按需一次取回当前证据

在项目目录运行已安装的只读工具。参数可独立使用，以下名称按项目替换。

```bash
brief=/path/to/research-orchestrator/templates/research-brief.py
python3 "$brief" --comparison-view --run C
python3 "$brief" --run C --run B --compare C B --log logs/train.jsonl --gpu
python3 "$brief" --symbol src/train.py compute_loss --log logs/train.log
python3 "$brief" --turn TURN_ID --activity
```

- `--comparison-view --run C` 只取 C 所在的对照组，保留组内其他实验和种子。工具会合并账本与待处理回执，读取时不会确认消费。共用的单次基线单列，同一观测同版本的冲突值保留供核对，不参与均差。去掉 `--run C` 可查看全部组。
- 默认显示最近的观察和作业。比较给出候选减对照的原始差，不自动判断胜负。存在重名或口径冲突时查看来源，能明确定位时改用 `observation_uid`。GPU 快照仅描述当时状态，不代表授权或占用。
- 日志按窗口返回首个疑似错误和末尾片段，结构化曲线优先显示数值。用同一 `--log` 配合 `--cursor` 传回上次的 `next_cursor` 可继续读取。遇到文件替换或截断会标记 `reset`。详情按原件路径展开。
- `--costs` 查近期已结算轮次，`--activity` 另读工具轨迹。缓存读、写、输出与非缓存输入分列，未知项保留为空。仅在所选轮次计费口径和费率明确时，可用 `--input-basis` 指定原始输入包含哪些缓存量，并以 `--prices INPUT READ WRITE OUTPUT` 传入每百万 token 美元单价估算。工具块数、CLI 轮数与消息 ID 均不能代替真实请求量。摘要只合计显示的轮次。

一条分支有了能改变判断的新发现，可以在同一轮构造方法或补关键对照。另一条分支未完成时保留其作业和未决比较。若需查机制，可先用本地同行目录和已有材料。联网时仅使用获准的公开学术词，私有结果、日志、未公开假设和路径不外发。

若作业在本轮执行中结束，且已读到终态、记录并处理结果，可将工具返回的精确 `event_key` 放进本轮 `work-result.json` 的 `"handled_events": ["<event_key>"]`。只列实际处理的版本，不以作业名、PID 或旧结果代替。缺少键或尚未处理可省略，留给控制器下轮交付。

## 兼容与边界

旧项目没有工作单元或显式结果时仍可推进；缺少这些文件不是准入门。用户直接从可跑代码开始时照常进入实验，不强制回到构思。guided 在既有安全交接点等人，unattended 在真实授权内继续，不因新增格式多问一次。

这一机制管理输入体积和交接，不承诺固定节省比例。实际收益需按同模型、同任务记录输入/缓存/输出、模型调用、有效代码与实验；高缓存率不等于低总输入。

## 可选结果命令与上下文策略

正常运行无需手动调用 `prepare` / `settle`。执行端需要显式交接时，可在项目目录使用当前安装目录中的 helper，`turns/<turn_id>` 取自本轮任务包，例如：

```bash
python3 /path/to/research-orchestrator/templates/work-unit.py report turns/<turn_id> \
  --status partial --summary "选择器实现完成，已登记的A/B训练尚在运行" \
  --next "读取现有A/B作业结果并修订选择器" --artifact src/selector.py
```

可用状态为 `completed` / `partial` / `waiting` / `failed` / `unknown`，表示本项工作状态。可选 `--metrics-file` 引用真实 JSON 测量，`--evidence-scope` 保留测量范围。未写显式结果也会兼容交接。

实验队列在启动前保存项目、实验和尝试的身份。自定义启动器可调用 `python3 templates/research-strategy.py reserve --root . --launch-id stable-key --attempt 1`，将返回的 `env` 只传给本次作业。若 `already_reserved` 为真，先核对原作业的会话、完成标志和回执。基础设施重试只增加 attempt，有意重跑更换 launch-id。同一训练的不同臂或评测分别记录条件。出现同名歧义时，按精确的运行或观测标识引用，其他无关实验照常推进。

无明确结果的进程退出默认从首次发现起等待 20 秒，重启仍使用首次时间。可用 `LEMVO_EXIT_GRACE_SEC` 调整。有效完成和明确失败即时处理。晚到的实测结果可以更正早期退出通知。

项目可选 `.lemvo-context-policy.json`：

```json
{
  "mode": "auto",
  "max_session_turns": 12,
  "max_context_tokens": 120000,
  "file_excerpt_chars": 5000
}
```

`auto` 在当前实现内续接，阶段/分支变化或上下文达到策略值时可轮换；`resume` 偏向持续续接，`fresh` 每项派发用当前状态包。实际选择写入本轮 `context-plan.json`。`max_session_turns` 是会话轮换策略，不是实验轮数上限，也不是停止研究或扩预算的门。token阈值只依据可观测的单请求上下文，不能用累计token假装当前窗口。

`file_excerpt_chars` 限制默认原件摘录，不删除原件；超出部分会指向完整路径。用户新指令与授权必须保留，不用裁剪窗口悄悄删去限制或新增许可。需要深入证据时继续读取原件，而不是把摘录当全文。

## 3.8 Managed dispatch

The controller gives the worker a compact project view and an automatic job snapshot. The full work-unit.json, job registry, protocol, original user guidance and delivered receipt versions remain authoritative. A missing entry in the summary proves nothing. Use research-brief.py to drill into a specific run, comparison or log. A negative finding stays with the tested mechanism and conditions.

When a registered long job is the only remaining work, write work-result.json with status "waiting" and finish. Submit the exact PID, start identity, result location and run identity. The controller owns the CPU wait. Continue independent work when useful. Only report handled_events for actual outcomes already processed in this turn. Native interactive waits remain available. A managed short join can explicitly pass --brief-seconds up to 30.

The last observed request guides session rotation. Peak and cumulative input are telemetry. An estimate is marked when only a terminal average is available. While Claude runs, the heartbeat publishes request-context-live.json. A context reminder invites a natural handoff without interrupting the tool or training. LEMVO_SESSION_ROUTE is an optional non-secret route label for changing providers, including a switch from a legacy session.

For controlled comparisons set LEMVO_DISPATCH_STYLE=full or compact and LEMVO_AUTO_BRIEF=0 or 1 independently. LEMVO_CLAUDE_PROFILE=standard keeps the complete command and MCP catalogue. The default auto profile trims it on scoped implementation turns. Normal discovery, user instructions and literature work keep the catalogue. Use standard for older CLIs lacking --disable-slash-commands or --strict-mcp-config.

A confirmed periodic quota error records the provider reset time on this host. A single recovery turn tries again after reset. Ordinary transient failures use the normal retry schedule. If a wrapper hides credentials, identify a known shared allowance with the same non-secret LEMVO_QUOTA_ACCOUNT and LEMVO_QUOTA_PROVIDER on the relevant launches. Never put tokens in these labels.

## 3.8.2 · 结果到达后怎样继续研究

新观测随下一次正常派发交给研究者。优先看目标、有效的正反信号和仍无法解释的差异。可以直接构建方法、改进数据、验证解释或整理结论。做过诊断、改过程序、收到了作业回执都保留各自的进展记录。只有相关测量才更新目标进度，论文证据表单独按实际文档变化交付。局部负结果的适用范围跟随原始测量。

工作单展示当前账本算出的反例。研究者自己提出的解释由可选的 `rival_explanations` 保存，省略则沿用，传空数组可清空。结果被更正或撤回后，相关主张仍保留，旧的支持依据会失效。可在已有的 `contribution_update` 中补充新证据。成功交接只确认派发时看到的版本，执行期间出现的新结果留给下一次派发。

## 研究旁观

Supervisor 由控制器调度。运行异常与科研巡视共用同一位 Supervisor 和同一份调用记录。交接时紧急处置优先。巡视意见供主研究者参考，没有发作业、停止训练、申请权限或否决方向的权力。

**本地提示**随正常结果交接运行。程序根据已记录的实现和实测输入定位可疑对照。静态线索不能证明实际执行路径。修正受影响的判断，保留其他结论和权重。

**统一 Supervisor** 在托管的无人值守研究中默认启用。`inline` 和 `auto` 只控制主执行者能否委派工作。Supervisor 复用主执行者的 Claude 启动器或 Codex CLI，在独立临时目录冷启动，不续接主会话。`LEMVO_SUPERVISOR_MODE=off` 统一关闭，旧 `LEMVO_COLLEAGUE` 不再控制开关或改选提供方。

运行异常来自作业速度、重复阻塞与交接中长期未回答的研究问题。科研巡视会看新证据、对照矛盾和上轮交接保留的实现。首次具备证据时可巡视，常规巡视间隔至少三小时，等待和时钟本身不会启动模型。主执行者有具体疑点时，可在正常 `work-result.json` 里选填 `"supervisor_request": "两组评测使用的输入是否一致？"`。这条消息只提供问题，不能授予权限，不触发额外轮次。相同证据上改写求助不重复付费。若异常同时出现，问题合入同一份异常材料。

**异步巡视**。现有监控器在同一研究范围内跨轮累计主会话的活跃时间。累计三小时后，有工具活动或观测变化才检查是否值得复审。等待作业、等待用户、暂停和轮间空档不累加。源码或测量变化可以触发新的独立审阅，重复的相同材料不会反复付费。巡视与常规复盘共享一个 Supervisor、模型路线和调用记录，失败只记录尝试，不代表已经审阅。主会话继续独立运行。

**意见交付**。同步研究建议与异步巡视共用同一收件箱。主研究者直接从工作单收到建议，无需打开 Lens。`prepared` 表示已写入本次提示，成功结算后的 `work-settlement.json` 中 `supervisor_notice` 才确认实际送达。交付只证明材料进入了会话，是否采用看后续方案、代码和测量。Lens 负责从证据构思方法，可以用已核实的邻近机制挑战新方案。比较同一配对在不同种子上的反转时，优先寻找能区分竞争解释的预测。

轮内抵达的意见，Claude 在下个匹配的主会话工具钩子收到。托管 Codex 可在决策点使用派发中提供的 `research-colleague.py --notice --turn-dir <当前轮目录>` 一次，勿轮询。未读意见可随下一次相容派发补交。结算时按实际交付的意见标识确认，失败可以重试，改变指令或分支后不会沿用。`supervisor-clock.json` 记录计时，`supervisor-patrol.json` 记录巡视，`supervisor-notice.json` 记录当轮主动取件。交付与采纳分开记录。

一次巡视使用独立进程和干净上下文。模型可见目标、结果、工具活动分类和可用文件的索引，没有主研究者的对话或原始命令。它可选择一批源码行段和数值，程序只读取交接快照、引用的结果和本轮 `work-result.json` 中明确列出的可用源码。未结算的代码仅表示当前实现，不能证明它产生过某项结果。源码最多三万字符，没有命令执行权限。最多两次模型请求，只有数值时可直接一次完成。默认用当前主模型处理这些材料。`LEMVO_KEEP_TURN_SOURCE=0` 可关闭源码保留与读取。不会向另一个 CLI 类型转交代码。

`turns/<轮次>/supervisor-research.json` 记录巡视范围、用量和可用状态。旧的 `research-colleague.py --question` 是向同一位 Supervisor 请教的兼容入口。与自动咨询共用 `.lemvo-colleague` 的额度、预约和缓存，同一份材料不重复购买意见。模型失败时保留本地提示，下一步工作照常推进。

- **可选配对资料**可随 `artifact_refs` 或结果 JSON 提供 `contrast_pairs` 数组。每项包含 `comparison`、`expect`（`input_changed` 或 `input_equal`）、`left_input` 和 `right_input`。摘要用最终受试对象实际接收内容的 SHA-256，包含顺序和可见上下文，不放场景名、答案或实验组标识。可附 `left_target`、`right_target`、`right_decision` 和 `right_bonus`。顾问只看到分组统计。它们是实验报告提供的痕迹，不能单独证明实现正确。无需为没有配对问题的研究补造资料。
- **Lens 交接**优先让研究者独立构思。已有方法进入下一轮后可从本地调研资料补充一次相关对照。`lens-lookup.json` 区分已展示、无匹配和运行错误，`lens-display-*.json` 仍单独记录真正展示的材料。概览、摘要和标题按原始来源标示，不推定结论。

## 3.8.1 · 批量结果与轮内收割

多条作业服务于同一个决策时，可在控制器托管的项目中给这一波独立作业一个唯一批号，每个成员用各自的生产进程、作业 ID 和回执路径。注册分批启动的对照时同样适用。下面的 `T` 指当前模板目录。

```bash
python3 "$T/event-wait.py" register --root "$PWD" --pid "$PID" --job-id "$ID" \
  --done "$DONE" --result-file "$SCORES" --batch-id "$WAVE" --batch-size "$N"
```

单个包装脚本代跑多组实验时，注册命令加 `--children children.json`。文件是预期子任务的 JSON 数组，登记时保存快照。例如

```json
[{"run_id":"arm-a","done_file":"a/done.json","failed_file":"a/failed.json"},
 {"run_id":"arm-b","done_file":"b/done.json","attempt_id":"second"}]
```

每份子回执写入匹配的 `run_id`、已声明的 `attempt_id` 和明确的 `rc`、`exit_code` 或终态。所有成员确认成功且父任务成功才结清整批。摘要区分失败和未核实的成员，先查未核实的产物，保留已完成的组。未声明成员的旧作业沿用进程语义。`--batch-id` 只合并唤醒，不能替代子任务清单。

主研究者的 Lens 随当前研究问题选材。交接中的 `next_task.public_query` 可给出新的公开检索词。当前预测、实验操作和独立巡视提出的问题只在本地匹配，不作为自动联网查询。托管 Claude 在工作单注明时可通过 Write 将操作与预测写入 `turns/<轮次>/lens-draft.txt`。已启用的项目钩子只读取本轮成功写入的草稿，把本地质疑带回工具响应。原有工具权限保持不变。钩子关闭或不可用时，仍可用原命令，缺少材料时照常继续。

Supervisor 对照最初的研究目标、当前用户指导和实验证据，判断哪些发现改变了结论或下一步选择。研究者对贡献的描述只是当前理解。巡视会从本轮之前已成功结算并采纳的工作中抽取阶段性主张和局限，帮助识别研究范围是否发生变化。历史报告仍待核实，重复分析同一批样本不能增加独立证据的数量。

本地 Lens 和 Peers 优先围绕巡视者提出的问题检索。补充线索来自当前研究问题和方法假设。不同口径的指标只标明测量对象，避免跨口径计算增益。巡视者可以在选读代码时用 `lookup` 指定自己的机制或竞争解释，由本地 Lens 和 Peers 提供出处和片段。转向复盘、缺少同行对照或结论反转时也可带入这些材料。单次调用的分歧复盘在测量对象变化时查找对照，并按实际展示过的片段去重。不因文献变化增加巡视。选读结果随同一份巡视回执保存，文献线索与研究意见都允许被后续实验推翻。

科研复盘时，Supervisor 在原有独立会话里使用 Lens Discovery，从目标、实测和本地文献线索出发构思。如果已有具体备选，工作单的 `method_comparison` 会把它交给主研究者。Lens Evolution 将它与当前路线的改进方案放在一起，找出两者会在哪些条件下做出不同预测。主研究者可以保留、组合或否决方案。候选本身不生成执行蓝图，也不触发服从性检查。同一决定在成功交接后停止展示，重试可复用原建议。

重开题与切换方向分开处理。主研究者用 `next_task.kind="discovery"` 提出问题，Supervisor 科研复盘可选择相同入口。两者同时请求时，只开一次，以主研究者的问题为准。异步巡视的建议在实际送达并成功结算后生效，用户新指令、生效范围或所依据的证据改变时，重新判断。Discovery 可以保留并深化原方法。只有比较后决定更换主线时才执行 Pivot。

**一条路线受阻时，回到用户委托。** 如果卡住的是自选验证方案，保留它的证据和恢复条件。可在当前轮直接尝试授权范围内的另一种解法。需要重新选择问题时，让项目保持运行，在工作结果写入 `"next_task":{"kind":"discovery","blocked_on":"原路线需要哪些条件才能继续"}`。下一轮从原始目标和有效指导出发，带上已有结果和资产。可改换研究问题、数据或方法，也可保留有效部分。缺少确认性证据时仍须如实限定结论。用户指定的任务、暂停、权限、预算与安全约束继续生效，整个任务确实缺少人类决定时才使用 `WAITING_USER`。

轮中送达的结构化独立方法若还没有进入决策，下一次同范围、同证据的开放研究交接可以复用该建议，从原始目标比较可执行的路径。新证据、具体实验任务和用户指导优先。该比较不追加模型调用，不关闭方向，也不自动解除任何等待。

Discovery 在新会话中从原始目标、最新有效指导、正反实测和可复用资产重新构思。旧计划留在历史记录里。重开题不代表推翻所有旧结论，也不停止在跑作业。若原机制仍有价值，主研究者继续用 Lens Evolution 对照预测与结果，区分局部方法失效、测量不足与工程错误。

无人值守时，研究者可通过 `next_task.kind="paper-production"` 提议撰写整稿，在 `objective` 中说明核心贡献与支持证据。Supervisor 把提议与原始委托放在一起判断。若用户要的是新方法，解释一次失败可以帮助设计方法，却不足以单独交付这项委托。若用户要的是实证发现，直接评估证据能否支持该发现。用户明确要求写稿时按原请求处理。

若完成标志本身就是测量 JSON，省去 `--result-file`。串行包装脚本也可只在自身环境设置 `LEMVO_BATCH_ID` 和 `LEMVO_BATCH_SIZE`。批次仅改变唤醒时间。需要依赖前一步才能设计下一步、或彼此独立决策的作业按原方式单独登记。未注册的下一成员最多等 90 秒，最早待交成功回执最多等两小时（`LEMVO_BATCH_JOIN_SEC`、`LEMVO_BATCH_MAX_SEC`）。失败、更正、里程碑、其他就绪决策和用户指导可提前交付。大批次沿用单次 20 份回执上限。无独立工作时交回 waiting 并结束这一轮。控制器负责等待，保留活作业。

轮内已处理的新增结果，可用 `python3 "$T/event-wait.py" harvest --root "$PWD" --job-id A --job-id B` 一次领取。成功显式提交工作结果后确认所见的准确版本。查询状态、工具失败、进程退出、删除登记都不等于确认。等待时移除且已有成功结果的旧登记可随下一次有效事件一并交付，默认最长一小时（`LEMVO_LATE_JOIN_SEC`）。把对应等待参数设为 0 可取消等待。

把项目下的测量 JSON 路径列入 `artifact_refs`，由程序在轮次目录写入 `measurement-table.json`。支持 arms、pairs、metrics 和 result.metrics，保留字段路径和原始单位。下一轮仅摘取未变更的来源。也可用 `python3 "$T/research-brief.py" --table results.json` 直接读数。大文件、预测数组、未完成和已撤回的测量请回看原件。该表是数字索引，不给实验定胜负，不自动新增实验条目。

### 托管交付与旧账本

只有可信执行入口已核验的整批测量可以进入托管交付。计算结束后释放资源，控制器有权继续且处于空闲时再提交。`pending_commit` 仅说明等待交付。作业登记轮转后，候选仍保留在 `.lemvo-delivery/`。控制器不执行项目分析脚本，不会把授权拒绝当作重试许可。

已核验的 `logs/batches/<batch_uid>.jsonl` 与旧 `logs/experiments.jsonl` 合并读取。已入账批次只交付引用，勿在旧账本补抄。未托管的实验继续沿用原有记账方式。批次只在绑定的本机项目和原用户下可验证，复制项目文件不转移发布凭据。

可信后端可选择为新启动的配对评测接入 `job-events.py` 的 `PairedHandoff`。启动时从已有许可冻结项目、运行与尝试身份、输入版本、分片路径、样本全集和评测口径。成功回收生产进程、释放资源后，后端以原始退出码和分片 SHA-256 调用 `finish`。原作业内如有核验器，启动时锁定其版本，交付时一并传入同批核验摘要。尚未交包时发生中断，由原后端恢复同一次回调。不要再为这次尝试单独登记普通作业。

每份分片为 `results/` 下的 JSON，携带五项身份 `project_uid/run_uid/attempt_uid/run_id/job_id`、`input_version`、`status=completed` 与 `pairs` 数组。每项包含唯一字符串 `id` 和数值 `candidate`、`baseline`。当前支持至多 128 个文件、合计 16 MiB、10,000 对。控制器按同一 ID 和冻结样本全集计算配对差值及区间。差值为候选减基线，方向沿用原评估约定。输出示例见 `tests/batch_adapter_test.py` 的 `BackendExample`。原有 Shell 作业不会经此接口自动接管。

## 4.1.15 科研取材与下一步决策

主研究者和 Supervisor 可以在原有决策轮中对照最近已结算的研究投入与独立来源。账本增长、报告的来源总数和可逐一比对的来源分别展示。缺少可比标识时，新增来源保持未知。同源重复测量仍可用于有区分力的实验。

已有的独立科研巡视按交接引用读取本地 JSON 或 JSONL。支持带明确观察边界的动作序列、分组记录、成对区间和分层均值。表中 A1 等是本次读到的产物序号。区间统计和筛选出的反转只供探索。代码线索要求先前结算快照与结果报告的摘要一致，不能据此确认代码实际执行。超出读取范围、缺少依据或交接时内容已变，可省去附表并保留巡视意见。

交接复用现有信箱，数表最多 2050 字节，近期投入概览最多 650 字节。没有额外模型调用、固定诊断配额或自动转向。下一步可以把已观察到的简单行为作为同成本对手，比较继续分析和直接检验新机制分别能改变哪项决策。
