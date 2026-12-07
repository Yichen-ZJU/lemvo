"""CPU & POSIX tests for Lemvo v3.2 closed-loop governance, telemetry, supervisor, and watchdog."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent
TPL_DIR = HERE.parent / 'skills/research-orchestrator/templates'
if not TPL_DIR.is_dir():
    TPL_DIR = HERE

STRATEGY_PATH = TPL_DIR / 'research-strategy.py'
WORK_UNIT_PATH = TPL_DIR / 'work-unit.py'
JOB_EVENTS_PATH = TPL_DIR / 'job-events.py'
NATIVE_OWNER_PATH = TPL_DIR / 'native-event-owner.py'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


strategy = _load(STRATEGY_PATH, 'lemvo_v32_strategy_mod')
work = _load(WORK_UNIT_PATH, 'lemvo_v32_work_mod')
job_events = _load(JOB_EVENTS_PATH, 'lemvo_v32_job_events_mod')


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
            'LEMVO_MAX_TURNS_WITHOUT_DECISION_CHANGE', 'LEMVO_SUPERVISOR_MODE',
            'LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS',
        ):
            self._saved_env[k] = os.environ.pop(k, None)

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


if __name__ == '__main__':
    unittest.main()
