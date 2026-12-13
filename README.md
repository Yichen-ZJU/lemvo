<p align="center"><a href="https://yichen-zju.github.io/lemvo/"><img src="assets/lemvo-cover.png" alt="Lemvo — One research system. Two CLI engines: Claude Code and Codex CLI." width="100%"></a></p>

<h1 align="center">Lemvo</h1>
<p align="center"><strong>A research agent that thinks and acts.</strong><br>One research system. Two CLI engines.</p>

<p align="center"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="docs/USAGE.md">Commands &amp; Skills Manual</a> · <a href="docs/USAGE.zh-CN.md">中文详细手册</a></p>
<p align="center">
  <a href="https://yichen-zju.github.io/lemvo/?lang=en">Website</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#commands">Commands &amp; Skills</a> ·
  <a href="#run-modes">Run modes</a> ·
  <a href="demonstration/">Live demo</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/skills-114-B7F7D4?style=flat-square&amp;labelColor=101312" alt="114 research skills">
  <img src="https://img.shields.io/badge/engines-Claude%20Code%20%2B%20Codex%20CLI-B7F7D4?style=flat-square&amp;labelColor=101312" alt="Claude Code and Codex CLI">
  <img src="https://img.shields.io/badge/modes-guided%20%2F%20unattended-B7F7D4?style=flat-square&amp;labelColor=101312" alt="Guided and unattended modes">
  <img src="https://img.shields.io/badge/workflow-research%20%E2%86%92%20experiments%20%E2%86%92%20papers-B7F7D4?style=flat-square&amp;labelColor=101312" alt="Research to experiments to papers">
</p>

**Lemvo connects research reasoning with action.** Understand a question, investigate the literature, build methods, choose experiments, and learn what to do next. Research Orchestrator coordinates **114 research skills** across Claude Code and Codex CLI, carrying ideas into findings and findings into papers.

Start from a research direction, an existing paper and implementation, or unfinished experiments. Lemvo chooses a route from your goal and available assets: build a new study from literature and ideas, develop a hypothesis, improve an existing method, or continue saved experiments. Work together at key decisions, or let the resident controller continue within your authorized scope.

Give Lemvo a paper and ask: “Develop implementable research ideas from this work.” It reads selected neighboring mechanisms as design inputs, adapts their operations to the target conditions, and proposes implementation interfaces plus a direct-parent comparison. See [Paper to Method](claude/skills/shared-references/paper-to-method.md).


## Concrete tasks, compact handoffs

The runtime dispatches a concrete research task and carries its useful results into the next one. Local debugging can keep its session; stage or method-branch handoffs can start a fresh session from saved project state, relevant findings, current guidance and artifact paths. Existing authorization, cumulative records and running experiments remain attached to the same project. Old projects can continue without filling a new form, and no additional idea-review gate is introduced.

Lemvo 3.5 brings matched results, trade-offs and unresolved questions into the next decision. A promising trend can merit further testing before it supports a paper. A faulty run stays separate from evidence about the method. The [handoff guide](claude/skills/research-orchestrator/references/work-units.md) explains how to record the configuration that actually ran.

