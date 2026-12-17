---
name: creative-thinking-for-research
description: Unblocking and premise-reframing toolkit for CS/AI research when stuck in local parameter tweaks or tunnel vision. Applies constraint analysis, representational shifts, structural analogy, inversion, and dialectical synthesis grounded in concrete method changes.
version: 2.0.0
author: Orchestra Research / Lemvo
license: MIT
tags: [Creative Thinking, Reframing, Analogical Reasoning, Constraint Manipulation, Research Unblocking]
dependencies: []
---

# Creative Thinking for Research

> **定位（与 Brainstorming / Lemvo Lens 分工）**：当你**已有明确方向或方法，却总在调同一个量、反复微调没有实质突破、或陷入领域思维定势**时使用本工具箱。若是从零选题、基于论文发散或做提案收敛，用 `brainstorming-research-ideas`；托管自动循环直接由 **Lemvo Lens** 驱动，不重复加载本文件。

先读 [neighbor-to-method.md](../shared-references/neighbor-to-method.md) 与 [paper-to-method.md](../shared-references/paper-to-method.md)：任何认知跃迁最终都必须落实成**真实的输入、监督信号、表示、算子、信用分配或推理决策改动**，而不是换个概念名或写一篇哲学比喻。按当下卡点只挑 **1–2 个最对症的操作**即可，绝不要求跑完全部五个。

## 1. 硬 / 软 / 隐含约束拆解（Constraint Manipulation）

列出现有做法依赖的 3–6 条约束，并区分三类：
- **硬约束（Hard）**：物理或逻辑必然（例如显存硬上限、不可窃取 test 标签）。
- **软约束（Soft）**：领域惯例或历史遗留（例如固定步长、单轮前向、必须人工标注）。
- **隐含约束（Hidden）**：从未明说却一直默认的前提（例如“局部教师总比学生可靠”“所有样本必须共用同一套参数/规则”）。

**操作**：挑出一条软约束或隐含约束，问：**去掉它、放宽它、或者把它改成条件化动态选择，会出现什么新算法？**

## 2. 问题重表征与形式化切换（Representational Shift）

把问题从“怎么把当前算法调得更好”切换成“我们有没有用错问题表达”：

| 切换维度 | 常见切法 | 对应代码/建模落点 |
|---|---|---|
| **换目标** | 把间接代理/惩罚改成直接优化最终受限行为 | 改 loss / reward 定义或信用分配 |
| **换形式化** | 离散启发式 → 连续松弛、图/谱问题或摊销预测 | 换求解器、可微参数化或预测头 |
| **换粒度** | 整句/整样本统一处理 → token / span / 视觉区域级自适应 | 改 mask、路由或权重作用粒度 |
| **换主体** | “模型怎么硬学” → “数据/教师/检索器怎么按需供给信息” | 改采样、重标注、教师选择或输入视图 |
| **换时间尺度** | 在线盲目搜索 → 离线摊销；或静态训练 → 推理时自适应 | 改推理步序、缓存或测试时更新 |
| **正逆互换** | 前向硬猜 → 从可观测结果反推潜变量/纠偏信号 | 构造反事实或逆向监督路径 |

## 3. 结构映射类比（Structural Analogy）

防止伪类比（如只看字面“像大脑/像进化”），只接受**因果与算子结构同构**的迁移：
1. 剥掉本领域术语，用纯因果关系写清瓶颈（例如：“系统必须在噪声观测下动态估计局部信号可靠性，并在局部冲突时回退全局先验”）。
2. 在同域近邻或他域中寻找解决同构困难的成熟机制（必要时用 `lemvo-lens.py collide --anomaly "<public english structure>"` 辅助检索）。
3. 核对三问：**源机制的因果关系能否 1:1 映射到目标张量/梯度？它给出什么可证伪的新预测？源域里让它生效的前提在目标域是否成立？** 机制契合度永远高于领域距离。

## 4. 否定、反转与 TRIZ 算子（Negation & Inversion）

把本领域“人尽皆知”的一条前提直接取反，或套用工程算子重构系统：
- **反转（Inversion）**：反转因果或信息供给方（例如：不再假设教师纠正学生，而是用学生的全局一致性识别并纠偏局部教师的错误）。
- **分割 / 合并（Segmentation / Merging）**：把混在一起的异质子任务按可观测信号路由拆分，或把脱节的两阶段合并端到端优化。
- **动态化（Dynamization）**：把静态超参、固定干预时机或固定锚定强度变成由当前状态/不确定性驱动的条件化决策。
- **包容错误（Error-embracing）**：不强求每步绝对正确，改为允许低成本试错再高效验证修正（如投机解码）。

## 5. Janusian 辩证综合（Holding Contradictions）

当实验暴露出看似二选一的拉锯（如空间推理 vs 物体存在、精度 vs 延迟、局部细节 vs 全局一致性）时，**先别急着加权折中调 λ**，同时握住 A 与 B 追问：
- 这个矛盾究竟是物理下界，还是当前统一参数化/单一路线造成的假对立？
- 能否构造一种新表示、条件路由或解耦结构，让 A 与 B 在各自需要的状态下同时成立？

## 6. 落成可比较改动（防空转）

- 按卡点选完 1 个操作后，立刻对照 [paper-to-method.md](../shared-references/paper-to-method.md) 写出：**保留什么父实现 → 具体改哪一步运算/信息流/梯度 → 代入高低值检查方向有没有写反 → 与保留父版本的首个直接比较**。
- 改坏不抹掉有效父版本；简单改动若抓住真结构同样有价值，不强求复杂化或预先承诺固定涨分；没有可信下一改时诚实暂存。
- 遵守 `.lemvo-mode`：`guided` 下与用户共同挑选破局方向；`unattended`（授权范围内）自主选定结构契合度最高的方案并直接落地验证。
