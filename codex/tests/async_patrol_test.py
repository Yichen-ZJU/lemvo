"""Offline tests of the managed turn watchdog and unified Supervisor."""
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from unittest import mock

import v382_continuity_test as h

peer, lc = h.adv, h.adv.lc
real_popen = subprocess.Popen
event = h.load('event-wait')
folder = Path('.lemvo-colleague')


class Patrol(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def active(self, engine='claude', fake=True):
        os.environ['LEMVO_ENGINE_TAG'] = engine
        Path('.lemvo-delegation').write_text('inline')
        td=self.root/'turns/working'
        td.mkdir()
        src=td/'input.md'
        src.write_text('Continue research.')
        os.environ.update(LEMVO_TURN_DIR=str(td), LEMVO_TURN_ID=td.name)
        plan=h.w.prepare(td, src, td/'prompt.md',engine=engine,run_pi_arbiter=False)
        self.assertTrue(plan.get('patrol_scope'))
        Path('.autoloop-turn-active').write_text(td.name + '|test')
        if fake:
            p = mock.patch.object(lc, 'process_start_ticks', return_value='123')
            p.start()
            self.addCleanup(p.stop)
        h.put(td/'heartbeat.json', dict(engine_pid=os.getpid(), engine_start=lc.process_start_ticks(os.getpid()),
                                      state='active', turn_id=td.name))
        return td

    def add(self, td, kind='Read'):
        with (td/'engine-stdout.jsonl').open('a') as f:
            if kind == 'codex':
                obj = dict(type='item.completed',item=dict(type='command_execution',command='python score.py'))
            else:
                obj = dict(type='assistant',message=dict(content=[dict(type='tool_use', name=kind,
                           input=dict(command='sleep 60' if kind=='Bash' else 'private_command_text'))]))
            f.write(json.dumps(obj)+'\n')

    def test_clock_across_short_turns_without_measurements(self):
        td = self.active()
        clock = peer.PatrolClock(td)
        clock.tick(clock.last+120,0)
        clock.finish()
        self.settle(td)
        next_td,plan,_ = self.prepare('another')
        self.assertAlmostEqual(peer.PatrolClock(next_td).elapsed,120)
        clock = peer.PatrolClock(next_td)
        clock.finish()
        self.settle(next_td)
        h.put('.lemvo-instructions.json',dict(revision=16))
        after,_,_=self.prepare('new-scope')
        self.assertEqual(peer.PatrolClock(after).elapsed,0)

    def dispatch_snapshot(self, td):
        stream = td/'engine-stdout.jsonl'
        if not lc.load_json(td/'supervisor-clock.json',{}).get('activity'):
            h.put(td/'supervisor-clock.json',dict(
                ready=True,elapsed=peer.REVIEW_INTERVAL,turn_id=td.name,
                scope=lc.load_json(td/'context-plan.json',{})['patrol_scope'],
                activity=peer._activity(stream,0),offset=stream.stat().st_size if stream.exists() else 0))
        return peer.patrol(td)

    def test_timer_is_not_evidence_or_a_permission(self):
        td = self.active()
        self.add(td,'Bash')
        with mock.patch.object(peer,'invoke') as paid:
            self.dispatch_snapshot(td)
            self.add(td)
            for path in ['.lemvo-paused','HOLD','.lemvo-steer-queue/q-new.md','turns/working/work-settlement.json']:
                p = Path(path)
                p.parent.mkdir(exist_ok=True)
                p.touch()
                self.dispatch_snapshot(td)
                p.unlink()
            for key,val in [('LEMVO_QUOTA_PROBE','1'),('LEMVO_SUPERVISOR_MODE','off')]:
                with mock.patch.dict(os.environ, {key:val}):
                    self.dispatch_snapshot(td)
            Path('.lemvo-mode').write_text('guided')
            self.dispatch_snapshot(td)
            Path('.lemvo-mode').write_text('unattended')
            Path('.autoloop-turn-active').write_text('different|new')
            self.dispatch_snapshot(td)
            paid.assert_not_called()

    def test_active_while_primary_busy_suppresses_repeat_and_hands_off_once(self):
        td = self.active()
        self.add(td)
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Test an alternate explanation.')) as paid:
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
            self.assertNotIn('private_command_text',str(paid.call_args))
            self.assertIn('inspection',str(paid.call_args))
            self.add(td)
            self.dispatch_snapshot(td)
            state = lc.load_json(folder/'decisions.json',{})
            state['last_attempt_at'] -= peer.REVIEW_INTERVAL + 1
            h.put(folder/'decisions.json',state)
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
        runtime = event.Runtime(self.root)
        inp = dict(hook_event_name='PreToolUse',tool_name='Bash', tool_input={'command':'python train.py'})
        with mock.patch.object(runtime,'_hook',side_effect=lambda e: {}):
            self.assertNotIn('alternate',str(runtime.hook(dict(inp,agent_id='nested'))))
            self.assertIn('alternate',str(runtime.hook(inp)))
            self.assertNotIn('alternate',str(runtime.hook(inp)))
        self.settle(td)
        self.assertEqual(lc.load_json(folder/'patrol.json',{}).get('committed'),td.name)

    def test_live_source_bounded_and_cancel_on_revision(self):
        td = self.active()
        self.add(td,'Edit')
        Path('method.py').write_text('def measure():\n    return 7\n')
        h.put(td/'work-result.json',dict(artifact_refs=['method.py']))
        def first(*args,**kw):
            self.assertIn('measure',str(args))
            h.put('.lemvo-instructions.json',dict(revision=9))
            return dict(advice='{"read":["S1:1-2"]}')
        with mock.patch.object(peer,'invoke',side_effect=first) as paid:
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
        self.assertFalse((td/'implementation.json').exists())
        self.assertFalse((folder/'patrol.json').exists())

    def test_codex_unread_retried_after_failed_delivery(self):
        td = self.active('codex')
        self.add(td,'codex')
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Independent finding.')) as paid:
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_args[1]['transport'],'codex')
        self.assertTrue(lc.patrol_notice(self.root,td))
        self.settle(td,rc=1)
        new = self.root/'turns/next'
        new.mkdir()
        os.environ.update(LEMVO_TURN_ID='next',LEMVO_TURN_DIR=str(new))
        src = new/'input.md'
        src.write_text('Continue research.')
        with mock.patch.object(peer,'invoke',side_effect=AssertionError('duplicate')):
            plan = h.w.prepare(new,src,new/'prompt.md',engine='codex',run_pi_arbiter=True)
        self.assertIn('Independent finding.',(new/'prompt.md').read_text(encoding='utf8'))
        self.assertFalse(lc.patrol_notice(self.root,new))
        self.settle(new)
        self.assertEqual(lc.load_json(folder/'patrol.json',{}).get('committed'),'next')

    def test_current_wait_and_account_pause_are_silent(self):
        td = self.active()
        self.add(td)
        waits = Path('.runtime-events/waits')
        waits.mkdir(parents=True)
        h.put(waits/'cpu.json',dict(state='waiting',pid=os.getpid(),start=h.heartbeat.identity(os.getpid())))
        with mock.patch.object(peer,'invoke') as paid:
            if Path('/proc/self/stat').exists():
                self.dispatch_snapshot(td)
            (waits/'cpu.json').unlink()
            h.rt.service_quota('record', str(int(time.time())+1000))
            self.dispatch_snapshot(td)
            paid.assert_not_called()

    def test_boundary_already_reserved_and_delayed_answer(self):
        td = self.active()
        self.add(td)
        folder.mkdir(exist_ok=True)
        h.put(folder/'decisions.json',dict(last_attempt_at=time.time()))
        def respond(payload):
            self.settle(td)
            return dict(advice='Late advice.')
        with mock.patch.object(peer,'invoke',side_effect=respond) as paid:
            self.dispatch_snapshot(td)
            paid.assert_not_called()
            h.put(folder/'decisions.json',dict(last_attempt_at=time.time()-peer.REVIEW_INTERVAL-10))
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
            self.assertFalse(lc.patrol_notice(self.root,td))
            self.dispatch=True
            new,_,text=self.prepare('next')
            self.assertIn('Late advice.',text)
            self.settle(new)
            self.assertEqual(lc.load_json(folder/'patrol.json',{}).get('committed'),'next')

    def test_new_measurements_and_overlap_with_manual(self):
        td = self.active()
        h.write_ledger(h.row(role='baseline'),h.row('replicate',0.58))
        def once(*args,**kw):
            other = dict(key='a'*64, facts={'goal':'Compare'},evidence_id='old')
            self.assertIsNone(peer._consult(td,other,'claude',question='Compare?'))
            return dict(advice='Check both groups.',usage=dict(input_tokens=33))
        with mock.patch.object(peer,'invoke',side_effect=once) as paid:
            self.dispatch_snapshot(td)
            self.assertEqual(paid.call_count,1)
            self.assertEqual(len((folder/'usage.jsonl').read_text().splitlines()),1)
        h.put('.lemvo-instructions.json',dict(revision=42))
        self.assertFalse(lc.patrol_notice(self.root,td))

    def test_clock_never_waits_for_review_or_restarts_on_same_snapshot(self):
        td = self.active()
        self.add(td)
        clock = peer.PatrolClock(td)
        start = clock.last + peer.REVIEW_INTERVAL
        size = (td/'engine-stdout.jsonl').stat().st_size
        child = mock.Mock()
        child.poll.side_effect=[None,0]
        with mock.patch.object(subprocess,'Popen',return_value=child) as spawn:
            clock.tick(start-1,size)
            spawn.assert_not_called()
            clock.tick(start+1,size)
            clock.tick(start+120,size)
            clock.tick(start+180,size)
            spawn.assert_called_once()
            child.wait.assert_not_called()

    @unittest.skipUnless(Path('/proc/self/stat').is_file(),'Linux process identities')
    def test_linux_watchdog_independent_process(self):
        td = self.active(fake=False)
        plan = lc.load_json(td/'context-plan.json',{})
        h.put(td/'context-plan.json',dict(plan,patrol_elapsed=peer.REVIEW_INTERVAL))
        self.add(td)
        folder.mkdir(exist_ok=True)
        h.put(folder/'decisions.json',dict(last_attempt_at=time.time()-peer.REVIEW_INTERVAL-2))
        stub = self.root/'fake-review'
        stub.write_text("#!/usr/bin/python3\nimport json,sys,time\nfrom pathlib import Path\n"
                        "req=json.load(sys.stdin)\nassert 'long_turn_activity' in str(req)\n"
                        "assert Path.cwd()!=Path(%r)\n"
                        "Path(%r).write_text('start')\ntime.sleep(.4)\n"
                        "print(json.dumps({'result':'Observed while busy','usage':{'input_tokens':9}}))\n"
                        % (str(self.root),str(self.root/'called')))
        stub.chmod(0o700)
        os.environ['CLAUDE_BIN']=str(stub)
        ticks=lc.process_start_ticks(os.getpid())
        cfg=h.rt.watchdog_config()
        cfg['POLL_SEC']=.04
        seen=[]
        done = []
        def identity(pid):
            if (self.root/'called').exists() and not (td/'supervisor-patrol.json').exists():
                seen.append(True)
            if (td/'supervisor-patrol.json').is_file():
                done.append(True)
            return None if len(done)>6 or time.time()>deadline else ticks
        deadline=time.time()+15
        with mock.patch.object(subprocess,'Popen',real_popen), mock.patch.object(
                h.rt,'process_identity',side_effect=identity),mock.patch.object(h.rt,'watchdog_config',return_value=cfg):
            self.assertEqual(h.rt.watch_turn(td,td.name,os.getpid(),ticks),0)
        self.assertTrue(seen)
        self.assertIn('Observed while busy',lc.patrol_notice(self.root,td))
        self.assertEqual(len((folder/'usage.jsonl').read_text().splitlines()),1)


