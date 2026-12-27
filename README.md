<a id="lemvo"></a>
<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <a href="README.ja.md">日本語</a> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=en"><picture><source media="(prefers-reduced-motion: reduce)" srcset="assets/lemvo-en-still.svg"><img src="assets/lemvo-en.svg" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></picture></a></p>

<p align="center"><a href="#quickstart">Get started</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=en#walkthrough">Research cases ↗</a> &nbsp;·&nbsp; <a href="#research-tools">Research tools</a> &nbsp;·&nbsp; <a href="#run-modes">Run modes</a> &nbsp;·&nbsp; <a href="#commands">Skills</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=en">Website ↗</a></p>

**Lemvo 4.1 is a research agent for Claude Code and Codex CLI.** Give it a question, a paper or a project in progress. The inner loop writes code and runs experiments. The outer loop asks which explanation still fits the evidence and what to try next.

[See research evolve](https://yichen-zju.github.io/lemvo/?lang=en#evolution) · [Get started](#quickstart) · [Enable cross-project experience](docs/USAGE.md#lens-4) · [Release notes](CHANGELOG.md)

## One discovery can shape a new project

**What can a vision experiment teach a birdsong researcher?** Imagine a classifier that changes its answer when the same bird moves from a snowy background to a forest. One question travels well. If we keep the subject fixed and change only the background, does the prediction hold?

In an audio project, **Lens** can draw on [experience you choose to share](codex/skills/research-orchestrator/references/lens-experience.md) and mix the same call with wind and rain. **Peers** helps find comparable work. **Orchestrator** uses the result to decide what to test next. If the prediction changes, try training for consistency across backgrounds. If it holds, keep the background fixed and test two similar calls.

[Change the outcome and see how the experiment evolves ↗](https://yichen-zju.github.io/lemvo/?lang=en#evolution)　This example is illustrative. Cross-project experience is off by default and limited to approved material.

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## What should change after an experiment?

| Illustrative study | First comparison | Next design decision |
|---|---|---|
| [Does multimodal post-training improve visual reasoning?](https://yichen-zju.github.io/lemvo/?lang=en#post-training) | Compare answers with and without images before and after training. | If both improve, keep the question fixed and change only the visual evidence that should flip the answer. |
| [Does Visual OPD improve reasoning or help the student finish?](https://yichen-zju.github.io/lemvo/?lang=en#visual-opd) | Hold the generation budget fixed. Compare completion and accuracy on jointly completed items. | If completion explains the gain, separate stopping signals from content feedback. |

<details>
<summary><strong>Reproducible CPU demo · handwritten digits under blur</strong></summary>

In a [recorded Codex session](demonstration/example/), Lemvo tested whether a classifier could still read blurred handwritten digits. Adding blurred examples to training raised development accuracy from **91.76% to 98.04%** when the training and evaluation blur matched.

**What if the blur changes?** On more heavily blurred digits, that same model fell to **91.63%**. Training at two strengths gave up a little accuracy at the original setting, but reached **96.99%** under heavier blur. It won on average across all three settings.

<p align="center"><a href="demonstration/example/"><img src="assets/digits-en.svg" alt="Accuracy at the strongest blur was 91.63% for single-strength training and 96.99% for multiscale training. On the separate test set the selected model made 112 errors, down from 175 for the original baseline." width="100%"></a></p>

Lemvo selected the second model on development data. On the **independent test set** at σ = 0.8, it scored **93.77%** against the original baseline’s **90.26%**. That’s **63 fewer errors in 1,797 cases**.

[Play the experiment](demonstration/example/) · [Code](demonstration/example/outer_trial.py) · [Results](demonstration/example/results.json) · [Plots](demonstration/example/comparison.png) · [Run it yourself](demonstration/)

<details>
<summary><strong>Study design and development scores</strong></summary>

| Training augmentation | σ = 0.5 | σ = 0.8 | σ = 1.1 | Mean |
|---|---:|---:|---:|---:|
| Single strength | **99.08%** | **98.04%** | 91.63% | 96.25% |
| Multiple strengths | 98.04% | 96.86% | **96.99%** | **97.30%** |

The [experiment](demonstration/example/outer_trial.py) applies Gaussian blur to the 8×8 feature grids of UCI handwritten digits and uses an RBF SVM. The baseline used the original training data. Single-strength training added copies at σ = 0.8, and multiscale training added copies at σ = 0.4 and 1.2. The training sets therefore differ in size. The results describe synthetic blur on this dataset. They do not establish a gain on real camera blur.

Playback uses no model calls. Starting a new live run uses your configured Codex account.

</details>

</details>

<a id="quickstart"></a>

## Start your own study

Sign in to your CLI, then run **one** of these blocks in Bash on Linux or WSL2. Both installers back up existing files they replace.

**[Claude Code](claude/README.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

**[Codex CLI](codex/README.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

Open `claude` or `codex` **in your research project**. Describe the question in your own words.

> I want to study how blur affects handwritten digit recognition. Start with a CPU baseline, then find a training change that holds up across different blur strengths.

Choose `guided` or `unattended` when asked. If you already have an implementation, point to it and name the comparison you want. To continue an existing study, open its original directory and ask Lemvo to pick up from the results.

<a id="core-capabilities"></a>

<details>
<summary><strong>What can I bring to Lemvo?</strong></summary>

| You bring | A useful first request |
|---|---|
| A broad question | Find the closest approaches. Which disagreement could we resolve with the data here? |
| A paper | Read the method, identify a testable assumption, and show me where to change the implementation. |
| Working code | Reproduce the baseline and compare my change under the same evaluation settings. |
| Unfinished experiments | Compare the runs that finished. Which result changes what we should do next? |

</details>

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## From a paper to a testable idea

Imagine a paper reports an improvement after adding a new loss. **Did the loss help, or did the model just see more training examples?** Start with the closest method and design a comparison that keeps the number of examples fixed.

| [Lemvo Lens](codex/skills/research-orchestrator/templates/lemvo-lens.py) · Find the mechanism | [Lemvo Peers](codex/skills/research-orchestrator/templates/lemvo-peers.py) · Find the comparison |
|---|---|
| Search recent work for the proposed mechanism, the papers behind it and the conditions where it breaks down. | Search a local index of accepted papers by venue and year to choose a baseline and evaluation protocol. |

[Research approach](docs/USAGE.md#lens-4) · Read the original methods before committing to an experiment. If a paper already answers part of your question, use it as a control and test what remains open.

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

## Who chooses the next experiment?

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

## Build your own workflow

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

### What can you claim in a paper?

[Paper Story](claude/skills/paper-story/SKILL.md) turns a method and its strongest comparison into a central argument. The 56 local examples are available on demand.

[Paper Narrative](claude/skills/paper-narrative/SKILL.md) connects each claim to a result or figure. [Paper Production](claude/skills/paper-production/SKILL.md) coordinates drafting, citations, and [pre-submission review](claude/skills/pre-submission-reviewer/SKILL.md). Comparing a finished manuscript with accepted papers via an external reviewer requires separate setup and explicit permission to send the manuscript. Review scores never decide whether an experiment continues.

[Skill directory](https://yichen-zju.github.io/lemvo/?lang=en#skills) · [Command reference](docs/USAGE.md) · [Claude installation](claude/README.md) · [Codex installation](codex/README.md)

<a id="license"></a>

## License and credits

Lemvo's original work is MIT licensed under the [Claude](claude/LICENSE) and [Codex](codex/LICENSE) licenses. Third-party components keep their own terms, including the bundled [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE) by Cheng-I Wu, **CC BY-NC 4.0** for noncommercial use.

Projects and data sources behind this work include [autoresearch](https://github.com/karpathy/autoresearch), [Feynman](https://github.com/Companion-Inc/feynman), and [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs). Lens uses [InsightPro](https://github.com/Einsia/InsightPro) for research cards. Peers uses [P-Accept](https://github.com/mikutyan4/P-Accept) catalogs and its optional review tool.

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=en#workflow">See the full research workflow ↗</a> &nbsp;·&nbsp; <a href="#lemvo">Back to top</a></p>
