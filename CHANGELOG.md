## 2026-12-07 (v3.0.11) — Milestone Child-ID/Attempt/Stream/Scope Hardening, Native Batch Delivery & Strategy Harvest/Seed/Comparator Fixes

- `job-events.py`: honored `parent_run_id`/`parent_job_id` when child milestone artifacts carry distinct nested `run_id` values (`nested_run_ids`), preferred explicit arm/dict keys over parent `run_id` (`distinct_arms`), recognized `'attempt'` on progress containers (`retry_container`), let referenced result failure/non-zero `exit_code` override default JSONL `'completed'` envelopes (`failed_references`), replaced the 1 MiB JSONL abort cap with bounded streaming scan (`growing_event_stream`), disambiguated sibling `*-progress.json` prefix matches (`unscoped_autodiscovery`), switched `_file_content_sig` to chunked streaming SHA-256 up to 32 MiB (`identical_large_eval_rewrites`), loaded structured ledger entries in `publish_telemetry_advisories()` (`dispatch_harvest`), and added `reconcile_non_terminal_job_list()` for native-only registries.
- `native-event-owner.py`: replaced lossy `[:8000]` receipt prompt slicing with compact non-truncating serialization and chunked milestone acknowledgments (`delivered_receipt_milestones` + `receipt_file` / `receipt_name` references) so large batches (e.g., 48+ arms) never drop trailing arms or `unstarted_remaining` while marking receipts consumed; reconciled native-only `.runtime-events/jobs.json` entries without materializing `.lemvo-jobs.json`; and narrowed `science_fingerprint()` `reports/` exclusions to telemetry files so independent `reports/comparison.jsonl` artifacts trigger wakes.
- `research-strategy.py`: excluded `running` / `evaluation_pending` / unscored rows from harvested evaluation records and enforced `eval_contract` matching in `audit_workspace_execution()`, enforced seed matching on checkpoint directories in `assess_proposal_marginal_value()`, and bound `has_verified_improvement` paired-CI promotion to anchor-matched comparators and favorable point direction (`analyze` + `_register_prediction_attempt`).
- `work-unit.py`: verified job identity parity between `.lemvo-jobs.json` and `.lemvo-jobstates.json` in `_load_fresh_jobstates()` so stale snapshots from prior jobs cannot shadow active jobs.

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

# Changelog

## 2026-11-02 — Windows decision worker and SSH handoff

- Add an opt-in native Windows Codex worker and per-project SSH bridge, reusing existing Linux Lemvo controllers and ledgers.
- Add durable request claims, output acknowledgement, separate provider sessions, worker restart recovery, and safe planned Windows/server handoff.
- Add managed Windows skill installation, preserving local overrides and existing Windows GPU reservation skills.
- No active research campaigns are automatically adopted or restarted. See desktop/README.md for recovery boundaries.
