# 交稿工具与边界

只做本次交付需要的操作。下列是现有 `research-orchestrator/templates` 中可选工具的接口。以本机脚本 `--help` 为准。从目标项目根目录运行，选择正确的 Python 解释器和脚本绝对路径。先确认输出位置与既有文件。不要因缺少这些工具而中断写作。

## 会议、模板和声明

- 按目标年、会别、轨道和审稿阶段查官方 CFP、作者指南、匿名与 AI 政策。记录网址、检查日期和适用版本。未公布的事项保留未知。不要拿去年的规则替代今年。未指定目标时可先用现有项目版式。
- `paper-pipeline.py venues --domain ml --refresh` 可辅助查找。锁定会议时加 `--lock VENUE --year YEAR`。官方模板用 `fetch-template --venue VENUE --year YEAR --url OFFICIAL_ZIP --out NEW_DIR` 或本地 `--archive ZIP`，隔离解包。对照现有样式再决定是否需要迁移。
- 只记录实际使用的工具和环节，政策要求填表、附录或声明时按对应位置办理。未经确认不能代作者声称已人工审定、承担责任或完成提交。匿名检查包含作者、致谢、文件名、日志路径、仓库链接、PDF 属性和补充材料，按会议规则保留应有的正常引文。

## 数据与编译

- 有项目约定的 `logs/experiments.jsonl` 时，可用 `paper-pipeline.py build-tables --format both`。已有其他表时直接核对原表。相同运行有多条观测时引用具体 `observation_key`，保留模型、评测、版本与单位。有效的负结果即使标记 DISCARD 也可作对照。失败、撤回、数值不匹配和来源不明应分别处理。
- `paper-pipeline.py audit-manuscript DRAFT --bib BIB` 辅助检索运行、引用键、匿名和披露。正文、宏、图内数字与原始记录仍要交叉核实。审阅时注意某些命令会写入报告。
- 可信本地 TeX 项目可用 `paper-pipeline.py compile MAIN.tex --page-limit N` 或项目已有的安全本地方式，关闭 shell escape。查看日志和最终 PDF 的缺字、浮动、裁切、溢出、页数与交叉引用。只有源文件时如实说明未核验渲染。绝不把成功编译当成投稿成功。

## 同行比较与意见回流

- 仅需范例时优先官方公开论文。已有 `LEMVO_PEER_CATALOG_DIR` 时可用 `lemvo-peers.py status` 和 `compare-local "PUBLIC ENGLISH TOPIC" --venue VENUE --year YEAR` 辅助检索。只用公开主题词，区分标题初筛和已读正文。检查可用性与数据流向后再决定是否启用拓展检索。
- 只有作者明确要求并授权把这份完整 PDF 交给外部评审、政策允许、内部问题已检查且本机具备 `p-accept` 与用户配置的 `LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1`，才可调用 `lemvo-peers.py evaluate --candidate PAPER.pdf --venue VENUE --year YEAR`。环境变量不能代替本次授权。未授权时完成本地检查。若参考集不足、退出码 2 或缺少依赖，说明原因，避免反复发送或暗中切换协议。
- 已有报告可用 `paper-pipeline.py ingest-review REPORT --manuscript DRAFT --no-save` 先预览。核对参考集相关性、协议和盲审对称性。按事实答复、方法改动、实验缺口、行文修正整理具体意见。录用概率不作自动门槛。没有实质变化不重复定标。
- 仅在项目已使用这些接口且允许写入时，沿用 `.lemvo-review-history.json` 和 `work-result.json` 的 `review_responses`，或 `respond-review FINGERPRINT --note "REASON"`。区分已展示、已回复、计划和实际解决。按需用 `--disposition addressed|declined`、`--reopen` 和 `--evidence-id ID`。有效 ID 仅证明测量存在，仍需核实是否回答质疑。撤回的证据和升级的意见需重新检查。

## 意见交接

只读时向作者报告即可。需要交给控制器且允许写入时，沿用现有评审报告。可直接使用下列 Markdown 表头，或 JSON 的 `critiques` 数组。只列实际发现，把可选扩展与缺陷分开。示例仅解释字段。

| Severity | Finding | Claim | Suggested fix | Bucket |
| --- | --- | --- | --- | --- |
| MAJOR | 表 2 混用了整批与单条请求 | 单条请求延迟降低 | 按原始日志统一单位，更新摘要和图注 | writing_fix |

`Bucket` 可选。事实误读用 `factual_reply`，表述问题用 `writing_fix`，缺少能改变结论的实测用 `experiment_gap`，实际设计问题用 `method_change`。分类只帮助理解。先用 `ingest-review REPORT --manuscript DRAFT --no-save` 看解析结果，写入时去掉 `--no-save`。没有识别到条目时，回看原文，不把空列表当作审稿通过。

看到“再加一个测试集”时先核对论文是否声称跨域泛化。若核心是单域内的一项成本比较，可以给出这个理由并标 `declined`，不算作完成实验。若确实承诺泛化，正面处理已有反例，缺少证据的承诺要么补证，要么准确改写并说明。已登记的任务、用户要求与有效的负结果不能借此抹去。
