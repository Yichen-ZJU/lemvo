"""Runtime work packets: CPU/std-lib only, no model or active campaign."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent
MODULE = HERE.parent/'skills/research-orchestrator/templates/work-unit.py'
if not MODULE.is_file():
    MODULE = HERE/'work-unit.py'
spec = importlib.util.spec_from_file_location('work_unit', str(MODULE))
work = importlib.util.module_from_spec(spec)
spec.loader.exec_module(work)


class WorkUnits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = Path.cwd()
        os.chdir(self.tmp.name)
        self.td = Path('turns/t1')
        self.td.mkdir(parents=True)
        self.input = Path('input.md')
        self.input.write_text('Use the existing data; do not download weights. 当前用户指导必须保留。', encoding='utf-8')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve grounded decisions # comment\n'
            'research_plan:\n  stage: "experiment" # phase\n  method_branch: parent-A\n'
            'prep:\n  next_min_probe: "Implement A # keep this token" # ignored\n', encoding='utf-8')
        self.output = self.td/'context-prompt.md'
        self.saved_env = {k: os.environ.get(k) for k in ('LEMVO_MESSAGE_KIND', 'LEMVO_CURRENT_MESSAGE_PATH')}
        for k in self.saved_env:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.chdir(str(self.old))
        self.tmp.cleanup()

    def write(self, path, data):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def prepare(self, td=None):
        return work.prepare(td or self.td, self.input, self.output, 'codex', '.autoloop-session-id')

    def previous(self, **kwargs):
        p = {'sid': 'old-sid', 'engine': 'codex', 'phase': 'experiment',
             'branch': 'parent-A', 'successful_turns': 2, 'files': []}
        p.update(kwargs)
        self.write('.lemvo-context.json', p)
        Path('.autoloop-session-id').write_text('old-sid')

    def test_prepare_concrete_task_quoted_comment_and_sources(self):
        plan = self.prepare()
        unit = work.load(self.td/'work-unit.json')
        self.assertEqual(unit['objective'], 'Implement A # keep this token')
        self.assertEqual(unit['phase'], 'experiment')
        self.assertEqual(unit['method_branch'], 'parent-A')
        self.assertEqual(plan['session_action'], 'fresh')
        self.assertIn('autoresearch/SKILL.md', unit['relevant_skill_paths'])

    def test_preserved_user_input_is_verbatim(self):
        self.prepare()
        self.assertIn(self.input.read_text(encoding='utf-8'), self.output.read_text(encoding='utf-8'))
        self.assertIn('Current user guidance overrides', self.output.read_text(encoding='utf-8'))

    def test_new_user_message_overrides_previous_next_task_without_paraphrase(self):
        self.write('.lemvo-last-work-result.json', {'next_task': {'objective': 'Old suggested action'}})
        Path('steer.md').write_text('Implement the alternate selector now\nKeep previous permissions.', encoding='utf-8')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'steer.md'
        self.prepare()
        unit = work.load(self.td/'work-unit.json')
        self.assertEqual(unit['objective'], 'Implement the alternate selector now')
        self.assertEqual(unit['current_input_kind'], 'user')
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('NEW CURRENT GUIDANCE', prompt)
        self.assertEqual(json.loads(prompt.splitlines()[1])['objective'], 'Implement the alternate selector now')

    def test_runtime_summary_does_not_override_previous_next_task(self):
        self.write('.lemvo-last-work-result.json', {'next_task': {'objective': 'Build current candidate'}})
        os.environ['LEMVO_MESSAGE_KIND'] = 'runtime'
        self.prepare()
        self.assertEqual(work.load(self.td/'work-unit.json')['objective'], 'Build current candidate')

    def test_open_handoff_carries_scoped_observation_across_fresh_and_resume(self):
        state = Path('research-state.yaml')
        state.write_text('project:\n  question: Why do tail requests stall?\n'
                         'research_plan:\n  stage: experiment\n  method_branch: parent-A\n'
                         'prep:\n  last_informative_observation: Only writes stall during flush.\n', encoding='utf-8')
        self.write('.lemvo-last-work-result.json',
                   {'next_task': {'kind': 'experiment', 'objective': 'Increase the queue depth'}})
        for action in ('fresh', 'resume'):
            if action == 'resume':
                self.previous()
            self.assertEqual(self.prepare()['session_action'], action)
            prompt = self.output.read_text(encoding='utf-8')
            self.assertIn('Why do tail requests stall?', prompt)
            self.assertIn('Recorded observation (research-state.yaml): Only writes stall during flush.', prompt)
            self.assertIn('treat the inherited next_task as a proposal', prompt)
            self.assertEqual(work.load(self.td/'work-unit.json')['objective'], 'Increase the queue depth')
            packet = json.loads(prompt.splitlines()[1])
            self.assertEqual(next(iter(packet)), 'project_objective')
            self.assertEqual(packet['previously_suggested_next_task']['suggestion'], 'Increase the queue depth')
            self.assertNotIn('objective', packet)
            self.assertNotIn('carry out the assigned work', prompt)
        state.write_text('research_plan:\n  stage: experiment\n', encoding='utf-8')
        self.prepare()
        packet = json.loads(self.output.read_text(encoding='utf-8').splitlines()[1])
        self.assertNotIn('project_objective', packet)
        self.write('.lemvo-last-work-result.json', {'next_task': {'kind': 'replication', 'objective': 'Repeat fixed workload'}})
        self.prepare()
        packet = json.loads(self.output.read_text(encoding='utf-8').splitlines()[1])
        self.assertEqual(packet['objective'], 'Repeat fixed workload')
        self.assertNotIn('previously_suggested_next_task', packet)
        Path('.lemvo-mode').write_text('guided')
        self.prepare()
        self.assertNotIn('treat the inherited next_task as a proposal', self.output.read_text(encoding='utf-8'))

    def test_sandbox_review_preserves_synthetic_target_and_allows_non_gpu_work(self):
        Path('.lemvo-strategy-policy.json').write_text(json.dumps({'macro_review_mode': 'gate'}), encoding='utf-8')
        Path('CHARTER.md').write_text('Study worst-case complexity on synthetic graphs.', encoding='utf-8')
        Path('logs').mkdir()
        Path('logs/experiments.jsonl').write_text('\n'.join(
            json.dumps({'exp_id': 'toy-graph-%d' % i, 'metric': 0.5, 'outcome': 'done'})
            for i in range(6)), encoding='utf-8')
        self.assertTrue(self.prepare()['sandbox_graduation_triggered'])
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('If a synthetic task is itself the target, retain it', prompt)
        self.assertNotIn('on GPU', prompt)
        self.assertNotIn('>64 samples', prompt)

    def test_state_fallback_placeholder_observation_and_open_receipt_handoff(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Solve long-chain visual drift\n'
            'research_plan:\n  stage: experiment\n'
            'prep:\n  next_min_probe: Try another crop tile\n'
            '  last_informative_observation: none\n', encoding='utf-8')
        self.prepare()
        prompt = self.output.read_text(encoding='utf-8')
        packet = json.loads(prompt.splitlines()[1])
        self.assertEqual(next(iter(packet)), 'project_objective')
        self.assertEqual(packet['previously_suggested_next_task']['suggestion'], 'Try another crop tile')
        self.assertEqual(packet['previously_suggested_next_task']['source'], 'research-state.yaml')
        self.assertNotIn('objective', packet)
        self.assertNotIn('Recorded observation (research-state.yaml):', prompt)
        self.assertEqual(work.load(self.td/'work-unit.json')['objective'], 'Try another crop tile')

        # Open-research receipt wake demotes pre-run planned suggestion while preserving work-unit.json
        self.write('.lemvo-last-work-result.json', {
            'status': 'waiting',
            'next_task': {'kind': 'experiment', 'objective': 'Run pre-run planned crop tweak'},
        })
        self.write('.lemvo-receipts/job-event-r9.json', {
            'name': 'qwen9b', 'run_id': 'r9', 'status': 'succeeded',
            'done_file': 'DONE', 'result_file': 'metrics.json', 'consumed': False,
        })
        old_wake = os.environ.get('LEMVO_RESOURCE_WAKE')
        os.environ['LEMVO_RESOURCE_WAKE'] = 'job-terminal'
        try:
            work.prepare(Path('turns/t_receipt'), self.input, Path('turns/t_receipt/context-prompt.md'),
                         'codex', '.autoloop-session-id')
        finally:
            if old_wake is None:
                os.environ.pop('LEMVO_RESOURCE_WAKE', None)
            else:
                os.environ['LEMVO_RESOURCE_WAKE'] = old_wake
        r_prompt = (Path('turns/t_receipt')/'context-prompt.md').read_text(encoding='utf-8')
        r_packet = json.loads(r_prompt.splitlines()[1])
        self.assertEqual(next(iter(r_packet)), 'project_objective')
        self.assertIn('Run pre-run planned crop tweak', r_packet['previously_suggested_next_task']['suggestion'])
        self.assertNotIn('objective', r_packet)
        self.assertIn('Review the delivered results with their conditions.', r_prompt)
        self.assertEqual(r_prompt.count('These events are already delivered.'), 1)
        r_unit = work.load(Path('turns/t_receipt')/'work-unit.json')
        self.assertEqual(r_unit['objective_source'], 'open-evidence-handoff')
        self.assertIn('Solve long-chain visual drift', r_unit['objective'])
        self.assertIn('Run pre-run planned crop tweak', r_unit['previously_suggested_next_task']['suggestion'])

        # autoloop-reference.sh cold-start summary has no leftover n<=64 / FakePolicy mandate
        auto_sh = MODULE.with_name('autoloop-reference.sh')
        if auto_sh.is_file():
            sh_text = auto_sh.read_text(encoding='utf-8')
            self.assertNotIn('n<=64', sh_text)
            self.assertNotIn('FakePolicy', sh_text)

    def test_current_guidance_skips_queue_metadata_and_empty_headers(self):
        body = ('<!-- message_id: q-1 -->\n<!-- created: now -->\n'
                '<!-- lemvo_instruction: {"supersedes": ["old"]} -->\n## Guidance\n#\n'
                'Implement the new estimator, not the old selector.\nKeep current resource limits.')
        Path('steer.md').write_text(body, encoding='utf-8')
        self.input.write_text('Runtime rules\n' + body, encoding='utf-8')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'steer.md'
        self.prepare()
        self.assertEqual(work.load(self.td/'work-unit.json')['objective'],
                         'Implement the new estimator, not the old selector.')
        self.assertIn(body, self.output.read_text(encoding='utf-8'))

    def test_combined_legacy_receipt_and_guidance_indexes_guidance(self):
        body = ('以下后台作业已出结果（回执，未消费）：\n- old: status=succeeded\n'
                '<!-- message_id: q-2 -->\nImplement the new estimator, not the old selector.\n')
        Path('steer.md').write_text(body, encoding='utf-8')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'steer.md'
        self.prepare()
        self.assertEqual(work.load(self.td/'work-unit.json')['objective'],
                         'Implement the new estimator, not the old selector.')

    def test_markdown_heading_with_real_instruction_is_not_discarded(self):
        self.assertEqual(work.guidance_first_line('# Implement the alternate estimator now'),
                         'Implement the alternate estimator now')

    def test_task_index_uses_latest_frozen_message_without_dropping_prior_authority(self):
        body = ('<!-- message_id: q-1 -->\nNever expand the authorized GPU list.\n'
                '<!-- message_id: q-2 -->\n<!-- lemvo_instruction: {"supersedes": ["old-method"]} -->\n'
                'Implement the revised estimator.\n')
        Path('steer.md').write_text(body, encoding='utf-8')
        self.input.write_text(body, encoding='utf-8')
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'steer.md'
        self.prepare()
        self.assertEqual(work.load(self.td/'work-unit.json')['objective'], 'Implement the revised estimator.')
        self.assertIn('Never expand the authorized GPU list.', self.output.read_text(encoding='utf-8'))

    def test_adopt_existing_sid_does_not_delete_it(self):
        Path('.autoloop-session-id').write_text('legacy-session')
        plan = self.prepare()
        self.assertEqual(plan['session_action'], 'resume')
        self.assertEqual(plan['reason'], 'adopt-existing-session')
        self.assertEqual(Path('.autoloop-session-id').read_text(), 'legacy-session')

    def test_same_working_unit_resumes(self):
        self.previous()
        self.assertEqual(self.prepare()['session_action'], 'resume')

    def test_phase_boundary_fresh(self):
        self.previous(phase='ideation')
        self.assertEqual(self.prepare()['reason'], 'phase-changed')
        self.assertEqual(Path('.autoloop-session-id').read_text(), 'old-sid')

    def test_branch_boundary_fresh(self):
        self.previous(branch='other-method')
        self.assertEqual(self.prepare()['reason'], 'method-branch-changed')

    def test_session_window_fresh_and_configurable(self):
        self.previous(successful_turns=12)
        self.assertEqual(self.prepare()['reason'], 'session-working-set-window')
        self.write('.lemvo-context-policy.json', {'max_session_turns': 20})
        self.assertEqual(self.prepare()['session_action'], 'resume')

    def test_explicit_resume_and_fresh_modes(self):
        self.previous(phase='old', successful_turns=100)
        self.write('.lemvo-context-policy.json', {'mode': 'resume'})
        self.assertEqual(self.prepare()['reason'], 'configured-resume')
        self.write('.lemvo-context-policy.json', {'mode': 'fresh'})
        self.assertEqual(self.prepare()['reason'], 'configured-fresh')

    def test_cumulative_usage_cannot_trigger_context_rotation(self):
        self.previous(cumulative_input_tokens=10000000,
                      last_request_context={'scope': 'session', 'input_tokens': 9999999})
        self.assertEqual(self.prepare()['session_action'], 'resume')
        self.previous(last_request_context={'scope': 'per_request', 'input_tokens': 140000})
        self.assertEqual(self.prepare()['reason'], 'observed-request-context-size')

    def test_invalid_optional_policy_is_compatible(self):
        Path('.lemvo-context-policy.json').write_text('half JSON {')
        self.assertEqual(self.prepare()['session_action'], 'fresh')
        self.write('.lemvo-context-policy.json', {'mode': 'nonsense', 'max_session_turns': -1})
        self.assertEqual(self.prepare()['policy']['max_session_turns'], 12)

    def test_missing_research_metadata_does_not_block(self):
        Path('research-state.yaml').unlink()
        self.prepare()
        self.assertEqual(work.load(self.td/'work-unit.json')['kind'], 'bootstrap')
        self.assertFalse(Path('BLOCKED-USER').exists())

    def test_fresh_packet_preserves_evidence_scope_and_authority_sources(self):
        Path('CHARTER.md').write_text('Do not use GPU0. No external downloads.', encoding='utf-8')
        Path('findings.md').write_text('EXPLORATORY_POSITIVE: macro +3.97 under config A.\n'
                                       'CONFIRMATION_NOT_ESTABLISHED: seed43, not a family verdict.', encoding='utf-8')
        self.prepare()
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('Do not use GPU0', prompt)
        self.assertIn('macro +3.97 under config A', prompt)
        self.assertIn('seed43, not a family verdict', prompt)

    def test_long_source_is_marked_excerpt_and_original_is_not_modified(self):
        raw = 'AUTHORITY-BEGIN\n' + 'x' * 20000 + '\nLATEST POSITIVE config A'
        Path('CHARTER.md').write_text(raw, encoding='utf-8')
        self.prepare()
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('EXCERPT ONLY', prompt)
        self.assertIn('AUTHORITY-BEGIN', prompt)
        self.assertIn('LATEST POSITIVE config A', prompt)
        self.assertNotIn('x' * 10000, prompt)
        self.assertEqual(Path('CHARTER.md').read_text(encoding='utf-8'), raw)

    def test_large_file_equal_size_middle_update_changes_stat_sample_fingerprint(self):
        p = Path('findings.md')
        p.write_bytes(b'A' * (2 * 1024 * 1024 + 1000))
        before = work.file_record(p)
        previous = p.stat()
        with p.open('r+b') as f:
            f.seek(1024 * 1024)
            f.write(b'B' * 100)
        os.utime(str(p), (previous.st_atime, previous.st_mtime + 1))
        after = work.file_record(p)
        self.assertEqual(before['bytes'], after['bytes'])
        self.assertNotEqual(before['fingerprint'], after['fingerprint'])
        self.assertEqual(after['fingerprint_basis'], 'stat-size-head-tail-sample')
        self.assertTrue(after['excerpt_truncated'])

    def test_resume_only_tracks_unchanged_file_not_repeat_body(self):
        Path('findings.md').write_text('Known scoped positive ABC123')
        self.previous()
        self.prepare()
        Path('.autoloop-session-id').write_text('old-sid')
        work.settle(self.td, 0)
        self.prepare(Path('turns/t2'))
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('(none among tracked memory files)', prompt)
        self.assertNotIn('Known scoped positive ABC123', prompt)

    def test_jobs_identity_is_read_only(self):
        jobs = [{'run_id': 'do-not-repeat', 'pid': 1122, 'pid_start': 'x', 'status': 'running'}]
        self.write('.lemvo-jobs.json', jobs)
        self.prepare()
        self.assertEqual(work.load('.lemvo-jobs.json'), jobs)
        self.assertEqual(work.load(self.td/'work-unit.json')['jobs'][0]['run_id'], 'do-not-repeat')

    def test_explicit_result_metrics_and_next_task_retained(self):
        self.prepare()
        self.write('metrics.json', {'accuracy': {'value': .91, 'unit': 'fraction', 'split': 'dev'}})
        work.report(self.td, 'completed', 'Built candidate', 'Improve sampler', 'implement',
                    ['method.py'], 'metrics.json', 'Only config A, dev split')
        r = work.settle(self.td, 0)
        self.assertEqual(r['metrics']['accuracy']['value'], .91)
        self.assertEqual(r['evidence_scope'], 'Only config A, dev split')
        self.assertEqual(r['next_task']['objective'], 'Improve sampler')
        plan = self.prepare(Path('turns/t2'))
        self.assertEqual(work.load(Path('turns/t2/work-unit.json'))['objective'], 'Improve sampler')

    def test_legacy_no_report_uses_actual_terminal_message(self):
        self.prepare()
        self.write(self.td/'progress.json', {'changes': [{'path': 'method.py'}], 'progress': True})
        (self.td/'engine-stdout.jsonl').write_text(json.dumps({'type': 'item.completed',
            'item': {'type': 'agent_message', 'text': 'Built sampler; metric not measured yet.'}}) + '\n')
        r = work.settle(self.td, 0)
        self.assertEqual(r['status'], 'partial')
        self.assertEqual(r['metrics'], [])
        self.assertIn('method.py', r['artifact_refs'])
        self.assertIn('not measured yet', r['summary'])

    def test_claude_fallback_reads_result_not_reasoning(self):
        self.prepare()
        f = self.td/'engine-stdout.jsonl'
        f.write_text(json.dumps({'type': 'assistant', 'text': 'private reasoning'})+'\n'+
                     json.dumps({'type': 'result', 'result': 'Implementation is ready'})+'\n')
        r = work.settle(self.td, 0)
        self.assertEqual(r['summary'], 'Implementation is ready')

    def test_waiting_fallback_is_not_scientific_failure(self):
        self.prepare()
        self.write(self.td/'result.json', {'next_action': 'waiting_jobs'})
        r = work.settle(self.td, 0)
        self.assertEqual(r['status'], 'waiting')
        self.assertEqual(r['metrics'], [])

    def test_settle_idempotent_even_after_other_turn(self):
        self.previous()
        self.prepare()
        work.settle(self.td, 0)
        second = Path('turns/t2')
        self.prepare(second)
        work.report(second, 'partial', 'Latest valid work')
        work.settle(second, 0)
        before = work.load('.lemvo-context.json')
        work.settle(self.td, 0)
        self.assertEqual(work.load('.lemvo-context.json'), before)
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'Latest valid work')

    def test_failure_retains_old_sid_and_successful_handoff(self):
        self.previous()
        self.write('.lemvo-last-work-result.json', {'status': 'partial', 'summary': 'prior useful positive'})
        self.prepare()
        self.write(self.td/'work-result.json', {'status': 'completed', 'summary': 'unconfirmed output'})
        old = work.load('.lemvo-context.json')
        r = work.settle(self.td, 143)
        self.assertEqual(r['status'], 'failed')
        self.assertEqual(work.load('.lemvo-context.json'), old)
        self.assertEqual(Path('.autoloop-session-id').read_text(), 'old-sid')
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'prior useful positive')

    def test_failed_runtime_cannot_increment_even_if_rc_omitted(self):
        self.previous()
        self.prepare()
        self.write(self.td/'result.json', {'status': 'failed', 'engine_rc': 9})
        old = work.load('.lemvo-context.json')
        self.assertEqual(work.settle(self.td)['status'], 'failed')
        self.assertEqual(work.load('.lemvo-context.json'), old)

    def test_old_epoch_not_adopted_on_recovery(self):
        self.previous()
        self.prepare()
        Path('.lemvo-session-epoch').write_text('current')
        self.write(self.td/'manifest.json', {'session_epoch': 'purged-old'})
        old = work.load('.lemvo-context.json')
        self.assertEqual(work.settle(self.td)['status'], 'failed')
        self.assertEqual(work.load('.lemvo-context.json'), old)

    def test_older_dispatch_recovered_after_newer_cannot_replace_handoff(self):
        self.previous()
        for tid, goal, started in [('older', 'OLD NEXT TASK', '2026-11-16T01:00:00Z'),
                                   ('newer', 'NEW NEXT TASK', '2026-11-16T02:00:00Z')]:
            td = Path('turns')/tid
            self.prepare(td)
            self.write(td/'manifest.json', {'session_epoch': 'legacy', 'started_utc': started})
            self.write(td/'result.json', {'status': 'succeeded', 'engine_rc': 0})
            work.report(td, 'completed', 'finished '+tid, next_objective=goal)
        work.settle('turns/newer', 0)
        context = work.load('.lemvo-context.json')
        recovered = work.settle('turns/older', 0)
        self.assertEqual(work.load('.lemvo-last-work-result.json')['turn_id'], 'newer')
        self.assertEqual(work.load('.lemvo-last-work-result.json')['next_task']['objective'], 'NEW NEXT TASK')
        self.assertEqual(work.load('.lemvo-context.json'), context)
        self.assertIn('Older dispatched', recovered['runtime_notice'])
        self.assertFalse(work.load('turns/older/work-settlement.json')['promoted'])

    def test_order_guard_works_without_sid_or_context_file(self):
        for tid, started in [('a', '2026-11-16T01:00:00Z'), ('b', '2026-11-16T02:00:00Z')]:
            td = Path('turns')/tid
            td.mkdir(parents=True)
            self.write(td/'manifest.json', {'session_epoch': 'legacy', 'started_utc': started})
            work.report(td, 'completed', tid, next_objective=tid+' next')
        work.settle('turns/b')
        work.settle('turns/a')
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'b')
        self.assertFalse(Path('.lemvo-context.json').exists())

    def test_legacy_no_manifest_uses_existing_file_time_not_recovery_time(self):
        for tid, modified in [('legacy-old', 1000), ('legacy-new', 2000)]:
            td = Path('turns')/tid
            td.mkdir(parents=True)
            self.write(td/'result.json', {'status': 'succeeded', 'engine_rc': 0})
            os.utime(str(td/'result.json'), (modified, modified))
            work.report(td, 'completed', tid)
        work.settle('turns/legacy-new')
        work.settle('turns/legacy-old')
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'legacy-new')
        self.assertEqual(work.load('turns/legacy-old/work-result.json')['dispatch_order']['basis'],
                         'legacy-file-mtime:result.json')

    def test_first_legacy_turn_without_manifest_is_still_accepted(self):
        td = Path('turns/legacy-first')
        td.mkdir(parents=True)
        work.report(td, 'partial', 'Useful existing engineering work')
        work.settle(td)
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'Useful existing engineering work')

    def test_manifest_order_has_priority_over_recovery_written_plan(self):
        old = Path('turns/old-with-new-plan')
        new = Path('turns/current')
        self.prepare(new)
        self.write(new/'manifest.json', {'session_epoch': 'legacy', 'started_utc': '2026-11-16T02:00:00Z'})
        work.report(new, 'completed', 'current work')
        work.settle(new)
        self.prepare(old)  # a late import must not outrank the original dispatch
        self.write(old/'manifest.json', {'session_epoch': 'legacy', 'started_utc': '2026-11-16T01:00:00Z'})
        work.report(old, 'completed', 'older work')
        work.settle(old)
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'current work')

    def test_success_count_starts_new_session_without_touching_budget(self):
        self.previous(successful_turns=12)
        self.prepare()
        Path('.autoloop-session-id').write_text('new-sid')
        state = Path('research-state.yaml').read_bytes()
        work.settle(self.td, 0)
        self.assertEqual(work.load('.lemvo-context.json')['successful_turns'], 1)
        self.assertEqual(work.load('.lemvo-context.json')['sid'], 'new-sid')
        self.assertEqual(Path('research-state.yaml').read_bytes(), state)

    def test_only_explicit_per_request_observation_is_recorded(self):
        self.prepare()
        Path('.autoloop-session-id').write_text('sid-real')
        self.write(self.td/'request-context.json', {'scope': 'session', 'input_tokens': 999999})
        work.settle(self.td)
        self.assertNotIn('last_request_context', work.load('.lemvo-context.json'))
        td2 = Path('turns/t2')
        self.prepare(td2)
        self.write(td2/'request-context.json', {'scope': 'per_request', 'input_tokens': 150000})
        work.settle(td2)
        self.assertEqual(work.load('.lemvo-context.json')['last_request_context']['input_tokens'], 150000)

    def test_service_and_protocol_errors_never_promote_handoff_on_recovery(self):
        for status in ('service-error', 'protocol-error', 'config-error', 'failed', 'unknown-error'):
            td = Path('turns/error-' + status)
            self.previous()
            self.prepare(td)
            self.write('.lemvo-last-work-result.json', {'summary': 'prior useful result'})
            self.write(td/'result.json', {'status': status, 'engine_rc': 0})
            before = work.load('.lemvo-context.json')
            r = work.settle(td, 0)
            self.assertEqual(r['status'], 'failed')
            self.assertEqual(work.load('.lemvo-context.json'), before)
            self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'prior useful result')

    def test_fresh_without_new_sid_does_not_adopt_old_sid_as_new_context(self):
        self.previous(successful_turns=12)
        self.prepare()
        before = work.load('.lemvo-context.json')
        work.report(self.td, 'partial', 'Useful code; identity not reported')
        r = work.settle(self.td, 0)
        self.assertEqual(work.load('.lemvo-context.json'), before)
        self.assertIn('identity', r['session_notice'])
        self.assertEqual(work.load('.lemvo-last-work-result.json')['summary'], 'Useful code; identity not reported')

    def test_codex_observation_uses_last_request_not_total_or_turn_aggregate(self):
        p = self.td/'engine-stdout.jsonl'
        events = [
            {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
                'total_token_usage': {'input_tokens': 9999999},
                'last_token_usage': {'input_tokens': 140000}}}},
            {'type': 'turn.completed', 'usage': {'input_tokens': 99999999}}
        ]
        p.write_text('\n'.join(json.dumps(e) for e in events))
        observation = work.observe_request_context(p)
        self.assertEqual(observation['input_tokens'], 140000)
        self.assertEqual(observation['scope'], 'per_request')

    def test_claude_observation_uses_per_message_all_three_input_classes(self):
        p = self.td/'engine-stdout.jsonl'
        events = [
            {'type': 'assistant', 'message': {'usage': {'input_tokens': 100,
                'cache_read_input_tokens': 20000, 'cache_creation_input_tokens': 300}}},
            {'type': 'stream_event', 'event': {'type': 'message_start', 'message': {'usage': {
                'input_tokens': 200, 'cache_read_input_tokens': 30000, 'cache_creation_input_tokens': 400}}}},
            {'type': 'result', 'usage': {'input_tokens': 9999999, 'cache_read_input_tokens': 999999999}}
        ]
        p.write_text('\n'.join(json.dumps(e) for e in events))
        self.assertEqual(work.observe_request_context(p)['input_tokens'], 30600)

    def test_aggregate_only_usage_is_unknown_context(self):
        p = self.td/'engine-stdout.jsonl'
        p.write_text(json.dumps({'type': 'result', 'usage': {'input_tokens': 99999999}}))
        self.assertIsNone(work.observe_request_context(p))
        p.write_text(json.dumps({'type': 'assistant', 'message': {'usage': {'input_tokens': 100}}}))
        self.assertIsNone(work.observe_request_context(p))

    def test_settle_automatically_records_actual_request_context(self):
        self.previous()
        self.prepare()
        p = self.td/'engine-stdout.jsonl'
        p.write_text(json.dumps({'type': 'assistant', 'message': {'usage': {'input_tokens': 1000,
            'cache_read_input_tokens': 130000, 'cache_creation_input_tokens': 0}}}))
        work.settle(self.td, 0)
        self.assertEqual(work.load('.lemvo-context.json')['last_request_context']['input_tokens'], 131000)
        self.assertEqual(self.prepare(Path('turns/t2'))['reason'], 'observed-request-context-size')

    def test_huge_handoff_remains_on_disk_but_prompt_projection_is_bounded(self):
        raw = {'status': 'partial', 'summary': 'positive only under A',
               'metrics': [{'setting': 'a'*10000, 'value': .91}] * 100}
        self.write('.lemvo-last-work-result.json', raw)
        self.prepare()
        self.assertLess(len(self.output.read_text(encoding='utf-8')), 25000)
        self.assertIn('Large handoff projected', self.output.read_text(encoding='utf-8'))
        self.assertEqual(work.load('.lemvo-last-work-result.json'), raw)

    def test_yaml_block_scalars_parsed_without_literal_fold_markers(self):
        Path('research-state.yaml').write_text((
            'project:\n'
            '  objective: >-\n'
            '    Improve counterfactual visual\n'
            '    change accuracy\n'
            '  notes: |\n'
            '    Line one\n'
            '    Line two\n'
            'prep:\n'
            '  next_min_probe: >-\n'
            '    Evaluate fixed paircon collator\n'
            '    on dev split\n'
        ), encoding='utf-8')
        fields = work.state_fields()
        self.assertEqual(fields['project.objective'], 'Improve counterfactual visual change accuracy')
        self.assertEqual(fields['project.notes'], 'Line one\nLine two')
        self.assertEqual(fields['prep.next_min_probe'], 'Evaluate fixed paircon collator on dev split')
        self.prepare()
        unit = work.load(self.td / 'work-unit.json')
        self.assertNotIn('>-', unit['project_objective'])
        self.assertIn('Evaluate fixed paircon collator', unit['objective'])

    def test_job_terminal_wake_preserves_planned_kind_objective_and_delivered_receipts(self):
        Path('research-state.yaml').write_text('project:\n  objective: Top objective\nresearch_plan:\n  stage: implementation\n', encoding='utf-8')
        self.write('.lemvo-last-work-result.json', {
            'status': 'waiting',
            'next_task': {'kind': 'experiment', 'objective': 'Run seed-42 eval of fixed paircon'},
        })
        self.write('.lemvo-receipts/job-event-r1.json', {
            'name': 'paircon_train', 'run_id': 'r1', 'status': 'succeeded',
            'done_file': 'DONE', 'result_file': 'metrics.json',
            'metrics': {'change_pair_accuracy': 0.78}, 'consumed': False,
        })
        old_wake = os.environ.get('LEMVO_RESOURCE_WAKE')
        os.environ['LEMVO_RESOURCE_WAKE'] = 'job-terminal'
        try:
            self.prepare()
        finally:
            if old_wake is None:
                os.environ.pop('LEMVO_RESOURCE_WAKE', None)
            else:
                os.environ['LEMVO_RESOURCE_WAKE'] = old_wake
        unit = work.load(self.td / 'work-unit.json')
        self.assertEqual(unit['kind'], 'experiment')
        self.assertEqual(unit['objective_source'], 'open-evidence-handoff')
        self.assertIn('Top objective', unit['objective'])
        self.assertIn('Run seed-42 eval of fixed paircon', unit['previously_suggested_next_task']['suggestion'])
        self.assertEqual(len(unit['delivered_receipts']), 1)
        self.assertEqual(unit['delivered_receipts'][0]['result_file'], 'metrics.json')
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('DELIVERED JOB RECEIPTS', prompt)
        self.assertIn('0.78', prompt)
        self.assertIn('Review the delivered results with their conditions', prompt)
        self.assertEqual(prompt.count('These events are already delivered.'), 1)
        self.assertIn('keep or rewrite your proposed next_task', prompt)
        self.assertIn('Follow current user guidance and assigned replications', prompt)
        self.assertIn('In guided mode, return the proposed next move to the user', prompt)

    def test_retraction_and_unreadable_warnings_surface_in_prompt(self):
        Path('research-state.yaml').write_text('project:\n  objective: Demo\n', encoding='utf-8')
        Path('logs').mkdir(parents=True, exist_ok=True)
        Path('logs/experiments.jsonl').write_text('\n'.join([
            json.dumps({'exp_id': 'retracted_arm', 'family_id': 'f1', 'status': 'complete', 'retracted': True, 'metric': 0.31}),
            json.dumps({'exp_id': 'weird_arm', 'family_id': 'f2', 'status': 'complete', 'result': {'blob': 'unreadable'}}),
        ]) + '\n', encoding='utf-8')
        self.prepare()
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('RETRACTION SYNC NOTICE', prompt)
        self.assertIn('retracted_arm', prompt)
        self.assertIn('STRATEGY EXTRACTION WARNING', prompt)
        self.assertIn('weird_arm', prompt)

    def test_cache_ttl_expired_rotates_stale_session_and_is_configurable(self):
        self.previous(successful_turns=2, ended_epoch=time.time() - 60)
        self.assertEqual(self.prepare()['session_action'], 'resume')
        self.previous(successful_turns=3, ended_epoch=time.time() - 7200)
        plan = self.prepare(Path('turns/t2'))
        self.assertEqual(plan['session_action'], 'fresh')
        self.assertEqual(plan['reason'], 'cache-ttl-expired')
        self.previous(successful_turns=2, ended_epoch=time.time() - 1860,
                      last_request_context={'scope': 'per_request', 'input_tokens': 30000})
        plan_31m_big = self.prepare(Path('turns/t3'))
        self.assertEqual(plan_31m_big['session_action'], 'fresh')
        self.assertEqual(plan_31m_big['reason'], 'cache-ttl-expired')
        self.previous(successful_turns=2, ended_epoch=time.time() - 1860,
                      last_request_context={'scope': 'per_request', 'input_tokens': 10000})
        plan_31m_small = self.prepare(Path('turns/t4'))
        self.assertEqual(plan_31m_small['session_action'], 'resume')
        self.assertEqual(plan_31m_small['reason'], 'same-working-unit')
        self.previous(successful_turns=2, ended_epoch=time.time() - 600,
                      last_request_context={'scope': 'per_request', 'input_tokens': 30000})
        plan_10m = self.prepare(Path('turns/t5'))
        self.assertEqual(plan_10m['session_action'], 'resume')
        self.assertEqual(plan_10m['reason'], 'same-working-unit')
        self.write('.lemvo-context-policy.json', {'cache_ttl_sec': 0})
        self.previous(successful_turns=3, ended_epoch=time.time() - 7200)
        self.assertEqual(self.prepare(Path('turns/t6'))['session_action'], 'resume')


    def test_multiline_plain_scalar_quote_roundtrip_and_monotonic_accounting(self):
        import shutil, subprocess, sys
        helper_src = HERE.parent / 'skills/research-orchestrator/templates/autoloop-helper.py'
        if not helper_src.is_file():
            helper_src = HERE / 'autoloop-helper.py'
        Path('research-state.yaml').write_text((
            "campaign_status: ACTIVE\n"
            "project:\n"
            "  status: ACTIVE\n"
            "  objective: Improve Qwen3-VL-8B-Instruct's selective response\n"
            "    across paired images\n"
            "prep:\n"
            "  prep_turns: 2\n"
            "  last_artifact_sha: sha_keep_1\n"
            "  last_informative_observation: Seed-2 baseline: 260/299/221\n"
            "    legs: CV-Bench 86.24%\n"
            "  last_seen_observation: prev\n"
            "total:\n"
            "  total_turns: 4\n"
            "  total_wall_time_min: 10.5\n"
            "  total_tokens_in: 500\n"
            "  total_tokens_out: 80\n"
            "budget:\n"
            "  unit: usd\n"
            "  used: 1.25\n"
            "  total_cap: 10.0\n"
        ), encoding='utf-8')
        fields = work.state_fields()
        self.assertIn("Qwen3-VL-8B-Instruct's", fields['project.objective'])
        self.assertIn('across paired images', fields['project.objective'])
        self.assertIn('legs: CV-Bench 86.24%', fields['prep.last_informative_observation'])

        td = Path('turns/t_mono')
        td.mkdir(parents=True)
        env = dict(os.environ, LEMVO_TURN_DIR=str(td), LEMVO_PROGRESS_RECORD=str(td / 'prog.json'))
        (td / 'prog.json').write_text(json.dumps({'progress': False, 'neutral': False}), encoding='utf-8')
        subprocess.run([sys.executable, str(helper_src), 'prepare'], env=env, check=True, stdout=subprocess.PIPE)
        self.assertTrue((td / '.pre-turn-accounting.json').is_file())

        # Simulate stale state overwrite + colon-rich multiline scalar during turn
        Path('research-state.yaml').write_text((
            "campaign_status: ACTIVE\n"
            "project:\n"
            "  status: ACTIVE\n"
            "prep:\n"
            "  prep_turns: 2\n"
            "  last_artifact_sha: none\n"
            "  last_informative_observation: >-\n"
            "    Harvest: 260/299/221\n"
            "    legs: CV-Bench 86.24%\n"
            "  last_seen_observation: stale unquoted line\n"
            "    orphan_continuation_line\n"
            "total:\n"
            "  total_turns: 1\n"
            "  total_wall_time_min: 1.0\n"
            "  total_tokens_in: 50\n"
            "  total_tokens_out: 10\n"
            "budget:\n"
            "  unit: usd\n"
            "  used: 0.25\n"
            "  total_cap: 10.0\n"
        ), encoding='utf-8')
        (td / 'prog.json').write_text(json.dumps({'progress': True, 'neutral': False}), encoding='utf-8')
        subprocess.run([sys.executable, str(helper_src), 'settle'], env=env, check=True, stdout=subprocess.PIPE)
        subprocess.run([sys.executable, str(helper_src), 'account', '60', '100', '20'], env=env, check=True, stdout=subprocess.PIPE)
        subprocess.run([sys.executable, str(helper_src), 'budget-add', '0.5'], env=env, check=True, stdout=subprocess.PIPE)

        out_text = Path('research-state.yaml').read_text(encoding='utf-8')
        self.assertNotIn('orphan_continuation_line', out_text)
        try:
            import yaml
            parsed = yaml.safe_load(out_text)
            self.assertEqual(parsed['total']['total_turns'], 5)
            self.assertAlmostEqual(parsed['total']['total_wall_time_min'], 11.5)
            self.assertEqual(parsed['total']['total_tokens_in'], 600)
            self.assertEqual(parsed['total']['total_tokens_out'], 100)
            self.assertAlmostEqual(parsed['budget']['used'], 1.75)
            self.assertEqual(parsed['prep']['last_artifact_sha'], 'sha_keep_1')
            self.assertIn('legs: CV-Bench 86.24%', parsed['prep']['last_seen_observation'])
        except ImportError:
            self.assertIn('total_turns: 5', out_text)
            self.assertIn('total_tokens_in: 600', out_text)
            self.assertIn('used: 1.75', out_text)
            self.assertIn('last_artifact_sha: sha_keep_1', out_text)

    def test_glm54_zero_stream_assistant_with_result_fallback_context_observation(self):
        p = self.td / 'engine-stdout.jsonl'
        events = [
            {'type': 'assistant', 'message': {'usage': {'input_tokens': 0, 'output_tokens': 0}}},
            {'type': 'assistant', 'message': {'usage': {'input_tokens': 0, 'output_tokens': 0}}},
            {'type': 'result', 'num_turns': 23, 'usage': {
                'input_tokens': 265861,
                'cache_read_input_tokens': 3566912,
                'cache_creation_input_tokens': 0,
                'output_tokens': 17535,
            }},
        ]
        p.write_text('\n'.join(json.dumps(e) for e in events), encoding='utf-8')
        obs = work.observe_request_context(p)
        self.assertIsNotNone(obs)
        self.assertEqual(obs['scope'], 'per_request')
        self.assertEqual(obs['basis'], 'claude-result-zero-stream-fallback')
        self.assertEqual(obs['input_tokens'], (265861 + 3566912) // 23)

    @unittest.skipIf(os.name == "nt", "requires Linux release symlinks, Bash, and a simulated GPU pool")
    def test_lemvo_run_auto_forward_doctor_and_gpu_pool_sync(self):
        import hashlib, shutil, subprocess, sys
        tpl_dir = HERE.parent / 'skills/research-orchestrator/templates'
        if not (tpl_dir / 'lemvo-run.sh').is_file():
            return
        fake_home = Path(self.tmp.name) / 'fake_home'
        lemvo_home = fake_home / '.lemvo'
        old_tpl = lemvo_home / 'releases/rel-old/templates'
        cur_tpl = lemvo_home / 'releases/rel-cur/templates'
        shutil.copytree(tpl_dir, old_tpl)
        shutil.copytree(tpl_dir, cur_tpl)
        with (old_tpl / 'lemvo-run.sh').open('a', encoding='utf-8') as fh:
            fh.write('\n# old-release-marker\n')
        (lemvo_home / 'current').symlink_to(lemvo_home / 'releases/rel-cur')
        (lemvo_home / 'lemvo-run.sh').symlink_to(lemvo_home / 'current/templates/lemvo-run.sh')
        proj = Path(self.tmp.name) / 'proj_doc'
        proj.mkdir()

        env = dict(os.environ, HOME=str(fake_home), LEMVO_HOME=str(lemvo_home))
        env.pop('LEMVO_AUTO_FORWARDED', None)
        env.pop('LEMVO_PIN_RELEASE', None)
        r_fwd = subprocess.run(
            ['bash', str(old_tpl / 'lemvo-run.sh'), 'doctor', str(proj)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        doc_fwd = json.loads(r_fwd.stdout)
        cur_sha = hashlib.sha256((cur_tpl / 'lemvo-run.sh').read_bytes()).hexdigest()
        self.assertEqual(doc_fwd['sha256'], cur_sha)
        self.assertEqual(Path(doc_fwd['resolved_controller']).resolve(), (cur_tpl / 'lemvo-run.sh').resolve())
        self.assertEqual(doc_fwd['invoked_controller'], str(lemvo_home / 'lemvo-run.sh'))

        env_pin = dict(env, LEMVO_PIN_RELEASE='1')
        r_pin = subprocess.run(
            ['bash', str(old_tpl / 'lemvo-run.sh'), 'doctor', str(proj)],
            env=env_pin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        doc_pin = json.loads(r_pin.stdout)
        old_sha = hashlib.sha256((old_tpl / 'lemvo-run.sh').read_bytes()).hexdigest()
        self.assertEqual(doc_pin['sha256'], old_sha)
        self.assertEqual(Path(doc_pin['resolved_controller']).resolve(), (old_tpl / 'lemvo-run.sh').resolve())

        pool_dir = fake_home / '.local/state/lemvo/gpu-pool'
        pool_dir.mkdir(parents=True)
        pstat = Path('/proc/%d/stat' % os.getpid()).read_text()
        pstart = pstat[pstat.rfind(')') + 2:].split()[19]
        (pool_dir / 'daemon.json').write_text(json.dumps({'pid': os.getpid(), 'start': pstart}), encoding='utf-8')
        # Active external consumer via own_active must prevent idle pause
        (pool_dir / 'status.json').write_text(json.dumps({'held': ['GPU-0'], 'own_active': ['GPU-0'], 'waiting_requests': 0}), encoding='utf-8')
        env_pool = dict(env, LEMVO_GPU_POOL_STATE=str(pool_dir))
        r_busy = subprocess.run(
            [sys.executable, str(cur_tpl / 'runtime-support.py'), 'gpu-pool-sync', 'idle'],
            cwd=str(proj), env=env_pool, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        self.assertNotIn('gpu-pool-auto-paused', r_busy.stdout)
        self.assertFalse((pool_dir / 'stop').exists())
        # Idle pool with held GPUs must auto-pause cleanly
        (pool_dir / 'status.json').write_text(json.dumps({'held': ['GPU-0'], 'own_active': [], 'assigned': [], 'starting': [], 'waiting_requests': 0}), encoding='utf-8')
        r_idle = subprocess.run(
            [sys.executable, str(cur_tpl / 'runtime-support.py'), 'gpu-pool-sync', 'idle'],
            cwd=str(proj), env=env_pool, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        self.assertIn('gpu-pool-auto-paused', r_idle.stdout)
        self.assertTrue((pool_dir / 'stop').is_file())
        self.assertTrue((pool_dir / 'auto-paused.json').is_file())

    def test_resume_open_choice_without_next_task_still_surfaces_recorded_observation(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve writeback behavior\n'
            'research_plan:\n  stage: experiment\n  method_branch: parent-A\n'
            'prep:\n  last_informative_observation: Flush stalls only on writeback\n',
            encoding='utf-8',
        )
        self.previous()
        plan = self.prepare()
        self.assertEqual(plan['session_action'], 'resume')
        prompt = self.output.read_text(encoding='utf-8')
        self.assertIn('Recorded observation (research-state.yaml): Flush stalls only on writeback', prompt)
        self.assertNotIn('treat the inherited next_task as a proposal', prompt)

        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve writeback behavior\n'
            'research_plan:\n  stage: experiment\n  method_branch: parent-A\n'
            'prep:\n  last_informative_observation: none\n',
            encoding='utf-8',
        )
        t2 = Path('turns/t2')
        t2.mkdir(parents=True, exist_ok=True)
        work.prepare(t2, self.input, t2 / 'context-prompt.md', 'codex', '.autoloop-session-id')
        self.assertNotIn('Recorded observation', (t2 / 'context-prompt.md').read_text(encoding='utf-8'))

    def test_live_sibling_without_status_protects_job_but_allows_interpretation(self):
        proc_stat = Path('/proc/%d/stat' % os.getpid())
        if not proc_stat.is_file():
            self.skipTest('requires /proc for live sibling PID check')
        live_start = proc_stat.read_text(encoding='utf-8').rsplit(')', 1)[1].split()[19]
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve accuracy\nresearch_plan:\n  stage: implementation\n',
            encoding='utf-8',
        )
        self.write('.lemvo-last-work-result.json', {
            'status': 'partial',
            'next_task': {'kind': 'experiment', 'objective': 'Harvest A while monitoring live B'},
        })
        Path('a.done').write_text(json.dumps({'status': 'succeeded'}), encoding='utf-8')
        self.write('.lemvo-receipts/job-event-a.json', {
            'name': 'job-a', 'run_id': 'run-a', 'status': 'succeeded',
            'done_file': 'a.done', 'consumed': False,
        })
        job_a = {'name': 'job-a', 'run_id': 'run-a', 'pid': 9999999, 'pid_start': '1', 'done_file': 'a.done'}
        job_b = {'name': 'job-b', 'run_id': 'run-b', 'pid': os.getpid(), 'pid_start': live_start, 'done_file': 'b.done'}
        self.write('.lemvo-jobs.json', [job_a, job_b])

        def _prep(name):
            d = Path('turns/' + name)
            d.mkdir(parents=True, exist_ok=True)
            work.prepare(d, self.input, d / 'context-prompt.md', 'codex', '.autoloop-session-id')
            return d

        # 1) Direct check without .lemvo-job-states.json (uses job-events.classify)
        d1 = _prep('t_direct')
        self.assertIn('previously_suggested_next_task', (d1 / 'context-prompt.md').read_text(encoding='utf-8'))
        self.assertIn('Protect live siblings', (d1 / 'context-prompt.md').read_text(encoding='utf-8'))
        u1 = work.load(d1 / 'work-unit.json')
        self.assertEqual(u1['objective_source'], 'open-evidence-handoff')
        self.assertEqual(u1['previously_suggested_next_task']['suggestion'], 'Harvest A while monitoring live B')

        # 2) Formal reconciliation check with .lemvo-job-states.json
        je_mod = work._load_job_events_module()
        self.assertIsNotNone(je_mod)
        je_mod.reconcile('.lemvo-jobs.json', '.lemvo-job-states.json', '.lemvo-receipts')
        d2 = _prep('t_reconciled')
        self.assertIn('previously_suggested_next_task', (d2 / 'context-prompt.md').read_text(encoding='utf-8'))
        self.assertEqual(work.load('.lemvo-jobs.json'), [job_a, job_b])
        self.assertTrue(proc_stat.is_file())

        # 3) Finishing B removes the parallel caution without changing A's eligibility.
        self.write('.lemvo-jobs.json', [job_a])
        je_mod.reconcile('.lemvo-jobs.json', '.lemvo-job-states.json', '.lemvo-receipts')
        d3 = _prep('t_all_done')
        self.assertIn('previously_suggested_next_task', (d3 / 'context-prompt.md').read_text(encoding='utf-8'))

    def test_planned_next_task_skips_placeholder_next_min_probe_and_supports_constructive_field(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Demo\nprep:\n  next_min_probe: none\n'
            'research_plan:\n  next_action: Run real HallusionBench eval\n',
            encoding='utf-8',
        )
        self.prepare(Path('turns/t_action'))
        u1 = work.load(Path('turns/t_action/work-unit.json'))
        self.assertEqual(u1['objective'], 'Run real HallusionBench eval')
        self.assertEqual(u1['objective_source'], 'research-state.yaml')

        Path('research-state.yaml').write_text(
            'project:\n  objective: Demo\nprep:\n  next_min_probe: null\n'
            'research_plan:\n  next_constructive_experiment: Test layer-16 visual re-anchoring\n',
            encoding='utf-8',
        )
        self.prepare(Path('turns/t_const'))
        u2 = work.load(Path('turns/t_const/work-unit.json'))
        self.assertEqual(u2['objective'], 'Test layer-16 visual re-anchoring')
        self.assertEqual(u2['objective_source'], 'research-state.yaml')

    def test_sandbox_and_plateau_gates_do_not_hijack_confirmation_or_replication_and_strategy_wording(self):
        import subprocess, sys
        tpl_dir = MODULE.parent
        smod = work._load_strategy_module()
        self.assertIsNotNone(smod)
        Path('logs').mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, str(tpl_dir / 'research-strategy.py'), 'portfolio-set', '--root', '.',
             '--slot', 'explore', '--family', 'opd', '--tier', 'T2',
             '--incubation-budget', '3', '--hypothesis', 'OPD synthetic probe'],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        toy_rows = [
            {'exp_id': 'grid8-program-readout-cv', 'family_id': 'grid_fam', 'intervention_tier': 'T2', 'metric': 0.92, 'outcome': 'KEEP'},
            {'exp_id': 'opd-red-circle-v1', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'train_limit': 24, 'updates': 6}, 'intervention_tier': 'T2', 'metric': 0.70, 'outcome': 'KEEP'},
            {'exp_id': 'opd-red-circle-v2', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'train_limit': 24, 'updates': 6}, 'intervention_tier': 'T2', 'metric': 0.71, 'outcome': 'KEEP'},
            {'exp_id': 'opd-cached-spatial-readout-v3', 'family_id': 'opd', 'intervention_tier': 'T2', 'metric': 0.72, 'outcome': 'NULL'},
            {'exp_id': 'opd-dev24-v4', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'n_eval': 24, 'max_steps': 6}, 'intervention_tier': 'T2', 'metric': 0.73, 'outcome': 'NULL'},
            {'exp_id': 'opd-frozen-v5', 'family_id': 'opd', 'config': {'kind': 'frozen_probe', 'n': 32}, 'intervention_tier': 'T2', 'metric': 0.74, 'outcome': 'NULL'},
        ]
        Path('logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in toy_rows) + '\n', encoding='utf-8')
        snap = smod.analyze(Path('.'))
        self.assertTrue(snap['sandbox_graduation_armed'])
        ledger = smod.render_ledger_text(snap)
        self.assertNotIn('[SATURATED_EXPLORE_SLOT: close or replace!]', ledger)
        self.assertIn('[SATURATED_EXPLORE_SLOT: review, revise, or close]', ledger)

        Path('research-state.yaml').write_text(
            'project:\n  objective: Demo\nresearch_plan:\n  stage: confirmation\n  next_action: Run held-out confirmation test\n',
            encoding='utf-8',
        )
        plan_conf = self.prepare(Path('turns/t_conf'))
        self.assertFalse(plan_conf['sandbox_graduation_triggered'])
        self.assertFalse(plan_conf['macro_review_triggered'])
        self.assertNotEqual(work.load(Path('turns/t_conf/work-unit.json'))['kind'], 'macro_review')

        Path('research-state.yaml').write_text(
            'project:\n  objective: Demo\nresearch_plan:\n  stage: exploration\n',
            encoding='utf-8',
        )
        self.write('.lemvo-last-work-result.json', {
            'status': 'partial',
            'next_task': {'kind': 'replication', 'objective': 'Replicate baseline seed 42'},
        })
        plan_rep = self.prepare(Path('turns/t_rep'))
        self.assertFalse(plan_rep['sandbox_graduation_triggered'])
        self.assertFalse(plan_rep['macro_review_triggered'])
        self.assertEqual(work.load(Path('turns/t_rep/work-unit.json'))['kind'], 'replication')

    def test_autoloop_summary_invalidates_stale_template_and_omits_none_observation(self):
        import shutil, subprocess
        tpl_dir = MODULE.parent
        auto_sh = tpl_dir / 'autoloop-reference.sh'
        if os.name == 'nt' or not auto_sh.is_file() or not shutil.which('bash'):
            self.skipTest('requires bash and autoloop-reference.sh')
        proj = Path(self.tmp.name) / 'proj_auto'
        proj.mkdir()
        (proj / '.lemvo-engine').write_text('claude\n', encoding='utf-8')
        (proj / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
        (proj / 'research-state.yaml').write_text(
            'campaign_status: ACTIVE\n'
            'project:\n  status: ACTIVE\n  objective: Improve real VLM reasoning\n'
            'research_plan:\n  stage: implementation\n  version: 3\n'
            '  next_constructive_experiment: Run real benchmark eval\n'
            'prep:\n  prep_turns: 1\n  last_informative_observation: none\n  next_min_probe: none\n'
            'total:\n  total_turns: 2\n  total_wall_time_min: 1.5\n'
            'budget:\n  unit: usd\n  used: 0.1\n  total_cap: null\n',
            encoding='utf-8',
        )
        (proj / '.autoloop-summary.md').write_text(
            '状态摘要（冷启动恢复）：\n'
            '- 计划阶段/版本：stage=implementation plan_version=3\n'
            '- 旧规：n<=64 FakePolicy\n'
            '- 上次有效进展：none\n',
            encoding='utf-8',
        )
        fake = Path(self.tmp.name) / 'fake-claude'
        fake.write_text(
            '#!/usr/bin/env python3\n'
            'import json, sys\n'
            'args = sys.argv[1:]\n'
            'msg = args[args.index("-p") + 1] if "-p" in args else args[-1]\n'
            'with open(".test-calls.jsonl", "a", encoding="utf-8") as fh:\n'
            '    fh.write(json.dumps({"message": msg}, ensure_ascii=False) + "\\n")\n'
            'print(json.dumps({"type": "result", "session_id": "11111111-2222-4333-8444-555555555555", '
            '"is_error": False, "result": "ok", "usage": {"input_tokens": 10, "output_tokens": 2}}))\n',
            encoding='utf-8',
        )
        fake.chmod(0o700)
        env = dict(
            os.environ,
            ENGINE='claude',
            CLAUDE_BIN=str(fake),
            LEMVO_PIN_RELEASE='1',
            LEMVO_HOME=str(Path(self.tmp.name) / 'empty_lemvo'),
            LEMVO_RC_MODE='structured',
            LEMVO_TURN_POLL_SEC='0.03',
        )
        subprocess.run(
            ['bash', str(auto_sh), str(proj)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, check=True, timeout=15,
        )
        summary_txt = (proj / '.autoloop-summary.md').read_text(encoding='utf-8')
        calls = [json.loads(line)['message'] for line in (proj / '.test-calls.jsonl').read_text(encoding='utf-8').splitlines()]
        prompt1 = calls[-1]
        for txt in (summary_txt, prompt1):
            self.assertNotIn('n<=64', txt)
            self.assertNotIn('FakePolicy', txt)
            self.assertNotIn('上次有效进展', txt)
            self.assertIn('Run real benchmark eval', txt)
        self.assertIn('summary_tpl=v2', summary_txt)

        caller = Path(self.tmp.name) / 'caller.md'
        caller.write_text('Custom caller guidance must remain verbatim.', encoding='utf-8')
        subprocess.run(
            ['bash', str(auto_sh), str(proj), str(caller)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, check=True, timeout=15,
        )
        calls2 = [json.loads(line)['message'] for line in (proj / '.test-calls.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertIn('Custom caller guidance must remain verbatim.', calls2[-1])

    def test_v308_partial_dag_handoff_and_on_demand_pi_arbiter(self):
        Path('.lemvo-strategy-policy.json').write_text(json.dumps({'pi_arbiter_mode': 'on_demand'}), encoding='utf-8')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve selective contrast quality and speed\n'
            'research_plan:\n  stage: experiment\n  method_branch: paired-sentence-evidence\n'
            'prep:\n  next_min_probe: Run CLIP margin recalibration on selected39\n',
            encoding='utf-8',
        )
        Path('logs').mkdir(parents=True, exist_ok=True)
        exp_rows = [
            {'exp_id': 'clip_grounding_selected39', 'family_id': 'clip-phrase-grounding', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'NULL 39/39 zero switch'},
            {'exp_id': 'clip_article_lookahead_selected39', 'family_id': 'clip-article-lookahead', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE 39/39 zero switch'},
            {'exp_id': 'clip_continuation_selected39', 'family_id': 'clip-continuation-selector', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.0, 'outcome': 'NULL selected 0 pairs'},
            {'exp_id': 'paired_sentence_selected39_001', 'family_id': 'paired-sentence-evidence', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE 39/39 zero switch'},
            {'exp_id': 'visual_drift_v1_dev', 'family_id': 'selective-drift', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 47.11, 'metrics': {'global_mean_seconds': 7.326, 'selective_mean_seconds': 4.695}, 'outcome': 'PROMISING -35.9% latency'},
        ]
        Path('logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in exp_rows) + '\n', encoding='utf-8')
        # Simulate parallel DAG: one running sibling + one pending unstarted job + one unconsumed receipt
        Path('.lemvo-jobs.json').write_text(json.dumps({
            'jobs': [
                {'job_id': 'sibling_running', 'status': 'running', 'pid': os.getpid()},
                {'job_id': 'downstream_clip_patch', 'status': 'pending'},
            ]
        }), encoding='utf-8')
        Path('.lemvo-receipts').mkdir(parents=True, exist_ok=True)
        Path('.lemvo-receipts/r1.json').write_text(json.dumps({
            'job_id': 'paired_sentence_selected39_001',
            'status': 'succeeded',
            'consumed': False,
        }), encoding='utf-8')

        # Mode B (no PI invocation): scoped summary + branch hold + DAG partial handoff rule
        td_b = Path('turns/t_v308_b')
        plan_b = work.prepare(td_b, self.input, td_b / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        prompt_b = (td_b / 'prompt.md').read_text(encoding='utf-8')
        pkt_b = json.loads(prompt_b.splitlines()[1])
        self.assertIn('previously_suggested_next_task', pkt_b)
        self.assertIn('PARALLEL DAG HANDOFF RULE', prompt_b)
        self.assertIn('SCOPED DECISION EVIDENCE SUMMARY', prompt_b)
        self.assertIn('SHARED HYPOTHESIS BUDGET HOLD', prompt_b)
        self.assertFalse(plan_b['pi_arbiter_invoked'])

        # Mode C (on_demand PI arbiter with mock verdict): invoke once, persist ledger/verdicts, then reuse cache
        mock_verdict = json.dumps({
            'decision': 'DORMANT_AND_PIVOT',
            'target_prediction_id': 'posthoc_continuation_branch_selection',
            'dormant_prediction_ids': ['posthoc_continuation_branch_selection'],
            'preserve_prediction_ids': ['selective_visual_drift_contrast'],
            'approved_next_action': 'Hold selected39 CLIP selector tweaks and proceed to 2-factor drift isolation.',
            'rationale': '4 cross-name variants gave 39/39 zero switch while selective_visual_drift_contrast reduced latency by 35.9%.',
        })
        old_mock = os.environ.get('LEMVO_PI_MOCK_VERDICT_JSON')
        os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = mock_verdict
        try:
            td_c1 = Path('turns/t_v308_c1')
            plan_c1 = work.prepare(td_c1, self.input, td_c1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertTrue(plan_c1['pi_arbiter_invoked'])
            self.assertFalse(plan_c1['pi_arbiter_reused_cached'])
            self.assertEqual(plan_c1['pi_arbiter_decision'], 'DORMANT_AND_PIVOT')
            prompt_c1 = (td_c1 / 'prompt.md').read_text(encoding='utf-8')
            self.assertIn('INDEPENDENT PI ARBITER VERDICT', prompt_c1)
            self.assertTrue(Path('.lemvo-pi-verdicts.jsonl').is_file())
            self.assertTrue(Path('.lemvo-hypothesis-ledger.json').is_file())

            # Second turn with identical evidence must reuse cached verdict without re-calling PI
            td_c2 = Path('turns/t_v308_c2')
            plan_c2 = work.prepare(td_c2, self.input, td_c2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertTrue(plan_c2['pi_arbiter_invoked'])
            self.assertTrue(plan_c2['pi_arbiter_reused_cached'])
            self.assertEqual(len(Path('.lemvo-pi-verdicts.jsonl').read_text(encoding='utf-8').splitlines()), 1)

            # Once td_c1 has actually executed, negative-clause orthogonal follow-ups must NOT re-trigger PI
            # or wipe the working session, and even a dormant-matching follow-up must HOLD without fresh-wipe loop
            # or regressing onto td_c1's already-executed approved_next_action.
            (td_c1 / 'result.json').write_text(json.dumps({'status': 'completed', 'engine_rc': 0}), encoding='utf-8')
            Path('.lemvo-context-state.json').write_text(json.dumps({
                'session_id': 'sid-after-c1', 'engine': 'codex', 'phase': 'experiment',
                'method_branch': 'visual-value-clipping', 'session_turns': 1, 'total_tokens': 1000,
                'created_epoch': time.time(),
            }), encoding='utf-8')
            Path('.autoloop-session-id').write_text('sid-after-c1', encoding='utf-8')
            Path('research-state.yaml').write_text(
                'project:\n  objective: Improve selective contrast quality and speed\n'
                'research_plan:\n  stage: experiment\n  method_branch: visual-value-clipping\n'
                'prep:\n  next_min_probe: Investigate orthogonal grounded coverage and normal continuation; keep posthoc branch selection dormant\n',
                encoding='utf-8',
            )
            td_c3 = Path('turns/t_v308_c3')
            plan_c3 = work.prepare(td_c3, self.input, td_c3 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(plan_c3['pi_arbiter_invoked'])
            self.assertEqual(plan_c3['session_action'], 'resume')

            # Positive dormant proposal after td_c1 executed holds without wiping session fresh or replaying c1 directive
            Path('research-state.yaml').write_text(
                'project:\n  objective: Improve selective contrast quality and speed\n'
                'research_plan:\n  stage: experiment\n  method_branch: paired-sentence-evidence\n'
                'prep:\n  next_min_probe: Run CLIP margin recalibration on selected39\n',
                encoding='utf-8',
            )
            td_c4 = Path('turns/t_v308_c4')
            plan_c4 = work.prepare(td_c4, self.input, td_c4 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertTrue(plan_c4['pi_arbiter_invoked'])
            self.assertTrue(plan_c4['pi_arbiter_reused_cached'])
            self.assertNotEqual(plan_c4['reason'], 'pi-arbiter-pivot')
            wu_c4 = json.loads((td_c4 / 'work-unit.json').read_text(encoding='utf-8'))
            obj_c4 = wu_c4.get('objective') or (wu_c4.get('previously_suggested_next_task') or {}).get('suggestion') or ''
            self.assertIn('PI_DORMANT_HOLD', obj_c4)
            self.assertNotIn('INDEPENDENT_PI_DIRECTIVE', obj_c4)
        finally:
            if old_mock is None:
                os.environ.pop('LEMVO_PI_MOCK_VERDICT_JSON', None)
            else:
                os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = old_mock

    def test_v309_pi_cache_invalidates_stale_wait_inflight_on_receipt_proposal_or_job_clear(self):
        Path('logs').mkdir(parents=True, exist_ok=True)
        exp_rows = [
            {'exp_id': 'clip_g_1', 'family_id': 'clip-phrase-grounding', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'NULL 39/39 zero switch'},
            {'exp_id': 'clip_g_2', 'family_id': 'clip-article-lookahead', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
            {'exp_id': 'clip_g_3', 'family_id': 'clip-continuation-selector', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.0, 'outcome': 'NULL selected 0 pairs'},
            {'exp_id': 'clip_g_4', 'family_id': 'paired-sentence-evidence', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
        ]
        Path('logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in exp_rows) + '\n', encoding='utf-8')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve selective contrast\n'
            'research_plan:\n  stage: experiment\n  method_branch: clip-selector\n'
            'prep:\n  next_min_probe: Run CLIP selector variant 5 while Job A runs\n',
            encoding='utf-8',
        )
        Path('.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'job_A', 'name': 'job_A', 'status': 'running', 'pid': os.getpid()},
        ]), encoding='utf-8')

        old_mock = os.environ.get('LEMVO_PI_MOCK_VERDICT_JSON')
        try:
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'WAIT_INFLIGHT',
                'target_prediction_id': 'posthoc_continuation_branch_selection',
                'dormant_prediction_ids': [],
                'preserve_prediction_ids': [],
                'approved_next_action': 'Wait for Job A to finish.',
                'rationale': 'Job A currently in flight.',
            })
            td1 = Path('turns/t_wait1')
            plan1 = work.prepare(td1, self.input, td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertTrue(plan1['pi_arbiter_invoked'])
            self.assertFalse(plan1['pi_arbiter_reused_cached'])
            self.assertEqual(plan1['pi_arbiter_decision'], 'WAIT_INFLIGHT')

            # GPT counterexample: same evidence_digests, changed proposal, Job A receipt arrives, active jobs cleared -> MUST invalidate!
            Path('research-state.yaml').write_text(
                'project:\n  objective: Improve selective contrast\n'
                'research_plan:\n  stage: experiment\n  method_branch: clip-selector\n'
                'prep:\n  next_min_probe: Pivot away from CLIP selector after Job A result\n',
                encoding='utf-8',
            )
            Path('.lemvo-jobs.json').write_text('[]', encoding='utf-8')
            Path('.lemvo-receipts').mkdir(parents=True, exist_ok=True)
            Path('.lemvo-receipts/job-event-a.json').write_text(json.dumps({
                'name': 'job_A', 'run_id': 'job_A', 'status': 'succeeded', 'consumed': False,
            }), encoding='utf-8')
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'DORMANT_AND_PIVOT',
                'target_prediction_id': 'posthoc_continuation_branch_selection',
                'dormant_prediction_ids': ['posthoc_continuation_branch_selection'],
                'preserve_prediction_ids': [],
                'approved_next_action': 'Mark CLIP selector dormant and pivot after Job A.',
                'rationale': 'Job A completed without breakthrough; active jobs cleared.',
            })
            td2 = Path('turns/t_wait2')
            plan2 = work.prepare(td2, self.input, td2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertTrue(plan2['pi_arbiter_invoked'])
            self.assertFalse(plan2['pi_arbiter_reused_cached'], 'Stale WAIT_INFLIGHT must never be reused after Job A completes')
            self.assertEqual(plan2['pi_arbiter_decision'], 'DORMANT_AND_PIVOT')
            v2 = work.load(td2 / 'pi-verdict.json')
            self.assertEqual(v2['approved_next_action'], 'Mark CLIP selector dormant and pivot after Job A.')
        finally:
            if old_mock is None:
                os.environ.pop('LEMVO_PI_MOCK_VERDICT_JSON', None)
            else:
                os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = old_mock

    def test_v309_opd_milestone_receipt_opens_dag_handoff_while_parent_alive(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve OPD visual reasoning\n'
            'research_plan:\n  stage: experiment\n'
            'prep:\n  next_min_probe: Continue monitoring scale300 batch\n',
            encoding='utf-8',
        )
        Path('.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'scale300-v2', 'name': 'scale300-v2', 'status': 'running', 'pid': os.getpid()},
        ]), encoding='utf-8')
        Path('.lemvo-receipts').mkdir(parents=True, exist_ok=True)
        Path('.lemvo-receipts/ms1.json').write_text(json.dumps({
            'trigger': 'job-milestone',
            'status': 'milestone',
            'name': 'scale300-v2',
            'run_id': 'scale300-v2',
            'producer_alive': True,
            'milestones': [
                {'milestone_id': 'arm1_seed42', 'status': 'completed', 'retracted': False, 'metrics': {'both_correct': 36}},
            ],
            'unstarted_remaining': ['arm3_seed43', 'arm4_seed43'],
            'consumed': False,
        }), encoding='utf-8')
        td = Path('turns/t_opd_ms')
        work.prepare(td, self.input, td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
        prompt_txt = (td / 'prompt.md').read_text(encoding='utf-8')
        pkt = json.loads(prompt_txt.splitlines()[1])
        self.assertIn('previously_suggested_next_task', pkt)
        self.assertIn('DECISION-POINT MILESTONE RULE', prompt_txt)
        self.assertIn('PARALLEL DAG HANDOFF RULE', prompt_txt)

    def test_v3010_pi_cache_full_objective_and_reconciled_terminal_invalidation(self):
        Path('logs').mkdir(parents=True, exist_ok=True)
        Path('.lemvo-strategy-policy.json').write_text(json.dumps({'pi_arbiter_mode': 'always'}), encoding='utf-8')
        Path('logs/experiments.jsonl').write_text('\n'.join([
            json.dumps({'exp_id': 'c1', 'family_id': 'cand-a', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.70, 'outcome': 'NULL'}),
            json.dumps({'exp_id': 'c2', 'family_id': 'cand-a', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.70, 'outcome': 'NULL'}),
        ]) + '\n', encoding='utf-8')
        prefix = 'Evaluate grounded control under fixed protocol on dev benchmark; ' * 8  # > 480 chars
        self.assertGreater(len(prefix), 480)
        obj1 = prefix + 'Action tail: wait for Job A before starting new work.'
        obj2 = prefix + 'Action tail: start independent CPU harvest immediately.'
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve grounded control\n'
            'research_plan:\n  stage: experiment\n  method_branch: cand-a\n'
            'prep:\n  next_min_probe: "' + obj1 + '"\n',
            encoding='utf-8',
        )
        Path('.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'job_A', 'name': 'job_A', 'status': 'running', 'pid': os.getpid()},
        ]), encoding='utf-8')
        old_mock = os.environ.get('LEMVO_PI_MOCK_VERDICT_JSON')
        try:
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'WAIT_INFLIGHT',
                'target_prediction_id': 'cand_a_hypothesis',
                'dormant_prediction_ids': [],
                'preserve_prediction_ids': [],
                'approved_next_action': 'Wait for Job A.',
                'rationale': 'Initial wait verdict.',
            })
            td1 = Path('turns/t_v3010_1')
            p1 = work.prepare(td1, self.input, td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(p1['pi_arbiter_reused_cached'])
            dig1 = work.load(td1 / 'pi-verdict.json')['proposal_digest']

            # Same >480-char prefix, different actionable tail -> cache miss & new decision
            Path('research-state.yaml').write_text(
                'project:\n  objective: Improve grounded control\n'
                'research_plan:\n  stage: experiment\n  method_branch: cand-a\n'
                'prep:\n  next_min_probe: "' + obj2 + '"\n',
                encoding='utf-8',
            )
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'ALLOW_BOUNDED_PROBE',
                'target_prediction_id': 'cand_a_hypothesis',
                'dormant_prediction_ids': [],
                'preserve_prediction_ids': [],
                'approved_next_action': 'Start CPU harvest now.',
                'rationale': 'Tail objective changed.',
            })
            td2 = Path('turns/t_v3010_2')
            p2 = work.prepare(td2, self.input, td2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(p2['pi_arbiter_reused_cached'])
            dig2 = work.load(td2 / 'pi-verdict.json')['proposal_digest']
            self.assertNotEqual(dig1, dig2)
            self.assertEqual(p2['pi_arbiter_decision'], 'ALLOW_BOUNDED_PROBE')

            # Original obj1 + reconciled terminal .lemvo-jobstates.json (with raw running .lemvo-jobs.json retained) clears active_jobs & invalidates WAIT_INFLIGHT
            Path('research-state.yaml').write_text(
                'project:\n  objective: Improve grounded control\n'
                'research_plan:\n  stage: experiment\n  method_branch: cand-a\n'
                'prep:\n  next_min_probe: "' + obj1 + '"\n',
                encoding='utf-8',
            )
            Path('.lemvo-jobs.json').write_text(json.dumps([
                {'run_id': 'job_A', 'name': 'job_A', 'status': 'running', 'pid': 999999},
            ]), encoding='utf-8')
            time.sleep(.02)
            Path('.lemvo-jobstates.json').write_text(json.dumps([
                {'run_id': 'job_A', 'name': 'job_A', 'status': 'completed', 'producer_alive': False},
            ]), encoding='utf-8')
            sig = work._active_jobs_signature([{'run_id': 'job_A', 'name': 'job_A', 'status': 'running', 'pid': 999999}])
            self.assertEqual(sig, [])
            os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = json.dumps({
                'decision': 'DORMANT_AND_PIVOT',
                'target_prediction_id': 'cand_a_hypothesis',
                'dormant_prediction_ids': ['cand_a_hypothesis'],
                'preserve_prediction_ids': [],
                'approved_next_action': 'Job A finished; pivot cleanly.',
                'rationale': 'Reconciled terminal .lemvo-jobstates.json cleared active job.',
            })
            td3 = Path('turns/t_v3010_3')
            p3 = work.prepare(td3, self.input, td3 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=True)
            self.assertFalse(p3['pi_arbiter_reused_cached'])
            self.assertEqual(p3['pi_arbiter_decision'], 'DORMANT_AND_PIVOT')
            self.assertNotEqual(dig1, work.load(td3 / 'pi-verdict.json')['proposal_digest'])
        finally:
            if old_mock is None:
                os.environ.pop('LEMVO_PI_MOCK_VERDICT_JSON', None)
            else:
                os.environ['LEMVO_PI_MOCK_VERDICT_JSON'] = old_mock

    def test_v3011_fresh_jobstates_rejects_mismatched_identity(self):
        job_b = {'run_id': 'B', 'pid': 222, 'pid_start': '20', 'status': 'running'}
        job_a_done = {'run_id': 'A', 'pid': 111, 'pid_start': '10', 'status': 'succeeded', 'producer_alive': False}
        Path('.lemvo-jobs.json').write_text(json.dumps([job_b]), encoding='utf-8')
        time.sleep(.02)
        Path('.lemvo-jobstates.json').write_text(json.dumps([job_a_done]), encoding='utf-8')
        self.assertIsNone(work._load_fresh_jobstates([job_b]))
        sig = work._active_jobs_signature([job_b])
        self.assertTrue(any('B' in row for row in sig))


if __name__ == '__main__':
    unittest.main()
