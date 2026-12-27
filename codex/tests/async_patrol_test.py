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
        plan['patrol_start'] = time.time() - peer.REVIEW_INTERVAL - 10
        h.put(td/'context-plan.json', plan)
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
        self.settle(td)
        next_td,plan,_ = self.prepare('another')
        self.assertLess(peer.PatrolClock(next_td).due,time.time())

    def test_timer_is_not_evidence_or_a_permission(self):
        td = self.active()
        self.add(td,'Bash')
        with mock.patch.object(peer,'invoke') as paid:
            peer.patrol(td)
            self.add(td)
            for path in ['.lemvo-paused','HOLD','.lemvo-steer-queue/q-new.md','turns/working/work-settlement.json']:
                p = Path(path)
                p.parent.mkdir(exist_ok=True)
                p.touch()
                peer.patrol(td)
                p.unlink()
            for key,val in [('LEMVO_QUOTA_PROBE','1'),('LEMVO_SUPERVISOR_MODE','off')]:
                with mock.patch.dict(os.environ, {key:val}):
                    peer.patrol(td)
            Path('.lemvo-mode').write_text('guided')
            peer.patrol(td)
            Path('.lemvo-mode').write_text('unattended')
            Path('.autoloop-turn-active').write_text('different|new')
            peer.patrol(td)
            paid.assert_not_called()

    def test_active_while_primary_busy_suppresses_repeat_and_hands_off_once(self):
        td = self.active()
        self.add(td)
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Test an alternate explanation.')) as paid:
            peer.patrol(td)
            self.assertEqual(paid.call_count,1)
            self.assertNotIn('private_command_text',str(paid.call_args))
            self.assertIn('inspection',str(paid.call_args))
            self.add(td)
            peer.patrol(td)
            state = lc.load_json(folder/'decisions.json',{})
            state['last_attempt_at'] -= peer.REVIEW_INTERVAL + 1
            h.put(folder/'decisions.json',state)
            peer.patrol(td)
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
            peer.patrol(td)
            self.assertEqual(paid.call_count,1)
        self.assertFalse((td/'implementation.json').exists())
        self.assertFalse((folder/'patrol.json').exists())

    def test_codex_unread_retried_after_failed_delivery(self):
        td = self.active('codex')
        self.add(td,'codex')
        with mock.patch.object(peer,'invoke',return_value=dict(advice='Independent finding.')) as paid:
            peer.patrol(td)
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
                peer.patrol(td)
            (waits/'cpu.json').unlink()
            h.rt.service_quota('record', str(int(time.time())+1000))
            peer.patrol(td)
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
            peer.patrol(td)
            paid.assert_not_called()
            h.put(folder/'decisions.json',dict(last_attempt_at=time.time()-peer.REVIEW_INTERVAL-10))
            peer.patrol(td)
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
            peer.patrol(td)
            self.assertEqual(paid.call_count,1)
            self.assertEqual(len((folder/'usage.jsonl').read_text().splitlines()),1)
        h.put('.lemvo-instructions.json',dict(revision=42))
        self.assertFalse(lc.patrol_notice(self.root,td))

    def test_clock_never_waits_for_review_or_restarts_on_same_snapshot(self):
        td = self.active()
        self.add(td)
        clock = peer.PatrolClock(td)
        start = clock.due
        child = mock.Mock()
        child.poll.side_effect=[None,0]
        with mock.patch.object(subprocess,'Popen',return_value=child) as spawn:
            clock.tick(start-1,100)
            spawn.assert_not_called()
            clock.tick(start+1,100)
            clock.tick(start+120,200)
            clock.tick(start+180,100)
            spawn.assert_called_once()
            child.wait.assert_not_called()

    @unittest.skipUnless(Path('/proc/self/stat').is_file(),'Linux process identities')
    def test_linux_watchdog_independent_process(self):
        td = self.active(fake=False)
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
        case=d.Dispatch()
        case.setUp()
        self.addCleanup(case.doCleanups)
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



if __name__ == '__main__':
    unittest.main()
