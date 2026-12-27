---
name: paper-writing
description: Write or revise manuscript prose, a research report, a section, captions or LaTeX from research materials. Use for 论文正文、摘要、方法与实验写作、按已有主线成稿、论文润色和压缩. Follow the project's narrative and verify source-backed statements. For pipeline coordination use paper-production.
metadata:
  argument-hint: "<topic, manuscript or section>"
---

# Paper Writing

把作者要传达的发现写成读者能直接阅读的稿件。要正文就交正文。沿用原稿语言、术语、文献键、符号、模板和作者明确的风格。优先采用作者给的好句子与具体观察。

## 先限定要写什么

- **纯润色、压缩、翻译、改一段**　保持原意、数字、比较关系、公式与引用。只处理指定范围。发现事实疑点时在允许的范围内提示，不自行另立主张、建计划、跑实验或重构整篇。
- **写新章节或接着改稿**　读相邻章节、相关源材料和已有 `outputs/.plans/<slug>.md`。引言由 `intro-drafter` 的现有成果接续或按需协助。已有自然结构就沿用。独立写一节不需要先产出全稿提纲。
- **整稿或核心重写**　按用户指定、计划明确记载的维护者、稿型默认的顺序决定叙事入口。算法方法稿默认 `paper-story`，其他稿型可用 `paper-narrative`。计划存在且仍有效就按其写，不重复选线。缺少计划时先从原始材料提炼核心问题、设计、证据范围和章节关系。沿用现有标识，只在允许的共享计划内补充写作与核验内容。接到 `paper-production` 的任务直接完成本阶段。

## 把发现写清楚

先写能检验中心承诺的段落，再让摘要、标题和结尾反映同一个结论。按稿件需要组织动机、相关工作、方法或构造、结果、局限和意义。短稿允许合并。具体写法见 [算法论文的段落与改稿](references/sections.md)。

- 让每段推进一个判断。用前句留下的对象承接下句，先写清操作，再决定是否值得命名。读完后倒看段意，删掉重复背景与只报工作量的总结。
- 讲对比时把读者真正会选择的方案写进句子。条件、度量、代价放在会影响判断的位置。该肯定的结果直接写。“在相同负载下减少了等待时间”比“我们初步探索了潜在的优化空间”更准确。原因仍有争议就只修正归因。反例能改变读者选择时，把它写在对应结论旁。未能区分的解释保持为解释，避免句句自我辩护。
- 有作者风格档案 `outputs/style-profile-<author>.md` 时当作软约束。需要时借用 `research-paper-writing` 的对应章节建议或 `anti-defensive-writing` 的表达原则。保留改变结论的边界和反例，避免强套章节、首图和句数。

## 写完换个方向核对

从每项关键主张追到可定位的原文、实验记录、表格、配置或证明。逐项复算差值、相对变化、分母、单位和舍入。核对主图、摘要、引言、实验和结尾有没有换了版本或比较对象。处理数字冲突、引用或材料不足时读 [核验与交付](references/verification.md)。

计划、未核验项、评审记录和删改说明放在稿外，除非用户明确要带批注的草稿。只在有权写文件时落盘。已有项目就在指定稿源中修改。新稿优先使用目标模板或用户指定格式，未指定时用 `papers/<slug>.md`。不要在 LaTeX 工程旁再造一份竞稿。只要聊天正文则不另存副本。
