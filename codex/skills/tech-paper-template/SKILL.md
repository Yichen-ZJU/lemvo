---
name: tech-paper-template
description: Organize raw facts for a technical paper or a research meeting. Build a thinking table, check design dependencies and isolate what changed in the actual method or problem setting. Use for 技术素材整理、思考表、技术骨架、方法分解、组会梳理. For deciding the central argument of an ML methods paper use paper-story.
license: CC-BY-4.0
---

# Tech Paper Template

把分散的技术材料还原成作者可以检查的设计。可以独立交付方法骨架，也可以给 `paper-story` 提供事实。若原材料已经说清楚相对谁、改哪一步、有哪些结果，就沿用它。不要为了调用此技能重新填表。

## 按作者的问题选择深度

- **只有想法**　先写清决策发生在什么时候、当时能用什么信息、一个廉价检查能否排除基本障碍。给组会可讲的问题和不同结果下的处理。尚未测试的收益保留为预期。
- **有实现或结果**　把运行记录、配置覆盖和实际分支对齐。拿一个样本或一次更新，对照最近方法走一遍。明确复用、改动、配套实现与未启用部分。多种配置不能互相代替。没有实现时以伪代码或作者材料为限。
- **有草稿或计划**　只补影响结论的缺口。需要判断新设定、新方法、跨域迁移和测量贡献的侧重时，读 [如何定位](references/paper-types.md)。

## 交付可以继续写的素材

1. 用具体动词描述改变的操作或定义，以及读者为什么关心。若缺少文献，不把一个顺手想到的替代方案称作已有方法。
2. 按实际依赖整理关键选择。一个约束可以需要多个设计，一个设计也可能同时改变成本和质量。公共组件给出来源与必要接口，避免把每个实现细节升为贡献。
3. 把要解释的差别放在适当的比较条件下。区分已测整体结果、支持单项作用的对照和作者的解释。指出最能改变下一步的疑点。若用户需要方法提纲，按理解依赖排列小节，给每节要回答的问题和可写的主题句。

用户要表或材料很乱时读 [可裁剪的思考表](references/thinking-template.md)。论证有跳步时读 [技术核对](references/consistency-checks.md)。要看填好的不同情境，读 [工作示例](references/worked-examples.md)。

独立使用时直接交付所需表格、方法骨架或建议。已在 `paper-production` 中时把事实、来源和影响主张的疑点交还当前叙事负责人。不要另起主线、重写已有计划或代写尚未委托的引言。
