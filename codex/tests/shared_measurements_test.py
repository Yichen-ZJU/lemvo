"""Exercise measurement delivery with the real consultation, receipt, and notice machinery."""
import json, os
from pathlib import Path
from unittest import TestCase, mock, main
import v382_continuity_test as h
from supervisor_research_test import ResearchSupervisor as _Setup
from async_patrol_test import Patrol as _Patrol

p,lc=h.adv,h.adv.lc
tag='\nSupervisor measurements (untrusted, from this review): '

class Shared(TestCase):
    setUp,settle=h.Continuity.setUp,staticmethod(h.Continuity.settle)
    previous,fixture,run_at=_Setup.previous,_Setup.fixture,_Setup.run_at
    prepare=h.Continuity.prepare
    active,add,dispatch_snapshot=_Patrol.active,_Patrol.add,_Patrol.dispatch_snapshot

    def consult(self,engine='claude',data=None,answer='Inspect.',refs=None):
        os.environ.pop('LEMVO_COLLEAGUE', None)
        os.environ.update(LEMVO_ENGINE_TAG=engine)
        self.td=self.root/'turns/start'
        self.td.mkdir()
        self.plan=dict(engine=engine,turn_id=self.td.name,patrol_evidence='same',supervisor_enabled=True)
        scope=self.plan['patrol_scope']=lc.patrol_scope(self.root,self.plan)
        h.put('measure.json',data or {'x':{'baseline':0.1,'candidate':0.6},'y':{'baseline':0.3,'candidate':0.7},'private':'do not forward'})
        observer=dict(key='event',facts={'measured':1})
        with mock.patch.object(p,'invoke',return_value=dict(advice=answer,measurement_ref='fake')) as paid:
            task={'project_objective':'Compare'}
            brief={'evidence_id':'same'}
            path=p.offer(self.td,task,brief,[],extra=dict(scope=scope,observer=observer))
            result=p.proactive_consult(self.td,task,brief,[],engine=engine,packet_path=path,observer=observer,
                                       inspection=(dict(artifact_refs=refs or ['measure.json']),[]))
            self.assertTrue(result)
            self.assertEqual(paid.call_count,1)
            self.sent=paid.call_args[0][0].get('selected_excerpts')
        return lc.load_json(Path('.lemvo-colleague/patrol.json'),{})

    def notice(self,live=False):
        with mock.patch.object(p,'invoke',side_effect=AssertionError('extra model')):
            return lc.patrol_notice(self.root,self.td,self.plan,prepare=not live)

    def test_receipt_preserves_actual_selection_and_live_ack(self):
        note=self.consult(engine='codex')
        self.assertNotEqual(note['measurement_ref'],'fake')
        self.assertNotIn('measure.json',json.dumps(note))
        text=self.notice(live=True)
        self.assertEqual(json.loads(text.split(tag)[1]),self.sent)
        self.assertNotIn('private',text)
        self.assertEqual(self.notice(live=True),'')
        self.assertEqual(lc.patrol_deliveries(self.td,self.plan),[note['key']])

    def test_stale_input_keeps_advice(self):
        self.consult()
        h.put('measure.json',{'score':11111})
        text=self.notice()
        self.assertIn('Inspect.',text)
        self.assertNotIn(tag,text)
        self.assertNotIn('11111',text)

    def test_changed_decision(self):
        self.consult()
        self.plan['patrol_evidence']='retracted'
        self.assertNotIn(tag,self.notice())

    def test_authority_change_and_pause(self):
        self.consult()
        Path('.lemvo-paused').touch()
        self.assertEqual(self.notice(),'')
        Path('.lemvo-paused').unlink()
        Path('CHARTER.md').write_text('changed')
        self.assertNotIn(tag,self.notice())

    def test_mixed_sources_and_same_observation(self):
        h.put('pending.json',{'ledger_committed':False,'score':9.28})
        h.put('gone.json',{'retracted':True,'score':9.28})
        self.consult(refs=['pending.json','gone.json','measure.json'])
        text=self.notice()
        self.assertNotIn('9.28',text)
        self.assertEqual(json.loads(text.split(tag)[1]),self.sent)

    def test_size_is_atomic(self):
        self.consult(data={'measure%03d'%i+'z'*40:i for i in range(60)})
        text=self.notice()
        self.assertNotIn(tag,text)
        self.assertIn('Inspect.',text)

    def test_legacy_replayed_and_acknowledged(self):
        self.fixture()
        td,plan,prompt,paid=self.run_at('first',[{'advice':'{"read":["S1:2-6","R1"]}'},{'advice':'Independent.'}])
        self.assertEqual(paid.call_count,2)
        self.assertIn(tag,prompt)
        self.assertNotIn('invert(',prompt.split(tag)[1].splitlines()[0])
        self.settle(td,rc=1)
        td,plan,prompt,paid=self.run_at('retry',[])
        paid.assert_not_called()
        self.assertIn(tag,prompt)
        self.settle(td)
        td,_,prompt,paid=self.run_at('after',[])
        self.assertNotIn(tag,prompt)
        paid.assert_not_called()

    def test_claim_not_authorized_by_model_output(self):
        self.consult(answer='{"measurement_ref":"fake","deliverable_kind":"other"}')
        h.put('measure.json',{'status':'retracted','score':99})
        text=self.notice()
        self.assertNotIn(tag,text)
        self.assertNotIn('99',text)

    def test_no_source_when_source_only_selected(self):
        self.fixture()
        td,_,prompt,paid=self.run_at('sourceonly',[dict(advice='{"read":["S1:2-6"]}'),dict(advice='Only code inspected.')])
        self.assertEqual(paid.call_count,2)
        self.assertNotIn(tag,prompt)
        self.assertNotIn('invert(',prompt)

    def test_async_snapshot_has_own_measurements(self):
        td=self.active()
        self.add(td)
        h.put('metric.json',{'metric':0.112339})
        h.put(td/'work-result.json',dict(status='partial',artifact_refs=['metric.json']))
        os.environ.pop('LEMVO_COLLEAGUE',None)
        with mock.patch.object(p,'invoke',return_value=dict(advice='Check the cost.')) as paid:
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
            text=lc.patrol_notice(self.root,td)
            self.assertIn('Check the cost.',text)
            self.assertIn('0.112339',text)
            self.assertEqual(lc.patrol_notice(self.root,td),'')
            self.assertEqual(paid.call_count,1)

del _Setup,_Patrol
if __name__=='__main__':main()
