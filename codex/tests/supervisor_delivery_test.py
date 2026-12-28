"""Delivery is independent of Lens, the worker's research choice and quota spending."""
import json
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h


class SupervisorDelivery(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)
    body = 'Measure both explanations on the same inputs. ' * 29 + 'Check the tail.'

    def start(self):
        self.dispatch = True
        h.write_ledger(h.row(role='baseline'), h.row('slice', 0.35, purpose='diagnostic', outcome='reversal'))
        mods = mock.patch.dict(h.w._MOD_CACHE, {str(h.T / 'research-colleague.py'): h.adv})
        mods.start()
        self.addCleanup(mods.stop)
        fixture = mock.patch.object(h.adv, 'invoke', return_value=dict(advice=self.body))
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_supervisor_survives_failed_worker_and_reprepare_without_lens_lookup(self):
        paid = self.start()
        td, plan, text = self.prepare('one')
        self.assertEqual(text.count(self.body), 1)
        self.assertTrue(plan.get('lens_frame'))
        self.assertNotIn('colleague', plan['lens_frame'])
        key = plan['patrol_prompt']['key']
        h.w.prepare(td, td/'input.md', td/'prompt.md', engine='claude', run_pi_arbiter=True)
        self.assertEqual((td/'prompt.md').read_text(encoding='utf-8').count(self.body), 1)
        self.settle(td, rc=1)
        self.assertNotIn('supervisor_notice', h.adv.lc.load_json(td/'work-settlement.json', {}))
        td, plan, text = self.prepare('retry')
        self.assertEqual(text.count(self.body), 1)
        self.assertFalse(h.adv.lc.patrol_notice(self.root, td))
        self.settle(td)
        self.assertEqual(h.adv.lc.load_json(td/'work-result.json', {})['presented_colleague_key'], key)
        self.assertEqual(h.adv.lc.load_json(td/'work-settlement.json', {})['supervisor_notice'], key)
        self.assertNotIn(self.body, self.prepare('after')[2])
        self.assertEqual(paid.call_count, 1)

    def test_structured_advice_uses_existing_discovery_after_delivery(self):
        self.body = json.dumps(dict(deliverable_kind='discovery', next_action='Which state is missing?')) + '\nRethink.'
        paid = self.start()
        td, plan, _ = self.prepare('sync')
        self.settle(td, next_task={'kind':'experiment','objective':'Old plan for another sweep.'})
        nt, fresh, text = self.prepare('fresh')
        self.assertTrue(fresh['explicit_discovery'])
        self.assertEqual(fresh['session_action'], 'fresh')
        self.assertIn('Which state is missing?', text)
        self.assertNotIn('Old plan for another sweep.', text)
        self.settle(nt)
        self.assertFalse(self.prepare('next')[1]['explicit_discovery'])
        self.assertEqual(paid.call_count, 1)

    def test_live_patrol_question_reaches_discovery_without_worker_request(self):
        paid = self.start()
        td, plan, _ = self.prepare('live')
        lc = h.adv.lc
        folder = Path('.lemvo-colleague')
        with lc.locked_file(folder/'decisions.lock'):
            lc.queue_supervisor(folder, dict(scope=plan['patrol_scope'], key='d'*64, turn_id=td.name,
                                             decision=plan['patrol_evidence'],
                                             advice='Examine alternatives.', discovery_question='Which feedback is usable?'))
        self.assertIn('Examine alternatives.', lc.patrol_notice(self.root, td))
        self.settle(td, next_task={'kind':'research','objective':'Continue tuning.'})
        nt, fresh, text = self.prepare('fresh')
        self.assertTrue(fresh['explicit_discovery'])
        self.assertIn('Which feedback is usable?', text)
        self.assertNotIn('Continue tuning.', text)
        self.assertEqual(paid.call_count, 1)

    def test_patrol_question_is_scoped_to_the_observed_evidence(self):
        self.body = json.dumps(dict(deliverable_kind='discovery',next_action='Outdated question?'))
        self.start()
        td, plan, _ = self.prepare('old')
        self.settle(td)
        self.assertTrue(h.adv.lc.load_json(h.w.COMMITMENT_STATE,{})['pending_discovery_request'])
        h.write_ledger(h.row(role='baseline'),h.row('new_arm',0.88,outcome='KEEP'))
        nt, plan, _ = self.prepare('new-data')
        self.assertFalse(plan['explicit_discovery'])

    def test_live_reopen_coalesces_with_worker_choice(self):
        self.start()
        td, plan, _ = self.prepare('live')
        lc = h.adv.lc
        folder = Path('.lemvo-colleague')
        with lc.locked_file(folder/'decisions.lock'):
            lc.queue_supervisor(folder, dict(scope=plan['patrol_scope'], key='b'*64, turn_id=td.name,
                                             advice='Reconsider.', discovery_question='Patrol question'))
        self.assertIn('Reconsider.', lc.patrol_notice(self.root, td))
        self.settle(td, next_task=dict(kind='discovery', objective='New worker question'))
        nt, fresh, text = self.prepare('fresh')
        self.assertTrue(fresh['explicit_discovery'])
        self.assertIn('New worker question', text)
        self.settle(nt)
        self.assertFalse(self.prepare('done')[1]['explicit_discovery'])

    def test_late_patrol_does_not_overwrite_sync_reply_or_forge_its_receipt(self):
        self.start()
        td, plan, _ = self.prepare('pending')
        lc = h.adv.lc
        folder = Path('.lemvo-colleague')
        later = dict(scope=plan['patrol_scope'], key='c'*64, turn_id=td.name, advice='Separate result.')
        with lc.locked_file(folder/'decisions.lock'):
            lc.queue_supervisor(folder, later)
            lc.queue_supervisor(folder, later)
        self.assertIn(later['advice'], lc.patrol_notice(self.root, td))
        self.assertFalse(lc.patrol_notice(self.root, td))
        (td/'prompt.md').write_text('Replacement')
        self.settle(td)
        self.assertEqual(lc.load_json(td/'work-settlement.json', {})['supervisor_notice'], later['key'])
        nt, _, text = self.prepare('after')
        self.assertEqual(text.count(self.body), 1)
        self.assertNotIn(later['advice'], text)
        self.settle(nt)
        self.assertEqual(lc.load_json(folder/'patrol.json', {})['committed'], nt.name)

    def test_both_channels_acknowledged_only_at_success(self):
        self.start()
        td, plan, text = self.prepare('same')
        lc = h.adv.lc
        key = plan['patrol_prompt']['key']
        folder = Path('.lemvo-colleague')
        with lc.locked_file(folder/'decisions.lock'):
            lc.queue_supervisor(folder, dict(scope=plan['patrol_scope'], key='a'*64, turn_id=td.name,
                                             advice='Second independent result.'))
        self.assertIn('Second independent result.', lc.patrol_notice(self.root, td))
        self.assertNotIn('committed', lc.load_json(folder/'patrol.json', {}))
        self.settle(td)
        self.assertEqual(lc.load_json(td/'work-settlement.json', {})['supervisor_notices'], [key,'a'*64])
        h.w.settle(td, 0)
        self.assertNotIn(self.body, self.prepare('after')[2])


    def test_upgrade_with_another_review_reserved_recovers_full_legacy_response(self):
        paid = self.start()
        td, plan, _ = self.prepare('old')
        lc = h.adv.lc
        key = plan['colleague_key']
        plan.pop('patrol_prompt')
        plan['lens_frame']['colleague'] = self.body[:900]
        h.put(td/'context-plan.json', plan)
        (Path('.lemvo-colleague')/'patrol.json').unlink()
        self.settle(td)
        reserved = self.root/'turns'/'reserved'
        reserved.mkdir()
        h.put(reserved/'supervisor-packet.json', {})
        (reserved/'input.md').write_text('Continue research.')
        with mock.patch.dict(h.os.environ, LEMVO_TURN_DIR=str(reserved), LEMVO_TURN_ID=reserved.name):
            h.w.prepare(reserved, reserved/'input.md', reserved/'prompt.md', engine='claude', run_pi_arbiter=True)
            self.assertEqual((reserved/'prompt.md').read_text(encoding='utf-8').count(self.body), 1)
            self.settle(reserved)
        self.assertEqual(lc.load_json(reserved/'work-settlement.json', {})['supervisor_notice'], key)
        self.assertNotIn(self.body, self.prepare('following')[2])
        self.assertEqual(paid.call_count, 1)


