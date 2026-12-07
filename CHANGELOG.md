## 2026-12-07 (v3.0.10) — Native/Shell Event Parity, Milestone Identity/Cycle/Size Fixes, Full-Objective PI Cache Invalidation & Split-Aware Strategy Audit

- `native-event-owner.py` + `job-events.py`: achieved full event-route parity between native session owner and `lemvo-run.sh` shell controller by excluding registered `progress_file`/`milestone_file`/report progress telemetry from `science_fingerprint()` (0 spurious dispatches on progress ticks), adding `reconcile_non_terminal_events()`, and having `Owner` consume, summarize, and acknowledge `job-milestone` / `runtime-advisory` `.lemvo-receipts/*.json` files once.
- `job-events.py`: raised milestone JSON reader cap to 16 MiB, rejected `{}` / `state=running` / non-matching `run_id` / `attempt` / `pid_start` items, preferred file metrics over dict path stubs so metric updates re-trigger receipts, restricted sibling `*-progress.json` auto-discovery to delimited prefix boundaries, preserved `run_id` and `unstarted_remaining` in `emit-milestone` JSONL rows, tracked per-milestone revisions so `completed -> retracted -> completed -> retracted` re-instatements re-emit properly, and switched `executable_alternative_available` advisory deduplication from live-job-set signatures to content signatures per script/eval file.
- `work-unit.py`: replaced 400-char truncated objective in `proposal_digest` with full normalized objective text so late-clause changes never replay stale `WAIT_INFLIGHT`, and honored authoritative reconciled empty `.lemvo-jobstates.json` without falling back to stale raw `.lemvo-jobs.json` entries.
- `research-strategy.py`: prevented `_dev`/`_test` split stripping from hiding unharvested held-out `test` JSONs behind logged `dev` entries, handled string `"false"` / `"retracted"` flags consistently, filtered non-runnable comment/pass/import-only placeholder scripts via AST, tightened weight-checkpoint ownership detection in `assess_proposal_marginal_value()` (recognizing adjective+training phrasings and requiring real weight markers + matching owner tokens), and separated `has_observed_positive_delta` from `has_verified_improvement` so noise-band gains no longer masquerade as verified improvements.

## 2026-12-07 (v3.0.9) — Decision-Point Milestone Receipts, PI Cache Invalidation & Marginal-Value Allocation

- Added decision-point milestone receipts and one-shot CPU telemetry advisories to `skills/research-orchestrator/templates/job-events.py`, `runtime-support.py`, and `lemvo-run.sh`: supports declared `progress_file` / `milestone_file` (or conservatively discovered `*-progress.json` `completed_results`) and `emit-milestone` CLI to publish coalesced, deduplicated, restart-safe, retraction-aware `job-milestone` receipts while shared-loader or multi-arm wrapper processes remain alive; ordinary step logs/heartbeats stay CPU-only; emits strictly one-shot `runtime-advisory` notices only on severe ETA deviation (`>3x` explicit expectation) or unvalidated candidate scripts / unharvested evals alongside long running baselines (no 6h or slow-kernel auto-killing).
- Fixed reproducible PI arbiter cache-invalidation bug in `skills/research-orchestrator/templates/work-unit.py`: bound PI cache digests and reuse checks to live active jobs, unconsumed terminal/milestone receipts, unstarted queue state, and proposal objective so stale `WAIT_INFLIGHT` verdicts never replay after receipts arrive, proposals change, or active jobs clear.
- Upgraded marginal-value decision context in `skills/research-orchestrator/templates/research-strategy.py` (`assess_proposal_marginal_value`, `audit_workspace_execution`) and `work-unit.py`: replaced pre-review hard single-seed blocking with non-blocking marginal-value context that distinguishes low-cost matched evaluations of already-trained checkpoints from launching new multi-seed training batches, warns against single-seed dev winner cherry-picking, surfaces 0-sunk-cost `unstarted_queue_items`, active job ETAs, and side-by-side `executable_options` (including running an already-coded candidate on an idle authorized GPU while keeping long baselines undisturbed).
- Updated `references/event-driven-runtime.md`, `references/macro-strategy.md`, `references/verdict-and-gates.md`, `references/constraint-governance.md`, and `skills/autoresearch/SKILL.md` to separate *"max authorized GPUs"* from *"required concurrent saturation"* and codify milestone receipts and monitoring-vs-judgment separation; added full 4-trajectory acceptance and PI cache invalidation regression tests across Python 3.12 and Python 3.6.9.

