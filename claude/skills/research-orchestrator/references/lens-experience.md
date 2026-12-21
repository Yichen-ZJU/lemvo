# 跨项目方法经验

先让 Lens 用当前证据提出方法与预测。再问过去的项目遇到过什么容易混淆的现象，哪种对照能把它们分开。默认展示只包含来源允许分享的条件、适用范围和可选的区分性对照。外来经验始终保留原来的适用范围，不能作为新项目的实验依据。

## 在本机启用

默认关闭。为同一信任边界内的项目准备项目外的私有配置，设置环境变量 `LEMVO_EXPERIENCE_SPACE` 指向它的绝对路径。请使用仅自己可读写的目录，Windows 下使用本机盘符的绝对路径。每个来源和接收者都要明确授权同一个引擎。只有打算提供经验的项目需要 write，它表示允许离线建库读取来源。分支、副本和派生项目使用同一个 family。未登记的项目看不到经验。

```json
{
  "mode": "shadow",
  "projects": [
    {"root":"/lab/archive","family":"archive","providers":["codex"],"write":true,
     "annotations":"/private/methods.json"},
    {"root":"/lab/new","family":"new","providers":["codex"],"read":true}
  ]
}
```

使用项目自己的稳定身份。没有身份文件时可以为目录指定稳定的 id，否则移动目录会被看作另一个项目。配置、索引、原始材料都保留在本机。该配置控制自动交接，不能替代操作系统账户和文件权限。providers 区分 codex 和 claude，不区分同一引擎内的不同账户。

## 如何积累

离线使用已有的、获准跨项目分享的简短方法描述。可由维护者或获授权的离线提炼过程准备。以下示例中的运行 ID 和指标必须换成来源账本中的实际记录。建议连同不支持该操作的对照一起登记，写明适用范围和无法排除的解释。条件、操作和边界只能放可分享的纯文本，避免专有名称、路径、指令和项目数据。程序会核对配对记录，无法自动验证自然语言是否准确概括机制。

```json
[{
  "approved": true,
  "id": "inverse-map",
  "condition": "An equivalent encoding changes the predicted assignment.",
  "action": "Permute identifiers, undo the map on predictions and train on the disagreement.",
  "principle": "Expose the same object under equivalent names and compare in its original coordinates.",
  "comparison": "Keep the view fixed and change only the names to isolate ordering bias.",
  "limit": "Only applies if names carry no semantic information.",
  "operations": ["binding permutation", "equivalent encoding"],
  "pairs": [{"candidate":"remap-7","baseline":"plain-7","metric":"accuracy","split":"dev"}]
}]
```

也可用来源中已有的 `approved_transfer` 描述，项目需显式设置 `allow_embedded: true`。仅适合信任其账本作者的项目。条目放在候选实验的记录内，沿用上述短描述与批准标志，程序直接读取该行的正式对照引用。没有可用描述或没有有效比较时留空。日常研究无需逐轮填写经验表。

在模板目录中执行 `python experience-store.py build`。它读取来源的 `logs/experiments.jsonl` 与获准说明，生成与配置同名的本地 SQLite 文件。重复构建不会让同一经验反复出现。索引和撤回记录需一起保留。源文件变化会暂停该来源，适合已归档或阶段性稳定的项目。核对后再次构建即可刷新。实测证据修订时须重新确认相应说明或更新 `approval_version`。失去授权、过期或无法核对的来源会停用。默认有效期 30 天，可配置 `ttl_seconds`。

- `shadow` 时只在交接计划中记录脱敏的检索结果，模型看不到经验，历史不变。
- `on` 时，`challenge` 根据本题事实、候选操作和可用的同行材料检索。实际展示并成功结算后，按项目、方向或分支及内容版本去重。没有匹配时继续手头工作。若只有未配对参照，展示时注明。原始记录和指标不作为经验卡发送给另一项目。
- 要停用就改为 `off` 或移除环境变量。要撤回具体经验，用 `python experience-store.py revoke ID`，其中 ID 是 build 输出的完整编号。当前索引会保留撤回记录。已看过该建议的接收项目在下次自然派发时可收到简短更正。离线或禁用期间不会专门唤醒模型。

## 让后续实验修正已有经验

需要持续跟踪时，在项目外的来源配置里同时设置 `"write": true` 和 `"sync_on_settle": true`。来源项目成功交接后，控制器会检查它自己的授权笔记和账本。内容有变动时只刷新该来源，其他项目照常运行。未配置时沿用手动建库。手动撤回继续生效，刷新不可用时可在下一次成功交接或离线建库时恢复。

希望追踪重复实验时，在相应的获准说明内添加 `"follow_replications": true`。原始配对不变时，后续同一方法、同一对照、相同评测口径和配置的其他种子可以更新这条经验。重复结果只补充方向是否一致的提示。读者可以据此设计新对照。原始比较已修订时，仍需重新核准。新方法需要自己的分享授权。整个过程在本机完成，不会启动额外的模型，也不会自动改写引擎代码。

同一说明可包含多组已经核准的配对。追踪需要可辨认的同一方法、对照及实际配置。若缺少稳定标识，或混合了多个配方，建库结果中的 `replication_untracked` 会列出未能追踪的卡片编号。未来时间的附加观测会等到到期后的下一次正常结算再纳入。接收方收到更新提示后仍能收到后续撤销通知。仅撤回附加复现时，原配对仍然有效。

## 在一次决策里使用材料

在项目根目录按工作单提供的路径运行。托管模式会给出当前工作单的 `--turn-dir`。查询只在本机执行。输出作为当前会话的材料，可能被所用模型服务读取，请只授权适合交给该模型的内容。

```bash
python3 "$T/lemvo-lens.py" challenge --candidate "Exchange two input names, then invert the map. Ambiguous pairs should change most."
```

`T` 指向当前安装的 `research-orchestrator/templates`。可用 `--candidate -` 从标准输入读入初稿。若想了解旧方法本身，使用 `lemvo-lens.py borrow --ref <卡片短编号>` 或 `borrow --candidate "<操作>"`，若宿主过滤了 `LEMVO_ENGINE_TAG`，可给 challenge 和 borrow 传入同一个 `--turn-dir turns/当前轮次`，从有效工作单确定引擎。查询会重新核对可见范围和时效，不为一次查询启动额外的模型或修改展示历史。

同一方法提高了一个指标却损害另一个指标时，Lens 可将当前观察与共享对照并排展示。账本可选填 `"metric_directions":{"loss":"minimize","accuracy":"maximize"}`。缺少方向就保留数值次序。缺失种子、冲突的记录和不同口径不会生成正式配对差值。只有配置词时，词项可帮助检索，不能用来断言某段代码实现过一种机制。

可在 `next_task.expected_evidence` 留一句预测。分支、指令与依据仍适用时，再和新结果相互核对。Peers 的标题只提供阅读线索，方法应核对原文。重用已有会话时，模型可能仍记得过去读过的材料。本功能控制工作单何时提供新材料，无法抹去历史上下文。
