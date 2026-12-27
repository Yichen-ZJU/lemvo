<a id="lemvo"></a>
<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong> &nbsp;·&nbsp; <a href="README.ja.md">日本語</a> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh"><picture><source media="(prefers-reduced-motion: reduce)" srcset="assets/lemvo-zh-still.svg"><img src="assets/lemvo-zh.svg" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></picture></a></p>

<p align="center"><a href="#quickstart">开始使用</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=zh#walkthrough">研究案例 ↗</a> &nbsp;·&nbsp; <a href="#research-tools">构思方法</a> &nbsp;·&nbsp; <a href="#run-modes">运行模式</a> &nbsp;·&nbsp; <a href="docs/USAGE.zh-CN.md">使用教程</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=zh">官网 ↗</a> &nbsp;·&nbsp; <a href="#wechat">微信用户群</a></p>

**Lemvo 4.1 是运行在 Claude Code 和 Codex CLI 里的科研助手。** 给它一个问题、一篇论文，或一组没跑完的实验。内循环写代码、跑对照，外循环用新结果重新判断，哪种解释还站得住，下一步该改什么。

[体验科研自演进](https://yichen-zju.github.io/lemvo/?lang=zh#evolution) · [从零开始](docs/USAGE.zh-CN.md#first-project) · [启用跨项目经验](docs/USAGE.zh-CN.md#lens-4) · [处理评审意见](docs/USAGE.zh-CN.md#paper-feedback) · [更新记录](CHANGELOG.md)

## 科研自演进，让这次发现启发下一个课题

**一组图像实验，怎样改变下一次声音实验？** 假设同一只鸟从雪地换到树林，识别模型就改了答案。这组对照留下了一个值得带走的问题。保持识别对象不变，只换背景，模型还能认对吗？

研究鸟鸣时，**Lens** 可以从[获准共享的经验](codex/skills/research-orchestrator/references/lens-experience.md)中借用这个思路，把同一段鸟鸣分别混入风声和雨声。**Peers** 帮助找到可比的同行方法，**Orchestrator** 根据实验结果决定下一步。若判断随背景改变，就试着训练模型在不同背景下给出一致的答案。若判断稳定，就换两种相似的鸟鸣，检验模型能否听出差别。

[切换结果，看看下一项实验怎样变化 ↗](https://yichen-zju.github.io/lemvo/?lang=zh#evolution)　这是研究设计示意。跨项目经验默认关闭，开启后仅检索获准共享的内容。

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## 实验结束了，下一步怎么选？

**[Orchestrator](codex/skills/research-orchestrator/SKILL.md) 协调两层循环。** 它把研究目标、现有实现和可比较的结果交给下一轮。研究者可以沿用原方案，也可以借助 Lens 换一个前提，设计能区分两种解释的实验。

| 研究问题 | 第一组对照 | 结果怎样改变下一步 |
|---|---|---|
| [经过后训练，模型更会看图了吗？](https://yichen-zju.github.io/lemvo/?lang=zh#post-training) | 用同一批题分别测看图和盲答，比较训练前后的变化。 | 如果盲答也提高了，就固定问题、只改变图中决定答案的细节，检查模型会不会跟着改答案。 |
| [Visual OPD 提高了推理质量，还是让学生更早答完？](https://yichen-zju.github.io/lemvo/?lang=zh#visual-opd) | 统一生成预算，分别观察答完率、整体准确率与双方均答完时的表现。 | 如果主要变化来自答完率，就把教师的停止信号与内容反馈分开训练，检验两者各自的作用。 |

以上是研究设计示意。想在 CPU 上亲手跑一遍双循环，可以用[手写数字模糊实验](demonstration/README.zh-CN.md)，对照[实验代码](demonstration/example/outer_trial.py)和[原始结果](demonstration/example/results.json)。

<details>
<summary><strong>查看手写数字示例的实验设计和开发集成绩</strong></summary>

| 训练增强 | σ = 0.5 | σ = 0.8 | σ = 1.1 | 平均准确率 |
|---|---:|---:|---:|---:|
| 单一强度 | **99.08%** | **98.04%** | 91.63% | 96.25% |
| 多种强度 | 98.04% | 96.86% | **96.99%** | **97.30%** |

[实验代码](demonstration/example/outer_trial.py)对 UCI 手写数字的 8×8 特征网格施加高斯模糊，用 RBF 核支持向量机分类。基线只用原始训练数据，单一强度方案额外加入 σ = 0.8 的样本，多强度方案额外加入 σ = 0.4 和 1.2 的样本。三组训练样本数不同。这组结果适用于该数据集的模拟模糊，真实镜头失焦仍需另行验证。

回放无需调用模型。启动新的实时研究会使用你配置的 Codex 账户。

</details>

<a id="quickstart"></a>

## 开始你的第一个课题

先登录常用的 CLI，再在 Linux 或 WSL2 的 Bash 里**任选一组命令**。安装器会先备份将要替换的文件。

**[Claude Code](claude/README.zh-CN.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

**[Codex CLI](codex/README.zh-CN.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

**进入自己的研究项目目录**，打开 `claude` 或 `codex`，直接说你想研究的问题。

> 我想研究多模态模型在后训练后是否更依赖图像。请从近期论文里找几种解释，提出可以实现的方法，设计能分清这些解释的对照。先给方案，暂不启动训练。

按提示选择半自动 `guided` 或全自动 `unattended`。有现成代码就告诉它路径和想比较的方案。已有课题可以直接在原目录要求续跑。

<a id="core-capabilities"></a>

<details>
<summary><strong>手里只有一篇论文，或者已经跑了一半，该怎么开口？</strong></summary>

| 手头有什么 | 可以这样说 |
|---|---|
| 一个方向 | 找到最接近的几种方法。用我现有的数据，能验证它们之间的哪处分歧？ |
| 一篇论文 | 读完方法部分，找一个可以检验的关键假设，指出要改哪段实现。 |
| 一套代码 | 复现基线，再用相同的评测条件比较我的改动。 |
| 几组实验 | 对照已完成的结果。哪条新发现值得改变接下来的实验计划？ |

</details>

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## 从论文和新结果中构思方法

开题时，先弄清现有方法依赖哪些前提。实验回来后，研究者可以重读本地机制卡和同行线索，从新出现的矛盾出发，修改方法或重新设计对照。

| 工具 | 怎样参与研究 |
|---|---|
| [Lemvo Lens](codex/skills/research-orchestrator/templates/lemvo-lens.py) | 联合检索论文与研究卡片，追溯机制、适用条件和局限。通过重新表述问题、反转假设或跨领域迁移，提出能落到实现上的改动。 |
| [Lemvo Peers](codex/skills/research-orchestrator/templates/lemvo-peers.py) | 从本地录用论文目录筛选可比工作。结合原文选择基线、实验条件和需要补强的证据。 |

这些构思思路可以在当前研究轮使用。想单独深入发散，也可使用[研究构思](codex/skills/brainstorming-research-ideas/SKILL.md)或[创造性思考](codex/skills/creative-thinking-for-research/SKILL.md)。[查看检索与保存方法](docs/USAGE.zh-CN.md#research-tools)

<details>
<summary><strong>在项目里直接调用 Lens 和 Peers</strong></summary>

按所装的 CLI 选择路径。示例默认 Codex。

```bash
T="$HOME/.codex/skills/research-orchestrator/templates"     # Codex CLI
# T="$HOME/.claude/skills/research-orchestrator/templates"  # Claude Code
```

Lens 会请求外部服务，请只使用允许公开的英文学术关键词。同行检索需另行准备[本地目录](https://github.com/mikutyan4/P-Accept/tree/main/data/presets)。将 `LEMVO_PEER_CATALOG_DIR` 指向存有 `manifest.json` 和压缩数据包的文件夹，或把它们放在 `~/.lemvo/peer-catalog/`。

```bash
python3 "$T/lemvo-lens.py" scout "visual grounding multimodal post-training" \
  --peers 5 --brief --save literature/scout-initial.md
python3 "$T/lemvo-peers.py" search "visual grounding" \
  --venue CVPR --year 2025 --limit 5
```

第二条命令在本地运行。选用摘要补全时会访问外部服务。缺少目录或网络不可用时，仍可沿用手头材料，直接从已有结果提出新假设。

</details>

<details>
<summary><strong>可选的 arXiv MCP 全文检索</strong></summary>

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再安装检索服务。

```bash
uv tool install arxiv-mcp-server
```

Claude Code 用户可按实际安装位置调整可执行文件路径。

```bash
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

Codex CLI 用户先完成一次登录，再在 `lemvo/codex/` 目录中执行。

```bash
bash scripts/register-arxiv-mcp.sh
```

重启 CLI，确认 arXiv 工具已加载。

</details>

<a id="run-modes"></a>

## 下一步由谁决定？

| 模式 | 两次实验之间如何推进 |
|---|---|
| **半自动** · `guided` | 已授权的实验批次自主跑完，在主要阶段交接时停下，听取你的意见。 |
| **全自动** · `unattended` | 常驻控制器把实验结果交给下一轮研究，超出原有权限的操作仍需你授权。 |

<a id="concrete-tasks-compact-handoffs"></a>

项目用 `research-state.yaml` 保存状态，`findings.md` 记录发现，`logs/experiments.jsonl` 保存实验指标。控制器等待已登记的后台作业，能把同批对照一起交给研究者，单独传回失败和更正。等待期间无需反复调用模型查日志。切换模式会在安全交接点生效，保留运行中的作业和已有结果。

<details>
<summary><strong>在 Linux 上跨轮持续运行</strong></summary>

先初始化项目，结束当前交互轮次。在 tmux 等持久终端中进入项目目录，选好 CLI，为该项目启动一个控制器。

```bash
ENGINE=codex  # codex | claude
RUN="$HOME/.$ENGINE/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

另开终端进入同一目录，按上方设置 `ENGINE` 和 `RUN`，再选择所需操作。

| 操作 | 命令 |
|---|---|
| 查看进度 | `bash "$RUN" status "$PWD"` |
| 下次交接时暂停 | `bash "$RUN" switch "$PWD" guided` |
| 恢复自主推进 | `bash "$RUN" switch "$PWD" unattended` |
| 提交指导文件 | `bash "$RUN" steer "$PWD" guidance.md` |

守护进程存活时可以恢复异常退出的控制器。主机重启、登录失效或账户额度耗尽时，可能需要人工介入。[恢复指南](codex/skills/research-orchestrator/references/runtime-recovery.md) · [任务交接](claude/skills/research-orchestrator/references/work-units.md)

</details>

<a id="single-server-research-console"></a>
<a id="windows-decisions-ssh-experiments"></a>

**[单机控制台](console/README.zh-CN.md)** · 通过 SSH 隧道在浏览器里查看同一台 Linux 主机的多个会话与作业。**[Windows 调度](desktop/)** · 让本地 Codex 协调已登记的 SSH 项目，实验与主记录留在服务器上。

<a id="commands"></a>
<a id="skills"></a>
<a id="114-research-skills"></a>
<a id="commands--core-skills-quick-reference"></a>

## 从研究问题到论文

[Claude Code](claude/skills/) 和 [Codex CLI](codex/skills/) 具备同一套技能名称，分别适配各自的工具和配置。

<a id="make-every-experiment-answer-a-research-question"></a>

| 任务 | 技能与参考 |
|---|---|
| 阅读、对照论文 | [深度调研](claude/skills/deep-research/SKILL.md) · [文献综述](claude/skills/literature-review/SKILL.md) |
| 构建方法 | [从论文到方法](claude/skills/shared-references/paper-to-method.md) · [基于证据构思](claude/skills/shared-references/grounded-ideation.md) |
| 编写与运行实验 | [Experiment Forge](claude/skills/experiment-forge/SKILL.md) · [Autoresearch](claude/skills/autoresearch/SKILL.md) |
| 解读结果 | [研究总控](claude/skills/research-orchestrator/SKILL.md) · [研究决策](codex/skills/research-orchestrator/references/macro-strategy.md) |

<a id="writing"></a>
<a id="paper-narrative-a-coherent-scientific-story"></a>

### 实验结果能支撑哪些论文主张？

[Paper Story](claude/skills/paper-story/SKILL.md) 从方法和关键对照中提炼主张，按需检索 56 篇写作案例。原因尚待验证时，保留已经测到的收益。影响结论的反例放在对应结果旁。

[论文叙事](claude/skills/paper-narrative/SKILL.md)将主要论点与结果、图表一一对应。[论文制作](claude/skills/paper-production/SKILL.md)负责组织草稿、核对引用、协调[投稿前评阅](claude/skills/pre-submission-reviewer/SKILL.md)。可以[用实验记录生成表格、导入评审意见](docs/USAGE.zh-CN.md#paper-feedback)，区分已回复的问题和还需要补实验的主张。对完整稿件做外部同行对比需另行配置，并获得你发送稿件的明确授权。外部评分仅供修订参考，不会触发实验停机。

[交互式技能目录](https://yichen-zju.github.io/lemvo/?lang=zh#skills) · [指令手册](docs/USAGE.zh-CN.md) · [Claude 安装说明](claude/README.zh-CN.md) · [Codex 安装说明](codex/README.zh-CN.md)

<a id="wechat"></a>

## Lemvo 微信用户群

欢迎加入 Lemvo 用户群，交流科研思路、分享使用经验，或反馈使用中遇到的问题。

用微信扫码入群，手机端可点开原图后长按识别。此二维码在 **2026 年 12 月 24 日前**有效。

<p align="center"><a href="assets/lemvo-wechat-group.png"><img src="assets/lemvo-wechat-group.png" width="320" alt="Lemvo 微信用户群入群二维码，2026 年 12 月 24 日前有效"></a></p>

<a id="license"></a>

## 许可与致谢

Lemvo 原创部分采用 MIT 许可，见 [Claude 版](claude/LICENSE)与 [Codex 版](codex/LICENSE)。第三方组件保留各自许可。随附的 Academic Research Skills 版权归 Cheng-I Wu 所有，采用 **[CC BY-NC 4.0](codex/skills/academic-research-suite/ars/LICENSE)**，限非商业使用。

感谢以下开源项目的作者和社区为 Lemvo 提供的参考与帮助。

[Academic Research Skills](https://github.com/Imbad0202/academic-research-skills) · [autoresearch](https://github.com/karpathy/autoresearch) · [Feynman](https://github.com/Companion-Inc/feynman) · [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs) · [InsightPro](https://github.com/Einsia/InsightPro) · [P-Accept](https://github.com/mikutyan4/P-Accept)

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh#workflow">查看完整研究流程 ↗</a> &nbsp;·&nbsp; <a href="#lemvo">回到顶部</a></p>