## 2026-11-24 (v2.1) — Job-Event Attempt/Harvest Hardening & Strategy Calibration Fixes

- Hardened `skills/research-orchestrator/templates/job-events.py` (and `console/lemvo_console/collector.py`): require terminal status and non-empty `harvest_summary`/`harvest_cycle` (or explicit `harvested: true`) for `already_harvested` with newer-attempt/failure invalidation and zero unverified `succeeded` fallbacks; isolate explicit completion sentinels (`done_file`/`done_path`/`terminal_receipt`/`wait_file`) from generic `result_path`/`result_file` so plain progress logs yield `non-terminal`/`running`/`unknown` rather than `succeeded`; and bind `classify`/`producer_started`/stale-failure filtering/event keys to the verified `active_attempt(job)` while requiring `/proc` cmdline corroboration before accepting an unbound `resume_pid`.
- Hardened `skills/research-orchestrator/templates/research-strategy.py`, `work-unit.py`, and `references/macro-strategy.md` / `SKILL.md`: prevent single-run `rejected` outcomes from closing entire families or stripping `INCUBATING` protection; enforce favorable `direction` checks and calibrated noise/CI guards in `is_breakthrough()`; reset macro-review cooldown strictly from `last_macro_review_exp_count`; and default plateau handling to non-hijacking `macro_review_mode: advisory` (with opt-in `gate`) so scheduled replications and confirmations run uninterrupted.
- Expanded `tests/research_strategy_test.py` (including `job-events.py` Python 3.6 static guard), `tests/runtime_job_events_test.py`, and `console/tests/test_console.py` across all 4 distribution trees and 3 repositories.

# 2026-11-10 — Neighbor mechanisms in method generation

## 2026-11-24 — Lemvo v2 Strategy Engine, Intervention Tiers, Hard Macro-Review & Anti-Incrementalism

- Added `skills/research-orchestrator/templates/research-strategy.py` across all 4 distribution trees: tracks intervention tiers (`T0` replicate/compute scaling, `T1` hyperparameter/weight/coef tweaks, `T2` new objective/data/inference mechanisms, `T3` architecture/representation leaps), separates noise-band perturbations from true breakthroughs (retaining `r29 A7` small signals without resetting stagnation), checks duplicate config fingerprints (`check-dup`), tracks orthogonal `exploit`/`explore` portfolio slots with `INCUBATING` protection, and persists `logs/failure-taxonomy.jsonl`.
- Integrated `research-strategy.py` into `work-unit.py` (`prepare` injects `RESEARCH STRATEGY LEDGER`, arms `kind=macro_review` fresh sessions when `incremental_streak >= macro_review_threshold` while respecting user guidance, waiting jobs, and active runs; `settle` marks one-shot completion via `mark_macro_review`; `report` supports `--tier`/`--family`), `lemvo-run.sh purge` (archives `.lemvo-strategy-state.json` safely), and `autoloop-reference.sh` (removes minimal-probe incremental framing from cold-start prompt recovery).
- Modularized `skills/research-orchestrator/SKILL.md` (>55% leaner per-turn prompt footprint) with `references/macro-strategy.md` and `references/verdict-and-gates.md`, upgraded `experiment-forge/references/contract.md` (`v2.3`), `skills/autoresearch/SKILL.md` (`incubate`/`leap` moves), `skills/experiment-forge/SKILL.md`, `templates/research-state.yaml`, and Pro `autoscientist/system/templates/ROLE-ANALYST.md` while preserving all `r29` gates and `results.tsv` schema.
- Upgraded `console/` (`collector.py`), `desktop/` (`remote_codex_bridge.py`), and `scripts/check-runtime-drift.py` (Python 3.6 compatible, 12 canonical templates + 5 shared skill/contract docs), plus `tests/research_strategy_test.py` and `tests/installer_test.sh` across all 4 trees.

## 2026-11-23 — Idle settlement, job-event hardening, cross-tree parity and companion observability

