"""Exercise the projection from raw receipts through the real model prompt, offline."""
import json
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h


w = h.w
rt = w._lc.load_sibling(w.__file__, 'runtime-support.py', w._MOD_CACHE)


class BatchProjection(unittest.TestCase):
    prepare = h.Continuity.prepare

    def setUp(self):
        h.Continuity.setUp(self)
        h.write_ledger()

    def receipt(self, **changes):
        row = dict(trigger='job-terminal', event_key='terminal', run_id='r', job_id='r', pid=91,
                   pid_start='678', status='succeeded', exit_code=0, consumed=False)
        row.update(changes)
        return row

    def project(self, row, name):
        directory = self.root / '.lemvo-receipts'
        directory.mkdir(exist_ok=True)
        path = directory / 'job-event-terminal.json'
        h.put(path, row)
        rt.receipts_format('message.md', [path])
        td, plan, prompt = self.prepare(name)
        self.assertEqual(w.load(path), row)  # no implicit ACK or edits to the receipt
        task = w.load(td / 'work-unit.json')
        index = w.load(td / 'receipt-index.json')
        self.assertEqual(index['receipts'][0]['event_key'], 'terminal')
        visible = json.dumps([task, index, plan, prompt, w.text('message.md')])
        self.assertNotIn('0.734561', visible)
        return task, index, prompt

    def test_candidate_in_milestones_metrics_or_result_cannot_be_evidence(self):
        obs = h.row(score=0.734561)
        cases = [self.receipt(status=s, result=obs) for s in ('failed', 'pending', 'pending_commit')]
        cases.extend((
            self.receipt(ledger_committed=False, milestones=[obs]),
            self.receipt(ledger_committed=False, metrics={'result': [obs]}),
            self.receipt(result=dict(obs, ledger_committed=False)),
            self.receipt(metrics=dict(obs, ledger_committed=False)),
            self.receipt(ledger_committed=True, batch_uid='claimed', result=obs),
            self.receipt(delivery_uid='claimed', batch_uid='claimed', ledger_committed=True, result=obs),
        ))
        for i, row in enumerate(cases):
            with self.subTest(i=i):
                self.assertFalse(w._research_view(False, False, [], [row], {}, {})['new_evidence'])
                view = w._delivery_evidence(None, [row], ledger_rows=[])
                self.assertFalse(view['rows'])
                self.assertNotIn('0.734561', json.dumps(view['receipts']))
                task, index, prompt = self.project(row, 'test-'+str(i))
                self.assertFalse(index['groups'])
                self.assertNotIn('already logged', prompt)

    def test_verified_terminal_only_focuses_the_ledger_measurement(self):
        # The owner's durable verification is exercised by the integration tests.
        uid = 'c' * 64
        row = self.receipt(delivery_uid=uid, batch_uid=uid, result=h.row(score=0.734561))
        ledger = [h.row(score=0.928731, batch_uid=uid, delivery_uid=uid, ledger_committed=True)]
        helper, _ = rt._receipt_modules()
        strategy = w._load_strategy_module()
        with mock.patch.object(helper, 'verified_terminal', return_value=True) as verify, \
                mock.patch.object(strategy, 'load_experiments', return_value=ledger):
            task, index, prompt = self.project(row, 'delivered')
            self.assertTrue(any(call[0][1] == row for call in verify.call_args_list))
            self.assertEqual(task['delivered_receipts'][0]['delivery_state'], 'committed')
            self.assertEqual(task['comparison_view']['total_valid_observations'], 1)
            self.assertIn('0.928731', json.dumps(index['groups']))
            self.assertIn('already logged', prompt)
            missing = dict(row)
            del missing['pid_start']
            self.assertNotEqual(rt.receipt_for_dispatch(missing, Path.cwd()).get('delivery_state'), 'committed')

    def test_independent_legacy_milestone_survives_with_a_pending_arm(self):
        ready = h.row(score=0.866751, milestone_id='ready')
        candidate = h.row('tbd', score=0.734561, ledger_committed=False, milestone_id='later')
        task, index, prompt = self.project(self.receipt(trigger='job-milestone', status='milestone',
                                                       milestones=[ready, candidate]), 'joint')
        self.assertEqual(task['comparison_view']['total_valid_observations'], 1)
        self.assertIn('0.866751', json.dumps(index['groups']))
        self.assertIn('MILESTONE', prompt)

    def test_legacy_batch_identifier_is_not_a_delivery_claim(self):
        legacy = self.receipt(batch_uid='older-label', result=h.row(score=0.89132))
        task, index, prompt = self.project(legacy, 'legacy')
        self.assertNotIn('delivery_state', task['delivered_receipts'][0])
        self.assertIn('0.89132', json.dumps(index['groups']))
        self.assertNotIn('already logged', prompt)


if __name__ == '__main__':
    unittest.main()