# Real adapter and installed Claude hook. Only the two model binaries are fixtures.
@unittest.skipUnless(Path('/proc/self/stat').is_file(),'Linux adapter')
class Adapter(unittest.TestCase):
    def exercise(self, engine):
        import runtime_dispatch_test as d
        import shutil
        case=d.Dispatch()
        case.setUp()
        self.addCleanup(case.doCleanups)
        # Compress only the fixture clock. No production environment override.
        templates=case.p/'fixture-templates'
        shutil.copytree(str(d.T),str(templates),ignore=shutil.ignore_patterns('__pycache__'))
        script=templates/'research-colleague.py'
        script.write_text(script.read_text(encoding='utf8').replace(
            'REVIEW_INTERVAL = 3 * 3600','REVIEW_INTERVAL = 0.25'),encoding='utf8')
        self.addCleanup(setattr,d,'T',d.T)
        d.T=templates
        (case.p/'.lemvo-mode').write_text('unattended\n')
        (case.p/folder).mkdir(exist_ok=True)
        h.put(case.p/folder/'decisions.json',dict(last_attempt_at=time.time()-peer.REVIEW_INTERVAL-1))
        code = r'''
import subprocess,shlex
if '--no-session-persistence' in args or '--ephemeral' in args:
    assert 'long_turn_activity' in sys.stdin.read()
    assert 'LEMVO_TURN_DIR' not in os.environ
    assert not Path('CHARTER.md').exists()
    if '--ephemeral' in args:
        print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='A separate perspective.'))))
        print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=18))))
    else:
        print(json.dumps(dict(result='A separate perspective.',usage=dict(input_tokens=18))))
    sys.exit(0)
if is_claude:
    print(json.dumps(dict(type='assistant',message=dict(content=[dict(type='tool_use',id='i',name='Read')]))),flush=True)
else:
    print(json.dumps(dict(type='item.completed',item=dict(type='command_execution',command='python estimator.py'))),flush=True)
deadline=time.time()+12
while time.time()<deadline and not Path('.lemvo-colleague/patrol.json').exists():
    time.sleep(.05)
if is_claude:
    settings=json.loads(Path('.claude/settings.local.json').read_text())
    hook=settings['hooks']['PreToolUse'][-1]['hooks'][0]['command']
    cmd=shlex.split(hook,comments=True)
    event=json.dumps(dict(hook_event_name='PreToolUse',tool_name='Bash',tool_input=dict(command='python estimator.py')))
else:
    cmd=[sys.executable,str(Path(os.environ['TEST_TEMPLATES'])/'research-colleague.py'),'--notice']
    event=''
out=[]
for _ in range(2):
    out.append(subprocess.check_output(cmd,input=event.encode(),timeout=5).decode())
Path('delivered.json').write_text(json.dumps(out))
'''
        for binary in ('claude','codex'):
            (case.bin/binary).write_text(d.FAKE.replace('message=args[',code+'\nmessage=args['))
        run=case.adapter(engine,LEMVO_MANAGED_ROOT=str(case.p),LEMVO_MESSAGE_KIND='runtime',
                         HOME=str(case.p),TEST_TEMPLATES=str(d.T),LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1',
                         LEMVO_QUOTA_DIR=str(case.p/'quota'),CLAUDE_PERMS_EXTRA='')
        self.assertEqual(run.returncode,0,(run.stdout+run.stderr)[-1200:])
        notes=lc.load_json(case.p/'delivered.json',[])
        self.assertEqual(len(notes),2)
        self.assertIn('A separate perspective.',notes[0],str(notes))
        self.assertNotIn('A separate perspective.',notes[1])
        self.assertTrue(lc.load_json(case.p/folder/'patrol.json',{}).get('committed'))
        usage=(case.p/folder/'usage.jsonl').read_text().splitlines()
        self.assertEqual(len(usage),1)
        self.assertEqual(json.loads(usage[0])['transport'],engine)

    def test_claude_adapter(self):
        self.exercise('claude')

    def test_codex_adapter(self):
        self.exercise('codex')