- Upstreamed `runtime-idle.py` and settlement ordering (`capture-worker` -> `settle` -> `recovery-mark`) across all 4 distribution trees, gating `--auto-wake` strictly on `armed == True` so `WAITING_RESOURCE` steer wakes preserve `user-steer` semantics.
- Hardened `job-events.py` and `lemvo-run.sh`: support `done_path`/`failed_path`/`result_path`/`terminal_receipt` aliases, suppress phantom 900s `unknown` wakes on `already_harvested` entries and dead PIDs with live `resume_pid`, and make `stamp-started` atomic/locked and consolidated into `reconcile --stamp-started`.
- Hardened `autoloop-reference.sh` and `work-unit.py`: fixed multi-line YAML quoted/block scalar parsing in `read_fields()`/`prep-snapshot`, added bounded `campaign_log.txt` rotation (`LEMVO_CAMPAIGN_LOG_MAX_BYTES`), and cached sibling module imports in `runtime-idle.py`/`work-unit.py`.
- Fixed `codex-pro` `research-orchestrator/SKILL.md` schema drift (`metric_name`, `maximize|minimize`, `r29 B3` checks), split oversized `skills/deepspeed/SKILL.md` into `references/full-guide.md`, added `scripts/check-runtime-drift.py`, and updated `console/` and `desktop/` for `native-event-owner`, `idle_state`, `pending_receipts`, and rotated job snapshots.
- Verification (CPU stubs/replays only; no real model or GPU benchmark claimed): 11/11 CPU idle-settlement replays/regressions passed (0 real model calls), `console/tests/acceptance.py` 9/9 passed, cross-repo drift check passed, and all 4 parallelized `tests/run_tests.sh` suites passed.

## 2026-11-17 — Event-driven experiment waiting and CLI continuity

- Deliver each completed or failed experiment branch independently while preserving other live jobs; persist and deduplicate execution receipts across restarts.
- Keep recognized Claude producer waits in ordinary CPU code, with project-local hooks and verified wait heartbeats instead of repeated model polling. Existing permissions and unrelated hooks are preserved.
- Add an optional native CLI lifecycle owner with same-session result delivery, exact process adoption and a shared lock that prevents parallel native/Lemvo dispatchers.
- Preserve pending delivery on missing/failed CLI results and ignore incomplete or explicitly nonterminal JSON snapshots. No new scientific acceptance criteria, GPU limits or default cost caps.
- Include actual adapter, process-lock, partial-result and restart regressions. Runtime configuration and real model observations are reported separately.


## 2026-11-16 — Work-unit dispatch and context handoffs

- Dispatch concrete tasks and retain structured or backward-compatible work results; no new scientific approval gate.
- Preserve campaign state, authorization, job IDs and accounting across safe fresh/resume session selection.
- Reuse unchanged source material, project bounded context and return existing producer metrics without guessing missing values.
- Prevent stale recovered work, queue metadata and purged handoffs from reviving old tasks; retain interrupted first-session identity.
- Pro native Arbor pruning follows the active message list; AutoScientists uses compact role dispatch and on-demand full references.
- Validation: all four distribution suites and desktop installation tests passed. Real Claude CPU two-work-unit loop passed; Codex runtime fixtures passed, while real tool execution is blocked by host sandbox/network conditions. No fixed token savings claim.


- Carry neighboring methods' actual operations, inputs/outputs and necessary conditions into generation, then adapt them to target conditions rather than adding citations after drafting.
- Reuse the existing candidate schema and read-only context helper; optional repeatable --methods forwards source notes before candidates, preserving legacy calls and missing-note fallback. Explicit UTF-8 output supports Windows consumers.
- Connect literature assets, brainstorming, orchestrator, Forge/Autoresearch, native Arbor skill/freeform prompts and AutoScientists analyst handoff. No new research stage, role, source quota or novelty gate.
- Relevant context tests pass in all four distributions; a fresh real-model Reframe run consumed method excerpts through the helper and used them in concrete adapted operations. Source-conditioned generation only; no training or end-to-end automatic retrieval claim.
- Existing research/review step order, runtime, authorization and project state remain intact.

# 2026-11-10 — Paper-seeded method construction

- Extend existing ideation with concrete operator, supervision, objective, representation and information-flow design moves inspired by ResearchStudio.
- Turn a seed paper into implementable candidates and first development comparisons; reuse current candidate/experiment interfaces without new gates, quotas or review roles.
- Route public Claude/Codex and Pro ideation; cover native Arbor skill/freeform prompts and the AutoScientists analyst handoff.
- Real-model demonstration on Reframe (2611.12886) generated three methods and revised local objective/provenance/accounting issues in the same session. Full source supplied inline after isolated CLI tool-read failures; not an automatic-loading or training-success benchmark.
- Existing full research/review workflows, runtime state and experiment permissions unchanged.

