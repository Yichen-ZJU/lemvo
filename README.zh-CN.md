<a id="lemvo"></a>
<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong> &nbsp;·&nbsp; <a href="README.ja.md">日本語</a> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh"><picture><source media="(prefers-reduced-motion: reduce)" srcset="assets/lemvo-zh-still.svg"><img src="assets/lemvo-zh.svg" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></picture></a></p>

<p align="center"><a href="#quickstart">开始使用</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=zh#walkthrough">实验回放 ↗</a> &nbsp;·&nbsp; <a href="#research-tools">文献工具</a> &nbsp;·&nbsp; <a href="#run-modes">运行模式</a> &nbsp;·&nbsp; <a href="#commands">114 项技能</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=zh">官网 ↗</a></p>

**Lemvo 是运行在 Claude Code 和 Codex CLI 里的科研助手。** 从一个问题、一篇论文或一组未完成的实验出发，它会查文献、写代码，在你的机器上跑实验。内循环检验改动是否有效，外循环根据新结果重新判断下一步。

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## 准确率已经到了 98.04%，为什么还要继续？

[一次真实的 Codex 实验](demonstration/example/)从手写数字识别开始。把模糊样本加入训练后，在相同模糊强度下，开发集准确率从 **91.76% 升到 98.04%**。

**如果图片比预想的更模糊呢？** 原方案的准确率跌到了 **91.63%**。改用两种强度共同训练，虽然在原条件下略有退步，但在强模糊下达到了 **96.99%**，三档平均表现也更好。

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh#walkthrough"><img src="assets/digits-zh.svg" alt="强模糊条件下，两种训练方法的开发集准确率分别为 91.63% 和 96.99%。在独立测试集上，选中方案比原始基线少错 63 个。" width="100%"></a></p>

Lemvo 根据开发集表现选了第二种方案。最后在 **独立测试集** 上按 σ = 0.8 评测，原始基线是 **90.26%**，入选方案是 **93.77%**。1,797 个样本里，少错了 **63 个**。

[回放这次实验](https://yichen-zju.github.io/lemvo/?lang=zh#walkthrough) · [实验代码](demonstration/example/outer_trial.py) · [原始结果](demonstration/example/results.json) · [对比图](demonstration/example/comparison.png) · [自己跑一遍](demonstration/README.zh-CN.md)

<details>
<summary><strong>查看实验设计和完整开发集成绩</strong></summary>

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

> 我想研究图像模糊对手写数字识别的影响。先用 CPU 跑出基线，再找一种能适应不同模糊程度的训练方法。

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

## 从论文里找出值得做的实验

假设一篇论文加了一个损失函数，成绩提高了。**究竟是新损失起了作用，还是模型多看了些训练样本？** 找到最接近的方法后，可以先把训练样本数配平，单独检验这个改动。

| [Lemvo Lens](codex/skills/research-orchestrator/templates/lemvo-lens.py) · 找机制 | [Lemvo Peers](codex/skills/research-orchestrator/templates/lemvo-peers.py) · 找对照 |
|---|---|
| 检索近期论文，追踪方法为什么可能有效、证据来自哪里、在哪些条件下会失效。 | 按会议和年份检索本地已录用论文目录，选择可比较的基线与评测条件。 |

[3.6 新功能](CHANGELOG.md) · 读完原文的方法和局限，再定实验。遇到相似工作，可以把它变成直接对照，继续追问尚未解决的部分。

<details>
<summary><strong>在项目里直接调用 Lens 和 Peers</strong></summary>

按所装的 CLI 选择路径。示例默认 Codex。

```bash
T="$HOME/.codex/skills/research-orchestrator/templates"     # Codex CLI
# T="$HOME/.claude/skills/research-orchestrator/templates"  # Claude Code
```

Lens 会请求外部服务，请只使用允许公开的英文学术关键词。同行检索需另行准备[本地目录](https://github.com/mikutyan4/P-Accept/tree/main/data/presets)。将 `LEMVO_PEER_CATALOG_DIR` 指向存有 `manifest.json` 和压缩数据包的文件夹，或把它们放在 `~/.lemvo/peer-catalog/`。

```bash
python3 "$T/lemvo-lens.py" scout "handwritten digit recognition blur robustness" \
  --peers 5 --save literature/scout-initial.md
python3 "$T/lemvo-peers.py" search "handwritten digit recognition" \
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

项目用 `research-state.yaml` 保存状态，`findings.md` 记录发现，`logs/experiments.jsonl` 保存实验指标。等待已登记的后台作业时由本地程序监听，无需反复调用模型。切换模式会在安全交接点生效，保留运行中的作业和已有结果。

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

## 按课题组合 114 项科研技能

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

[论文叙事](claude/skills/paper-narrative/SKILL.md)将主要论点与结果、图表一一对应。[论文制作](claude/skills/paper-production/SKILL.md)负责组织草稿、核对引用、协调[投稿前评阅](claude/skills/pre-submission-reviewer/SKILL.md)。对完整稿件做外部同行对比需另行配置，并获得你发送稿件的明确授权。外部评分仅供修订参考，不会触发实验停机。

[交互式技能目录](https://yichen-zju.github.io/lemvo/?lang=zh#skills) · [指令手册](docs/USAGE.zh-CN.md) · [Claude 安装说明](claude/README.zh-CN.md) · [Codex 安装说明](codex/README.zh-CN.md)

<a id="license"></a>

## 许可与致谢

Lemvo 原创部分采用 MIT 许可，见 [Claude 版](claude/LICENSE)与 [Codex 版](codex/LICENSE)。第三方组件保留原许可。内含 Cheng-I Wu 的 [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE)，采用 **CC BY-NC 4.0**，限非商业使用。

感谢 [autoresearch](https://github.com/karpathy/autoresearch)、[Feynman](https://github.com/Companion-Inc/feynman) 和 [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs)。Lens 使用 [InsightPro](https://github.com/Einsia/InsightPro) 的研究卡片，Peers 可接入 [P-Accept](https://github.com/mikutyan4/P-Accept) 的论文目录及可选评审工具。

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh#workflow">查看完整研究流程 ↗</a> &nbsp;·&nbsp; <a href="#lemvo">回到顶部</a></p>