On Linux, use the optional [`supervise` launcher](claude/skills/research-orchestrator/references/runtime-recovery.md#optional-controller-recovery-on-linux) to recover from controller crashes while the parent remains alive. Waiting for events runs locally without model polling. Keep your existing controller for any project already running.

## Core capabilities

| Capability | How it advances research | Entry points |
|---|---|---|
| **Research orchestration** | Connect literature, hypotheses, methods, experiments, and writing; choose the next direction from the results | [Research Orchestrator](claude/skills/research-orchestrator/SKILL.md) |
| **Full-text research and ideation** | Map the field, investigate primary evidence, and turn reusable methods and mechanisms into candidate designs | [Deep Research](claude/skills/deep-research/SKILL.md) · [Grounded Ideation](claude/skills/shared-references/grounded-ideation.md) |
| **Method development and autonomous experiments** | Iterate on existing code or forge a Karpathy-style task package; modify, measure, keep, or revert | [Experiment Forge](claude/skills/experiment-forge/SKILL.md) · [Autoresearch](claude/skills/autoresearch/SKILL.md) |
| **Result-driven reflection** | Turn observations into method changes and the next experiment, preserving useful signals and their scope | [Research Orchestrator](codex/skills/research-orchestrator/SKILL.md) |
| **Scientific narrative and paper production** | Align the abstract, introduction, sections, figures, and conclusion, then connect drafting, citations, and review | [Paper Narrative](claude/skills/paper-narrative/SKILL.md) · [Paper Production](claude/skills/paper-production/SKILL.md) |
| **Continuity and human guidance** | Save project state, resume work, wait for experiments, and switch between guided and unattended modes | [Run modes](#run-modes) |

## One workflow, two nested loops

**The inner loop advances experiments. The outer loop advances understanding.** Build and test methods inside; interpret the findings and revise hypotheses outside. When a contribution takes shape, writing connects the question, insight, method, and evidence into one scientific story.

```mermaid
flowchart TD
    Q[Research question and existing assets] --> L[Literature and ideation]
    L --> H[Hypothesis · Method · Experiment design]
    H --> I
    subgraph I[Inner loop · Build and experiment]
        B[Implement or modify the method] --> T[Train and evaluate]
        T --> K[Record results · Keep or revert]
        K --> B
    end
    I --> R[Outer loop · Interpret and synthesize]
    R --> N[Deepen · Broaden · Revise]
    N --> H
    R --> S[Synthesize and deliver]
    S --> W[Shared narrative plan · Writing and review]
    M[(Project state · Findings · Run records)] -.-> H
    K -.-> M
    R -.-> M
    M -.-> W
```

Join the workflow from the progress you already have: runnable code leads into experiments, existing results lead into analysis and revision, and a mature contribution leads into writing. Research and ideation expand as the task requires.

## From literature to an actionable idea

Literature research supports both **understanding the field** and **building the method**:

- **Breadth:** compare problem definitions, approaches, disagreements, and unresolved gaps.
- **Depth:** retrieve full text through ArXiv MCP, search the evidence, and preserve paper versions and sources for the claims that matter.
- **Transfer:** extract usable baselines, implementations, and mechanisms; specify what to adopt, where to change it, and why it might help.
- **Ideation:** connect a gap with a mechanism to form a testable proposal. Expand across domains when useful; mechanism fit guides the choice.

Complementary existing methods can form a candidate too: explain the complementarity and use A, B, and A+B comparisons to examine the added value. Results feed the next round of ideation, with observations, predictions, and explanations kept distinct.

Related skills: [Literature Review](claude/skills/literature-review/SKILL.md) · [Brainstorming](claude/skills/brainstorming-research-ideas/SKILL.md) · [Creative Thinking](claude/skills/creative-thinking-for-research/SKILL.md) · [Idea Evaluator](claude/skills/idea-evaluator/SKILL.md)

## Make every experiment answer a research question

Orchestrator chooses the experimental route for the task:

| Starting point | Approach | Typical outputs |
|---|---|---|
| Research from scratch | Investigate the direction, develop ideas, build methods and evaluation, then advance through autonomous experiments and outer-loop reflection | Literature and candidate ideas, runnable methods, experimental results, and research findings |
| A question and a hypothesis | Build an implementation, run a small real probe, and revise from observations | Runnable method, diagnostic findings, and next design |
| An existing model and codebase | Reproduce a baseline and iterate on its methods and training recipe | Baseline, candidate changes, measurements, and improvement records |
| Existing experiments and records | Read the original project state and continue the analysis or experiment loop | Continued progress and cumulative resource records |

Starting from scratch, Lemvo develops a research direction into testable ideas, method implementations, and real experiments. When a self-running task package is useful, **Experiment Forge** turns the idea and experiment design into a Karpathy-style package with a goal, evaluation contract, editable code, dependencies, and run instructions. **Autoresearch** runs the modify → measure → keep/revert inner loop in that package or an existing implementation; the outer loop synthesizes results and revises hypotheses and methods so the research advances with its findings.

Exploratory experiments guide development; confirmatory experiments support paper claims. Measurement and implementation problems are handled where they occur. Negative results retain their tested conditions and scope, useful positive signals remain available for development, and diagnostics connect to concrete method decisions.

<details>
<summary>A simple example: improve a handwritten-digit classifier</summary>

1. **Frame the question:** improve the robustness of an existing classifier.
2. **Read and propose:** investigate relevant methods and select a training or model change worth trying.
3. **Establish a baseline:** run the implementation and choose the measurements and comparisons.
4. **Iterate inside:** modify, train, evaluate, retain useful changes, and record unsuccessful attempts.
5. **Reflect outside:** identify which errors improved and which remain; refine the hypothesis and return to experimentation.
6. **Develop the contribution:** use appropriate controls and analyses, then organize code, findings, and evidence into a paper.

A project may pass through both loops many times: every experiment leaves a result, and every reflection chooses the next action.

</details>

## Paper Narrative: a coherent scientific story

Writing starts from **the contribution and its evidence**. Paper Narrative establishes one lightweight shared plan connecting the central question, gap, insight, method, and findings. The abstract, introduction, body, figure order, and conclusion follow that plan and evolve with the discoveries.

| Writing stage | How Lemvo organizes it |
|---|---|
| **Abstract** | Condense the problem, insight, method, and central finding so readers understand the contribution quickly |
| **Introduction** | Establish the motivation, explain the gap in current understanding, and show why the approach follows |
| **Sections and figures** | Give each section an argumentative purpose and each figure a claim to support |
| **Conclusion** | Answer the opening question and leave the reader with the new understanding and its significance |
| **Production and review** | Connect scientific figures, citation checks, structural review, and writing review to manuscript delivery |

Six narrative perspectives can be selected and combined: **root causes, counter-intuitive reframing, theory explaining practice, benchmarks exposing failure, practical and societal value, and unifying principles**. Efficiency studies, theory papers, benchmarks, and method papers can use structures suited to their own evidence.

Related skills: [Paper Narrative](claude/skills/paper-narrative/SKILL.md) · [Intro Drafter](claude/skills/intro-drafter/SKILL.md) · [Paper Writing](claude/skills/paper-writing/SKILL.md) · [Figure Composer](claude/skills/figure-composer/SKILL.md) · [Pre-submission Reviewer](claude/skills/pre-submission-reviewer/SKILL.md)

## 114 research skills

The same **114 skill names** are adapted for both CLIs, spanning research workflows and specialist methods. Engine implementations live in [`claude/`](claude/) and [`codex/`](codex/), with tool use, agent collaboration, and configuration adapted to each host.

| Topic | Count | Examples |
|---|---:|---|
| Research and literature | 12 | research-orchestrator · deep-research · literature-review · idea-evaluator |
| Experiment workflows | 8 | experiment-forge · autoresearch · replication · experiment-queue |
| Papers and writing | 13 | paper-narrative · paper-production · intro-drafter · ml-paper-writing |
| Review and disclosure | 7 | research-review · paper-code-audit · pre-submission-reviewer |
| Biology and molecules | 15 | alphafold2 · boltz · proteinmpnn · scvi-tools |
| Training, tuning, and alignment | 13 | deepspeed · peft · unsloth · grpo-rl-training |
| Multimodal models | 6 | clip · llava · whisper · segment-anything |
| Architectures and efficiency | 11 | flash-attention · knowledge-distillation · model-pruning · awq |
| Mechanistic interpretability | 2 | transformer-lens · saelens |
| Scientific figures | 3 | academic-plotting · figure-style · figure-composer |
| Evaluation | 2 | lm-evaluation-harness · nemo-evaluator |
| Compute, tracking, and workspace | 22 | compute-env-setup · remote-compute-ssh · weights-and-biases · session-log |

These 12 topic groups organize the catalogue for browsing. Counts come from each engine's `skills/<name>/SKILL.md` files. Explore [Claude skills](claude/skills/), [Codex skills](codex/skills/), or the [interactive directory](https://yichen-zju.github.io/lemvo/?lang=en#skills).

<a id="quickstart"></a>
## Quickstart

Install and sign in to Claude Code or Codex CLI first. Run the commands below in **Bash on Linux / WSL2**. Choose an engine, or install both separately.

<details open>
<summary><strong>Claude Code</strong></summary>

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

Installs skills, specialist agents, and `~/.claude/CLAUDE.md`, backing up matching files. Use `bash install.sh --with-mcp` for paper-retrieval configuration, or configure ArXiv MCP below.

</details>

<details>
<summary><strong>Codex CLI</strong></summary>

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

Installs skills and `~/.codex/AGENTS.md`, backing up matching files. Registers ArXiv MCP when its executable and Codex configuration are available.

</details>

Open `claude` or `codex` in your project folder and describe the goal:

> I want to research X.

Or start from existing work:

> Reproduce this paper from the code here, then improve the method. Confirm each experimental plan with me first.
>
> Continue this project, analyze the existing results, and advance the next experiments autonomously. Preserve each round's findings and changes.

Lemvo calls Research Orchestrator to clarify the goal and available resources, create `research-state.yaml`, and coordinate the two loops. Existing projects resume from their saved state.

### Set up ArXiv MCP full-text retrieval

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```bash
uv tool install arxiv-mcp-server
```

For Claude Code:

```bash
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

For Codex CLI, start and sign in once to create its configuration, then run from `lemvo/codex/`:

```bash
bash scripts/register-arxiv-mcp.sh
```

Restart the CLI and check that the arxiv tools loaded. For a custom executable path, pass `ARXIV_MCP_SERVER` to the Codex registration script or use the actual path in the Claude registration command.

<a id="run-modes"></a>
## Guided and unattended, with switching as you go

| Mode | How work advances | Best fit |
|---|---|---|
| **Guided** | Reports at major stage handoffs and waits for confirmation or guidance; authorized experiment batches run autonomously | Explore together and review key decisions |
| **Unattended** | The resident controller connects research, ideation, experiments, analysis, and revision, continuing when jobs finish | Continuous progress toward a clear goal |

Both modes share project state, findings, results, and cumulative resource records. Switches take effect at safe handoffs while running training continues. Submit guidance, adjust direction, or switch back to guided at any point.

In an interactive session, state your preference: “confirm each experiment with me first” or “run autonomously, come back when stuck.” **Cross-turn unattended work uses the resident `lemvo-run.sh` controller**. Initialize the project interactively, stop the current interactive execution, and then start the controller.

<details>
<summary><strong>Start, switch modes, and submit guidance</strong></summary>

Run from an initialized project folder and select your installed engine:

```bash
# Claude Code
ENGINE=claude
RUN="$HOME/.claude/skills/research-orchestrator/templates/lemvo-run.sh"

# For Codex CLI instead:
# ENGINE=codex
# RUN="$HOME/.codex/skills/research-orchestrator/templates/lemvo-run.sh"

# Use --mode guided to start in guided mode
nohup bash "$RUN" start "$PWD" --engine "$ENGINE" --mode unattended \
  > lemvo-controller.log 2>&1 &

bash "$RUN" status "$PWD"
bash "$RUN" switch "$PWD" guided
bash "$RUN" advance "$PWD"
bash "$RUN" switch "$PWD" unattended

# Queue a guidance file for the next turn
bash "$RUN" steer "$PWD" /path/to/guidance.md
```

The controller reads the project's mode and dispatches the current task, either continuing its session or handing saved state to a fresh session. It observes registered background experiments through ordinary code, **without additional model calls while waiting**. When a job ends, its result receipt goes to the engine for analysis. State is stored in the project folder, and `status` reports the current wait or pause reason.

GPU hours and model costs are tracked by default. Explicitly authorized caps, preparation-stall decisions, and configured runner turn limits apply when set. A pause preserves existing progress for continuation.

Implementation: [Claude controller](claude/skills/research-orchestrator/templates/lemvo-run.sh) · [Codex controller](codex/skills/research-orchestrator/templates/lemvo-run.sh)

</details>

## Single-server research console

Observe multiple Claude / Codex conversations and registered experiments from one local dashboard. The console distinguishes user-wait, tool requests, loading and training counters, and flags long unresolved waits without automatically interrupting experiments. It also offers optional mode switching and guidance for an existing Lemvo controller.

```bash
python3 console/install.py
~/.local/bin/lemvo-console start
~/.local/bin/lemvo-console url
```

Open the server's URL through SSH port forwarding. Monitoring uses ordinary code, with no model polling. [Setup, Windows access and coverage](console/README.md).

<a id="commands"></a>
## Commands & Core Skills Quick Reference

For complete flags, v3.0.7 strategy gates, console & desktop controls, and the full 114-skill directory, read the **[Commands & Skills Manual (English)](docs/USAGE.md)** or **[指令与 Skill 详细手册 (中文)](docs/USAGE.zh-CN.md)**.

| Category | Key Command / Entrypoint | Purpose |
|---|---|---|
| **Install** | `bash install.sh [--with-mcp]` (`claude/`) · `bash setup.sh install\|uninstall` (`codex/`) | Install 114 skills, instructions, and optional ArXiv MCP with atomic backup/rollback |
| **Natural Language** | `"I want to research X"` · `"Continue this project"` · `"Turn experiments/ into a NeurIPS draft"` | Automatically triggers `research-orchestrator`, `deep-research`, `autoresearch`, `paper-production` |
| **Resident Controller** | `bash "$RUN" start\|status\|switch\|advance\|steer\|purge <proj>` | Zero-LLM CPU polling (`15s`), guided/unattended hot switching, atomic guidance injection |
| **Strategy Engine (`v3.0.7`)** | `python3 .../research-strategy.py analyze\|check-dup\|log-experiment\|portfolio-set\|record-failure-taxonomy` | `T0`–`T3` tracking, config deduplication, and 4 auto-escalation gates (plateau, toy/micro sandbox, `<2B` model scale, diagnostic churn) + unlogged job backfill |
| **Literature Search** | `python3 .../paper-search.py search\|read\|similar` + ArXiv MCP | Full-text arXiv retrieval with version pinning and `.provenance.md` sidecars |
| **Server Console** | `~/.local/bin/lemvo-console start [--allow-controls] \| url \| status \| stop` | Multi-session browser monitor & controller dashboard (`python3 console/install.py`) |
| **Windows Dispatch** | `& "$HOME/.lemvo-desktop/lemvo.ps1" register\|start-worker\|start\|steer\|status\|handoff` | Run Codex decisions on Windows while keeping GPUs and authoritative state on SSH servers |

## Repository layout and project memory

```text
lemvo/
├── README.md                English project guide
├── README.zh-CN.md          Chinese project guide
├── docs/
│   ├── USAGE.md             Detailed Commands & Skills Manual (English)
│   └── USAGE.zh-CN.md       Detailed Commands & Skills Manual (Chinese)
├── assets/                  Shared brand assets
├── claude/                  Claude Code implementation
│   ├── install.sh
│   ├── CLAUDE.md
│   ├── agents/
│   └── skills/
└── codex/                   Codex CLI implementation
    ├── setup.sh
    ├── AGENTS.md
    └── skills/
```

Research state and outputs live in **your project folder**: `research-state.yaml` records the campaign state; findings, experiment logs, and result files feed subsequent analysis; narrative plans in `outputs/.plans/` align the paper. The resident controller also tracks jobs, turns, guidance, and receipts so the next turn builds on the existing work.

To update, run `git pull` in your clone and rerun the installer for your engine. Backup and recovery details: [Claude installation notes](claude/README.md#安装说明--install-notes) · [Codex installation notes](codex/README.md#安装说明--install-notes).

## License

Original content is released under MIT; see the [Claude license](claude/LICENSE) and [Codex license](codex/LICENSE). Third-party components retain their own licenses. The vendored ARS in `academic-research-suite` (© Cheng-I Wu) is **CC BY-NC 4.0**, for non-commercial use; see the component's license files for details.

<sub>Thanks to [autoresearch](https://github.com/karpathy/autoresearch), [Feynman](https://github.com/Companion-Inc/feynman), and [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs). Further sources are documented in the engine directories and component files.</sub>

## Windows decisions, SSH experiments

Use Windows as a persistent decision workstation: local Codex CLI sessions advance research while experiments and authoritative records remain on SSH Linux hosts. One background worker can supervise registered projects on multiple servers. Before shutting down Windows, complete a safe handoff to server Codex; training continues in place.

This optional entrypoint currently uses Codex on both sides. Provider selection is separate from guided/unattended mode; existing server workflows remain available. See the [desktop dispatch guide](desktop/README.md) for installation, registration, and handoff commands.
