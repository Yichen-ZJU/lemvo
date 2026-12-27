# Lemvo Usage Guide: Commands & Skills Reference

**English** · [简体中文](USAGE.zh-CN.md) · [Repository Home](../README.md) · [中文主页](../README.zh-CN.md)

This guide covers **Lemvo 4.1** for Claude Code and Codex CLI. It explains how to start a study, use Lemvo Lens and Lemvo Peers, interpret results and run experiments across turns. Each CLI has 115 skills.

---

## Table of Contents

1. [Installation & Setup](#1-installation--setup)
2. [Natural-Language Entry Points & Run Modes](#2-natural-language-entry-points--run-modes)
3. [Resident Controller (`lemvo-run.sh`)](#3-resident-controller-lemvo-runsh)
4. [Research decisions and experiment records](#research-decisions)
5. [Lemvo Lens, Lemvo Peers and full-text retrieval](#research-tools)
6. [Single-Server Web Console (`lemvo-console`)](#6-single-server-web-console-lemvo-console)
7. [Windows Workstation + SSH Server Dispatch (`lemvo.ps1`)](#7-windows-workstation--ssh-server-dispatch-lemvops1)
8. [Core Skills Reference (115 Shared Skills)](#8-core-skills-reference-115-shared-skills)
9. [Project Workspace Layout](#9-project-workspace-layout)

---

## 1. Installation & Setup

Run inside **Linux / WSL2 Bash** after installing and signing in to Claude Code (`claude`) and/or Codex CLI (`codex`).

### Claude Code (`claude/`)

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude

bash install.sh             # Install 115 skills, 4 subagents, and ~/.claude/CLAUDE.md
# Optional alternative: bash install.sh --with-mcp
bash install.sh --help
```

- Existing conflicting files are backed up atomically to `~/.claude/backups/<timestamp>-<PID>/restore/`.

### Codex CLI (`codex/`)

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex

bash setup.sh install       # Back up existing ~/.codex/skills and AGENTS.md, then install
# To uninstall later, run bash setup.sh uninstall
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

Start `claude` or `codex` in your project directory. Describe the goal and any existing code, papers or data. These examples show possible routes.

| Goal | Example Prompt | Possible tools |
|---|---|---|
| Open-ended research | `"I want to research why VLMs hallucinate during long reasoning chains."` | Lemvo Lens · Lemvo Peers · `deep-research` · `brainstorming-research-ideas` |
| Paper-to-method ideation | `"Develop concrete, implementable method ideas based on this paper."` | [paper-to-method](../claude/skills/shared-references/paper-to-method.md) → `literature-review` / `grounded-ideation` |
| Replicate & improve codebase | `"Reproduce the baseline here first, then propose improvements. Confirm each plan with me."` | `replication` → `autoresearch` (`guided` mode) |
| Resume existing campaign | `"Continue this project, analyze the latest logs, and run the next experiment."` | `research-orchestrator` + `research-strategy.py` |
| Paper drafting & review | `"Turn results under experiments/ into a NeurIPS draft and audit every claim."` | `paper-production` → `paper-story` → `ai-use-disclosure` |

### From results to a paper

Try “Find the most consequential result, compare it with the strongest competing explanation, and write a sentence I could put in the abstract.” You can also ask for just an introduction or a submission review. A full draft reuses one argument plan. Run `python scripts/find_cases.py --venue CVPR --oral 缓存` in the `paper-story` directory to search 56 local writing examples. Examples guide exposition and supply no evidence for your claims.

State the observed benefit separately from its proposed cause. Decline optional runs that cannot change the argument. Keep material counterexamples and fair comparisons where readers weigh the claim. Drafting alone never authorizes training, uploading a manuscript or submitting it.


### Dual Modes (`.lemvo-mode`)

- **`guided`** pauses at major handoffs for your input. Authorized experiment batches can finish in the meantime.
- **`unattended`** lets the resident controller continue across turns within your authorization. A registered job can finish while a local process waits for its result without polling a model.
- A mode change takes effect at a safe handoff. Both modes use the same project state, measurements and cumulative resource records.

---

## 3. Resident Controller (`lemvo-run.sh`)

Initialize the project, finish the interactive turn and open a persistent Linux terminal such as tmux in the project directory. Select your installed engine. Run one controller per project.

### Subcommands

```bash
ENGINE=codex  # codex | claude
T="$HOME/.$ENGINE/skills/research-orchestrator/templates"
RUN="$T/lemvo-run.sh"

bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

`supervise` keeps a foreground parent that can restart a crashed controller while the parent survives. Use `start` instead for a regular controller. The default turn limit is `unlimited`. Add `--max-turns N` for an explicit cap. After a host reboot or loss of the parent, check status before restarting. See [runtime recovery](../codex/skills/research-orchestrator/references/runtime-recovery.md).

In another terminal, set `ENGINE`, `T` and `RUN` as above in the same project. Choose the command you need.

| Action | Command |
|---|---|
| Check status or inspect the installed runtime | `bash "$RUN" status "$PWD"` or `bash "$RUN" doctor "$PWD"` |
| Pause at the next handoff | `bash "$RUN" switch "$PWD" guided` |
| Allow one guided turn | `bash "$RUN" advance "$PWD"` |
| Resume automatic work | `bash "$RUN" switch "$PWD" unattended` |
| Queue instructions for the next eligible turn | `bash "$RUN" steer "$PWD" guidance.md` |

### Runtime Sentinel Files & Exit Semantics

The controller reads `.lemvo-mode` and `.lemvo-engine`, reports its state in `.lemvo-status` and tracks registered jobs in `.lemvo-jobs.json`. Guidance and result receipts are queued separately. A healthy training job continues through a mode change. Quota, authentication or permission problems can require intervention.

---

<a id="4-strategy-engine--anti-stagnation-gates-research-strategypy-v307"></a>
<a id="research-decisions"></a>

## 4. Research decisions and experiment records

The **inner loop** changes an implementation and measures it against a suitable baseline. The **outer loop** revisits the question when results arrive. Compare runs with matching evaluation conditions, include costs and trade-offs, and distinguish an implementation error from evidence about a hypothesis. A failure applies to the conditions tested. An informative comparison or simpler method can change the next decision even when the best score stays flat.

### CLI Subcommands

Use the installed templates from your project directory. The same `T` works for the retrieval commands below.

```bash
ENGINE=codex  # codex | claude
T="$HOME/.$ENGINE/skills/research-orchestrator/templates"
STRAT="$T/research-strategy.py"
python3 "$STRAT" analyze --root . --json
python3 "$STRAT" direction-list --root . --json
python3 "$STRAT" check-dup --root . --family blur --config-json '{"sigma":0.8,"seed":42}'
```

The last command compares an example configuration with existing records. For real measurements, use `log-experiment --help` to inspect the fields. Record actual run IDs, controls, split, metric direction and cost. Directions and alternatives can be recorded with `direction-add` and revisited with `direction-pivot`.

<a id="intervention-tiers-t0t3--four-automatic-gates-v307"></a>

### Reading the recommendations

Lemvo 4.1 defaults to `advisory` for `macro_review_mode` and `idea_checkpoint_mode`. The PI arbiter and ideation tournament are off by default. Earlier projects can retain explicit settings in `.lemvo-strategy-policy.json`.

Tier labels (`T0`–`T3`), repeated diagnostics, proxy scale and plateaus help identify where work may be stuck. They do not impose a universal sequence of experiment sizes. New results can justify a different mechanism, a stronger comparison, another diagnostic, or a draft. Explicit replication and confirmation protocols still apply. See [research decisions](../codex/skills/research-orchestrator/references/macro-strategy.md) and [task handoffs](../codex/skills/research-orchestrator/references/work-units.md).

---

<a id="5-literature-retrieval-paper-searchpy--arxiv-mcp"></a>
<a id="lens-survey"></a>

### Use previous findings to design the next experiment

Ask Lemvo to study birdsong recognition across recording sites, identify methods that depend on the recording environment and design a test for a transferable idea. Lens Discovery can survey several angles, develop a hypothesis from local observations and check it against source passages and Peers.

To run the tools manually from your project, use only public academic search terms.

~~~bash
python3 "$T/lemvo-lens.py" survey "bird species recognition" --angle "background bias image classification" --angle "birdsong acoustic classification" --angle "audio domain generalization" --save literature/survey.json
python3 "$T/lemvo-lens.py" scout "birdsong background bias" --survey literature/survey.json --read 12 --brief --save literature/scout-initial.md
~~~

A survey combines up to four searches of up to 20 papers each and deduplicates arXiv IDs. Set `--focus` to adjust the shortlist from its default of 12. Use `--read` to attempt passage retrieval for up to 20 papers. With `--read 20` the selection can grow beyond the default shortlist. An explicit `--papers 6` still caps it at six. The report explains shortfalls and distinguishes full texts, matched excerpts, overviews and abstracts. Local challenges reuse the selected passages with their locations. Peers separates title matches, partial or metadata leads and survey analogies. Verify comparability before treating any hit as a direct baseline. Use `--brief` for a compact reply. Routine Lens Evolution can work from the latest results and use `scout "<topic>" --brief` for a quick lookup.

To refresh shared notes as results arrive, enable `sync_on_settle` for a source in the [experience configuration](../codex/skills/research-orchestrator/references/lens-experience.md). Use `follow_replications` on an approved note to track paired replications across seeds. Cross-project sharing is off by default.

<a id="lens-4"></a>

### Design a method before consulting other projects

Ask Lemvo to propose an operation from the current results, predict when it should help and compare it with the closest implementation. The next test should expose where the predictions differ. In an open study, the work unit provides a local lookup. A requested replication or confirmation keeps its original protocol.

You can also try it manually from your project, using `T` from section 4.

```bash
python3 "$T/lemvo-lens.py" challenge --candidate "Select papers by unanswered questions. Changing only the evidence should change the selection."
```

The command uses local material. A match depends on the papers or notes already available. An empty result leaves you free to proceed or look up public terms in section 5. The lookup starts no model of its own. Its output still uses context in your current session.

[Cross-project experience](../codex/skills/research-orchestrator/references/lens-experience.md) is off by default. To opt in, set `LEMVO_EXPERIENCE_SPACE` to a private configuration outside your projects, authorize source, target and engine, then run `python3 "$T/experience-store.py" build`. Use `shadow` to inspect matching before switching to `on`. Source observations can suggest a test. Your project's own results determine what it can claim.

<a id="research-tools"></a>

## 5. Lemvo Lens, Lemvo Peers and full-text retrieval

Set `T` as in [section 4](#research-decisions). **Lemvo Lens** combines recent papers, mechanism and failure-mode cards, and available local peer matches. It uses external services including [InsightPro](https://github.com/Einsia/InsightPro). Use only public English keywords. For automatic lookups, specify a safe `public_query` on the project or `--public-query` on a direction. Keep private hypotheses, logs and file paths out of queries.

```bash
python3 "$T/lemvo-lens.py" scout "visual contrastive decoding object hallucination" \
  --peers 5 --root . --save literature/scout-initial.md
```

**Lemvo Peers** can search accepted papers locally. Obtain the optional [P-Accept catalog](https://github.com/mikutyan4/P-Accept/tree/main/data/presets) separately. Place `manifest.json` and the compressed data files in `~/.lemvo/peer-catalog/` or set `LEMVO_PEER_CATALOG_DIR` to their directory. The following commands run offline. `--year` selects the latest covered year up to the year supplied.

```bash
python3 "$T/lemvo-peers.py" list
python3 "$T/lemvo-peers.py" search "visual contrastive decoding" --venue CVPR --year 2025 --limit 5
```

Adding `--enrich 2` requests metadata online for the top two hits. A title helps locate a paper. Read its methods and limitations before choosing a baseline. If a source is unavailable, continue with available evidence and record the gap. Optional external manuscript review via `lemvo-peers.py evaluate` requires a separate `p-accept` executable and explicit permission to share the manuscript. Its scores inform revisions without controlling experiments.

**Full text.** Use the optional arXiv MCP setup in section 1 or the online paper reader. The following examples use a public paper ID.

```bash
python3 "$T/paper-search.py" search "visual contrastive decoding" --limit 5
python3 "$T/paper-search.py" read 2311.16922 --mode full --section "Method|Experiments" --save literature/vcd.md
python3 "$T/paper-search.py" similar 2311.16922 --limit 5
```

---

## 6. Single-Server Web Console (`lemvo-console`)

Zero-LLM local web dashboard for monitoring all live Claude/Codex conversations, `.lemvo-jobs.json` runs, and GPU state on one Linux host (Python 3.9+ stdlib only):

```bash
python3 console/install.py
~/.local/bin/lemvo-console start
~/.local/bin/lemvo-console url        # Prints http://127.0.0.1:8765/#token=...
~/.local/bin/lemvo-console status
~/.local/bin/lemvo-console stop       # Stops only the dashboard; training continues
```

Open the full URL through an SSH tunnel. The console is read-only by default. To enable guidance and mode changes, start it with `--allow-controls`. Examples of explicit process and progress binding follow.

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
& $Lemvo steer proj-a --message "Reproduce the baseline using the approved resources."
& $Lemvo start proj-a --mode unattended
& $Lemvo status proj-a
& $Lemvo mode proj-a --mode guided
& $Lemvo advance proj-a

# Safe handoff before shutting down or sleeping Windows (training stays untouched on server)
& $Lemvo handoff all --to server --wait 600
& $Lemvo stop-worker
```

---

## 8. Core Skills Reference (115 Shared Skills)

Both `claude/skills/` and `codex/skills/` ship the exact same **115 skills** across 10 topic groups (`14 + 9 + 17 + 7 + 13 + 6 + 10 + 4 + 15 + 20 = 115`):

### Research Strategy, Literature & Ideation (14)
- `research-orchestrator` coordinates the inner experiment loop and revisits the research question in the outer loop.
- `deep-research`: Multi-source full-text investigation outputting cited reports + `.provenance.md`.
- `literature-review` / `systematic-review`: Narrative literature synthesis, PRISMA 2020 systematic reviews, bias appraisal (RoB 2 / ROBINS-I), and meta-analysis.
- `source-comparison` / `summarize` / `pdf-explore`: Side-by-side claim comparison across papers, windowed long-PDF summarization, and cross-page evidence extraction.
- `brainstorming-research-ideas` / `creative-thinking-for-research`: Structured ideation via mechanism transfer, inversion, and bottleneck analysis.
- `idea-evaluator` / `alpha-research` / `academic-research-suite` / `watch` / `a-evolve`: Proposal evaluation, AlphaXiv semantic lookup, recurring topic tracking, and LLM-driven agent evolution.

### Experiment Execution, Recipes & Packages (9)
- `autoresearch`: In-place modify → measure → keep/revert optimization loop with `incubate`/`leap` moves and regression checks.
- `experiment-forge`: Packages a hypothesis into a standalone Karpathy-style package (`program.md`, locked eval, editable model/training files, `results.tsv`).
- `replication` / `ml-training-recipe`: Bounded-budget baseline reproduction and paper/dataset-grounded training recipe search.
- `experiment-queue` / `experiment-watchdog` / `monitor-experiment` / `run-experiment` / `jobs`: Detached GPU job queues, `/proc` health watches, and terminal receipt management.

### Paper Narrative, Writing & Figures (17)
- `paper-production` coordinates the manuscript. Methods papers default to `paper-story`. Other genres can use `paper-narrative`.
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

Files are created as needed.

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
├── .lemvo-directions.json        # Candidate directions and observations
├── .lemvo-evidence/              # Lens retrieval snapshots and ledger
├── .lemvo-portfolio.json         # exploit / explore slot state & incubation budget
├── .lemvo-strategy-policy.json   # Optional threshold & opt-out overrides
├── .lemvo-jobs.json              # Currently tracked background jobs
├── .lemvo-jobs-history.jsonl     # Append-only terminal job archive
├── .lemvo-steer-queue/           # Pending atomic guidance messages
├── turns/                        # Per-turn work-unit.json, prompt, strategy snapshots, receipts
├── literature/                   # Full-text paper notes & transfer maps
├── outputs/                      # Research briefs, drafts, .plans/, .provenance.md sidecars
└── paper/                        # Manuscript source & compiled outputs
```
