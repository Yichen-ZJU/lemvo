---
name: brainstorming-research-ideas
description: Interactive problem discovery, seed-paper expansion, and proposal structuring for CS/AI research. Use when choosing what is worth studying in a new direction, expanding a seed paper into implementable methods, or sharpening a vague idea into a testable proposal.
version: 2.0.0
author: Orchestra Research / Lemvo
license: MIT
tags: [Research Ideation, Problem Discovery, Seed Paper Expansion, Proposal Structuring]
dependencies: []
---

# Research Idea Brainstorming

> **定位（与 Lemvo Lens / Creative Thinking 分工）**：本技能面向**独立或半自动对话中的选题、从论文发散与提案收敛**。若已有明确方向但陷入局部调参、需要打破隐含前提，改用 `creative-thinking-for-research`；托管自动研究循环直接由 **Lemvo Lens**（`Discovery` / `Evolution`）驱动，无需重复加载本文件。

## 1. 起步入口：先摸清真实问题与近邻机制

- **基于一篇种子论文发散**：先读 [paper-to-method.md](../shared-references/paper-to-method.md) 与 [neighbor-to-method.md](../shared-references/neighbor-to-method.md)。把原方法还原成 `输入 → 监督/反馈 → 表示 → 核心操作 → 训练/决策 → 输出`，从实际操作与当前条件差异展开新方法，不要只总结 limitations 或换名词。单独发散请求不新建战役、不追问运行模式、不擅自启动训练。
- **空白方向或需要广泛摸底**：用公开英文学术词主动做两跳检索（离线可用本地资产，绝不构成一票否决）：
  - `lemvo-lens.py scout "<public english topic>" --brief --peers 5 --save literature/scout-initial.md`（联合近期论文、机制卡与本地已录用同行目录 Lemvo Peers）；
  - 需要补全某领域核心问题与高频机制时，再读 `lemvo-lens.py domains --q "<topic>"` → `domain <domain_id> --limit 15`；
  - 对最接近的 2–3 篇方法，用 `paper-search.py read <arxiv_id> --mode full` 核对真实算子、适用条件和 `Why hard / Prior attempts`，不凭标题脑补。
- **已有明确可行改法或复现委托**：直接进入实现与对照实验，不强行头脑风暴。

## 2. 构思视角（按需自由组合，不逐项打卡）

结合 InsightPro 的开放研究视角按需展开候选（允许组合、跳过或超越）：
- **机制互补（G01）**：组合能互补消除同一瓶颈的操作，说明两者如何交互并产生独立价值，而非“没人拼过 A+B”。
- **跨域迁移（G02）**：借用解决同构困难的他域机制，说明源域前提哪些仍成立、哪些需适配。
- **重审前提（G03）**：挑战默认假设、问题表述或约束，看放宽或替换后出现什么新方法。
- **异常重归因（G04）**：从反常现象、矛盾证据或失败边界出发定位真实成因并构造改进。
- **扩展边界（G05）**：改变作用单元、表示方式或适用范围，使方法跨越原有能力边界。
- **自由探索（G06）**：直接从最值得解的核心问题或未解现象构造方案。

简单有效且直击瓶颈的增量同样是合法起点；近邻重合用于复用父实现和明确 `delta`，绝不因近邻存在直接否定方向。

## 3. 本技能专长：选题过滤与提案收敛

产出候选后，用下面四把标尺把模糊想法打磨成可验证提案（按任务规模裁剪，局部改法保留 1 个最佳候选即可，不设 10–20 个候选配额）：

### A. Problem-First vs. Solution-First 校验
- **Problem-First（痛点 → 方法）**：具体瓶颈/失败条件是什么？谁受影响？当前最强近邻在目标条件下为何仍未解决？
- **Solution-First（新技术 → 问题）**：这项能力具体解了哪个真实问题，在质量、效率、可靠性或可理解性上带来什么增量？（纯复现可作基线，不冒充新方法贡献。）

### B. 失败与边界探测（Boundary Probing）
挑出当前代表方法在评测中隐含的假设（分布外、规模极端、组合泛化、对抗/噪声、成本预算），指出它在何处失效、为何失效，把失效条件直接转成新方法或对照的切入点。

### C. 极简核检验（The Simplicity Test）
把复杂 SOTA 剥离到最简核心（1 个关键改动），先问：**在公平预算与同等调参下，朴素/最简版到底差在哪里？**
- 差距很小 → 简洁与根因定位本身就是强贡献；
- 差距很大 → 明确复杂性买到了什么，避免无意义堆模块。

### D. 两句话清晰陈述 + 最强反驳预演
> **问题**：[领域]在[具体条件]下面临[具体瓶颈]，导致[真实后果]。
> **方案**：我们通过[具体机制/代码操作]改变[输入/监督/表示/决策]，之所以有效是因为[核心机理]。

说不清问题 → 回到 A；说不清机理 → 回到 C 简化；同时预写审稿人最可能提出的第一个质疑及应对对照。

## 4. 落成可执行候选（机制 → 代码交接）

复用 [grounded-ideation.md](../shared-references/grounded-ideation.md) 与 [paper-to-method.md](../shared-references/paper-to-method.md) 的现有交接方式（简短任务两三句即可，不强填表单）：
1. **继承与差异**：父方法/近邻的实际操作、代码或节式定位，以及明确 `delta`（未查清标暂定）。
2. **具体改动**：改了哪段信息流、损失/监督、表示、算子或推理决策；拟新增接口标“待适配”。
3. **首项公平比较**：与直接父方法或朴素版本在同口径数据与指标上的区分性比较，以及什么结果会让你保留、修订或暂存。
4. **备选留痕（按需）**：多条实质不同的路线可用 `research-strategy.py direction-add --public-query "<public english terms>"` 登记备选，暂存的候选写明理由与重开条件。

## 5. 运行模式遵守（`.lemvo-mode`）

- **`guided`**：围绕上述关键判断点与用户协作收敛，由用户定夺路线。
- **`unattended`（已授权范围与预算内）**：自主读取现有材料、标记暂定假设、选定最高价值的可执行候选并直接交接实施，仅遇真实权限/安全/有效性缺口时集中提问。
