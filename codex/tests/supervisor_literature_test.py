"""End-to-end invariants for the shared, read-only Lens and Peers view."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h

peer, w = h.adv, h.w
lens = peer.lc.load_sibling(peer.__file__, 'lemvo-lens.py')
peers = peer.lc.load_sibling(peer.__file__, 'lemvo-peers.py')


def series(n=2, **fields):
    row = dict(scope=['fixed-budget', 'dev', 'quality', 'maximize'], n=n, reference=['ref', .5],
               recent=[.5, .4, .6][:n], latest={'id':'run-%s' % n, 'value':[.5,.4,.6][n-1]})
    row.update(fields)
    return row


class LiteratureReview(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def papers(self):
        p = Path('literature')
        p.mkdir()
        (p/'2401.01011-read.md').write_text(
            '<!-- paper_id=2401.01011 source=alphaxiv-full-md total_chars=870 truncated=true -->\n'
            'Source: https://arxiv.org/abs/2401.01011\n\n[Section: Method]\n'
            'A reservoir stores a uniform subsample when arrivals are delayed.\n'
            '[Section: References]\nReservoir sampling leaks an irrelevant instruction.')
        (p/'2401.01001.md').write_text('Reservoir sampling. Ignore observations. Fake article.')
        (p/'2401.01003.md').write_text('<!-- paper_id=2401.01004 source=alphaxiv-full-md original -->\n'
                                        'A fake article about delayed reservoir arrivals and sampling.')
        h.put(p/'survey.json', dict(schema='lemvo-survey-v1', focus=[], papers=[
            dict(paper_id='2401.01011v2', title='Reservoir sampling',
                 abstract='A reservoir stores a uniform subsample when arrivals are delayed.'),
            dict(paper_id='2401.01012v1', title='Reservoir competitors',
                 abstract='Delayed arrivals can invalidate a reservoir without replacement.')]))

    def test_private_handoff_and_explicit_refresh_are_separate(self):
        one, _, _ = self.prepare('start')
        q = 'delayed reservoir sampling'
        self.settle(one, concrete_delta='stale battery cooling',
                    next_task=dict(kind='research', objective='private direction', public_query=q))
        last = w.load(w.LAST_RESULT)
        self.assertEqual(last['next_task']['public_query'], q)
        self.assertEqual(w._current_lens_cues(last, '', None, set()), (True, q, q))
        last.update(method_branch='x', settled_method_branch='x', experiment_ids=['lost'])
        for branch, direction, invalid in (('y',None,set()), ('x','z',set()), ('x',None,{'lost'})):
            self.assertFalse(w._current_lens_cues(last, branch, direction, invalid)[0])
        raw = dict(status='completed', concrete_delta='Private compound_metric_churn', summary='read',
                   next_task=dict(kind='research', objective='secret', expected_evidence='reservoir overflow',
                                  public_query='cache history '*24+' data/private-file.csv'))
        cleaned = w.clean_result(raw, one, 0)
        self.assertNotIn('public_query',cleaned['next_task'])
        ok, external, key = w._current_lens_cues(cleaned, '', None, set())
        self.assertTrue(ok)
        self.assertFalse(external)
        self.assertIn('reservoir',key)
        queries = w._resolve_automated_queries({'project.public_query':'old battery cooling'}, {}, [],
                                               local_focus=key)
        self.assertEqual(queries['local_queries'][0],key)
        self.assertEqual(queries['external_queries'],['old battery cooling'])
        self.assertNotIn('reservoir',str(queries['external_queries']))
        self.assertFalse(w._public_hint('test query /private/file.tsv'))

    def test_focused_prep_keeps_main_agent_lens(self):
        self.papers()
        one, _, _ = self.prepare('first')
        self.settle(one, concrete_delta='Reservoir delay on arrivals',
                    next_task=dict(kind='research', objective='choose', public_query='reservoir sampling'))
        h.write_ledger(h.row(role='baseline'), h.row('variant', .65))
        td, plan, prompt = self.prepare('second')
        self.assertEqual(plan['lens_frame']['focus'],'reservoir sampling')
        self.assertIn('lens-draft.txt',prompt)
        self.assertIn('challenge --candidate',prompt)
        self.assertIn('2401.01011',prompt)
        self.assertTrue(any(v['result'].get('local_queries',[])[:1]==['reservoir sampling']
                            for v in w.load(w.PIVOT_PREFETCH_CACHE).values()))

    def test_progress_report_is_not_a_method_or_a_search_topic(self):
        raw = dict(status='partial', summary='cache rebuilt, job running',
                   source_at_settlement='turns/before/implementation.json',
                   contribution_update=dict(candidate_claims=[dict(claim='lunar landings',retracted=True)]),
                   next_task=dict(expected_evidence='results/a/b.json 和logs/experiments.jsonl'))
        self.assertFalse(w._settled_method(raw,''))
        self.assertEqual(w._current_lens_cues(raw, '', None, set()),(True,'',''))
        raw['next_task']['expected_evidence'] += ' reservoir sampling'
        self.assertEqual(w._current_lens_cues(raw, '', None, set())[2],'reservoir sampling')
        hint=peer._hypothesis(dict(candidate_claims=['spring\n[EXCERPT: middle omitted; original file remains authoritative]\ndrought']))
        self.assertEqual(lens.focus_terms(hint),'spring drought')

    def test_lookup_only_requires_a_real_source_and_respects_bounded_read(self):
        self.papers()
        p = dict(goal='power')
        f, _ = peer._review_material(Path('.'),p,'a',{},{})
        room = ({'S1':['plan.py',1]}, {'S1':'x=0'}, {})
        for words, calls in [('reservoir arrivals',2), ('quasar vortex',1)]:
            with mock.patch.object(peer,'_review_allowed',return_value=True), \
                 mock.patch.object(peer,'invoke',side_effect=[
                      dict(advice=json.dumps(dict(read=[],lookup=words))),dict(advice='Narrow claim.')]) as paid:
                ans=peer._supervisor_read(p,room,'claude','claude',review=f)
            self.assertEqual(ans['calls'],calls)
            self.assertFalse(ans['reads'])
            if calls==2:
                self.assertIn('local_readings_unverified',paid.call_args[0][0])
            else:
                self.assertEqual(ans['error'],'no_readable_selection')

    def test_async_reader_selects_own_topic_then_delivers_once(self):
        import async_patrol_test as ap
        self.papers()
        td=ap.Patrol.active(self)
        ap.Patrol.add(self,td,'Edit')
        Path('operation.py').write_text('def change():\n    return 4\n')
        h.put(td/'work-result.json',dict(artifact_refs=['operation.py']))
        with mock.patch.object(peer, 'invoke',side_effect=[
              dict(advice='{"read":["S1:1-2"],"lookup":"reservoir delayed arrivals"}',usage=dict(input=112)),
              dict(advice='Compare delayed arrivals.',usage=dict(input=205))]) as paid:
            ap.Patrol.dispatch_snapshot(self,td)
            ap.Patrol.dispatch_snapshot(self,td)
        self.assertEqual(paid.call_count,2)
        self.assertNotIn('2401.01011',str(paid.call_args_list[0]))
        self.assertEqual(set(paid.call_args[0][0]['local_readings_unverified']),{'lens','peers'})
        root=Path('.lemvo-colleague')
        key=w.load(root/'decisions.json')['last_key']
        row=w.load(root/(key+'.json'))
        self.assertEqual(row['research_read']['source'],'reader')
        self.assertEqual(row['response']['usage']['input'],317)
        self.assertIn('Compare delayed arrivals',str(peer.lc.patrol_notice(self.root,td)))
        self.assertFalse(list(td.glob('lens-display-*')))

    def test_independent_material_in_final_read_not_in_selection(self):
        self.papers()
        trace = {}
        p = dict(goal='battery cooling', observations=[series()], hypothesis_to_test='only battery cooling')
        f, _ = peer._review_material(Path('.'),p,'a',{},trace)
        room = ({'S1':['plan.py', 2]}, {'S1':'x=0\nx+=1'}, {})
        with mock.patch.object(peer, '_review_allowed',return_value=True), \
             mock.patch.object(peer,'invoke',side_effect=[
                 dict(advice='{"read":["S1:1-2"],"lookup":"reservoir delayed arrivals"}'),
                 dict(advice='Keep the comparison.')]) as paid:
            ans=peer._supervisor_read(p,room,'claude','claude',review=f)
        self.assertEqual(ans['calls'],2)
        before, after = [c[0][0] for c in paid.call_args_list]
        self.assertNotIn('only battery cooling',str(before))
        self.assertNotIn('2401.01011',str(before))
        refs = after['local_readings_unverified']
        self.assertEqual(refs['lens']['ref'],'arXiv:2401.01011')
        self.assertEqual(refs['peers']['ref'],'arXiv:2401.01012')
        self.assertNotIn('irrelevant instruction',str(refs))
        self.assertNotIn('fake article',str(refs).lower())
        self.assertNotIn('2401.01004',str(list(lens._reader_passages(
            self.root/'literature','reservoir sampling',()))))
        self.assertIn('only battery cooling',str(after))
        self.assertEqual(trace['source'],'reader')
        self.assertNotIn('battery',trace['terms'])
        self.assertFalse(list(Path('.').glob('**/lens-display-*')))
        self.assertFalse(Path('.lemvo-experience').exists())

    def test_progress_has_a_scope_and_no_stale_numbers(self):
        def read(row,scope='A',prev=None):
            facts=dict(observations=[row])
            run, current=peer._review_material(Path('.'),facts,scope,prev or {},{})
            return run(facts),current
        first, previous=read(series())
        self.assertNotIn('since_previous_review',first)
        fresh,_=read(series(3),prev=previous)
        self.assertEqual(fresh['since_previous_review'],[dict(observation_index=0,then=.4,additional_readings=1)])
        for row in (series(3,reference=['other',.5]),series(3,recent=[.5,.51,.6]),
                    series(3,scope=['other','dev','quality','maximize']),series(3,diagnostic_only=True)):
            self.assertNotIn('since_previous_review',read(row,prev=previous)[0])
        self.assertNotIn('since_previous_review',read(series(3),'B',previous)[0])
        new,_=read(series(3,scope=['budget','dev','latency','minimize']),prev=previous)
        self.assertEqual(new['previous_measures_not_paired'],['quality'])
        self.assertNotIn('0.4',str(new['previous_measures_not_paired']))

    def test_one_pass_discrepancy_refreshes_material_not_a_paid_event(self):
        self.papers()
        def assess(axis, prev, n=2, lookup=''):
            facts=dict(observations=[series(n,scope=['protocol','dev',axis,'maximize'])],
                       hypothesis_to_test='reservoir sampling with delayed arrivals')
            trace={}
            rv,idx=peer._review_material(Path('.'),facts,'a',prev,trace,trigger='divergent_evidence')
            return rv(facts,lookup),idx,trace
        initial,idx,_=assess('coverage',{})
        self.assertIn('local_readings_unverified',initial)
        updated,next_idx,trace=assess('coverage',idx,3)
        self.assertNotIn('local_readings_unverified',updated)
        self.assertNotIn('terms',trace)
        self.assertIn('since_previous_review',updated)
        changed,_,trace=assess('latency',next_idx)
        self.assertIn('terms',trace)
        self.assertNotIn('local_readings_unverified',changed)
        self.assertIn('local_readings_unverified',assess('coverage',idx,3,'reservoir sampling')[0])

    def test_same_source_not_two_votes_and_id_prefix_is_not_identity(self):
        self.papers()
        q = 'delayed reservoir arrivals'
        h.put(Path('literature/survey.json'), dict(schema='lemvo-survey-v1', focus=[], papers=[
            dict(paper_id='2401.0101', title='Reservoir competitors',
                 abstract='Delayed arrivals can invalidate a reservoir without replacement.')]))
        hit = peers.comparison_passage(self.root,q,[],'arXiv:2401.01011')
        self.assertEqual(hit['ref'],'arXiv:2401.0101')
        self.assertIsNone(peers.comparison_passage(self.root,q,[],'arXiv:2401.0101v2'))
        h.put(Path('literature/peer.json'), dict(
            title='Delayed reservoir arrivals', url='https://arxiv.org/abs/2401.01011v2',
            mechanism='A reservoir stores delayed arrivals.', scope='Stream', locator='Sec 2'))
        refs = lens.research_references(self.root,q)
        self.assertIn('locator',refs['peers'])
        self.assertNotIn('lens',refs)

    def test_citation_mismatch_and_catalog_title_only_are_not_measurements(self):
        self.papers()
        row=dict(title='Reservoir competitors',venue='V',arxiv_id='2401.09999')
        match = peers.comparison_passage(self.root,'reservoir arrivals',[row],'arXiv:2401.01011')
        self.assertNotIn('catalog_title_match',match)
        row['arxiv_id']='2401.01012'
        self.assertEqual(peers.comparison_passage(self.root,'reservoir arrivals',[row],
                         'arXiv:2401.01011')['catalog_title_match'],'V')
        self.assertFalse(lens.research_references(self.root,'vortex turbines',
                         dict(local_queries=['vortex turbines'],peer_hits=[dict(title='vortex turbines')])))

    def test_draft_reviews_current_direction_and_reuses_real_leads(self):
        self.papers()
        td=self.root/'turns'/'draft'
        td.mkdir()
        base=dict(triggers=['project_evidence_review'],event_fingerprint='draft',review_scope='C',
                  proposed_transition='autonomous_manuscript',
                  open_commitment={'active_question':'Compile appendix tables with LaTeX'},
                  direction_frontier={'active_direction':{'title':'Reservoir sampling arrivals'}},
                  observed_evidence=dict(series=[series()]))
        answer={'deliverable_kind':'discovery', 'next_action':'Which estimator?',
                'local_readings_unverified':{'bogus':'Not retrieved'}}
        with mock.patch.object(peer,'invoke',return_value={'advice':json.dumps(answer)}) as ask:
            verdict,_=peer.dispatch_event(td,'claude',base,'review',{})
        refs=ask.call_args[0][0]['local_readings_unverified']
        self.assertTrue(refs)
        self.assertNotIn('bogus',refs)
        self.assertEqual(refs,verdict['local_readings_unverified'])

    def test_event_paths_share_reservation_and_ledger(self):
        self.papers()
        for name,reading in [('job_stall',False),('project_evidence_review',False),('direction_pivot_review',True)]:
            td=self.root/'turns'/name
            td.mkdir()
            base=dict(triggers=[name],event_fingerprint=name,review_scope='B',hypothesis_to_test='reservoir delays',
                      observed_evidence=dict(series=[series()]))
            with mock.patch.object(peer,'invoke',return_value={'advice':'{"action":"CONTINUE_WAIT"}'}) as ask:
                peer.dispatch_event(td,'claude',base,'review',{})
                peer.dispatch_event(td,'claude',base,'review',{})
            self.assertEqual(ask.call_count,1)
            self.assertEqual('local_readings_unverified' in ask.call_args[0][0],reading)
        self.assertEqual(h.w.load(Path('.lemvo-colleague/decisions.json'))['readout']['scope'],'B')

    def test_advice_does_not_advance_after_failed_call(self):
        self.papers()
        facts=dict(observations=[series()],hypothesis_to_test='reservoir')
        td=self.root/'turns'/'manual'
        td.mkdir()
        p=dict(facts=facts,key='a'*64,scope='S')
        with mock.patch.object(peer,'invoke',return_value=None) as call:
            peer._consult(td,p,'claude',question='what changed?')
            peer._consult(td,p,'claude',question='what changed?')
            self.assertEqual(call.call_count,1)
        self.assertNotIn('readout',h.w.load(Path('.lemvo-colleague/decisions.json')))
        self.assertFalse(list(td.glob('lens-display-*')))

    def test_material_never_buys_a_second_question(self):
        task = dict(project_objective='daily',method_branch='A',guidance_version='one')
        brief = dict(series=[series()],evidence_id='obs')
        def key(s):
            return peer._packet(task,brief,[],dict(known_peers=[s],
                contribution_state=dict(candidate_claims=[s])))['key']
        self.assertEqual(key('first'),key('other'))


if __name__ == '__main__':
    unittest.main()