@unittest.skipUnless(h.sys.platform.startswith('linux'), 'needs Linux controller')
class Adapter(unittest.TestCase):
    def exercise(self, engine):
        import runtime_dispatch_test as d
        case = d.Dispatch()
        case.setUp()
        self.addCleanup(case.doCleanups)
        (case.p/'.lemvo-mode').write_text('unattended\n')
        (case.p/'logs').mkdir()
        rows = [h.row(role='baseline'), h.row('slice', 0.35, purpose='diagnostic', outcome='reversal')]
        (case.p/'logs/experiments.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
        stub = r'''
if '--no-session-persistence' in args or '--ephemeral' in args:
    assert 'notable_contrasts' in sys.stdin.read()
    assert 'LEMVO_TURN_DIR' not in os.environ
    advice = 'Use a disjoint control. ' * 55 + 'Check the transfer.'
    if '--ephemeral' in args:
        print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text=advice))))
        print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=18))))
    else:
        print(json.dumps(dict(result=advice,usage=dict(input_tokens=18))))
    sys.exit(0)
'''
        for binary in ('claude','codex'):
            (case.bin/binary).write_text(d.FAKE.replace('message=args[', stub+'\nmessage=args['))
        run = case.adapter(engine, LEMVO_MANAGED_ROOT=str(case.p), LEMVO_MESSAGE_KIND='runtime',
                           HOME=str(case.p), LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1',
                           LEMVO_QUOTA_DIR=str(case.p/'quota'), CLAUDE_PERMS_EXTRA='')
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-1200:])
        plan = case.plans()[0]
        self.assertEqual(case.calls()[0]['message'].count('Use a disjoint control. ' * 55 + 'Check the transfer.'), 1)
        marker = h.adv.lc.load_json(case.p/'turns'/plan['turn_id']/'work-settlement.json', {})
        self.assertEqual(marker.get('supervisor_notice'), plan['colleague_key'])
        self.assertEqual(h.adv.lc.load_json(case.p/'.lemvo-colleague/patrol.json', {}).get('committed'), plan['turn_id'])

    def test_claude(self):
        self.exercise('claude')

    def test_codex(self):
        self.exercise('codex')


