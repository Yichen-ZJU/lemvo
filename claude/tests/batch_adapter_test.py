"""Paired CPU handoff from frozen shards. Tests never dispatch a model or job."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import v382_continuity_test as h

jd, je = h.load('job-delivery'), h.load('job-events')


class PairedDelivery(unittest.TestCase):
    prepare = h.Continuity.prepare

    def setUp(self):
        h.Continuity.setUp(self)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        os.environ.update(HOME=home.name, USERPROFILE=home.name)
        (self.root / 'results').mkdir()
        self.src = dict(job_id='paired', run_id='r', run_uid='r1', attempt_uid='a1',
                        project_uid=h.ev.ensure_project_uid(self.root), input_version='v3')
        self.job = dict(self.src, name='paired', pid=99999999, pid_start='3',
                        producer_alive=False, exit_code=0)
        self.scope = jd._scope(self.root)
        self.ids = ['sample-%d' % i for i in range(6)]
        self.pairs = [dict(id=label, candidate=int(i % 3 == 0), baseline=int(i % 3 != 1))
                      for i, label in enumerate(self.ids)]
        self.paths = ['results/a.json', 'results/b.json']
        self.docs = [dict(self.src, status='completed', pairs=self.pairs[i::2])
                     for i in range(2)]
        for name, row in zip(self.paths, self.docs):
            h.put(name, row)
        self.jobs = self.root/'.lemvo-jobs.json'
        self.receipts = self.root/'.lemvo-receipts'

    def shards(self):
        return {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in self.paths}

    def enqueue(self, job=None, shards=None, **kw):
        params = dict(scope=self.scope, allow=lambda: True, expected_ids=self.ids,
                      exp_id='joint', eval_contract='heldout', split='dev', metric_name='accuracy')
        params.update(kw)
        entry = job or self.job
        uid = jd.queue_paired(self.root, entry, self.shards() if shards is None else shards, **params)
        h.put(self.jobs, [dict(entry, delivery_uid=uid)])
        return uid

    def drain(self, native=False):
        return jd.drain(self.root, lambda: True, native=native)

    def records(self):
        return [je.load(p) for p in self.receipts.glob('job-*.json')]

    def test_post_exit_without_pid_reaches_work_unit(self):
        callback = je.PairedHandoff(self.root, self.src, allow=lambda: True, outputs=self.paths,
                                    expected_ids=self.ids, exp_id='joint', eval_contract='heldout',
                                    split='dev', metric_name='accuracy')
        uid = callback.finish(exit_code=0, shards=self.shards())
        self.assertEqual(self.drain(), 1)
        rec, = self.records()
        self.assertEqual(rec['batch_uid'], uid)
        self.assertTrue(jd.verified_terminal(self.root, rec))
        for edit in (dict(attempt_uid='other'), dict(pid=17), dict(pid=17, pid_start='3')):
            self.assertFalse(jd.verified_terminal(self.root, dict(rec, **edit)))
        td, _, prompt = self.prepare('postexit')
        task = h.w.load(td/'work-unit.json')
        self.assertIn('already logged', prompt)
        self.assertEqual(task['delivered_receipts'][0]['delivery_state'], 'committed')
        self.assertIn('0.333333', json.dumps(h.w.load(td/'receipt-index.json')))

    def test_two_shards_to_work_unit_negative_effect_and_ack(self):
        # The project produced two files, then exited. Never import its code.
        Path('statistics.py').write_text('raise RuntimeError("untrusted")')
        Path('research-brief.py').write_text('raise RuntimeError("untrusted")')
        uid = self.enqueue()
        self.assertEqual(je.reconcile(self.jobs, 'states.json', self.receipts), 'PENDING paired')
        self.assertFalse(jd.committed_rows(self.root))
        self.assertFalse(self.records())
        Path('.lemvo-paused').touch()
        with mock.patch.object(jd, '_paired_observation', side_effect=AssertionError):
            self.assertEqual(self.drain(), 0)
        Path('.lemvo-paused').unlink()
        self.assertEqual(self.drain(), 1)
        rec, = self.records()
        self.assertEqual(rec['status'], 'succeeded')
        self.assertEqual(rec['batch_uid'], uid)
        self.assertNotIn('metric', rec)
        row, = jd.committed_rows(self.root)
        self.assertNotIn('sample-', json.dumps(row))
        self.assertEqual(row['metric'], .333333)
        self.assertEqual(row['baseline_metric'], .666667)
        self.assertEqual(row['delta'], -.333333)
        self.assertEqual(row['n'], 6)
        stats = row['paired_statistics']
        self.assertEqual(stats['mcnemar']['base_only'], 2)
        self.assertNotIn('outcome', row)
        # Same estimator and deterministic bootstrap as the legacy tool.
        for k in ('candidate', 'baseline'):
            h.put(k+'.json', [dict(id=x['id'], score=x[k]) for x in self.pairs])
        old = h.brief.paired_stats('candidate.json', 'baseline.json', 'score', 'id')
        self.assertEqual(stats['bootstrap_ci95'], old['bootstrap_ci95'])
        td, _, prompt = self.prepare('paired')
        self.assertIn('already logged', prompt)
        self.assertIn('0.333333', json.dumps(h.w.load(td/'receipt-index.json')))
        h.put(td/'work-result.json', dict(status='completed', handled_events=[rec['event_key']]))
        je.record_observed(td, rec, rec['event_key'])
        self.assertEqual(je.confirm_observed(td, self.receipts), 1)
        # Re-submission does not compute a second time or redeliver a consumed event.
        self.assertEqual(self.enqueue(expected_ids=self.ids[::-1]), uid)
        with mock.patch.object(jd, '_paired_observation', side_effect=AssertionError):
            self.drain(native=True)
        self.assertFalse(je.pending(self.receipts))
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(len(jd.committed_rows(self.root)), 1)

    def test_verified_snapshot_recovery_after_crash_and_registration_rotation(self):
        self.enqueue()
        self.jobs.rename('archived.json')
        with mock.patch.object(jd, 'publish_batch', side_effect=OSError('power loss')):
            self.assertEqual(self.drain(), 0)
        self.assertFalse(jd.committed_rows(self.root))
        self.assertFalse(self.records())
        self.assertTrue(jd.awaiting_delivery(self.root))
        with mock.patch.object(jd, '_paired_observation', side_effect=AssertionError):
            self.assertEqual(self.drain(native=True), 1)
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(len(jd.committed_rows(self.root)), 1)

    def test_attempt_alias_does_not_republish_after_rotation(self):
        handle = self.handoff()
        handle.finish(exit_code=0, shards=self.shards(), verification=self.verify_packet())
        self.assertEqual(self.drain(), 1)
        self.jobs.rename('archive.json')
        self.src['job_id'] = 'alias'
        for path, doc in zip(self.paths, self.docs):
            h.put(path, dict(doc, job_id='alias'))
        with self.assertRaises(ValueError):
            self.handoff().finish(exit_code=0, shards=self.shards(), verification=self.verify_packet())
        self.assertEqual(len(jd.committed_rows(self.root)), 1)
        self.assertFalse(self.jobs.exists())
        self.assertFalse(jd.awaiting_delivery(self.root))

    def test_recheck_launch_scope_and_parent(self):
        for bad in (dict(exit_code=False), dict(exit_code=1), dict(exit_code=None),
                    dict(producer_alive=True), dict(producer_alive=None),
                    dict(resume_attempt_uid='r2'), dict(input_version='')):
            with self.assertRaises(ValueError):
                self.enqueue(job=dict(self.job, **bad))
        for bad in (dict(scope='unrelated'), dict(allow=lambda: False)):
            with self.assertRaises(PermissionError):
                self.enqueue(**bad)
        for path in ('/tmp/score.json', 'results/../outside.json', 'results/bad;name.json',
                     'results/./r.json', 'logs/batches/a.json', 'results/a.py'):
            with self.assertRaises(ValueError):
                self.enqueue(shards={path:'b'*64})
        self.assertFalse(jd.awaiting_delivery(self.root))
        uid = self.enqueue()
        h.put(self.jobs, [dict(self.job, delivery_uid=uid, attempt_uid='stale')])
        with mock.patch.object(jd, '_paired_observation', side_effect=AssertionError):
            self.assertFalse(self.drain())
            h.put(self.jobs, [dict(self.job, delivery_uid=uid)])
            Path('CHARTER.md').write_text('different authority')
            self.assertFalse(self.drain())
        self.assertFalse(self.records())
        self.assertFalse(jd.committed_rows(self.root))

    def verify_packet(self):
        # Same authorized backend checks raw pairs independently of the owner's estimator.
        rows = [x for path in self.paths for x in json.loads(Path(path).read_text())['pairs']]
        n = len(rows)
        cand = sum(r['candidate'] for r in rows) / n
        base = sum(r['baseline'] for r in rows) / n
        return dict(self.src, verifier='within-job-v2', shards=self.shards(), status='verified',
                    n_paired=n, cand_mean=round(cand, 6), base_mean=round(base, 6),
                    delta=round(cand-base, 6))

    def test_project_verifier_is_data_only(self):
        verified = self.verify_packet()
        for key, val in [('status', 'failed'), ('attempt_uid', 'old'), ('shards', {})]:
            with self.assertRaises(ValueError):
                self.enqueue(verification=dict(verified, **{key: val}))
        # Extraneous fields are never executed or copied to the ledger.
        self.enqueue(verification=dict(verified, command='must not run'))
        self.assertEqual(self.drain(), 1)
        row, = jd.committed_rows(self.root)
        self.assertNotIn('command', json.dumps(row))
        self.assertEqual(row['paired_statistics']['project_verifier'], 'within-job-v2')

    def handoff(self):
        return je.PairedHandoff(self.root, self.src, allow=lambda: True, outputs=self.paths,
                                expected_ids=self.ids, exp_id='joint', eval_contract='heldout',
                                split='dev', metric_name='accuracy', verifier='within-job-v2')

    def test_backend_handoff_preserves_authorized_recipe_and_other_jobs(self):
        original = {'job_id': 'other', 'name': 'sibling'}
        h.put(self.jobs, [original])
        handle = self.handoff()
        with self.assertRaises(ValueError):
            handle.finish(exit_code=0, shards=self.shards())
        packet = self.verify_packet()
        with self.assertRaises(ValueError):
            handle.finish(exit_code=0, shards=self.shards(), verification=dict(packet, verifier='v3'))
        uid = handle.finish(exit_code=0, shards=self.shards(), verification=packet)
        self.assertEqual(uid, handle.finish(exit_code=0, shards=self.shards(), verification=packet))
        sibling, enrolled = je.load(self.jobs)
        self.assertEqual(sibling, original)
        self.assertEqual(enrolled['delivery_uid'], uid)
        self.assertEqual(self.drain(), 1)
        self.assertEqual(len(self.records()), 1)
        self.jobs.rename('old-jobs.json')
        h.put(self.paths[0], dict(self.docs[0], changed=True))
        with self.assertRaises(ValueError):
            handle.finish(exit_code=0, shards=self.shards(), verification=self.verify_packet())
        self.assertFalse(jd.awaiting_delivery(self.root))

    def test_backend_scope_change_or_legacy_registration(self):
        handle = self.handoff()
        packet = self.verify_packet()
        h.put(self.jobs, [self.job])
        with self.assertRaises(ValueError):
            handle.finish(exit_code=0, shards=self.shards(), verification=packet)
        self.jobs.unlink()
        Path('CHARTER.md').write_text('changed since start')
        with self.assertRaises(PermissionError):
            handle.finish(exit_code=0, shards=self.shards(), verification=packet)
        self.assertFalse(jd.awaiting_delivery(self.root))

    def expect_failure(self):
        self.assertEqual(self.drain(), 1)
        self.assertFalse(jd.committed_rows(self.root))
        rec, = self.records()
        self.assertEqual(rec['status'], 'failed')
        self.assertNotIn('metric', rec)
        self.assertNotIn('0.333333', json.dumps(rec))
        self.assertFalse(self.drain())

    def test_inconsistent_project_verification_rejected(self):
        self.enqueue(verification=dict(self.verify_packet(), cand_mean=1.0))
        self.expect_failure()

    def test_expected_ids_missing_even_on_both_sides(self):
        self.enqueue(expected_ids=self.ids+['missing'])
        self.expect_failure()

    def test_duplicate_ids_across_shards(self):
        self.docs[1]['pairs'][0]['id'] = self.docs[0]['pairs'][0]['id']
        h.put(self.paths[1], self.docs[1])
        self.enqueue()
        self.expect_failure()

    def test_wrong_source_attempt(self):
        h.put(self.paths[1], dict(self.docs[1], attempt_uid='previous'))
        self.enqueue()
        self.expect_failure()

    def test_modified_after_exit(self):
        self.enqueue()
        h.put(self.paths[0], dict(self.docs[0], updated=True))
        self.expect_failure()

    def test_missing_file_after_exit(self):
        self.enqueue()
        Path(self.paths[0]).unlink()
        self.expect_failure()

    def test_nan(self):
        self.docs[1]['pairs'][0]['candidate'] = float('nan')
        h.put(self.paths[1], self.docs[1])
        self.enqueue()
        self.expect_failure()

    def test_conflicting_process_outcome(self):
        h.put(self.paths[0], dict(self.docs[0], rc=3))
        self.enqueue()
        self.expect_failure()


class BackendExample(unittest.TestCase):
    """Real CPU subprocess, independent verifier, no model and no GPU."""

    def test_frozen_paired_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base/'project'
            root.mkdir()
            old = Path.cwd()
            os.chdir(str(root))
            try:
                with mock.patch.dict(os.environ, HOME=str(base), USERPROFILE=str(base)):
                    self.backend(root)
            finally:
                os.chdir(str(old))

    def backend(self, root):
        (root/'results').mkdir()
        (root/'.lemvo-mode').write_text('unattended\n')
        (root/'research-state.yaml').write_text('project:\n  objective: Paired experiment\n')
        attempt = h.ev.reserve_launch(root, 'tiny-eval')
        job = {k: attempt[k] for k in ('project_uid', 'run_uid', 'attempt_uid')}
        job.update(run_id='example', job_id='demo', input_version='v1')
        handoff = je.PairedHandoff(root, job, allow=lambda: True, verifier='separate-v1',
                                   outputs=['results/0.json', 'results/1.json'],
                                   expected_ids=[str(i) for i in range(8)], exp_id='test',
                                   eval_contract='heldout-v1', split='dev', metric_name='accuracy')
        # This fixed test-only program stands in for the authorized launch.
        # Its verifier operates before process exit. No owner calls it again.
        producer = """
