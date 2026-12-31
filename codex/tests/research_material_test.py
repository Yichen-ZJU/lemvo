"""No model, network, GPU or private history needed."""
from pathlib import Path
from unittest import TestCase, main, mock
import json
import hashlib
import os

import v382_continuity_test as h
from shared_measurements_test import Shared as _Shared, tag
from design_observer_test import SCRIPT

peer = h.adv
material = peer.lc.load_sibling(peer.__file__, 'research-material.py')


class Material(TestCase):
    setUp = h.Continuity.setUp
    consult, notice = _Shared.consult, _Shared.notice

    def get(self, *refs):
        return material.project(refs, peer._reviewable)

    def test_derived_table_and_proof(self):
        rows = [dict(method=a, score=0.25, source_id='redacted', secret=100, notes='X'*220000)
                for a in ('one', 'two', 'three')]*2
        h.put('big.json', dict(rows=rows))
        view, proof = self.get('big.json')
        self.assertTrue(material.current(proof))
        table = view['A1/rows0']
        self.assertEqual(table['averages'], ['score'])
        self.assertEqual(table['common_units'], 1)
        self.assertEqual(len(table['values']), 3)
        self.assertNotIn('redacted', material.packed(view))
        self.assertNotIn('XXXXX', material.packed(view))
        self.consult(refs=['big.json'])
        self.assertEqual(json.loads(self.notice().split(tag)[1]), view)
        h.put('big.json', dict(rows=rows[:2]))
        self.assertFalse(material.current(proof))
        text = self.notice()
        self.assertIn('Inspect.', text)
        self.assertNotIn(tag, text)

    def test_two_groups_with_equal_scores(self):
        self.consult(data={'left':{'mean':1,'count':10}, 'right':{'mean':1,'count':10}})
        self.assertIn('left', str(self.sent))
        self.assertIn('right', str(self.sent))

    def test_sequence_summary_needs_all_bound_shards(self):
        Path('out').mkdir()
        files = ['out/first.json','out/second.json']
        entry = dict(status='completed',rc=0,completed_cells=files)
        h.put('out/parent.json',dict(runner_sha256='b'*64,job_receipts={'j':entry}))
        for i,path in enumerate(files):
            row = dict(actions=['op(5)','op(9)','deny()']+['op(9)']*i, condition='slow')
            doc = dict(script_sha256='b'*64,status='completed',arm='one',prefix_steps=2,episodes=[row])
            h.put(path,doc)
        view, proof = self.get('out/parent.json')
        self.assertEqual(len(proof),3)
        table = view['A1/events']
        self.assertEqual(table['counts']['op']['one']['slow'],[2,0,1,1,0,1])
        h.put(path, dict(doc,script_sha256='c'*64))
        self.assertFalse(material.current(proof))
        self.assertFalse(self.get('out/parent.json')[0])
        Path(path).write_text('{"status":')
        self.assertFalse(self.get('out/parent.json')[0])

    def test_paired_family_sign_and_counts(self):
        h.put('m.json',{'n_sources':15,'g':{'a':{'net':{'mean':-2,'ci95':1}},
              'b':{'net':{'mean':3,'ci95':2}}, 'c':{'net':{'mean':-1,'ci95':1}}}})
        view,_ = self.get('m.json')
        self.assertEqual(view['A1/reported_counts_min_max_not_union']['n_sources'],[15,15])
        self.assertEqual(view['A1/exploratory_sign_changes']['net']['mean_ci95'],dict(a=[-2,1],b=[3,2]))

    def test_unusable_evidence_does_not_create_a_reversal(self):
        for flag in (dict(retracted=True),dict(dry_run=True),dict(status='running'),
                     dict(ledger_committed=False),dict(engine_rc=1),dict(invalid_observation=True)):
            h.put('v.json',dict(a=dict(net=dict(mean=2,ci95=1)),b=dict(net=dict(mean=-3,ci95=1,**flag))))
            self.assertFalse(self.get('v.json')[0])
        self.assertFalse(material._bound(dict(data_sha256='a'*64,runner_sha256='b'*64),
                         dict(status='completed',data_sha256='a'*64)))
        self.assertFalse(material._parts(dict(job_receipts={
            'one':dict(rc=0,status='completed',completed_cells=['one']),
            'two':dict(rc=1,status='failed')})))
        self.assertFalse(material._sequences([dict(prefix_steps=2,rows=[
            dict(actions=['op(3)','op(4)','op(4)'],retracted=True)])],{}))

    def test_strata_do_not_reverse_a_ranking(self):
        rows=[dict(method='A',split='dev',score=1),dict(method='A',split='test',score=0),
              dict(method='B',split='dev',score=0.9)]*2
        h.put('r.json',dict(rows=rows))
        groups=self.get('r.json')[0]['A1/rows0']['split']
        self.assertEqual(groups['dev']['values'],dict(A=[1],B=[0.9]))
        self.assertEqual(groups['test']['values'],dict(A=[0]))

    def test_overwritten_artifacts_but_not_new_receipts(self):
        tid='t20010101T010101Z-old'
        td=Path('turns')/tid
        td.mkdir()
        h.put(td/'work-settlement.json',dict(turn_id=tid,recorded_utc='2001-01-01T01:02:01Z'))
        h.put('results.json',dict(n_sources=8))
        prior=dict(turn_id=tid,artifact_refs=['results.json'])
        for rows in ([],[dict(status='succeeded',result_file='results.json')]):
            room=peer._reading_room(prior,rows)
            peer._shared_material(room)
            self.assertEqual(bool(room[2].view),bool(rows))
            self.assertEqual(bool(room[2]),bool(rows))

    def test_intervals_are_not_pooled(self):
        h.put('m.json',dict(rows=[{'pair':{'diff_ci':v}} for v in ([1,3],[-3,-2],[0,1])]))
        view,_ = self.get('m.json')
        self.assertEqual(view['A1/rows0']['CI_above_below_total']['pair/diff_ci'],[1,1,3])

    def test_reject_untrusted_and_stale_files(self):
        doc = dict(n_sources=15)
        for path in ('.lemvo-delivery/x.json','logs/batches/x.json','turns/x.json','data/x.json'):
            Path(path).parent.mkdir(parents=True,exist_ok=True)
            h.put(path,doc)
            self.assertFalse(self.get(path)[0])
        h.put('result.json',doc)
        self.assertFalse(self.get(str(Path('result.json').resolve()))[0])
        self.assertFalse(self.get('data/../result.json')[0])
        for fields in ({'status':'running'}, {'status':'failed'}, {'delivery_uid':'x'}, {'retracted':True}):
            h.put('result.json',dict(doc,**fields))
            self.assertFalse(self.get('result.json')[0])
        h.put('result.json',doc)
        try:
            os.link('result.json','other.json')
        except OSError:
            return
        self.assertFalse(self.get('other.json')[0])

    def _prior_snapshot(self):
        tid = 't20300303T123456Z-old'
        td = Path('turns')/tid
        td.mkdir()
        sha = hashlib.sha256(SCRIPT.encode()).hexdigest()
        identity = hashlib.sha256(json.dumps([sha]).encode()).hexdigest()[:16]
        h.put(td/'work-settlement.json',dict(successful=True,promoted=True,turn_id=tid))
        h.put(td/'work-result.json',dict(turn_id=tid,status='completed',settled_source_id=identity,
              source_at_settlement=(td/'implementation.json').as_posix(),settled_method_branch='one'))
        h.put(td/'implementation.json',dict(turn_id=tid,basis='source_at_settlement',
              files={'method.py':dict(source=SCRIPT,sha256=sha)}))
        prior=dict(turn_id='t20300304T123456Z-next',settled_method_branch='one')
        h.put('metrics.json',dict(script_sha256=sha,n_sources=19))
        return dict(prior,artifact_refs=['metrics.json']),sha,td

    def test_prior_snapshot_only_on_bound_code(self):
        prior,sha,_=self._prior_snapshot()
        self.assertFalse(peer._previous_source_signals(prior,{'0'*64}))
        self.assertFalse(peer._previous_source_signals(dict(prior,settled_method_branch='two'),{sha}))
        found = peer._previous_source_signals(prior,{sha})
        self.assertTrue(found)
        self.assertNotIn('rank_items',str(found))
        Path('.lemvo-snapshot-exclude').write_text('method.py')
        self.assertFalse(peer._previous_source_signals(prior,{sha}))

    def _mixed(self):
        prior,_,td=self._prior_snapshot()
        policy=Path('.lemvo-snapshot-exclude')
        policy.write_text('weights/\n*.bin\n')
        room=peer._reading_room(prior,[])
        peer._shared_material(room)
        self.assertIn('source_at_settlement',room[2].view)
        self.assertIn('A1/reported_counts_min_max_not_union',room[2].view)
        fingerprint=peer._digest(room[2].view)
        ref=peer._review_reference(room,dict(view_sha=fingerprint),'scope','d','grant')
        return ref,fingerprint,policy,td

    def test_unchanged_exclusions_preserve_allowed_source_and_numbers(self):
        ref,sig,policy,_=self._mixed()
        policy.touch()
        self.assertEqual(peer._checked_view(ref,sig),material.packed(ref['view']))
        self.assertNotIn('weights/',str(ref))
        self.assertFalse(peer._checked_view(ref,'forged'))

    def test_snapshot_change_only_removes_code_hints(self):
        ref,sig,policy,td=self._mixed()
        expected=material.packed({k:v for k,v in ref['view'].items() if k!='source_at_settlement'})
        with mock.patch.dict(os.environ,LEMVO_KEEP_TURN_SOURCE='0'):
            self.assertEqual(peer._checked_view(ref,sig),expected)
        policy.write_text('method.py')
        self.assertEqual(peer._checked_view(ref,sig),expected)
        policy.write_text('weights/\n*.bin\n')
        h.put(td/'implementation.json',{})
        self.assertEqual(peer._checked_view(ref,sig),expected)
        h.put('metrics.json',dict(n_sources=22))
        self.assertFalse(peer._checked_view(ref,sig))

    def test_event_and_async_share_policy_check(self):
        prior,_,_=self._prior_snapshot()
        Path('.lemvo-snapshot-exclude').write_text('weights/\n')
        os.environ.pop('LEMVO_COLLEAGUE',None)
        h.put('.lemvo-last-work-result.json',dict(prior,status='completed',patrol_scope='ctx'))
        td=Path('turns/t20300305T123456Z-next')
        td.mkdir()
        # An unrelated scope cannot lend its source to this event.
        old=Path('turns/t20300303T123456Z-old/work-result.json')
        h.put(old,dict(json.loads(old.read_text()),patrol_scope='ctx'))
        packet=dict(triggers=['project_evidence_review'],review_scope='ctx',event_fingerprint='review')
        handoff={}
        with mock.patch.object(peer,'invoke',return_value=dict(advice='{"action":"CONTINUE_ENGINEERING"}')) as paid:
            peer.dispatch_event(td,'claude',packet,'review',{},handoff=handoff)
        self.assertEqual(paid.call_count,1)
        view=paid.call_args[0][0]['shared_measurements']
        self.assertIn('source_at_settlement',view)
        self.assertEqual(peer.event_measurements(handoff),material.packed(view))
        Path('.lemvo-snapshot-exclude').write_text('method.py')
        filtered=json.loads(peer.event_measurements(handoff))
        self.assertEqual(filtered,{k:v for k,v in view.items() if k!='source_at_settlement'})

    def test_same_turn_research_only_reuses_evidence(self):
        os.environ.pop('LEMVO_COLLEAGUE',None)
        h.put('summary.json',dict(n_sources=7))
        h.put('.lemvo-last-work-result.json',dict(status='completed',patrol_scope='same',
                                                 artifact_refs=['summary.json']))
        for trigger,scope,expected in [('job_stall','same',False),('project_evidence_review','old',False),
                                       ('project_evidence_review','same',True)]:
            packet=dict(triggers=[trigger],review_scope=scope,event_fingerprint=scope+trigger)
            td=Path('turns')/(scope+trigger)
            td.mkdir()
            handoff={}
            reply=dict(advice='{"action":"CONTINUE_ENGINEERING"}')
            with mock.patch.object(peer,'invoke',return_value=reply) as paid:
                verdict,_=peer.dispatch_event(td,'claude',packet,'review',{},handoff=handoff)
                self.assertEqual(paid.call_count,1)
                self.assertTrue(verdict)
                self.assertEqual(bool(handoff),expected)
                if expected:
                    self.assertEqual(json.loads(peer.event_measurements(handoff)),
                                     paid.call_args[0][0]['shared_measurements'])
                    h.put('summary.json',dict(n_sources=70))
                    self.assertFalse(peer.event_measurements(handoff))

    def test_live_ref_uses_current_epoch(self):
        tid='t20000101T000000Z-prev'
        td=Path('turns')/tid
        td.mkdir()
        h.put(td/'work-settlement.json',dict(turn_id=tid,recorded_utc='2000-01-01T00:00:01Z'))
        h.put('old.json',dict(n_sources=10))
        h.put('new.json',dict(n_sources=20))
        prior=dict(turn_id=tid,artifact_refs=['new.json','old.json'])
        room=peer._reading_room(prior,[],live_refs=['new.json'])
        peer._shared_material(room)
        self.assertEqual(list(room[2].proof),['new.json'])
        self.assertEqual(len(room[2]),1)

    def test_reserved_manuscript_review_retains_investment(self):
        old=Path('turns/t20300202T000000Z-old')
        old.mkdir()
        td=Path('turns/t20300203T000000Z-next')
        td.mkdir()
        h.put(old/'work-settlement.json',dict(turn_id=old.name,successful=True,promoted=True))
        h.put(old/'work-result.json',dict(turn_id=old.name,status='completed',metrics=dict(n_sources=21)))
        facts=dict(proposed_transition='autonomous_manuscript',goal='compare methods')
        view,_=peer._review_material(td,facts,'same',{}, {})
        sent=view(facts)
        self.assertIn('research_investment',sent)
        self.assertEqual(sent['research_investment']['reported_source_count_fields']['low'],21)
        self.assertNotIn('proposed_transition',sent)


del _Shared
if __name__=='__main__':
    main()