class LensComparisonHandoff(unittest.TestCase):
    setUp = h.Continuity.setUp

    @staticmethod
    def pairs():
        return [h.row('control_1', .62, family_id='plain', seed=1),
                h.row('method_1', .83, family_id='new', seed=1, baseline_exp_id='control_1'),
                h.row('control_2', .72, family_id='plain', seed=2),
                h.row('method_2', .66, family_id='new', seed=2, baseline_exp_id='control_2')]

    def test_reversal_uses_current_explicit_pairs_and_keeps_draft_independent(self):
        xp, lens = h.load('lens-experience'), h.load('lemvo-lens')
        rows = self.pairs()
        cv = h.ev.comparison_view(rows)
        for current in rows[2:]:
            query = xp.context(cv, rows, 'goal', current=[current])
            gap = lens.join_contrast(self.root, query, 'goal', local_only=True)
            self.assertEqual(gap['values'][0][1:], [.66, .72])
            self.assertEqual(gap['values'][1][1:], [.83, .62])
            self.assertIsNone(lens.join_contrast(self.root, query, 'goal', [gap['ref']]))
        with mock.patch.object(lens, '_method_lead', side_effect=AssertionError('premature retrieval')):
            for stage,view,show in [('result',{},True), ('result',{'outstanding_comparisons':1},False),
                                    ('discovery',{},False)]:
                text, meta = lens.design_packet(stage, {}, view, {}, 'goal', choice_gap=gap,
                                                comparison_view=cv, draft_only=True)
                self.assertEqual('Paired rank reversal' in text, show)
                if show:
                    self.assertIn('matched comparison', text)
                    self.assertIn(gap['ref'],meta['shown_lens_refs'])

    def test_reversal_never_joins_an_unrelated_arm_or_unpaired_seed(self):
        xp = h.load('lens-experience')
        rows = self.pairs() + [h.row('other',.23,family_id='other',seed=3)]
        query = xp.context(h.ev.comparison_view(rows),rows,'goal',current=rows[-1:])
        self.assertFalse(query.get('contrast'))
        rows[3].pop('baseline_exp_id')
        query = xp.context(h.ev.comparison_view(rows),rows,'goal',current=rows[3:4])
        self.assertFalse(query.get('contrast'))

    def test_settled_change_reaches_challenge_without_old_proposal(self):
        settled = dict(concrete_delta=dict(changed_input='prefix', changed_decision='score jointly'),
                       next_task={'objective':'unexecuted draft'})
        prior = h.w._settled_method(settled,'compare held-out actions')
        self.assertIn('score jointly',prior)
        self.assertIn('compare held-out actions',prior)
        self.assertNotIn('unexecuted draft',prior)
        lens = h.load('lemvo-lens')
        with mock.patch.object(lens,'_local_sources',return_value=([dict(ref='m1',excerpt='context')],[])):
            text, meta = lens.challenge_packet(self.root, prior, {})
        self.assertIn('next_task.expected_evidence', text)
        self.assertEqual(meta['lens_refs'],['m1'])


if __name__ == '__main__':
    unittest.main()
