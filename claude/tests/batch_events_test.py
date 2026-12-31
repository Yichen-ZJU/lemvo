"""Managed computation -> owner publication -> exactly one existing receipt / ACK."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


TPL = Path(os.environ.get('LEMVO_RUNTIME_TEMPLATES', str(
    Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates')))


def module(name):
    spec = importlib.util.spec_from_file_location(name, str(TPL / name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


je = module('job-events.py')
ew = module('event-wait.py')


class BatchEvents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.receipts = self.root / '.lemvo-receipts'
        self.jobs = self.root / '.lemvo-jobs.json'
        self.states = self.root / 'states.json'
        self.td = self.root / 'turns' / 'one'
        self.marker = self.root / 'done.json'
        self.uid = 'b' * 64
        self.identity = dict(name='run', run_id='run', job_id='run', pid=99999999, pid_start='1',
                             project_uid='proj', run_uid='r1', attempt_uid='a1')
        self.job = dict(self.identity, done_file=str(self.marker), accept_cached_markers=True)
        self.managed = dict(self.job, delivery_uid=self.uid)
        self.terminal = dict(self.identity, status='succeeded', delivery_uid=self.uid, batch_uid=self.uid)
        je.atomic(self.marker, dict(status='succeeded', exit_code=0, metrics=dict(acc=.98765)))

    def poll(self):
        return je.reconcile(self.jobs, self.states, self.receipts)

    def test_explicit_candidate_never_publishes_or_acks(self):
        pending = dict(ledger_committed=False, score=.98765)
        for fields in (dict(status='pending_commit'), pending, dict(result=pending),
                       dict(metrics=dict(result=pending))):
            row = dict(self.identity, status='succeeded')
            row.update(fields)
            self.assertFalse(je.publish([row], self.receipts))
            self.assertFalse(je._publish_terminal(row, self.receipts, [], confirm=True))
            self.assertEqual([None], je.terminal_keys([row], self.receipts))
            je.atomic(self.marker, row)
            je.atomic(self.jobs, [self.job])
            self.assertEqual(self.poll(), 'PENDING run')
            self.assertIsNone(je.observe_in_turn(self.td, self.job, self.receipts))
            self.assertNotIn('0.98765', self.states.read_text())
        self.assertFalse(list(self.receipts.glob('*.json')))
        self.assertFalse((self.root / '.lemvo-jobs-history.jsonl').exists())

    def test_independent_milestone_while_waiting_for_owner(self):
        milestones = self.root / 'milestones.json'
        je.atomic(self.jobs, [dict(self.managed, milestone_file=str(milestones))])
        self.assertEqual(self.poll(), 'PENDING run')
        state = je.load(self.states)[0]
        self.assertEqual(state['status'], 'pending_commit')
        self.assertFalse(state['producer_alive'])
        self.assertFalse(set(state) & {'done_file', 'metrics', 'exit_code', 'result_file', 'progress'})
        je.atomic(milestones, dict(milestones=[
            dict(milestone_id='private', status='completed', ledger_committed=False, metrics=dict(score=.98765)),
            dict(milestone_id='ready', status='completed', metrics=dict(score=.25))]))
        self.assertEqual(self.poll(), 'EVENTS')
        records = [je.load(p) for p in self.receipts.glob('*.json')]
        self.assertEqual([r['trigger'] for r in records], ['job-milestone'])
        self.assertEqual([m['milestone_id'] for m in records[0]['milestones']], ['ready'])
        self.assertNotIn('0.98765', json.dumps(records))

    def test_untrusted_reference_does_not_create_event(self):
        self.assertFalse(je.publish([self.terminal], self.receipts))
        self.assertEqual([None], je.terminal_keys([self.terminal], self.receipts))
        self.assertNotEqual(je.event_key(self.terminal),
                            je.event_key(dict(self.terminal, delivery_uid='d' * 64)))
        self.assertFalse(je._publish_terminal(self.terminal, self.receipts, []))
        self.assertFalse(list(self.receipts.glob('*.json')))

    def test_managed_harvest_retry_and_ack_after_registry_rotation(self):
        je.atomic(self.jobs, [self.managed])
        self.td.mkdir(parents=True)
        runtime = ew.Runtime(self.root)
        job = dict(job_id='run', pid=self.identity['pid'], start='1', done_files=[str(self.marker)])
        with patch.object(runtime, 'managed_turn', return_value=self.td), patch.object(
                ew._lc, 'load_sibling', return_value=je):
            self.assertIsNone(runtime.event(job))
            self.assertEqual('no_terminal_receipt', runtime.harvest([job])[0]['state'])
            # The independent delivery store has finished. Exercise actual event
            # I/O and both consumers, varying only the store's verified answer.
            with patch.object(je._delivery, 'published_terminal', return_value=self.terminal), patch.object(
                    je._delivery, 'verified_terminal', return_value=True):
                first = runtime.harvest([job])[0]
                self.assertTrue(first['ack_on_success'])
                self.assertEqual(first['batch_uid'], self.uid)
                self.assertNotIn('metrics', first)
                self.assertEqual(self.poll(), 'DONE')
                self.assertEqual(runtime.harvest([job])[0]['event_key'], first['event_key'])
                paths = list(self.receipts.glob('*.json'))
                self.assertEqual(len(paths), 1)
                self.assertNotIn('0.98765', paths[0].read_text())
                self.jobs.unlink()
                for status, count in [('failed', 0), ('completed', 1), ('completed', 0)]:
                    je.atomic(self.td / 'work-result.json', dict(status=status, handled_events=[first['event_key']]))
                    self.assertEqual(je.confirm_observed(self.td, self.receipts), count)
                self.assertTrue(je.load(paths[0])['consumed'])
                self.assertFalse(je.pending(self.receipts))

    def test_owner_failure_is_a_single_execution_fact(self):
        row = dict(self.identity, status='failed', delivery_uid=self.uid, delivery_error='incomplete_batch')
        with patch.object(je._delivery, 'verified_terminal', return_value=True):
            for _ in range(2):
                je.publish([row], self.receipts)
            records = [je.load(p) for p in self.receipts.glob('*.json')]
            self.assertEqual([r.get('delivery_error') for r in records], ['incomplete_batch'])
            self.assertNotIn('batch_uid', records[0])
            self.assertNotIn('result', records[0])
            self.assertNotIn('metrics', records[0])

    @unittest.skipUnless(os.name == 'posix', 'Native owner uses Linux procfs')
    def test_native_owner_safe_point_and_orphan_receipt(self):
        native = module('native-event-owner.py')
        owner = native.Owner(self.root)
        (self.root / '.lemvo-delivery').mkdir()
        owner._job_events_mod = je
        with patch.object(je._delivery, 'drain') as drain:
            owner.cli = {'pid': 99}
            owner._drain_delivery()
            owner.cli = None
            with patch.object(native, '_has_eligible_guidance', return_value=True):
                owner._drain_delivery()
            with patch.object(owner, 'dispatch_blocked', return_value=('waiting_user', 'guided-idle')):
                owner._drain_delivery()
            drain.assert_not_called()
            owner._drain_delivery()
            drain.assert_called_once()
        with patch.object(je._delivery, 'verified_terminal', return_value=True):
            je.publish([self.terminal], self.receipts)
            items = owner.pending_lemvo_receipts()
            self.assertEqual(len(items), 1)
            path, rec = items[0]
            self.assertEqual(owner.pending_lemvo_receipts([dict(receipt_file=path.name)]), [])
            owner.state['pending_delivery'] = dict(receipt_paths=[str(path)], receipt_keys=[rec['event_key']])
            owner.acknowledge_delivery()
            self.assertFalse(je.pending(self.receipts))


if __name__ == '__main__':
    unittest.main()
