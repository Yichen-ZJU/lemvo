<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong> &nbsp;·&nbsp; <a href="../README.ja.md#quickstart">日本語</a> &nbsp;·&nbsp; <a href="../README.ko.md#quickstart">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=zh"><img src="../assets/lemvo-claude.svg" alt="Lemvo · Claude Code 版" width="100%"></a></p>

<p align="center"><a href="#quickstart">安装</a> &nbsp;·&nbsp; <a href="#workflow">第一次实验</a> &nbsp;·&nbsp; <a href="#run-modes">持续运行</a> &nbsp;·&nbsp; <a href="../docs/USAGE.zh-CN.md">使用手册</a> &nbsp;·&nbsp; <a href="../codex/README.zh-CN.md">Codex CLI 版</a></p>

# Lemvo · Claude Code 版

在项目目录里打开 `claude`，告诉 Lemvo 你要研究什么。[研究总控](skills/research-orchestrator/SKILL.md)统筹内外循环。4.0 让 Lens 先提出改动和预测，再借助 Peers 和可选的跨项目经验找出盲点，设计下一组对照。

[互动演示](https://yichen-zju.github.io/lemvo/?lang=zh#release) · [4.0 使用方法](../docs/USAGE.zh-CN.md#lens-4)

<a id="quickstart"></a>

## 安装

先登录 Claude Code，然后在 Linux 或 WSL2 的 Bash 终端中运行以下命令。

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

[安装器](install.sh)会先备份同名文件，再把[技能](skills/)、[四个子代理](agents/)和用户级 [CLAUDE.md](CLAUDE.md) 安装到 `~/.claude/` 下。

<details>
<summary><strong>备份、卸载与恢复</strong></summary>

请保留 `~/.claude/backups/<时间戳>-<PID>/`。需要撤销安装时，先保存安装后的个人改动，再核对备份中的 `txn.log`。只移除本次新增的项目，将 `restore/` 中的原件放回 `~/.claude/` 下的对应位置。

</details>

<details>
<summary><strong>可选的 arXiv 全文检索</strong></summary>

手动配置时，先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再执行以下命令。如果安装时已经选用了 `bash install.sh --with-mcp`，请先用 `claude mcp list` 检查服务是否已注册。

```bash
uv tool install arxiv-mcp-server
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

重启 `claude`，确认能看到 arXiv 工具。自定义安装目录时，请相应调整可执行文件路径。

</details>

<a id="workflow"></a>

## 第一次实验

离开安装目录，进入自己的研究项目，新开一个 `claude` 会话。可以先问一个小问题。

> 我想研究图像模糊对手写数字识别的影响。用 CPU 跑实验，比较只用清晰图训练和加入模糊图训练的效果。如果图像比预想中更模糊，哪种方法更好？

**内循环做实验**，实现候选方法并测量效果。**外循环定方向**，根据手头的结果调整下一次对比。[这次实验](../demonstration/example/)发现，用单一模糊强度训练，在同等强度下准确率最高。换成三档强度一起比较，混合训练的平均准确率更高。

[运行 CPU 示例](../demonstration/README.zh-CN.md) · [查看原始数据](../demonstration/example/results.json)

<a id="routes"></a>
<a id="literature"></a>
<a id="writing"></a>

### 从手头的材料出发

[第一次开题](../docs/USAGE.zh-CN.md#first-project) · [根据结果构思新方法](../docs/USAGE.zh-CN.md#result-to-method) · [按评审意见补实验](../docs/USAGE.zh-CN.md#paper-feedback)

| 已有材料 | 可以这样问 |
|---|---|
| 一篇论文 | 用 [Lemvo Lens](skills/research-orchestrator/templates/lemvo-lens.py) 找相关方法，用 [Lemvo Peers](skills/research-orchestrator/templates/lemvo-peers.py) 查已录用的同行工作。哪个假设值得检验？ |
| 可跑的代码 | 复现基线，再用相同条件[比较改动](skills/autoresearch/SKILL.md)。如果需要交给别人复现，再用 [Experiment Forge](skills/experiment-forge/SKILL.md) 整理独立实验包。 |
| 已有结果 | 逐项对照结论和证据，用[论文叙事](skills/paper-narrative/SKILL.md)拟一个提纲，指出哪些主张还缺实验支持。 |

Lens 会把检索词发送给外部服务，请使用可公开的关键词。Peers 离线检索需另行准备[本地论文目录](../docs/USAGE.zh-CN.md#research-tools)。

<a id="continuity"></a>
<a id="run-modes"></a>

## 持续运行

**半自动** `guided` 会在阶段交接时等你决策。**全自动** `unattended` 由 Linux 控制器在授权和明确限额内持续推进。两种模式共用 `research-state.yaml`、结果与累计资源记录。在对话中选好模式后，跨轮自动执行还需启动常驻控制器。

<details>
<summary><strong>启动控制器与切换模式</strong></summary>

先在 Claude Code 中初始化项目并结束当前交互执行。用 tmux 等持久终端进入同一项目目录，每个项目只启动一个控制器。

```bash
RUN="$HOME/.claude/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine claude --mode unattended
```

另开终端进入同一目录，按上方设置 `RUN`，再按需选择一条命令。

| 操作 | 命令 |
|---|---|
| 查看进展 | `bash "$RUN" status "$PWD"` |
| 下次交接时暂停 | `bash "$RUN" switch "$PWD" guided` |
| 半自动推进一轮 | `bash "$RUN" advance "$PWD"` |
| 恢复自主推进 | `bash "$RUN" switch "$PWD" unattended` |
| 提交指导文件 | `bash "$RUN" steer "$PWD" guidance.md` |

切换模式会保留正在运行的训练。主机重启或登录失效时，请参考[恢复指南](skills/research-orchestrator/references/runtime-recovery.md)。

</details>

---

[项目主页](../README.zh-CN.md) · [技能目录](skills/) · [控制器源码](skills/research-orchestrator/templates/lemvo-run.sh) · [致谢](../README.zh-CN.md#license)

Lemvo 原创部分采用 [MIT 许可](LICENSE)。第三方组件保留各自许可。其中 Cheng-I Wu 的 [Academic Research Skills](skills/academic-research-suite/ars/LICENSE) 采用 **CC BY-NC 4.0**，限非商业使用。
