"""Batch outcomes come from the expected child receipts, never the wrapper alone."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

T = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), str(T / (name + '.py')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


jobs, wait = module('job-events'), module('event-wait')


class BatchOutcomes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.receipts = self.root / '.lemvo-receipts'
        self.children = [dict(run_id=arm, done_file=str(self.root/(arm+'.done.json')),
                              failed_file=str(self.root/(arm+'.failed.json'))) for arm in ('A', 'B', 'C')]
        self.parent = dict(job_id='wave', run_id='wave', source='event-wait',
                           pid=999999999, done_file=str(self.root/'wrapper.done.json'),
                           expected_children=self.children, started_epoch=time.time()-10)
        jobs.atomic(self.parent['done_file'], dict(job_id='wave', rc=0))

    def finish(self, i, failed=False, **kw):
        child = self.children[i]
        doc = dict(run_id=child['run_id'], rc=int(failed))
        doc.update(kw)
        jobs.atomic(child['failed_file' if failed else 'done_file'], doc)

    def read(self):
        row = jobs.classify(self.parent)
        return row['status'], row['result']['batch']

    def test_zero_exit_does_not_hide_three_unlaunched_children(self):
        for i in range(3):
            self.finish(i, failed=True)
        registry = self.root/'.lemvo-jobs.json'
        states = self.root/'.lemvo-jobstates.json'
        jobs.atomic(registry, [self.parent])
        for _ in range(2):
            jobs.reconcile(registry, states, self.receipts)
            row = wait.read(states)[0]
            self.assertEqual(row['status'], 'failed')
            self.assertEqual(row['result']['status'], 'failed')
            self.assertEqual(row['exit_code'], 0)
            self.assertEqual(row['result']['wrapper_status'], 'succeeded')
        paths = list(self.receipts.glob('job-event-*.json'))
        self.assertEqual(len(paths), 1)
        rec = wait.read(paths[0])
        self.assertEqual(rec['result']['batch'], dict(total=3,succeeded=0,failed=['A','B','C'],unverified=[]))

    def test_child_dual_markers_keep_failures_and_reject_ambiguous_success(self):
        child = self.children[0]
        for status, state, expected in [('failed','error','failed'), ('succeeded','failed','unverified'),
                                         ('running','failed','unverified'), ('failed','training','unverified'),
                                         ('complete','done','succeeded')]:
            jobs.atomic(child['done_file'], dict(run_id='A', status=status, state=state))
            self.assertEqual(jobs._child_state(child, self.parent['started_epoch']), expected)

    def test_partial_and_corrected_batch_retains_completed_siblings(self):
        self.finish(0)
        self.finish(1, failed=True)
        self.assertEqual(self.read(), ('failed', dict(total=3, succeeded=1, failed=['B'], unverified=['C'])))
        row = jobs.classify(self.parent)
        jobs.publish([row], self.receipts)
        self.finish(2)
        self.finish(1)
        self.assertEqual(self.read()[1]['unverified'], ['B'])  # conflicting markers
        Path(self.children[1]['failed_file']).unlink()
        row = jobs.classify(self.parent)
        self.assertEqual(row['status'], 'succeeded')
        jobs.publish([row], self.receipts)
        newest = [wait.read(f) for f in self.receipts.glob('job-event-*.json') if not wait.read(f)['consumed']]
        self.assertEqual(len(newest), 1)
        self.assertEqual(newest[0]['result']['batch']['succeeded'], 3)
        self.assertIn('supersedes_event_key', newest[0])

    def test_failed_children_reach_the_worker_without_becoming_measurements(self):
        self.finish(0)
        self.finish(1, failed=True)
        rec = dict(jobs.classify(self.parent), trigger='job-terminal')
        work = module('work-unit')
        delivery = work._delivery_evidence(self.root, [rec], ledger_rows=[])
        self.assertFalse(delivery['rows'])
        shown = json.loads(work._receipt_preview(delivery['receipts']))[0]
        self.assertEqual(shown['children']['failed'], ['B'])
        self.assertEqual(shown['children']['unverified'], ['C'])
        self.assertEqual(shown['children']['succeeded'], 1)
        self.assertIn('read_full', shown)

    def test_missing_stale_or_ambiguous_markers_never_prove_success(self):
        self.finish(1)
        self.finish(2, status='completed')
        self.children[0]['attempt_id'] = 'new'
        path = self.children[0]['done_file']
        for obj in (dict(run_id='A', rc=0, attempt_id='old'), dict(run_id='A', rc=0),
                    dict(run_id='B', rc=0, attempt_id='new'), dict(run_id='A', attempt_id='new'),
                    dict(run_id='A', rc=0, status='running', attempt_id='new'),
                    dict(run_id='A', rc=0, evaluation_pending=True, attempt_id='new'),
                    dict(run_id='A', rc=1, status='succeeded', attempt_id='new'),
                    dict(run_id='A', rc=0, exit_code=1, attempt_id='new'), '{"run_id":'):
            jobs.atomic(path, obj)
            self.assertEqual(self.read()[0], 'failed', obj)
        self.finish(0, attempt_id='new')
        os.utime(path, (1, 1))
        self.assertEqual(self.read()[1]['unverified'], ['A'])
        self.finish(0, attempt_id='new')
        self.assertEqual(self.read()[0], 'succeeded')
        jobs.atomic(self.parent['done_file'], dict(rc=3))
        self.assertEqual(self.read()[0], 'failed')

    def test_ordinary_wrapper_and_live_incomplete_batch(self):
        job = dict(self.parent)
        job.pop('expected_children')
        self.assertEqual(jobs.classify(job)['status'], 'succeeded')
        with mock.patch.object(jobs, '_alive_identity', return_value=True):
            self.assertEqual(jobs.classify(self.parent)['status'], 'running')
        self.assertEqual(jobs.classify(dict(self.parent,expected_children=[]))['status'], 'failed')

    def test_bare_wrapper_exit_is_not_scientific_evidence(self):
        job = dict(self.parent)
        job.pop('expected_children')
        jobs.atomic(job['done_file'], dict(job_id='wave', rc=0, elapsed_s=21, log_path='run.log'))
        receipt = dict(jobs.classify(job), trigger='job-terminal')
        work = module('work-unit')
        self.assertTrue(work._process_only(receipt))
        self.assertFalse(work._receipt_rows(receipt))
        self.assertFalse(work._research_view(False, False, False, [receipt], {}, {})['new_evidence'])
        self.assertEqual(json.loads(work._receipt_preview([receipt]))[0]['status'], 'process_exit_only')
        jobs.atomic(job['done_file'], dict(job_id='wave', rc=0, metrics=dict(accuracy=.8)))
        self.assertFalse(work._process_only(dict(jobs.classify(job), trigger='job-terminal')))
        jobs.atomic(job['done_file'], dict(job_id='wave', rc=1))
        self.assertEqual(jobs.classify(job)['status'], 'failed')

    def test_registration_snapshot_and_native_controller_agree(self):
        runtime = wait.Runtime(self.root)
        path = self.root/'children.json'
        def register():
            return runtime.register(self.parent['pid'], job_id='wave', done=[self.parent['done_file']],
                                    children=str(path))
        with mock.patch.object(runtime, 'identity', return_value=dict(uid=7, start='1', state='S')), \
                mock.patch.object(runtime, 'ancestors', return_value=set()), \
                mock.patch.object(os, 'getuid', return_value=7, create=True):
            for bad in ([], self.children[:1]*2, [dict(run_id='bad', done_file='../outside')]):
                jobs.atomic(path, bad)
                with self.assertRaises(ValueError):
                    register()
            jobs.atomic(path, self.children)
            job = register()
            jobs.atomic(path, self.children[:1])
            with self.assertRaises(ValueError):
                register()
        self.assertEqual(wait.read(self.root/'.lemvo-jobs.json')[0]['expected_children'], self.children)
        (self.root/'.lemvo-jobs.json').unlink()
        jobs.sync_runtime_event_jobs(self.root/'.lemvo-jobs.json')
        self.assertEqual(wait.read(self.root/'.lemvo-jobs.json')[0]['expected_children'], self.children)
        self.finish(0)
        self.finish(1, failed=True)
        self.finish(2)
        self.assertEqual(runtime.event(job)['state'], 'failed')
        self.assertEqual(runtime._wait_event(job)['batch']['failed'], ['B'])


if __name__ == '__main__':
    unittest.main()
