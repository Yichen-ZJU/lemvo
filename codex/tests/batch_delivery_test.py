"""Isolated verified input -> owner -> evidence -> receipt -> work unit -> ACK."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import v382_continuity_test as h

jd = h.load('job-delivery')
je = h.load('job-events')


class Delivery(unittest.TestCase):
    prepare = h.Continuity.prepare

    def setUp(self):
        h.Continuity.setUp(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ.update(HOME=tmp.name, USERPROFILE=tmp.name)
        self.job = dict(name='train', run_id='r', run_uid='r1', job_id='job', attempt_uid='a1',
                        project_uid=h.ev.ensure_project_uid(self.root), pid=98765432, pid_start='17')
        self.jobs = self.root/'.lemvo-jobs.json'
        self.receipts = self.root/'.lemvo-receipts'
        self.rows = [h.row('m', .814235), h.row('m', .812345, seed=2)]
        self.uid = jd.stage(self.root, self.job, self.rows, 'v1')
        self.pending = self.root/'.lemvo-delivery'/(self.uid+'.pending')
        self.entry = dict(self.job, delivery_uid=self.uid)
        h.put(self.jobs, [self.entry])

    def drain(self, allowed=True):
        return jd.drain(self.root, allow=lambda: allowed)

    def publish(self, *args):
        return jd.publish_batch(self.root, self.uid, lambda: True)

    def receipts_now(self):
        return [je.load(p) for p in self.receipts.glob('job-*.json')]

    def test_owner_controls_rotation_and_prompt(self):
        self.assertEqual(je.reconcile(self.jobs, 'states.json', self.receipts), 'PENDING train')
        self.assertFalse(self.receipts_now())
        self.jobs.rename(self.root/'old-registration.json')
        self.assertEqual(je.reconcile(self.jobs, 'states.json', self.receipts), 'PENDING pending_commit')
        self.assertFalse(self.receipts_now())
        self.assertFalse(self.drain(False))
        for n in ['.lemvo-paused', 'STOP', 'HOLD', 'PAUSE', '.autoloop-turn-active',
                  '.lemvo-steer-queue/q-test.md', '.lemvo-advance-request']:
            marker = self.root/n
            marker.parent.mkdir(exist_ok=True)
            marker.touch()
            self.assertFalse(self.drain(), n)
            marker.unlink()
        mode = self.root/'.lemvo-mode'
        mode.write_text('guided')
        self.assertFalse(self.drain())
        mode.write_text('unattended')
        state = self.root/'research-state.yaml'
        old = state.read_text()
        for suffix in ['status: WAITING_USER', 'authorization:\n  allowed: no',
                       'budget:\n  unit: usd\n  cap_authorized: yes\n  cap_source: user_explicit\n  total_cap: 1\n  used: 1']:
            state.write_text(old+suffix+'\n')
            self.assertFalse(self.drain())
        state.write_text(old+'  plan_version: 2\n')
        self.assertTrue(self.pending.is_file())
        self.assertFalse(jd.committed_rows(self.root))
        self.assertEqual(self.drain(), 1)
        self.assertEqual(len(jd.committed_rows(self.root)), 2)
        rec, = self.receipts_now()
        self.assertTrue(jd.verified_terminal(self.root, rec))
        self.assertFalse(jd.verified_terminal(self.root, dict(rec, attempt_uid='other')))
        self.assertFalse(jd.verified_terminal(self.root, dict(rec, metrics={'score': 8})))
        self.assertNotIn('0.814235', json.dumps(rec))
        self.assertFalse(self.drain())
        td, _, prompt = self.prepare('after')
        task = h.w.load(td/'work-unit.json')
        self.assertEqual(task['delivered_receipts'][0]['delivery_state'], 'committed')
        self.assertIn('already logged', prompt)
        self.assertIn('0.814235', json.dumps(h.w.load(td/'receipt-index.json')))
        for status, n in [('failed', 0), ('completed', 1), ('completed', 0)]:
            h.put(td/'work-result.json', dict(status=status, handled_events=[rec['event_key']]))
            je.record_observed(td, rec, rec['event_key'])
            self.assertEqual(je.confirm_observed(td, self.receipts), n)
        self.assertFalse(je.pending(self.receipts))
        self.assertFalse(self.receipts_now()[0].get('metrics'))
        self.assertEqual(jd.stage(self.root, self.job, self.rows[::-1], 'v1'), self.uid)
        self.drain()
        self.assertTrue(self.receipts_now()[0]['consumed'])
        self.assertEqual(len(self.receipts_now()), 1)

    def test_immutable_conflict_revisions_and_parallel_publish(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            paths = list(pool.map(self.publish, range(3)))
        self.assertEqual(len(set(paths)), 1)
        digest = paths[0].read_bytes()
        with self.assertRaises(ValueError):
            jd.stage(self.root, self.job, [h.row('m', .95)], 'v1')
        self.jobs.unlink()
        uid2 = jd.stage(self.root, self.job, [h.row('m', .95)], 'v2')
        with self.assertRaises(ValueError):
            jd.publish_batch(self.root, uid2, lambda: True)
        uid3 = jd.stage(self.root, self.job, [h.row('m', .96, revision=1)], 'v3')
        jd.publish_batch(self.root, uid3, lambda: True)
        self.assertEqual(paths[0].read_bytes(), digest)
        self.assertEqual(len(jd.committed_batches(self.root)), 2)
        self.assertEqual({r['metric'] for r in h.st.load_experiments() if r['exp_id']=='m'}, {.96, .812345})

    def test_authority_coverage_and_tamper(self):
        for rows in (self.rows*2, [h.row('x', attempt_uid='wrong')], [h.row('x', ledger_committed=False)],
                     [h.row(score=float('nan'))]):
            with self.assertRaises(ValueError):
                jd.stage(self.root, self.job, rows, 'invalid')
        with self.assertRaises(ValueError):
            jd.stage(self.root, self.job, self.rows, 'x', expected=['missing'])
        h.put(self.jobs, [dict(self.entry, attempt_uid='stale')])
        self.assertFalse(self.drain())
        self.assertTrue(self.pending.exists())
        h.put(self.jobs, [self.entry])
        self.pending.write_bytes(self.pending.read_bytes()[:-10])
        self.assertEqual(self.drain(), 1)
        self.assertFalse(jd.committed_batches(self.root))
        rec, = self.receipts_now()
        self.assertEqual(rec['status'], 'failed')
        self.assertTrue(jd.verified_terminal(self.root, rec))
        self.assertNotIn('0.814235', json.dumps(rec))

    def test_unsealed_or_copied_is_not_evidence(self):
        dest = self.root/'logs/batches'
        dest.mkdir()
        p = dest/(self.uid+'.jsonl')
        staged = [json.loads(line) for line in self.pending.read_bytes().splitlines()]
        self.assertTrue(all(jd.candidate_only(row) for row in staged))
        p.write_bytes(b''.join(jd._encode(dict(row, ledger_committed=True))+b'\n' for row in staged))
        self.assertFalse(jd.committed_rows(self.root))
        self.assertFalse(jd.published_terminal(self.root, self.entry))
        self.assertEqual(self.publish(), p)
        with mock.patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            self.assertFalse(jd.committed_rows(self.root))
        p.write_bytes(p.read_bytes().replace(b'0.814235', b'0.999999'))
        self.assertFalse(jd.committed_rows(self.root))
        self.assertFalse(jd.published_terminal(self.root, self.entry))

    def test_rotated_registry_after_seal_before_receipt(self):
        self.jobs.rename('archive.json')
        self.publish()
        self.assertFalse(self.receipts_now())
        self.assertEqual(je.reconcile(self.jobs, 'states.json', self.receipts), 'PENDING pending_commit')
        self.assertEqual(self.drain(), 1)
        self.assertFalse(jd.awaiting_delivery(self.root))
        self.assertEqual(len(self.receipts_now()), 1)

    def test_registry_alias_and_explicit_sibling_arms(self):
        other = dict(self.entry, job_id='new', delivery_uid='d'*64)
        h.put(self.jobs, [other])
        self.assertFalse(self.drain())
        self.assertFalse(jd.committed_rows(self.root))
        self.assertFalse(jd.registration_conflicts(dict(other, arm_id='right'),
                                                   dict(self.entry, arm_id='left')))
        h.put(self.jobs, [self.entry])
        self.assertEqual(self.drain(), 1)

    def test_changed_inline_scope_keeps_original_delivery_pending(self):
        state = self.root/'research-state.yaml'
        saved = state.read_text()
        for field in ('authorization: {gpu: [0]}', 'constraints: {allowed_gpus: [0]}',
                      'budget: {total_cap: 10}'):
            state.write_text(saved+'\n'+field+'\n')
            prior = jd._scope(self.root)
            state.write_text(saved+'\n'+field.replace('0','1')+'\n')
            self.assertNotEqual(prior, jd._scope(self.root))
            self.assertFalse(self.drain())
            self.assertTrue(jd.awaiting_delivery(self.root))
        state.write_text(saved)
        self.assertEqual(self.drain(), 1)

    def test_crash_after_receipt_before_cleanup_no_second_event(self):
        self.publish()  # Simulate owner death after batch commit.
        self.assertFalse(self.receipts_now())
        with mock.patch.object(Path, 'unlink', side_effect=OSError('interrupted')):
            self.drain()
        first, = self.receipts_now()
        self.assertTrue(self.pending.exists())
        self.drain()
        self.assertEqual(self.receipts_now(), [first])
        self.assertFalse(self.pending.exists())
        self.assertEqual(len(jd.committed_rows(self.root)), 2)

    def test_unrelated_files_do_not_block_or_self_publish(self):
        self.pending.rename(self.pending.with_name('not-enrolled.pending'))
        self.jobs.unlink()
        self.assertFalse(jd.awaiting_delivery(self.root))
        self.assertEqual(self.drain(), 0)
        self.assertFalse(self.receipts_now())

    def test_recheck_just_before_publish_and_recover_missing_seal(self):
        with self.assertRaises(PermissionError):
            jd.publish_batch(self.root, self.uid, mock.Mock(side_effect=[True, False]))
        self.assertFalse(jd.committed_rows(self.root))
        original = jd._install
        def interrupted(path, *args):
            if path.suffix == '.committed':
                raise OSError('power loss')
            return original(path, *args)
        with mock.patch.object(jd, '_install', interrupted):
            self.assertEqual(self.drain(), 0)
        self.assertFalse(jd.committed_rows(self.root))
        self.assertTrue(self.pending.is_file())
        self.assertFalse(self.receipts_now())
        self.assertEqual(self.drain(), 1)
        self.assertEqual(len(self.receipts_now()), 1)
        self.assertEqual(len(jd.committed_rows(self.root)), 2)


if __name__ == '__main__':
    unittest.main()