class ClockTests(unittest.TestCase):
    setUp, active, add = Patrol.setUp, Patrol.active, Patrol.add

    def test_stream_keeps_early_tools_and_accepts_completed_claude_input_once(self):
        path = Path('stream.jsonl')
        def line(arg, ident='call-id'):
            tool=dict(type='tool_use', name='Bash', id=ident, input=arg)
            return (json.dumps(dict(type='assistant',message=dict(content=[tool])))+'\n').encode()
        full = line({'command':'python eval.py --tail-classes --wait-gpu 0'})
        path.write_bytes(line({})+full[:30])
        stream=peer._ActivityCensus(path)
        stream.advance(path.stat().st_size)
        self.assertFalse(stream.counts)
        with path.open('ab') as out:
            out.write(full[30:]+full+line({'command':'sleep 60 && tail -1 x.log'},'poll'))
            out.write(b'x'*(2*1024*1024)+b'\n')
            out.write(line({'command':'python train.py | tail -1'},'training'))
        end = path.stat().st_size
        stream.advance(end)
        self.assertLess(stream.offset,end)
        self.assertEqual(stream.counts,{'command':1})
        while stream.advance(end):
            pass
        self.assertEqual(stream.counts,{'command':2})
        self.assertFalse(stream.waiting)
        self.assertEqual(peer._activity(path,0),stream.counts)

    def test_pause_wait_and_nonactive_intervals_are_not_charged(self):
        td=self.active()
        clock=peer.PatrolClock(td)
        start=clock.last
        interval=peer.REVIEW_INTERVAL
        clock.tick(start+17,0)
        for index,marker in enumerate(('HOLD','.lemvo-paused'),1):
            Path(marker).touch()
            clock.tick(start+index*interval,0)
            Path(marker).unlink()
        clock.tick(start+3*interval,0,active=False)
        with mock.patch.object(clock.heartbeat,'active_waits',return_value=['registered-wait']):
            clock.tick(start+4*interval,0)
        self.add(td,'Bash')
        size=(td/'engine-stdout.jsonl').stat().st_size
        clock.tick(start+5*interval,size)
        clock.tick(start+6*interval,size)
        self.assertAlmostEqual(clock.elapsed,17)
        self.add(td)
        size=(td/'engine-stdout.jsonl').stat().st_size
        clock.tick(start+7*interval,size)
        clock.tick(start+7*interval+11,size)
        self.assertAlmostEqual(clock.elapsed,28)

    def test_next_window_survives_cache_hit_or_failed_child_without_process_churn(self):
        td=self.active()
        clock=peer.PatrolClock(td)
        interval=peer.REVIEW_INTERVAL
        stream=td/'engine-stdout.jsonl'
        child=mock.Mock()
        child.poll.return_value=1
        with mock.patch.object(subprocess,'Popen',return_value=child) as spawn:
            clock.tick(clock.last+interval,0)
            spawn.assert_not_called()
            self.add(td)
            clock.tick(clock.last+1,stream.stat().st_size)
            self.assertEqual(spawn.call_count,1)
            plan=lc.load_json(td/'context-plan.json',{})
            first=peer.patrol_snapshot(td,plan)
            self.assertEqual(first[0],{'inspection':1})
            for _ in range(6):
                self.add(td)
                clock.tick(clock.last+61,stream.stat().st_size)
            self.assertEqual(spawn.call_count,1)
            clock.tick(clock.last+interval,stream.stat().st_size)
            self.assertEqual(spawn.call_count,2)
            second=peer.patrol_snapshot(td,plan)
            self.assertEqual(second[0],{'inspection':6})
            self.assertGreater(second[1],first[1])
            with stream.open('ab') as out:
                out.write(b'{"type":"stream_event"}\n')
            clock.tick(clock.last+interval,stream.stat().st_size)
            self.assertEqual(spawn.call_count,2)
            clock.finish()
            self.assertIsNone(peer.patrol_snapshot(td,plan))
            child.wait.assert_not_called()


