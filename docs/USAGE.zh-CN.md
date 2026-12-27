# Lemvo 中文使用指南

[English](USAGE.md) · **简体中文** · [英文主页](../README.md) · [中文主页](../README.zh-CN.md)

本指南适用于 **Lemvo 4.1** 的 Claude Code 和 Codex CLI 公开版。初次使用，先[选一端安装](#1-安装与环境配置)，再[把第一个问题交给 Lemvo](#first-project)。已有项目可以直接从[读结果、改方法](#result-to-method)或[处理评审意见](#paper-feedback)开始。

安装技能后，可以直接在终端助手里对话。需要在离开电脑后继续推进，再按[常驻控制器](#controller)一节启动后台工作。

---

## 目录

1. [安装与环境配置](#1-安装与环境配置)
2. [自然语言入口与双运行模式](#2-自然语言入口与双运行模式)
3. [常驻后台控制器（`lemvo-run.sh`）](#controller)
4. [研究决策与实验记录](#research-decisions)
5. [Lemvo Lens、Lemvo Peers 与全文检索](#research-tools)
6. [单机研究监控台（`lemvo-console`）](#6-单机研究监控台lemvo-console)
7. [Windows 决策端 + SSH 服务器调度（`lemvo.ps1`）](#windows-ssh)
8. [核心 Skill 分类手册（115 个共享技能）](#8-核心-skill-分类手册115-个共享技能)
9. [标准科研项目目录结构](#9-标准科研项目目录结构)
10. [论文表格、投稿准备与评审反馈](#paper-feedback)

---

## 1. 安装与环境配置

在 **Linux / WSL2 的 Bash** 中操作（请先完成 `claude` 或 `codex` 登录）。

### Claude Code 端（`claude/`）

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude

bash install.sh             # 安装 115 个技能、4 个子代理及 ~/.claude/CLAUDE.md
# 若还需配置文献检索 MCP，可改用 bash install.sh --with-mcp
bash install.sh --help
```

- 原有同名配置会自动原子备份至 `~/.claude/backups/<时间戳>-<PID>/restore/`。

### Codex CLI 端（`codex/`）

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex

bash setup.sh install       # 备份原有 ~/.codex/skills 与 AGENTS.md 后安装
# 日后需卸载时执行 bash setup.sh uninstall
bash setup.sh --help
```

- 原有同名配置会自动原子备份至 `~/.codex-research-backups/<时间戳>-<PID>/`。

### 可选的 arXiv 全文检索（arXiv MCP）

```bash
# 1. 安装 uv 与 arxiv-mcp-server
uv tool install arxiv-mcp-server

# 2a. Claude Code 注册
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"

# 2b. Codex CLI 注册（先登录运行一次 codex，再在 lemvo/codex/ 目录运行）
bash scripts/register-arxiv-mcp.sh
# 如需指定可执行文件路径：ARXIV_MCP_SERVER=/path/to/arxiv-mcp-server bash scripts/register-arxiv-mcp.sh
```

---

## 2. 自然语言入口与双运行模式

<a id="first-project"></a>

### 第一次使用，先拿到一份能执行的方案

安装完成后，离开 Lemvo 仓库。已有项目直接进入项目根目录。第一次试用可以新建目录，在里面启动刚安装的那一端。

```bash
mkdir -p ~/research/first-study
cd ~/research/first-study
codex   # 使用 Claude Code 时，把这一行换成 claude
```

**第一句话可以这样说。**

> 我想研究多模态模型经过后训练，是否更善于利用图像。用半自动模式。请用公开关键词查近期工作，对比几种可实现的方法，说明各自改哪里、怎么用对照区分。先给方案，不下载模型、不启动训练。

看回复时，先找三个信息。最接近的工作解决了什么？建议改动发生在代码的哪个环节？哪一种结果会让你改变判断？如果只有论文清单，可以再追问一步。

> 选出最能区分两种解释的实验。指出需要的数据、基线、运行入口和预期成本。缺少代码或数据时告诉我需要提供什么。

**准备好再启动。** 把项目路径、能用的设备和预算换成自己的实际条件。下面这句会授权执行，请按需调整。

> 使用当前项目已有的训练脚本和数据，只使用我指定的 GPU 0，最多运行两小时。先跑匹配基线和一个候选，用同一批开发集问题评测。记录改动与运行编号，完成后一起向我汇报。

只有 CPU 也可以试用[仓库中的小型演示](../demonstration/README.zh-CN.md)。也可以直接看[多模态后训练](https://yichen-zju.github.io/lemvo/?lang=zh#post-training)和 [Visual OPD](https://yichen-zju.github.io/lemvo/?lang=zh#visual-opd) 的交互示意，网页不会启动训练。

### 其他常见起点

| 场景 | 示例指令 | 可选工具 |
|---|---|---|
| 开放式选题探索 | `“我想研究为什么多模态大模型在长推理链中容易产生视觉幻觉”` | Lemvo Lens · Lemvo Peers · `deep-research` · `brainstorming-research-ideas` |
| 从论文生发新方法 | `“基于这篇论文发散具体可实施的 idea，并设计对比实验”` | [从论文到方法](../claude/skills/shared-references/paper-to-method.md) → `literature-review` / `grounded-ideation` |
| 代码复现与方法迭代 | `“先复现当前目录论文的基线，再改进方法；每次实验方案先给我确认”` | `replication` → `autoresearch`（半自动 `guided`） |
| 续接已有课题 | `“继续上次的项目，分析 latest logs 并自主推进下一轮实验”` | `research-orchestrator` + `research-strategy.py` |
| 撰写论文与审稿合规 | `“把 experiments/ 里的实验整理写成 NeurIPS 初稿并做引用核验”` | `paper-production` → `paper-story` → `ai-use-disclosure` |

### 从实验结果到论文

可以说“从结果里找出最值得写的发现，比较最强的竞争解释，给我一句能写进摘要的主张。”只想改引言或做投稿前检查，也可以直接说。整稿沿用一份叙事计划，方法论文可按需检索 56 篇本地写作案例。在 `paper-story` 目录运行 `python scripts/find_cases.py --venue CVPR --oral 缓存` 即可试用。案例只用于学习表达。

实测收益和原因分开写。如果额外实验无论结果如何都不会改变结论，作者可以直接说明理由并跳过。足以推翻结论的反例和公平对照应留在读者作判断的位置。写稿本身不授权运行训练、上传文稿或投稿。


### 双模式（`.lemvo-mode`）

- **`guided`（半自动）** 在主要阶段的交接点等待你的意见。已授权的实验批次仍可自主跑完。
- **`unattended`（全自动）** 由常驻控制器在授权范围内跨轮推进。已登记的作业由本地程序等待结果，等待期间无需反复调用模型。
- 模式切换在安全交接点生效。两种模式共享项目状态、实验结果和累计资源记录。

---

<a id="controller"></a>

## 3. 常驻后台控制器（`lemvo-run.sh`）

先初始化项目并结束当前交互轮次。在 tmux 等 Linux 持久终端中进入项目目录，选好已安装的 CLI。每个项目只运行一个控制器。

### 全部常用子命令

```bash
ENGINE=codex  # codex | claude
T="$HOME/.$ENGINE/skills/research-orchestrator/templates"
RUN="$T/lemvo-run.sh"

bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

`supervise` 会在前台保留一个父进程。只要父进程存活，它就能尝试恢复异常退出的控制器。使用普通控制器时将 `supervise` 改成 `start` 即可。默认轮数为 `unlimited`，如需指定上限可加 `--max-turns N`。主机重启或父进程退出后，先确认状态再重启。详见[运行恢复](../codex/skills/research-orchestrator/references/runtime-recovery.md)。

在另一个终端进入同一项目目录，按上方设置 `ENGINE`、`T` 和 `RUN`，再选择需要的操作。

| 操作 | 命令 |
|---|---|
| 查看运行状态或检查安装 | `bash "$RUN" status "$PWD"` 或 `bash "$RUN" doctor "$PWD"` |
| 在下次交接时暂停 | `bash "$RUN" switch "$PWD" guided` |
| 半自动模式下放行一轮 | `bash "$RUN" advance "$PWD"` |
| 恢复自动推进 | `bash "$RUN" switch "$PWD" unattended` |
| 提交指导文件，在下一次可交接时送达 | `bash "$RUN" steer "$PWD" guidance.md` |

### 怎样分辨等训练、等额度和等待用户

先用 `status` 看状态和原因，再对照训练日志里的步数与结果文件。控制器在运行，只说明程序还活着。

| 看到的情况 | 先看什么 | 怎样继续 |
|---|---|---|
| 已登记作业还在跑 | 步数或已评测样本数是否增加 | 让控制器等待。相关对照可以按同批登记，完成后一起比较。 |
| 显示 `service-quota` 或反复出现限额错误 | 服务商的额度窗口、认证状态和最近一次调用 | 已启动的作业可以继续。同机识别到共享额度时，控制器会协调恢复尝试，避免各项目同时重试。 |
| 作业结束，缺少结果 | 对照运行编号、退出记录与预期产物 | 先区分训练失败和汇总失败。若原始预测完整，可以只重建汇总。 |
| 等待授权或处于 `guided` | 最近的提问和当前模式 | 用 `steer` 补充指导，或确认后用 `advance` 放行一轮。 |

### 常用环境变量与控制旗标

控制器读取 `.lemvo-mode` 与 `.lemvo-engine`，将当前状态写入 `.lemvo-status`，通过 `.lemvo-jobs.json` 跟踪已登记作业。`LEMVO_POLL_SEC` 默认值为 15 秒。人工指导与作业回执分别排队。切换模式保留在跑训练，配额、认证或授权问题可能需要用户介入。

---

<a id="4-策略引擎与防空转门控research-strategypyv307"></a>
<a id="research-decisions"></a>

## 4. 研究决策与实验记录

**内循环**修改实现，在可比较的条件下与基线对照。**外循环**在结果回来后重新审视原问题。比较时兼顾开销与次要指标，区分工程故障与假设不符。负结论限定在已测条件。即使最高分持平，能区分两种解释的对照或同等效果下更简单的方法，也可能改变下一步决策。

<a id="result-to-method"></a>

### 新结果回来，怎样让它继续构思？

Orchestrator 负责把目标、可比结果和原始记录交到下一轮。Lens 在开题和收到新证据时都能参与构思，先独立提出方法，再参照机制卡和同行线索。研究者可以换一种提问方式、检验原先默认的前提，或从其他领域借用机制。同一轮就能把想法落实到方法和实验，通常无需另外召集评审。

以 Visual OPD 为例，假设学生的得分提高，答完率也提高了。可以这样接着问。

> 固定生成预算，分别比较整体准确率、答完率和双方都答完时的准确率。假设教师主要教会了学生早点结束，下一版蒸馏目标应该改哪里？请把教师的停止信号与内容信号分开，提出能区分两者的实验。

如果连续几轮都在微调同一个参数，可以直接要求重新构思。

> 保留有效基线、原始预测和已知的失败条件。先放下之前的调参计划，从最难解释的观测出发，找一种不同机制，写清可以复用的代码、需要改的部分和最有区分力的对照。

回到 `findings.md` 看这次观测改变了什么判断，再去 `logs/experiments.jsonl` 查对应实验。项目中的实现错误和缺失结果要和有效的负结果分开。一个配置失败，仅能约束它实际测过的条件。

### CLI 子命令

从项目目录调用已安装的模板。第 5 节沿用同一个 `T`。

```bash
ENGINE=codex  # codex | claude
T="$HOME/.$ENGINE/skills/research-orchestrator/templates"
STRAT="$T/research-strategy.py"
python3 "$STRAT" analyze --root . --json
python3 "$STRAT" direction-list --root . --json
python3 "$STRAT" check-dup --root . --family blur --config-json '{"sigma":0.8,"seed":42}'
```

最后一条命令用于判断示例配置是否曾经跑过。用 `log-experiment --help` 查看实测结果的录入参数。记录实际运行编号、对照组、数据划分、指标方向和开销。需要保留备选方向时用 `direction-add`，调整方向时可用 `direction-pivot`。

<a id="干预层级t0t3与四重防空转门控v307"></a>

### 怎样理解策略建议

当前公开版的 `macro_review_mode` 和 `idea_checkpoint_mode` 默认为 `advisory`（建议）。独立 PI 仲裁与构思锦标赛默认关闭。旧项目可以保留 `.lemvo-strategy-policy.json` 中显式指定的策略。

干预层级（`T0`–`T3`）、重复诊断次数、代理实验规模与指标平台期用于发现可能的停滞。实验规模根据研究问题选择。得到新证据后，可以改换机制、补强对照、继续有价值的诊断或进入写作。用户明确指定的复现和确认协议仍然有效。详见[研究决策](../codex/skills/research-orchestrator/references/macro-strategy.md)与[任务交接](../codex/skills/research-orchestrator/references/work-units.md)。

---

<a id="5-文献检索工具paper-searchpy-与-arxiv-mcp"></a>
<a id="lens-survey"></a>

### 让下一轮研究用上之前的发现

直接告诉 Lemvo「我想研究跨地点的鸟声识别。看看哪些方法依赖录音环境，再从其他领域找可迁移的办法。把最值得试的想法变成一个能验证的实验。」Lens Discovery 可以先从不同角度收集书目。根据本题的线索提出假设后，再对照原文与 Peers，找出哪些实验条件会改变判断。

也可以在项目目录手动调用。只填写可以公开的学术检索词。

~~~bash
python3 "$T/lemvo-lens.py" survey "bird species recognition" --angle "background bias image classification" --angle "birdsong acoustic classification" --angle "audio domain generalization" --save literature/survey.json
python3 "$T/lemvo-lens.py" scout "birdsong background bias" --survey literature/survey.json --read 12 --brief --save literature/scout-initial.md
~~~

一次可以检索 1 至 4 组词，每组最多 20 篇，书单按论文编号去重。用 `--focus` 调整候选数，默认 12 篇。`--read` 指定尝试读取的篇数，上限 20 篇。当 `--read 20` 超过默认的 12 篇时，Lens 会从同一书单继续选取。显式 `--papers 6` 仍限制为 6 篇。数量不足时会显示原因。完整笔记分开记录正文获取、命中段落、概览和摘要。简报和后续方法讨论复用同一段原文及其出处。Peers 分开展示题名命中、部分或元数据线索，以及由书单引出的跨领域启发。是否构成直接对照仍需核对方法和评测条件。用 `--brief` 控制送入会话的篇幅。日常的 Lens Evolution 直接比较实验结果，需要补读时可用 `scout "<topic>" --brief`。

要让新结果自动修正共享经验，在[经验库配置](../codex/skills/research-orchestrator/references/lens-experience.md)里给来源项目开启 `sync_on_settle`。另在获准说明中设置 `follow_replications`，同条件的配对复现就能更新跨种子结论。默认不跨项目共享。

<a id="lens-4"></a>

### 先独立构思，再用近邻工作挑战初稿

在已有课题中直接说「先根据已有结果提出一个改动，说明什么观察会让你改变看法。再和最接近的方法比较，挑一个能区分两种解释的实验。」开放研究里，工作单会提供本地查阅入口。无需为每个实验单独启动一位评审。明确的复现与确认任务仍按原约定执行。

也可以在项目目录使用第 4 节设置的 `T` 手动查看本机线索。

```bash
python3 "$T/lemvo-lens.py" challenge --candidate "Select papers by unanswered questions. Changing only the evidence should change the selection."
```

查询本身不联网。已有论文笔记或检索缓存时才可能出现同行参照。未命中时可继续构思，或在下一节用公开词检索。手动查询不会改变实验结果。工具返回的文字会占用当前模型上下文。

可选的[跨项目经验库](../codex/skills/research-orchestrator/references/lens-experience.md)默认关闭。要共享时，先在项目外配置允许读取、提供经验的项目及引擎，设置 `LEMVO_EXPERIENCE_SPACE` 并执行 `python3 "$T/experience-store.py" build`。`shadow` 只检查匹配，确认合适后改为 `on`。旧项目的实测结果不能充当当前项目的证据。即使不启用经验库，Lens 也会使用当前研究的对照记录。

<a id="research-tools"></a>

## 5. Lemvo Lens、Lemvo Peers 与全文检索

按[第 4 节](#research-decisions)设置 `T`。**Lemvo Lens** 联合检索近期论文、机制与失败条件卡片，以及本地目录中能找到的同行工作。联网查询会调用 [InsightPro](https://github.com/Einsia/InsightPro) 等外部服务，请只使用可公开的英文学术关键词。自动检索可在项目中设置 `public_query`，或在登记方向时传入 `--public-query`。检索词中不要包含私有假设、实验日志或文件路径。

```bash
python3 "$T/lemvo-lens.py" scout "visual contrastive decoding object hallucination" \
  --peers 5 --root . --brief --save literature/scout-initial.md
```

`--brief` 会缩短终端输出，`--save` 仍会保留完整报告。想核对论文依据时，打开 `literature/scout-initial.md`，再回到原文核查。已有资料足够时可以直接复用，不必每轮重新联网。

**Lemvo Peers** 可以在本地检索已录用的同行论文。需要另行准备可选的 [P-Accept 目录](https://github.com/mikutyan4/P-Accept/tree/main/data/presets)。把 `manifest.json` 和压缩数据包放到 `~/.lemvo/peer-catalog/`，或将 `LEMVO_PEER_CATALOG_DIR` 指向它们所在的目录。以下命令可离线运行。`--year` 选择不晚于指定年份且目录中有记录的最近一年。

```bash
python3 "$T/lemvo-peers.py" list
python3 "$T/lemvo-peers.py" search "visual contrastive decoding" --venue CVPR --year 2025 --limit 5
```

添加 `--enrich 2` 会联网补充前两项的论文信息。标题用于定位论文，选择对照前应阅读原文的方法和局限。某个来源不可用时，记录覆盖缺口并用已有证据继续。可选的外部稿件评阅 `lemvo-peers.py evaluate` 需要单独安装 `p-accept`，并明确授权对外处理稿件。评分仅供修订参考，不决定是否继续实验。

**全文检索**可使用第 1 节的可选 arXiv MCP，或使用下面的在线论文阅读工具。示例使用公开论文编号。

```bash
python3 "$T/paper-search.py" search "visual contrastive decoding" --limit 5
python3 "$T/paper-search.py" read 2311.16922 --mode full --section "Method|Experiments" --save literature/vcd.md
python3 "$T/paper-search.py" similar 2311.16922 --limit 5
```

---

## 6. 单机研究监控台（`lemvo-console`）

单机监控台使用 Python 3.9+ 标准库，可以查看同一台服务器上的多个 Claude/Codex 对话、作业进度和显卡状态。查看仪表盘无需调用模型。在仓库根目录运行下列命令。

```bash
python3 console/install.py
~/.local/bin/lemvo-console start
~/.local/bin/lemvo-console url        # 输出带 token 的 http://127.0.0.1:8765/#token=...
~/.local/bin/lemvo-console status
~/.local/bin/lemvo-console stop       # 仅关闭网页监控台，后台科研实验继续运行
```

通过 SSH 隧道打开完整网址。监控台默认只读。需要提交指导或切换模式时，启动时添加 `--allow-controls`。下面是登记会话与上报进度的示例。

```bash
lemvo-console register /path/to/project
lemvo-console launch --engine claude --project /path/to/project -- claude
lemvo-console attach --pid 12345 --engine codex --project /path/to/project --transcript /path/to/session.jsonl
lemvo-console progress --project /path/to/project --run-id run1 --pid 12345 --phase training --current 120 --total 300 --unit steps
```

Windows 电脑可通过仓库自带的 `./console/Open-LemvoConsole.ps1 -SshHost user@host -SshPort 22` 一键打通 SSH 端口转发并打开页面。详见 [console/README.zh-CN.md](../console/README.zh-CN.md) · [console/README.md](../console/README.md)。

---

<a id="windows-ssh"></a>

## 7. Windows 决策端 + SSH 服务器调度（`lemvo.ps1`）

在 Windows 上通过独立的 Codex CLI 会话协调项目，实验和记录保留在远程 Linux 服务器。请先在仓库根目录按 [Windows 调度说明](../desktop/README.md) 配置 SSH。

```powershell
python desktop/install.py
$Lemvo = "$HOME/.lemvo-desktop/lemvo.ps1"

& $Lemvo register proj-a --host user@server --port 22 --project /home/user/proj-a `
  --runtime /home/user/.codex/skills/research-orchestrator/templates/lemvo-run.sh
& $Lemvo start-worker
& $Lemvo steer proj-a --message "使用已授权资源复现基线。"
& $Lemvo start proj-a --mode unattended
& $Lemvo status proj-a
& $Lemvo mode proj-a --mode guided
& $Lemvo advance proj-a

# 关机/合盖前安全交接决策权回服务器（远程训练持续不中断）
& $Lemvo handoff all --to server --wait 600
& $Lemvo stop-worker
```

---

## 8. 核心 Skill 分类手册（115 个共享技能）

`claude/skills/` 与 `codex/skills/` 提供完全一致的 **115 个技能名单**（`14 + 9 + 17 + 7 + 13 + 6 + 10 + 4 + 15 + 20 = 115`），涵盖从调研到投稿的全部环节：

### 一、研究策略、文献调研与选题发散（14 个）
- `research-orchestrator` 协调内循环实验，并根据结果在外循环中重新审视问题与方法。
- `deep-research`：多源深度调研与全文核验，自动生成引用报告与 `.provenance.md` 溯源伴生文件。
- `literature-review` / `systematic-review`：研究脉络综述、严格遵循 **PRISMA 2020** 标准检索、偏倚风险评估（RoB 2/ROBINS-I）与 Meta 分析。
- `source-comparison` / `summarize` / `pdf-explore`：文献跨源冲突比对、长 PDF 防遗忘分段总结与跨页证据提取。
- `brainstorming-research-ideas` / `creative-thinking-for-research`：机制迁移、反直觉假设、瓶颈对齐式 Idea 发散。
- `idea-evaluator` / `alpha-research` / `academic-research-suite` / `watch` / `a-evolve`：五维选题评估、AlphaXiv 语义发现、学术工作流套件、课题追踪与智能体自进化。

### 二、实验闭环、配方检索与任务工程（9 个）
- `autoresearch`：就地执行“提出改动 → 运行评测 → 保留或回滚 → 记账”的自动实验循环，支持 `incubate`/`leap` 跃迁。
- `experiment-forge`：按目标锻造结构化自驱实验包（固定评估契约、`program.md`、可改代码与 `results.tsv`）。
- `replication` / `ml-training-recipe`：限时基线复现与由论文/数据集支撑的可复现训练配方检索。
- `experiment-queue` / `experiment-watchdog` / `monitor-experiment` / `run-experiment` / `jobs`：长时 GPU 任务排队、`/proc` 存活巡检与防重复启动保护。

### 三、论文叙事、正文写作与科研图表（17 个）
- `paper-production` 统筹整稿，方法论文默认由 `paper-story` 组织主线。其他稿型可用 `paper-narrative`。
- `intro-drafter` / `paper-writing` / `ml-paper-writing` / `research-paper-writing` / `systems-paper-writing`：六段式 Intro、NeurIPS/ICML LaTeX 模板、一段一信息原则与反向大纲校验。
- `tech-paper-template` / `benchmark-paper-template`：方法类与基准类论文结构骨架。
- `style-calibration` / `anti-defensive-writing` / `anti-defensive-writing-en`：对齐作者文风并消除“防御性/套话式”AI 腔。
- `academic-plotting` / `figure-style` / `figure-composer` / `presenting-conference-talks`：顶会配图编排、视觉层次规范与会议汇报准备。

### 四、审稿、代码审计与学术合规（7 个）
- `research-review` / `pre-submission-reviewer`：对抗性技术审查（`FATAL`/`MAJOR`/`MINOR` 缺陷分级）与投稿前终审。
- `paper-code-audit`：逐行对比论文声明与开源代码实现是否一致。
- `ai-use-disclosure`：按 NeurIPS / ICLR / ICML / ACL / Nature 等要求生成 AI 使用披露声明。
- `sudis-rebuttal-with-me` / `sudis-neurips-rebuttal-with-me` / `sudis-arr-rebuttal-with-me`：审稿意见拆解与逐条 Rebuttal。

### 五、专业领域与工程技能库（68 个，共 6 组）
- **微调、分布式训练与 RL 对齐（13）**：`peft`、`unsloth`、`llama-factory`、`grpo-rl-training`、`openrlhf`、`simpo`、`deepspeed`、`pytorch-fsdp2`、`megatron-core`、`accelerate`、`torchtitan`、`litgpt`、`nanogpt`。
- **多模态大模型与视觉（6）**：`clip`、`llava`、`blip-2`、`whisper`、`segment-anything`、`stable-diffusion`。
- **高效计算、蒸馏与量化（10）**：`flash-attention`、`knowledge-distillation`、`model-pruning`、`long-context`、`moe-training`、`awq`、`gptq`、`gguf`、`hqq`、`bitsandbytes`。
- **可解释性与权威评测（4）**：`transformer-lens`、`saelens`、`lm-evaluation-harness`、`nemo-evaluator`。
- **生物与分子科学（15）**：`alphafold2`、`boltz`、`chai1`、`diffdock`、`esmfold2`、`evo2`、`fair-esm2`、`openfold3`、`proteinmpnn`、`solublempnn`、`ligandmpnn`、`scgpt`、`scvi-tools`、`borzoi`、`indication-dossier`。
- **算力环境、模型端点、实验追踪与工作区（20）**：`compute-env-setup`、`remote-compute-ssh`、`remote-compute-modal`、`modal-compute`、`runpod-compute`、`docker`、`managed-model-endpoints`、`using-model-endpoint`、`weights-and-biases`、`mlflow`、`tensorboard`、`swanlab`、`session-log`、`session-search`、`preview`、`product-self-knowledge`、`self-awareness`、`customize`、`skill-creator`、`contributing`。

---

## 9. 标准科研项目目录结构

以下文件按需生成。

```text
<你的科研项目>/
├── CHARTER.md                    # 课题使命、目标模型列表、显存上限与模式授权
├── research-state.yaml           # 项目中枢状态、研究计划版本、预算与下一步建议
├── research-log.md               # 决策变更与研究路线时间线
├── findings.md                   # 跨轮次累积的实证发现与约束条件
├── logs/
│   ├── experiments.jsonl         # 结构化实验总账（含 tier、family、配置、CI、主指标）
│   └── failure-taxonomy.jsonl    # 错例根因分类档案
├── results.tsv                   # 表格化迭代汇总
├── .lemvo-directions.json        # 候选方向与经验记录
├── .lemvo-evidence/              # Lens 检索快照与账本
├── .lemvo-portfolio.json         # exploit / explore 双槽组合与孵化期状态
├── .lemvo-strategy-policy.json   # 策略阈值与豁免开关配置（可选）
├── .lemvo-jobs.json              # 当前正在追踪的后台作业
├── .lemvo-jobs-history.jsonl     # 所有已结束作业的历史总档
├── .lemvo-steer-queue/           # 尚未消费的原子 steer 人工指令
├── turns/                        # 每轮 work-unit.json、prompt 与策略快照
├── literature/                   # 全文阅读笔记与机制迁移表
├── outputs/                      # 研究简报、初稿、.plans/ 与 .provenance.md
└── paper/                        # 论文源码与投稿附件
```

---

<a id="paper-feedback"></a>

## 10. 论文表格、投稿准备与评审反馈

**已有运行记录时**，可以先在项目里提出这样的请求。

> 从实验记录整理主表，标明每个数字对应的运行编号、数据划分和比较条件。把暂时缺少证据的主张单独列出。核对目标会议当年的征稿说明和官方模板，先在本地准备初稿。

需要自己操作时，在项目根目录运行下面的命令。第一条查询会议信息，可能联网。日期、投稿要求和模板版本请以当年会议官网为准。表格命令从 `logs/experiments.jsonl` 读取记录，输出 JSON，其中包含 Markdown 和 LaTeX 表格文本。

```bash
ENGINE=codex  # 使用 Claude Code 时换成 claude
P="$HOME/.$ENGINE/skills/research-orchestrator/templates/paper-pipeline.py"
python3 "$P" --root . venues --domain ml
python3 "$P" --root . build-tables --format both
```

**收到评审意见后**，可以导入结构化 Markdown 或支持的 JSON 评审文件。下例使用项目内已有的 `paper/review.md` 和 `paper/main.tex`。使用 Markdown 表格时，请保留下面的英文列名，问题和建议可以用中文填写。

```markdown
| # | Finding | Severity | Suggested fix |
|---|---|---|---|
| 1 | 缺少相同训练预算下的基线 | MAJOR | 固定样本数与训练步数后补一组对照 |
```

先预览解析结果。上面的单条示例应返回 `total_critiques = 1`。核对条目后，再去掉 `--no-save` 保存到项目。

```bash
python3 "$P" --root . ingest-review paper/review.md --manuscript paper/main.tex --no-save
```

> 哪条意见会改变论文的核心判断？先用现有数据回答。能改写澄清的给出原句和改稿，确实缺证据的指出哪组对照能分清原因。和中心问题无关的扩展，请说明可以婉拒的理由。

如果导入返回 `needs_interpretation`，请直接读原报告。程序未能识别结构化条目时，不能据此宣布通过。需要交给控制器时，按[意见交接示例](../codex/skills/paper-production/references/submission.md#意见交接)整理并导入。

已读、已回复、已有实测支持是不同的状态。答应补实验后，仍要等对应结果回来再修改论断。意见升级或支持它的证据被撤回时，重新检查该问题。外部稿件评阅需另行配置和明确授权，本地导入已有意见无需上传稿件。

[许可与致谢](../README.zh-CN.md#license) · [回到目录](#目录)
