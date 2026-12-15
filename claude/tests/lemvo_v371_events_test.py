"""Wall-clock job settlement and explicit mid-turn acknowledgements. No live jobs."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch


ROOT = Path(os.environ.get('LEMVO_RUNTIME_TEMPLATES', str(
    Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates')))
SPEC = importlib.util.spec_from_file_location('events371', str(ROOT / 'job-events.py'))
events = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(events)


class TerminalEvents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = self.root / '.lemvo-jobs.json'
        self.states = self.root / 'states.json'
        self.receipts = self.root / '.lemvo-receipts'
        self.td = self.root / 'turn'
        self.marker = self.root / 'done.json'
        self.job = dict(run_id='run1', pid=99999999, pid_start='1', name='wrapper',
                        done_file=str(self.marker), accept_cached_markers=True)
        self.start = time.time()
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('LEMVO_EXIT_GRACE_SEC', None)
        events.atomic(self.jobs, [self.job])

    def poll(self, elapsed=0):
        with patch.object(events.time, 'time', return_value=self.start + elapsed):
            return events.reconcile(self.jobs, self.states, self.receipts)

    def records(self):
        return sorted((events.load(p) for p in self.receipts.glob('job-event-*.json')),
                      key=lambda r: r.get('terminal_revision', 0))

    def result(self, acc=0, **kwargs):
        events.atomic(self.marker, dict({'status': 'succeeded', 'metrics': {'acc': acc}}, **kwargs))

    def acknowledge(self, *keys, **kwargs):
        events.atomic(self.td / 'work-result.json',
                      dict(status=kwargs.get('status', 'completed'), handled_events=list(keys)))
        return events.confirm_observed(self.td, self.receipts)

    def test_wall_time_survives_restart_not_poll_count(self):
        for elapsed in [0, 0, .001, 1, 2, 5, 10, 17, 19.99]:
            self.assertEqual(self.poll(elapsed), 'PENDING wrapper')
            state = events.load(self.states)[0]
            self.assertEqual(state['status'], 'exit_pending')
            self.assertFalse(state['producer_alive'])
            self.assertEqual(state['first_exit_epoch'], self.start)
            self.assertFalse(self.records())
            self.states.unlink()
        self.assertEqual(self.poll(20), 'ENDED')
        self.assertEqual(self.poll(200), 'ENDED')
        self.assertEqual([r['status'] for r in self.records()], ['ended'])

    def test_wrapper_delay_partial_json_sibling_and_missing_marker_after_success(self):
        sibling = self.root / 'fail.json'
        events.atomic(sibling, {'status': 'failed', 'exit_code': 137})
        events.atomic(self.jobs, [self.job, dict(self.job, run_id='run2', done_file=str(sibling))])
        self.assertEqual(self.poll(), 'EVENTS')
        self.assertEqual([r['status'] for r in self.records()], ['failed'])
        events.atomic(self.jobs, [self.job])
        self.marker.write_text('{"metrics":', encoding='utf-8')
        self.assertEqual(self.poll(9), 'EVENTS')
        self.result()
        self.assertEqual(self.poll(9.1), 'DONE')
        events.atomic(self.jobs, [dict(self.job, name='renamed')])
        self.result(notes='new description')
        self.poll(10)
        self.marker.unlink()
        self.assertEqual(self.poll(326.1), 'DONE')
        self.assertEqual(sorted(r['status'] for r in self.records()), ['failed', 'succeeded'])

    def test_no_grace_for_pid_only_or_explicit_failure(self):
        events.atomic(self.jobs, [dict(self.job, done_file=None)])
        self.assertEqual(self.poll(), 'ENDED')
        events.atomic(self.jobs, [dict(self.job, run_id='run2')])
        self.result(status='failed', exit_code=1)
        self.assertEqual(self.poll(), 'ENDED')
        self.assertEqual(sorted(r['status'] for r in self.records()), ['ended', 'failed'])

    def test_success_exit_backfill_keeps_key_until_real_correction_or_failure(self):
        self.result(.6, exp_id='A')
        self.poll()
        key = self.records()[0]['event_key']
        self.assertEqual(self.acknowledge(key), 1)
        self.result(.6, exp_id='A', exit_code=0)
        self.assertEqual(events.terminal_keys([events.classify(self.job)], self.receipts), [key])
        self.poll(317)
        self.assertEqual([r['event_key'] for r in self.records()], [key])
        self.assertFalse(events.pending(self.receipts))
        self.result(.65, exp_id='A', exit_code=0)
        self.poll(318)
        self.assertTrue(events.pending(self.receipts))
        self.assertEqual(self.acknowledge(self.records()[-1]['event_key']), 1)
        self.result(.65, exp_id='A', exit_code=1)
        self.poll(319)
        self.assertEqual([r['status'] for r in self.records()], ['succeeded', 'succeeded', 'failed'])
        self.assertTrue(events.pending(self.receipts))

    def test_pre_upgrade_exit_hash_retains_original_delivery_key(self):
        self.result(.6, exit_code=0)
        old = events.classify(self.job)
        digest = events._ev.digest([events.terminal_identity(old), 'succeeded', 0,
                                    {'exit_code': 0}, {'acc': .6}])
        old.update(trigger='job-terminal', terminal_revision=1, terminal_content=digest,
                   event_key=digest, consumed=True)
        events.atomic(self.receipts / ('job-event-' + digest + '.json'), old)
        self.poll()
        self.result(.6)
        self.poll()
        self.assertEqual(events.terminal_keys([events.classify(self.job)], self.receipts), [digest])
        self.assertEqual(len(self.records()), 1)
        self.assertFalse(events.pending(self.receipts))

    def test_real_marker_preserves_comparison_and_job_links_across_rotation(self):
        job = dict(self.job, comparison_group='ab', depends_on=['B'], method_branch='m')
        events.atomic(self.jobs, [job])
        self.poll()
        self.poll(21)
        self.jobs.unlink()
        data = dict(status='succeeded', exp_id='A', metrics={'acc': .6, 'cost': 7},
                    metric_name='acc', seed=3, n=50, eval_contract='v1', split='dev',
                    observation_uid='o-a', run_uid='r-a', attempt_uid='a-1', arm_id='a',
                    baseline_observation_uid='o-b', baseline_exp_id='B', baseline_revision=2,
                    comparator_arm_id='b', family_id='f', branch='branch-A',
                    effective_config={'n_eval': 50, 'internal_path': '/not/needed'})
        events.atomic(self.marker, data)
        self.poll(25)
        rec = self.records()[-1]
        self.assertEqual(rec['status'], 'succeeded')
        self.assertEqual(rec['metrics'], data['metrics'])
        for k in ('comparison_group', 'depends_on', 'method_branch'):
            self.assertEqual(rec[k], job[k])
        for k in ('family_id', 'branch'):
            self.assertEqual(rec[k], data[k])
        for k in ('metric_name', 'seed', 'n', 'eval_contract', 'split', 'observation_uid',
                  'run_uid', 'attempt_uid', 'arm_id', 'baseline_observation_uid',
                  'baseline_exp_id', 'baseline_revision', 'comparator_arm_id'):
            self.assertEqual(rec['result'][k], data[k])
        self.assertEqual(rec['result']['effective_config'], {'n_eval': 50})

    def test_existing_event_metadata_upgrades_once_then_tracks_real_changes(self):
        self.result(.6, exp_id='A', metric_name='acc', baseline_exp_id='B',
                    n=50, observation_uid='o-a', exit_code=0)
        old = events.classify(self.job)
        for k in ('n', 'baseline_exp_id', 'observation_uid'):
            old['result'].pop(k)
        old.update(trigger='job-terminal', schema_version=3, terminal_revision=1,
                   event_key='prior-key', consumed=True)
        events.atomic(self.receipts / 'job-event-prior-key.json', old)
        self.assertEqual(events.terminal_keys([events.classify(self.job)], self.receipts), ['prior-key'])
        self.poll()
        rec, = self.records()
        self.assertTrue(rec['consumed'])
        self.assertEqual(rec['event_key'], 'prior-key')
        self.assertEqual(rec['result']['n'], 50)
        self.result(.6, exp_id='A', metric_name='acc', baseline_exp_id='B',
                    n=1000, observation_uid='o-a')
        self.poll(2)
        self.assertEqual([r['consumed'] for r in self.records()], [True, False])
        self.assertEqual(self.records()[-1]['result']['n'], 1000)

    def test_legacy_correction_is_delivered_when_score_or_revision_differs(self):
        self.result(.6, exp_id='A', metric_name='acc')
        old = events.classify(self.job)
        old.update(trigger='job-terminal', schema_version=3, terminal_revision=1,
                   event_key='prior', consumed=True)
        events.atomic(self.receipts / 'job-event-prior.json', old)
        self.result(.3, exp_id='A', metric_name='acc', baseline_exp_id='B', revision=2)
        self.poll()
        self.assertEqual([r['consumed'] for r in self.records()], [True, False])
        self.assertEqual(self.records()[-1]['metrics']['acc'], .3)

    def test_producer_success_keeps_invalid_or_partial_evaluation_out_of_comparison(self):
        self.result(.3, evaluation_pending=True)
        self.poll()
        self.assertTrue(self.records()[-1]['result']['evaluation_pending'])
        self.result(.3)
        self.poll(1)
        self.assertNotIn('evaluation_pending', self.records()[-1]['result'])
        self.result(.3, withdrawn=True)
        self.poll(2)
        self.assertTrue(self.records()[-1]['result']['invalidated'])
        events.atomic(self.marker, dict(status='succeeded', retracts=['old-exp']))
        self.poll(3)
        self.assertEqual(self.records()[-1]['result']['retracts'], ['old-exp'])

    def test_milestone_file_and_registry_preserve_dependency_scope(self):
        path = self.root / 'measure.json'
        job = dict(self.job, stage_done_files={'measure': str(path)}, method_branch='m',
                   branch='B', depends_on=['A'], family_id='f')
        events.atomic(self.jobs, [job])
        data = dict(status='completed', exp_id='candidate', comparison_group='ab',
                    observation_uid='o1', baseline_exp_id='base', eval_contract='v1',
                    metric_name='acc', n=50, split='dev', metrics={'acc': .6, 'cost': 7})
        events.atomic(path, data)
        self.poll()
        rec, = [events.load(p) for p in self.receipts.glob('job-milestone-*.json')]
        for k in ('method_branch', 'branch', 'depends_on', 'family_id'):
            self.assertEqual(rec[k], job[k])
        self.assertEqual(rec['comparison_group'], data['comparison_group'])
        item, = rec['milestones']
        for k in ('observation_uid', 'exp_id', 'baseline_exp_id', 'n', 'metrics',
                  'eval_contract', 'metric_name', 'comparison_group'):
            self.assertEqual(item[k], data[k])

    def test_runtime_job_projection_clears_prior_branch_on_new_attempt(self):
        mirrored = dict(job_id='x', pid=11, start='12', branch='A', depends_on=['B'])
        row = events._lc.apply_runtime_job_fields({}, mirrored, 'runtime-events-sync')
        self.assertEqual(row['branch'], 'A')
        self.assertEqual(row['depends_on'], ['B'])
        updated = events._lc.apply_runtime_job_fields(row, dict(job_id='x', pid=11, start='13'),
                                                      'runtime-events-sync')
        self.assertNotIn('branch', updated)
        self.assertNotIn('depends_on', updated)

    def test_milestone_upgrade_does_not_reissue_unchanged_score(self):
        path = self.root / 'measure.json'
        job = dict(self.job, stage_done_files={'measure': str(path)})
        events.atomic(self.jobs, [job])
        data = dict(status='completed', exp_id='candidate', split='dev', metric_name='acc',
                    observation_uid='o1', n=50, metrics={'acc': .6})
        events.atomic(path, data)
        item, = events.extract_milestones(job, {}, self.root)[0]
        old = {k: item.get(k) for k in ('milestone_id', 'attempt', 'status', 'retracted',
                                         'result_path', 'condition', 'split', 'metrics')}
        events.atomic(self.root / '.lemvo-milestone-state.json',
                      {'run1': {'measure': {'fp': events._ev.digest(old), 'rev': 2}}})
        self.poll()
        self.assertFalse(list(self.receipts.glob('job-milestone-*.json')))
        events.atomic(path, dict(data, n=1000))
        self.poll(1)
        receipt, = [events.load(p) for p in self.receipts.glob('job-milestone-*.json')]
        self.assertEqual(receipt['milestones'][0]['revision'], 3)
        self.assertEqual(receipt['milestones'][0]['n'], 1000)

    def test_bare_success_cannot_replace_prior_measurement(self):
        self.result(.75)
        self.poll()
        self.marker.write_text('ok', encoding='utf8')
        self.assertEqual(self.poll(317), 'DONE')
        self.assertEqual([r['metrics'] for r in self.records()], [{'acc': .75}])
        self.assertEqual(events.terminal_keys([events.classify(self.job)], self.receipts), [None])
        self.assertTrue(events.pending(self.receipts))

    def test_late_result_after_journal_rotation_supersedes_weak_exit(self):
        self.poll()
        self.assertEqual(self.poll(21), 'ENDED')
        self.jobs.rename(self.root / 'archived-jobs.json')
        self.result(.83)
        self.assertEqual(self.poll(200), 'EVENTS')
        old, new = self.records()
        self.assertTrue(old['consumed'])
        self.assertEqual(new['status'], 'succeeded')
        self.assertFalse(new['consumed'])
        self.assertEqual(new['supersedes_event_key'], old['event_key'])
        self.poll(210)
        self.assertEqual(len(self.records()), 2)

    def test_legacy_success_survives_exit(self):
        self.result(0)
        old = events.classify(self.job)
        old.update(trigger='job-terminal', event_key='v370', consumed=True)
        events.atomic(self.receipts / 'job-event-v370.json', old)
        self.marker.unlink()
        self.assertEqual(self.poll(), 'DONE')
        self.assertEqual(len(self.records()), 1)
        self.assertFalse(events.pending(self.receipts))

    def test_archived_legacy_exit_coalesces_only_same_attempt(self):
        self.jobs.unlink()
        for key, status, pid in [('s', 'succeeded', 111), ('e', 'ended', 111), ('r', 'ended', 222)]:
            events.atomic(self.receipts / ('job-event-' + key + '.json'),
                          dict(self.job, trigger='job-terminal', event_key=key,
                               consumed=key == 's', pid=pid, status=status))
        self.assertEqual(self.poll(), 'EVENTS')
        self.assertEqual({r['event_key'] for r in self.records() if not r['consumed']}, {'r'})
        self.assertEqual({r['event_key'] for r in events.current_history(self.records())}, {'r', 's'})

    def test_corrections_retractions_and_reinstatement_are_distinct(self):
        for kwargs in [{'acc': 0}, {'acc': 1}, {'acc': 0}, {'retracted': True}, {'acc': 0}]:
            self.result(**kwargs)
            self.poll()
            self.poll()
        records = self.records()
        self.assertEqual([r['terminal_revision'] for r in records], [1, 2, 3, 4, 5])
        self.assertEqual(len({r['event_key'] for r in records}), 5)
        self.assertTrue(records[3]['result']['retracted'])
        self.assertEqual(records[-1]['status'], 'succeeded')
        ledger = self.root / '.lemvo-jobs-history.jsonl'
        history = [json.loads(line) for line in ledger.read_text(encoding='utf8').splitlines()]
        self.assertEqual([r['terminal_revision'] for r in events.current_history(history)], [5])

    def test_retries_arms_and_wrong_attempt(self):
        self.result(attempt_uid='prev')
        events.atomic(self.jobs, [dict(self.job, attempt_uid='new')])
        self.assertEqual(self.poll(), 'PENDING wrapper')
        self.result()
        for attempt, arm in [('new', 'a'), ('new', 'b'), ('retry', 'a')]:
            events.atomic(self.jobs, [dict(self.job, attempt_uid=attempt, arm_id=arm)])
            self.assertEqual(self.poll(), 'DONE')
        self.assertEqual(len(self.records()), 3)

    def test_observed_does_not_ack_without_successful_explicit_commit(self):
        self.result()
        key = events.observe_in_turn(self.td, self.job)
        self.assertEqual(self.acknowledge(), 0)
        self.assertEqual(self.acknowledge('fake'), 0)
        self.assertEqual(self.acknowledge(key, status='failed'), 0)
        self.assertEqual(self.records(), [])
        self.jobs.unlink()
        self.assertEqual(self.acknowledge(key), 1)
        self.assertEqual(self.acknowledge(key), 0)
        self.assertFalse(events.pending(self.receipts))
        events.atomic(self.jobs, [self.job])
        self.assertEqual(self.poll(), 'DONE')
        self.assertFalse(events.pending(self.receipts))
        self.result(1)
        self.poll()
        self.assertEqual(self.acknowledge(key), 0)
        self.assertEqual([r['consumed'] for r in self.records()], [True, False])

    def test_current_job_confirmation_and_stale_key_without_proof(self):
        self.result()
        key = events.event_key(events.classify(self.job))
        self.result(.5)
        self.assertEqual(self.acknowledge(key), 0)
        self.assertEqual(self.acknowledge(events.event_key(events.classify(self.job))), 1)
        self.result(.8)
        self.assertEqual(self.acknowledge(events.terminal_keys([events.classify(self.job)], self.receipts)[0]), 1)
        self.poll()
        self.assertEqual([r['consumed'] for r in self.records()], [True, True])

    def test_a_b_a_old_commit_replay_cannot_consume_reinstatement(self):
        self.result()
        first = events.observe_in_turn(self.td, self.job, self.receipts)
        self.assertEqual(self.acknowledge(first), 1)
        self.result(1)
        self.poll()
        self.result()
        keys = events.terminal_keys([events.classify(self.job)], self.receipts)
        self.assertNotEqual(keys[0], first)
        self.poll()
        self.assertEqual(self.records()[-1]['event_key'], keys[0])
        self.assertEqual(self.acknowledge(first), 0)
        self.assertFalse(self.records()[-1]['consumed'])
        self.assertEqual(self.acknowledge(keys[0]), 1)

    def test_event_registration_reusing_job_id_for_new_process(self):
        events.atomic(self.jobs, [dict(self.job, job_id='same')])
        self.result()
        self.poll()
        self.jobs.unlink()
        path = self.root / '.runtime-events/jobs.json'
        events.atomic(path, [dict(job_id='same', pid=99999999, start='1')])
        self.assertFalse(events.sync_runtime_event_jobs(self.jobs, self.receipts))
        events.atomic(path, [dict(job_id='same', pid=99999999, start='2')])
        self.assertTrue(events.sync_runtime_event_jobs(self.jobs, self.receipts))
        self.assertEqual(str(events.load(self.jobs)[0]['pid_start']), '2')

    def test_automatic_label_is_not_marker_run_but_attempt_still_binds(self):
        label = 'registered-99999999-1'
        j = dict(self.job, job_id=label, run_id=label, source='event-wait', attempt_id='try1')
        for status in ('succeeded', 'failed'):
            row = dict(run_id='actual-run', pid=j['pid'], pid_start='1', attempt_id='try1', status=status)
            events.atomic(self.marker, row)
            self.assertEqual(events.classify(j)['status'], status)
            for wrong in (dict(j, auto_job_id=False), dict(j, run_id='another-run'),
                          dict(j, attempt_id='try2'), dict(j, pid_start='2')):
                self.assertNotIn(events.classify(wrong)['status'], ('succeeded', 'failed'))

    def test_distinct_result_and_marker_metrics_corrections(self):
        aux = self.root / 'sidecar.json'
        events.atomic(self.jobs, [dict(self.job, result_file=str(aux))])
        events.atomic(self.marker, dict(status='succeeded', metrics=dict(loss=1)))
        for idx, (acc, loss) in enumerate(((.7, 1), (.8, 1), (.8, 2), (.8, 3))):
            events.atomic(aux, dict(status='done', metrics=dict(acc=acc, loss=loss)))
            self.poll(idx)
            last = self.records()[-1]
            self.assertEqual(len(self.records()), idx + 1)
            self.assertEqual(last['metrics']['acc'], acc)
            events.atomic(aux, dict(status='completed', metrics=dict(acc=acc, loss=loss, heartbeat=idx)))
            self.poll(idx)
            self.assertEqual(len(self.records()), idx + 1)

    @unittest.skipUnless(os.name == 'posix', 'native event owner requires flock')
    def test_legacy_distinct_job_id_survives_owner_change(self):
        native = events._lc.load_sibling(str(ROOT / 'job-events.py'), 'native-event-owner.py')
        owner = native.Owner(self.root)
        job = dict(self.job, job_id='job1')
        events.atomic(self.jobs, [job])
        self.result()
        with patch.object(native, 'identity', return_value=dict(pid=job['pid'], state='S',
                                                               start='1', uid=os.getuid())):
            mirror = owner._to_job_event_entry(owner.jobs()[0])
        self.assertEqual(mirror['job_id'], 'job1')
        self.assertEqual(events.event_key(events.classify(mirror)), events.event_key(events.classify(job)))

    def test_registration_binds_only_scoped_ids_and_preserves_them(self):
        runtime = events._lc.load_sibling(str(ROOT / 'job-events.py'), 'event-wait.py').Runtime(self.root)
        fake = dict(start='987', state='R', uid=123)
        with patch.object(runtime, 'identity', return_value=fake), patch.object(
                runtime, 'ancestors', return_value=set()), patch.object(os, 'getuid', create=True,
                return_value=123), patch.dict(os.environ, LEMVO_JOB_ID='one', LEMVO_JOB_PID='',
                                              LEMVO_RUN_UID='r1', LEMVO_ATTEMPT_UID='a1'):
            one = runtime.register(4444, job_id='one', project_uid='project')
            two = runtime.register(5555, job_id='two')
            self.assertEqual(one['attempt_uid'], 'a1')
            self.assertNotIn('run_uid', two)
            self.assertNotIn('attempt_uid', two)
            os.environ['LEMVO_ATTEMPT_UID'] = 'should-not-be-used'
            same = runtime.register(4444, job_id='one')
            self.assertEqual(same['attempt_uid'], 'a1')
            self.assertEqual(same['project_uid'], 'project')
            with self.assertRaises(ValueError):
                runtime.register(4444, job_id='one', attempt_uid='rebound')
        mirror = next(j for j in events.load(self.jobs) if j.get('job_id') == 'one')
        self.assertEqual(events.terminal_identity(events.classify(mirror)),
                         events.terminal_identity(events.classify(dict(one, pid_start=one['start']))))


if __name__ == '__main__':
    unittest.main()
