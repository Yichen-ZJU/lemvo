"""Delivery is independent of Lens, the worker's research choice and quota spending."""
import json
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h


class SupervisorDelivery(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)
    body = 'Measure both explanations on the same inputs. ' * 29 + 'Check the tail.'

    def proposed(self, prior='ready'):
        self.dispatch = True
        td, plan, _ = self.prepare('ask')
        self.assertTrue(plan.get('patrol_scope'))
        h.put(td/'instructions.json', dict(wait=dict(kind=prior), active={}))
        h.put(td/'result.json', dict(status='succeeded', next_action='needs_user', engine_rc=0))
        h.put(td/'work-result.json', dict(status='waiting', summary='Optional study needs a human.',
                                         next_task=dict(kind='request', objective='Run the study.')))
        with Path('research-state.yaml').open('a') as f:
            f.write('campaign_status: WAITING_USER\nruntime_wait:\n  question: Can we recruit subjects?\n')
        peer = h.w._lc.load_sibling(h.w.__file__, 'research-colleague.py', h.w._MOD_CACHE)
        fixture = mock.patch.object(peer, 'invoke', return_value=dict(advice=json.dumps(dict(
            scope='route', action='DISCOVERY', reason='Only the study needs consent.',
            objective='Test a different prediction on public data.'))))
        self.addCleanup(fixture.stop)
        return td, fixture.start()

    def test_one_review_parks_only_worker_route(self):
        td, paid = self.proposed()
        h.put(td/'supervisor-reservation.json', dict(key='earlier-review'))
        h.w.settle(td)
        h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(h.w.load(td/'wait-review.json')['outcome'], 'parked_route')
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'ready')
        self.assertEqual(h.w.load(td/'work-result.json')['status'], 'partial')
        child, plan, _ = self.prepare('reopen')
        self.assertTrue(plan['explicit_discovery'])
        self.assertEqual(plan['session_action'], 'fresh')
        self.assertIn('recruit', h.w.load(child/'work-unit.json')['parked_route']['blocked_on'])
        self.assertEqual(paid.call_count, 1)

    def test_exited_producer_rechecked_even_when_cached_live(self):
        td, paid = self.proposed()
        job = dict(run_id='done', pid=987654, pid_start='273')
        h.put(Path('.lemvo-jobs.json'), [job])
        h.put(Path('.lemvo-jobstates.json'), [dict(job, status='succeeded', producer_alive=True)])
        with mock.patch.object(h.w._lc, 'pid_alive', return_value=False):
            h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertFalse(h.w._PENDING_WAIT.exists())
        self.assertEqual(h.w.load(td/'wait-review.json')['outcome'], 'parked_route')

    def defer(self):
        td, paid = self.proposed()
        job = dict(run_id='done', pid=12345, pid_start='151')
        h.put(Path('.lemvo-jobs.json'), [job])
        h.put(Path('.lemvo-jobstates.json'), [dict(job, status='succeeded', producer_alive=True)])
        with mock.patch.object(h.w._lc, 'pid_alive', return_value=True):
            h.w.settle(td)
            self.assertFalse(h.w.review_pending_wait())
        self.assertTrue(h.w._PENDING_WAIT.is_file())
        paid.assert_not_called()
        Path('.lemvo-jobs.json').unlink()
        return td, paid

    def test_reconciled_wait_preserves_siblings_and_recovers_once(self):
        td, paid = self.defer()
        h.put(Path('.lemvo-jobs.json'), [dict(run_id='sibling')])
        for status in ('running','exit_pending'):
            h.put(Path('.lemvo-jobstates.json'), [dict(run_id='sibling',status=status)])
            h.w.settle(td)
            paid.assert_not_called()
            self.assertTrue(h.w._PENDING_WAIT.exists())
        Path('.lemvo-jobs.json').unlink()
        self.assertTrue(h.w.review_pending_wait())
        self.assertFalse(h.w.review_pending_wait())
        h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'ready')

    def test_deferred_review_stays_on_original_transport(self):
        td, paid = self.defer()
        Path('.lemvo-engine').write_text('codex')
        self.assertFalse(h.w.review_pending_wait())
        paid.assert_not_called()
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')

    def test_changed_authority_cancels_deferred_review(self):
        td, paid = self.defer()
        Path('CHARTER.md').write_text('Need approval for all future work.')
        self.assertFalse(h.w.review_pending_wait())
        self.assertFalse(h.w._PENDING_WAIT.exists())
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        paid.assert_not_called()

    def test_recovery_is_scoped_and_does_not_repeat(self):
        td, paid = self.proposed()
        h.put(td/'receipt-index.json', dict(receipts=[dict(run_id='x',status='succeeded')]))
        (td/'engine-stdout.jsonl').write_text(json.dumps(dict(type='result', permission_denials=[
            dict(tool_name='Bash',tool_input=dict(command='python3 /private/foo.py --secret hidden'))])))
        paid.return_value = dict(advice=json.dumps(dict(scope='execution',action='RECOVER',
            reason='The output is delivered.', objective='Verify the existing summary.')))
        self.assertEqual(h.w.settle(td)['next_task']['kind'], 'execution_recovery')
        facts = paid.call_args[0][0]['execution']
        self.assertEqual(facts['delivered_count'], 1)
        self.assertEqual(facts['denied_tool_shapes'], ['Bash python3 foo.py'])
        self.assertNotIn('hidden', json.dumps(facts))
        child, plan, prompt = self.prepare('continue')
        self.assertFalse(plan['explicit_discovery'])
        self.assertEqual(h.w.load(child/'work-unit.json')['objective_source'], 'supervisor-wait-review')
        self.assertIn('Verify the existing summary.', prompt)
        self.assertIn('No permissions changed', prompt)
        h.put(child/'instructions.json', dict(wait=dict(kind='ready'),active={}))
        h.put(child/'result.json', dict(status='succeeded', next_action='needs_user', engine_rc=0))
        h.put(child/'work-result.json', dict(status='waiting',summary='Analyzer actually denied.'))
        state = Path('research-state.yaml')
        state.write_text(state.read_text().replace('campaign_status: ACTIVE','campaign_status: WAITING_USER'))
        h.w.settle(child)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')

    def test_recovery_without_evidence_cannot_release(self):
        td, paid = self.proposed()
        h.put(td/'receipt-index.json', dict(receipts=[{},dict(run_id='job',status='failed'),
              dict(run_id='job',trigger='runtime-advisory',status='succeeded')]))
        paid.return_value = dict(advice=json.dumps(dict(scope='execution',action='RECOVER',
            reason='Try again.', objective='Retry the tool.')))
        h.w.settle(td)
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        self.assertFalse(h.w.review_pending_wait())
        self.assertEqual(paid.call_count, 1)


    def test_inflight_patrol_does_not_spend_the_stop_ticket(self):
        td, paid = self.proposed()
        decisions = Path('.lemvo-colleague/decisions.json')
        h.put(decisions, dict(in_flight=dict(pid=h.w.os.getpid())))
        h.w.settle(td)
        self.assertTrue(h.w._PENDING_WAIT.is_file())
        self.assertFalse((td/'wait-reservation.json').exists())
        paid.assert_not_called()
        h.put(decisions, {})
        self.assertTrue(h.w.review_pending_wait())
        self.assertFalse(h.w.review_pending_wait())
        self.assertEqual(paid.call_count, 1)

    def test_interrupted_ack_stages_without_spending_or_reopening_old_waits(self):
        td, paid = self.proposed()
        plan = h.w.load(td/'context-plan.json')
        h.put(td/'context-plan.json', dict(plan, review_proposed_stop=False))
        h.w._recover_stop(td)
        self.assertFalse(h.w._PENDING_WAIT.exists())
        h.put(td/'context-plan.json', plan)
        h.w._recover_stop(td)
        self.assertTrue(h.w._PENDING_WAIT.exists())
        self.assertTrue(h.w.load(td/'work-settlement.json')['promoted'])
        paid.assert_not_called()
        self.assertTrue(h.w.review_pending_wait())
        h.w._recover_stop(td)
        self.assertFalse(h.w.review_pending_wait())
        self.assertEqual(paid.call_count, 1)

    def test_no_review_of_sticky_wait(self):
        td, paid = self.proposed(prior='human')
        h.w.settle(td)
        paid.assert_not_called()
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')

    def test_no_clearance_on_protected_or_superseded_wait(self):
        td, paid = self.proposed()
        state = Path('research-state.yaml')
        orig = state.read_text()
        runtime, plan = [h.w.load(td/f) for f in ('result.json','context-plan.json')]
        h.put(h.w.LAST_RESULT, dict(turn_id=td.name))
        for extra in ('status: HOLD', 'root_status: WAITING_USER', 'measurement_state: WAITING_RESOURCE',
                      '  authority: user_explicit', '  protected: true',
                      'budget:\n  unit: usd\n  cap_source: user\n  cap_authorized: yes\n  used: 10\n  total_cap: 10',
                      'research_plan:\n  stage: confirmation'):
            state.write_text(orig + extra + '\n')
            h.w._review_proposed_wait(td, plan, runtime, {}, h.w._load_strategy_module())
            paid.assert_not_called()
            self.assertEqual(state.read_text(), orig + extra + '\n')
        state.write_text(orig)
        def steer(*args, **kw):
            Path('.lemvo-steer-queue').mkdir()
            Path('.lemvo-steer-queue/q-user.md').write_text('Do not continue.')
            return paid.return_value
        paid.side_effect = steer
        h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(state.read_text(), orig)

    def test_new_authorization_gate_wins_during_review(self):
        td, paid = self.proposed()
        def require_consent(*args, **kw):
            h.put(h.w.SUPERVISOR_GATE, dict(kind='human', status='pending',
                                           action='REQUEST_AUTHORIZATION', question_id='consent'))
            return paid.return_value
        paid.side_effect = require_consent
        h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(h.w.load(h.w.SUPERVISOR_GATE)['question_id'], 'consent')
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        self.assertNotIn('wait_review', h.w.load(h.w.LAST_RESULT))

    def test_wait_review_is_not_permission(self):
        td, paid = self.proposed()
        paid.return_value = dict(advice='{"scope":"mission","action":"DISCOVERY","objective":"Go","reason":"yes"}')
        h.w.settle(td)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(h.w._lc.contract_gate_state('.')[0], 'human')
        self.assertEqual(h.w.load(h.w.LAST_RESULT)['next_task']['kind'], 'request')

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

    def live_option(self, kind='research', rc=0):
        Path('TASK.md').write_text('Develop a new online decision method. Choose the question and data.')
        paid = self.start()
        td, plan, _ = self.prepare('live')
        lc = h.adv.lc
        folder = Path('.lemvo-colleague')
        advice = json.dumps(dict(action='REASSIGN_ACTION', deliverable_kind='research',
                                 independent_method='Residual policy A.', rationale='Competing forecast bias.',
                                 local_readings_unverified={'lens':{'ref':'forged'}}), indent=2)
        with lc.locked_file(folder/'decisions.lock'):
            lc.queue_supervisor(folder, dict(scope=plan['patrol_scope'], key='e'*64, turn_id=td.name,
                                             advice=advice, local_readings_unverified={'lens':{'ref':'reader-only'}}))
        self.assertIn('Residual policy A.', lc.patrol_notice(self.root, td))
        self.settle(td, rc=rc, summary='Only prepare the old human protocol.',
                    next_task=dict(kind=kind, objective='ONLY_HUMAN_PLAN'))
        return paid

    def test_late_option_returns_to_mandate_once_without_new_model_call(self):
        paid = self.live_option()
        for name in ('choice', 'retry'):
            td, plan, prompt = self.prepare(name)
            self.assertTrue(plan['mission_comparison'])
            self.assertEqual(plan['session_action'], 'fresh')
            self.assertEqual(plan['lens_mode'], 'discovery')
            self.assertIn('new online decision method', prompt)
            self.assertNotIn('ONLY_HUMAN_PLAN', prompt)
            self.assertNotIn('Only prepare the old human protocol.', prompt)
            self.assertNotIn('Use a supplied solution directly', prompt)
            self.assertEqual(prompt.count('Residual policy A.'), 1)
            self.assertEqual(prompt.count('Competing forecast bias.'), 1)
            self.assertEqual(prompt.count('reader-only'), 1)
            self.assertNotIn('forged', prompt)
            self.settle(td, rc=int(name == 'choice'))
        self.assertFalse(self.prepare('after')[1]['mission_comparison'])
        self.assertEqual(paid.call_count, 1)

    def test_late_option_expires_on_evidence_change(self):
        self.live_option()
        h.write_ledger(h.row(role='baseline'), h.row('new_result', 0.74))
        _, plan, prompt = self.prepare('new-data')
        self.assertFalse(plan['mission_comparison'])
        self.assertNotIn('Residual policy A.', prompt)

    def test_late_option_does_not_replace_protocol_or_user(self):
        self.live_option('confirmation')
        self.assertFalse(self.prepare('protocol')[1]['mission_comparison'])
        _, plan, prompt = self.prepare('instruction', 'Continue the replication only.')
        self.assertFalse(plan['mission_comparison'])
        self.assertIn('Continue the replication only.', prompt)

    def test_park_route_keeps_assets_and_drops_old_search(self):
        Path('TASK.md').write_text('Find an approach to long-horizon control.')
        Path('baseline.json').write_text('[]')
        td, _, _ = self.prepare('path')
        self.settle(td, artifact_refs=['baseline.json'], public_query='obsolete search',
                    next_task=dict(kind='discovery', blocked_on='New annotations for route A'))
        nt, plan, prompt = self.prepare('reframe')
        self.assertTrue(plan['explicit_discovery'])
        self.assertIn('long-horizon control', prompt)
        self.assertIn('New annotations for route A', prompt)
        self.assertIn('baseline.json', prompt)
        self.assertNotIn('obsolete search', prompt)
        self.settle(nt, next_task=dict(kind='experiment', objective='Try approach B'))
        self.assertFalse(self.prepare('proceed')[1]['explicit_discovery'])
        self.assertEqual(Path('baseline.json').read_text(), '[]')

    def test_parked_discovery_aliases_retain_only_supplied_focus(self):
        td, _, _ = self.prepare('aliases')
        for kind in ('Discovery','REOPEN_DISCOVERY','rediscovery'):
            for objective in ('','How could a different sensor resolve this?'):
                obj = dict(next_task=dict(kind=kind, blocked_on='path A needs consent',
                                          public_query='old query', objective=objective))
                last = h.w.clean_result(obj, td, 0)
                request = h.w._discovery_request(last, {}, {}, {}, False, 'goal')
                self.assertEqual(request['objective'], objective)
                self.assertNotIn('old query', str(request))
                self.assertEqual(request['parked_route']['blocked_on'], 'path A needs consent')

    def test_placeholder_cannot_reopen_or_propose_a_method(self):
        folder = Path('.lemvo-colleague')
        folder.mkdir()
        for i, kind in enumerate(('discovery','research')):
            advice = json.dumps(dict(deliverable_kind=kind, next_action='...', independent_method='...'))
            h.adv.lc.queue_supervisor(folder, dict(scope='same', key=str(i)*64, advice=advice))
        for note in h.adv.lc._pending_notes(folder/'patrol.json', 'same'):
            self.assertNotIn('discovery_question', note)
            self.assertNotIn('independent_method', note)

    def test_structured_reopen_accepts_multiline_but_not_quoted_examples(self):
        folder = Path('.lemvo-colleague')
        folder.mkdir()
        for i, prefix in enumerate(['Quoted example: ', '']):
            advice = prefix + json.dumps(dict(deliverable_kind='discovery', next_action='Which task?'), indent=2)
            h.adv.lc.queue_supervisor(folder, dict(scope='same', key=str(i)*64, advice=advice+'\nNotes.'))
        a, b = h.adv.lc._pending_notes(folder/'patrol.json', 'same')
        self.assertNotIn('discovery_question', a)
        self.assertEqual(b['discovery_question'], 'Which task?')

    def overdue(self, constraint=None):
        Path('TASK.md').write_text('Find a method to reduce irreversible errors.')
        td, _, _ = self.prepare('old')
        self.settle(td, next_task=dict(kind='research', objective='Prepare the same comparison.'))
        state = h.w.load(h.w.COMMITMENT_STATE)
        state.update(turns_without_scientific_evidence=5, audit_or_prep_only_streak=5,
                     active_question='How does reservoir sampling handle delayed arrivals?', blocking_constraint=constraint)
        h.put(h.w.COMMITMENT_STATE, state)
        self.dispatch = True
        peer = h.w._lc.load_sibling(h.w.__file__, 'research-colleague.py', h.w._MOD_CACHE)
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='discovery',
                     next_action='Which decisions can be changed under the existing permissions?')
        from supervisor_literature_test import LiteratureReview
        LiteratureReview.papers(self)
        with mock.patch.object(peer,'invoke',return_value=dict(advice=json.dumps(reply))) as ask, \
                mock.patch.object(peer,'_project_path', return_value={'sampled_settlements':1}):
            td, plan, prompt = self.prepare('overdue')
            self.assertEqual(ask.call_count, 1)
            if not constraint:
                body = ask.call_args[0][0]
                self.assertTrue(body['route_review'])
                self.assertIn('trajectory', body)
                self.assertIn('open_commitment', body)
                self.assertIn('reservoir', str(body.get('local_readings_unverified')))
                self.assertIn('"deliverable_kind":', ask.call_args[1]['system'])
            self.assertIn('unanswered_commitment_review',h.w.load(td/'supervisor-packet.json')['triggers'])
            return td, plan, prompt

    def test_overdue_question_can_reopen_in_same_review_slot(self):
        td, plan, prompt = self.overdue()
        self.assertTrue(plan['explicit_discovery'])
        self.assertIn('reduce irreversible errors', prompt)
        self.assertIn('Which decisions can be changed', prompt)
        self.assertNotIn('Prepare the same comparison.', prompt)
        self.settle(td)
        self.assertFalse(h.w.load(h.w.COMMITMENT_STATE).get('pending_discovery_request'))

    def test_protected_overdue_question_does_not_grant_reopen(self):
        _, plan, _ = self.overdue(dict(authority='user_explicit', protected=True, statement='Wait for approval'))
        self.assertFalse(plan['explicit_discovery'])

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
    def test_controller_review_before_sleep(self):
        self.controller_review(False)

    def test_controller_reconciles_then_resumes_pending_review(self):
        self.controller_review(True)

    def controller_review(self, defer):
        import runtime_liveness_test as live
        case = live.Liveness()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.state()
        (case.p/'TASK.md').write_text('Explore better online decisions with existing authorized data.')
        stub = r'''
if '--no-session-persistence' in args:
    data=json.load(sys.stdin)
    assert 'LEMVO_TURN_DIR' not in os.environ
    assert data['proposed_wait']=='May we recruit new subjects?'
    print(json.dumps(dict(result=json.dumps(dict(scope='route', action='DISCOVERY',
        reason='Only this protocol needs recruitment.', objective='Test a different prediction using public inputs.')))))
    sys.exit(0)
if not Path('.test-calls.jsonl').exists():
    if os.getenv('TEST_DEFER') == '1':
        job = dict(run_id='sibling',name='sibling',done_file='sibling.json')
        Path('.lemvo-jobs.json').write_text(json.dumps([job]))
        Path('sibling.json').write_text(json.dumps(dict(run_id='sibling',status='succeeded',rc=0)))
    state=Path('research-state.yaml')
    state.write_text(state.read_text().replace('campaign_status: ACTIVE','campaign_status: WAITING_USER')
        +'\nruntime_wait:\n  question: May we recruit new subjects?\n')
    (Path(os.environ['LEMVO_TURN_DIR'])/'work-result.json').write_text(json.dumps(
        dict(status='waiting',summary='Proposed an optional study.')))
else:
    Path('CAMPAIGN-DONE').touch()
'''
        case.fake.write_text(live.FAKE.replace('msg=args[', stub+'\nmsg=args['))
        proc = case.start('--engine','claude','--mode','unattended','--max-turns','2',
                          HOME=str(case.root), LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1', TEST_DEFER=str(int(defer)))
        ended = case.until(lambda: proc.poll() is not None, timeout=40)
        turns = sorted((case.p/'turns').glob('*/context-plan.json'))
        diagnostics = [(str(f.name),f.read_text()[:320]) for f in (case.p/'turns').glob('*/wait-*.json')]
        self.assertTrue(ended and len(turns)==2 and len(case.calls())==2, (diagnostics, len(turns)))
        self.assertEqual(h.w.load(turns[0].parent/'wait-review.json')['outcome'], 'parked_route')
        if defer:
            self.assertEqual(h.w.load(turns[0].parent/'wait-review-state.json')['outcome'], 'deferred')
            self.assertFalse((case.p/'.lemvo-wait-review.pending.json').exists())
        self.assertTrue(h.w.load(turns[1])['explicit_discovery'])
        self.assertEqual(h.w.load(turns[1])['session_action'], 'fresh')
        self.assertIn('Unapproved route', case.calls()[1]['message'])
        self.assertIn('different prediction', case.calls()[1]['message'])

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
