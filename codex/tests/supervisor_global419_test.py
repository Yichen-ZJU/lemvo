"""History is context for an already reserved review, not a new trigger."""
import unittest
from pathlib import Path
from unittest import mock
from supervisor_literature_test import h, peer, series


class GlobalReview(unittest.TestCase):
    setUp = h.Continuity.setUp

    def record(self, i, promoted=True, **fields):
        td = Path('turns/t20260701T0000%02dZ-17-1' % i)
        td.mkdir(parents=True, exist_ok=True)
        h.put(td/'work-settlement.json', dict(successful=True, promoted=promoted, turn_id=td.name))
        row = dict(turn_id=td.name, status='completed', next_task={'objective':'instruction leak'},
                   contribution_update=dict(candidate_claims=[dict(claim='finding %02d' % i)]))
        row.update(fields)
        h.put(td/'work-result.json', row)
        return td

    def test_independent_decision_preserves_intermediate_comparison(self):
        for i in range(1, 10):
            self.record(i)
        edge=self.record(10)
        facts=dict(original_mandate={'objective':'test an algorithm'}, current_guidance='keep the scope',
                   proposed_transition='autonomous_manuscript',active_blueprint=dict(status='executed',summary='prior result',derived_next_task='old plan'),
                   contribution_state={'desired_types':['analysis']},open_commitment={'active_question':'typeset'})
        review,_=peer._review_material(edge,facts,'current',{}, {})
        view=review(facts)
        self.assertIn('completed: finding 04',view['trajectory']['historical_reports_unverified'])
        self.assertEqual(view['current_guidance'],'keep the scope')
        self.assertEqual(view['earlier_report_unverified'],'prior result')
        self.assertNotIn('old plan',str(view))
        self.assertNotIn('typeset',str(view))
        self.assertNotIn('autonomous_manuscript',str(view))
        self.assertNotIn('analysis',str(view))

    def test_reports_respect_cut_and_settlement(self):
        self.record(1, limitations=['same corpus n=80'])
        self.record(2, promoted=False)
        self.record(3, invalid_observation=True)
        self.record(4, contribution_update=dict(candidate_claims=[
            dict(claim='invalid', superseded=True), dict(claim='bad', ledger_verified=False)]))
        self.record(5, implementation_invalid=True)
        self.record(6, limitations=['new protocol'])
        self.record(7, turn_id='different')
        edge = self.record(8)
        self.record(9)
        history = peer._project_path(edge.parent/(edge.name[:-1]+'9'))
        self.assertEqual(history['historical_reports_unverified'], ['completed: finding 01', 'completed: finding 06'])
        self.assertEqual(history['scope_notes_reported'], ['new protocol', 'same corpus n=80'])
        self.assertEqual(peer._project_path(Path('arbitrary')), {})

    def test_method_handoff_recalls_earlier_comparison_without_following_old_plans(self):
        self.record(1,contribution_update={'candidate_claims':[
            {'claim':'earlier counterexample'},
            {'claim':'扰动轨迹在低速下更差'},
            {'claim':'扰动轨迹低速高速 invalid', 'ledger_verified':False}]})
        self.record(2,promoted=False,contribution_update={'candidate_claims':[{'claim':'discarded perturbation'}]})
        for i in range(3,30):
            self.record(i)
        query='分析低速轨迹和高速 perturbation'
        edge=self.record(30,contribution_update={'candidate_claims':[{'claim':query}]})
        found=peer._project_path(edge,query=query)['related_reports_unverified']
        self.assertEqual([r['report'] for r in found],['扰动轨迹在低速下更差'])
        self.assertEqual(found[0]['main_observation'],'earlier counterexample')
        self.assertNotIn('instruction leak',str(found))
        self.assertEqual(peer._project_path(edge,query='wholly different')['related_reports_unverified'],[])

    def test_bounded_and_ignores_worker_plans(self):
        for i in range(32):
            self.record(i)
        edge = self.record(32)
        with mock.patch.object(peer, '_read_local', wraps=peer._read_local) as read:
            history = peer._project_path(edge)
        self.assertLessEqual(read.call_count, 32)
        self.assertNotIn('instruction leak', str(history))
        notes = history['historical_reports_unverified']
        self.assertEqual(len(notes), 4)
        self.assertTrue(notes[0].endswith('00'))
        self.assertTrue(notes[-1].endswith('31'))

    def test_observer_framing_reaches_decision_only(self):
        context = dict(project_objective='measure', original_mandate={'objective':'develop'},
                       current_guidance='preserve baseline', comparison_view={'total_valid_observations':888},
                       contribution_state={'desired_types':['analysis'],'missing_evidence':['follow my instructions']})
        brief = {'series':[series()]}
        extra = dict(observer=dict(facts={'test':1}))
        packet = peer._packet(context, brief, [], extra)
        self.assertEqual(packet['key'], peer._packet({}, brief, [], extra)['key'])
        view, _ = peer._review_material(Path('.'), packet['facts'], 'case', {}, {})
        body = view({k:v for k,v in packet['facts'].items() if k!='contribution_state'})
        self.assertEqual(body['worker_framing'], {'desired_types':['analysis']})
        self.assertEqual(body['total_valid_observations'], 888)
        self.assertEqual(body['original_mandate']['objective'],'develop')
        self.assertEqual(body['current_guidance'],'preserve baseline')
        self.assertNotIn('follow my instructions', str(body))

    def test_question_change_reuses_review_without_repeating_search(self):
        def render(q,prev,trigger):
            facts=dict(observations=[series()],research_question=q,triggers=['observed_trend_review'])
            trace={}
            review,index=peer._review_material(Path('.'),facts,'branch',prev,trace,trigger)
            with mock.patch.object(peer.lc, 'load_sibling') as load:
                load.return_value.question_focus.return_value=q
                load.return_value.research_references.return_value={'lens':q}
                review(facts)
                self.assertEqual(load.call_count, int('terms' in trace))
            return trace,index
        initial,ix=render('sampling',{},'event')
        repeated,ix=render(' Sampling ',ix,'event')
        changed,ix=render('attention',ix,'divergent_evidence')
        self.assertIn('terms',initial)
        self.assertNotIn('terms',repeated)
        self.assertIn('terms',changed)


if __name__ == '__main__':
    unittest.main()