import hashlib, json, sys
from pathlib import Path
job = json.loads(sys.argv[1])
digests = {}
for j in range(2):
    pairs = [dict(id=str(i), candidate=int(i < 6), baseline=int(i < 4)) for i in range(j, 8, 2)]
    name = 'results/%s.json' % j
    data = json.dumps(dict(job, status='completed', pairs=pairs)).encode()
    Path(name).write_bytes(data)
    digests[name] = hashlib.sha256(data).hexdigest()
rows = [r for name in digests for r in json.loads(Path(name).read_bytes())['pairs']]
n = len(rows)
c = sum(r['candidate'] for r in rows) / n
b = sum(r['baseline'] for r in rows) / n
print(json.dumps(dict(job, status='verified', verifier='separate-v1', shards=digests,
                      n_paired=n, cand_mean=c, base_mean=b, delta=c-b)))
"""
        process = subprocess.run([sys.executable, '-I', '-B', '-c', producer, json.dumps(job)],
                                 cwd=str(root), stdout=subprocess.PIPE, timeout=30)
        self.assertEqual(process.returncode, 0)
        packet = json.loads(process.stdout)
        with mock.patch('subprocess.Popen', side_effect=AssertionError('extra process')):
            handoff.finish(exit_code=process.returncode, shards=packet['shards'], verification=packet)
            self.assertEqual(je.reconcile('.lemvo-jobs.json', 'states.json', '.lemvo-receipts'),
                             'PENDING demo')
            self.assertEqual(jd.drain(root, lambda: True), 1)
            row, = jd.committed_rows(root)
            self.assertEqual((row['n'], row['metric'], row['delta']), (8, .75, .25))
            self.assertTrue(je.pending('.lemvo-receipts'))


if __name__ == '__main__':
    unittest.main()
