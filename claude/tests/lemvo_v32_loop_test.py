"""CPU & POSIX tests for Lemvo v3.2 closed-loop governance, telemetry, supervisor, and watchdog."""
import importlib.util
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parent
TPL_DIR = HERE.parent / 'skills/research-orchestrator/templates'
if not TPL_DIR.is_dir():
    TPL_DIR = HERE

STRATEGY_PATH = TPL_DIR / 'research-strategy.py'
WORK_UNIT_PATH = TPL_DIR / 'work-unit.py'
JOB_EVENTS_PATH = TPL_DIR / 'job-events.py'
NATIVE_OWNER_PATH = TPL_DIR / 'native-event-owner.py'
IDEA_GATE_PATH = TPL_DIR / 'idea-gate.py'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


strategy = _load(STRATEGY_PATH, 'lemvo_v32_strategy_mod')
work = _load(WORK_UNIT_PATH, 'lemvo_v32_work_mod')
job_events = _load(JOB_EVENTS_PATH, 'lemvo_v32_job_events_mod')
idea_gate = _load(IDEA_GATE_PATH, 'lemvo_v32_idea_gate_mod')


class LemvoV32LoopTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp(prefix='lemvo-v32-test-')
        self.root = Path(self.tmp)
        os.chdir(str(self.root))
        (self.root / 'turns').mkdir(parents=True, exist_ok=True)
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        (self.root / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
        (self.root / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
        (self.root / '.autoloop-session-id').write_text('sid-v32-initial', encoding='utf-8')
        self.input = self.root / 'input.md'
        self.input.write_text('Continue research cleanly.\n', encoding='utf-8')
        self._saved_env = {}
        for k in (
            'LEMVO_MESSAGE_KIND', 'LEMVO_SUPERVISOR_MOCK_JSON', 'LEMVO_PI_MOCK_VERDICT_JSON',
            'LEMVO_PI_ARBITER_MODE',
            'LEMVO_MAX_TURNS_WITHOUT_DECISION_CHANGE', 'LEMVO_SUPERVISOR_MODE',
            'LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS', 'LEMVO_MACRO_REVIEW_MODE',
            'LEMVO_IDEA_CHECKPOINT_MODE', 'LEMVO_IDEATION_TOURNAMENT',
            'LEMVO_IDEATION_MOCK_TOURNAMENT_JSON', 'LEMVO_MACRO_REVIEW_AUTO_ESCALATE',
            'LEMVO_IDEA_GATE_STRICT',
        ):
            self._saved_env[k] = os.environ.pop(k, None)
        os.environ['LEMVO_PI_ARBITER_MODE'] = 'off'

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_turn_with_result(self, tid, res_status='succeeded', work_status='completed',
                              summary='Turn done', next_obj='', next_kind='experiment',
                              metrics=None, limitations=None, changed_files=None, is_fallback=False):
        td = self.root / 'turns' / tid
        td.mkdir(parents=True, exist_ok=True)
        out_p = td / 'prompt.md'
        plan = work.prepare(td, self.input, out_p, 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        if changed_files:
            changes = []
            for rel in changed_files:
                fp = self.root / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text('# artifact %s %s\n' % (tid, rel), encoding='utf-8')
                changes.append({'path': rel, 'basis': 'registered'})
            (td / 'progress.json').write_text(json.dumps({
                'schema': 1, 'turn_id': tid, 'kind': 'construction',
                'progress': True, 'changes': changes,
            }), encoding='utf-8')
        (td / 'result.json').write_text(json.dumps({
            'status': res_status,
            'engine_rc': 0,
            'next_action': 'waiting_jobs' if work_status == 'waiting' else 'continue',
        }), encoding='utf-8')
        if not is_fallback:
            wr = {
                'status': work_status,
                'summary': summary,
                'artifact_refs': list(changed_files or []),
                'metrics': metrics if metrics is not None else [],
                'limitations': limitations if limitations is not None else [],
            }
            if next_obj:
                wr['next_task'] = {'kind': next_kind, 'objective': next_obj}
            (td / 'work-result.json').write_text(json.dumps(wr), encoding='utf-8')
        settled = work.settle(td, 0, '.autoloop-session-id')
        return td, plan, settled

    def test_blueprint_lifecycle_prevents_premature_completion(self):
        (self.root / 'CHARTER.md').write_text('# Visual OPD Research\nTest teacher-student OPD.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Improve Visual OPD accuracy\nresearch_plan:\n  stage: exploration\n',
            encoding='utf-8',
        )
        bp = work._blueprint_payload('t_bp_0', 'PIVOT_ARCHITECTURE', {
            'summary': 'Visual OPD teacher-student KL rollout',
            'selected_candidate': {
                'family_id': 'visual_opd_v1',
                'intervention_tier': 'T3',
                'intervention_layer': 'training_data_scale_or_objective',
                'operator_diff': 'Train 3B student with 7B teacher logprob distillation',
                'falsifiable_prediction': 'Improves dev accuracy > +2.0%',
            },
        }, smod=strategy)
        work.atomic(Path('.lemvo-active-blueprint.json'), bp)

        # 1) Fallback partial turn (no work-result.json) must NOT mark blueprint executed
        self._run_turn_with_result(
            't_bp_1', work_status='partial', is_fallback=True,
            changed_files=['scripts/visual_opd_helper.py'],
        )
        bp1 = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp1['status'], 'implementing')
        self.assertFalse(bp1['deliverable_verified'])

        # 2) Explicit completed turn that only edited code (progress.json present, 0 metrics, 0 jobs, 0 exp) -> implementing
        self._run_turn_with_result(
            't_bp_2', work_status='completed',
            summary='Prepared Visual OPD script; not yet executed on GPU',
            changed_files=['scripts/run_visual_opd.py'],
            next_obj='Keep auditing dataset script',
        )
        bp2 = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp2['status'], 'implementing')
        self.assertFalse(bp2['deliverable_verified'])

        # Next prepare keeps blueprint active and overrides unrelated next_task
        td3 = self.root / 'turns' / 't_bp_3'
        plan3 = work.prepare(td3, self.input, td3 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        wu3 = work.load(td3 / 'work-unit.json')
        self.assertEqual(plan3['blueprint_dispatched_turn_id'], 't_bp_0')
        self.assertIn('visual_opd_v1', wu3['objective'])

        # 3) Waiting turn while active GPU job runs -> running_job with bound_run_ids
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([{
            'run_id': 'opd_train_1',
            'name': 'opd_train_1',
            'family_id': 'visual_opd_v1',
            'status': 'running',
            'pid': os.getpid(),
        }]), encoding='utf-8')
        self._run_turn_with_result(
            't_bp_3', work_status='waiting',
            summary='Launched GPU job opd_train_1 and waiting',
        )
        bp3 = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp3['status'], 'running_job')
        self.assertIn('opd_train_1', bp3['bound_run_ids'])

        # 4) Once job finishes and experiment is logged, settle marks blueprint executed with deliverable_verified=True
        done_path = self.root / 'logs/opd_train_1.done.json'
        done_path.write_text(json.dumps({'run_id': 'opd_train_1', 'status': 'succeeded', 'exit_code': 0}), encoding='utf-8')
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([{
            'run_id': 'opd_train_1',
            'name': 'opd_train_1',
            'family_id': 'visual_opd_v1',
            'status': 'succeeded',
            'done_file': str(done_path),
        }]), encoding='utf-8')
        (self.root / 'logs/experiments.jsonl').write_text(json.dumps({
            'exp_id': 'opd_train_1', 'family_id': 'visual_opd_v1',
            'intervention_tier': 'T3', 'metric': 0.68, 'outcome': 'KEEP',
        }) + '\n', encoding='utf-8')
        self._run_turn_with_result(
            't_bp_4', work_status='completed',
            summary='Harvested opd_train_1 dev accuracy 0.68',
            metrics=[{'split': 'dev', 'accuracy': 0.68}],
        )
        bp4 = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp4['status'], 'executed')
        self.assertTrue(bp4['deliverable_verified'])

        # 5) CAUSAL_DIAGNOSE (analysis kind) completes cleanly with CPU artifact deliverable
        diag_bp = work._blueprint_payload('t_diag_0', 'CAUSAL_DIAGNOSE', {
            'summary': 'Check spatial correspondence discrepancy across frozen cases',
            'discriminating_prediction': 'Separate mask shift vs label swap',
        }, smod=strategy)
        work.atomic(Path('.lemvo-active-blueprint.json'), diag_bp)
        self._run_turn_with_result(
            't_diag_1', work_status='completed',
            summary='Diagnosed 2 frozen cases cleanly',
            changed_files=['reports/causal_diag.md'],
        )
        bp_diag = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp_diag['status'], 'executed')
        self.assertTrue(bp_diag['deliverable_verified'])

    def test_opd_prep_audit_loop_detection_and_constraint_authority(self):
        (self.root / 'CHARTER.md').write_text('# Visual OPD\nMeasure OPD vs SFT.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n'
            '  objective: Validate Visual OPD teacher-student training\n'
            'research_plan:\n'
            '  stage: exploration\n'
            '  constraints:\n'
            '    - id: human_blind_gate\n'
            '      kind: confirmation_lock\n'
            '      statement: Pending independent answer-blind human reviewer for 2 EditCLEVR cases\n'
            '      authority: agent_proposed\n'
            '      status: active\n'
            '    - id: gpu_owner_boundary\n'
            '      kind: safety_boundary\n'
            '      statement: Do not touch GPU 0 or 4 owned by tyq\n'
            '      authority: user_explicit\n'
            '      source_ref: user-steer\n'
            '      status: active\n',
            encoding='utf-8',
        )
        rc = strategy.parse_research_constraints(self.root)
        by_id = dict((c['id'], c) for c in rc['constraints'])
        self.assertTrue(by_id['human_blind_gate']['revisable_in_exploration'])
        self.assertFalse(by_id['human_blind_gate']['protected'])
        self.assertFalse(by_id['gpu_owner_boundary']['revisable_in_exploration'])
        self.assertTrue(by_id['gpu_owner_boundary']['protected'])

        # 3 prep turns editing renamed scripts with renamed family labels, hitting same unresolved blocker
        for i, fname in enumerate(('scripts/audit_flowbench_v1.py', 'scripts/audit_centroid_v2.py', 'scripts/audit_mask_v3.py'), 1):
            self._run_turn_with_result(
                't_audit_%d' % i, work_status='partial',
                summary='Audited correspondence in %s (family_%d); independent answer-blind review still unresolved' % (fname, i),
                limitations=['Pending independent answer-blind human reviewer for 2 EditCLEVR cases'],
                changed_files=[fname],
                next_obj='Run correspondence check v%d on metadata' % (i + 1),
                next_kind='analysis',
            )
        # Idle job-wait cycle (no file edits, status=waiting) must NOT inflate work turn stall counter
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'bg1', 'status': 'running', 'pid': os.getpid()}]), encoding='utf-8')
        td_w = self.root / 'turns/t_wait_idle'
        td_w.mkdir(parents=True, exist_ok=True)
        work.prepare(td_w, self.input, td_w / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td_w / 'result.json').write_text(json.dumps({'status': 'succeeded', 'next_action': 'waiting_jobs', 'engine_rc': 0}), encoding='utf-8')
        work.report(td_w, 'waiting', 'Waiting for bg1')
        work.settle(td_w, 0, '.autoloop-session-id')
        (self.root / '.lemvo-jobs.json').write_text('[]', encoding='utf-8')

        snap = strategy.analyze(self.root)
        self.assertEqual(snap['turns_without_decision_change'], 3)
        self.assertTrue(snap['repeated_blocker_detected'])
        self.assertTrue(snap['repeated_blocker_armed'])
        self.assertTrue(snap['active_blocking_constraint']['revisable_in_exploration'])

        # Prompt surfaces OPEN RESEARCH COMMITMENT & CONSTRAINT GOVERNANCE NOTE
        td_chk = self.root / 'turns/t_audit_check'
        work.prepare(td_chk, self.input, td_chk / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        ptxt = (td_chk / 'prompt.md').read_text(encoding='utf-8')
        self.assertIn('OPEN RESEARCH COMMITMENT & CONSTRAINT CONTEXT', ptxt)
        self.assertIn('CONSTRAINT GOVERNANCE NOTE', ptxt)

        # Protected user_explicit constraint: supervisor cannot REVISE_AGENT_CONSTRAINT -> coerced to REQUEST_AUTHORIZATION
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Run on shared host\n'
            'research_plan:\n  stage: exploration\n'
            '  constraints:\n'
            '    - id: gpu_owner_boundary\n'
            '      kind: safety_boundary\n'
            '      statement: Only GPU 0 owned by tyq exists; do not touch\n'
            '      authority: user_explicit\n'
            '      source_ref: charter\n'
            '      status: active\n',
            encoding='utf-8',
        )
        work.atomic(Path('.lemvo-commitment-state.json'), {
            'schema': 'lemvo-commitment-state', 'schema_version': 1, 'state_version': 3,
            'goal': 'Run on shared host',
            'active_question': 'Need GPU slot',
            'last_evidence_change': '', 'last_evidence_digest': 'abc',
            'missing_answer': 'Only GPU 0 owned by tyq exists',
            'turns_without_decision_change': 3, 'work_turns_total': 3,
            'last_blocker_fp': strategy.normalize_blocker_fingerprint('Only GPU 0 owned by tyq exists'),
        })
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT',
            'target_constraint_id': 'gpu_owner_boundary',
            'next_action': 'Use GPU 0 anyway',
            'rationale': 'Override safety boundary',
        })
        td_guard = self.root / 'turns/t_guard_test'
        plan_g = work.prepare(td_guard, self.input, td_guard / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        sv = work.load(td_guard / 'supervisor-verdict.json')
        self.assertEqual(plan_g['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertEqual(sv['action'], 'REQUEST_AUTHORIZATION')
        self.assertTrue(sv.get('guardrail_downgraded_protected_constraint'))

    def test_healthy_cpu_theoretical_research_resets_without_false_positive(self):
        (self.root / 'CHARTER.md').write_text('# Exact Theorem Derivation\nProve regret bound on CPU.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Prove tighter regret bound in theorem 2\nresearch_plan:\n  stage: exploration\n',
            encoding='utf-8',
        )
        steps = [
            ('proofs/lemma1.md', 'Proved spectral norm bound for block matrix', 'Derive martingale concentration lemma 2'),
            ('proofs/lemma2.md', 'Verified Azuma inequality constants numerically on CPU', 'Verify lower bound counterexample on toy graph'),
            ('proofs/counterexample.py', 'Found tight tightness gap = O(log d) on CPU check', 'Combine lemma 1 + 2 into Theorem 2 proof'),
            ('proofs/theorem2.md', 'Completed full Theorem 2 proof with tight rate', 'Run independent symbolic SymPy edge-case suite'),
            ('proofs/verify_sympy.py', 'Verified all edge cases n=1..64 on CPU', 'Draft final section proofs'),
        ]
        for idx, (fpath, summ, nxt) in enumerate(steps, 1):
            _, plan, _ = self._run_turn_with_result(
                't_cpu_%d' % idx, work_status='completed',
                summary=summ, changed_files=[fpath], next_obj=nxt, next_kind='research',
            )
            self.assertFalse(plan['supervisor_invoked'])
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['turns_without_decision_change'], 0)
        self.assertFalse(snap['repeated_blocker_detected'])
        self.assertFalse((self.root / '.lemvo-supervisor-decisions.jsonl').exists())

    def test_event_driven_supervisor_dedup_versioning_and_non_compliance_escalation(self):
        (self.root / 'CHARTER.md').write_text('# OPD Study\nEvaluate real Visual OPD.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Evaluate Visual OPD\n'
            'research_plan:\n  stage: exploration\n'
            '  constraints:\n'
            '    - id: audit_gate\n'
            '      kind: confirmation_lock\n'
            '      statement: Awaiting manual correspondence verification before training\n'
            '      authority: agent_proposed\n'
            '      status: active\n',
            encoding='utf-8',
        )
        for i in range(1, 4):
            self._run_turn_with_result(
                't_st_%d' % i, work_status='partial',
                summary='Audit round %d incomplete' % i,
                limitations=['Awaiting manual correspondence verification before training'],
                changed_files=['scripts/audit_%d.py' % i],
                next_obj='Keep verifying manual correspondence %d' % i,
            )

        # Turn 4: event-driven Supervisor fires once with REASSIGN_ACTION
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REASSIGN_ACTION',
            'target_constraint_id': 'audit_gate',
            'next_action': 'Launch Qwen2.5-VL-3B Visual OPD smoke training on free GPU 3 immediately.',
            'expected_deliverable': 'Running GPU training job or logged dev metric',
            'rationale': '3 metadata-audit turns produced 0 decision change.',
        })
        td4 = self.root / 'turns/t_sup_4'
        plan4 = work.prepare(td4, self.input, td4 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertTrue(plan4['supervisor_invoked'])
        self.assertFalse(plan4['supervisor_reused_cached'])
        self.assertEqual(plan4['supervisor_action'], 'REASSIGN_ACTION')
        sv_lines_1 = (self.root / '.lemvo-supervisor-decisions.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(sv_lines_1), 1)

        # Simulated restart before Turn 4 settles -> cache hit (0 duplicate calls!)
        td4_restart = self.root / 'turns/t_sup_4_restart'
        plan4r = work.prepare(td4_restart, self.input, td4_restart / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertTrue(plan4r['supervisor_invoked'])
        self.assertTrue(plan4r['supervisor_reused_cached'])
        self.assertEqual(len((self.root / '.lemvo-supervisor-decisions.jsonl').read_text(encoding='utf-8').splitlines()), 1)

        # Turn 4 settles non-compliantly (worker repeats exact same blocker and tries to revert next_task)
        (td4 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td4 / 'work-result.json').write_text(json.dumps({
            'status': 'partial',
            'summary': 'Reverted to manual audit v4 instead of launching GPU training',
            'artifact_refs': ['scripts/audit_4.py'],
            'metrics': [],
            'limitations': ['Awaiting manual correspondence verification before training'],
            'next_task': {'kind': 'analysis', 'objective': 'Run audit v5 manually'},
        }), encoding='utf-8')
        work.settle(td4, 0, '.autoloop-session-id')
        com4 = work.load(Path('.lemvo-commitment-state.json'))
        self.assertEqual(com4['active_directive']['compliance_status'], 'non_compliant_same_blocker')
        self.assertIn('Launch Qwen2.5-VL-3B Visual OPD', com4['next_action'])  # Anti-reversion!

        # Turn 5: deterministic escalation without second LLM review (REVISE_AGENT_CONSTRAINT)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        td5 = self.root / 'turns/t_sup_5'
        plan5 = work.prepare(td5, self.input, td5 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        sv5 = work.load(td5 / 'supervisor-verdict.json')
        self.assertTrue(plan5['supervisor_invoked'])
        self.assertEqual(plan5['supervisor_action'], 'REVISE_AGENT_CONSTRAINT')
        self.assertTrue(sv5.get('escalated_without_re_review'))

        # If worker STILL repeats same blocker even after REVISE_AGENT_CONSTRAINT -> escalates to REQUEST_AUTHORIZATION
        (td5 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td5 / 'work-result.json').write_text(json.dumps({
            'status': 'partial',
            'summary': 'Still waiting on manual review despite constraint revision',
            'artifact_refs': [],
            'metrics': [],
            'limitations': ['Awaiting manual correspondence verification before training'],
        }), encoding='utf-8')
        work.settle(td5, 0, '.autoloop-session-id')
        td6 = self.root / 'turns/t_sup_6'
        plan6 = work.prepare(td6, self.input, td6 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        sv6 = work.load(td6 / 'supervisor-verdict.json')
        self.assertEqual(plan6['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertTrue(sv6.get('escalated_without_re_review'))

    def test_long_job_telemetry_raw_result_manifest_steady_rate_and_advisory(self):
        raw_res = self.root / 'results/dev_eval/shard0.jsonl'
        raw_res.parent.mkdir(parents=True, exist_ok=True)
        raw_res.write_text(''.join(json.dumps({'id': i}) + '\n' for i in range(10)), encoding='utf-8')
        receipts = self.root / '.lemvo-receipts'
        states_f = self.root / '.lemvo-jobstates.json'

        # 1) Job with raw_result_file and NO total_units -> counts 10 items, omits fabricated ETA
        job_no_tot = {
            'run_id': 'vp-shard-0', 'name': 'vp-shard-0',
            'status': 'running', 'pid': os.getpid(),
            'started_epoch': time.time() - 100.0,
            'raw_result_file': 'results/dev_eval/shard0.jsonl',
        }
        job_events.reconcile_non_terminal_job_list([job_no_tot], states_f, receipts, root=self.root, write_states=True)
        st1 = work.load(states_f)
        self.assertEqual(st1[0]['progress']['completed_units'], 10)
        self.assertNotIn('total_units', st1[0]['progress'])
        self.assertNotIn('eta_remaining_sec', st1[0]['progress'])

        # 2) Manifest file infers total_units cleanly
        mf = self.root / 'manifests/dev.json'
        mf.parent.mkdir(parents=True, exist_ok=True)
        mf.write_text(json.dumps([{'id': i} for i in range(100)]), encoding='utf-8')
        job_mf = dict(job_no_tot, cmd='python run.py --manifest manifests/dev.json')
        prog_mf = job_events._extract_job_progress(job_mf, {'pid': os.getpid()}, self.root, {}, [], time.time())
        self.assertEqual(prog_mf['completed_units'], 10)
        self.assertEqual(prog_mf['total_units'], 100)
        self.assertTrue(prog_mf['total_units_inferred'])
        self.assertIn('eta_remaining_sec', prog_mf)

        # 3) Cold-start stage='loading' (600s) + steady-state ticks -> recent_sec_per_unit unskewed, healthy job = 0 advisories
        ph = {}
        base_t = 1000000.0
        job_cold = {
            'run_id': 'long_train', 'name': 'long_train', 'status': 'running', 'pid': os.getpid(),
            'started_epoch': base_t, 'total_units': 1000, 'expected_sec_per_unit': 10.0,
            'completed_units': 0, 'stage': 'loading',
        }
        p_cold = job_events._extract_job_progress(job_cold, {}, self.root, {}, [], base_t + 600.0, progress_history=ph)
        self.assertEqual(p_cold['stage'], 'loading')
        self.assertNotIn('recent_sec_per_unit', p_cold)
        self.assertNotIn('eta_remaining_sec', p_cold)

        # First steady unit completed at +610, then 2 more units in 20s (+630 -> 10.0s/unit!)
        job_s1 = dict(job_cold, completed_units=1, stage='running')
        job_events._extract_job_progress(job_s1, {}, self.root, {}, [], base_t + 610.0, progress_history=ph)
        job_s2 = dict(job_cold, completed_units=3, stage='running')
        p_s2 = job_events._extract_job_progress(job_s2, {}, self.root, {}, [], base_t + 630.0, progress_history=ph)
        self.assertAlmostEqual(p_s2['recent_sec_per_unit'], 10.0, places=2)
        # Healthy 300k sec (~3.5 day) job with on-target steady rate emits ZERO advisories!
        job_events.reconcile_non_terminal_job_list([dict(job_s2, completed_units=10)], states_f, receipts, root=self.root)
        adv_files = list(receipts.glob('job-advisory-*.json'))
        self.assertEqual(adv_files, [])

        # 4) Severe slowdown (60s/unit vs expected 5s/unit) emits strictly ONE severe_eta_deviation receipt & wakes Supervisor once
        slow_ph = {}
        slow_job = {
            'run_id': 'slow_eval', 'name': 'slow_eval', 'status': 'running', 'pid': os.getpid(),
            'started_epoch': base_t, 'total_units': 500, 'expected_sec_per_unit': 5.0,
            'completed_units': 10, 'stage': 'running',
        }
        job_events._extract_job_progress(slow_job, {}, self.root, {}, [], base_t + 600.0, progress_history=slow_ph)
        p_slow = job_events._extract_job_progress(dict(slow_job, completed_units=20), {}, self.root, {}, [], base_t + 1200.0, progress_history=slow_ph)
        self.assertAlmostEqual(p_slow['recent_sec_per_unit'], 60.0, places=2)
        slow_row = {'name': 'slow_eval', 'run_id': 'slow_eval', 'status': 'running', 'producer_alive': True, 'progress': p_slow}
        emitted1 = job_events.publish_telemetry_advisories([slow_job], [slow_row], receipts, self.root)
        emitted2 = job_events.publish_telemetry_advisories([slow_job], [slow_row], receipts, self.root)
        self.assertEqual(emitted1, 1)
        self.assertEqual(emitted2, 0)

        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REASSIGN_ACTION',
            'next_action': 'Inspect slow_eval throughput regression before finishing all 500 units.',
            'rationale': 'recent_sec_per_unit is 12x expected',
        })
        td_eta = self.root / 'turns/t_eta_wake'
        plan_eta = work.prepare(td_eta, self.input, td_eta / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertTrue(plan_eta['supervisor_invoked'])
        self.assertEqual(plan_eta['supervisor_action'], 'REASSIGN_ACTION')

    @unittest.skipIf(os.name == 'nt', 'Linux /proc watchdog test')
    def test_native_event_owner_watchdog_terminates_hung_cli_preserves_detached_and_attached_jobs(self):
        # Subtest A: Hung mock CLI is terminated via watchdog while detached job survives untouched
        detached = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            d_stat = Path('/proc/%d/stat' % detached.pid).read_text().rsplit(')', 1)[1].split()[19]
            (self.root / '.lemvo-jobs.json').write_text(json.dumps([{
                'run_id': 'detached_gpu_job', 'name': 'detached_gpu_job',
                'pid': detached.pid, 'pid_start': d_stat, 'status': 'running',
            }]), encoding='utf-8')
            (self.root / 'START.md').write_text('Initial prompt\n', encoding='utf-8')
            (self.root / '.runtime-events').mkdir(parents=True, exist_ok=True)
            (self.root / '.runtime-events/wake.json').write_text(
                json.dumps({'event_id': 'start_wd_a', 'reason': 'watchdog test launch'}),
                encoding='utf-8',
            )
            hung_cli = self.root / 'mock_hung_cli.py'
            hung_cli.write_text('import sys, time\nsys.argv\ntime.sleep(30)\n', encoding='utf-8')

            env = os.environ.copy()
            env['LEMVO_TURN_SOFT_IDLE_SEC'] = '0.25'
            env['LEMVO_TURN_HARD_IDLE_SEC'] = '0.7'
            env['LEMVO_TURN_TERM_GRACE_SEC'] = '0.25'
            env['LEMVO_TURN_POLL_SEC'] = '0.1'

            owner = subprocess.Popen(
                [sys.executable, str(NATIVE_OWNER_PATH), '--root', str(self.root),
                 '--engine', 'claude', '--poll', '0.1',
                 '--launcher-json', json.dumps([sys.executable, str(hung_cli)])],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ev_path = self.root / '.runtime-events/owner_events.jsonl'
                deadline = time.time() + 8.0
                seen_types = []
                while time.time() < deadline:
                    if ev_path.is_file():
                        seen_types = [json.loads(l).get('type') for l in ev_path.read_text(encoding='utf-8').splitlines() if l.strip()]
                        if 'cli_watchdog_terminate' in seen_types and 'cli_os_exit' in seen_types:
                            break
                    time.sleep(0.1)
                (self.root / 'PAUSE').write_text('done\n', encoding='utf-8')
                owner.wait(timeout=5)
                self.assertIn('cli_idle_warning', seen_types)
                self.assertIn('cli_watchdog_terminate', seen_types)
                self.assertIn('cli_os_exit', seen_types)
                self.assertIsNone(detached.poll())  # Detached job remained 100% alive!
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=5)
        finally:
            if detached.poll() is None:
                detached.kill()
                detached.wait(timeout=5)

        # Subtest B: Job spawned inside CLI process tree (attached) protects CLI from hard timeout kill
        (self.root / 'PAUSE').unlink()
        shutil.rmtree(str(self.root / '.runtime-events'), ignore_errors=True)
        (self.root / '.lemvo-jobs.json').unlink()
        (self.root / '.runtime-events').mkdir(parents=True, exist_ok=True)
        (self.root / '.runtime-events/wake.json').write_text(
            json.dumps({'event_id': 'start_wd_b', 'reason': 'watchdog attached test'}),
            encoding='utf-8',
        )
        att_script = self.root / 'cli_spawns_job.py'
        att_script.write_text(
            'import json, os, subprocess, sys, time\n'
            'from pathlib import Path\n'
            'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
            'st = Path("/proc/%d/stat" % child.pid).read_text().rsplit(")", 1)[1].split()[19]\n'
            'Path(".lemvo-jobs.json").write_text(json.dumps([{"run_id": "attached_child", "pid": child.pid, "pid_start": st, "status": "running"}]))\n'
            'time.sleep(2)\n'
            'child.terminate()\n'
            'child.wait(timeout=3)\n',
            encoding='utf-8',
        )
        env2 = os.environ.copy()
        env2['LEMVO_TURN_SOFT_IDLE_SEC'] = '0.2'
        env2['LEMVO_TURN_HARD_IDLE_SEC'] = '0.5'
        env2['LEMVO_TURN_TERM_GRACE_SEC'] = '0.2'
        env2['LEMVO_TURN_POLL_SEC'] = '0.1'
        owner2 = subprocess.Popen(
            [sys.executable, str(NATIVE_OWNER_PATH), '--root', str(self.root),
             '--engine', 'claude', '--poll', '0.1',
             '--launcher-json', json.dumps([sys.executable, str(att_script)])],
            env=env2,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ev_path2 = self.root / '.runtime-events/owner_events.jsonl'
            deadline = time.time() + 6.0
            seen_types2 = []
            while time.time() < deadline:
                if ev_path2.is_file():
                    seen_types2 = [json.loads(l).get('type') for l in ev_path2.read_text(encoding='utf-8').splitlines() if l.strip()]
                    if 'cli_timeout_protected_job' in seen_types2:
                        break
                time.sleep(0.1)
            (self.root / 'PAUSE').write_text('done\n', encoding='utf-8')
            owner2.wait(timeout=6)
            self.assertIn('cli_timeout_protected_job', seen_types2)
            self.assertNotIn('cli_watchdog_terminate', seen_types2)
        finally:
            if owner2.poll() is None:
                owner2.kill()
                owner2.wait(timeout=5)

        # Subtest C (v3.2.1): Native .runtime-events/jobs.json registry protects attached child too (isolated subdir)
        sub_c = self.root / 'native_att_sub'
        sub_c.mkdir(parents=True, exist_ok=True)
        (sub_c / 'START.md').write_text('Initial prompt\n', encoding='utf-8')
        (sub_c / '.runtime-events').mkdir(parents=True, exist_ok=True)
        (sub_c / '.runtime-events/wake.json').write_text(
            json.dumps({'event_id': 'start_wd_c', 'reason': 'native registry attached test'}),
            encoding='utf-8',
        )
        nat_script = sub_c / 'cli_spawns_native_job.py'
        nat_script.write_text(
            'import json, os, subprocess, sys, time\n'
            'from pathlib import Path\n'
            'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
            'st = Path("/proc/%d/stat" % child.pid).read_text().rsplit(")", 1)[1].split()[19]\n'
            'Path(".runtime-events/jobs.json").write_text(json.dumps([{"job_id": "native_att", "run_id": "native_att", "pid": child.pid, "start": st}]))\n'
            'time.sleep(2)\n'
            'child.terminate()\n'
            'child.wait(timeout=3)\n',
            encoding='utf-8',
        )
        owner3 = subprocess.Popen(
            [sys.executable, str(NATIVE_OWNER_PATH), '--root', str(sub_c),
             '--engine', 'claude', '--poll', '0.1',
             '--launcher-json', json.dumps([sys.executable, str(nat_script)])],
            env=env2,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ev_path3 = sub_c / '.runtime-events/owner_events.jsonl'
            deadline = time.time() + 6.0
            seen_types3 = []
            while time.time() < deadline:
                if ev_path3.is_file():
                    seen_types3 = [json.loads(l).get('type') for l in ev_path3.read_text(encoding='utf-8').splitlines() if l.strip()]
                    if 'cli_timeout_protected_job' in seen_types3:
                        break
                time.sleep(0.1)
            (sub_c / 'PAUSE').write_text('done\n', encoding='utf-8')
            owner3.wait(timeout=6)
            self.assertIn('cli_timeout_protected_job', seen_types3)
            self.assertNotIn('cli_watchdog_terminate', seen_types3)
        finally:
            if owner3.poll() is None:
                owner3.kill()
                owner3.wait(timeout=5)

    @unittest.skipIf(os.name == 'nt', 'Linux fcntl native-event-owner test')
    def test_v321_native_owner_adopt_preserves_saved_offset_and_replays_terminal(self):
        no = _load(NATIVE_OWNER_PATH, 'lemvo_v321_native_owner_mod')
        sub = Path(tempfile.mkdtemp(prefix='lemvo-v321-adopt-'))
        proc = None
        try:
            proc = subprocess.Popen(
                [sys.executable, '-c', 'import time; time.sleep(15)'],
                cwd=str(sub), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            so = sub / 'native-stdout.jsonl'
            so.write_text('{"type":"thread.started"}\n', encoding='utf-8')
            saved_off = so.stat().st_size
            owner1 = no.Owner(sub, engine='codex')
            ident = no.identity(proc.pid)
            no.save(owner1.path, {
                'offset': saved_off,
                'consumed': {},
                'offset_cli': {'pid': proc.pid, 'start': str(ident['start']), 'stdout': str(so)},
            })
            no.save(sub / 'EXECUTION_PRODUCER.json', {'pid': proc.pid, 'start': ident['start'], 'stdout': str(so)})
            with so.open('a', encoding='utf-8') as fh:
                fh.write('{"type":"turn.completed","usage":{"output_tokens":7}}\n')
            owner2 = no.Owner(sub, engine='codex')
            self.assertTrue(owner2.adopt())
            owner2.consume_stream()
            self.assertEqual(owner2.last_result.get('subtype'), 'success')
            self.assertEqual((owner2.last_result.get('usage') or {}).get('output_tokens'), 7)
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
            shutil.rmtree(str(sub), ignore_errors=True)

    def test_v321_blueprint_branch_isolation_and_empty_completed_guard(self):
        (self.root / 'CHARTER.md').write_text('Compare mechanisms.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Measure mechanism A\nprep:\n  next_min_probe: Old alpha sweep\n',
            encoding='utf-8',
        )
        bp = work._blueprint_payload('t0', 'PIVOT_ARCHITECTURE', {
            'selected_candidate': {'family_id': 'branch-a', 'operator_diff': 'Implement mechanism A'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp)

        # 1) Bare completed turn with empty progress.json -> NOT executed, still dispatches branch-a
        td1 = self.root / 'turns/t_empty_comp'
        td1.mkdir(parents=True, exist_ok=True)
        work.prepare(td1, self.input, td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td1 / 'progress.json').write_text(json.dumps({'progress': False, 'changes': []}), encoding='utf-8')
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'}), encoding='utf-8')
        (td1 / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Reviewed packet only.', 'artifact_refs': [], 'metrics': [], 'limitations': [],
        }), encoding='utf-8')
        work.settle(td1, 0, '.autoloop-session-id')
        bp_after_empty = work.load(work.ACTIVE_BLUEPRINT)
        self.assertEqual(bp_after_empty['status'], 'pending_execution')
        self.assertFalse(bp_after_empty['deliverable_verified'])
        td_next = self.root / 'turns/t_next_a'
        plan_next = work.prepare(td_next, self.input, td_next / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        self.assertEqual(plan_next['blueprint_dispatched_turn_id'], 't0')

        # 2) Sibling branch-b job MUST NOT bind or settle branch-a blueprint
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'job-b', 'family_id': 'branch-b', 'branch': 'branch-b', 'status': 'running'},
        ]), encoding='utf-8')
        (td_next / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'waiting_jobs'}), encoding='utf-8')
        (td_next / 'work-result.json').write_text(json.dumps({
            'status': 'waiting', 'summary': 'Waiting', 'artifact_refs': [], 'metrics': [], 'limitations': [],
        }), encoding='utf-8')
        work.settle(td_next, 0, '.autoloop-session-id')
        bp_sib_wait = work.load(work.ACTIVE_BLUEPRINT)
        self.assertEqual(bp_sib_wait['bound_run_ids'], [])
        self.assertNotEqual(bp_sib_wait['status'], 'running_job')

        (self.root / '.lemvo-jobs.json').write_text('[]', encoding='utf-8')
        (self.root / '.lemvo-jobs-history.jsonl').write_text(
            json.dumps({'run_id': 'job-b', 'status': 'succeeded', 'family_id': 'branch-b', 'exit_code': 0}) + '\n',
            encoding='utf-8',
        )
        # Unattributed experiment row MUST NOT settle branch-a either
        (self.root / 'logs/experiments.jsonl').write_text(
            json.dumps({'exp_id': 'unrelated-job', 'status': 'completed', 'metric': 0.9}) + '\n',
            encoding='utf-8',
        )
        td3 = self.root / 'turns/t_sib_done'
        td3.mkdir(parents=True, exist_ok=True)
        work.prepare(td3, self.input, td3 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td3 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.settle(td3, 0, '.autoloop-session-id')
        bp_still_open = work.load(work.ACTIVE_BLUEPRINT)
        self.assertNotEqual(bp_still_open['status'], 'executed')
        self.assertFalse(bp_still_open['deliverable_verified'])

    def test_v321_standing_user_constraint_and_repeated_metric_pending_stall(self):
        # 1) Standing protected user GPU rule must NOT cause false-positive stall on healthy CPU proof work
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Prove regret bound on CPU\n'
            'research_plan:\n  stage: exploration\n'
            '  constraints:\n'
            '    - id: shared_gpu\n'
            '      kind: safety_boundary\n'
            '      statement: Do not use GPU 0 which belongs to another user\n'
            '      authority: user_explicit\n'
            '      status: active\n',
            encoding='utf-8',
        )
        proof_steps = [
            ('proofs/cpu_1.md', 'Constructed spectral decomposition on CPU', 'Derive martingale variance bound'),
            ('proofs/cpu_2.md', 'Derived martingale variance bound on CPU', 'Build tight lower-bound counterexample'),
            ('proofs/cpu_3.md', 'Built tight lower-bound counterexample on CPU', 'Combine decomposition and counterexample into theorem'),
            ('proofs/cpu_4.md', 'Verified complete theorem edge cases with SymPy on CPU', 'Draft final theorem proof section'),
        ]
        for i, (fpath, summ, nxt_o) in enumerate(proof_steps, 1):
            _, plan, _ = self._run_turn_with_result(
                't_cpu_guard_%d' % i, work_status='completed',
                summary=summ,
                changed_files=[fpath],
                next_obj=nxt_o, next_kind='analysis',
            )
            self.assertFalse(plan['supervisor_invoked'])
        snap_cpu = strategy.analyze(self.root)
        self.assertEqual(snap_cpu['turns_without_decision_change'], 0)
        self.assertFalse(snap_cpu['repeated_blocker_detected'])
        self.assertIsNone(snap_cpu['active_blocking_constraint'])

        # 2) Repeated identical metrics & pending ledger rows must NOT reset stall counter
        for sub_name, use_met, add_pend in (('rep_met', True, False), ('pend_exp', False, True)):
            sub = Path(tempfile.mkdtemp(prefix='lemvo-v321-sub-'))
            old = os.getcwd()
            try:
                os.chdir(str(sub))
                (sub / 'turns').mkdir(); (sub / 'logs').mkdir()
                (sub / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (sub / '.autoloop-session-id').write_text('sid-sub', encoding='utf-8')
                (sub / 'input.md').write_text('Continue.\n', encoding='utf-8')
                (sub / 'research-state.yaml').write_text(
                    'research_plan:\n  stage: exploration\n  constraints:\n'
                    '    - id: label_audit\n      kind: confirmation_lock\n'
                    '      statement: Pending independent human review\n'
                    '      authority: agent_proposed\n      status: active\n',
                    encoding='utf-8',
                )
                for i in range(1, 6):
                    td = sub / 'turns' / ('t_%d' % i)
                    td.mkdir()
                    work.prepare(td, sub / 'input.md', td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                    fp = sub / 'audit' / ('v%d.py' % i)
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    fp.write_text('# %d\n' % i, encoding='utf-8')
                    (td / 'progress.json').write_text(json.dumps({'progress': True, 'changes': [{'path': 'audit/v%d.py' % i}]}), encoding='utf-8')
                    if add_pend:
                        with (sub / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
                            fh.write(json.dumps({'exp_id': 'cand-%d' % i, 'status': 'pending', 'family_id': 'later'}) + '\n')
                    (td / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
                    (td / 'work-result.json').write_text(json.dumps({
                        'status': 'partial',
                        'summary': 'Waiting on review',
                        'artifact_refs': ['audit/v%d.py' % i],
                        'metrics': [{'name': 'checked', 'value': 2}] if use_met else [],
                        'limitations': ['Pending independent human review'],
                        'next_task': {'kind': 'analysis', 'objective': 'Audit v%d' % i},
                    }), encoding='utf-8')
                    work.settle(td, 0, '.autoloop-session-id')
                sn = strategy.analyze(sub)
                self.assertGreaterEqual(sn['turns_without_decision_change'], 4, sub_name)
                self.assertTrue(sn['repeated_blocker_armed'], sub_name)
            finally:
                os.chdir(old)
                shutil.rmtree(str(sub), ignore_errors=True)

    def test_v321_targeted_revision_downgrade_next_action_confirmation_and_backfill(self):
        # 1) Multi-constraint: target_constraint_id='label_audit' revises label_audit WITHOUT touching shared_gpu
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Evaluate safely\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: shared_gpu\n      kind: safety_boundary\n      statement: Do not use GPU 0 which belongs to another user\n      authority: user_explicit\n      status: active\n'
            '    - id: label_audit\n      kind: confirmation_lock\n      statement: Pending independent human review\n      authority: agent_proposed\n      status: active\n',
            encoding='utf-8',
        )
        for i in range(1, 4):
            self._run_turn_with_result(
                't_mc_%d' % i, work_status='partial',
                summary='Still blocked on label audit',
                limitations=['Pending independent human review'],
                changed_files=['audit/r%d.py' % i],
                next_obj='Audit %d' % i,
            )
        snap = strategy.analyze(self.root)
        self.assertEqual((snap['active_blocking_constraint'] or {}).get('id'), 'label_audit')

        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT',
            'target_constraint_id': 'label_audit',
            'next_action': 'Run the CPU check with the exploratory label caveat.',
            'rationale': 'Revise self-imposed lock',
        })
        td_rev = self.root / 'turns/t_mc_rev'
        plan_rev = work.prepare(td_rev, self.input, td_rev / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertEqual(plan_rev['supervisor_action'], 'REVISE_AGENT_CONSTRAINT')
        com_rev = work.load(work.COMMITMENT_STATE)
        self.assertEqual((com_rev.get('blocking_constraint') or {}).get('id'), 'label_audit')
        self.assertEqual((com_rev.get('blocking_constraint') or {}).get('status'), 'revised_exploratory')
        self.assertFalse((com_rev.get('blocking_constraint') or {}).get('protected'))

        # 2) Guardrail downgrade unconditionally replaces unsafe next_action
        work.atomic(work.SUPERVISOR_STATE, {})
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT',
            'target_constraint_id': 'shared_gpu',
            'next_action': 'Use GPU 0 anyway',
            'rationale': 'Override safety boundary',
        })
        td_dg = self.root / 'turns/t_mc_dg'
        plan_dg = work.prepare(td_dg, self.input, td_dg / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        sv_dg = work.load(td_dg / 'supervisor-verdict.json')
        prompt_dg = (td_dg / 'prompt.md').read_text(encoding='utf-8')
        self.assertEqual(plan_dg['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertTrue(sv_dg.get('guardrail_downgraded_protected_constraint'))
        self.assertNotIn('Use GPU 0 anyway', sv_dg['next_action'])
        self.assertEqual(sv_dg.get('suppressed_next_action'), 'Use GPU 0 anyway')
        self.assertNotIn('Use GPU 0 anyway', prompt_dg)
        self.assertIn('WAITING_USER', prompt_dg)

        # 3) Confirmation stage locks confirmation_lock and suppresses exploration revision prompt note
        (self.root / 'research-state.yaml').write_text(
            'research_plan:\n  stage: confirmation\n  constraints:\n'
            '    - id: label_audit\n      kind: confirmation_lock\n      statement: Pending independent human review\n      authority: agent_proposed\n      status: active\n',
            encoding='utf-8',
        )
        rc_conf = strategy.parse_research_constraints(self.root)
        self.assertFalse(rc_conf['active_blockers'][0]['revisable_in_exploration'])
        self.assertTrue(rc_conf['active_blockers'][0]['confirmation_locked'])
        td_cf = self.root / 'turns/t_conf'
        work.prepare(td_cf, self.input, td_cf / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertNotIn('proceed with authorized execution instead of blocking on unrequested manual review',
                         (td_cf / 'prompt.md').read_text(encoding='utf-8'))

        # 4) Cold-start historical turns backfill without double-counting
        if work.COMMITMENT_STATE.exists():
            work.COMMITMENT_STATE.unlink()
        if work.SUPERVISOR_STATE.exists():
            work.SUPERVISOR_STATE.unlink()
        shutil.rmtree(str(self.root / 'turns'))
        (self.root / 'turns').mkdir()
        (self.root / 'research-state.yaml').write_text(
            'research_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: label_audit\n      kind: confirmation_lock\n      statement: Pending independent human review\n      authority: agent_proposed\n      status: active\n',
            encoding='utf-8',
        )
        for i in range(1, 7):
            tdh = self.root / ('turns/t20261208t10000%dz' % i)
            tdh.mkdir()
            (tdh / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
            (tdh / 'work-result.json').write_text(json.dumps({
                'status': 'partial', 'summary': 'Repeated label check',
                'limitations': ['Pending independent human review'],
                'next_task': {'kind': 'analysis', 'objective': 'Audit labels again'},
            }), encoding='utf-8')
        sn_bf = strategy.analyze(self.root)
        self.assertEqual(sn_bf['turns_without_decision_change'], 6)
        self.assertTrue(sn_bf['repeated_blocker_armed'])
        self._run_turn_with_result(
            't20261208t100007z', work_status='partial',
            summary='Repeated label check', limitations=['Pending independent human review'],
            next_obj='Audit labels again',
        )
        com_bf = work.load(work.COMMITMENT_STATE)
        self.assertEqual(com_bf['turns_without_decision_change'], 7)

    def test_v321_supervisor_coherence_sibling_directive_and_stale_version_abort(self):
        # 1) REQUEST_AUTHORIZATION vs simultaneous hard_pivot -> REQUEST_AUTHORIZATION wins cleanly
        os.environ['LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS'] = '1'
        bp = work._blueprint_payload('t0', 'PIVOT_ARCHITECTURE', {
            'selected_candidate': {'family_id': 'branch-a', 'operator_diff': 'Implement mechanism A'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp)
        self._run_turn_with_result('t_pre', work_status='partial', is_fallback=True)
        rows = [{'exp_id': 'b', 'family_id': 'old', 'intervention_tier': 'T0', 'metric': 0.8, 'outcome': 'baseline'}]
        rows.extend({'exp_id': 'v%d' % i, 'family_id': 'old', 'intervention_tier': 'T1', 'metric': 0.79, 'outcome': 'NULL'} for i in range(4))
        (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REQUEST_AUTHORIZATION',
            'next_action': 'Ask user for new allocation',
            'authorization_gap': 'New compute allocation lacks authorization',
        })
        td_auth = self.root / 'turns/t_auth_vs_pivot'
        plan_auth = work.prepare(td_auth, self.input, td_auth / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        wu_auth = work.load(td_auth / 'work-unit.json')
        self.assertEqual(plan_auth['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertEqual(wu_auth['objective_source'], 'runtime-supervisor:REQUEST_AUTHORIZATION')
        self.assertFalse(plan_auth['ideation_checkpoint_triggered'])
        self.assertNotIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', (td_auth / 'prompt.md').read_text(encoding='utf-8'))

        # 2) CONTINUE_WAIT coherent dispatch
        work.atomic(work.SUPERVISOR_STATE, {})
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'CONTINUE_WAIT',
            'next_action': 'Wait for background job without launching conflicting work',
        })
        td_cw = self.root / 'turns/t_cw'
        plan_cw = work.prepare(td_cw, self.input, td_cw / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        wu_cw = work.load(td_cw / 'work-unit.json')
        self.assertEqual(wu_cw['objective_source'], 'runtime-supervisor:CONTINUE_WAIT')
        self.assertIn('Wait for background job', wu_cw['objective'])

        # 3) Sibling job in branch-b MUST NOT clear active_directive for branch-a; AND stale version aborts all writes
        work.atomic(work.SUPERVISOR_STATE, {})
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REASSIGN_ACTION',
            'next_action': 'Compute disambiguating matched check on branch-a',
            'expected_deliverable': 'Matched branch-a result',
        })
        work.atomic(work.ACTIVE_BLUEPRINT, bp)
        td_dir_b = self.root / 'turns/t_dir_b'
        work.prepare(td_dir_b, self.input, td_dir_b / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'running-in-branch-b', 'status': 'running', 'family_id': 'branch-b'},
        ]), encoding='utf-8')
        (td_dir_b / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_dir_b / 'work-result.json').write_text(json.dumps({
            'status': 'partial', 'summary': 'Still pending', 'artifact_refs': [], 'metrics': [], 'limitations': [],
        }), encoding='utf-8')
        work.settle(td_dir_b, 0, '.autoloop-session-id')
        com_dir_b = work.load(work.COMMITMENT_STATE)
        self.assertEqual((com_dir_b.get('active_directive') or {}).get('compliance_status'), 'pending')
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['bound_run_ids'], [])

        # 4) Stale concurrent state_version movement aborts ALL supervisor writes & dispatch
        (self.root / '.lemvo-jobs.json').write_text('[]', encoding='utf-8')
        if work.SUPERVISOR_LOG.exists():
            work.SUPERVISOR_LOG.unlink()
        if work.SUPERVISOR_STATE.exists():
            work.SUPERVISOR_STATE.unlink()
        if work.COMMITMENT_STATE.exists():
            work.COMMITMENT_STATE.unlink()
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        (self.root / '.lemvo-receipts').mkdir(exist_ok=True)
        (self.root / '.lemvo-receipts/eta.json').write_text(json.dumps({
            'consumed': False, 'trigger': 'runtime-advisory', 'advisory_kind': 'severe_eta_deviation', 'event_key': 'eta-race',
        }), encoding='utf-8')
        work.atomic(work.ACTIVE_BLUEPRINT, bp)
        td_live = self.root / 'turns/t_live_pre'
        work.prepare(td_live, self.input, td_live / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)

        peer = work._lc.load_sibling(work.__file__, 'research-colleague.py', work._MOD_CACHE)
        def _concurrent_cli(packet, transport, system):
            prompt = system
            if 'Event-Driven Research Supervisor' not in prompt:
                return {'decision': 'CONTINUE', 'reason': 'ok'}, {}
            (td_live / 'progress.json').write_text(json.dumps({
                'progress': True, 'changes': [{'path': 'src/enc.py'}],
            }), encoding='utf-8')
            (self.root / 'src').mkdir(exist_ok=True)
            (self.root / 'src/enc.py').write_text('def f(): return 1\n', encoding='utf-8')
            (td_live / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
            (td_live / 'work-result.json').write_text(json.dumps({
                'status': 'completed', 'summary': 'Implemented encoder', 'artifact_refs': ['src/enc.py'], 'metrics': [], 'limitations': [],
            }), encoding='utf-8')
            work.settle(td_live, 0, '.autoloop-session-id')
            return {'advice': json.dumps({'action': 'REASSIGN_ACTION', 'next_action': 'Stale directive', 'expected_deliverable': 'X'})}

        with mock.patch.object(peer, 'invoke', side_effect=_concurrent_cli) as call:
            td_race = self.root / 'turns/t_race'
            plan_race = work.prepare(td_race, self.input, td_race / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertEqual(call.call_count, 1)
        self.assertFalse(plan_race['supervisor_invoked'])
        self.assertFalse(work.SUPERVISOR_LOG.exists())
        self.assertFalse(work.SUPERVISOR_STATE.exists())
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['decision'], 'PIVOT_ARCHITECTURE')
        self.assertTrue((td_race / 'supervisor-stale-verdict.json').is_file())

    def test_v321_telemetry_retry_reset_stage_file_and_valid_jsonl(self):
        # 1) Retry counter reset isolates progress history & ETA advisories per attempt
        receipts = self.root / '.lemvo-receipts'
        job = {'name': 'eval-r', 'run_id': 'eval-r', 'total_units': 100, 'stage': 'eval',
               'started_epoch': 1, 'expected_sec_per_unit': 1}
        hist = {}
        job_events._extract_job_progress(dict(job, completed_units=50), {}, self.root, {}, [], 100, progress_history=hist)
        job_events._extract_job_progress(dict(job, completed_units=60), {}, self.root, {}, [], 110, progress_history=hist)
        att_retry = {'resumed': True, 'attempt_id': 'retry-2', 'started_epoch': 1000}
        p2 = job_events._extract_job_progress(dict(job, completed_units=5), att_retry, self.root, {}, [], 1500, progress_history=hist)
        p3 = job_events._extract_job_progress(dict(job, completed_units=10), att_retry, self.root, {}, [], 2000, progress_history=hist)
        self.assertIsNotNone(p2)
        self.assertAlmostEqual(p3['recent_sec_per_unit'], 100.0, places=2)
        self.assertAlmostEqual(p3['eta_remaining_sec'], 9000.0, places=1)
        row_retry = {'name': 'eval-r', 'run_id': 'eval-r', 'attempt_id': 'retry-2', 'status': 'running', 'producer_alive': True, 'progress': p3}
        self.assertEqual(job_events.publish_telemetry_advisories([job], [row_retry], receipts, self.root), 1)
        self.assertEqual(job_events.publish_telemetry_advisories([job], [row_retry], receipts, self.root), 0)

        # 2) progress_file propagates stage='compiling' as cold start
        pf = self.root / 'p.json'
        pf.write_text(json.dumps({'stage': 'compiling', 'completed_units': 10, 'total_units': 100, 'expected_sec_per_unit': 1}), encoding='utf-8')
        jp = {'name': 'c', 'run_id': 'c', 'total_units': 100, 'started_epoch': 1, 'expected_sec_per_unit': 1, 'progress_file': str(pf)}
        _, un_c, meta_c = job_events.extract_milestones(jp, {}, self.root, all_jobs=[jp])
        self.assertEqual(meta_c.get('stage'), 'compiling')
        gc = job_events._extract_job_progress(jp, {}, self.root, meta_c, un_c, 1001)
        self.assertEqual(gc.get('stage'), 'compiling')
        self.assertNotIn('eta_remaining_sec', gc)

        # 3) _count_jsonl_lines_bounded ignores partial trailing line, blank lines, and malformed lines
        raw = self.root / 'out.jsonl'
        raw.write_bytes(b'{"x":1}\n{"partial":')
        self.assertEqual(job_events._count_jsonl_lines_bounded(raw), 1)
        with raw.open('ab') as fh:
            fh.write(b'2}\n\nmalformed\n')
        self.assertEqual(job_events._count_jsonl_lines_bounded(raw), 2)

    def test_v322_empty_completed_next_task_retry_and_untagged_partial_binding(self):
        (self.root / 'CHARTER.md').write_text('Compare mechanisms.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Measure mechanism A\nprep:\n  next_min_probe: Old alpha sweep\n',
            encoding='utf-8',
        )
        bp = work._blueprint_payload('t0', 'PIVOT_ARCHITECTURE', {
            'selected_candidate': {'family_id': 'branch-a', 'operator_diff': 'Implement mechanism A'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp)

        # 1) Empty completed turn WITH next_task (with or without progress.json) MUST NOT bypass active blueprint
        td1 = self.root / 'turns/t_empty_nxt'
        td1.mkdir(parents=True, exist_ok=True)
        work.prepare(td1, self.input, td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td1 / 'progress.json').write_text(json.dumps({'progress': False, 'changes': []}), encoding='utf-8')
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'}), encoding='utf-8')
        (td1 / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Reviewed only.',
            'artifact_refs': [], 'metrics': [], 'limitations': [],
            'next_task': {'kind': 'experiment', 'objective': 'Run old alpha sweep'},
        }), encoding='utf-8')
        work.settle(td1, 0, '.autoloop-session-id')
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['status'], 'pending_execution')
        td1b = self.root / 'turns/t_next_chk'
        plan1b = work.prepare(td1b, self.input, td1b / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        self.assertEqual(plan1b['blueprint_dispatched_turn_id'], 't0')
        self.assertNotIn('old alpha sweep', work.load(td1b / 'work-unit.json')['objective'].lower())

        # Without progress.json either:
        td1c = self.root / 'turns/t_no_prog'
        td1c.mkdir(parents=True, exist_ok=True)
        work.prepare(td1c, self.input, td1c / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td1c / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td1c / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Done without deliverables', 'artifact_refs': [], 'metrics': [],
        }), encoding='utf-8')
        work.settle(td1c, 0, '.autoloop-session-id')
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['status'], 'pending_execution')

        # 2) Partial turn launching an untagged newly created job binds to named blueprint
        td2 = self.root / 'turns/t_partial_job'
        td2.mkdir(parents=True, exist_ok=True)
        work.prepare(td2, self.input, td2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (self.root / 'src').mkdir(exist_ok=True)
        (self.root / 'src/run_a.py').write_text('print(1)\n', encoding='utf-8')
        (td2 / 'progress.json').write_text(json.dumps({'progress': True, 'changes': [{'path': 'src/run_a.py'}]}), encoding='utf-8')
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'untagged-v1', 'status': 'running', 'pid': os.getpid()},
        ]), encoding='utf-8')
        (td2 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'}), encoding='utf-8')
        (td2 / 'work-result.json').write_text(json.dumps({
            'status': 'partial', 'summary': 'Edited run_a.py and started job', 'artifact_refs': ['src/run_a.py'], 'metrics': [],
        }), encoding='utf-8')
        work.settle(td2, 0, '.autoloop-session-id')
        bp2 = work.load(work.ACTIVE_BLUEPRINT)
        self.assertEqual(bp2['status'], 'running_job')
        self.assertIn('untagged-v1', bp2['bound_run_ids'])

        # 3) Failed v1 job does NOT poison subsequent succeeded retry v2 in bound_run_ids
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'untagged-v1', 'status': 'failed'},
        ]), encoding='utf-8')
        (self.root / '.lemvo-jobs-history.jsonl').write_text(json.dumps({'run_id': 'untagged-v1', 'status': 'failed'}) + '\n', encoding='utf-8')
        td_r2 = self.root / 'turns/t_retry2'
        td_r2.mkdir(parents=True, exist_ok=True)
        work.prepare(td_r2, self.input, td_r2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'untagged-v2', 'status': 'running', 'pid': os.getpid()},
        ]), encoding='utf-8')
        (td_r2 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'waiting_jobs'}), encoding='utf-8')
        (td_r2 / 'work-result.json').write_text(json.dumps({'status': 'waiting', 'summary': 'Relaunched v2', 'artifact_refs': [], 'metrics': []}), encoding='utf-8')
        work.settle(td_r2, 0, '.autoloop-session-id')
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'untagged-v2', 'status': 'succeeded'}]), encoding='utf-8')
        with (self.root / '.lemvo-jobs-history.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'run_id': 'untagged-v2', 'status': 'succeeded'}) + '\n')
        td_r3 = self.root / 'turns/t_retry3'
        td_r3.mkdir(parents=True, exist_ok=True)
        work.prepare(td_r3, self.input, td_r3 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (self.root / 'results.tsv').write_text('ok\n', encoding='utf-8')
        (td_r3 / 'progress.json').write_text(json.dumps({'progress': True, 'changes': [{'path': 'results.tsv'}]}), encoding='utf-8')
        (td_r3 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.settle(td_r3, 0, '.autoloop-session-id')
        bp_done = work.load(work.ACTIVE_BLUEPRINT)
        self.assertEqual(bp_done['status'], 'executed')
        self.assertTrue(bp_done['deliverable_verified'])
        self.assertEqual(bp_done['completion_basis'], 'bound_job_succeeded')

    def test_v322_constraint_revision_compliance_auth_gate_and_safety_authority(self):
        # 1) Underscore GPU exclusion constraint is protected and needs_source cannot auto-revise
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Train safely\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - MULTI_GPU_1_2_3_EXCLUDE_TYQ_0_4\n'
            '    - id: vague_rule\n      statement: Keep batch size fixed until source checked\n      authority: needs_source\n      status: active\n',
            encoding='utf-8',
        )
        rc = strategy.parse_research_constraints(self.root)
        by_stmt = dict((c['statement'], c) for c in rc['constraints'])
        self.assertTrue(by_stmt['MULTI_GPU_1_2_3_EXCLUDE_TYQ_0_4']['protected'])
        self.assertEqual(by_stmt['MULTI_GPU_1_2_3_EXCLUDE_TYQ_0_4']['authority'], 'safety_inherent')
        self.assertFalse(by_stmt['Keep batch size fixed until source checked']['revisable_in_exploration'])

        # 2) REVISE_AGENT_CONSTRAINT followed by compliant partial coding turn clears cleanly (no REQUEST_AUTHORIZATION loop)
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Visual OPD\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: audit_gate\n      kind: confirmation_lock\n      statement: Awaiting manual correspondence verification before training\n      authority: agent_proposed\n      status: active\n'
            'prep:\n  ready_blocker: Awaiting manual correspondence verification before training\n',
            encoding='utf-8',
        )
        for i in range(1, 4):
            self._run_turn_with_result(
                't_rev_%d' % i, work_status='partial',
                summary='Audit %d' % i, limitations=['Awaiting manual correspondence verification before training'],
                changed_files=['audit_%d.py' % i],
            )
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT', 'target_constraint_id': 'audit_gate',
            'next_action': 'Launch smoke training on GPU 3 immediately', 'rationale': 'Self-imposed lock',
        })
        td4 = self.root / 'turns/t_rev_4'
        work.prepare(td4, self.input, td4 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        (self.root / 'src').mkdir(exist_ok=True)
        (self.root / 'src/train_gpu3.py').write_text('print(3)\n', encoding='utf-8')
        (td4 / 'progress.json').write_text(json.dumps({'progress': True, 'changes': [{'path': 'src/train_gpu3.py'}]}), encoding='utf-8')
        (td4 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td4 / 'work-result.json').write_text(json.dumps({
            'status': 'partial', 'summary': 'Wrote train_gpu3.py with caveat',
            'artifact_refs': ['src/train_gpu3.py'], 'metrics': [], 'limitations': [],
            'next_task': {'kind': 'experiment', 'objective': 'Run GPU 3 smoke script'},
        }), encoding='utf-8')
        work.settle(td4, 0, '.autoloop-session-id')
        snap5 = strategy.analyze(self.root)
        self.assertIsNone(snap5['active_blocking_constraint'])
        self.assertFalse(snap5['repeated_blocker_armed'])
        td5 = self.root / 'turns/t_rev_5'
        plan5 = work.prepare(td5, self.input, td5 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        self.assertFalse(plan5['supervisor_invoked'])

        # 3) REQUEST_AUTHORIZATION writes .lemvo-supervisor-gate.json so contract_gate_state stops controller immediately, then clears on user wake
        lc = _load(TPL_DIR / 'lemvo_common.py', 'lemvo_v322_lc')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Shared host\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: gpu_bound\n      kind: safety_boundary\n      statement: Do not touch GPU 0 owned by tyq\n      authority: user_explicit\n      status: active\n',
            encoding='utf-8',
        )
        os.environ['LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS'] = '1'
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REQUEST_AUTHORIZATION', 'target_constraint_id': 'gpu_bound',
            'next_action': 'Ask user for GPU slot', 'authorization_gap': 'No authorized free GPU',
        })
        td_auth = self.root / 'turns/t_auth_gate'
        work.prepare(td_auth, self.input, td_auth / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        os.environ.pop('LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS', None)
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'human')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        try:
            td_usr = self.root / 'turns/t_usr_wake'
            work.prepare(td_usr, self.input, td_usr / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        finally:
            os.environ.pop('LEMVO_MESSAGE_KIND', None)
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'ready')

    def test_v322_fallback_coding_no_false_stall_metric_masking_and_telemetry_boundaries(self):
        # 1) 4 consecutive fallback partial coding turns on an active blueprint -> 0 stall
        (self.root / 'research-state.yaml').write_text('project:\n  objective: Build model\nresearch_plan:\n  stage: exploration\n', encoding='utf-8')
        bp = work._blueprint_payload('t0', 'PIVOT_ARCHITECTURE', {
            'selected_candidate': {'family_id': 'arch_v1', 'operator_diff': 'Implement adapter'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp)
        for i in range(1, 5):
            self._run_turn_with_result('t_fb_%d' % i, work_status='partial', is_fallback=True, changed_files=['step%d.py' % i])
        snap_fb = strategy.analyze(self.root)
        self.assertEqual(snap_fb['turns_without_decision_change'], 0)
        self.assertFalse(snap_fb['repeated_blocker_detected'])

        # 2) Varying dummy audit metric cannot mask same explicit unresolved blocker
        (self.root / 'research-state.yaml').write_text(
            'research_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: audit_lock\n      kind: confirmation_lock\n      statement: Awaiting manual correspondence verification\n      authority: agent_proposed\n      status: active\n',
            encoding='utf-8',
        )
        if work.COMMITMENT_STATE.exists():
            work.COMMITMENT_STATE.unlink()
        if work.ACTIVE_BLUEPRINT.exists():
            work.ACTIVE_BLUEPRINT.unlink()
        for i in range(1, 5):
            self._run_turn_with_result(
                't_mask_%d' % i, work_status='partial',
                summary='Still blocked on manual review',
                limitations=['Awaiting manual correspondence verification'],
                changed_files=['audit.py'],
                metrics=[{'checked': 2, 'pass_idx': i}],
            )
        snap_m = strategy.analyze(self.root)
        self.assertGreaterEqual(snap_m['turns_without_decision_change'], 3)
        self.assertTrue(snap_m['repeated_blocker_armed'])

        # 3) Non-sticky static cold-start stage transitions once real JSONL units arrive; incremental >32MiB scan stays valid
        big = self.root / 'big.jsonl'
        big.write_bytes(b'\xef\xbb\xbf{"id":1}\n{"id":2}\n')
        self.assertEqual(job_events._count_jsonl_lines_bounded(big), 2)
        jp = {'name': 'j1', 'run_id': 'j1', 'stage': 'loading', 'total_units': 10, 'started_epoch': 100, 'raw_result_file': str(big)}
        pg = job_events._extract_job_progress(jp, {}, self.root, {}, [], 200)
        self.assertEqual(pg.get('stage'), 'running')
        self.assertIn('eta_remaining_sec', pg)

    @unittest.skipIf(os.name == 'nt', 'Linux /proc & adopt offset rewind test')
    def test_v322_linux_adopt_newline_rewind_and_empty_dict_watchdog(self):
        no = _load(NATIVE_OWNER_PATH, 'lemvo_v322_no')
        # 1) Empty dict {} in .runtime-events/jobs.json must NOT permanently disable watchdog
        (self.root / '.runtime-events').mkdir(parents=True, exist_ok=True)
        (self.root / '.runtime-events/jobs.json').write_text('{}', encoding='utf-8')
        self.assertEqual(no._attached_jobs_for_cli(self.root, os.getpid()), [])

        # 2) Legacy offset landing mid-line in new CLI stdout rewinds to newline boundary and captures turn.completed
        sub = Path(tempfile.mkdtemp(prefix='lemvo-v322-adopt-'))
        proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'], cwd=str(sub),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            so = sub / 'native-stdout.jsonl'
            line1 = '{"type":"thread.started"}\n'
            line2 = '{"type":"turn.completed","usage":{"output_tokens":11}}\n'
            so.write_text(line1 + line2, encoding='utf-8')
            owner1 = no.Owner(sub, engine='codex')
            # Offset=45 cuts inside line2; must rewind to len(line1) and NOT lose turn.completed!
            no.save(owner1.path, {'offset': len(line1) + 18, 'consumed': {}})
            ident = no.identity(proc.pid)
            no.save(sub / 'EXECUTION_PRODUCER.json', {'pid': proc.pid, 'start': ident['start'], 'stdout': str(so)})
            owner2 = no.Owner(sub, engine='codex')
            self.assertTrue(owner2.adopt())
            owner2.consume_stream()
            self.assertEqual(owner2.last_result.get('subtype'), 'success')
            self.assertEqual((owner2.last_result.get('usage') or {}).get('output_tokens'), 11)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
            shutil.rmtree(str(sub), ignore_errors=True)

    def test_v323_auth_wait_survives_accounting_and_evidence_engineering_guardrails(self):
        # 1) P1-1: REQUEST_AUTHORIZATION gate stays human across routine accounting updates
        lc = _load(TPL_DIR / 'lemvo_common.py', 'lemvo_v323_lc')
        (self.root / 'CHARTER.md').write_text('Optimize Visual OPD carefully.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Shared host test\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: gpu_bound\n      kind: safety_boundary\n      statement: Do not touch GPU 0 owned by tyq\n'
            '      authority: user_explicit\n      status: active\n'
            'budget:\n  unit: usd\n  total_cap: 10.0\n  used: 0.5\n  remaining: 9.5\n  cap_authorized: yes\n'
            'total:\n  total_turns: 1\n  total_wall_time_min: 0.5\n',
            encoding='utf-8',
        )
        work.atomic(work.COMMITMENT_STATE, {
            'schema': 'lemvo-commitment-state', 'schema_version': 1, 'state_version': 1, 'work_turns_total': 1,
            'goal': 'Shared host test',
        })
        os.environ['LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS'] = '1'
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REQUEST_AUTHORIZATION', 'target_constraint_id': 'gpu_bound',
            'next_action': 'Ask user for GPU authorization', 'authorization_gap': 'Need explicit GPU permission',
        })
        td_auth = self.root / 'turns/t_v323_auth'
        plan_auth = work.prepare(td_auth, self.input, td_auth / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        os.environ.pop('LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS', None)
        self.assertEqual(plan_auth['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'human')
        (td_auth / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'needs_user'}), encoding='utf-8')
        work.report(td_auth, 'completed', 'Notified user of authorization gap.')
        work.settle(td_auth, 0, '.autoloop-session-id')
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'human')
        # Routine helper accounting changes total_turns, total_wall_time_min, prep_wall_time_min, budget.used
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Shared host test\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: gpu_bound\n      kind: safety_boundary\n      statement: Do not touch GPU 0 owned by tyq\n'
            '      authority: user_explicit\n      status: active\n'
            'budget:\n  unit: usd\n  total_cap: 10.0\n  used: 1.75\n  remaining: 8.25\n  cap_authorized: yes\n'
            'total:\n  total_turns: 5\n  total_wall_time_min: 14.2\n  total_tokens_in: 9000\n'
            'prep:\n  prep_turns: 2\n  prep_wall_time_min: 4.5\n',
            encoding='utf-8',
        )
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'human')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        try:
            td_u = self.root / 'turns/t_v323_usr'
            work.prepare(td_u, self.input, td_u / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        finally:
            os.environ.pop('LEMVO_MESSAGE_KIND', None)
        self.assertEqual(lc.contract_gate_state(self.root)[0], 'ready')

        # 2) P1-3: completed cannot mask same blocker; unit-test inflation != call-reduction scientific evidence; same-file content edits count as engineering progress
        if work.COMMITMENT_STATE.exists():
            work.COMMITMENT_STATE.unlink()
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Optimize inference efficiency\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: audit_lock\n      kind: confirmation_lock\n      statement: Pending independent human review\n      authority: agent_proposed\n      status: active\n',
            encoding='utf-8',
        )
        for i in range(1, 6):
            self._run_turn_with_result(
                't_comp_mask_%d' % i, work_status='completed',
                summary='Completed audit round %d' % i,
                limitations=['Pending independent human review'],
                changed_files=['audit.py'],
                metrics=[{'checked': 2, 'pass_idx': i}],
            )
        snap_c = strategy.analyze(self.root)
        self.assertEqual(snap_c['turns_without_decision_change'], 5)
        self.assertTrue(snap_c['repeated_blocker_armed'])

        # Clean project: partial same-file edits with changing content reset stall, while separating unit-test churn vs call-reduction evidence
        if work.COMMITMENT_STATE.exists():
            work.COMMITMENT_STATE.unlink()
        (self.root / 'research-state.yaml').write_text('project:\n  objective: Compare OPD vs SFT\nresearch_plan:\n  stage: exploration\n', encoding='utf-8')
        body = ''
        for i in range(1, 5):
            body += '\ndef stage%d(x):\n    return x + %d\n' % (i, i)
            (self.root / 'solver.py').write_text(body, encoding='utf-8')
            td_s = self.root / ('turns/t_samefile_%d' % i)
            td_s.mkdir(parents=True, exist_ok=True)
            work.prepare(td_s, self.input, td_s / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            (td_s / 'progress.json').write_text(json.dumps({'progress': True, 'changes': [{'path': 'solver.py'}]}), encoding='utf-8')
            (td_s / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
            work.report(td_s, 'partial', 'Added solver stage %d' % i, next_objective='Finish solver', next_kind='research',
                        artifacts=['solver.py'])
            (td_s / 'work-result.json').write_text(json.dumps({
                'status': 'partial', 'summary': 'Unit tests %d passed' % (13 + i),
                'artifact_refs': ['solver.py'], 'metrics': [{'unit_tests': 13 + i}],
                'next_task': {'kind': 'research', 'objective': 'Finish solver'},
            }), encoding='utf-8')
            com_s = work.load(work.COMMITMENT_STATE, {})
            work.settle(td_s, 0, '.autoloop-session-id')
            com_after = work.load(work.COMMITMENT_STATE)
            self.assertEqual(com_after['turns_without_decision_change'], 0)
            self.assertTrue(com_after['history_tail'][-1]['engineering_progress'])
            self.assertFalse(com_after['history_tail'][-1]['scientific_evidence_changed'])
            self.assertEqual(com_after['turns_without_scientific_evidence'], i)
        # Call reduction -45% with composite score counts as genuine scientific efficiency evidence
        td_eff = self.root / 'turns/t_eff'
        td_eff.mkdir(parents=True, exist_ok=True)
        work.prepare(td_eff, self.input, td_eff / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td_eff / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_eff / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Matched eval: calls -45% at parity composite 52.7',
            'artifact_refs': [], 'metrics': [{'composite': 52.7, 'call_reduction_pct': -45.0}],
        }), encoding='utf-8')
        work.settle(td_eff, 0, '.autoloop-session-id')
        com_eff = work.load(work.COMMITMENT_STATE)
        self.assertTrue(com_eff['history_tail'][-1]['scientific_evidence_changed'])
        self.assertEqual(com_eff['turns_without_scientific_evidence'], 0)

        # 3) P1-4: Conflicting blueprint_turn_id excluded even in same family; silent sibling excluded; paper_matrix requires deliverable
        bp = work._blueprint_payload('t_bp0', 'PIVOT_ARCHITECTURE', {
            'selected_candidate': {'family_id': 'branch-a', 'operator_diff': 'Implement mechanism A'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp)
        td_ex = self.root / 'turns/t_bp_run'
        td_ex.mkdir(parents=True, exist_ok=True)
        work.prepare(td_ex, self.input, td_ex / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'foreign-X', 'blueprint_turn_id': 'other-bp', 'family_id': 'branch-a', 'status': 'succeeded'},
            {'run_id': 'silent-sibling-1', 'status': 'running'},
        ]), encoding='utf-8')
        (self.root / '.lemvo-jobs-history.jsonl').write_text(
            json.dumps({'run_id': 'foreign-X', 'blueprint_turn_id': 'other-bp', 'status': 'succeeded'}) + '\n',
            encoding='utf-8',
        )
        (td_ex / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'}), encoding='utf-8')
        (td_ex / 'work-result.json').write_text(json.dumps({
            'status': 'partial', 'summary': 'Only the initial CPU phase completed.', 'artifact_refs': [], 'metrics': [],
        }), encoding='utf-8')
        work.settle(td_ex, 0, '.autoloop-session-id')
        bp_chk = work.load(work.ACTIVE_BLUEPRINT)
        self.assertEqual(bp_chk['status'], 'pending_execution')
        self.assertEqual(bp_chk['bound_run_ids'], [])

        # paper_matrix with empty completed & no matrix stays pending_execution; real EVIDENCE_MATRIX.md completes it
        bp_pm = work._blueprint_payload('t_pm0', 'ENTER_PAPER_MATRIX', {
            'paper_matrix': {'winning_comparator_runs': ['runA'], 'missing_critical_comparison': 'Pair vs parent'},
        }, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp_pm)
        td_pm1 = self.root / 'turns/t_pm1'
        td_pm1.mkdir(parents=True, exist_ok=True)
        work.prepare(td_pm1, self.input, td_pm1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td_pm1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_pm1 / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Considered it.', 'artifact_refs': [], 'metrics': [],
        }), encoding='utf-8')
        work.settle(td_pm1, 0, '.autoloop-session-id')
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['status'], 'pending_execution')
        self.assertEqual(work.load(work.ACTIVE_BLUEPRINT)['completion_basis'], 'paper_matrix_deliverable_missing')

        # 4) P1-5 & P2-1: unknown target rejected, needs_source downgraded, whitening method negative stays design_default, commit lock stops interleaving race
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Clean constraints\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: meth_def\n      statement: Do not use whitening in the first candidate\n      authority: agent_proposed\n'
            '    - id: unk_src\n      statement: Keep batch size fixed until source checked\n      authority: needs_source\n      kind: design_default\n',
            encoding='utf-8',
        )
        rc_w = strategy.parse_research_constraints(self.root)
        by_cid = dict((c['id'], c) for c in rc_w['constraints'])
        self.assertEqual(by_cid['meth_def']['kind'], 'design_default')
        self.assertEqual(by_cid['meth_def']['authority'], 'agent_proposed')
        self.assertFalse(by_cid['unk_src']['revisable_in_exploration'])

        work.atomic(work.SUPERVISOR_STATE, {})
        work.atomic(work.COMMITMENT_STATE, {
            'schema': 'lemvo-commitment-state', 'schema_version': 1, 'state_version': 3,
            'goal': 'Clean constraints', 'turns_without_decision_change': 3, 'work_turns_total': 3,
            'missing_answer': 'Keep batch size fixed until source checked',
            'last_blocker_fp': by_cid['unk_src']['fingerprint'],
            'blocking_constraint': by_cid['unk_src'],
        })
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT', 'target_constraint_id': 'does_not_exist',
            'next_action': 'Proceed anyway',
        })
        td_unk = self.root / 'turns/t_unk_tgt'
        plan_unk = work.prepare(td_unk, self.input, td_unk / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        self.assertIsNone(plan_unk['supervisor_action'])
        self.assertEqual(work.load(td_unk / 'supervisor-verdict.json')['action'], 'REJECTED_INVALID_TARGET')

        work.atomic(work.SUPERVISOR_STATE, {})
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REVISE_AGENT_CONSTRAINT', 'target_constraint_id': 'unk_src',
            'next_action': 'Increase batch size immediately',
        })
        td_ns = self.root / 'turns/t_needs_src'
        plan_ns = work.prepare(td_ns, self.input, td_ns / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        self.assertEqual(plan_ns['supervisor_action'], 'REQUEST_AUTHORIZATION')
        self.assertTrue(work.load(td_ns / 'supervisor-verdict.json').get('guardrail_downgraded_unverified_source'))

        # P2-1 interleaving commit lock race check
        if work.SUPERVISOR_GATE.exists():
            work.SUPERVISOR_GATE.unlink()
        work.atomic(work.SUPERVISOR_STATE, {})
        td_par = self.root / 'turns/t_par_settle'
        td_par.mkdir(parents=True, exist_ok=True)
        work.prepare(td_par, self.input, td_par / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        (td_par / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_par / 'work-result.json').write_text(json.dumps({
            'status': 'completed', 'summary': 'Measured 0.82', 'metrics': [{'accuracy': 0.82}],
        }), encoding='utf-8')
        orig_snap = work._completed_experiments_snapshot
        raced = {'done': False}
        def interleave(*a, **kw):
            caller_fns = [f.function for f in inspect.stack()]
            if not raced['done'] and '_run_supervisor_if_needed' in caller_fns:
                raced['done'] = True
                work.settle(td_par, 0, '.autoloop-session-id')
            return orig_snap(*a, **kw)
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REASSIGN_ACTION', 'target_constraint_id': 'unk_src', 'next_action': 'Old reassignment',
        })
        td_race = self.root / 'turns/t_race'
        with mock.patch.object(work, '_completed_experiments_snapshot', side_effect=interleave):
            plan_race = work.prepare(td_race, self.input, td_race / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        self.assertIsNone(plan_race['supervisor_action'])
        self.assertTrue((td_race / 'supervisor-stale-verdict.json').is_file())
        self.assertIn('Measured 0.82', work.load(work.COMMITMENT_STATE)['last_evidence_change'])

    def test_v323_telemetry_disk_cache_fork_clean_branch_and_guarded_interim_stop(self):
        # 1) P2-2: JSONL cross-process disk cache + composite attempt key
        big = self.root / 'big_stream.jsonl'
        rec = b'{"v":"' + (b'a' * 4096) + b'"}\n'
        with big.open('wb') as fh:
            for _ in range(300):
                fh.write(rec)
        orig_loads = job_events.json.loads
        with mock.patch.object(job_events.json, 'loads', wraps=orig_loads) as ld1:
            self.assertEqual(job_events._count_jsonl_lines_bounded(big), 300)
            self.assertEqual(ld1.call_count, 300)
        job_events._JSONL_PROGRESS_CACHE.clear()
        with mock.patch.object(job_events.json, 'loads', wraps=orig_loads) as ld2:
            self.assertEqual(job_events._count_jsonl_lines_bounded(big), 300)
            self.assertEqual(ld2.call_count, 0)
        with big.open('ab') as fh:
            fh.write(b'{"v":"new"}\n')
        job_events._JSONL_PROGRESS_CACHE.clear()
        with mock.patch.object(job_events.json, 'loads', wraps=orig_loads) as ld3:
            self.assertEqual(job_events._count_jsonl_lines_bounded(big), 301)
            self.assertEqual(ld3.call_count, 1)

        hist = {}
        jb = {'run_id': 'same', 'attempt_id': 'attA', 'started_epoch': 1, 'total_units': 100, 'expected_sec_per_unit': 1}
        old_a = {'attempt_id': 'attA', 'pid_start': 'old', 'resumed': False}
        new_a = {'attempt_id': 'attA', 'pid_start': 'new', 'resumed': True, 'started_epoch': 1000}
        job_events._extract_job_progress(dict(jb, completed_units=5), old_a, self.root, {}, [], 10, progress_history=hist)
        job_events._extract_job_progress(dict(jb, completed_units=10), old_a, self.root, {}, [], 15, progress_history=hist)
        pg_new = job_events._extract_job_progress(dict(jb, completed_units=11), new_a, self.root, {}, [], 2000, progress_history=hist)
        self.assertIsNone(pg_new.get('recent_sec_per_unit'))
        pg_new2 = job_events._extract_job_progress(dict(jb, completed_units=12), new_a, self.root, {}, [], 2010, progress_history=hist)
        self.assertEqual(pg_new2.get('recent_sec_per_unit'), 10.0)

        # 2) Maintainer Decision #1: FORK_CLEAN_BRANCH preserves charter, budget, baselines, and conditioned results while isolating self-holds and keeping parent jobs
        (self.root / 'CHARTER.md').write_text('Compare methods against baseline on balanced benchmark.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Beat baseline fairly\nresearch_plan:\n  stage: exploration\n  constraints:\n'
            '    - id: gpu_keep\n      kind: safety_boundary\n      statement: Do not touch GPU 0 owned by other user\n      authority: user_explicit\n      status: active\n'
            '    - id: self_hold\n      kind: confirmation_lock\n      statement: Pending manual review\n      authority: agent_proposed\n      status: active\n'
            'budget:\n  unit: usd\n  total_cap: 50.0\n  used: 12.5\n  cap_authorized: yes\n  cap_source: user\n',
            encoding='utf-8',
        )
        (self.root / '.autoloop-session-id').write_text('stale-parent-sid\n', encoding='utf-8')
        (self.root / '.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'parent-in-flight', 'status': 'running'}]), encoding='utf-8')
        (self.root / 'logs/experiments.jsonl').write_text(
            '\n'.join([
                json.dumps({'exp_id': 'base_0', 'family_id': 'baseline', 'intervention_tier': 'T0', 'model': '4B', 'split': 'dev', 'metric': 60.0, 'outcome': 'baseline'}),
                json.dumps({'exp_id': 'exp_pos', 'family_id': 'mech_x', 'intervention_tier': 'T2', 'model': '4B', 'split': 'dev', 'metric': 62.5, 'outcome': 'KEEP'}),
                json.dumps({'exp_id': 'exp_neg', 'family_id': 'mech_y', 'intervention_tier': 'T2', 'model': '1.5B', 'split': 'smoke', 'metric': 55.0, 'outcome': 'DISCARD'}),
            ]) + '\n',
            encoding='utf-8',
        )
        branch_dir = Path(tempfile.mkdtemp(prefix='lemvo-clean-branch-'))
        shutil.rmtree(str(branch_dir))
        try:
            prov = work.create_clean_branch_workspace(
                self.root, target_dir=branch_dir, branch_name='fresh-mechanism',
                reason='Prior branch stuck in self-holds', branch_question='Test orthogonal mechanism Z on 4B dev',
                smod=strategy,
            )
            self.assertTrue((branch_dir / 'CHARTER.md').is_file())
            self.assertTrue((branch_dir / 'BRANCH_HANDOFF.md').is_file())
            self.assertFalse((branch_dir / '.autoloop-session-id').exists())
            self.assertFalse((branch_dir / '.lemvo-jobs.json').exists())
            handoff_txt = (branch_dir / 'BRANCH_HANDOFF.md').read_text(encoding='utf-8')
            self.assertIn('exp_neg', handoff_txt)
            self.assertIn('not permanent method bans', handoff_txt)
            self.assertIn('used=12.5', handoff_txt)
            rc_child = strategy.parse_research_constraints(branch_dir)
            child_ids = [c['id'] for c in rc_child['constraints']]
            self.assertIn('gpu_keep', child_ids)
            self.assertNotIn('self_hold', child_ids)
            # Parent workspace stays untouched
            self.assertTrue((self.root / '.lemvo-jobs.json').is_file())
            self.assertEqual(prov['verified_constraints_count'], 1)
        finally:
            shutil.rmtree(str(branch_dir), ignore_errors=True)

        # 3) Maintainer Decision #2: Default one-shot interim reminder only; 3-gate strictly guarded stop on Linux
        j_unauth = {
            'run_id': 'j_rem', 'status': 'running', 'pid': os.getpid(),
            'progress': {}, 'stop_policy': {'authorized': False, 'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0, 'margin': 2.0, 'min_units': 100},
        }
        row_rem = {'run_id': 'j_rem', 'status': 'running', 'producer_alive': True, 'progress': {'completed_units': 592, 'pope_acc': 83.0, 'metrics': {'pope_acc': 83.0}}}
        ev_unauth = job_events.evaluate_authorized_interim_stop(j_unauth, row_rem, attempt={'alive': True, 'bound': True, 'pid': os.getpid(), 'pid_start': 'x'}, root=self.root, execute=False)
        self.assertTrue(ev_unauth['triggered'])
        self.assertFalse(ev_unauth['permitted'])
        self.assertFalse(ev_unauth['stopped'])
        # Split mismatch blocks auto-stop even when authorized=True
        j_split = {
            'run_id': 'j_sp', 'status': 'running',
            'stop_policy': {'authorized': True, 'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0, 'margin': 2.0, 'min_units': 100, 'split': 'dev_matched'},
        }
        row_sp = {'run_id': 'j_sp', 'status': 'running', 'producer_alive': True, 'progress': {'completed_units': 592, 'split': 'other_split', 'metrics': {'pope_acc': 83.0}}}
        ev_sp = job_events.evaluate_authorized_interim_stop(j_split, row_sp, attempt={'alive': True, 'bound': True, 'pid': os.getpid(), 'pid_start': 'x'}, root=self.root, execute=False)
        self.assertFalse(ev_sp['permitted'])

        if os.name != 'nt':
            no = _load(NATIVE_OWNER_PATH, 'lemvo_v323_no')
            rt = _load(TPL_DIR / 'runtime-support.py', 'lemvo_v323_rt')
            # Live retry attempt protected despite status='failed', AND Owner.jobs() preserves byID native map
            child_p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                c_ident = no.identity(child_p.pid)
                (self.root / '.runtime-events').mkdir(parents=True, exist_ok=True)
                no.save(self.root / '.runtime-events/jobs.json', {
                    'byID': {'job_id': 'native-1', 'run_id': 'native-1', 'pid': child_p.pid, 'start': c_ident['start']},
                })
                (self.root / '.lemvo-jobs.json').write_text(json.dumps([
                    {'run_id': 'retry_job', 'attempt_id': 'A', 'pid': 0, 'status': 'failed', 'resume_attempt_id': 'B', 'resume_pid': child_p.pid, 'resume_pid_start': c_ident['start']},
                ]), encoding='utf-8')
                self.assertIn('native-1', rt.attached_jobs(os.getpid()))
                self.assertIn('retry_job', rt.attached_jobs(os.getpid()))
                self.assertIn('retry_job', no._attached_jobs_for_cli(self.root, os.getpid()))
                own_m = no.Owner(self.root, engine='codex')
                merged_ids = [r.get('job_id') for r in own_m.jobs()]
                self.assertIn('native-1', merged_ids)
                self.assertTrue(any('retry_job' in str(x) for x in merged_ids))

                # Legacy 'cli' dict with mid-line offset rewinds in adopt()
                sub_l = Path(tempfile.mkdtemp(prefix='lemvo-v323-legcli-'))
                p_cli = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], cwd=str(sub_l), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    so_l = sub_l / 'native-stdout.jsonl'
                    l1 = '{"type":"thread.started"}\n'
                    l2 = '{"type":"turn.completed","usage":{"output_tokens":19}}\n'
                    so_l.write_text(l1 + l2, encoding='utf-8')
                    id_cli = no.identity(p_cli.pid)
                    cdesc = {'pid': p_cli.pid, 'start': id_cli['start'], 'stdout': str(so_l)}
                    no.save(sub_l / 'EXECUTION_PRODUCER.json', cdesc)
                    o1 = no.Owner(sub_l, engine='codex')
                    no.save(o1.path, {'offset': len(l1) + 12, 'cli': cdesc, 'consumed': {}})
                    o2 = no.Owner(sub_l, engine='codex')
                    self.assertTrue(o2.adopt())
                    self.assertEqual(o2.state['offset'], len(l1))
                    o2.consume_stream()
                    self.assertEqual((o2.last_result.get('usage') or {}).get('output_tokens'), 19)
                finally:
                    if p_cli.poll() is None:
                        p_cli.terminate()
                        p_cli.wait(timeout=3)
                    shutil.rmtree(str(sub_l), ignore_errors=True)
            finally:
                if child_p.poll() is None:
                    child_p.terminate()
                    child_p.wait(timeout=3)

            # Opt-in 3-gate guarded auto-stop terminates ONLY the verified live child when LEMVO_INTERIM_AUTO_STOP=1 and provenance is present
            fut_p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.environ['LEMVO_INTERIM_AUTO_STOP'] = '1'
            try:
                f_ident = no.identity(fut_p.pid)
                j_auth = {
                    'run_id': 'j_fut', 'name': 'j_fut', 'pid': fut_p.pid, 'pid_start': f_ident['start'], 'started_epoch': time.time() - 10,
                    'stop_policy': {
                        'authorized': True, 'authorization_source': 'charter:v323-test',
                        'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0, 'margin': 2.0, 'min_units': 100, 'split': 'dev_pope',
                    },
                }
                row_fut = {
                    'run_id': 'j_fut', 'name': 'j_fut', 'status': 'running', 'producer_alive': True,
                    'pid': fut_p.pid, 'pid_start': f_ident['start'],
                    'progress': {'completed_units': 600, 'split': 'dev_pope', 'metrics': {'pope_acc': 82.5}},
                }
                rec_dir = self.root / '.lemvo-receipts'
                emitted = job_events.publish_telemetry_advisories([j_auth], [row_fut], rec_dir, self.root)
                self.assertEqual(emitted, 1)
                rc_wait = fut_p.wait(timeout=3)
                self.assertNotEqual(rc_wait, 0)
                stop_receipts = list(rec_dir.glob('job-authorized-stop-*.json'))
                self.assertEqual(len(stop_receipts), 1)
                self.assertEqual(json.loads(stop_receipts[0].read_text(encoding='utf-8'))['status'], 'stopped_futile')
            finally:
                os.environ.pop('LEMVO_INTERIM_AUTO_STOP', None)
                if fut_p.poll() is None:
                    fut_p.terminate()
                    fut_p.wait(timeout=3)

    def test_v324_unanswered_commitment_fork_handoff_and_strict_interim_stop(self):
        # 1) 8-turn audit-churn replay: audit-only edits with unit_tests_passed inflation trigger unanswered_commitment_review,
        # supervisor dispatches the A/B comparison, and a NEGATIVE empirical outcome answers & clears scientific stall.
        (self.root / 'CHARTER.md').write_text('Compare mechanism A vs B on held-out dev split.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Compare A vs B on dev split\n'
            'research_plan:\n  stage: exploration\n  branch_question: Does A outperform B on dev split?\n'
            'prep:\n  next_min_probe: Run matched A vs B comparison on dev split\n',
            encoding='utf-8',
        )
        for i in range(1, 5):
            (self.root / 'audit').mkdir(exist_ok=True)
            (self.root / 'audit/probe.py').write_text('# audit pass %d\n' % i, encoding='utf-8')
            self._run_turn_with_result(
                't_aud_%d' % i,
                work_status='completed',
                changed_files=['audit/probe.py'],
                metrics={'unit_tests_passed': 12 + i * 2},
                next_obj='Audit pass %d before running A/B comparison' % i,
            )
        com4 = work.load(work.COMMITMENT_STATE)
        self.assertEqual(com4['turns_without_scientific_evidence'], 4)
        self.assertEqual(com4['audit_or_prep_only_streak'], 4)
        self.assertEqual(com4['open_question_commitment']['status'], 'open')

        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
            'action': 'REASSIGN_ACTION',
            'next_action': 'Execute matched A vs B dev comparison now',
            'expected_deliverable': 'Comparative dev accuracy for A and B',
            'rationale': '4 consecutive audit passes with zero scientific evidence against open A/B commitment.',
        })
        try:
            td5 = self.root / 'turns/t_aud_5'
            plan5 = work.prepare(td5, self.input, td5 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        finally:
            os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
        self.assertTrue(plan5['supervisor_invoked'])
        self.assertEqual(plan5['supervisor_action'], 'REASSIGN_ACTION')
        # Turn 5 runs the comparison and logs a NEGATIVE outcome (DISCARD)
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'cmp_ab_neg', 'family_id': 'branch_a', 'intervention_tier': 'T2',
                'split': 'dev', 'metric': 0.41, 'outcome': 'DISCARD', 'status': 'completed',
            }) + '\n')
        (td5 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td5, 'completed', 'A underperformed B on matched dev (0.41); negative answers commitment.', metrics_file=None)
        work.settle(td5, 0, '.autoloop-session-id')
        com5 = work.load(work.COMMITMENT_STATE)
        self.assertEqual(com5['turns_without_scientific_evidence'], 0)
        self.assertEqual(com5['audit_or_prep_only_streak'], 0)
        self.assertEqual(com5['open_question_commitment']['status'], 'answered')
        self.assertEqual(com5['open_question_commitment']['answer_outcome'], 'negative_or_inconclusive')

        # 2) Legitimate 8-turn multi-file implementation replay: ZERO false supervisor interruptions across all 8 turns
        sub_eng = Path(tempfile.mkdtemp(prefix='lemvo-v324-eng-'))
        orig_cwd = os.getcwd()
        try:
            os.chdir(str(sub_eng))
            (sub_eng / 'turns').mkdir()
            (sub_eng / 'logs').mkdir()
            (sub_eng / 'src').mkdir()
            (sub_eng / 'configs').mkdir()
            (sub_eng / 'scripts').mkdir()
            (sub_eng / 'CHARTER.md').write_text('Implement multi-stage architecture and test on benchmark.\n', encoding='utf-8')
            (sub_eng / 'research-state.yaml').write_text(
                'project:\n  objective: Implement new routing architecture\nresearch_plan:\n  stage: exploration\nprep:\n  next_min_probe: Implement components 1..8 and evaluate\n',
                encoding='utf-8',
            )
            inp_e = sub_eng / 'inp.md'
            inp_e.write_text('Continue engineering step.', encoding='utf-8')
            impl_files = [
                'src/encoder.py', 'src/router.py', 'src/loss.py', 'src/trainer.py',
                'src/dataloader.py', 'src/metrics.py', 'configs/exp_b.yaml', 'scripts/run_ab.py',
            ]
            for idx, relp in enumerate(impl_files, 1):
                td_e = sub_eng / ('turns/t_eng_%d' % idx)
                pl_e = work.prepare(td_e, inp_e, td_e / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
                self.assertFalse(pl_e['supervisor_invoked'], 'False supervisor interruption at engineering turn %d' % idx)
                (sub_eng / relp).write_text('# step %d\n' % idx, encoding='utf-8')
                (td_e / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
                work.report(td_e, 'partial', 'Implemented %s' % relp, next_objective='Implement next module %d' % (idx + 1), artifacts=[relp])
                work.settle(td_e, 0, '.autoloop-session-id')
            com_e = work.load(work.COMMITMENT_STATE)
            self.assertEqual(com_e['turns_without_decision_change'], 0)
            self.assertEqual(com_e['audit_or_prep_only_streak'], 0)
            self.assertEqual(len(com_e['distinct_impl_files_since_sci']), 8)

            # 3) Explicit due_work_turns + CONTINUE_ENGINEERING verdict preserves engineering objective & opens continuation window without SUPREME gate
            work.atomic(work.COMMITMENT_STATE, dict(com_e, open_question_commitment={
                'question': 'Finish trainer integration and eval', 'expected_evidence': 'benchmark acc',
                'due_work_turns': 3, 'opened_turn_id': 't_eng_1', 'status': 'open', 'answer_outcome': None,
            }))
            os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
                'action': 'CONTINUE_ENGINEERING', 'next_check_after_turns': 4,
                'next_action': 'Finish evaluation harness integration',
                'expected_deliverable': 'Comparable benchmark script output',
                'rationale': 'Active multi-file implementation making genuine progress.',
            })
            try:
                td_ce = sub_eng / 'turns/t_eng_ce'
                pl_ce = work.prepare(td_ce, inp_e, td_ce / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            finally:
                os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
            self.assertEqual(pl_ce['supervisor_action'], 'CONTINUE_ENGINEERING')
            self.assertFalse(work.SUPERVISOR_GATE.exists())
            (td_ce / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
            (sub_eng / 'src/eval_ab.py').write_text('# eval hook\n', encoding='utf-8')
            work.report(td_ce, 'partial', 'Added eval hook', artifacts=['src/eval_ab.py'])
            work.settle(td_ce, 0, '.autoloop-session-id')
            td_next = sub_eng / 'turns/t_eng_next'
            pl_next = work.prepare(td_next, inp_e, td_next / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(pl_next['supervisor_invoked'])

            # 4) FORK_CLEAN_BRANCH: completed row with metric=0.93 and no comparator verdict -> unadjudicated_observations ONLY, never conditioned_negatives;
            # and child first prepare() advances handoff_status to active_first_turn_dispatched
            (sub_eng / 'logs/experiments.jsonl').write_text(
                '\n'.join([
                    json.dumps({'exp_id': 'obs_093', 'family_id': 'm1', 'intervention_tier': 'T2', 'split': 'dev', 'metric': 0.93, 'status': 'completed'}),
                    json.dumps({'exp_id': 'real_neg', 'family_id': 'm0', 'intervention_tier': 'T2', 'split': 'dev', 'metric': 0.50, 'outcome': 'DISCARD'}),
                ]) + '\n',
                encoding='utf-8',
            )
            child_dir = Path(tempfile.mkdtemp(prefix='lemvo-v324-child-'))
            shutil.rmtree(str(child_dir))
            try:
                prov4 = work.create_clean_branch_workspace(
                    sub_eng, target_dir=child_dir, branch_name='orth-v324',
                    reason='Start orthogonal question', branch_question='Evaluate orthogonal idea Z',
                    smod=strategy,
                )
                self.assertEqual([r['exp_id'] for r in prov4['unadjudicated_observations']], ['obs_093'])
                self.assertEqual([r['exp_id'] for r in prov4['conditioned_negatives']], ['real_neg'])
                self.assertEqual(prov4['handoff_status'], 'created_awaiting_first_turn')
                parent_hh = work.load(sub_eng / work.BRANCH_HANDOFF)
                self.assertEqual(parent_hh['handoff_status'], 'created_awaiting_first_turn')
                self.assertIn('effect not yet judged without comparator', (child_dir / 'BRANCH_HANDOFF.md').read_text(encoding='utf-8'))

                os.chdir(str(child_dir))
                child_inp = child_dir / 'child_inp.md'
                child_inp.write_text('Begin child branch work.', encoding='utf-8')
                td_ch = child_dir / 'turns/t_child_1'
                pl_ch = work.prepare(td_ch, child_inp, td_ch / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
                self.assertTrue(any(f.get('path') == 'BRANCH_HANDOFF.md' for f in pl_ch['files']))
                prov_after = work.load(child_dir / work.BRANCH_PROVENANCE)
                parent_hh_after = work.load(sub_eng / work.BRANCH_HANDOFF)
                self.assertEqual(prov_after['handoff_status'], 'active_first_turn_dispatched')
                self.assertEqual(prov_after['first_turn_id'], 't_child_1')
                self.assertEqual(parent_hh_after['handoff_status'], 'active_first_turn_dispatched')
                self.assertEqual(parent_hh_after['first_turn_id'], 't_child_1')
            finally:
                os.chdir(orig_cwd)
                shutil.rmtree(str(child_dir), ignore_errors=True)
        finally:
            os.chdir(orig_cwd)
            shutil.rmtree(str(sub_eng), ignore_errors=True)

        # 5) Strict interim stop: missing split/condition blocks auto-stop & emits warning; default off even when matched unless opt-in env=1
        j_miss = {
            'run_id': 'j_miss', 'status': 'running', 'pid': os.getpid(),
            'stop_policy': {
                'authorized': True, 'authorization_source': 'charter:turn1',
                'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0,
                'margin': 2.0, 'min_units': 100, 'split': 'dev', 'condition': 'matched_compute',
            },
        }
        row_miss = {'run_id': 'j_miss', 'status': 'running', 'producer_alive': True, 'progress': {'completed_units': 500, 'metrics': {'pope_acc': 80.0}}}
        ev_miss = job_events.evaluate_authorized_interim_stop(
            j_miss, row_miss, attempt={'alive': True, 'bound': True, 'pid': os.getpid(), 'pid_start': 'x'}, root=self.root, execute=False,
        )
        self.assertTrue(ev_miss['triggered'])
        self.assertFalse(ev_miss['permitted'])
        self.assertIn('missing_comparator_split_or_condition', ev_miss['blocked_reasons'])

        # Missing authorization provenance also stays advisory-only
        j_noprov = {
            'run_id': 'j_np', 'status': 'running', 'pid': os.getpid(),
            'stop_policy': {'authorized': True, 'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0, 'margin': 2.0, 'min_units': 100, 'split': 'dev'},
        }
        row_ok_id = {'run_id': 'j_np', 'status': 'running', 'producer_alive': True, 'progress': {'completed_units': 500, 'split': 'dev', 'metrics': {'pope_acc': 80.0}}}
        ev_noprov = job_events.evaluate_authorized_interim_stop(
            j_noprov, row_ok_id, attempt={'alive': True, 'bound': True, 'pid': os.getpid(), 'pid_start': 'x'}, root=self.root, execute=False,
        )
        self.assertTrue(ev_noprov['triggered'])
        self.assertFalse(ev_noprov['permitted'])
        self.assertIn('unverifiable_stop_authorization', ev_noprov['blocked_reasons'])

        if os.name != 'nt':
            no = _load(NATIVE_OWNER_PATH, 'lemvo_v324_no')
            adv_p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                os.environ.pop('LEMVO_INTERIM_AUTO_STOP', None)
                a_ident = no.identity(adv_p.pid)
                j_def = {
                    'run_id': 'j_def_off', 'name': 'j_def_off', 'pid': adv_p.pid, 'pid_start': a_ident['start'], 'started_epoch': time.time() - 10,
                    'stop_policy': {
                        'authorized': True, 'authorization_source': 'charter:turn1',
                        'metric': 'pope_acc', 'direction': 'higher', 'comparator_value': 86.0,
                        'margin': 2.0, 'min_units': 100, 'split': 'dev', 'condition': 'matched_compute',
                    },
                }
                row_def = {
                    'run_id': 'j_def_off', 'name': 'j_def_off', 'status': 'running', 'producer_alive': True,
                    'pid': adv_p.pid, 'pid_start': a_ident['start'],
                    'progress': {'completed_units': 500, 'split': 'dev', 'condition': 'matched_compute', 'metrics': {'pope_acc': 80.0}},
                }
                rec_d2 = self.root / '.lemvo-receipts-v324'
                em2 = job_events.publish_telemetry_advisories([j_def], [row_def], rec_d2, self.root)
                self.assertEqual(em2, 1)
                self.assertIsNone(adv_p.poll())
                advisories = list(rec_d2.glob('job-advisory-*.json'))
                self.assertEqual(len(advisories), 1)
                self.assertEqual(json.loads(advisories[0].read_text(encoding='utf-8'))['advisory_kind'], 'interim_checkpoint_warning')
                self.assertEqual(len(list(rec_d2.glob('job-authorized-stop-*.json'))), 0)
            finally:
                if adv_p.poll() is None:
                    adv_p.terminate()
                    adv_p.wait(timeout=3)

    def test_v33_step1_attribution_dedup_fork_buckets_and_interim_retry_guards(self):
        question = 'Does mechanism A outperform B on dev dataset M?'
        reassign = {
            'action': 'REASSIGN_ACTION',
            'next_action': 'Run matched A versus B on dev M.',
            'expected_deliverable': 'paired test on M',
        }

        def _run_case(kind):
            case_dir = Path(tempfile.mkdtemp(prefix='lemvo-v33-s1-'))
            prev_cwd = os.getcwd()
            os.chdir(str(case_dir))
            try:
                (case_dir / 'turns').mkdir()
                (case_dir / 'logs').mkdir()
                (case_dir / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (case_dir / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
                (case_dir / '.autoloop-session-id').write_text('sid-s1', encoding='utf-8')
                (case_dir / 'input.md').write_text('Continue.\n', encoding='utf-8')
                (case_dir / 'research-state.yaml').write_text(
                    'project:\n  objective: Derive and evaluate a new theorem.\n', encoding='utf-8',
                )
                os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps(reassign)
                out_rows = []
                max_i = 8 if kind == 'unfulfilled' else 5
                for i in range(1, max_i + 1):
                    td = case_dir / 'turns' / ('t%02d' % i)
                    work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
                    v = work.load(td / 'supervisor-verdict.json', {}) or {}
                    metrics = [{'tests_passed': 10 + i * 2}]
                    art = Path('audit/check.py')
                    art.parent.mkdir(exist_ok=True)
                    art.write_text('def v%d(): return %d\n' % (i, i), encoding='utf-8')
                    summary = 'Prepared validation helper for M'
                    if i == 5:
                        if kind == 'queued':
                            work.atomic('.lemvo-jobs.json', [{'run_id': 'train-A', 'family_id': 'branch_a', 'status': 'queued'}])
                            summary = 'Queued A training. No predictions or evaluation exist.'
                        elif kind == 'metric':
                            metrics = [{'cache_lookup_latency_ms': 12}]
                            summary = 'Measured cache lookup latency in a different data pipeline. No A/B predictions on M.'
                        elif kind in ('negative', 'unrelated-negative', 'unrelated-positive'):
                            rel = (kind == 'negative')
                            pos = (kind == 'unrelated-positive')
                            row = {
                                'exp_id': 'ab_on_M' if rel else 'index_compression_on_Z',
                                'family_id': 'branch_a' if rel else 'text-index',
                                'split': 'dev' if rel else 'benchmark_z',
                                'metric': 0.40,
                                'outcome': 'KEEP' if pos else 'DISCARD',
                                'status': 'completed',
                            }
                            with Path('logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
                                fh.write(json.dumps(row) + '\n')
                            summary = 'A underperformed B on dev M.' if rel else (
                                'Independent index-compression benchmark on Z: %s. No predictions on M.' % ('positive' if pos else 'negative')
                            )
                    work.atomic(td / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
                    work.atomic(td / 'work-result.json', {
                        'status': 'completed',
                        'summary': summary,
                        'metrics': metrics,
                        'artifact_refs': ['audit/check.py'],
                        'next_task': {'kind': 'experiment', 'objective': question, 'expected_evidence': 'Matched A/B scores on M'},
                    })
                    work.settle(td, 0, '.autoloop-session-id')
                    c = work.load(work.COMMITMENT_STATE, {})
                    out_rows.append((i, v.get('action'), v.get('reused_cached'), c['turns_without_scientific_evidence'], c['open_question_commitment']))
                return out_rows
            finally:
                os.chdir(prev_cwd)
                shutil.rmtree(str(case_dir), ignore_errors=True)

        # Queued job, unrelated metric, and unrelated benchmark Z runs must NOT close open question on M
        for non_ans in ('queued', 'metric', 'unrelated-negative', 'unrelated-positive'):
            r5 = _run_case(non_ans)[-1]
            self.assertEqual(r5[4]['status'], 'open', non_ans)
            self.assertIsNone(r5[4]['answer_outcome'], non_ans)
        # Matched negative A/B result on dev M answers the open question and resets science lag
        neg5 = _run_case('negative')[-1]
        self.assertEqual(neg5[3], 0)
        self.assertEqual(neg5[4]['status'], 'answered')
        self.assertEqual(neg5[4]['answer_outcome'], 'negative_or_inconclusive')
        # Unfulfilled directive across turns 5..8 reuses cached decision instead of generating 4 duplicate decisions
        unf = [r for r in _run_case('unfulfilled') if r[0] >= 5]
        self.assertEqual([r[2] for r in unf], [False, True, True, True])

        # Fork-branch outcome classification separates negated phrases, mixed trade-offs, runtime faults, and unadjudicated measurements
        fork_src = self.root / 'fork_src'
        (fork_src / 'logs').mkdir(parents=True, exist_ok=True)
        (fork_src / 'CHARTER.md').write_text('# Fork Check\nGoal: classify outcomes\n', encoding='utf-8')
        f_rows = [
            {'exp_id': 'e_noimp', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': 0.5, 'outcome': 'no improvement'},
            {'exp_id': 'e_mix', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': 0.6, 'outcome': 'EXPLORATORY_NUMERICAL_PASS_QUALITY_FAIL'},
            {'exp_id': 'e_keep', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': 0.7, 'outcome': 'KEEP'},
            {'exp_id': 'e_gain', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': 0.7, 'baseline_metric': 0.5, 'outcome': 'KEEP'},
            {'exp_id': 'e_oom', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': None, 'outcome': 'OOM'},
            {'exp_id': 'e_comp', 'family_id': 'f1', 'intervention_tier': 'T2', 'metric': 0.93, 'status': 'completed'},
        ]
        (fork_src / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in f_rows) + '\n', encoding='utf-8')
        prov = work.create_clean_branch_workspace(fork_src, branch_name='clean')
        self.assertEqual([x['exp_id'] for x in prov['conditioned_positives']], ['e_gain'])
        self.assertEqual([x['exp_id'] for x in prov['conditioned_negatives']], ['e_noimp'])
        self.assertEqual([x['exp_id'] for x in prov['mixed_or_tradeoff_observations']], ['e_mix'])
        self.assertEqual([x['exp_id'] for x in prov['implementation_or_runtime_failures']], ['e_oom'])
        self.assertEqual([x['exp_id'] for x in prov['unadjudicated_observations']], ['e_keep', 'e_comp'])
        self.assertEqual(prov['dispatch_owner'], 'child')

        # Interim stop rejects placeholder authorization_source='unknown' and stale unattributed retry progress
        pol_unk = {
            'authorized': True, 'authorization_source': 'unknown',
            'metric': 'acc', 'direction': 'higher', 'min_units': 50, 'comparator_value': 0.9,
            'margin': 0.02, 'split': 'dev', 'condition': 'equal-compute',
        }
        ev_unk = job_events.evaluate_authorized_interim_stop(
            {'run_id': 't1', 'stop_policy': pol_unk},
            {'progress': {'completed_units': 100, 'split': 'dev', 'condition': 'equal-compute', 'metrics': {'acc': 0.8}}},
            attempt={'pid': 0, 'pid_start': '1', 'alive': False, 'bound': True},
            execute=False,
        )
        self.assertIn('unverifiable_stop_authorization', ev_unk['blocked_reasons'])
        self.assertFalse(ev_unk['permitted'])

        pol_ok = dict(pol_unk, authorization_source='launch-req-1')
        ev_retry = job_events.evaluate_authorized_interim_stop(
            {'run_id': 't1', 'attempt_id': 'A', 'resume_attempt_id': 'B', 'stop_policy': pol_ok},
            {'progress': {'completed_units': 100, 'split': 'dev', 'condition': 'equal-compute', 'metrics': {'acc': 0.8}}},
            attempt={'pid': 0, 'pid_start': '2', 'attempt_id': 'B', 'resumed': True, 'alive': False, 'bound': True},
            execute=False,
        )
        self.assertIn('unattributed_or_stale_attempt_progress', ev_retry['blocked_reasons'])
        self.assertFalse(ev_retry['permitted'])

    def test_v33_step2_open_gate_default_advisory_efficiency_single_decision_and_replay(self):
        # 1) Open-research idea-gate allows 1-line --detach-pref-lm internal hypothesis without citations,
        #    while still blocking forged InsightPro refs / missing cited files / fake paper_matrix runs.
        dec_det = {
            'decision': 'PIVOT_ARCHITECTURE',
            'summary': 'Isolate preference-head gradient leakage via --detach-pref-lm control on matched split.',
            'selected_candidate': {
                'family_id': 'detach_pref_lm',
                'intervention_tier': 'T1',
                'operator_diff': 'Add --detach-pref-lm gradient detach flag on language-head logit branch.',
            },
        }
        p_det = self.root / 'det.json'
        p_det.write_text(json.dumps(dec_det), encoding='utf-8')
        res_open = idea_gate.verify_idea_decision(p_det, root=self.root, mode='hard_pivot', t1_locked=True)
        self.assertTrue(res_open['ok'], res_open['errors'])
        self.assertTrue(len(res_open['warnings']) >= 1)

        forged_ref = {
            'decision': 'PIVOT_ARCHITECTURE',
            'summary': 'Hypothesis claiming external support from nonexistent entry.',
            'evidence_refs': {'insightpro_entry_ids': ['forged-entry-404']},
        }
        p_forg = self.root / 'forged.json'
        p_forg.write_text(json.dumps(forged_ref), encoding='utf-8')
        self.assertFalse(idea_gate.verify_idea_decision(p_forg, root=self.root)['ok'])

        missing_lit = {
            'decision': 'PIVOT_ARCHITECTURE',
            'summary': 'Hypothesis citing a missing local markdown file.',
            'evidence_refs': {'literature_files': ['literature/does_not_exist.md']},
        }
        p_mlit = self.root / 'missing_lit.json'
        p_mlit.write_text(json.dumps(missing_lit), encoding='utf-8')
        self.assertFalse(idea_gate.verify_idea_decision(p_mlit, root=self.root)['ok'])

        # 2) Default unattended policy (advisory): NO 3-call tournament, NO PAPER_MATRIX_CHECKPOINT hijack on first win,
        #    and NO diagnostic/small-model/toy hijack when distinct explanations are being eliminated;
        #    meanwhile efficiency gain resets incremental_streak while leaderboard stays factual.
        (self.root / 'CHARTER.md').write_text(
            '# Counterfactual Research Charter\nModels: Qwen2.5-0.8B, Qwen2.5-7B\nHardware: 1x A100 80GB\nPrimary: acc (maximize)\n',
            encoding='utf-8',
        )
        (self.root / 'research-state.yaml').write_text(
            'project:\n  objective: Does --detach-pref-lm eliminate preference-head gradient bleed?\n'
            'prep:\n  next_min_probe: Run matched --detach-pref-lm ablation against baseline D2\n',
            encoding='utf-8',
        )
        exp_rows = [
            {'exp_id': 'base_d2', 'family_id': 'd2', 'intervention_tier': 'T0', 'split': 'dev', 'metric': 0.72, 'outcome': 'baseline'},
            {'exp_id': 'win_d2', 'family_id': 'd2', 'intervention_tier': 'T2', 'split': 'dev', 'metric': 0.85, 'charter_target_met': True, 'outcome': 'CHARTER_TARGET_MET'},
            {'exp_id': 'eff_d2', 'family_id': 'd2', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.85, 'outcome': 'KEEP latency -40%'},
            {'exp_id': 'null_d2', 'family_id': 'd2_null', 'intervention_tier': 'T2', 'split': 'dev', 'metric': 0.71, 'outcome': 'NULL hypothesis_0 eliminated'},
        ]
        for i in range(1, 7):
            exp_rows.append({
                'exp_id': 'diag_q_%d' % i, 'family_id': 'diag_%d' % i,
                'move': 'diagnose', 'intervention_tier': 'T2', 'model': 'Qwen2.5-0.8B',
                'split': 'smoke_24', 'config': {'n_eval': 24, 'max_steps': 8},
                'metric': 0.70, 'outcome': 'NULL hypothesis_%d eliminated' % i,
            })
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in exp_rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['strategy_version'], '4.1.11')
        self.assertEqual(snap['effective_idea_checkpoint_mode'], 'advisory')
        self.assertEqual(snap['pi_arbiter_mode'], 'off')
        self.assertFalse(snap['ideation_tournament_enabled'])
        self.assertTrue(snap['paper_matrix_detected'])
        self.assertFalse(snap['paper_matrix_armed'])
        self.assertGreater(len(snap['informative_scientific_signals']['efficiency_gains']), 0)
        self.assertGreater(len(snap['informative_scientific_signals']['conditioned_negatives']), 0)

        # Verify efficiency win alone resets incremental_streak cleanly without collapsing leaderboard
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join([
            json.dumps({'exp_id': 'b0', 'family_id': 'fam', 'intervention_tier': 'T0', 'split': 'dev', 'metric': 0.80, 'outcome': 'baseline'}),
            json.dumps({'exp_id': 'v1', 'family_id': 'fam', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'outcome': 'NULL'}),
            json.dumps({'exp_id': 'v2', 'family_id': 'fam', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'outcome': 'NULL'}),
            json.dumps({'exp_id': 'eff3', 'family_id': 'fam', 'intervention_tier': 'T2', 'split': 'dev', 'metric': 0.80, 'outcome': 'KEEP latency -35%'}),
        ]) + '\n', encoding='utf-8')
        snap_eff = strategy.analyze(self.root)
        self.assertEqual(snap_eff['incremental_streak'], 0)
        self.assertAlmostEqual(snap_eff['anchor_best'], 0.80)

        # Restore diagnostic + CHARTER_TARGET_MET scenario and prepare() in default advisory mode
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in exp_rows) + '\n', encoding='utf-8')
        cli_calls = []
        orig_cli = work._invoke_readonly_cli
        work._invoke_readonly_cli = lambda *a, **kw: (cli_calls.append(a), (None, {}))[1]
        try:
            td_adv = self.root / 'turns/t_v33_adv'
            plan_adv = work.prepare(td_adv, self.input, td_adv / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
        finally:
            work._invoke_readonly_cli = orig_cli
        self.assertEqual(cli_calls, [])
        self.assertFalse(plan_adv['ideation_checkpoint_triggered'])
        self.assertFalse(plan_adv['paper_matrix_triggered'])
        self.assertFalse(plan_adv['diagnostic_churn_triggered'])
        self.assertFalse(plan_adv['model_scale_graduation_triggered'])
        self.assertFalse(plan_adv['sandbox_graduation_triggered'])
        self.assertFalse(plan_adv['ideation_tournament_invoked'])
        self.assertFalse(plan_adv['pi_arbiter_invoked'])
        prompt_adv = (td_adv / 'prompt.md').read_text(encoding='utf-8')
        self.assertNotIn('PAPER_MATRIX_CHECKPOINT', prompt_adv)
        self.assertIn('only when your research judgment changes', prompt_adv)
        self.assertIn('optional for single-route projects', prompt_adv)

        # 3) Single-decision arbitration & unified handoff:
        #    When non-supervisor active blueprint precedes new receipts / new next_task,
        #    it folds into previously_suggested_next_task.prior_blueprint without conflicting command block;
        #    when supervisor fires alongside mock PI/gate, supervisor runs ONCE and suppresses PI & ideation.
        bp_old = work._blueprint_payload('t_old_bp', 'PIVOT_ARCHITECTURE', dec_det, smod=strategy)
        work.atomic(work.ACTIVE_BLUEPRINT, bp_old)
        (self.root / '.lemvo-receipts').mkdir(exist_ok=True)
        (self.root / '.lemvo-receipts/r_new.json').write_text(
            json.dumps({'run_id': 'job1', 'status': 'succeeded', 'consumed': False}), encoding='utf-8',
        )
        td_u = self.root / 'turns/t_v33_unified'
        plan_u = work.prepare(td_u, self.input, td_u / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        self.assertEqual(plan_u['blueprint_dispatched_turn_id'], 't_old_bp')
        prompt_u = (td_u / 'prompt.md').read_text(encoding='utf-8')
        self.assertNotIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', prompt_u)
        pkt_u = json.loads(prompt_u.splitlines()[1])
        self.assertNotEqual(pkt_u['previously_suggested_next_task']['suggestion'], bp_old['derived_next_task'])
        self.assertEqual(pkt_u['previously_suggested_next_task']['prior_blueprint']['turn_id'], 't_old_bp')

        # Supervisor + mock PI + opt-in gate simultaneous trigger -> only supervisor decides (single decision)
        case_sd = Path(tempfile.mkdtemp(prefix='lemvo-v33-sd-'))
        prev_sd_cwd = os.getcwd()
        os.chdir(str(case_sd))
        try:
            for d in ('turns', 'logs'):
                (case_sd / d).mkdir()
            (case_sd / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (case_sd / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (case_sd / '.autoloop-session-id').write_text('sid-sd', encoding='utf-8')
            (case_sd / 'input.md').write_text('Continue research.\n', encoding='utf-8')
            (case_sd / '.lemvo-strategy-policy.json').write_text(
                json.dumps({'idea_checkpoint_mode': 'gate', 'macro_review_mode': 'gate', 'pi_arbiter_mode': 'on_demand'}),
                encoding='utf-8',
            )
            os.environ.pop('LEMVO_PI_ARBITER_MODE', None)
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'DORMANT_AND_PIVOT', 'target_prediction_id': 'p1', 'approved_next_action': 'PI override', 'rationale': 'r',
            })
            (case_sd / 'research-state.yaml').write_text(
                'project:\n  objective: Shared host test\nresearch_plan:\n  constraints:\n'
                '    - id: audit_gate\n      kind: confirmation_lock\n      statement: Awaiting manual correspondence verification before training\n      authority: agent_proposed\n      status: active\n'
                'prep:\n  ready_blocker: Awaiting manual correspondence verification before training\n',
                encoding='utf-8',
            )
            for j in range(1, 4):
                td_j = case_sd / 'turns' / ('t_sd_%d' % j)
                work.prepare(td_j, Path('input.md'), td_j / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
                (case_sd / ('audit_%d.py' % j)).write_text('# audit %d\n' % j, encoding='utf-8')
                work.atomic(td_j / 'progress.json', {'progress': True, 'changes': [{'path': 'audit_%d.py' % j}]})
                work.atomic(td_j / 'result.json', {'status': 'succeeded', 'engine_rc': 0})
                work.atomic(td_j / 'work-result.json', {
                    'status': 'partial', 'summary': 'Audit %d' % j,
                    'artifact_refs': ['audit_%d.py' % j], 'metrics': [],
                    'limitations': ['Awaiting manual correspondence verification before training'],
                })
                work.settle(td_j, 0, '.autoloop-session-id')
            os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
                'action': 'REVISE_AGENT_CONSTRAINT', 'target_constraint_id': 'audit_gate',
                'next_action': 'Proceed directly with --detach-pref-lm comparison', 'rationale': 'Clear self-lock',
            })
            td_sd = case_sd / 'turns/t_single_dec'
            plan_sd = work.prepare(td_sd, Path('input.md'), td_sd / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertEqual(plan_sd['supervisor_action'], 'REVISE_AGENT_CONSTRAINT')
            self.assertFalse(plan_sd['pi_arbiter_invoked'])
            self.assertFalse(plan_sd['ideation_checkpoint_triggered'])
            self.assertFalse(plan_sd['macro_review_triggered'])
        finally:
            os.chdir(prev_sd_cwd)
            shutil.rmtree(str(case_sd), ignore_errors=True)
            os.environ['LEMVO_PI_ARBITER_MODE'] = 'off'
            os.environ.pop('LEMVO_SUPERVISOR_MOCK_JSON', None)
            os.environ.pop('LEMVO_PI_MOCK_VERDICT_JSON', None)

        # 4) Masked progressive Counterfactual Research Ideas replay:
        #    Stage A (clear evidence) -> unattended advances to matched comparison/scaling
        #    Stage B (anomalous regression + gradient coupling) -> unattended pivots to --detach-pref-lm
        #    Stage C (circular prep without answering question) -> supervisor reassigns cleanly with 0 human prompts
        case_cf = Path(tempfile.mkdtemp(prefix='lemvo-v33-cf-'))
        prev_cwd = os.getcwd()
        os.chdir(str(case_cf))
        try:
            for d in ('turns', 'logs'):
                (case_cf / d).mkdir()
            (case_cf / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (case_cf / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (case_cf / '.autoloop-session-id').write_text('sid-cf', encoding='utf-8')
            (case_cf / 'input.md').write_text('Continue unattended research.\n', encoding='utf-8')
            (case_cf / 'CHARTER.md').write_text('# Counterfactual Delta-Transport\nPrimary: acc (maximize)\n', encoding='utf-8')
            (case_cf / 'research-state.yaml').write_text(
                'project:\n  objective: Verify whether D2 + --detach-pref-lm eliminates preference-head bleed on held-out split\n'
                'prep:\n  next_min_probe: Run initial internal split comparison for D2\n',
                encoding='utf-8',
            )
            # Stage A: researcher sees strong internal result -> asks next turn to test external generalization without halting
            td_a = case_cf / 'turns/t_cf_a'
            plan_a = work.prepare(td_a, Path('input.md'), td_a / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(plan_a['ideation_checkpoint_triggered'])
            (case_cf / 'logs/experiments.jsonl').write_text(json.dumps({
                'exp_id': 'd2_internal', 'family_id': 'd2', 'intervention_tier': 'T2',
                'split': 'internal', 'metric': 0.88, 'outcome': 'KEEP strong internal signal',
            }) + '\n', encoding='utf-8')
            work.atomic(td_a / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
            work.atomic(td_a / 'work-result.json', {
                'status': 'completed', 'summary': 'Strong internal D2 gain; test held-out generalization next.',
                'artifact_refs': [], 'metrics': [{'acc_internal': 0.88}],
                'next_task': {'kind': 'experiment', 'objective': 'Evaluate D2 on external held-out dev split', 'expected_evidence': 'held-out D2 accuracy'},
            })
            work.settle(td_a, 0, '.autoloop-session-id')
            td_b = case_cf / 'turns/t_cf_b'
            plan_b = work.prepare(td_b, Path('input.md'), td_b / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            pkt_b = json.loads((td_b / 'prompt.md').read_text(encoding='utf-8').splitlines()[1])
            self.assertIn('external held-out', pkt_b['previously_suggested_next_task']['suggestion'].lower())
            # Stage B: held-out shows bleed anomaly -> unattended pivots to --detach-pref-lm isolating gradient
            with (case_cf / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
                fh.write(json.dumps({
                    'exp_id': 'd2_heldout', 'family_id': 'd2', 'intervention_tier': 'T2',
                    'split': 'heldout', 'metric': 0.51, 'outcome': 'EXPLORATORY_HELD_OUT_BLEED',
                }) + '\n')
            work.atomic(td_b / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
            work.atomic(td_b / 'work-result.json', {
                'status': 'completed', 'summary': 'Observed bleed on held-out; isolate with --detach-pref-lm next.',
                'artifact_refs': [], 'metrics': [{'acc_heldout': 0.51}],
                'next_task': {'kind': 'experiment', 'objective': 'Run --detach-pref-lm ablation vs D2 on held-out', 'expected_evidence': 'paired detach vs coupled held-out accuracy'},
            })
            work.settle(td_b, 0, '.autoloop-session-id')
            self.assertEqual(work.load(work.COMMITMENT_STATE)['open_question_commitment']['status'], 'answered')
            # Stage C: circular audit churn without running --detach-pref-lm -> supervisor intervenes cleanly with 0 human prompts
            os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps({
                'action': 'REASSIGN_ACTION',
                'next_action': 'Execute --detach-pref-lm comparison on held-out immediately.',
                'expected_deliverable': 'paired detach vs coupled held-out score',
            })
            last_p = None
            for k in range(1, 6):
                td_k = case_cf / 'turns' / ('t_cf_loop_%d' % k)
                last_p = work.prepare(td_k, Path('input.md'), td_k / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
                pdir = case_cf / 'audit'
                pdir.mkdir(exist_ok=True)
                (pdir / 'note.py').write_text('x = %d\n' % k, encoding='utf-8')
                work.atomic(td_k / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
                work.atomic(td_k / 'work-result.json', {
                    'status': 'completed', 'summary': 'Still auditing scripts; no detach run yet.',
                    'artifact_refs': ['audit/note.py'], 'metrics': [{'tests_passed': 10 + k}],
                    'next_task': {'kind': 'experiment', 'objective': 'Run --detach-pref-lm ablation vs D2 on held-out', 'expected_evidence': 'paired detach vs coupled held-out score'},
                })
                work.settle(td_k, 0, '.autoloop-session-id')
            self.assertEqual(last_p['supervisor_action'], 'REASSIGN_ACTION')
            self.assertEqual(work.load(work.COMMITMENT_STATE)['open_question_commitment']['status'], 'open')
        finally:
            os.chdir(prev_cwd)
            shutil.rmtree(str(case_cf), ignore_errors=True)

    def test_v331_attribution_order_invariance_efficiency_matrix_baselines_and_dispatch(self):
        # 1) P1 Attribution: single arm / wrong split / equal tied score / row-order flips
        question = 'Does mechanism A outperform B on dev dataset M?'

        def _settle_case(rows, summary, limitations=None):
            d = Path(tempfile.mkdtemp(prefix='lemvo-v331-attr-'))
            prev_d = os.getcwd()
            os.chdir(str(d))
            try:
                (d / 'turns').mkdir()
                (d / 'logs').mkdir()
                (d / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (d / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
                (d / '.autoloop-session-id').write_text('sid-attr', encoding='utf-8')
                (d / 'input.md').write_text('Continue.\n', encoding='utf-8')
                (d / 'research-state.yaml').write_text('project:\n  objective: %s\n' % question, encoding='utf-8')
                td = d / 'turns/t01'
                work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                work.atomic(d / 'logs/experiments.jsonl', '')
                (d / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
                work.atomic(td / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
                work.atomic(td / 'work-result.json', {
                    'status': 'completed',
                    'summary': summary,
                    'limitations': list(limitations or []),
                    'artifact_refs': [],
                    'metrics': [],
                    'next_task': {'kind': 'experiment', 'objective': question, 'expected_evidence': 'Matched A/B scores on M'},
                })
                work.settle(td, 0, '.autoloop-session-id')
                return work.load(work.COMMITMENT_STATE, {})['open_question_commitment']
            finally:
                os.chdir(prev_d)
                shutil.rmtree(str(d), ignore_errors=True)

        pair_neg = {'exp_id': 'ab_on_M', 'family_id': 'branch_a', 'split': 'dev', 'metric': 0.40, 'status': 'completed', 'outcome': 'DISCARD', 'comparator': 'B', 'baseline_metric': 0.48}
        unrelated_keep = {'exp_id': 'cache_on_Z', 'family_id': 'branch_a', 'split': 'benchmark_z', 'metric': 0.98, 'status': 'completed', 'outcome': 'KEEP', 'comparator': 'cache_v0', 'baseline_metric': 0.88}

        c_one_arm = _settle_case([{'exp_id': 'candidate_A_on_M', 'family_id': 'branch_a', 'split': 'dev', 'metric': 0.40, 'status': 'completed'}], 'Scored candidate A on M. B runs tomorrow.')
        self.assertEqual(c_one_arm['status'], 'open')

        c_train = _settle_case([{'exp_id': 'ab_on_M', 'family_id': 'branch_a', 'split': 'train', 'metric': 0.80, 'status': 'completed', 'outcome': 'KEEP', 'comparator': 'B', 'baseline_metric': 0.48}], 'A and B were evaluated on the training set.')
        self.assertEqual(c_train['status'], 'open')

        c_tied = _settle_case([{'exp_id': 'ab_on_M', 'family_id': 'branch_a', 'split': 'dev', 'metric': 0.48, 'status': 'completed', 'comparator': 'B', 'baseline_metric': 0.48}], 'A did not outperform B on M. Both scored 0.48.')
        self.assertEqual(c_tied['status'], 'answered')
        self.assertEqual(c_tied['answer_outcome'], 'negative_or_inconclusive')

        c_other_pend = _settle_case([pair_neg], 'Evaluated matched A/B on dev M.', ['No predictions on Z yet.'])
        self.assertEqual(c_other_pend['status'], 'answered')
        self.assertEqual(c_other_pend['answer_outcome'], 'negative_or_inconclusive')

        c_ord1 = _settle_case([pair_neg, unrelated_keep], 'Collected A/B on M and the independent cache benchmark.')
        c_ord2 = _settle_case([unrelated_keep, pair_neg], 'Collected A/B on M and the independent cache benchmark.')
        self.assertEqual(c_ord1['answer_outcome'], 'negative_or_inconclusive')
        self.assertEqual(c_ord2['answer_outcome'], 'negative_or_inconclusive')

        # A narrative about a prior score without any actual baseline row is insufficient.
        # The cross-turn test below exercises a real, separate comparator row.
        c_cross_turn = _settle_case(
            [{'exp_id': 'candidate_A_on_M', 'family_id': 'branch_a', 'split': 'heldout', 'metric': 0.72, 'status': 'completed', 'outcome': 'KEEP'}],
            'Candidate A on M scored 0.72, exceeding earlier B (0.48).',
        )
        self.assertEqual(c_cross_turn['status'], 'open')
        self.assertEqual(c_cross_turn['execution_state'], 'awaiting_comparator')

        # 2) P1 Efficiency: unit-normalized 300ms -> 2s slowdown and planned text must NEVER count as speedup
        base_rows = [
            {'exp_id': 'e0', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T0', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'baseline'},
            {'exp_id': 'e1', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'NULL'},
            {'exp_id': 'e2', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'NULL'},
        ]
        for bad_row in (
            {'exp_id': 'e3', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'completed', 'summary': 'Measured latency 300 ms to 2 s.'},
            {'exp_id': 'e3', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'completed', 'summary': 'Next target: latency -40%; no timing run yet.'},
        ):
            (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in (base_rows + [bad_row])), encoding='utf-8')
            s_bad = strategy.analyze(self.root)
            self.assertEqual(s_bad['informative_scientific_signals']['efficiency_gains'], [])
            self.assertGreater(s_bad['incremental_streak'], 0)
        (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in (base_rows + [
            {'exp_id': 'e3', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'completed', 'metrics': {'baseline_latency': 12, 'latency': 6}},
        ])), encoding='utf-8')
        s_win = strategy.analyze(self.root)
        self.assertEqual(len(s_win['informative_scientific_signals']['efficiency_gains']), 1)
        self.assertEqual(s_win['incremental_streak'], 0)

        (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in (base_rows + [
            {'exp_id': 'e3', 'family_id': 'timing', 'prediction_id': 'paired-ev', 'intervention_tier': 'T1', 'split': 'dev', 'metric': 0.80, 'status': 'complete', 'outcome': 'completed', 'summary': 'Measured latency 12 s to 6 s, as expected.'},
        ])), encoding='utf-8')
        s_exp_win = strategy.analyze(self.root)
        self.assertEqual(len(s_exp_win['informative_scientific_signals']['efficiency_gains']), 1)
        self.assertEqual(s_exp_win['incremental_streak'], 0)

        # 3) P1 Paper matrix strict run validation + Clean-branch reusable baseline filtering
        pm_file = self.root / 'pm_check.json'
        pm_file.write_text(json.dumps({
            'decision': 'ENTER_PAPER_MATRIX',
            'summary': 'Promote candidate_9 to paper matrix.',
            'paper_matrix': {
                'winning_comparator_runs': ['candidate_9'],
                'direct_parent_comparator': 'incumbent baseline',
                'missing_critical_comparison': 'external heldout validation',
            },
            'evidence_refs': {'insightpro_entry_ids': []},
        }), encoding='utf-8')
        (self.root / 'paper').mkdir(exist_ok=True)
        (self.root / 'paper/EVIDENCE_MATRIX.md').write_text('## candidate_9\n' + '| metric | score |\n' * 8, encoding='utf-8')
        (self.root / 'lit.md').write_text('# Notes\nLong enough local literature note describing baseline behavior and comparator controls.\n', encoding='utf-8')
        pm_obj = json.loads(pm_file.read_text(encoding='utf-8'))
        pm_obj['evidence_refs'] = {'literature_files': ['lit.md']}
        pm_file.write_text(json.dumps(pm_obj), encoding='utf-8')

        for bad_log in (
            None,
            [{'exp_id': 'candidate_9', 'status': 'running', 'metric': 0.9}],
            [{'exp_id': 'candidate_9', 'status': 'completed', 'metric': 0.9, 'retracted': True}],
            [{'exp_id': 'candidate_9', 'status': 'completed', 'metric': 0.9}, {'exp_id': 'candidate_9', 'status': 'retracted'}],
            [{'exp_id': 'candidate_9', 'status': 'completed', 'metric': 0.3, 'outcome': 'DISCARD'}],
        ):
            lp = self.root / 'logs/experiments.jsonl'
            if bad_log is None and lp.exists():
                lp.unlink()
            elif bad_log is not None:
                lp.write_text(''.join(json.dumps(r) + '\n' for r in bad_log), encoding='utf-8')
            self.assertFalse(idea_gate.verify_idea_decision(pm_file, root=self.root, mode='paper_matrix')['ok'])

        (self.root / 'logs/experiments.jsonl').write_text(json.dumps({
            'exp_id': 'candidate_9', 'status': 'completed', 'metric': 0.92, 'baseline_metric': 0.85, 'outcome': 'KEEP',
        }) + '\n', encoding='utf-8')
        self.assertTrue(idea_gate.verify_idea_decision(pm_file, root=self.root, mode='paper_matrix')['ok'])

        (self.root / 'logs/experiments.jsonl').write_text(json.dumps({
            'exp_id': 'candidate_9', 'status': 'completed', 'metric': 0.85, 'baseline_metric': 0.85, 'outcome': 'KEEP latency -40%',
        }) + '\n', encoding='utf-8')
        self.assertTrue(idea_gate.verify_idea_decision(pm_file, root=self.root, mode='paper_matrix')['ok'])

        src_fork = Path(tempfile.mkdtemp(prefix='lemvo-v331-fork-'))
        try:
            (src_fork / 'logs').mkdir()
            (src_fork / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in [
                {'exp_id': 'base_oom', 'family_id': 'reference', 'intervention_tier': 'T0', 'status': 'failed', 'outcome': 'OOM'},
                {'exp_id': 'base_ret', 'family_id': 'baseline', 'intervention_tier': 'T0', 'status': 'completed', 'metric': 0.9, 'outcome': 'KEEP', 'retracted': True},
                {'exp_id': 'base_ok', 'family_id': 'baseline', 'intervention_tier': 'T0', 'status': 'completed', 'metric': 0.82, 'outcome': 'baseline'},
            ]), encoding='utf-8')
            prov = work.create_clean_branch_workspace(src_fork, branch_name='clean-b')
            reusable_ids = [r['exp_id'] for r in prov['reusable_baselines']]
            self.assertEqual(reusable_ids, ['base_ok'])
            self.assertEqual([r['exp_id'] for r in prov['implementation_or_runtime_failures']], ['base_oom'])
        finally:
            shutil.rmtree(str(src_fork), ignore_errors=True)

        # 4) P2 Dispatch: yaml fallback overridden after new exp, no contradictory blueprint command, no HOLD on unrelated/replication
        d_disp = Path(tempfile.mkdtemp(prefix='lemvo-v331-disp-'))
        prev_disp = os.getcwd()
        os.chdir(str(d_disp))
        try:
            (d_disp / 'turns').mkdir()
            (d_disp / 'logs').mkdir()
            (d_disp / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (d_disp / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (d_disp / '.autoloop-session-id').write_text('sid-d', encoding='utf-8')
            (d_disp / 'input.md').write_text('Continue.\n', encoding='utf-8')
            (d_disp / 'research-state.yaml').write_text(
                'project:\n  objective: Compare method B on external cohort\n'
                'prep:\n  next_min_probe: Compare method B on the external cohort\n',
                encoding='utf-8',
            )
            (d_disp / 'logs/experiments.jsonl').write_text(json.dumps({
                'exp_id': 'new_res', 'family_id': 'different', 'status': 'completed', 'metric': 0.78, 'split': 'dev',
            }) + '\n', encoding='utf-8')
            work.atomic(work.ACTIVE_BLUEPRINT, {
                'turn_id': 'old-bp', 'status': 'pending_execution', 'family_id': 'alpha_sweep',
                'derived_kind': 'experiment', 'derived_next_task': 'Repeat OLD alpha sweep',
                'decision': 'PIVOT_ARCHITECTURE', 'exp_count_at_creation': 0,
            })
            td_y = d_disp / 'turns/t_yaml'
            work.prepare(td_y, Path('input.md'), td_y / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            p_y = (td_y / 'prompt.md').read_text(encoding='utf-8')
            self.assertNotIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', p_y)
            self.assertIn('external cohort', json.loads(p_y.splitlines()[1])['previously_suggested_next_task']['suggestion'])

            # Receipt with empty prior next_task must NOT append conflicting blueprint handoff command
            (d_disp / 'research-state.yaml').write_text('project:\n  objective: Compare external cohort\n', encoding='utf-8')
            work.atomic(work.LAST_RESULT, {'turn_id': 'prev', 'status': 'waiting'})
            (d_disp / '.lemvo-receipts').mkdir(exist_ok=True)
            (d_disp / '.lemvo-receipts/r1.json').write_text(json.dumps({'run_id': 'j1', 'status': 'succeeded', 'consumed': False}), encoding='utf-8')
            td_r = d_disp / 'turns/t_rcpt'
            work.prepare(td_r, Path('input.md'), td_r / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            self.assertNotIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', (td_r / 'prompt.md').read_text(encoding='utf-8'))

            # Unrelated assignment under advisory + REVIEW_REQUIRED must NOT get SHARED HYPOTHESIS BUDGET HOLD
            (d_disp / '.lemvo-receipts/r1.json').unlink()
            (d_disp / '.lemvo-active-blueprint.json').unlink()
            (d_disp / 'research-state.yaml').write_text(
                'project:\n  objective: Compare external cohort\nprep:\n  next_min_probe: Compare external cohort\n', encoding='utf-8',
            )
            (d_disp / 'logs/experiments.jsonl').write_text(''.join(json.dumps({
                'exp_id': 'p_%d' % i, 'family_id': 'fam_%d' % i, 'prediction_id': 'stale_group_x',
                'intervention_tier': 'T2', 'split': 'dev', 'metric': 46.1, 'outcome': 'NULL 39/39 zero switch',
            }) + '\n' for i in range(4)), encoding='utf-8')
            td_h = d_disp / 'turns/t_hold'
            work.prepare(td_h, Path('input.md'), td_h / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            self.assertNotIn('SHARED HYPOTHESIS BUDGET HOLD', (td_h / 'prompt.md').read_text(encoding='utf-8'))
        finally:
            os.chdir(prev_disp)
            shutil.rmtree(str(d_disp), ignore_errors=True)

    def test_v34_scout_direction_frontier_probe_and_pivot_loop(self):
        import http.server
        import socketserver
        import threading
        import urllib.parse

        insightpro = _load(TPL_DIR / 'insightpro-client.py', 'lemvo_v34_insightpro_mod')
        requests_seen = []

        class _V34MockHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code, payload):
                raw = json.dumps(payload).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                requests_seen.append(('GET', parsed.path, qs))
                if parsed.path == '/api/v1/domains/search':
                    self._send(200, {'ok': True, 'data': [
                        {'id': 'nlp-longctx', 'name': 'Long Context Attention', 'paper_count': 42},
                    ]})
                elif parsed.path in ('/api/v1/search/semantic', '/api/v1/search'):
                    self._send(200, {'ok': True, 'data': [
                        {
                            'id': 'ent-1',
                            'kind': 'mechanism',
                            'unit': 'systems-kv',
                            'statement': 'Sink retention via block-sparse gating',
                            'mechanism': 'Retain initial attention sinks plus entropy-gated blocks',
                            'scope': 'long-context-decoding',
                            'supporting_papers': ['901'],
                        },
                    ]})
                elif parsed.path == '/api/v1/entries/ent-1':
                    self._send(200, {'ok': True, 'data': {
                        'id': 'ent-1',
                        'kind': 'mechanism',
                        'unit': 'systems-kv',
                        'statement': 'Sink retention via block-sparse gating',
                        'supporting_papers': ['901'],
                    }})
                elif parsed.path == '/api/v1/papers/by-arxiv':
                    ax_id = (qs.get('id') or [''])[0]
                    if ax_id == '2612.99999':
                        self._send(404, {'ok': False, 'error': 'not indexed yet'})
                    else:
                        self._send(200, {'ok': True, 'data': {
                            'paper_id': 900,
                            'arxiv': '2501.00001',
                            'title': 'Indexed Anchor Paper',
                            'thesis': 'Heavy hitters concentrate near boundaries',
                            'problem': {
                                'statement': 'Uniform KV eviction drops boundary sinks',
                                'prior_attempts': [
                                    {'approach': 'uniform eviction', 'why_insufficient': 'drops attention sinks'},
                                ],
                            },
                        }})
                else:
                    self._send(404, {'ok': False, 'error': 'unknown route'})

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                clen = int(self.headers.get('Content-Length') or 0)
                if clen > 0:
                    self.rfile.read(clen)
                requests_seen.append(('POST', parsed.path, {}))
                if parsed.path == '/api/v1/papers/batch':
                    self._send(200, {'ok': True, 'data': {'papers': [
                        {
                            'paper_id': 901,
                            'arxiv': '2409.12345',
                            'title': 'Block Sparse KV Systems',
                            'thesis': 'Entropy gating preserves sink tokens',
                            'problem': {
                                'statement': 'Eviction drops initial sinks',
                                'why_hard': 'heavy-tailed sink mass across layers',
                            },
                        },
                    ]}})
                else:
                    self._send(404, {'ok': False, 'error': 'unknown post route'})

        class _V34ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        srv = _V34ThreadingServer(('127.0.0.1', 0), _V34MockHandler)
        port = srv.server_address[1]
        base_url = 'http://127.0.0.1:%d' % port
        srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        srv_thread.start()

        class _FakePaperSearch(object):
            @staticmethod
            def search_papers(q, limit=6, backend='auto'):
                return {
                    'backend': 'arxiv-mock',
                    'results': [
                        {
                            'paper_id': '2501.00001',
                            'title': 'Indexed Anchor Paper',
                            'abstract': 'Heavy hitters in KV cache.',
                            'date': '2025-01-01',
                            'arxiv_url': 'https://arxiv.org/abs/2501.00001',
                        },
                        {
                            'paper_id': '2612.99999',
                            'title': 'Brand New Unindexed Preprint',
                            'abstract': 'Fresh preprint not yet in InsightPro.',
                            'date': '2026-12-01',
                            'arxiv_url': 'https://arxiv.org/abs/2612.99999',
                        },
                    ][:limit],
                    'errors': [],
                }

        d_scout = Path(tempfile.mkdtemp(prefix='lemvo-v34-scout-'))
        d_boot = Path(tempfile.mkdtemp(prefix='lemvo-v34-boot-'))
        d_work = Path(tempfile.mkdtemp(prefix='lemvo-v34-work-'))
        d_fork_dst = Path(tempfile.mkdtemp(prefix='lemvo-v34-fork-'))
        prev_cwd = os.getcwd()
        try:
            with mock.patch.dict(os.environ, {
                'NO_PROXY': '127.0.0.1,localhost',
                'no_proxy': '127.0.0.1,localhost',
                'INSIGHTPRO_API_BASE_URL': base_url,
            }):
                # 1) insightpro-client.py scout + 404 preprint handling + --save + .lemvo-evidence + offline fallback
                save_md = d_scout / 'literature/scout-initial.md'
                import io
                from contextlib import redirect_stdout
                buf = io.StringIO()
                with mock.patch.object(insightpro, '_load_paper_search_module', return_value=_FakePaperSearch()):
                    with redirect_stdout(buf):
                        rc = insightpro.main([
                            'scout', 'long context kv cache',
                            '--root', str(d_scout),
                            '--base-url', base_url,
                            '--save', str(save_md),
                            '--json',
                        ])
                self.assertEqual(rc, 0)
                scout_out = json.loads(buf.getvalue())
                self.assertTrue(scout_out['ok'])
                self.assertIn('2612.99999', scout_out['unindexed_arxiv_ids'])
                self.assertEqual([int(p['paper_id']) for p in scout_out['enriched_paper_cards']], [900])
                self.assertEqual([int(p['paper_id']) for p in scout_out['collision_paper_cards']], [901])
                self.assertTrue(save_md.is_file())
                self.assertTrue((d_scout / '.lemvo-evidence/ledger.jsonl').is_file())
                snaps = list((d_scout / '.lemvo-evidence/snapshots').glob('*.json'))
                self.assertGreaterEqual(len(snaps), 4)

                # Offline degradation: unreachable InsightPro keeps paper_search results cleanly
                d_off = d_scout / 'offline'
                d_off.mkdir()
                with mock.patch.object(insightpro, '_load_paper_search_module', return_value=_FakePaperSearch()):
                    off_client = insightpro.InsightProClient(
                        base_url='http://127.0.0.1:1', root=str(d_off), timeout=1, retries=0, use_cache=False,
                    )
                    off_res = off_client.scout('long context kv cache')
                self.assertTrue(off_res['ok'])
                self.assertEqual(len(off_res['recent_papers']), 2)
                self.assertTrue(any('domains:' in e or 'collide:' in e or 'enrich(' in e for e in off_res['errors']))

                # 2) Bootstrap OPEN-EXPLORATION SCOUTING WORKFLOW (suppressed on confirmation)
                os.chdir(str(d_boot))
                (d_boot / 'turns').mkdir()
                (d_boot / 'logs').mkdir()
                (d_boot / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (d_boot / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
                (d_boot / '.autoloop-session-id').write_text('sid-b', encoding='utf-8')
                (d_boot / 'input.md').write_text('Explore high-value directions for long-context KV eviction.\n', encoding='utf-8')
                with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1'}):
                    td_b1 = d_boot / 'turns/t_b1'
                    plan_b1 = work.prepare(td_b1, Path('input.md'), td_b1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                p_b1 = (td_b1 / 'prompt.md').read_text(encoding='utf-8')
                self.assertIn('OPEN-EXPLORATION SCOUTING WORKFLOW', p_b1)
                self.assertTrue(plan_b1['bootstrap_scout_suggested'])
                self.assertFalse(plan_b1['literature_inspiration_surfaced'])

                (d_boot / 'research-state.yaml').write_text(
                    'project:\n  objective: Replicate fixed T0 baseline\nresearch_plan:\n  stage: confirmation\n',
                    encoding='utf-8',
                )
                with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1'}):
                    td_b2 = d_boot / 'turns/t_b2'
                    plan_b2 = work.prepare(td_b2, Path('input.md'), td_b2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                self.assertNotIn('OPEN-EXPLORATION SCOUTING WORKFLOW', (td_b2 / 'prompt.md').read_text(encoding='utf-8'))
                self.assertFalse(plan_b2['bootstrap_scout_suggested'])

                # 3) Probe-first Direction Frontier: T0 baselines excluded, positive probe keeps pivot off
                os.chdir(str(d_work))
                (d_work / 'turns').mkdir()
                (d_work / 'logs').mkdir()
                (d_work / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (d_work / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
                (d_work / '.autoloop-session-id').write_text('sid-w', encoding='utf-8')
                (d_work / 'CHARTER.md').write_text('# Long Context KV Charter\nImprove long-context recall.\n', encoding='utf-8')
                (d_work / 'research-state.yaml').write_text(
                    'project:\n  objective: Improve long-context KV recall\nresearch_plan:\n  stage: exploration\n',
                    encoding='utf-8',
                )
                (d_work / 'input.md').write_text('Continue probe validation.\n', encoding='utf-8')

                strategy.upsert_direction(
                    d_work, 'D1', title='Sink Entropy Gate', priority=1, status='probing',
                    core_hypothesis='Gate retains high-entropy sink blocks',
                    entry_probe='Run 4k needle probe with sink protection',
                    success_signal='KEEP or +2% recall',
                    exit_criteria='Stop after 3 negative probes',
                    probe_budget=3, linked_families=['f_probe1'],
                    source_refs=['arxiv:2501.00001'], topic='Long Context KV', set_active=True,
                )
                strategy.upsert_direction(
                    d_work, 'D2', title='Layerwise Budget Realloc', priority=2, status='queued',
                    entry_probe='Measure token entropy skew across layers',
                    exit_criteria='No layer variance improvement in 3 probes',
                    probe_budget=3,
                )
                strategy.upsert_direction(
                    d_work, 'D3', title='Cross-Head Low-Rank Merge', priority=3, status='queued',
                    entry_probe='Singular value decay check on KV states',
                    probe_budget=3,
                )
                exp_rows = [
                    {'exp_id': 't0_baseline_%d' % i, 'family_id': 't0_base', 'tier': 'T0', 'status': 'completed', 'split': 'dev', 'metric': 0.65, 'outcome': 'baseline'}
                    for i in range(3)
                ]
                exp_rows.append({
                    'exp_id': 'd1_probe_0', 'direction_id': 'D1', 'family_id': 'f_probe1', 'tier': 'T2',
                    'status': 'completed', 'split': 'dev', 'metric': 0.72, 'outcome': 'KEEP probe_validated',
                })
                (d_work / 'logs/experiments.jsonl').write_text(
                    ''.join(json.dumps(r) + '\n' for r in exp_rows), encoding='utf-8',
                )
                snap3 = strategy.analyze(d_work)
                act3 = snap3['direction_frontier']['active_direction']
                self.assertEqual(act3['id'], 'D1')
                self.assertEqual(act3['completed_runs'], 1)
                self.assertEqual(act3['probe_positive_signals'], 1)
                self.assertFalse(snap3['direction_pivot_suggested'])
                with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1'}):
                    td_w1 = d_work / 'turns/t_w1'
                    plan_w1 = work.prepare(td_w1, Path('input.md'), td_w1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                self.assertFalse(plan_w1['direction_pivot_suggested'])
                self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', (td_w1 / 'prompt.md').read_text(encoding='utf-8'))

                # 4) Probe budget exhaustion -> non-hijacking Pivot Brief + InsightPro prefetch
                strategy.upsert_direction(
                    d_work, 'D_fail', title='Uniform Token Pruning', priority=1, status='probing',
                    public_query='token pruning attention sink',
                    core_hypothesis='Uniform dropout suffices without sink retention',
                    entry_probe='Drop random 50% middle KV',
                    exit_criteria='Pivot if 2 probes drop accuracy',
                    probe_budget=2, linked_families=['fam_fail'], set_active=True,
                )
                for i in range(2):
                    exp_rows.append({
                        'exp_id': 'dfail_probe_%d' % i, 'direction_id': 'D_fail', 'family_id': 'fam_fail',
                        'tier': 'T2', 'status': 'completed', 'split': 'dev',
                        'metric': 0.50 - 0.01 * i, 'outcome': 'DISCARD no gain',
                    })
                (d_work / 'logs/experiments.jsonl').write_text(
                    ''.join(json.dumps(r) + '\n' for r in exp_rows), encoding='utf-8',
                )
                snap4 = strategy.analyze(d_work)
                self.assertTrue(snap4['direction_pivot_suggested'])
                self.assertFalse(snap4['direction_pivot_escalation_armed'])
                with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0'}):
                    td_w2 = d_work / 'turns/t_w2'
                    plan_w2 = work.prepare(td_w2, Path('input.md'), td_w2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                p_w2 = (td_w2 / 'prompt.md').read_text(encoding='utf-8')
                self.assertTrue(plan_w2['direction_pivot_suggested'])
                self.assertIn('DIRECTION FRONTIER & PIVOT CHECK', p_w2)
                self.assertIn('challenge --candidate', p_w2)
                self.assertNotIn('Retain initial attention sinks', p_w2)
                lens = _load(WORK_UNIT_PATH.with_name('lemvo-lens.py'), 'lens_lookup')
                reply = lens.deliver_challenge(d_work, 'retaining attention sinks with entropy-gated blocks', td_w2)
                self.assertIn('attention sinks', reply)
                self.assertFalse((td_w2 / 'supervisor-verdict.json').is_file())
                pref_path = td_w2 / 'pivot-prefetched-literature.json'
                self.assertTrue(pref_path.is_file())
                pref_doc = json.loads(pref_path.read_text(encoding='utf-8'))
                self.assertTrue(pref_doc['entries'])
                self.assertTrue(pref_doc['paper_cards'])

                # 5) 2x over-budget -> Supervisor direction_pivot_review + dedup
                for i in range(2, 5):
                    exp_rows.append({
                        'exp_id': 'dfail_probe_%d' % i, 'direction_id': 'D_fail', 'family_id': 'fam_fail',
                        'tier': 'T2', 'status': 'completed', 'split': 'dev',
                        'metric': 0.50 - 0.01 * i, 'outcome': 'DISCARD still failing',
                    })
                (d_work / 'logs/experiments.jsonl').write_text(
                    ''.join(json.dumps(r) + '\n' for r in exp_rows), encoding='utf-8',
                )
                snap5 = strategy.analyze(d_work)
                self.assertTrue(snap5['direction_pivot_escalation_armed'])
                mock_verdict = json.dumps({
                    'action': 'REASSIGN_ACTION',
                    'target_constraint_id': '',
                    'next_action': 'Run research-strategy.py direction-pivot --root . --from D_fail --to D2',
                    'expected_deliverable': 'Pivot from D_fail to D2 and execute Measure token entropy skew across layers',
                    'rationale': 'D_fail exhausted past 2x probe budget while D2 queued',
                })
                with mock.patch.dict(os.environ, {
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1',
                    'LEMVO_SUPERVISOR_MOCK_JSON': mock_verdict,
                }):
                    td_s1 = d_work / 'turns/t_s1'
                    plan_s1 = work.prepare(td_s1, Path('input.md'), td_s1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                    self.assertTrue(plan_s1['supervisor_invoked'])
                    self.assertFalse(plan_s1['supervisor_reused_cached'])
                    pkt_s1 = json.loads((td_s1 / 'supervisor-packet.json').read_text(encoding='utf-8'))
                    self.assertIn('direction_pivot_review', pkt_s1['triggers'])
                    self.assertIn('direction_frontier', pkt_s1)

                    td_s2 = d_work / 'turns/t_s2'
                    plan_s2 = work.prepare(td_s2, Path('input.md'), td_s2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                    self.assertTrue(plan_s2['supervisor_invoked'])
                    self.assertTrue(plan_s2['supervisor_reused_cached'])

                # 6) direction-pivot window isolation + create_clean_branch_workspace inheritance
                piv_doc = strategy.pivot_direction(
                    d_work,
                    from_id='D_fail',
                    to_id='D2',
                    from_status='exhausted',
                    to_status='probing',
                    reason='sink collapse on long ctx',
                    lessons=['sink collapse on long ctx'],
                    reopen_when='only with oracle sink mask',
                    insightpro_checked=True,
                )
                self.assertEqual(piv_doc['active_direction_id'], 'D2')
                snap6 = strategy.analyze(d_work)
                by_id6 = {d['id']: d for d in snap6['direction_frontier']['directions']}
                self.assertEqual(by_id6['D_fail']['status'], 'exhausted')
                self.assertIn('sink collapse on long ctx', by_id6['D_fail']['lessons'])
                self.assertEqual(by_id6['D2']['status'], 'probing')
                self.assertEqual(by_id6['D2']['exp_count_at_activation'], snap6['completed_experiments'])
                self.assertEqual(by_id6['D2']['completed_runs'], 0)

                work.create_clean_branch_workspace(
                    d_work,
                    target_dir=str(d_fork_dst),
                    branch_name='d2-pivot',
                    reason='Pivot from exhausted D_fail to D2',
                    branch_question='Measure token entropy skew across layers',
                    smod=strategy,
                )
                self.assertTrue((d_fork_dst / '.lemvo-directions.json').is_file())
                handoff_txt = (d_fork_dst / 'BRANCH_HANDOFF.md').read_text(encoding='utf-8')
                self.assertIn('## Research Directions Frontier', handoff_txt)
                self.assertIn('sink collapse on long ctx', handoff_txt)
                prov_doc = json.loads((d_fork_dst / work.BRANCH_PROVENANCE.name).read_text(encoding='utf-8'))
                self.assertTrue(prov_doc['direction_frontier_inherited'])
        finally:
            os.chdir(prev_cwd)
            srv.shutdown()
            srv.server_close()
            for tmpd in (d_scout, d_boot, d_work, d_fork_dst):
                shutil.rmtree(str(tmpd), ignore_errors=True)

    def test_v34_review_fixes_and_v331_residuals(self):
        import http.server
        import socketserver
        import threading
        import urllib.parse

        insightpro = _load(TPL_DIR / 'insightpro-client.py', 'lemvo_v34_rev_ip_mod')
        shipped_state = (TPL_DIR / 'research-state.yaml').read_text(encoding='utf-8').replace(
            'question: ""', 'question: "Explore long-context efficiency"', 1
        )
        root_dir = Path(tempfile.mkdtemp(prefix='lemvo-v34-rev-'))
        prev_cwd = os.getcwd()
        try:
            # A) stage: exploration (shipped research-state.yaml) opens scouting
            d_exp = root_dir / 'expl_template'
            (d_exp / 'turns').mkdir(parents=True)
            (d_exp / 'logs').mkdir()
            (d_exp / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (d_exp / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (d_exp / 'research-state.yaml').write_text(shipped_state, encoding='utf-8')
            (d_exp / 'input.md').write_text('Explore directions for long-context efficiency.\n', encoding='utf-8')
            os.chdir(str(d_exp))
            with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1', 'LEMVO_MESSAGE_KIND': 'user'}):
                td_e = d_exp / 'turns/t_exp'
                plan_e = work.prepare(td_e, Path('input.md'), td_e / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            self.assertTrue(plan_e['bootstrap_scout_suggested'])
            self.assertIn('OPEN-EXPLORATION SCOUTING WORKFLOW', (td_e / 'prompt.md').read_text(encoding='utf-8'))

            # B) pending_receipts on result turn STILL delivers pivot brief and Supervisor direction_pivot_review
            d_rcpt = root_dir / 'rcpt_pivot'
            (d_rcpt / 'turns').mkdir(parents=True)
            (d_rcpt / 'logs').mkdir()
            (d_rcpt / '.lemvo-receipts').mkdir()
            (d_rcpt / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (d_rcpt / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (d_rcpt / 'research-state.yaml').write_text(shipped_state, encoding='utf-8')
            (d_rcpt / 'input.md').write_text('Process finished batch.\n', encoding='utf-8')
            os.chdir(str(d_rcpt))
            strategy.upsert_direction(d_rcpt, 'A', title='Dir A', status='probing', probe_budget=2, linked_families=['fam_a'], set_active=True)
            strategy.upsert_direction(d_rcpt, 'B', title='Dir B', status='queued', entry_probe='Probe B', probe_budget=2)
            rows_r = [
                {'exp_id': 'a_%d' % i, 'direction_id': 'A', 'family_id': 'fam_a', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.50 - 0.01 * i, 'outcome': 'DISCARD'}
                for i in range(5)
            ]
            (d_rcpt / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows_r), encoding='utf-8')
            (d_rcpt / '.lemvo-receipts/r1.json').write_text(json.dumps({'run_id': 'job_1', 'status': 'succeeded', 'consumed': False}), encoding='utf-8')
            sup_mock = json.dumps({
                'action': 'REASSIGN_ACTION',
                'target_constraint_id': '',
                'next_action': 'Pivot A to B via direction-pivot',
                'expected_deliverable': 'Executed B entry_probe',
                'rationale': 'A reached 2x probe budget on finished batch',
            })
            with mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1', 'LEMVO_SUPERVISOR_MOCK_JSON': sup_mock, 'LEMVO_MESSAGE_KIND': 'runtime'}):
                td_r = d_rcpt / 'turns/t_rcpt'
                plan_r = work.prepare(td_r, Path('input.md'), td_r / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            # The supervisor has already adjudicated this batch. Its trigger and
            # specific recommendation survive, without a second competing pivot.
            self.assertFalse(plan_r['direction_pivot_suggested'])
            prompt_r = (td_r / 'prompt.md').read_text(encoding='utf-8')
            self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', prompt_r)
            self.assertIn('Pivot A to B via direction-pivot', prompt_r)
            self.assertTrue(plan_r['supervisor_invoked'])
            pkt_r = json.loads((td_r / 'supervisor-packet.json').read_text(encoding='utf-8'))
            self.assertIn('direction_pivot_review', pkt_r['triggers'])

            # C) Reopening A with explicit direction_id / linked_families resets current window count to 0
            d_reopen = root_dir / 'reopen_win'
            (d_reopen / 'logs').mkdir(parents=True)
            strategy.upsert_direction(d_reopen, 'A', title='Dir A', status='probing', probe_budget=3, linked_families=['agroup'], set_active=True)
            strategy.upsert_direction(d_reopen, 'B', title='Dir B', status='queued', probe_budget=3)
            re_rows = [
                {'exp_id': 'va_%d' % i, 'direction_id': 'A', 'family_id': 'agroup', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.50 - 0.01 * i, 'outcome': 'DISCARD'}
                for i in range(5)
            ]
            (d_reopen / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in re_rows), encoding='utf-8')
            strategy.pivot_direction(d_reopen, from_id='A', to_id='B', from_status='parked', lessons=['A failed without paired control'])
            strategy.pivot_direction(d_reopen, from_id='B', to_id='A', from_status='parked', reason='Paired control ready')
            snap_re = strategy.analyze(d_reopen)
            act_re = snap_re['direction_frontier']['active_direction']
            self.assertEqual(act_re['id'], 'A')
            self.assertEqual(act_re['completed_runs'], 0)
            self.assertEqual(act_re['prior_window_runs'], 5)
            self.assertFalse(snap_re['direction_pivot_suggested'])

            # D) Clean-branch fork rebases child exp_count_at_activation to 0 so untagged child runs count immediately
            strategy.pivot_direction(d_reopen, from_id='A', to_id='B', from_status='parked')
            d_child = root_dir / 'reopen_child'
            work.create_clean_branch_workspace(d_reopen, target_dir=str(d_child), branch_name='b-child', smod=strategy)
            child_rows = [
                {'exp_id': 'c_%d' % i, 'family_id': 'untagged_child', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.45 - 0.01 * i, 'outcome': 'DISCARD'}
                for i in range(4)
            ]
            (d_child / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in child_rows), encoding='utf-8')
            snap_ch = strategy.analyze(d_child)
            self.assertEqual(snap_ch['direction_frontier']['active_direction']['exp_count_at_activation'], 0)
            self.assertEqual(snap_ch['direction_frontier']['active_direction']['completed_runs'], 4)
            self.assertTrue(snap_ch['direction_pivot_suggested'])

            # E) Early KEEP probe_validated then 5+ / 10+ DISCARDs triggers probing_post_positive_stalled
            d_drift = root_dir / 'early_pos_drift'
            (d_drift / 'logs').mkdir(parents=True)
            strategy.upsert_direction(d_drift, 'A', title='Dir A', status='probing', probe_budget=3, set_active=True)
            strategy.upsert_direction(d_drift, 'B', title='Dir B', status='queued', probe_budget=3)
            drift_rows = [{'exp_id': 'dr_0', 'direction_id': 'A', 'family_id': 'fa', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.65, 'outcome': 'KEEP probe_validated'}]
            for i in range(1, 12):
                drift_rows.append({'exp_id': 'dr_%d' % i, 'direction_id': 'A', 'family_id': 'fa', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.50 - 0.005 * i, 'outcome': 'DISCARD'})
            (d_drift / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in drift_rows), encoding='utf-8')
            snap_dr = strategy.analyze(d_drift)
            self.assertTrue(snap_dr['direction_pivot_suggested'])
            self.assertTrue(snap_dr['direction_pivot_escalation_armed'])
            self.assertTrue(any('probing_post_positive_stalled' in x for x in snap_dr['direction_pivot_reasons']))

            # F) Standalone probe_validated (both with numeric metric and without metric) counts as probe_positive without unreadable error
            d_qual = root_dir / 'qual_probe'
            (d_qual / 'logs').mkdir(parents=True)
            strategy.upsert_direction(d_qual, 'Q', title='Qualitative probe', status='probing', probe_budget=3, set_active=True)
            qual_rows = [
                {'exp_id': 'q_num', 'direction_id': 'Q', 'family_id': 'fq', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.52, 'outcome': 'probe_validated'},
                {'exp_id': 'q_nom', 'direction_id': 'Q', 'family_id': 'fq', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'outcome': 'probe_validated'},
            ]
            (d_qual / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in qual_rows), encoding='utf-8')
            snap_q = strategy.analyze(d_qual)
            self.assertEqual(snap_q['unreadable_experiments'], 0)
            self.assertEqual(snap_q['direction_frontier']['active_direction']['completed_runs'], 2)
            self.assertEqual(snap_q['direction_frontier']['active_direction']['probe_positive_signals'], 2)

            # G & H) Per-paper 400 isolation, collide error surfacing, domain tags, offline pivot prompt + ledger check + backoff cache
            ip_hits = []

            class _RevHandler(http.server.BaseHTTPRequestHandler):
                mode = 'scout_edge'

                def log_message(self, *args):
                    return

                def _send(self, code, payload):
                    raw = json.dumps(payload).encode('utf-8')
                    self.send_response(code)
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

                def do_GET(self):
                    u = urllib.parse.urlparse(self.path)
                    qs = urllib.parse.parse_qs(u.query)
                    ip_hits.append(u.path)
                    if self.mode == 'outage':
                        return self._send(503, {'ok': False, 'error': 'service down'})
                    if u.path == '/api/v1/papers/by-arxiv':
                        ax = (qs.get('id') or [''])[0]
                        if ax == '2501.00001':
                            return self._send(400, {'ok': False, 'error': 'bad card'})
                        return self._send(200, {'ok': True, 'data': {'paper_id': 902, 'arxiv': ax, 'title': 'Second Good Paper'}})
                    if u.path == '/api/v1/domains/search':
                        return self._send(200, {'ok': True, 'data': [{'id': 'local-dom', 'name': 'Local Dom'}]})
                    if u.path == '/api/v1/search/semantic':
                        return self._send(400, {'ok': False, 'error': 'semantic disabled'})
                    if u.path == '/api/v1/search':
                        return self._send(200, {'ok': True, 'data': [
                            {'id': 'e_loc', 'kind': 'mechanism', 'unit': 'local-dom', 'statement': 'Same domain item', 'supporting_papers': ['903']},
                            {'id': 'e_ext', 'kind': 'mechanism', 'unit': 'other-dom', 'statement': 'Cross domain item', 'supporting_papers': ['903']},
                        ]})
                    return self._send(404, {'ok': False})

                def do_POST(self):
                    cl = int(self.headers.get('Content-Length') or 0)
                    if cl:
                        self.rfile.read(cl)
                    ip_hits.append(self.path)
                    if self.mode == 'outage':
                        return self._send(503, {'ok': False})
                    return self._send(200, {'ok': True, 'data': {'papers': [{'paper_id': 903, 'arxiv': '2401.00903', 'title': 'Support'}]}})

            class _TSrv(socketserver.ThreadingMixIn, http.server.HTTPServer):
                daemon_threads = True

            srv2 = _TSrv(('127.0.0.1', 0), _RevHandler)
            t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
            t2.start()
            burl2 = 'http://127.0.0.1:%d' % srv2.server_address[1]
            try:
                class _PS2(object):
                    @staticmethod
                    def search_papers(q, limit=6, backend='auto'):
                        return {
                            'backend': 'arxiv-mock',
                            'results': [
                                {'paper_id': '2501.00001', 'title': 'First Bad Card Paper'},
                                {'paper_id': '2501.00002', 'title': 'Second Good Paper'},
                            ],
                            'errors': [],
                        }

                d_g = root_dir / 'scout_edge'
                d_g.mkdir(parents=True)
                with mock.patch.dict(os.environ, {'NO_PROXY': '127.0.0.1,localhost', 'no_proxy': '127.0.0.1,localhost'}):
                    with mock.patch.object(insightpro, '_load_paper_search_module', return_value=_PS2()):
                        c_g = insightpro.InsightProClient(base_url=burl2, root=str(d_g), timeout=2, retries=0, use_cache=False)
                        res_g = c_g.scout('kv cache')
                self.assertEqual([int(p['paper_id']) for p in res_g['enriched_paper_cards']], [902])
                self.assertTrue(any('enrich(2501.00001)' in e for e in res_g['errors']))
                self.assertTrue(any('collide(' in e and 'semantic' in e for e in res_g['errors']))
                txt_g = insightpro._format_human('scout', res_g)
                self.assertIn('[same-domain]', txt_g)
                self.assertIn('[cross-domain]', txt_g)

                # H) Pivot InsightPro outage + backoff cache + ledger status verification
                _RevHandler.mode = 'outage'
                d_out = root_dir / 'pivot_outage'
                (d_out / 'turns').mkdir(parents=True)
                (d_out / 'logs').mkdir()
                (d_out / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                (d_out / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
                (d_out / 'research-state.yaml').write_text(shipped_state, encoding='utf-8')
                (d_out / 'input.md').write_text('Continue.\n', encoding='utf-8')
                os.chdir(str(d_out))
                strategy.upsert_direction(d_out, 'D1', title='D1', status='probing', public_query='multimodal hallucination mitigation', probe_budget=1, set_active=True)
                strategy.upsert_direction(d_out, 'D2', title='D2', status='queued', probe_budget=2)
                (d_out / 'logs/experiments.jsonl').write_text(
                    json.dumps({'exp_id': 'x0', 'direction_id': 'D1', 'family_id': 'f1', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.41, 'outcome': 'DISCARD'}) + '\n',
                    encoding='utf-8',
                )
                ip_hits.clear()
                with mock.patch.dict(os.environ, {'NO_PROXY': '127.0.0.1,localhost', 'no_proxy': '127.0.0.1,localhost', 'INSIGHTPRO_API_BASE_URL': burl2, 'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0'}):
                    td_o1 = d_out / 'turns/to1'
                    work.prepare(td_o1, Path('input.md'), td_o1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                    calls_after_o1 = len(ip_hits)
                    self.assertGreater(calls_after_o1, 0)
                    p_o1 = (td_o1 / 'prompt.md').read_text(encoding='utf-8')
                    self.assertIn('LEMVO LENS PREFETCH UNAVAILABLE', p_o1)
                    self.assertNotIn('--lens-checked', p_o1)
                    self.assertIn('--lens-status unavailable', p_o1)

                    td_o2 = d_out / 'turns/to2'
                    work.prepare(td_o2, Path('input.md'), td_o2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                    self.assertEqual(len(ip_hits), calls_after_o1)

                piv_o = strategy.pivot_direction(d_out, from_id='D1', to_id='D2', reason='outage pivot', insightpro_checked=True)
                last_piv = piv_o['pivot_history'][-1]
                self.assertFalse(last_piv['insightpro_checked'])
                self.assertEqual(last_piv['insightpro_status'], 'unavailable')
            finally:
                srv2.shutdown()
                srv2.server_close()

            # I) Three residual v3.3.1 accounting cases:
            # I.1 cross-turn baseline B=0.95 vs candidate A=0.72 (KEEP) -> negative_or_inconclusive
            d_acc = root_dir / 'res_accounting'
            (d_acc / 'turns').mkdir(parents=True)
            (d_acc / 'logs').mkdir()
            (d_acc / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
            (d_acc / '.lemvo-engine').write_text('codex\n', encoding='utf-8')
            (d_acc / 'research-state.yaml').write_text(
                'project:\n  question: Does mechanism A outperform B on dev dataset M?\n',
                encoding='utf-8',
            )
            (d_acc / 'input.md').write_text('Evaluate Does mechanism A outperform B on dev dataset M?\n', encoding='utf-8')
            os.chdir(str(d_acc))
            (d_acc / 'logs/experiments.jsonl').write_text(
                json.dumps({'exp_id': 'baseline_B_on_M', 'family_id': 'branch_a', 'status': 'completed', 'metric': 0.95, 'metric_name': 'accuracy', 'split': 'dev'}) + '\n',
                encoding='utf-8',
            )
            td_a1 = d_acc / 'turns/ta1'
            work.prepare(td_a1, Path('input.md'), td_a1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            work.atomic(td_a1 / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
            work.atomic(td_a1 / 'work-result.json', {'status': 'completed', 'summary': 'B completed. A runs tomorrow.'})
            work.settle(td_a1, 0, '.autoloop-session-id')
            with (d_acc / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
                fh.write(json.dumps({'exp_id': 'candidate_A_on_M', 'family_id': 'branch_a', 'status': 'completed', 'metric': 0.72, 'metric_name': 'accuracy', 'split': 'dev', 'outcome': 'KEEP'}) + '\n')
            td_a2 = d_acc / 'turns/ta2'
            work.prepare(td_a2, Path('input.md'), td_a2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
            work.atomic(td_a2 / 'result.json', {'status': 'succeeded', 'engine_rc': 0, 'next_action': 'continue'})
            work.atomic(td_a2 / 'work-result.json', {'status': 'completed', 'summary': 'Recorded summary statistics.'})
            work.settle(td_a2, 0, '.autoloop-session-id')
            com_a = json.loads((d_acc / '.lemvo-commitment-state.json').read_text(encoding='utf-8'))
            self.assertEqual(com_a['open_question_commitment']['status'], 'answered')
            self.assertEqual(com_a['open_question_commitment']['answer_outcome'], 'negative_or_inconclusive')

            # I.2 Slowdown + hypothetical 'would reduce latency' -> zero efficiency gains
            d_eff = root_dir / 'res_eff'
            (d_eff / 'logs').mkdir(parents=True)
            (d_eff / 'logs/experiments.jsonl').write_text(
                ''.join(json.dumps(r) + '\n' for r in (
                    {'exp_id': 'b0', 'family_id': 'efam', 'tier': 'T0', 'status': 'completed', 'split': 'dev', 'metric': 0.80},
                    {'exp_id': 'c1', 'family_id': 'efam', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.80,
                     'metrics': {'baseline_latency_ms': 300, 'latency_ms': 2000},
                     'summary': 'A fused implementation would reduce latency from 12 s to 6 s.'},
                )),
                encoding='utf-8',
            )
            snap_eff = strategy.analyze(d_eff)
            self.assertEqual(snap_eff['families']['efam']['efficiency_gains'], [])

            # I.3 Paper Matrix rejects losing_winner and accepts true_win_described_faithfully
            d_pm = root_dir / 'res_pm'
            (d_pm / 'logs').mkdir(parents=True)
            (d_pm / 'paper').mkdir(parents=True)
            (d_pm / 'notes.md').write_text('Empirical ablation note.', encoding='utf-8')
            (d_pm / 'paper/EVIDENCE_MATRIX.md').write_text(
                '# Evidence Matrix\n\n| Run | Accuracy | Latency |\n|---|---|---|\n| candidate_9 | 0.85 | 6.0s |\n\n'
                'Comparative verification for candidate_9 against baseline across benchmark settings.\n',
                encoding='utf-8',
            )
            pm_base = {
                'schema_version': 1,
                'decision': 'ENTER_PAPER_MATRIX',
                'summary': 'Comparative efficiency gain verified on heldout dev set against parent baseline.',
                'evidence_refs': {'literature_files': ['notes.md']},
                'selected_candidate': {
                    'candidate_id': 'c_pm', 'family_id': 'pm_fam', 'tier': 'T2',
                    'operator_diff': 'Replace dense attention with block-sparse sink routing',
                    'intervention_layer': 'internal_representation_or_attention',
                    'minimum_viable_dose': {'eval_units_min': 200, 'rationale': 'Sufficient heldout comparison units'},
                },
                'paper_matrix': {
                    'winning_comparator_runs': ['candidate_9'],
                    'direct_parent_comparator': 'baseline_v1',
                    'missing_critical_comparison': 'Full ablations across seeds and benchmarks',
                },
            }
            pm_path = d_pm / 'idea-decision.json'
            pm_path.write_text(json.dumps(pm_base), encoding='utf-8')
            (d_pm / 'logs/experiments.jsonl').write_text(
                json.dumps({'exp_id': 'candidate_9', 'run_id': 'attempt_94', 'split': 'dev', 'status': 'completed',
                            'direction': 'maximize', 'metric_name': 'accuracy', 'baseline_metric': 0.85, 'metric': 0.1,
                            'metrics': {'baseline_latency': 6.0, 'latency': 12.0}}) + '\n',
                encoding='utf-8',
            )
            bad_pm = idea_gate.verify_idea_decision(pm_path, root=d_pm, mode='paper_matrix', allow_offline_fallback=True)
            self.assertFalse(bad_pm['ok'])
            self.assertTrue(any('degraded primary metric' in e for e in bad_pm['errors']), bad_pm['errors'])

            (d_pm / 'logs/experiments.jsonl').write_text(
                json.dumps({'exp_id': 'candidate_9', 'run_id': 'attempt_94', 'split': 'dev', 'status': 'completed',
                            'direction': 'maximize', 'metric_name': 'accuracy', 'baseline_metric': 0.85, 'metric': 0.85,
                            'metrics': {'baseline_latency': 12.0, 'latency': 6.0},
                            'summary': 'No improvement in accuracy; measured latency fell from 12 s to 6 s.'}) + '\n',
                encoding='utf-8',
            )
            good_pm = idea_gate.verify_idea_decision(pm_path, root=d_pm, mode='paper_matrix', allow_offline_fallback=True)
            self.assertTrue(good_pm['ok'], good_pm['errors'])
        finally:
            os.chdir(prev_cwd)
            shutil.rmtree(str(root_dir), ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
