"""Managed CLI waits release the worker. Native hooks still own their waits."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('LEMVO_RUNTIME_TEMPLATES', str(
    Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates')))


def module(filename):
    spec = importlib.util.spec_from_file_location(filename, str(ROOT / filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ew = module('event-wait.py')
helper = module('autoloop-helper.py')
jobs = module('job-events.py')


class ManagedWait(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.turn = self.root / 'turns' / 'unit-1'
        self.turn.mkdir(parents=True)
        self.runtime = ew.Runtime(self.root)
        self.marker = self.root / 'ready.json'
        self.report = self.turn / 'work-result.json'
        self.handoff = self.turn / 'managed-wait.json'
        self.receipts = self.root / '.lemvo-receipts'
        self.env = patch.dict(os.environ, LEMVO_MANAGED_ROOT=str(self.root),
                              LEMVO_TURN_ID=self.turn.name, LEMVO_TURN_DIR='turns/unit-1')
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop('RUNTIME_EVENTS_ROOT', None)
        proc = dict(pid=100001, start='345', state='S', uid=42)
        for ctx in (patch.object(ew._lc, 'proc_identity', return_value=proc),
                    patch.object(os, 'getuid', create=True, return_value=42),
                    patch.object(self.runtime, 'ancestors', return_value=set())):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.job = self.runtime.register(100001, job_id='A', done=[str(self.marker)], task_ids=['a1'])
        self.stop = dict(hook_event_name='Stop', last_assistant_message=(
            '<runtime_wait>{"job_ids":["A"],"independent_work_pending":false}</runtime_wait>'))
        self.pre = dict(hook_event_name='PreToolUse', tool_name='TaskOutput', tool_input={'task_id': 'a1'})

    def turn_result(self, rc='0', nxt='continue'):
        argv = ['helper', 'write-turn-result', 'succeeded' if rc == '0' else 'failed',
                nxt, rc, str(self.turn), self.turn.name, str(self.root), '', '', '']
        path = self.turn / 'result.json'
        if path.exists():
            path.unlink()
        with patch.object(sys, 'argv', argv):
            helper.cmd_write_turn_result()
        return ew.read(path)

    def test_explicit_wait_no_sleep_no_receipt_and_fallback(self):
        with patch.object(ew.time, 'sleep', side_effect=AssertionError('managed wait blocked')):
            value = self.runtime.wait({}, [self.job], 'explicit')
        self.assertEqual(value['state'], 'waiting_jobs')
        self.assertEqual(ew.read(self.handoff)['jobs'], [['A', '100001', '345']])
        self.assertFalse(list(self.receipts.glob('*.json')))
        self.assertFalse(list((self.runtime.state / 'waits').glob('*.json')))
        self.assertNotIn('wait_started', (self.runtime.state / 'events.jsonl').read_text())
        self.assertEqual(self.turn_result()['next_action'], 'waiting_jobs')
        self.assertEqual(self.turn_result(nxt='needs_user')['next_action'], 'needs_user')
        self.assertNotEqual(self.turn_result(rc='1')['next_action'], 'waiting_jobs')
        ew.atomic(self.report, {'status': 'completed'})
        self.assertEqual(self.turn_result()['next_action'], 'continue')
        ew.atomic(self.report, {'status': 'waiting'})
        self.assertEqual(self.turn_result()['runtime_reason'], 'work-unit-idle')

    def test_stop_and_pending_receipt_go_to_owner_once(self):
        self.assertEqual(self.runtime.hook(dict(self.stop, hook_event_name='SubagentStop')), {})
        self.assertFalse(self.handoff.exists())
        self.assertEqual(self.runtime.hook(dict(self.stop, last_assistant_message=
                                              self.stop['last_assistant_message'].replace('false', 'true'))), {})
        self.assertFalse(self.handoff.exists())
        ew.atomic(self.marker, dict(status='succeeded', metrics={'acc': .75}))
        self.assertEqual(self.runtime.hook(self.stop), {})
        self.assertFalse(list((self.runtime.state / 'delivered').glob('*')))
        for _ in range(2):
            jobs.reconcile(self.root / '.lemvo-jobs.json', self.root / 'states.json', self.receipts)
        events = list(self.receipts.glob('job-event-*.json'))
        self.assertEqual(len(events), 1)
        self.assertFalse(ew.read(events[0])['consumed'])
        self.assertEqual(self.runtime.hook(self.stop), {})
        self.assertFalse(ew.read(events[0])['consumed'])

    def test_status_poll_does_not_block_task_or_steal_authority(self):
        bash = dict(self.pre, tool_name='Bash', tool_input={'command': 'sleep 3600; ps -p 100001'})
        with patch.object(ew.time, 'sleep', side_effect=AssertionError('managed hook blocked')):
            for request in [self.pre, bash]:
                reply = self.runtime.hook(request)['hookSpecificOutput']
                self.assertEqual(reply['permissionDecision'], 'deny')
                self.assertIn('finish this turn', reply['permissionDecisionReason'])
        self.assertFalse(self.handoff.exists())
        self.assertEqual({}, self.runtime.hook(dict(self.pre, tool_input={'task_id': 'a1', 'block': False})))
        self.assertEqual({}, self.runtime.hook(dict(self.pre, tool_input={'task_id': 'unrelated'})))
        self.assertEqual({}, self.runtime.hook(dict(bash, tool_input={'command': 'sleep 1; python train.py'})))

    def test_reused_pid_missing_registration_and_stale_turn_cannot_arm_idle(self):
        self.runtime.hook(self.stop)
        self.assertTrue(self.handoff.exists())
        with patch.object(ew._lc, 'proc_identity', return_value=dict(start='999', state='S')):
            self.assertEqual(self.turn_result()['next_action'], 'continue')
        ew.atomic(self.handoff, dict(turn_id='other', jobs=[['A', '100001', '345']]))
        self.assertEqual(self.turn_result()['next_action'], 'continue')
        ew.atomic(self.root / '.lemvo-jobs.json', [])
        reply = self.runtime.wait({}, [self.job], 'explicit')
        self.assertEqual(reply['state'], 'registration_missing')
        self.assertEqual(self.turn_result()['next_action'], 'continue')

    def test_no_loss_when_result_arrives_alongside_live_work(self):
        second = self.runtime.register(100002, job_id='B', done=['b.json'])
        ew.atomic(self.marker, dict(status='succeeded', metrics={'acc': .75}))
        result = self.runtime.wait({}, [self.job, second], 'explicit')
        self.assertEqual((result['state'], result['job_id']), ('completed', 'A'))
        path = self.receipts / result['receipt_file']
        self.assertFalse(ew.read(path)['consumed'])
        self.assertEqual(self.runtime.wait({}, [self.job, second], 'explicit')['job_ids'], ['B'])
        self.assertFalse(ew.read(path)['consumed'])
        ew.atomic(self.report, {'status': 'waiting', 'handled_events': [result['event_key']]})
        jobs.confirm_observed(self.turn, self.receipts)
        self.assertTrue(ew.read(path)['consumed'])

    def test_short_join_bounded_and_standalone_wait_unchanged(self):
        with patch.object(ew.time, 'monotonic', side_effect=[0., 1., 2., 31.]), patch.object(ew.time, 'sleep') as nap:
            result = self.runtime.wait({}, [self.job], 'explicit', 500.)
        self.assertEqual(result['state'], 'waiting_jobs')
        nap.assert_called_once()
        os.environ['LEMVO_MANAGED_ROOT'] = str(self.root.parent)
        with patch.object(ew.time, 'sleep', side_effect=lambda _: ew.atomic(self.marker, {'status': 'done'})) as nap:
            result = self.runtime.hook(self.stop)
        self.assertEqual(result.get('decision'), 'block')
        nap.assert_called_once()
        self.assertEqual(self.runtime.hook(self.stop), {})

    def test_live_context_advice_once_without_permission_change(self):
        work = dict(self.pre, tool_name='Bash', tool_input={'command': 'python train.py'})
        live = self.turn / 'request-context-live.json'
        note = dict(handoff_suggested=True, latest_input_tokens=130000, max_context_tokens=120000)
        ew.atomic(live, dict(note, turn_id='old'))
        self.assertEqual({}, self.runtime.hook(work))
        ew.atomic(live, note)
        self.assertEqual({}, self.runtime.hook(dict(work, agent_id='helper')))
        out = self.runtime.hook(work)['hookSpecificOutput']
        self.assertIn('130000', out['additionalContext'])
        self.assertNotIn('permissionDecision', out)
        self.assertNotIn('updatedInput', out)
        self.assertEqual({}, self.runtime.hook(work))

    def test_real_prompt_and_cli_handoff(self):
        source = self.turn / 'input.md'
        output = self.turn / 'prompt.md'
        source.write_text('user request')
        def prompt():
            subprocess.check_call([sys.executable, str(ROOT / 'runtime-support.py'),
                                   'prompt', str(source), str(output)], cwd=str(self.root), timeout=12)
            return output.read_text(encoding='utf-8')
        managed = prompt()
        self.assertIn(' register --root ', managed)
        self.assertIn('status="waiting"', managed)
        self.assertNotIn(' wait --root ', managed)
        reply = subprocess.check_output([sys.executable, str(ROOT / 'event-wait.py'), 'wait', '--job-id', 'A'],
                                        cwd=str(self.root), timeout=8)
        self.assertEqual(json.loads(reply.decode())['state'], 'waiting_jobs')
        os.environ.pop('LEMVO_MANAGED_ROOT')
        self.assertIn(' wait --root ', prompt())

    @unittest.skipUnless(Path('/proc/self/stat').is_file(), 'Linux producer identity')
    def test_installed_hooks_live_pid_and_cli_registration(self):
        producer = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], cwd=str(self.root))
        try:
            def cli(*args):
                return json.loads(subprocess.check_output(
                    [sys.executable, str(ROOT / 'event-wait.py')] + list(args),
                    cwd=str(self.root), timeout=8).decode())
            reg = cli('register', '--pid', str(producer.pid), '--job-id', 'C', '--done', 'c.json')
            self.assertEqual(reg['controller'], 'managed')
            self.assertEqual(cli('wait', '--job-id', 'C')['state'], 'waiting_jobs')
            subprocess.check_call([sys.executable, str(ROOT / 'configure-event-runtime.py'), 'install',
                                   '--root', str(self.root), '--engine', 'claude', '--templates', str(ROOT)],
                                  cwd=str(self.root), stdout=subprocess.DEVNULL, timeout=8)
            hooks = ew.read(self.root / '.claude' / 'settings.local.json')['hooks']
            def invoke(event):
                cmd = hooks[event['hook_event_name']][0]['hooks'][0]['command']
                return json.loads(subprocess.check_output(['sh', '-c', cmd], input=json.dumps(event).encode(),
                                                        cwd=str(self.root), timeout=8).decode())
            request = dict(self.pre, tool_name='Bash',
                           tool_input={'command': 'sleep 3600; ps -p %d' % producer.pid})
            self.assertEqual(invoke(request)['hookSpecificOutput']['permissionDecision'], 'deny')
            self.assertEqual(invoke(dict(self.stop, last_assistant_message=
                                         self.stop['last_assistant_message'].replace('"A"', '"C"'))), {})
            self.assertEqual(ew.read(self.handoff)['hook'], 'stop')
            subprocess.check_call([sys.executable, str(ROOT / 'autoloop-helper.py'), 'write-turn-result',
                                   'succeeded', 'continue', '0', str(self.turn), self.turn.name,
                                   str(self.root), '', '', ''], cwd=str(self.root), timeout=8)
            self.assertEqual(ew.read(self.turn / 'result.json')['next_action'], 'waiting_jobs')
            self.assertIsNone(producer.poll())
        finally:
            if producer.poll() is None:
                producer.terminate()
            producer.wait(timeout=8)


if __name__ == '__main__':
    unittest.main()
