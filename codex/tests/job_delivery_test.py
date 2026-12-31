"""Offline registration, delivery, recovery and scope checks. No model or GPU."""
import io
import json
import os
from pathlib import Path
from unittest import mock
import unittest

import v382_continuity_test as h

jd, wait = h.load('job-delivery'), h.load('event-wait')
w = h.w
events = w._load_job_events_module()
ENTRY = '/opt/venv with space/bin/python'
SCRIPT = '/study/process.py'


def command(text, code=1, output=''):
    return dict(type='item.completed', item=dict(type='command_execution', command=text,
                exit_code=code, aggregated_output=output))


def log(td, rows):
    path = td / 'engine-stdout.jsonl'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf8')
    return path


class Delivery(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)
    proc = dict(pid=341, start='47', uid=7, state='R')

    def test_actual_producer_venv_and_pid_reuse(self):
        self.assertIsNone(jd.producer_context('/proc', dict(start='47'), None, None))
        entry = ENTRY.encode() + b'\0private\0--secret value'
        def link(path):
            return '/study' if path.endswith('cwd') else '/usr/bin/python3.12'
        with mock.patch.object(jd.os, 'readlink', side_effect=link), \
                mock.patch.object(Path, 'open', side_effect=lambda *args: io.BytesIO(entry)), \
                mock.patch.object(os.path, 'samefile', return_value=True):
            sample = jd.producer_context('/proc', self.proc, 'train', lambda pid: self.proc)
            self.assertEqual(sample['interpreter'], ENTRY)
            self.assertNotIn('private', json.dumps(sample))
            self.assertEqual(sample['executable'], '/usr/bin/python3.12')
            for change in (dict(start='48'), dict(uid=9), dict(state='Z')):
                self.assertIsNone(jd.producer_context('/proc', self.proc, 'train', lambda pid: dict(self.proc, **change)))
        with mock.patch.object(jd.os, 'readlink', return_value='/bin/bash'):
            sample = jd.producer_context('/proc', self.proc, 'train', lambda pid: self.proc)
            self.assertNotIn('interpreter', sample)

    def test_registration_to_prompt_no_false_signal_or_duplicate(self):
        rt = wait.Runtime(self.root)
        c = dict(source='proc', host=jd.socket.gethostname(), pid=341, pid_start='47',
                 stage='analysis', interpreter=ENTRY, cwd='/study', executable='/usr/bin/python3.12')
        module = wait._lc.load_sibling(wait.__file__, 'job-delivery.py', wait._EVENT_HELPERS)
        with mock.patch.object(rt, 'identity', return_value=self.proc), \
                mock.patch.object(rt, 'ancestors', return_value=set()), \
                mock.patch.object(os, 'getuid', return_value=7, create=True), \
                mock.patch.object(module, 'producer_context', return_value=c):
            rt.register(341, job_id='demo', stage='analysis', expected_delivery='process', attempt_uid='a')
            rt.register(341, job_id='demo')
            with self.assertRaises(ValueError):
                rt.register(341, job_id='demo', expected_delivery='measurements')
        job = w.load('.lemvo-jobs.json')[0]
        self.assertEqual(job['producer_context'], c)
        self.assertEqual(job['expected_delivery'], 'process')
        row = events.classify(dict(job, status='succeeded', exit_code=0))
        self.assertEqual(row['producer_context'], c)
        row.update(status='succeeded', exit_code=0, result={'rc':0})
        clean = {k:v for k,v in row.items() if k not in w._lc.JOB_CONTEXT_KEYS}
        self.assertEqual(events.event_key(clean), events.event_key(row))
        events.publish([row], '.lemvo-receipts')
        events.publish([clean], '.lemvo-receipts')
        self.assertEqual(len(Path('.lemvo-jobs-history.jsonl').read_text().splitlines()), 1)
        Path('.lemvo-jobs.json').rename('.lemvo-jobs.json.pending-receipt-test')
        Path('logs/experiments.jsonl').write_bytes(b'')
        td, plan, prompt = self.prepare('one')
        self.assertIn(ENTRY, prompt)
        self.assertEqual(w.load(td/'work-unit.json')['execution_handoff']['observed_producers'][0]['stage'], 'analysis')
        self.assertNotIn('First harvest', prompt)
        self.assertIn('These events are already delivered.', prompt)
        self.assertIn('Never copy a verified logs/batches/', prompt)
        self.assertFalse(plan['research_view']['new_evidence'])
        self.assertEqual(h.st.analyze(self.root)['unconfirmed_job_runs'], 0)
        self.assertEqual(Path('logs/experiments.jsonl').read_bytes(), b'')
        self.assertFalse(Path('logs/batches').exists())
        self.assertFalse(Path('.lemvo-delivery').exists())

    def test_mismatched_producer_context_is_omitted(self):
        row = dict(pid=341, pid_start='47')
        ctx = dict(row, source='proc', host=jd.socket.gethostname(), interpreter=ENTRY)
        for changed in [dict(host='another.host'), dict(pid=101), dict(pid_start='58'), dict(source='suggested')]:
            self.assertEqual(jd.handoff([(row, dict(ctx, **changed))], {}, w.load), {})
        sources = [(dict(row, run_id=key, attempt_uid=key), dict(ctx, cwd='bad\nfield')) for key in ('A','B')]
        notes = jd.handoff(sources, {}, w.load)['observed_producers']
        self.assertEqual([r['attempt_uid'] for r in notes], ['A','B'])
        self.assertNotIn('cwd', notes[0])
        binary = dict(ctx, interpreter=None, executable='/usr/bin/python3.12')
        note = jd.handoff([(row, binary)], {}, w.load)['observed_producers'][0]
        self.assertEqual(note['observed_binary_only'], binary['executable'])
        self.assertNotIn('interpreter', note)

    def test_many_producers_do_not_fill_the_prompt(self):
        before, _, _ = self.prepare('first')
        self.settle(before)
        for i in range(15):
            ctx = dict(source='proc', host=jd.socket.gethostname(), pid=300+i, pid_start='1',
                       stage='analysis', interpreter='/opt/env-%d/bin/python' % i, cwd='/study')
            events.publish([dict(status='succeeded', run_id='job-%s' % i, pid=300+i,
                                 pid_start='1', exit_code=0, producer_context=ctx)], '.lemvo-receipts')
        turn, _, prompt = self.prepare('summary')
        self.assertIn('work-unit.json#execution_handoff', prompt)
        self.assertNotIn('/opt/env-', prompt)
        notes = w.load(turn/'work-unit.json')['execution_handoff']['observed_producers']
        self.assertEqual(len(notes), 15)
        self.assertTrue(all('/opt/env-%s/' % r['run_id'].split('-')[-1] in r['interpreter'] for r in notes))

    def test_resolved_environment_error_and_secret_options(self):
        trace = jd.tool_facts(log(self.root, [
            command('python /tmp/analyze.py', 127, 'python: command not found'),
            command('/opt/venv/bin/python /tmp/analyze.py', 0),
            dict(type='result', permission_denials=[dict(tool_name='Bash', tool_input=dict(
                command='client -pExampleSecret'))])]))
        self.assertEqual(jd.problems(trace), [])
        self.assertNotIn('ExampleSecret', json.dumps(trace))
        self.assertEqual(trace['denied_tool_shapes'], ['Bash client'])

    def test_history_never_authorizes_or_crosses_stages(self):
        td, _, _ = self.prepare('train')
        log(td, [command('"%s" %s --token secret' % (ENTRY, SCRIPT), 0)])
        self.settle(td)
        td, _, before = self.prepare('analyse')
        self.assertNotIn(ENTRY, before)
        log(td, [command('python /else/process.py', 127, 'bash: python: command not found')])
        self.settle(td)
        td, _, other = self.prepare('other')
        self.assertNotIn(ENTRY, other)
        log(td, [command("/bin/bash -lc 'python %s'" % SCRIPT, 127, 'bash: python: command not found')])
        self.settle(td)
        _, _, prompt = self.prepare('recover')
        self.assertIn(ENTRY, prompt)
        self.assertIn('historical_interpreter', prompt)
        self.assertIn('command_not_found', prompt)
        self.assertNotIn('secret', prompt)
        self.assertNotIn(SCRIPT, prompt)

    def test_failure_classes_and_ambiguous_shell(self):
        rows = [command('python /x/a.py', 127, 'python: command not found'),
                command('/gone/python /x/b.py', 127, 'bash: /gone/python: No such file or directory'),
                command('python /x/c.py', 2, "python: can't open file '/x/c.py': No such file or directory"),
                command('python /x/d.py', 1, 'ModuleNotFoundError: private'),
                command('python /x/e.py', 1, 'Traceback (most recent call last):\n private'),
                command('python /x/f.py', 1, 'Permission denied'),
                command('python /x/empty.py', 1, 'unknown'),
                command('python /x/unsafe.py || true', 0, 'python: command not found'),
                command('echo "ModuleNotFoundError: private"', 1, 'ModuleNotFoundError: fake')]
        trace = jd.tool_facts(log(self.root, rows))
        self.assertEqual({r['outcome'] for r in jd.problems(trace)}, {
            'script_missing', 'dependency_missing', 'script_failed', 'access_error', 'unknown_failure'})
        self.assertEqual([r['outcome'] for r in trace['calls'][:2]], ['command_not_found', 'interpreter_unavailable'])
        self.assertEqual(len(trace['calls']), 7)
        self.assertEqual(trace['reported_denials'], 0)
        self.assertNotIn('private', json.dumps(trace))

    def test_denial_is_not_a_script_failure(self):
        arg = dict(command='python3 /secret/train.py --token example')
        log(self.root, [dict(type='assistant', message=dict(content=[
            dict(type='tool_use', name='Bash', id=k, input=arg) for k in ('one', 'two')])),
            dict(type='user', message=dict(content=[
                dict(type='tool_result', tool_use_id='one', is_error=True, content='Permission denied'),
                dict(type='tool_result', tool_use_id='two', is_error=True, content='ModuleNotFoundError: redacted')])),
            dict(type='result', permission_denials=[dict(tool_name='Bash', tool_use_id='one', tool_input=arg)])])
        packet = w._execution_facts(self.root, {})
        self.assertEqual(packet['reported_denials'], 1)
        self.assertEqual(packet['tool_failures'], [dict(script='train.py', outcome='dependency_missing')])
        self.assertNotIn('secret', json.dumps(packet))
        self.assertNotIn('example', json.dumps(packet))
        self.assertNotIn('redacted', json.dumps(packet))

    def test_claude_omitted_error_flag_records_success_but_invalid_flags_do_not(self):
        rows = []
        for key, fields in [('ok', {}), ('explicit', dict(is_error=False)),
                            ('bad', dict(is_error=0)), ('null', dict(is_error=None))]:
            rows.extend([
                dict(type='assistant', message=dict(content=[dict(type='tool_use', name='Bash',
                     id=key, input=dict(command='/env/bin/python /study/%s.py' % key))])),
                dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id=key,
                     content='done', **fields)]))])
        trace = jd.tool_facts(log(self.root, rows))
        self.assertEqual([r['script'] for r in trace['calls']], ['ok.py', 'explicit.py'])
        self.assertTrue(all(r['outcome'] == 'previous_success' for r in trace['calls']))

    def test_relative_retry_clears_only_the_same_script_and_never_creates_history(self):
        td, _, _ = self.prepare('retry')
        rows = [command('python first/run.py', 1, 'ModuleNotFoundError: x'),
                command('python scripts/run.py', 127, 'python: command not found'),
                dict(type='assistant', message=dict(content=[dict(type='tool_use', name='Bash',
                     id='retry', input=dict(command='/env/bin/python ./scripts/run.py'))])),
                dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id='retry', content='done')]))]
        log(td, rows)
        self.assertEqual(w._execution_facts(td, {})['tool_failures'],
                         [dict(script='run.py', outcome='dependency_missing')])
        self.settle(td)
        trace = w.load(td/'execution-observations.json')
        self.assertEqual(trace['history'], [])
        self.assertNotIn('/env/bin/python', json.dumps(trace))


if __name__ == '__main__':
    unittest.main()
