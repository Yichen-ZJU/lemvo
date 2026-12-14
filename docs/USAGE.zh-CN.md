# Lemvo 详细使用指南：核心指令与 Skill 手册

[English](USAGE.md) · **简体中文** · [英文主页](../README.md) · [中文主页](../README.zh-CN.md)

本手册介绍 **Lemvo 3.6** 在 Claude Code 和 Codex CLI 中的使用方式，包括课题启动、Lemvo Lens 与 Lemvo Peers 检索、实验决策及跨轮运行。两个 CLI 各有 114 个技能。

---

## 目录

1. [安装与环境配置](#1-安装与环境配置)
2. [自然语言入口与双运行模式](#2-自然语言入口与双运行模式)
3. [常驻后台控制器（`lemvo-run.sh`）](#3-常驻后台控制器lemvo-runsh)
4. [研究决策与实验记录](#research-decisions)
5. [Lemvo Lens、Lemvo Peers 与全文检索](#research-tools)
6. [单机研究监控台（`lemvo-console`）](#6-单机研究监控台lemvo-console)
7. [Windows 决策端 + SSH 服务器调度（`lemvo.ps1`）](#7-windows-决策端--ssh-服务器调度lemvops1)
8. [核心 Skill 分类手册（114 个共享技能）](#8-核心-skill-分类手册114-个共享技能)
9. [标准科研项目目录结构](#9-标准科研项目目录结构)

---

## 1. 安装与环境配置

在 **Linux / WSL2 的 Bash** 中操作（请先完成 `claude` 或 `codex` 登录）。

### Claude Code 端（`claude/`）

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude

bash install.sh             # 安装 114 个技能、4 个子代理及 ~/.claude/CLAUDE.md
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

### 配置 ArXiv 全文检索（ArXiv MCP）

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

在项目目录下打开 `claude` 或 `codex`，直接说出研究目标和手头已有的代码、论文或数据。以下路线供参考。

| 场景 | 示例指令 | 可选工具 |
|---|---|---|
| 开放式选题探索 | `“我想研究为什么多模态大模型在长推理链中容易产生视觉幻觉”` | Lemvo Lens · Lemvo Peers · `deep-research` · `brainstorming-research-ideas` |
| 从论文生发新方法 | `“基于这篇论文发散具体可实施的 idea，并设计对比实验”` | [从论文到方法](../claude/skills/shared-references/paper-to-method.md) → `literature-review` / `grounded-ideation` |
| 代码复现与方法迭代 | `“先复现当前目录论文的基线，再改进方法；每次实验方案先给我确认”` | `replication` → `autoresearch`（半自动 `guided`） |
| 续接已有课题 | `“继续上次的项目，分析 latest logs 并自主推进下一轮实验”` | `research-orchestrator` + `research-strategy.py` |
| 撰写论文与审稿合规 | `“把 experiments/ 里的实验整理写成 NeurIPS 初稿并做引用核验”` | `paper-narrative` → `paper-production` → `ai-use-disclosure` |

### 双模式（`.lemvo-mode`）

- **`guided`（半自动）** 在主要阶段的交接点等待你的意见。已授权的实验批次仍可自主跑完。
- **`unattended`（全自动）** 由常驻控制器在授权范围内跨轮推进。已登记的作业由本地程序等待结果，等待期间无需反复调用模型。
- 模式切换在安全交接点生效。两种模式共享项目状态、实验结果和累计资源记录。

---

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

### 常用环境变量与控制旗标

控制器读取 `.lemvo-mode` 与 `.lemvo-engine`，将当前状态写入 `.lemvo-status`，通过 `.lemvo-jobs.json` 跟踪已登记作业。`LEMVO_POLL_SEC` 默认值为 15 秒。人工指导与作业回执分别排队。切换模式保留在跑训练，配额、认证或授权问题可能需要用户介入。

---

<a id="4-策略引擎与防空转门控research-strategypyv307"></a>
<a id="research-decisions"></a>

## 4. 研究决策与实验记录

**内循环**修改实现，在可比较的条件下与基线对照。**外循环**在结果回来后重新审视原问题。比较时兼顾开销与次要指标，区分工程故障与假设不符。负结论限定在已测条件。即使最高分持平，能区分两种解释的对照或同等效果下更简单的方法，也可能改变下一步决策。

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

Lemvo 3.6 的 `macro_review_mode` 和 `idea_checkpoint_mode` 默认为 `advisory`（建议）。独立 PI 仲裁与构思锦标赛默认关闭。旧项目可以保留 `.lemvo-strategy-policy.json` 中显式指定的策略。

干预层级（`T0`–`T3`）、重复诊断次数、代理实验规模与指标平台期用于发现可能的停滞。实验规模根据研究问题选择。得到新证据后，可以改换机制、补强对照、继续有价值的诊断或进入写作。用户明确指定的复现和确认协议仍然有效。详见[研究决策](../codex/skills/research-orchestrator/references/macro-strategy.md)与[任务交接](../codex/skills/research-orchestrator/references/work-units.md)。

---

<a id="5-文献检索工具paper-searchpy-与-arxiv-mcp"></a>
<a id="research-tools"></a>

## 5. Lemvo Lens、Lemvo Peers 与全文检索

按[第 4 节](#research-decisions)设置 `T`。**Lemvo Lens** 联合检索近期论文、机制与失败条件卡片，以及本地目录中能找到的同行工作。联网查询会调用 [InsightPro](https://github.com/Einsia/InsightPro) 等外部服务，请只使用可公开的英文学术关键词。自动检索可在项目中设置 `public_query`，或在登记方向时传入 `--public-query`。检索词中不要包含私有假设、实验日志或文件路径。

```bash
python3 "$T/lemvo-lens.py" scout "visual contrastive decoding object hallucination" \
  --peers 5 --root . --save literature/scout-initial.md
```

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

零模型调用的本地网页仪表盘（Python 3.9+ 标准库，无第三方依赖），集中监控当前服务器上的多个 Claude/Codex 对话、作业进度和显卡状态：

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

## 7. Windows 决策端 + SSH 服务器调度（`lemvo.ps1`）

以 Windows 本机 Codex 作为科研决策大脑，同时让所有实验和账本留在远程 Linux GPU 服务器（详见 [desktop/README.md](../desktop/README.md)）：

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

## 8. 核心 Skill 分类手册（114 个共享技能）

`claude/skills/` 与 `codex/skills/` 提供完全一致的 **114 个技能名单**（`14 + 9 + 16 + 7 + 13 + 6 + 10 + 4 + 15 + 20 = 114`），涵盖从调研到投稿的全部环节：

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

### 三、论文叙事、正文写作与科研图表（16 个）
- `paper-narrative` / `paper-production`：构建共享叙事计划（`outputs/.plans/`）并通过 7 阶段总装流水线产出论文。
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