class PatrolDelivery(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def pending(self):
        td, plan, _ = self.prepare('first')
        folder.mkdir(exist_ok=True)
        note = dict(scope=plan['patrol_scope'], key='b'*64, turn_id=td.name,
                    advice='Question the action mapping.')
        h.put(folder/'patrol.json', note)
        # A real pending reply always follows a reservation. Exercise scope
        # isolation without a fresh, unrelated synchronous consultation.
        h.put(folder/'decisions.json',dict(last_key=note['key'],answered=True,
                                            last_attempt_at=int(time.time())))
        self.dispatch = True
        return td, note

    def test_failed_event_does_not_orphan_and_reprepare_is_idempotent(self):
        src, note = self.pending()
        with mock.patch.object(peer, 'invoke', return_value=None) as paid:
            peer.dispatch_event(src, 'claude', {'event_fingerprint': 'timeout'}, 'test', {})
            self.assertEqual(paid.call_count, 1)
        td, _, text = self.prepare('second')
        self.assertIn(note['advice'], text)
        prompt = td/'prompt.md'
        h.w.prepare(td, td/'input.md', prompt, engine='claude', run_pi_arbiter=True)
        self.assertEqual(prompt.read_text(encoding='utf-8').count(note['advice']), 1)
        self.assertFalse(lc.patrol_notice(self.root, td))
        self.assertFalse((td/'supervisor-notice.json').exists())
        self.settle(td)
        self.assertEqual(lc.load_json(folder/'patrol.json', {}).get('committed'), 'second')
        self.assertNotIn(note['advice'], self.prepare('third')[2])

    def test_replaced_prompt_has_no_receipt_and_can_retry(self):
        _, note = self.pending()
        td, _, text = self.prepare('second')
        self.assertIn(note['advice'], text)
        (td/'prompt.md').write_text('Different prompt.')
        self.settle(td)
        self.assertNotIn('supervisor_notice', lc.load_json(td/'work-settlement.json', {}))
        self.assertEqual(lc.load_json(folder/'patrol.json', {}), note)
        nt, _, text = self.prepare('third')
        self.assertIn(note['advice'], text)
        self.settle(nt)
        self.assertEqual(lc.load_json(folder/'patrol.json', {}).get('committed'), 'third')

    def test_recovery_retires_only_the_delivered_key_in_its_scope(self):
        _, note = self.pending()
        td, _, text = self.prepare('second')
        self.assertIn(note['advice'], text)
        newer = dict(note, key='c'*64, advice='Check the alternate action.')
        h.put(folder/'patrol.json', newer)
        self.settle(td)
        h.w.settle(td, 0)
        self.assertEqual(lc.load_json(folder/'patrol.json', {}), newer)
        h.put(folder/'patrol.json', dict(note, scope='a-different-direction'))
        h.w.settle(td, 0)
        self.assertNotIn('committed', lc.load_json(folder/'patrol.json', {}))
        self.assertNotIn(note['advice'], self.prepare('third')[2])
        h.put(folder/'patrol.json', note)
        h.w.settle(td, 0)
        self.assertEqual(lc.load_json(folder/'patrol.json', {}).get('committed'), 'second')


class EvidenceDelivery(unittest.TestCase):
    setUp, prepare, settle = Patrol.setUp, Patrol.prepare, staticmethod(Patrol.settle)
    active, add, dispatch_snapshot = Patrol.active, Patrol.add, Patrol.dispatch_snapshot

    def test_real_handoff_and_old_plan_without_next_task(self):
        td, plan, _ = self.prepare('first')
        Path('train.py').write_text('def score(x):\n    return x\n')
        h.put('dev.json',dict(score=0.4))
        self.settle(td,artifact_refs=['train.py','dev.json'])
        new = self.active()
        current = lc.load_json(new/'context-plan.json',{})
        old = peer._settled_evidence(current)
        self.assertIn('settled_lens_direction_id',old)
        self.assertEqual(old['settled_method_branch'],'')
        self.assertNotIn('method_branch',old)
        self.assertEqual([len(i) for i in peer._reading_room(old,())[1:]],[1,1])
        for name in ['settled_method_branch','settled_lens_direction_id','patrol_scope']:
            old.pop(name)
        h.put('.lemvo-last-work-result.json',old)
        self.assertEqual(peer._settled_evidence(current),old)
        h.put(td/'context-plan.json',dict(plan,branch='A',lens_direction_id='L',patrol_scope=None))
        self.assertFalse(peer._settled_evidence(current))
        named = dict(current,branch='A',lens_direction_id='L')
        self.assertEqual(peer._settled_evidence(named),old)
        h.put('.lemvo-last-work-result.json',dict(old,settled_method_branch='A',settled_lens_direction_id='L'))
        self.assertTrue(peer._settled_evidence(named))
        self.assertFalse(peer._settled_evidence(dict(named,lens_direction_id='M')))
        self.assertFalse(peer._settled_evidence(dict(named,branch='B')))
        h.put('.lemvo-last-work-result.json',dict(old,invalid_observation=True))
        self.assertFalse(peer._settled_evidence(named))

    def test_failed_patrol_does_not_consume_direct_request(self):
        td = self.active()
        self.add(td)
        with mock.patch.object(peer,'invoke',return_value=None) as paid:
            self.dispatch_snapshot(td)
            self.dispatch_snapshot(td)
            paid.assert_called_once()
        state = lc.load_json(folder/'decisions.json',{})
        self.assertFalse(set(state) & {'reviewed_evidence','last_key','patrol','in_flight'})
        obs = dict(key='fresh',worker_question='What differentiates the two variants?',facts={'stage':'design'})
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Vary the input.')) as paid:
            answer = peer.proactive_consult(td,{}, {}, [], observer=obs)
            self.assertEqual(answer['advice'],'Vary the input.')
            paid.assert_called_once()

    def test_changed_source_with_same_activity_is_reviewable(self):
        td = self.active()
        self.add(td,'Edit')
        h.put(td/'work-result.json',dict(artifact_refs=['method.py']))
        answers = [dict(advice='{"read":["S1"]}'),dict(advice='Compare them.')]*2
        with mock.patch.object(peer,'invoke',side_effect=answers) as paid:
            for n, count in [(1,2),(1,2),(2,4)]:
                Path('method.py').write_text('def measure():\n    return %s\n'%n)
                self.dispatch_snapshot(td)
                self.assertEqual(paid.call_count,count)
                state=lc.load_json(folder/'decisions.json',{})
                state['last_attempt_at'] -= peer.REVIEW_INTERVAL+1
                h.put(folder/'decisions.json',state)
            self.assertIn('return 2',str(paid.call_args))

    def test_explicit_pickup_with_missing_environment(self):
        td = self.active('codex')
        self.add(td,'codex')
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Use paired scores.')):
            self.dispatch_snapshot(td)
        with mock.patch.dict(os.environ,LEMVO_TURN_ID='other'):
            self.assertFalse(peer._notice(td))
        with mock.patch.dict(os.environ):
            for key in ['LEMVO_MANAGED_ROOT','LEMVO_TURN_DIR','LEMVO_TURN_ID']:
                os.environ.pop(key,None)
            self.assertIn('Use paired scores.',peer._notice(td))
            self.assertFalse(peer._notice(td))


if __name__ == '__main__':
    unittest.main()
