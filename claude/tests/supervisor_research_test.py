"""Offline Supervisor research review, independent of worker delegation."""
import json
import os
from pathlib import Path
from unittest import mock, TestCase, main

import v382_continuity_test as h
import design_observer_test as obs
SCRIPT = obs.SCRIPT

peer, w = h.adv, h.w


class ResearchSupervisor(TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)
    previous = obs.ObserverTests.previous

    def fixture(self, source=SCRIPT):
        Path('algo.py').write_text(source)
        h.put('data.json',[dict(score=4),dict(score=9,password=888,items=['raw name'],n=6)])
        self.previous(['algo.py','data.json'])
        self.prior=w.load(w.LAST_RESULT)
        os.environ.pop('LEMVO_COLLEAGUE')
        Path('.lemvo-delegation').write_text('auto')
        ctx = mock.patch.dict(w._MOD_CACHE, {str(h.T/'research-colleague.py'): peer})
        ctx.start()
        self.addCleanup(ctx.stop)

    def run_at(self,name,answers,supervisor=True):
        td=self.root/'turns'/name
        td.mkdir()
        src=td/'input.md'
        src.write_text('Continue.')
        os.environ.update(LEMVO_TURN_DIR=str(td),LEMVO_TURN_ID=name)
        with mock.patch.object(peer,'invoke',side_effect=answers) as paid:
            plan=w.prepare(td,src,td/'prompt.md',engine='claude',run_pi_arbiter=supervisor)
        return td,plan,(td/'prompt.md').read_text(encoding='utf8'),paid

    def test_autonomous_read_and_blindness(self):
        self.fixture()
        sequence = [dict(advice='{"read":["../../key","S1:2-6","S1:999-1000","R1"]}',usage=dict(input_tokens=23)),
                    dict(advice='The method needs a matched comparison.',usage=dict(input_tokens=34))]
        td,plan,prompt,calls=self.run_at('one',sequence)
        self.assertEqual(calls.call_count,2)
        self.assertTrue(plan['supervisor_invoked'])
        self.assertIn('The method needs a matched comparison.',prompt)
        self.assertIn('Overlapping inputs',prompt)
        self.assertEqual(plan['colleague_usage']['input_tokens'],57)
        self.assertEqual(plan['supervisor_research']['reads'],['S1:2-6','R1'])
        self.assertEqual(len(Path('.lemvo-colleague/usage.jsonl').read_text().splitlines()),1)
        first,second=[call[0][0] for call in calls.call_args_list]
        self.assertNotIn('design_observation',str(calls.call_args_list))
        self.assertNotIn('call_lines',str(calls.call_args_list))
        self.assertNotIn('invert(',str(first))
        self.assertIn('invert(',str(second))
        self.assertNotIn('return first',str(second))
        self.assertEqual(second['selected_excerpts']['R1'],{'score':9,'n':6})
        self.assertIsNone(peer.ask('Try a third time?'))
        self.settle(td,rc=1)
        td,p,reply,again=self.run_at('restart',[])
        self.assertTrue(p['supervisor_research']['cached'])
        self.assertIn('matched comparison',reply)
        again.assert_not_called()
        self.settle(td)
        td,p,reply,again=self.run_at('settled',[])
        again.assert_not_called()
        self.assertNotIn('matched comparison',reply)

    def test_event_timeout_does_not_start_another_agent(self):
        self.fixture()
        def timed_out(td,*a,**kw):
            h.put(td/'supervisor-packet.json',{})
        with mock.patch.object(w,'_run_supervisor_if_needed',side_effect=timed_out):
            _,plan,_,paid=self.run_at('occupied',[])
        paid.assert_not_called()
        self.assertNotIn('colleague_packet',plan)

    def test_paused_between_reads(self):
        self.fixture()
        def pause(*args,**kwargs):
            Path('.lemvo-paused').touch()
            return dict(advice='{"read":["S1"]}',usage=dict(input_tokens=11))
        td,p,_,paid=self.run_at('paused',pause)
        self.assertEqual(1,paid.call_count)
        self.assertEqual('no_longer_eligible',p['supervisor_research']['error'])
        self.assertEqual(11,p['supervisor_research']['usage']['input_tokens'])

    def test_no_source_to_another_provider(self):
        self.fixture()
        os.environ['LEMVO_COLLEAGUE']='codex'
        _,_,_,paid=self.run_at('cross',[dict(advice='One summary.')])
        self.assertEqual(1,paid.call_count)
        self.assertEqual(paid.call_args[1]['transport'],'claude')
        self.assertNotIn('invert(',str(paid.call_args))
        self.assertIn('rank_items',str(paid.call_args[0][0]['index']))

    def test_disabled_and_preview(self):
        self.fixture()
        self.run_at('preview',[],False)[3].assert_not_called()
        with mock.patch.dict(os.environ,LEMVO_SUPERVISOR_MODE='off'):
            self.run_at('off',[])[3].assert_not_called()
        with mock.patch.dict(os.environ,LEMVO_QUOTA_PROBE='1'):
            self.run_at('quota',[])[3].assert_not_called()
        Path('.lemvo-delegation').write_text('inline')
        os.environ['LEMVO_COLLEAGUE']='off'
        td,plan,_,calls=self.run_at('solo',[dict(advice='{"read":["S1"]}'),dict(advice='Independent review.')])
        self.assertEqual(plan['supervisor_research']['status'], 'prepared')
        self.assertEqual(calls.call_count,2)
        self.assertEqual(w.load(td/'supervisor-reservation.json')['transport'],'claude')

    def test_worker_question_on_clean_handoff(self):
        self.fixture('def transform(x): return x')
        Path('.lemvo-delegation').unlink()
        question='Are these arms scored on the same population?'
        row=dict(status='completed',summary='check',supervisor_request=question)
        self.assertNotIn('supervisor_request',w.clean_result(row,Path('failed'),1))
        cleaned=w.clean_result(row,Path('ok'),0)
        h.put(w.LAST_RESULT,dict(self.prior,supervisor_request=cleaned['supervisor_request']))
        Path('.lemvo-colleague').mkdir(exist_ok=True)
        h.put('.lemvo-colleague/decisions.json',dict(last_attempt_at=int(peer.time.time())))
        td,p,body,paid=self.run_at('request',[dict(advice='{"read":["R1"]}'),dict(advice='Inspect the cohort.')])
        self.assertEqual(p['supervisor_trigger'],'worker_request')
        self.assertIn('Inspect the cohort.',body)
        self.assertEqual(paid.call_count,2)
        self.assertEqual(paid.call_args[0][0]['worker_question'],question)
        self.assertIsNone(peer.ask('again'))
        h.put(w.LAST_RESULT,dict(self.prior,supervisor_request='Rephrased question'))
        self.run_at('retry_request',[])[3].assert_not_called()

    def test_question_survives_a_real_settlement(self):
        self.fixture()
        td,_,_,_=self.run_at('write',[],False)
        question='Does this comparison isolate the intervention?'
        w.report(td,'partial','Prepared evidence',artifacts=['algo.py'],supervisor_request=question)
        h.put(td/'result.json',dict(status='succeeded',engine_rc=0))
        w.settle(td,0)
        self.assertEqual(w.load(w.LAST_RESULT)['supervisor_request'],question)
        td,p,_,paid=self.run_at('next',[dict(advice='{"read":["S1"]}'),dict(advice='Measure both arms.')])
        self.assertEqual(paid.call_args[0][0]['worker_question'],question)
        self.assertEqual(p['supervisor_trigger'],'worker_request')

    def test_event_and_research_share_one_decision(self):
        self.fixture()
        td=Path('turns/event')
        td.mkdir()
        packet={'event_fingerprint':'eta1','worker_question':'Is the timing reliable?'}
        brief={'evidence_id':'snapshot','series':[dict(latest=1)]}
        with mock.patch.object(peer,'invoke',return_value=dict(advice='{"action":"CONTINUE_WAIT"}')) as paid:
            verdict,_=peer.dispatch_event(td,'claude',packet,'Supervisor',brief)
            self.assertEqual(verdict['action'],'CONTINUE_WAIT')
            self.assertEqual(paid.call_args[0][0]['worker_question'],packet['worker_question'])
            self.assertIsNone(peer.dispatch_event(td,'claude',packet,'Supervisor',brief)[0])
            self.assertIsNone(peer.proactive_consult(td,{},brief,[],observer=dict(key='a')))
            td2=Path('turns/restart')
            td2.mkdir()
            self.assertIsNone(peer.dispatch_event(td2,'claude',packet,'Supervisor',brief)[0])
            self.assertIsNone(peer.proactive_consult(td2,{},brief,[],observer=dict(key='a',worker_question='again')))
            paid.assert_called_once()

    def test_model_and_context_isolation_for_both_transports(self):
        self.fixture()
        with mock.patch.dict(os.environ,CLAUDE_BIN='my-launcher',CLAUDE_PERMS_EXTRA='--model same --permission-mode foo',
                             CLAUDE_CODE_SESSION_ID='old',ANTHROPIC_MODEL='same',LEMVO_COLLEAGUE='codex'), \
             mock.patch.object(peer.shutil,'which',side_effect=lambda x:x), \
             mock.patch.object(peer.subprocess,'run',return_value=mock.Mock(returncode=0,stdout=b'{"result":"ok"}',stderr=b'')) as proc:
            peer.invoke({},transport='claude')
            args=proc.call_args[0][0]
            kw=proc.call_args[1]
            self.assertEqual(Path(args[0]).name,'my-launcher')
            self.assertEqual(args[args.index('--model')+1],'same')
            self.assertNotIn('--permission-mode',args)
            self.assertNotIn('CLAUDE_CODE_SESSION_ID',kw['env'])
            self.assertEqual(kw['env']['ANTHROPIC_MODEL'],'same')
            self.assertNotEqual(Path(kw['cwd']).resolve(),Path.cwd())
            proc.return_value.stdout=b'{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}'
            peer.invoke({},transport='codex')
            args=proc.call_args[0][0]
            self.assertIn('--ephemeral',args)
            self.assertNotIn('resume',args)
            self.assertIn('memories.use_memories=false',args)
            self.assertIn('web_search="disabled"',args)

    def test_no_paid_retry_for_invalid_selection(self):
        self.fixture()
        td,p,prompt,paid=self.run_at('broken',[dict(advice='{"read":["../../key"]}')])
        self.assertEqual(1,paid.call_count)
        self.assertEqual('no_readable_selection',p['supervisor_research']['error'])
        self.assertIn('Overlapping inputs',prompt)
        self.assertIsNone(peer.ask('second question'))
        self.settle(td,rc=1)
        self.run_at('retry',[])[3].assert_not_called()

    def test_bounds_and_excluded_inputs(self):
        self.fixture()
        room=peer._reading_room(self.prior,[])
        self.assertFalse(peer._pages(['S99','S1:5-4','S1:3-5;rm','../../x','R1:3-5'],room))
        room[1]['S1']=['x'*1200]*250
        pages=peer._pages(['S1:1-500','S1:2-40'],room)
        self.assertLessEqual(len(pages['S1']),30000)
        self.assertEqual(len(set(pages['S1'].splitlines())),len(pages['S1'].splitlines()))
        with mock.patch.dict(os.environ,LEMVO_KEEP_TURN_SOURCE='0'):
            self.assertFalse(peer._reading_room(self.prior,[])[1])
        self.assertFalse(peer._reading_room(dict(self.prior,settled_source_id='bad'),[])[1])

    def test_result_only_review_uses_one_request_with_distinct_arms(self):
        self.fixture()
        for k,score in [('A',3),('B',7)]:
            Path(k+'/dev').mkdir(parents=True)
            h.put(k+'/dev/out.json',dict(score=score))
        prior = {'artifact_refs':['A/dev/out.json','B/dev/out.json']}
        room=peer._reading_room(prior,[])
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Review.')) as ask:
            result=peer._supervisor_read({},room,'claude','claude')
        self.assertEqual(1,ask.call_count)
        self.assertEqual(['R1','R2'],result['reads'])
        self.assertEqual([3,7],[v['score'] for v in ask.call_args[0][0]['selected_excerpts'].values()])

    def test_normal_progress_review_no_static_clue(self):
        self.fixture('def transform(x):\n    return x\n')
        td,p,_,paid=self.run_at('wave',[dict(advice='{"read":["S1","R1"]}'),dict(advice='Continue.')])
        self.assertEqual(paid.call_count,2)
        self.assertFalse(p['design_observation']['alert'])
        self.settle(td,artifact_refs=['algo.py','data.json'])
        h.write_ledger(h.row(role='baseline'),h.row('new',0.75),h.row('again',0.77))
        self.run_at('within_window',[])[3].assert_not_called()


if __name__=='__main__':
    main()
