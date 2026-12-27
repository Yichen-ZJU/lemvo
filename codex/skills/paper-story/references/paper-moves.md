# 算法方法论文的真实对照

选择与当前稿件困难相近的一组。每例分开看“作者实际做了什么”和“我能借哪一步”。奖项仅帮助找文章。不要移植他人的结果、优先权或措辞。链接分别指向会议与本次阅读的正文版本。

## 同一个任务，为何是两篇不同的论文

**缓存要比较什么？** 两篇 CVPR 2026 Oral 都加速扩散推理。

- [SeaCache](https://cvpr.thecvf.com/virtual/2026/oral/40353) 质疑原始距离里混杂了内容和噪声。[图 1–2](https://arxiv.org/pdf/2602.18993v2#page=1)从去噪过程的频谱变化切入，先用能看到输出的理想化实验验证信号有用，再在图 3 说明实际如何用输入特征决策。图 8–9 换度量、换缓存框架。
- [SenCache](https://cvpr.thecvf.com/virtual/2026/oral/40360) 关注输入变化会引起多大输出误差。[图 2–3](https://arxiv.org/pdf/2602.24208v2#page=4)分解网络对潜变量和时间步的敏感性，转为逐样本复用判据。表 3 改变误差容忍度，展示计算量和保真度的取舍。

两篇都可以写成“自适应缓存提升效率”，这样会丢掉最有价值的差别。一篇改变测量变化的信号，另一篇估计变化造成的后果。若两个方法共享同一句动机，把各自需要证明的那一句写出来。

## 方法很简单，如何让人看到贡献

- [The Flexibility Trap · ICML 2026 Outstanding Paper](https://icml.cc/virtual/2026/oral/71086)。[图 1](https://arxiv.org/pdf/2601.15165v4#page=2)把限制生成顺序后的 Pass@k 现象和 JustGRPO 收益并排预览。§3 检查解空间覆盖与不确定性，[表 2、图 8](https://arxiv.org/pdf/2601.15165v4#page=9)分别回答配置对齐后收益是否还在、训练简化后能否并行解码。删步骤的论文要回收读者担心失去的能力。
- [Gated Attention · NeurIPS 2025 Best Paper](https://blog.neurips.cc/2025/11/26/announcing-the-neurips-2025-best-paper-awards/)。[图 1](https://arxiv.org/pdf/2505.06708v1#page=2)在一幅图里给出候选插入位置、不同位置效果与训练稳定性。表 1 筛选设计，表 3–4 再研究非线性和稀疏性。允许好配方先出现，机制分析随后解释它。
- [CCQ · EMNLP 2026 Best Paper](https://2026.emnlp.org/program/awards_papers/)。[§3.1–3.2](https://aclanthology.org/2026.emnlp-main.1153.pdf#page=2)把写入状态与读取状态拆开，指出检索目标被干扰项稀释，从而引出查询侧修正。图 1 检查几何差异，表 3–4 检验检索与长文本任务。改一行操作也可以用“改哪里、为什么这里”组织全文。

## 模块很多，如何让读者记住同一件事

- [WeDLM · ICML 2026 Oral](https://icml.cc/virtual/2026/oral/71142)。[§3](https://arxiv.org/pdf/2512.22737v1#page=5)追问一次并行预测的 token 中，有多少能成为可复用前缀。图 2 解释物理重排怎样保留逻辑位置，图 3 解释流式提交，§6.4 回到实测速率。用同一个可观察瓶颈串起训练和推理。

  同一材料可试两种开场。以下为改写练习。对模型设计读者，问“已知词在空缺右侧，因果注意力怎样让空缺看到它？”先画逻辑顺序与物理顺序。对部署读者，问“一次预测四个词，下一步能少算几个？”先画并行度相同但能提交的前缀不同的示意轨迹，再用同部署条件的计时作答。有实测时，第二问能串起训练与推理，第一问解释方案为何可行。只有构造时先讲第一问。
- [Mamba-3 · ICLR 2026 Oral](https://iclr.cc/virtual/2026/oral/10010353)。[§3](https://arxiv.org/pdf/2603.15569v1#page=4)从推理需求出发，分别推进递推形式、复值状态与多输入多输出，至图 2 才合成整体架构。表 5、§4.3 分担建模消融和效率权衡。各部分可以有不同动机，共同服务一个设计目标。
- [Nemotron-Cascade · NeurIPS 2026 Best Paper](https://neurips.cc/virtual/2026/oral/155023)。[图 1 与 §2](https://arxiv.org/pdf/2512.13607v2#page=4)先展示跨训练阶段的编码任务轨迹和总体结果，再讲训练细节。轨迹引出“后一个阶段会损害此前能力吗”，独立归因仍需对照。

## 表示一换，后面的设计为什么要跟着变

- [D4RT · CVPR 2026 Best Paper](https://cvpr.thecvf.com/Conferences/2026/News/Best_Papers)。[图 2](https://arxiv.org/pdf/2512.08924v2#page=2)先让读者看懂如何查询一个点在另一个时刻和相机坐标系中的位置。[表 1](https://arxiv.org/pdf/2512.08924v2#page=3)改变固定和遍历的参数，得到跟踪、深度等不同任务。相机参数仍需要额外几何计算。要讲统一性，先让读者从同一接口亲手推出两种用法。
- [HKTex · ECCV 2026 Best Paper](https://eccv.ecva.net/virtual/2026/awards_detail)。[§4](https://arxiv.org/pdf/2609.07557v1#page=5)直接在曲面上定义纹理，后面的移动与增密也得服从曲面几何。[图 4](https://arxiv.org/pdf/2609.07557v1#page=13)把图像放在两个三角形上，直观展示粗网格能承载的细节。表 1–2 与正文同时交代存储收益和求值开销。多个设计可以是同一表示变化带来的后果。

## 实验怎样接住动机

- [PhaseLoRA · NeurIPS 2026 Oral](https://neurips.cc/virtual/2026/oral/151018)。同一机械臂动作中，接近物体和精细放置需要不同控制。把这种差别变成随阶段变化的低秩更新。[表 3、图 3](https://arxiv.org/pdf/2608.15285v1#page=9)分别检验随机描述符、只调强度的替代方案，并观察更新方向。把消融写成对一个更简单解释的回答。
- [ExComm · NeurIPS 2026 Oral](https://neurips.cc/virtual/2026/oral/154320)。[表 1](https://arxiv.org/pdf/2605.22102v2#page=4)用并行轨迹的冲突说明为何值得在探索中纠错。表 2 看任务分数，表 3 看中途错误恢复，表 5–6 与图 2 追问其他沟通方式、组件和成本。若声称改善某个中间过程，就找该过程本身的证据。
- [ACORN · NeurIPS 2026 Best Paper](https://neurips.cc/virtual/2026/oral/181156)。把“哪些标签最值得复核”定义为对生态推断的信息增益。[表 1、图 3](https://arxiv.org/pdf/2609.25657v2#page=8)分别给达到一致性阈值的复核量、随预算变化的曲线。改变优化目标时，结果也要按使用者要做的决定衡量。

**再问一种更简单的实现。** [ChordEdit · CVPR 2026 Best Student Paper Honorable Mention](https://cvpr.thecvf.com/Conferences/2026/News/Best_Papers) 在[表 2](https://arxiv.org/pdf/2602.19083v2#page=8)拆分传输和细化。另一组作者的[复现预印本，表 4 与 §4](https://arxiv.org/pdf/2606.14042v1#page=7)把默认配置代回公式，试了直接前移采样时刻的简化版。该复现实验中保真和语义指标各有取舍。这里可借鉴的是如何想到对照，不能把跨论文的数值拼成一次实验，也不能凭这组结果认定两种方法等价。

## 从开篇到结尾，到底保留哪一件事

下表是对写法的解读。每行回到开篇提出的具体判断，沿正文找到作答所需的证据和结尾的范围。把自己的主张代进去试读，保留真正有用的那一步。

| 若你也卡在这里 | 开篇让人想追问什么 | 结尾靠什么回答，哪些地方不能照搬 |
|---|---|---|
| 只动了一个门 | [Gated Attention 开篇](https://arxiv.org/pdf/2505.06708v1#page=1)承认门控已有很长历史，把问题缩到标准注意力内部的位置与方式。 | [结尾](https://arxiv.org/pdf/2505.06708v1#page=9)从变体比较收束到具体放置位置和性质。只有一个变体时，可以讲它带来的收益，不能声称最好的位置。 |
| 去掉了常被看好的自由度 | [JustGRPO 开篇](https://arxiv.org/pdf/2601.15165v4#page=1)让生成顺序的自由和解空间的覆盖形成一个可检验的问题。 | [结尾](https://arxiv.org/pdf/2601.15165v4#page=11)回到所研究的推理任务和较简单的训练方案。[并行解码检验](https://arxiv.org/pdf/2601.15165v4#page=9)保护的是推理能力。不能把训练约束写成推理时也只用一种顺序。 |
| 许多任务像一摞孤立结果 | [D4RT 开篇](https://arxiv.org/pdf/2512.08924v2#page=1)把重建整个动态场景的任务换成按需查一个点。 | [结尾](https://arxiv.org/pdf/2512.08924v2#page=8)回到独立查询和按请求点数扩展的代价。若只共享骨干、各任务仍有独立解码器，就不能照搬这一层统一性。 |
| 几个改动确实各有贡献 | [Mamba-3 开篇](https://arxiv.org/pdf/2603.15569v1#page=1)用推理需求定方向，保留不同的建模动机。 | [结尾](https://arxiv.org/pdf/2603.15569v1#page=18)分开 SISO 与 MIMO 的建模和效率结论，说明后者的训练成本。不要把不同配置的最好值拼成同一个方法的表现。 |
| 机制解释容易说过头 | [PhaseLoRA 开篇](https://arxiv.org/pdf/2608.15285v1#page=1)找到同一次执行中控制需求变化的时刻。 | [结尾](https://arxiv.org/pdf/2608.15285v1#page=10)区分描述符的作用、真实台面实验与适用范围。若只画出了描述符曲线，不能跳到更新方向改善了性能。 |

## 找新的同题参照

已有样本可直接搜 [索引](method-cases.tsv)。使用可用的 Python 3 解释器，在技能目录用 `python scripts/find_cases.py --help` 查看分类。默认最多显示六条，不按质量打分。加 `--details` 返回关键对照、图号、页码以及原文与会议链接。没有解释器时直接读表，或在 PowerShell 中用 `Import-Csv -LiteralPath references/method-cases.tsv -Delimiter ([char]9) -Encoding UTF8` 筛选。

- 同一个任务如何分出不同动机，试 `python scripts/find_cases.py --oral --venue CVPR 缓存 --details`。
- 多个设计怎样共用一个目标，试 `python scripts/find_cases.py --move 串联设计 --oral`。
- 只找主奖 Best Paper，试 `python scripts/find_cases.py --award best --limit 0`。学生奖、Outstanding 和提名分别用 `student`、`outstanding`、`mention`。只在有官方 Oral 日程记录时才标 Oral。

用户要求新近范例或现有例子不适配时，按“同一技术问题＋不同设计选择”或“相同改动＋不同证据”选相近论文。用官方奖项页或 Oral 日程确认身份，检查正文的动机转折、关键操作、最能辨别的对照和结尾，注明版本。只读到摘要时仅谈定位。用公开主题检索，不外发未公开稿件。最终说明借了哪种论证方式、哪一步因本项目证据不同不能照搬。
