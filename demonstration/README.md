# Lemvo live research demonstration

[中文部署与交接指南](README.zh-CN.md) · [Instructions for a deployment agent](AGENT_HANDOFF.md)

An optional, self-contained presentation page for machines that already have Lemvo installed. Enter a small research question and watch a real Codex CLI session search literature, download public data, build a baseline, iterate, interpret results and deliver code, plots and findings.

This folder packages the live teaching demo recorded on 2026-11-30. It does **not** require Pro or replace the production Lemvo controller.

## Quick start on the Linux server

Prerequisites: Python 3.10+ with venv, Git, and—only for live research—a configured Codex CLI and an installed research-orchestrator/SKILL.md.

From this repository:

~~~bash
bash demonstration/install.sh
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$HOME/lemvo-demonstrations"
lemvo-demonstration import-example --project-root "$HOME/lemvo-demonstrations"
lemvo-demonstration start --port 18771 --project-root "$HOME/lemvo-demonstrations"
lemvo-demonstration url
~~~

The installer creates a separate environment and versioned release under ~/.local/share/lemvo-demonstration. It does not alter Lemvo skills, model credentials or existing research projects. Use --python /path/to/python or --prefix /path/outside/source when needed. --no-deps supports the packaged replay without installing experiment libraries.

**Starting the server does not start a model call.** Importing or replaying the included history makes no model calls either. Clicking **开始实时研究** starts a real, separately recorded CPU research run and uses your configured account.

## Open it on a laptop

Keep this running in the laptop's local PowerShell or terminal, using your own SSH host alias:

~~~powershell
ssh -N -L 18771:127.0.0.1:18771 my-research-server
~~~

Then open the complete URL printed by lemvo-demonstration url, including #token=.... No output from the SSH command after login is normal. See the [detailed guide](README.zh-CN.md#4-从另一台笔记本打开) for VS Code Remote-SSH, custom SSH ports and local port conflicts.

The service binds only to the server's loopback address. Each installation generates its own access token; no author's server, token, model or account is bundled.

## What the page shows

- The user question and a timeline of actual research events.
- Literature sources and actual reading scope, including abstract-only reading.
- Dataset acquisition and sample counts.
- An inner loop for implementation and experiments; an outer loop for interpreting results and choosing the next experiment.
- Metrics, comparison plots, example predictions, source files and findings.
- History selection and explicitly labelled playback of recorded events.

Page polling, waiting and replay use ordinary programs, not model calls.

## Live execution and permissions

The service locates codex on PATH and uses the configured model/provider. It detects supported noninteractive workspace-write options from codex exec --help; there is no fallback that disables sandboxing. The child workspace allows network access for literature and public dataset downloads. The task requests CPU-only work in its fresh directory.

Use --codex '/path/to/codex-wrapper', --python /path/to/experiment/python or --skill-path /path/to/research-orchestrator/SKILL.md at start when needed. Keep credentials configured normally; do not put API keys into command arguments or commit them here.

~~~bash
lemvo-demonstration status
lemvo-demonstration url
lemvo-demonstration stop
~~~

**stop** stops the web service, leaving research workers and artifacts intact. Starting it again reconnects to recorded state and does not resend an active task. Use a separate --state-dir for a different project root.

## Included real example

The [example](example/README.md) contains the recorded events, sources, code, plots and results from the first successful teaching run. Its held-out evaluation improved from **90.26% to 93.77%** under one synthetic Gaussian-blur condition on UCI's pooled 8×8 digit features. This is known augmentation practice, not a novelty or general image-robustness claim. New live runs may choose different methods and return different results.

An imported example works without a model account or dataset download. A separate [CPU reproduction helper](example/reproduce.py) downloads the public data and reruns its fixed experiment code; this is reproduction, not fresh agent research.

## Handoff and checks

Give another Codex agent [AGENT_HANDOFF.md](AGENT_HANDOFF.md). It covers installation, model availability, SSH forwarding, safe coexistence and acceptance.

The UI is Chinese for the presentation. The installer and CLI are English. The small teaching task aims for 5–10 minutes; arbitrary research questions, models and networks can take longer.

~~~bash
python3 -m unittest discover -s demonstration/tests -v
~~~

Tests use an isolated fake CLI with real HTTP and worker processes; no model tokens or GPU work. See [VALIDATION.md](VALIDATION.md) for validation scope.
