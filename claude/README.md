<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <a href="../README.ja.md#quickstart">日本語</a> &nbsp;·&nbsp; <a href="../README.ko.md#quickstart">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=en"><img src="../assets/lemvo-claude.svg" alt="Lemvo for Claude Code" width="100%"></a></p>

<p align="center"><a href="#quickstart">Install</a> &nbsp;·&nbsp; <a href="#workflow">First experiment</a> &nbsp;·&nbsp; <a href="#run-modes">Long runs</a> &nbsp;·&nbsp; <a href="../docs/USAGE.md">Guide</a> &nbsp;·&nbsp; <a href="../codex/README.md">Codex CLI</a></p>

# Lemvo for Claude Code

Open `claude` in your project and describe your question. [Research Orchestrator](skills/research-orchestrator/SKILL.md) coordinates both loops. In 4.0, Lens drafts a change and a prediction, then draws on Peers and optional cross-project experience to challenge it.

[Interactive example](https://yichen-zju.github.io/lemvo/?lang=en#release) · [Using 4.0](../docs/USAGE.md#lens-4)

<a id="quickstart"></a>

## Install

Sign in to Claude Code first. Run these commands in Bash on Linux or WSL2.

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

The [installer](install.sh) backs up matching files, then installs the [skills](skills/), [four subagents](agents/) and user-level [`CLAUDE.md`](CLAUDE.md) under `~/.claude/`.

<details>
<summary><strong>Backups and removal</strong></summary>

Keep the backup in `~/.claude/backups/<timestamp>-<PID>/`. To undo the installation, check `txn.log` for items the installer added or replaced. Remove only its new items and restore the originals from `restore/` to the corresponding paths under `~/.claude/`. Save any changes you made after installation first.

</details>

<details>
<summary><strong>Optional arXiv full-text search</strong></summary>

For manual setup, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the following commands. If you opted into `bash install.sh --with-mcp` during installation, check `claude mcp list` before adding the server again.

```bash
uv tool install arxiv-mcp-server
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

Restart `claude` and check that the arXiv tools appear. Adjust the executable path if you use a custom install location.

</details>

<a id="workflow"></a>

## Run your first experiment

Leave the installer folder. Start a fresh `claude` session in your own project and try a question like this.

> I want to study how blur affects handwritten digit recognition. Use the CPU. Compare training on clean images with training on blurred examples. What changes when the blur gets stronger?

The **inner loop** implements and measures a candidate. The **outer loop** uses the result to decide what to test next. In the [recorded experiment](../demonstration/example/), training at one blur level worked best at that level. A mix of levels gave better average accuracy across three conditions.

[Replay the experiment](https://yichen-zju.github.io/lemvo/?lang=en#walkthrough) · [Inspect the results](../demonstration/example/results.json)

<a id="routes"></a>
<a id="literature"></a>
<a id="writing"></a>

### Start with what you have

| Starting point | What to ask for |
|---|---|
| A paper | Use [Lemvo Lens](skills/research-orchestrator/templates/lemvo-lens.py) to find related methods and [Lemvo Peers](skills/research-orchestrator/templates/lemvo-peers.py) to find published comparisons. Which assumption can we test? |
| Working code | Reproduce the baseline, then [run a comparison](skills/autoresearch/SKILL.md) under the same conditions. For a self-contained handoff, use [Experiment Forge](skills/experiment-forge/SKILL.md). |
| Completed runs | Match each claim to a result and use [Paper Narrative](skills/paper-narrative/SKILL.md) to outline a paper. Flag any missing evidence. |

Lens sends search terms to external services. Use public keywords. Peers needs a [local catalog](../docs/USAGE.md#research-tools) for offline lookup.

<a id="continuity"></a>
<a id="run-modes"></a>

## Continue across sessions

**Guided** pauses at decision points. **Unattended** lets a Linux controller continue within your permissions and explicit limits. Both modes keep the same `research-state.yaml`, results and resource history. The interactive CLI alone does not start the controller.

<details>
<summary><strong>Start the controller and switch modes</strong></summary>

Initialize the project in Claude Code. Finish the interactive run, then open a persistent Linux terminal such as tmux in the project directory. Run one controller per project.

```bash
RUN="$HOME/.claude/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine claude --mode unattended
```

In another terminal in the same directory, set `RUN` as above and choose an action.

| Action | Command |
|---|---|
| Inspect progress | `bash "$RUN" status "$PWD"` |
| Pause at the next handoff | `bash "$RUN" switch "$PWD" guided` |
| Advance one guided turn | `bash "$RUN" advance "$PWD"` |
| Resume unattended work | `bash "$RUN" switch "$PWD" unattended` |
| Send instructions from a file | `bash "$RUN" steer "$PWD" guidance.md` |

Switching modes leaves running training jobs intact. Check [recovery guidance](skills/research-orchestrator/references/runtime-recovery.md) if the host restarts or credentials expire.

</details>

---

[Project home](../README.md) · [All skills](skills/) · [Controller](skills/research-orchestrator/templates/lemvo-run.sh) · [Credits](../README.md#license)

Lemvo's original work uses the [MIT license](LICENSE). Third-party terms apply separately. Cheng-I Wu's bundled [Academic Research Skills](skills/academic-research-suite/ars/LICENSE) are licensed under **CC BY-NC 4.0** for noncommercial use.
