"""Offline wait review. Only a receipt actually delivered to the worker can support recovery."""
import json
import os
from pathlib import Path
import time
import unittest

import supervisor_delivery_test as delivery
import v382_continuity_test as h


class WaitReviewDetail(unittest.TestCase):
    setUp = delivery.SupervisorDelivery.setUp
    prepare = delivery.SupervisorDelivery.prepare
    proposed = delivery.SupervisorDelivery.proposed
    defer = delivery.SupervisorDelivery.defer

    def check_brief(self, content, expected):
        td, paid = self.proposed()
        Path('CHARTER.md').write_text(content, encoding='utf-8')
        h.w.settle(td)
        self.assertEqual(h.w.load(td/'wait-review-state.json')['outcome'], expected)
        self.assertFalse((td/'wait-review-error.json').exists())
        self.assertFalse(h.w._PENDING_WAIT.exists())
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        paid.assert_not_called()

    def test_oversized_combined_authority_is_never_trimmed(self):
        self.check_brief('x' * 6000, 'authority_exceeds_6000_chars')

    def test_oversized_brief_counts_utf8_bytes(self):
        self.check_brief('\U0001f52c' * 4501, 'brief_exceeds_18000_bytes')

    def test_late_events_are_visible_but_cannot_release_or_acknowledge(self):
        td, paid = self.defer()
        directory = Path('.lemvo-receipts')
        # Separate the clocks even on filesystems with coarse timestamps.
        cutoff = time.time() - 10
        os.utime(h.w._PENDING_WAIT, (cutoff, cutoff))
        events = h.w._load_job_events_module()
        events.publish([dict(run_id='new', status='succeeded', metrics={'private': 0.83})], directory)
        for key, changes in (
                ('old', dict(ended_epoch=cutoff - 2)), ('acked', dict(consumed=True)),
                ('superseded', dict(superseded_by='new')), ('invalid', dict(ended_epoch=None)),
                ('pending', dict(status='running')), ('progress', dict(trigger='job-milestone')),
                ('future', dict(ended_epoch=cutoff + 3600))):
            row = dict(run_id=key, event_key=key, status='succeeded', trigger='job-terminal',
                       consumed=False, ended_epoch=time.time())
            row.update(changes)
            h.put(directory/('job-event-' + key + '.json'), row)
        before = {p: p.read_bytes() for p in directory.glob('*.json')}
        paid.return_value = dict(advice=json.dumps(dict(scope='execution', action='RECOVER',
            objective='Read the latest notice.', reason='The job is now finished.')))
        self.assertFalse(h.w.review_pending_wait())
        self.assertFalse(h.w.review_pending_wait())
        self.assertEqual(paid.call_count, 1)
        facts = paid.call_args[0][0]['execution']
        self.assertEqual(facts['arrived_after'], [dict(run_id='new', status='succeeded')])
        self.assertEqual(facts['delivered_here'], [])
        self.assertEqual(facts['delivered_count'], 0)
        self.assertEqual(h.w.load(td/'wait-review.json')['arrived_after'], facts['arrived_after'])
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        self.assertEqual({p: p.read_bytes() for p in directory.glob('*.json')}, before)


if __name__ == '__main__':
    unittest.main()
