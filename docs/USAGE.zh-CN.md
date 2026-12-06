# Lemvo 详细使用指南：核心指令与 Skill 手册

[English](USAGE.md) · **简体中文** · [英文主页](../README.md) · [中文主页](../README.zh-CN.md)

本手册汇总 **Lemvo** 统一仓库下 **Claude Code** 与 **Codex CLI** 两端共用的安装脚本、自然语言入口、后台控制器、v3.0.7 策略门控 CLI、控制台、Windows 桌面调度以及全部核心 **114 个科研技能（Skills）**。

---

## 目录

1. [安装与环境配置](#1-安装与环境配置)
2. [自然语言入口与双运行模式](#2-自然语言入口与双运行模式)
3. [常驻后台控制器（`lemvo-run.sh`）](#3-常驻后台控制器lemvo-runsh)
4. [策略引擎与防空转门控（`research-strategy.py`，v3.0.7）](#4-策略引擎与防空转门控research-strategypyv307)
5. [文献检索工具（`paper-search.py` 与 ArXiv MCP）](#5-文献检索工具paper-searchpy-与-arxiv-mcp)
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
bash install.sh --with-mcp  # 同步配置论文检索 MCP（arxiv 主后端 + 可选 alphaxiv）
bash install.sh --help
```

- 原有同名配置会自动原子备份至 `~/.claude/backups/<时间戳>-<PID>/restore/`。

### Codex CLI 端（`codex/`）

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex

bash setup.sh install       # 备份原有 ~/.codex/skills 与 AGENTS.md 后安装
bash setup.sh uninstall     # 按安装清单干净卸载并还原备份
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

在项目目录下打开 `claude` 或 `codex`，**无需背诵技能名称**，直接用中文或英文下达需求，总控技能 `research-orchestrator` 会自动调度下层工具链：

| 场景 | 示例指令 | 自动路由流程 |
|---|---|---|
| 开放式选题探索 | `“我想研究为什么多模态大模型在长推理链中容易产生视觉幻觉”` | `research-orchestrator` → `deep-research` → `brainstorming-research-ideas` → `experiment-forge` / `autoresearch` |
| 从论文生发新方法 | `“基于这篇论文发散具体可实施的 idea，并设计对比实验”` | [从论文到方法](../claude/skills/shared-references/paper-to-method.md) → `literature-review` / `grounded-ideation` |
| 代码复现与方法迭代 | `“先复现当前目录论文的基线，再改进方法；每次实验方案先给我确认”` | `replication` → `autoresearch`（半自动 `guided`） |
| 续接已有课题 | `“继续上次的项目，分析 latest logs 并自主推进下一轮实验”` | `research-orchestrator` + `research-strategy.py` |
| 撰写论文与审稿合规 | `“把 experiments/ 里的实验整理写成 NeurIPS 初稿并做引用核验”` | `paper-narrative` → `paper-production` → `ai-use-disclosure` |

### 双模式（`.lemvo-mode`）

- **`guided`（半自动）**：每个主要阶段或审查节点停下来向你汇报，等待人工确认或 `steer`/`advance` 推进；已批准的单轮训练仍在后台完整跑完。
- **`unattended`（全自动）**：配合 `lemvo-run.sh` 无人值守运行；等待 GPU 实验期间**零模型调用**（15 秒纯 CPU 心跳查验 `/proc` 与结果回执），任务完成后自动唤醒引擎分析与决策。
- 两种模式共享同一套状态、预算与实验日志，可随时热切换，不中断在跑训练。

---

## 3. 常驻后台控制器（`lemvo-run.sh`）

`lemvo-run.sh` 是实现跨轮次挂机、低 token 消耗与故障恢复的核心守护脚本，支持并发互斥锁、`/proc/<pid>/stat` 进程复用校验以及原子 `steer` 队列。

脚本路径：
- **Claude 端**：`RUN="$HOME/.claude/skills/research-orchestrator/templates/lemvo-run.sh"`
- **Codex 端**：`RUN="$HOME/.codex/skills/research-orchestrator/templates/lemvo-run.sh"`

### 全部常用子命令

```bash
# 启动常驻控制器（可选 guided / unattended，默认最大轮数 500）
nohup bash "$RUN" start /abs/project/path --engine codex --mode unattended --max-turns 500 > lemvo-controller.log 2>&1 &
# 从断点恢复续跑
nohup bash "$RUN" start /abs/project/path --engine claude --mode unattended --resume > lemvo-controller.log 2>&1 &

# 查看运行状态（当前模式、引擎、主控 PID、活作业、未消费回执、待读 steer 队列）
bash "$RUN" status /abs/project/path

# 在不停训的前提下切换半自动 / 全自动（切回 unattended 且无主控时会自动后台拉起）
bash "$RUN" switch /abs/project/path guided
bash "$RUN" switch /abs/project/path unattended

# 不打断当前轮次，向原子指导队列追加人工指令（下个安全边界自动注入）
bash "$RUN" steer /abs/project/path /path/to/guidance.md

# 在 guided 模式下手动放行下一轮（可顺带附带一份 steer 指导）
bash "$RUN" advance /abs/project/path [/path/to/guidance.md]

# 救援被污染或卡死的旧会话（归档会话历史并清空 SID，保留 research-state.yaml、预算与实验结果）
bash "$RUN" purge /abs/project/path
```

### 常用环境变量与控制旗标

- 环境变量：`LEMVO_POLL_SEC`（心跳检测间隔，默认 `15` 秒）、`MAX_TURNS`（默认 `500`）。
- 引擎终态标记：`CAMPAIGN-DONE`（完成）、`HOLD*`（转 `WAITING_USER` 待人）、`BLOCKED*`（阻塞）、`STOP`。

---

## 4. 策略引擎与防空转门控（`research-strategy.py`，v3.0.7）

位于 `skills/research-orchestrator/templates/research-strategy.py`。每轮 `work-unit.py` 派发前自动执行分析并生成 `RESEARCH STRATEGY LEDGER`，也支持在终端直接调用：

### CLI 子命令

```bash
STRAT="$HOME/.codex/skills/research-orchestrator/templates/research-strategy.py"

# 1. 分析实验台账与门控状态（默认输出摘要文本，加 --json 输出完整结构化快照）
python3 "$STRAT" analyze --root . [--json]

# 2. 启动实验前做配置指纹去重检查（返回 0=新配置，返回 2=与已有实验重复）
python3 "$STRAT" check-dup --root . --family <family_id> --config-json '{"lr":1e-5,"seed":42}'

# 3. 规范写入一条已完成实验到 logs/experiments.jsonl
python3 "$STRAT" log-experiment --root . --exp-id <exp_id> --family <family_id> \
  --tier T2 --config-json '{"method":"crop_opd"}' --metric 0.68 --outcome KEEP --significant true

# 4. 设置/更新双槽探索组合（exploit 守成槽 / explore 探索槽，含孵化期保护）
python3 "$STRAT" portfolio-set --root . --slot explore --family latent_ctrl \
  --tier T3 --incubation-budget 3 --hypothesis "Contrastive visual gating" --status active

# 5. 落盘错例根因分类（Failure Taxonomy）
python3 "$STRAT" record-failure-taxonomy --root . --turn-id <turn_id> \
  --summary "失败主要集中在小目标计数" --modes-json '[{"mode":"small_object","count":18}]'
```

### 干预层级（`T0`–`T3`）与四重防空转门控（v3.0.7）

- **`T0`**：基线复现、换随机种子、纯加步数/算力（`2x`/`3x`）、修工程 bug、诊断检查。
- **`T1`**：调学习率/loss 系数、权重合并（soup）、课程顺序微调等小技巧。
- **`T2`**：新目标函数/算法机制、改变有效监督/反馈的数据构造、新的校验或搜索策略。
- **`T3`**：架构级改造、表征空间或干预空间重构、问题重建模。

运行时在策略触发时自动注入警告或强制切出独立复盘轮（`macro_review`）：

| 门控名称 | 默认触发条件 | 强制纠正动作 | 可配置项 / 豁免（`.lemvo-strategy-policy.json`） |
|---|---|---|---|
| **平台期复盘门（`OUTER_MACRO_REVIEW`）** | `streak_since_last_review >= 5`（默认先提示 `PLATEAU ADVISORY`，长期无非 `T0` 突破时自动升级强制复盘） | 做错例根因分类、关闭饱和家族、强制转向 `T2`/`T3` 新机制 | `macro_review_threshold`、`macro_review_mode`（`advisory`/`gate`）、`noise_band` |
| **微缩/玩具毕业门（`SANDBOX_GRADUATION_GATE`）** | 连续微缩/合成实验达 `6` 次（含 `scenes`/`pairs`/`n_pairs`/`reviewed_targets <= 64`、`<= 20` 步试点，且单次 `T0` 保留性评测不再洗白计数） | 强制毕业到完整真实基准与正规训练预算 | `max_consecutive_toy_runs`（`6`）、`allow_synthetic_campaign: true` |
| **小模型升级门（`MODEL_SCALE_GRADUATION_GATE`）** | `CHARTER.md` 已有显存可跑的 `2B`/`4B`/`7B+` 模型，却连续 `>= 5` 次滞留 `< 2.0B` 代理模型 | 停止调 `<2B` 小模型，直接升至目标规模模型跑主基准 | `max_small_model_runs`（`5`）、`target_min_model_b`、`allow_small_model_campaign: true` |
| **反诊断空转门（`DIAGNOSTIC_CHURN_GATE`）** | 连续 `>= 8` 次诊断/因子拆解/探针/敏感性/smoke 运行（并封堵通过换新指标名清零停滞计数的漏洞） | 停止散点诊断，收敛为一项固定主基准下的可证伪 `T2`/`T3` 改动 | `max_consecutive_diagnostic_runs`（`8`） |
| **未记账作业兜底回填** | 正式台账为 0 但 `.lemvo-jobs-history.jsonl` 已累计 `>= 3` 个成功作业（或严重漏记） | 自动从作业历史与结果 JSON 回填规模/保真度/诊断遥测，注入 `UNLOGGED JOB TELEMETRY WARNING` | 每轮完成必须写入 `logs/experiments.jsonl` |

---

## 5. 文献检索工具（`paper-search.py` 与 ArXiv MCP）

检索优先级：**ArXiv MCP**（`mcp__arxiv__*`，本地无 key）→ **AlphaXiv MCP**（可选增强）→ **脚本/网页兜底**（并在 `.provenance.md` 留痕）。

```bash
PSEARCH="$HOME/.codex/skills/research-orchestrator/templates/paper-search.py"

python3 "$PSEARCH" search "visual on-policy distillation grounding" --limit 5
python3 "$PSEARCH" read 2505.21523 --mode full --section "Method|Experiments" --query "attention" --save literature/paper-notes.md
python3 "$PSEARCH" similar 2505.21523 --limit 5
```

---

## 6. 单机研究监控台（`lemvo-console`）

零模型调用的本地网页仪表盘（Python 3.9+ 标准库，无第三方依赖），集中监控当前服务器上的多个 Claude/Codex 对话、作业进度和显卡状态：

```bash
python3 console/install.py
~/.local/bin/lemvo-console start [--allow-controls] [--warn-seconds 1800]
~/.local/bin/lemvo-console url        # 输出带 token 的 http://127.0.0.1:8765/?token=...
~/.local/bin/lemvo-console status
~/.local/bin/lemvo-console stop       # 仅关闭网页监控台，后台科研实验继续运行
```

常用会话登记与进度上报命令：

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
& $Lemvo steer proj-a --message "使用 4B 模型在 GPU 0 上启动全量基线。"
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
- `research-orchestrator`：科研双循环总控（内循环实验验证 + 外循环错例反思 + v3.0.7 四重门控）。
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
├── .lemvo-portfolio.json         # exploit / explore 双槽组合与孵化期状态
├── .lemvo-strategy-policy.json   # 策略阈值与豁免开关配置（可选）
├── .lemvo-jobs.json              # 当前正在追踪的后台作业
├── .lemvo-jobs-history.jsonl     # 所有已结束作业的历史总档（v3.0.7 支持自动回填）
├── .lemvo-steer-queue/           # 尚未消费的原子 steer 人工指令
├── turns/                        # 每轮 work-unit.json、prompt 与策略快照
├── literature/                   # 全文阅读笔记与机制迁移表
├── outputs/                      # 研究简报、初稿、.plans/ 与 .provenance.md
└── paper/                        # 论文源码与投稿附件
```
