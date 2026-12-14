<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <a href="README.ja.md">日本語</a> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=en"><img src="assets/lemvo-cover.png" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=en">Website</a> &nbsp;·&nbsp; <a href="#quickstart">Quickstart</a> &nbsp;·&nbsp; <a href="#example">Example</a> &nbsp;·&nbsp; <a href="#research-tools">Research tools</a> &nbsp;·&nbsp; <a href="#run-modes">Run modes</a> &nbsp;·&nbsp; <a href="#commands">Skills</a> &nbsp;·&nbsp; <a href="demonstration/">Live demo</a></p>

# Lemvo

**Research with Claude Code or Codex CLI.** Start with a question, a paper, a codebase, or a folder of unfinished experiments. Lemvo helps design a comparison, run it on your compute, and decide what to try next from the results.

[Research Orchestrator](codex/skills/research-orchestrator/SKILL.md) coordinates **114 skills** in either CLI. The project keeps the record of what ran, what changed, and which claims the evidence supports. You can review key decisions or let the [Linux controller](#run-modes) continue within your authorization.

**New in [3.6](CHANGELOG.md)** · [Lemvo Lens](#research-tools) connects recent papers with mechanisms and known failure modes. [Lemvo Peers](#research-tools) finds accepted papers that can inform your baselines and experimental design.

<a id="quickstart"></a>

## Quickstart

Sign in to your preferred CLI. In Bash on Linux or WSL2, run **one** of the following blocks. Both installers back up matching files before installing skills and user-level instructions.

**Claude Code**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

**Codex CLI**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

Open `claude` or `codex` **in your research project**. Describe the question in your own words.

> I want to study how blur affects handwritten digit recognition. Start with a CPU baseline, then find a training change that holds up across different blur strengths.

Choose `guided` or `unattended` when asked. If you already have an implementation, point to it and name the comparison you want. To continue an existing study, open its original directory and ask Lemvo to pick up from the results.

<a id="core-capabilities"></a>

### Where to begin

| You bring | A useful first request |
|---|---|
| A broad question | Find the closest approaches. Which disagreement could we resolve with the data here? |
| A paper | Read the method, identify a testable assumption, and show me where to change the implementation. |
| Working code | Reproduce the baseline and compare my change under the same evaluation settings. |
| Unfinished experiments | Compare the runs that finished. Which result changes what we should do next? |

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## Inside one study

The [recorded Codex demo](demonstration/example/) asks whether training with blurred examples helps a classifier read handwritten digits. The study uses an RBF SVM and Gaussian smoothing of 8×8 UCI digit features.

**Inner loop · Change and measure.** At the target blur level, development accuracy rose from 91.76% to 98.04% after training with examples blurred at that same strength.

**Outer loop · Question the result.** What happens if the blur is stronger than expected? The agent compared two training strategies across three strengths on the development set.

| Training augmentation | σ = 0.5 | σ = 0.8 | σ = 1.1 | Mean |
|---|---:|---:|---:|---:|
| Single strength | **99.08%** | **98.04%** | 91.63% | 96.25% |
| Multiple strengths | 98.04% | 96.86% | **96.99%** | **97.30%** |

The single-strength model won at the target setting. The stronger average across conditions led the agent to choose the multiscale model. On the separate test set at σ = 0.8, that model scored **93.77%** against **90.26%** for the clean-trained baseline, with **63 fewer errors in 1,797 cases**. This result covers simulated blur on this dataset. Real camera blur remains an open question.

[Inspect the code](demonstration/example/outer_trial.py) · [See the plots](demonstration/example/comparison.png) · [Read the results](demonstration/example/results.json) · [Replay or run live](demonstration/)

Playback uses no model calls. Starting a new live run uses your configured Codex account.

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## From papers to experiments

**Lemvo Lens** searches recent work and retrieves cards about mechanisms, supporting papers, and pitfalls. **Lemvo Peers** searches a local catalog of accepted papers by venue and year. A close match gives you a concrete baseline. Read the original method and limitations before using it to design a change.

<details>
<summary><strong>Try Lens and Peers from your project</strong></summary>

Select your installed CLI path. The example uses Codex by default.

```bash
T="$HOME/.codex/skills/research-orchestrator/templates"     # Codex CLI
# T="$HOME/.claude/skills/research-orchestrator/templates"  # Claude Code
```

Use public English keywords only. Lens calls external services. Local peer search requires a separately obtained [catalog](https://github.com/mikutyan4/P-Accept/tree/main/data/presets). Point `LEMVO_PEER_CATALOG_DIR` to the folder containing `manifest.json` and the compressed data files, or place them in `~/.lemvo/peer-catalog/`.

```bash
python3 "$T/lemvo-lens.py" scout "handwritten digit recognition blur robustness" \
  --peers 5 --save literature/scout-initial.md
python3 "$T/lemvo-peers.py" search "handwritten digit recognition" \
  --venue CVPR --year 2025 --limit 5
```

The second command runs locally. Optional abstract enrichment uses external search. If a service or catalog is unavailable, continue with the sources you have. You can also start a hypothesis from your own results.

</details>

<details>
<summary><strong>Optional full-text retrieval with arXiv MCP</strong></summary>

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and the server.

```bash
uv tool install arxiv-mcp-server
```

For Claude Code, adjust the executable path if needed.

```bash
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

For Codex CLI, sign in once and run this from `lemvo/codex/`.

```bash
bash scripts/register-arxiv-mcp.sh
```

Restart the CLI and check that the arXiv tools loaded.

</details>

<a id="run-modes"></a>

## Choose how the work continues

| Mode | What happens between experiments |
|---|---|
| **Guided** · `guided` | Authorized batches run on their own. Lemvo pauses at major handoffs for your input. |
| **Unattended** · `unattended` | The resident controller hands completed results to the next research turn. New permissions still require your approval. |

<a id="concrete-tasks-compact-handoffs"></a>

The project stores state in `research-state.yaml`, observations in `findings.md`, and measurements in `logs/experiments.jsonl`. Local code watches registered jobs without polling a model. Switching modes takes effect at a safe handoff, preserving running jobs and recorded results.

<details>
<summary><strong>Run across turns on Linux</strong></summary>

Initialize your project and finish the interactive turn first. In a persistent terminal such as tmux, choose your CLI and launch one controller from the project directory.

```bash
ENGINE=codex  # codex | claude
RUN="$HOME/.$ENGINE/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

In another terminal, set `ENGINE` and `RUN` as above in the same directory. Choose an action.

| Action | Command |
|---|---|
| Check status | `bash "$RUN" status "$PWD"` |
| Pause at the next handoff | `bash "$RUN" switch "$PWD" guided` |
| Resume automatic work | `bash "$RUN" switch "$PWD" unattended` |
| Send a guidance file | `bash "$RUN" steer "$PWD" guidance.md` |

The supervisor can recover a crashed controller while its parent is alive. Host reboots, expired credentials, or exhausted account quotas may require intervention. [Recovery guide](codex/skills/research-orchestrator/references/runtime-recovery.md) · [Task handoffs](claude/skills/research-orchestrator/references/work-units.md)

</details>

<a id="single-server-research-console"></a>
<a id="windows-decisions-ssh-experiments"></a>

**[Server console](console/)** · Monitor multiple sessions and jobs on one Linux host through an SSH tunnel. **[Windows dispatch](desktop/)** · Use Codex on Windows to coordinate registered SSH projects. The server holds the authoritative state and runs the experiments.

<a id="commands"></a>
<a id="skills"></a>
<a id="114-research-skills"></a>
<a id="commands--core-skills-quick-reference"></a>

## Explore the 114 skills

The same skill names are available for [Claude Code](claude/skills/) and [Codex CLI](codex/skills/). The implementations use each host's tools and configuration.

<a id="make-every-experiment-answer-a-research-question"></a>

| Task | Skills and references |
|---|---|
| Read and compare papers | [Deep Research](claude/skills/deep-research/SKILL.md) · [Literature Review](claude/skills/literature-review/SKILL.md) |
| Develop a method | [Paper to Method](claude/skills/shared-references/paper-to-method.md) · [Grounded Ideation](claude/skills/shared-references/grounded-ideation.md) |
| Build and test | [Experiment Forge](claude/skills/experiment-forge/SKILL.md) · [Autoresearch](claude/skills/autoresearch/SKILL.md) |
| Interpret results | [Research Orchestrator](claude/skills/research-orchestrator/SKILL.md) · [Research decisions](codex/skills/research-orchestrator/references/macro-strategy.md) |

<a id="writing"></a>
<a id="paper-narrative-a-coherent-scientific-story"></a>

### Writing from the evidence

[Paper Narrative](claude/skills/paper-narrative/SKILL.md) connects each claim to a result or figure. [Paper Production](claude/skills/paper-production/SKILL.md) coordinates drafting, citations, and [pre-submission review](claude/skills/pre-submission-reviewer/SKILL.md). Comparing a finished manuscript with accepted papers via an external reviewer requires separate setup and explicit permission to send the manuscript. Review scores never decide whether an experiment continues.

[Skill directory](https://yichen-zju.github.io/lemvo/?lang=en#skills) · [Command reference](docs/USAGE.md) · [Claude installation](claude/README.md) · [Codex installation](codex/README.md)

<a id="license"></a>

## License and credits

Lemvo's original work is MIT licensed under the [Claude](claude/LICENSE) and [Codex](codex/LICENSE) licenses. Third-party components keep their own terms, including the bundled [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE) by Cheng-I Wu, **CC BY-NC 4.0** for noncommercial use.

Projects and data sources behind this work include [autoresearch](https://github.com/karpathy/autoresearch), [Feynman](https://github.com/Companion-Inc/feynman), and [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs). Lens uses [InsightPro](https://github.com/Einsia/InsightPro) for research cards. Peers uses [P-Accept](https://github.com/mikutyan4/P-Accept) catalogs and its optional review tool.
