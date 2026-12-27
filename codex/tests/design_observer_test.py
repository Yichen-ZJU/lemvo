"""Offline comparison integrity, local recovery and opt-in single-observer regression."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h

w, peer = h.w, h.adv

SCRIPT = """
def rank_items(samples, more, model):
    pool = samples + more
    ids = [item["class"] for item in pool]
    first = rank(model, pool, ids)
    new_ids = [invert(item["class"]) for item in samples]
    second = rank(model, samples, new_ids)
    return first, second
"""

def pair(left='a', right='a', **kw):
    return dict(dict(left_input=left*64, right_input=right*64, comparison='audio',
                     expect='input_changed', left_target=0, right_target=1), **kw)


class ObserverTests(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def previous(self, refs=(), **kw):
        td, _, _ = self.prepare('origin')
        self.settle(td, artifact_refs=list(refs), **kw)
        h.write_ledger(h.row(role='baseline'), h.row('new', 0.75))

    def patch(self):
        ctx = mock.patch.dict(w._MOD_CACHE, {str(h.T/'research-colleague.py'): peer})
        ctx.start()
        self.addCleanup(ctx.stop)
        os.environ['LEMVO_COLLEAGUE'] = 'auto'
        ctx = mock.patch.object(peer, 'invoke', return_value=dict(advice='Read the actual waveform.',usage={'input_tokens':123}))
        call = ctx.start()
        self.addCleanup(ctx.stop)
        return call

    def test_local_source_lead_and_repair(self):
        Path('impl.py').write_text(SCRIPT)
        self.previous(['impl.py'])
        td, plan, prompt = self.prepare('analysis')
        self.assertIn('Overlapping inputs', prompt)
        self.assertNotIn('colleague_packet',plan)
        self.assertNotIn('invert(item',prompt)
        self.assertNotIn('rank_items',str(plan['design_observation']))
        self.assertEqual(plan['design_observation']['facts']['shared_cohort_changed_projection'][0]['call_lines'],[[5,7]])
        self.settle(td, artifact_refs=['impl.py'])
        h.write_ledger(h.row(role='baseline'), h.row('new', 0.75), h.row('more',0.72))
        _, _, prompt = self.prepare('unchanged')
        self.assertNotIn('Overlapping inputs',prompt)
        self.assertFalse(peer._source_contrasts(SCRIPT.replace('in samples]', 'in others]').replace('model, samples,','model, others,')))

    def test_trace_and_observer_survive_retry_but_not_consumed_twice(self):
        h.put('audio.json',dict(contrast_pairs=[pair(),pair('a','b')]))
        self.previous(['audio.json'])
        call = self.patch()
        td, plan, prompt = self.prepare('a')
        self.assertIn('1/2 mismatches',prompt)
        self.assertIn('Read the actual waveform.',prompt)
        self.assertEqual(plan['colleague_trigger'],'design_observation')
        self.assertNotIn('colleague',plan.get('lens_frame',{}))
        self.assertNotIn('a'*64,str(call.call_args))
        self.assertIn('design_observation',str(call.call_args))
        self.settle(td, rc=1)
        td, plan, prompt = self.prepare('retry')
        self.assertIn('Read the actual waveform.',prompt)
        self.assertTrue(plan['colleague_cached'])
        self.settle(td,artifact_refs=['audio.json'])
        _, _, prompt = self.prepare('next')
        self.assertNotIn('Read the actual waveform.', prompt)
        self.assertNotIn('DESIGN OBSERVATION', prompt)
        self.assertEqual(call.call_count,1)

    def test_inline_reports_local_only(self):
        h.put('x.json',dict(contrast_pairs=[pair(),pair(right='b',expect='input_equal')]))
        self.previous(['x.json'])
        call=self.patch()
        Path('.lemvo-delegation').write_text('inline')
        _,plan,prompt=self.prepare('b')
        self.assertIn('identical inputs with different targets',prompt)
        self.assertNotIn('colleague_packet',plan)
        self.assertEqual(call.call_count,0)

    def test_stale_or_wrong_scope_never_revives_conclusion(self):
        self.previous(concrete_delta='Reservoir sampling',invalid_observation=True)
        self.survey()
        _,plan,prompt=self.prepare('review')
        self.assertNotIn('prior_method_lookup',plan)
        self.assertNotIn('design_observation',plan)

    def survey(self):
        Path('literature').mkdir()
        h.put('literature/survey.json',dict(schema='lemvo-survey-v1',focus=['2512.01010'],
              papers=[dict(paper_id='2512.01010',title='Reservoir sampling',
              abstract='Reservoir sampling preserves records across delayed arrivals.')]))

    def test_method_recovered_without_optional_challenge_command(self):
        self.survey()
        self.previous(concrete_delta='Reservoir sampling of delayed arrivals')
        td, plan, prompt = self.prepare('review')
        self.assertEqual('shown',plan.get('prior_method_lookup'))
        self.assertIn('arXiv:2512.01010',prompt)
        self.assertIn('arXiv:2512.01010',plan['presented_lens_refs'])
        self.assertFalse(list(td.glob('lens-display*')))
        self.assertNotIn('prior_method_lookup',self.prepare('user', user='Please explain the manuscript.')[1])

    def test_no_fabricated_pair_evidence_or_private_content(self):
        self.assertEqual([],peer._paired_summary([{},pair(right='short'),pair(expect='why'),pair(left='g')]))
        self.assertFalse(peer._paired_summary([pair(expect='input_equal')])[0]['mismatches'])
        self.assertFalse(peer._paired_summary([pair(right='b')])[0]['mismatches'])
        for p in ('../file.json','/outside.json','.missing','\\0.json'):
            self.assertEqual({},peer._read_local(p,100))
        h.put('bad.json',dict(retracted=True,contrast_pairs=[pair()]))
        self.assertFalse(peer.observe_local(dict(artifact_refs=['bad.json'])))

    def test_elapsed_time_alone_never_triggers(self):
        def inspect(version,history,clock):
            return peer.observation({'evidence_id':version},[],{},[],history,'A','a prediction',now=clock)
        first=inspect('1',{},100)
        history=w._observation_history({},dict(design_observation=first))
        self.assertFalse(inspect('1',history,50000))
        self.assertFalse(inspect('2',history,200))
        self.assertTrue(inspect('2',history,50000))
        self.assertFalse(inspect('',history,50000))

    def test_unrelated_claim_does_not_cross_branches(self):
        self.survey()
        self.previous(concrete_delta='Reservoir sampling for delayed arrivals')
        record = w.load(w.LAST_RESULT)
        h.put(w.LAST_RESULT, dict(record,settled_method_branch='another_project_branch'))
        _,plan,_=self.prepare('other')
        self.assertNotIn('prior_method_lookup',plan)
        self.assertNotIn('design_observation',plan)

    def test_reward_is_not_the_task_outcome(self):
        h.put('measured.json', dict(contrast_pairs=[
            pair(right='b', right_decision=0, right_bonus=0.2),
            pair(right='c', right_decision=1, right_bonus=0.8)]))
        self.previous(['measured.json'], contribution_update={'candidate_claims':['Correct ordering improves.']})
        call=self.patch()
        td,plan,prompt=self.prepare('review')
        self.assertIn('1 wrong decisions',prompt)
        self.assertIn('Correct ordering improves.',str(call.call_args))
        self.assertEqual(call.call_count,1)
        self.settle(td)
        _,plan,msg=self.prepare('steady')
        self.assertNotIn('Read the actual waveform.',msg)
        self.assertEqual(call.call_count,1)

    def test_simulation_is_a_scope_reminder_and_can_be_the_goal(self):
        self.previous()
        h.write_ledger(h.row(role='baseline'),h.row('new',0.75,provenance='simulated'))
        td,plan,prompt=self.prepare('model')
        self.assertTrue(plan['design_observation']['facts']['controlled_source_present'])
        self.assertIn('controlled environment',prompt)
        self.assertFalse(plan.get('supervisor_invoked'))

    def test_source_digest_and_opt_out(self):
        Path('impl.py').write_text(SCRIPT)
        self.previous(['impl.py'])
        rec = w.load(w.LAST_RESULT)
        self.assertTrue(peer.observe_local(rec))
        with mock.patch.dict(os.environ, LEMVO_KEEP_TURN_SOURCE='0'):
            self.assertFalse(peer.observe_local(rec))
        self.assertFalse(peer.observe_local(dict(rec,settled_source_id='stale')))
        f = Path(rec['source_at_settlement'])
        doc = w.load(f)
        doc['files']['impl.py']['source'] += '# updated'
        h.put(f,doc)
        self.assertFalse(peer.observe_local(rec))

    def test_no_trigger_on_guidance_confirmation_or_wait(self):
        Path('impl.py').write_text(SCRIPT)
        self.previous(['impl.py'])
        call=self.patch()
        _,plan,_=self.prepare('user','Please interpret the measurements')
        self.assertNotIn('design_observation',plan)
        Path('research-state.yaml').write_text('research_plan:\n  stage: confirmation\n')
        self.assertNotIn('design_observation',self.prepare('protocol')[1])
        Path('.lemvo-paused').touch()
        self.assertNotIn('design_observation',self.prepare('paused')[1])
        self.assertEqual(call.call_count,0)


if __name__=='__main__':
    unittest.main()
