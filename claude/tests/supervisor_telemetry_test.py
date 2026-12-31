"""Independent review usage must describe this invocation, not a previous answer."""
import os
from pathlib import Path
from unittest import TestCase, main, mock
import v382_continuity_test as h

peer, w = h.adv, h.w


class Telemetry(TestCase):
    def setUp(self):
        h.Continuity.setUp(self)
        self.task = {'project_objective': 'Measure selection.'}
        self.brief = {'evidence_id': 'input', 'series': [{'id': 'a', 'value': 1}]}
        self.prior = {'status': 'completed', 'artifact_refs': ['stats.json']}
        h.put('stats.json', {'score': 7})
        self.observer = peer.observation(self.brief, [], self.prior, [], {}, 'b')
        self.key = peer._packet(self.task, self.brief, [], {'observer': self.observer})['key']
        self.record = Path('.lemvo-colleague')/(self.key+'.json')
        self.record.parent.mkdir(exist_ok=True)
        ctx = mock.patch.dict(w._MOD_CACHE, {str(h.T/'research-colleague.py'): peer})
        ctx.start()
        self.addCleanup(ctx.stop)

    def prepare(self, name, replies=(), observed=False):
        td = self.root/'turns'/name
        td.mkdir()
        os.environ.update(LEMVO_TURN_DIR=str(td), LEMVO_TURN_ID=name)
        plan = {'engine':'claude'}
        history = {'observed':[self.observer['key']]} if observed else {}
        with mock.patch.object(peer, 'invoke', side_effect=replies) as calls:
            w._supervise_research(td, 'claude', True, '', '', self.task, plan, [], self.brief, [],
                                  {'rows':[], 'ledger':[]}, self.prior, [], history, 'b', '', {}, {}, h.T)
        h.put(td/'context-plan.json', plan)
        self.assertEqual(calls.call_count, plan['supervisor_research']['calls'])
        self.assertEqual(bool(calls.call_count), plan['supervisor_invoked'])
        self.assertTrue(plan['supervisor_reserved'])
        with mock.patch.object(peer, '_consult', side_effect=AssertionError('reopened manual slot')):
            self.assertIsNone(peer.ask('What now?'))
        return td, plan['supervisor_research']

    def test_no_observer_skips_old_record_without_citing_old_reads(self):
        h.put(self.record, {'turn_id':'old', 'trigger':'design_observation',
                            'response':{'advice':'old', 'calls':2, 'reads':['S1']}})
        td, review = self.prepare('later', observed=True)
        self.assertEqual('deduplicated', review['status'])
        self.assertEqual('old', review['source_turn'])
        self.assertFalse(review['cached'])
        self.assertNotIn('reads', review)
        self.assertFalse((td/'colleague-advice.json').exists())
        self.assertFalse((td/'supervisor-reservation.json').exists())

    def test_legacy_cache_attaches_provenance_and_no_current_usage(self):
        h.put(self.record, {'turn_id':'old','trigger':'design_observation',
                            'response':{'advice':'prior reply', 'calls':2, 'reads':['S1'],
                                        'delivered':{'S1':['old.py', 120, 'digest']}, 'usage':{'tokens':100}}})
        td, review = self.prepare('replay')
        for item in (review, w.load(td/'colleague-advice.json'), w.load(td/'supervisor-research.json')):
            self.assertTrue(item['cached'])
            self.assertEqual(0, item['calls'])
            self.assertEqual('old', item['source_turn'])
            self.assertEqual(2, item['source_review']['calls'])
            self.assertEqual(['S1'], item['source_review']['reads'])
            self.assertIn('S1', item['source_review']['delivered'])
            for k in ('reads','delivered','usage'):
                self.assertNotIn(k, item)
        self.assertFalse((self.record.parent/'usage.jsonl').exists())

    def test_result_only_failure_and_skipped_retry(self):
        _, review = self.prepare('before',[None])
        self.assertEqual(('unavailable', 1), (review['status'], review['calls']))
        _, retry = self.prepare('again')
        self.assertEqual(('deduplicated', 0), (retry['status'], retry['calls']))
        self.assertFalse(retry['cached'])
        self.assertEqual('before', retry['source_turn'])
        self.assertEqual(1, retry['source_review']['calls'])
        self.assertEqual(1, len((self.record.parent/'usage.jsonl').read_text().splitlines()))

    def test_transport_exception_before_answer(self):
        _, review = self.prepare('failure', [OSError('unavailable')])
        self.assertEqual(('unavailable', 1), (review['status'], review['calls']))
        self.assertEqual(1, w.load(self.record)['calls'])
        self.assertIsNone(w.load(self.record)['response'])

    def test_plain_request_has_no_inherited_trace(self):
        self.prior.pop('artifact_refs')
        td, first = self.prepare('plain', [{'advice':'independent answer'}])
        self.assertEqual(1, first['calls'])
        self.assertNotIn('reads', first)
        self.assertEqual(1, w.load(td/'colleague-advice.json')['calls'])
        self.assertEqual(1, w.load(self.record)['calls'])

    def test_refused_after_reservation_is_not_an_invocation(self):
        with mock.patch.object(peer, '_review_allowed', return_value=False):
            td, review = self.prepare('skip')
        self.assertEqual(('skipped', 0), (review['status'], review['calls']))
        self.assertEqual('no_longer_eligible', review['error'])
        self.assertTrue((td/'supervisor-reservation.json').exists())

    def test_new_answer_and_replay_share_one_attempt(self):
        td, first = self.prepare('first', [{'advice':'review', 'usage':{'tokens':40}}])
        self.assertEqual(('answered', 1), (first['status'], first['calls']))
        self.assertEqual(['R1'], first['reads'])
        self.assertEqual(40, first['usage']['tokens'])
        _, replay = self.prepare('second')
        self.assertEqual(('cached', 0), (replay['status'], replay['calls']))
        self.assertEqual('first', replay['source_turn'])
        self.assertEqual(1, replay['source_review']['calls'])
        self.assertEqual(1, len((self.record.parent/'usage.jsonl').read_text().splitlines()))


if __name__ == '__main__':
    main()