# 2026-11-05 — Restore research workflows; narrow action-first scope

- Restore deep-research, literature-review and global conventions exactly to the prior revision: full research workflow and multi-level review retained.
- Limit anti-repetition guidance to ideation and experiment development. No weakening of literature verification.
- Retain scoped development checks and exploratory/confirmatory distinction. No runtime or campaign changes.

# 2026-11-05 — Research action before repeated process

- Scope validation to changed behavior; reuse applicable evidence. Targeted literature lookups return directly to implementation.
- Development iterations reuse evaluation contracts; protocol freezing stays specific to confirmatory experiments.
- Remove automatic verifier/reviewer chains for narrow research and mandatory two-input checks for unrelated changes.
- No runtime, approval, resource-limit or running-campaign changes.

# CHANGELOG — codex-for-research-pro

## 2026-10-28 — Incremental ideation and route choice

- Allow incremental extensions of existing work as a starting point; the research
  agent chooses refinement, composition, transfer or a new direction from the
  goal, expected value, implementation cost and development feedback.
- Compare actual operations and conditions rather than names; preserve scoped
  novelty claims and help half-formed candidates become concrete next steps.
- Keep provisional deltas eligible for exploration and align the dispatched
  literature verifier with that policy. No new skill or review gate.
- Give the real-process queue regression fixture a unique run namespace so
  concurrent engine suites cannot terminate each other's test sessions.

- Team proposals compare real implementation/condition differences, including
  revisions of existing modules, without fixed bold-move or cold-axis quotas.
- The shared native Arbor backend records execution-time comparator identity
  and completion order; legacy/changed-contract values stay unknown. Small
  positive changes count as progress. The agent selects a useful revision,
  different route or conclusion without a mandatory family-level novelty claim.

## 2026-10-21 — Constructive ideation handoffs

- Carry source operations/conditions, actual parent code and scoped observations
  from ideation into Forge/Autoresearch implementation; reuse existing records.
- Add a read-only context renderer: explicit same-candidate/scope corrections
  separate current interpretations from history, without deleting measurements.
  Ambiguous links and legacy Markdown remain readable, never a permission gate.
- Offer repair/transfer/composition/objective/information design moves, without
  fixed novelty/effect thresholds, new skills or compulsory diagnostic stages.
- Add CPU regression coverage. This is an interface change, not a demonstrated
  increase in research success; no automatic migration of running campaigns.
- Align generated Forge programs with the same development contract: retain
  measured small gains, reuse authorized setup, and keep evaluation integrity
  separate from editable training operations. Ordinary repairs do not require
  another protocol or approval round.
- Load method-construction guidance at the actual Arbor coordinator entrypoint,
  not only in strict mode. Historical verdicts do not ban untested relatives;
  native and skill executors preserve observations and their tested scope.

- Align Arbor construction guidance and fallback tooling: preserve source/results
  in executor context and support an explicit pinned parent implementation via
  worktree --base-node-id. No silent fallback when that parent cannot be resolved.


## 2026-10-21 — Runtime failure accounting follow-up

- Ordinary nonzero CLI exits no longer increment or clear prep/stall/poison
  counters. Preserve partial files, guidance and usage, without accepting an
  incomplete turn as a successful progress baseline.
- Waiting and runtime-error categories now participate in same-session
  cumulative cost deltas; a category change cannot charge the earlier turn again.
- Missing USD fields are inserted into the budget section, never appended under
  GPU statistics; ledger deltas and state totals are both regression-checked.
- Added crash/counter/receipt and waiting/error cumulative-cost regressions.
  No resource caps, research gates or blanket engineering bypass were added.

## 2026-10-20 — Runtime wait, construction and instruction contracts

- Human waiting states share one gate: no model polling; a reply/advance allows
  one assessment, without granting resources or clearing hard pauses.
- Prep and stall accounting consume the same before/after engineering evidence.
  Code, configuration, launchers and analysis count; bookkeeping and repeated
  content do not. Explicit file registration covers deep/external implementations.
- Optional scoped instruction IDs and explicit supersession preserve immutable
  history and freeze the active revision at each turn boundary. Legacy steer
  remains append-only; global permissions are not overwritten by task replacement.
- Structured three-line runtime receipts separate operational failure/waiting
  from scientific conclusions. Existing watchdog and cumulative accounting stay.
