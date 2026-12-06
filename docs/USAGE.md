# Lemvo Usage Guide: Commands & Skills Reference

**English** · [简体中文](USAGE.zh-CN.md) · [Repository Home](../README.md) · [中文主页](../README.zh-CN.md)

This manual covers every operational command, natural-language entrypoint, runtime script, quality gate (`v3.0.7`), and skill group across **Claude Code** and **Codex CLI** in the unified **Lemvo** repository (**114 shared skills per engine**).

---

## Table of Contents

1. [Installation & Setup](#1-installation--setup)
2. [Natural-Language Entry Points & Run Modes](#2-natural-language-entry-points--run-modes)
3. [Resident Controller (`lemvo-run.sh`)](#3-resident-controller-lemvo-runsh)
4. [Strategy Engine & Anti-Stagnation Gates (`research-strategy.py`, v3.0.7)](#4-strategy-engine--anti-stagnation-gates-research-strategypy-v307)
5. [Literature Retrieval (`paper-search.py` & ArXiv MCP)](#5-literature-retrieval-paper-searchpy--arxiv-mcp)
6. [Single-Server Web Console (`lemvo-console`)](#6-single-server-web-console-lemvo-console)
7. [Windows Workstation + SSH Server Dispatch (`lemvo.ps1`)](#7-windows-workstation--ssh-server-dispatch-lemvops1)
8. [Core Skills Reference (114 Shared Skills)](#8-core-skills-reference-114-shared-skills)
9. [Project Workspace Layout](#9-project-workspace-layout)

---

## 1. Installation & Setup

Run inside **Linux / WSL2 Bash** after installing and signing in to Claude Code (`claude`) and/or Codex CLI (`codex`).

### Claude Code (`claude/`)

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude

bash install.sh             # Install 114 skills, 4 subagents, and ~/.claude/CLAUDE.md
bash install.sh --with-mcp  # Also configure paper-retrieval MCP (arxiv + optional alphaxiv)
bash install.sh --help
```

- Existing conflicting files are backed up atomically to `~/.claude/backups/<timestamp>-<PID>/restore/`.

### Codex CLI (`codex/`)

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex

bash setup.sh install       # Back up existing ~/.codex/skills and AGENTS.md, then install
bash setup.sh uninstall     # Remove installed skills cleanly using manifest
bash setup.sh --help
```

- Existing conflicting files are backed up atomically to `~/.codex-research-backups/<timestamp>-<PID>/`.

### ArXiv Full-Text Search (ArXiv MCP)

```bash
# 1. Install uv and arxiv-mcp-server
uv tool install arxiv-mcp-server

# 2a. Register for Claude Code
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"

# 2b. Or register for Codex CLI (run inside lemvo/codex/ after initial codex sign-in)
bash scripts/register-arxiv-mcp.sh
# Custom binary path: ARXIV_MCP_SERVER=/path/to/arxiv-mcp-server bash scripts/register-arxiv-mcp.sh
```

---

## 2. Natural-Language Entry Points & Run Modes

Inside your project directory, open `claude` or `codex` and describe your goal naturally—no need to memorize skill names (`research-orchestrator` selects and composes the required skills):

| Goal | Example Prompt | Routed Skills / Workflow |
|---|---|---|
| Open-ended research | `"I want to research why VLMs hallucinate during long reasoning chains."` | `research-orchestrator` → `deep-research` → `brainstorming-research-ideas` → `experiment-forge` / `autoresearch` |
| Paper-to-method ideation | `"Develop concrete, implementable method ideas based on this paper."` | [paper-to-method](../claude/skills/shared-references/paper-to-method.md) → `literature-review` / `grounded-ideation` |
| Replicate & improve codebase | `"Reproduce the baseline here first, then propose improvements. Confirm each plan with me."` | `replication` → `autoresearch` (`guided` mode) |
| Resume existing campaign | `"Continue this project, analyze the latest logs, and run the next experiment."` | `research-orchestrator` + `research-strategy.py` |
| Paper drafting & review | `"Turn results under experiments/ into a NeurIPS draft and audit every claim."` | `paper-narrative` → `paper-production` → `ai-use-disclosure` |

### Dual Modes (`.lemvo-mode`)

- **`guided`**: Pauses at major handoffs or strategy review gates to wait for user confirmation (`advance` triggers the next turn). Approved experiment runs still execute autonomously.
- **`unattended`**: Runs continuously under the resident controller (`lemvo-run.sh`), sleeping in pure CPU code while GPU jobs execute and waking automatically when job receipts or user steers arrive.
- Switch modes at any time without restarting active GPU jobs.

---

## 3. Resident Controller (`lemvo-run.sh`)

The resident controller runs zero model calls while waiting for background GPU/CPU jobs (`LEMVO_POLL_SEC=15`, `/proc/<pid>/stat` PID-reuse verification, atomic locks, and immutable steer queues).

Script location:
- **Claude**: `RUN="$HOME/.claude/skills/research-orchestrator/templates/lemvo-run.sh"`
- **Codex**: `RUN="$HOME/.codex/skills/research-orchestrator/templates/lemvo-run.sh"`

### Subcommands

```bash
# Start background resident controller (unattended or guided)
nohup bash "$RUN" start /abs/path/to/project --engine codex --mode unattended --max-turns 500 > lemvo-controller.log 2>&1 &
# Resume existing campaign after restart
nohup bash "$RUN" start /abs/path/to/project --engine claude --mode unattended --resume > lemvo-controller.log 2>&1 &

# Inspect live mode, owner PID, active jobs, wait contract, unconsumed receipts, and queue
bash "$RUN" status /abs/path/to/project

# Switch mode dynamically (takes effect at safe handoff; spawning unattended starts controller if needed)
bash "$RUN" switch /abs/path/to/project guided
bash "$RUN" switch /abs/path/to/project unattended

# Enqueue a steer/guidance markdown note (atomically delivered on next safe turn)
bash "$RUN" steer /abs/path/to/project /path/to/guidance.md

# Advance one turn manually in guided mode (optionally with a steer file)
bash "$RUN" advance /abs/path/to/project [/path/to/guidance.md]

# Rescue a poisoned/looping CLI session while preserving research-state.yaml, budgets, and artifacts
bash "$RUN" purge /abs/path/to/project
```

### Runtime Sentinel Files & Exit Semantics

- Project sentinel files: `.lemvo-mode` (`guided`/`unattended`), `.lemvo-engine` (`codex`/`claude`), `.lemvo-status`, `.lemvo-jobs.json`, `.lemvo-jobs-history.jsonl`, `.lemvo-steer-queue/q-*.md`, `.lemvo-receipts/*.json`.
- Control terminal markers recognized by `lemvo-run.sh`: `CAMPAIGN-DONE` (`COMPLETED`), `HOLD*` (`WAITING_USER`), `BLOCKED*` (`BLOCKED`), `STOP`.

---

## 4. Strategy Engine & Anti-Stagnation Gates (`research-strategy.py`, v3.0.7)

Path: `skills/research-orchestrator/templates/research-strategy.py` (invoked automatically by `work-unit.py prepare/settle` on every turn, and callable directly).

### CLI Subcommands

```bash
STRAT="$HOME/.codex/skills/research-orchestrator/templates/research-strategy.py"

# 1. Analyze full ledger (outputs human-readable RESEARCH STRATEGY LEDGER or JSON)
python3 "$STRAT" analyze --root . [--json]

# 2. Check duplicate experiment config fingerprint before launching GPU jobs (exit 0=new, exit 2=duplicate)
python3 "$STRAT" check-dup --root . --family <family_id> --config-json '{"lr":1e-5,"seed":42}'

# 3. Record structured experiment outcome into logs/experiments.jsonl
python3 "$STRAT" log-experiment --root . --exp-id <exp_id> --family <family_id> \
  --tier T2 --config-json '{"method":"crop_opd"}' --metric 0.68 --outcome KEEP --significant true

# 4. Manage orthogonal exploit/explore portfolio slots
python3 "$STRAT" portfolio-set --root . --slot explore --family latent_ctrl \
  --tier T3 --incubation-budget 3 --hypothesis "Contrastive visual gating" --status active

# 5. Record error failure taxonomy
python3 "$STRAT" record-failure-taxonomy --root . --turn-id <turn_id> \
  --summary "Errors concentrated on small-object counting" --modes-json '[{"mode":"small_object","count":18}]'
```

### Intervention Tiers (`T0`–`T3`) & Four Automatic Gates (v3.0.7)

- **`T0`**: Baselines, seed replications, pure step/compute scaling (`seedvar`, `budget2x`), bug fixes, diagnostics.
- **`T1`**: Hyperparameters, loss weights, checkpoint soups, curriculum order tweaks.
- **`T2`**: New objective/loss formulation, counterfactual data/supervision construction, new verifier/decoding mechanism.
- **`T3`**: Architectural redesign, representation/activation-space intervention, multi-stage problem reformulation.

`work-unit.py` automatically injects warnings or triggers a fresh `macro_review` turn when stagnation is detected:

| Gate | Trigger Condition (Default Policy) | What It Forces | Opt-Out / Knob (`.lemvo-strategy-policy.json`) |
|---|---|---|---|
| **Plateau Review (`OUTER_MACRO_REVIEW`)** | `streak_since_last_review >= 5` (advisory default; auto-escalates to hard gate after sustained non-`T0` stagnation) | Synthesize failure taxonomy, close saturated families, pivot to `T2`/`T3` | `macro_review_threshold`, `macro_review_mode` (`advisory` / `gate`), `noise_band` |
| **Sandbox Graduation (`SANDBOX_GRADUATION_GATE`)** | `>= 6` toy/synthetic/micro-scale runs (including `scenes`/`pairs`/`n_pairs`/`reviewed_targets <= 64`, `<= 20` steps, and interleaved `T0` retention checks) | Graduate from toy/micro checks to the full charter benchmark | `max_consecutive_toy_runs` (`6`), `allow_synthetic_campaign: true` |
| **Model-Scale Graduation (`MODEL_SCALE_GRADUATION_GATE`)** | `>= 5` consecutive `< 2.0B` proxy runs when `CHARTER.md` declares larger VRAM-feasible target models (`2B`/`4B`/`7B+`) | Promote intervention to target-scale model instead of tuning `<2B` proxies | `max_small_model_runs` (`5`), `target_min_model_b`, `allow_small_model_campaign: true` |
| **Diagnostic Churn (`DIAGNOSTIC_CHURN_GATE`)** | `>= 8` consecutive diagnostic/factorial/probe/sensitivity/smoke runs (also prevents metric-scope rotation from clearing `incremental_streak`) | Converge diagnostics into one falsifiable `T2`/`T3` test on locked primary metric | `max_consecutive_diagnostic_runs` (`8`) |
| **Unlogged Job Backfill** | `completed_experiments == 0` with `>= 3` succeeded `.lemvo-jobs-history.jsonl` runs (or heavily under-logged ratio) | Backfills scale/fidelity/diagnostic telemetry and emits `UNLOGGED JOB TELEMETRY WARNING` | Log every completed run to `logs/experiments.jsonl` |

---

## 5. Literature Retrieval (`paper-search.py` & ArXiv MCP)

Search order: **ArXiv MCP** (`mcp__arxiv__*`, local, zero API key) → **AlphaXiv MCP** (if configured) → **CLI / Web fallback** (with `.provenance.md` recording).

```bash
PSEARCH="$HOME/.codex/skills/research-orchestrator/templates/paper-search.py"

python3 "$PSEARCH" search "visual on-policy distillation grounding" --limit 5
python3 "$PSEARCH" read 2505.21523 --mode full --section "Method|Experiments" --query "attention" --save literature/paper-notes.md
python3 "$PSEARCH" similar 2505.21523 --limit 5
```

---

## 6. Single-Server Web Console (`lemvo-console`)

Zero-LLM local web dashboard for monitoring all live Claude/Codex conversations, `.lemvo-jobs.json` runs, and GPU state on one Linux host (Python 3.9+ stdlib only):

```bash
python3 console/install.py
~/.local/bin/lemvo-console start [--allow-controls] [--warn-seconds 1800]
~/.local/bin/lemvo-console url        # Prints http://127.0.0.1:8765/?token=...
~/.local/bin/lemvo-console status
~/.local/bin/lemvo-console stop       # Stops only the dashboard; training continues
```

Optional explicit process/progress binding from scripts:

```bash
lemvo-console register /path/to/project
lemvo-console launch --engine claude --project /path/to/project -- claude
lemvo-console attach --pid 12345 --engine codex --project /path/to/project --transcript /path/to/session.jsonl
lemvo-console progress --project /path/to/project --run-id run1 --pid 12345 --phase training --current 120 --total 300 --unit steps
```

Windows SSH tunnel shortcut (PowerShell): `./console/Open-LemvoConsole.ps1 -SshHost user@host -SshPort 22`. Full guide: [console/README.md](../console/README.md) · [console/README.zh-CN.md](../console/README.zh-CN.md).

---

## 7. Windows Workstation + SSH Server Dispatch (`lemvo.ps1`)

Run research decisions using local Windows Codex CLI while keeping datasets, GPUs, and authoritative files on remote SSH Linux servers (see [desktop/README.md](../desktop/README.md)):

```powershell
python desktop/install.py
$Lemvo = "$HOME/.lemvo-desktop/lemvo.ps1"

& $Lemvo register proj-a --host user@server --port 22 --project /home/user/proj-a `
  --runtime /home/user/.codex/skills/research-orchestrator/templates/lemvo-run.sh
& $Lemvo start-worker
& $Lemvo steer proj-a --message "Start 4B baseline on GPUs 0-1."
& $Lemvo start proj-a --mode unattended
& $Lemvo status proj-a
& $Lemvo mode proj-a --mode guided
& $Lemvo advance proj-a

# Safe handoff before shutting down or sleeping Windows (training stays untouched on server)
& $Lemvo handoff all --to server --wait 600
& $Lemvo stop-worker
```

---

## 8. Core Skills Reference (114 Shared Skills)

Both `claude/skills/` and `codex/skills/` ship the exact same **114 skills** across 10 topic groups (`14 + 9 + 16 + 7 + 13 + 6 + 10 + 4 + 15 + 20 = 114`):

### Research Strategy, Literature & Ideation (14)
- `research-orchestrator`: Top-level double-loop coordinator (`INNER LOOP` experiments + `OUTER_MACRO_REVIEW` synthesis + strategy gates).
- `deep-research`: Multi-source full-text investigation outputting cited reports + `.provenance.md`.
- `literature-review` / `systematic-review`: Narrative literature synthesis, PRISMA 2020 systematic reviews, bias appraisal (RoB 2 / ROBINS-I), and meta-analysis.
- `source-comparison` / `summarize` / `pdf-explore`: Side-by-side claim comparison across papers, windowed long-PDF summarization, and cross-page evidence extraction.
- `brainstorming-research-ideas` / `creative-thinking-for-research`: Structured ideation via mechanism transfer, inversion, and bottleneck analysis.
- `idea-evaluator` / `alpha-research` / `academic-research-suite` / `watch` / `a-evolve`: Five-dimension proposal gating, AlphaXiv semantic lookup, recurring topic tracking, and LLM-driven agent evolution.

### Experiment Execution, Recipes & Packages (9)
- `autoresearch`: In-place modify → measure → keep/revert optimization loop with `incubate`/`leap` moves and regression checks.
- `experiment-forge`: Packages a hypothesis into a standalone Karpathy-style package (`program.md`, locked eval, editable model/training files, `results.tsv`).
- `replication` / `ml-training-recipe`: Bounded-budget baseline reproduction and paper/dataset-grounded training recipe search.
- `experiment-queue` / `experiment-watchdog` / `monitor-experiment` / `run-experiment` / `jobs`: Detached GPU job queues, `/proc` health watches, and terminal receipt management.

### Paper Narrative, Writing & Figures (16)
- `paper-narrative` / `paper-production`: Shared narrative planning (`outputs/.plans/`) and the 7-stage manuscript assembly pipeline.
- `intro-drafter` / `paper-writing` / `ml-paper-writing` / `research-paper-writing` / `systems-paper-writing`: Structured intro logic chains, NeurIPS/ICML LaTeX templates, paragraph-level topic discipline, and reverse outlining.
- `tech-paper-template` / `benchmark-paper-template`: Skeletons for technical and benchmark papers.
- `style-calibration` / `anti-defensive-writing` / `anti-defensive-writing-en`: Author voice matching and removing brittle/defensive phrasing.
- `academic-plotting` / `figure-style` / `figure-composer` / `presenting-conference-talks`: Publication figures, visual hierarchy styling, and conference talk decks.

### Review, Audit & Compliance (7)
- `research-review` / `pre-submission-reviewer`: Adversarial technical critique (`FATAL`/`MAJOR`/`MINOR`) and pre-submission polish.
- `paper-code-audit`: Audits a paper's claims line-by-line against its public codebase.
- `ai-use-disclosure`: Generates venue-compliant AI usage disclosure statements (NeurIPS, ICLR, ICML, ACL, Nature, Science).
- `sudis-rebuttal-with-me` / `sudis-neurips-rebuttal-with-me` / `sudis-arr-rebuttal-with-me`: Structured rebuttal workflows.

### Specialist Domain & Engineering Skills (68 across 6 groups)
- **Fine-tuning, Distributed Training & RL Alignment (13)**: `peft`, `unsloth`, `llama-factory`, `grpo-rl-training`, `openrlhf`, `simpo`, `deepspeed`, `pytorch-fsdp2`, `megatron-core`, `accelerate`, `torchtitan`, `litgpt`, `nanogpt`.
- **Multimodal & Vision (6)**: `clip`, `llava`, `blip-2`, `whisper`, `segment-anything`, `stable-diffusion`.
- **Efficiency, Distillation & Quantization (10)**: `flash-attention`, `knowledge-distillation`, `model-pruning`, `long-context`, `moe-training`, `awq`, `gptq`, `gguf`, `hqq`, `bitsandbytes`.
- **Mechanistic Interpretability & Evaluation (4)**: `transformer-lens`, `saelens`, `lm-evaluation-harness`, `nemo-evaluator`.
- **Biology & Molecules (15)**: `alphafold2`, `boltz`, `chai1`, `diffdock`, `esmfold2`, `evo2`, `fair-esm2`, `openfold3`, `proteinmpnn`, `solublempnn`, `ligandmpnn`, `scgpt`, `scvi-tools`, `borzoi`, `indication-dossier`.
- **Compute, Endpoints, Tracking & Workspace (20)**: `compute-env-setup`, `remote-compute-ssh`, `remote-compute-modal`, `modal-compute`, `runpod-compute`, `docker`, `managed-model-endpoints`, `using-model-endpoint`, `weights-and-biases`, `mlflow`, `tensorboard`, `swanlab`, `session-log`, `session-search`, `preview`, `product-self-knowledge`, `self-awareness`, `customize`, `skill-creator`, `contributing`.

---

## 9. Project Workspace Layout

```text
<your-research-project>/
├── CHARTER.md                    # Research mission, target models, VRAM budget, mode authorization
├── research-state.yaml           # Central state, current plan, budgets, next task
├── research-log.md               # Chronological decision & plan-change log
├── findings.md                   # Cumulative verified findings & constraints across turns
├── logs/
│   ├── experiments.jsonl         # Structured experiment ledger (tier, family, config, CI, metrics)
│   └── failure-taxonomy.jsonl    # Root-cause error breakdown records
├── results.tsv                   # Tabular iteration summary
├── .lemvo-portfolio.json         # exploit / explore slot state & incubation budget
├── .lemvo-strategy-policy.json   # Optional threshold & opt-out overrides
├── .lemvo-jobs.json              # Currently tracked background jobs
├── .lemvo-jobs-history.jsonl     # Append-only terminal job archive (auto-backfilled in v3.0.7)
├── .lemvo-steer-queue/           # Pending atomic guidance messages
├── turns/                        # Per-turn work-unit.json, prompt, strategy snapshots, receipts
├── literature/                   # Full-text paper notes & transfer maps
├── outputs/                      # Research briefs, drafts, .plans/, .provenance.md sidecars
└── paper/                        # Manuscript source & compiled outputs
```