- Isolated regression coverage includes restart, failed delivery, same-clock
  ordering, orphan progress recovery and mid-turn replacement.

## 2026-10-19 In-flight turn supervision

- Observe streaming CLI activity with persistent heartbeat/status, soft idle warnings and identity-checked hard idle interruption. Absolute turn duration remains unlimited by default.
- Add turn-scoped operator renewal. Retain SID and pending guidance after timeout; interrupted calls do not increment or reset prep/stall/poison counters.
- Protect registered attached experiments from CLI cancellation cascades; independent jobs are never signalled. Expose a safety hold rather than claiming every silent tool can be interrupted safely.
- Retain real elapsed/available usage accounting and prevent timeout-orphan success acknowledgement. Add deterministic CPU tests; no real model/GPU calls required.

## 2026-10-19 Bounded runtime inspection and recovery

- Bound progress inspection by directory entries, bytes and time; cache content hashes and support project exclusions. Incomplete inspection is unknown, not proof of research stagnation.
- Index pending recovery, quarantine failed recovery for explicit retry, and archive unlaunched preflight turns without consuming guidance or deleting evidence.
- Add resource-wait backoff and optional time/process/heartbeat/memory observations. Preserve periodic reassessment; resource waiting is not a negative research verdict.
- Keep real resource-reassessment usage in accounting without incrementing research-stall counters. Consume continuation authorization once and expose a dry-run-first, evidence-bound historical prep repair.
- Verify the complete invoked runtime bundle, document detached operation, and add 19 deterministic CPU regression cases. No new research permission gates or GPU/model-dollar caps.

## 2026-10-17 Runtime liveness and recovery

- Bootstrap machine accounting independently of the model, including caller-supplied first turns.
- Persist resource recheck deadlines, expose unobservable jobs, and retain non-success job evidence.
- Fence session resets with an epoch; record queued/submitted/delivered guidance and reject unknown terminal events.
- Add opt-in inline delegation, takeover/runtime-path diagnostics and 27 CPU runtime regressions.
- Resource statistics and scientific verdict policies are unchanged. This validates deterministic runtime behavior, not research outcomes.

## 2026-10-14 Runtime recovery and policy consistency

- Preserve cumulative model costs across recovered turns, including old string snapshots; missing authorization sources do not activate a monetary limit. GPU usage remains statistics only.
- Generate the accounting helper version from one source and migrate existing 4.8 helpers once to 4.9; handle NUL-containing process identities explicitly.
- Judge baselines by the task and contribution rather than publication year; keep exploration separate from paper-level comparisons.
- Add isolated CPU adapter regression tests to the standard test command. Source validation does not imply live deployment or a real-model research-loop acceptance.

## 2026-10-14 — opt-in shared GPU pool

- Per-user pool shared by both CLIs: configurable target, idle-memory holding, foreground-job handoff, own-holder-only release, lease cleanup and status. Default target 4, exclusions 0/5. No new skill or research gate; existing campaigns unchanged.
- CPU-only regression plus isolated real CUDA hold/handoff/daemon-death smoke; fleet evidence is maintained separately from source tests.

## 2026-10-14 — on-demand GPU reservation skill correction

- Add discoverable gpu-reserve for 占卡/蹲卡/释放显卡; installation/configuration is inert, and run refuses implicit service startup.
- New defaults: no excluded indices, target four on current host, compute occupancy via finite CUDA arithmetic. Memory-only mode remains available; explicit user exclusions are preserved.
- Fleet installation leaves all pools stopped. This supersedes the earlier deployment's automatic activation and default 0/5 exclusions.

## 2026-10-14 — configurable utilization target

- Compute occupancy defaults to a 75% utilization target, regulated with real NVML samples and finite CUDA pulses; --utilization adjusts the target without starting a stopped pool.
- No activation on installation: retain on-demand gpu-reserve semantics, no fixed excluded indices. CPU tests cover feedback direction and target validation.

## 2026-11-02 — Windows decision worker and SSH handoff

- Add an opt-in native Windows Codex worker and per-project SSH bridge, reusing existing Linux Lemvo controllers and ledgers.
- Add durable request claims, output acknowledgement, separate provider sessions, worker restart recovery, and safe planned Windows/server handoff.
- Add managed Windows skill installation, preserving local overrides and existing Windows GPU reservation skills.
- No active research campaigns are automatically adopted or restarted. See desktop/README.md for recovery boundaries.
