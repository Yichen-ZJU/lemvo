#!/usr/bin/env python3
"""Offline integration tests for the worker's read-only batch command."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BRIEF = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates/research-brief.py'


class BriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()

    def write(self, name, obj):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith('.jsonl'):
            text = ''.join(json.dumps(row) + '\n' for row in obj)
        else:
            text = obj if isinstance(obj, str) else json.dumps(obj)
        path.write_text(text, encoding='utf-8')
        return path

    def call(self, *args, **kwargs):
        p = subprocess.run([sys.executable, '-B', str(BRIEF), '--root', str(self.root)] + list(args),
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'), encoding='utf-8',
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if kwargs.get('bad'):
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn('Traceback', p.stderr)
            return p
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_batch_scope_and_identity(self):
        common = dict(metric_name='accuracy', split='dev', status='completed')
        rows = [dict(common, exp_id='A', run_id='a1', value=0),
                dict(common, exp_id='B', run_id='b1', value=.5),
                dict(common, exp_id='A', run_id='a2', value=.9),
                dict(dict(common, split='test'), exp_id='C', run_id='c1', value=1)]
        self.write('logs/experiments.jsonl', rows)
        batch = self.call('--run', 'a1', '--compare', 'a1', 'b1')
        self.assertEqual(batch['observation_count'], 1)
        self.assertEqual(batch['observations'][0]['value'], 0)
        self.assertEqual(batch['comparison']['candidate_minus_baseline'], -.5)
        self.assertEqual(self.call('--compare', 'A', 'b1')['comparison']['issue'], 'ambiguous_reference')
        self.assertIn('issue', self.call('--compare', 'c1', 'b1')['comparison'])
        rows.append(dict(common, exp_id='D', run_id='d1', value=.3, metric=.9))
        self.write('logs/experiments.jsonl', rows)
        self.assertIn('issue', self.call('--compare', 'd1', 'b1')['comparison'])

    def test_only_attributable_result_offers_confirmation_key(self):
        job = dict(run_id='R', job_id='J', attempt_id='X', done_file='done.json')
        self.write('.lemvo-jobs.json', [job, dict(job, run_id='B', done_file='partial.json')])
        self.write('done.json', dict(run_id='R', attempt_id='X', status='succeeded', metrics={'acc': 0}))
        self.write('partial.json', '{"status": "succeeded",')
        def snapshot():
            return {p.name: p.read_bytes() for p in self.root.iterdir()}
        before = snapshot()
        batch = self.call()
        self.assertEqual(before, snapshot())
        jobs = {j['run_id']: j for j in batch['jobs']}
        self.assertTrue(jobs['R']['event_key'])
        self.assertEqual(jobs['R']['metrics']['acc'], 0)
        self.assertNotIn('event_key', jobs['B'])
        self.assertEqual(self.call('--run', 'R')['jobs'][0]['event_key'], jobs['R']['event_key'])
        self.write('.lemvo-receipts/job-event-revised.json',
                   dict(job, trigger='job-terminal', terminal_revision=2, status='succeeded',
                        terminal_content='other', event_key='prior'))
        revised = self.call('--run', 'R')['jobs'][0]['event_key']
        self.assertNotIn(revised, ('prior', jobs['R']['event_key']))
        self.assertEqual(self.call('--run', 'R')['jobs'][0]['event_key'], revised)
        self.write('done.json', dict(run_id='R', attempt_id='old', status='succeeded'))
        self.assertNotIn('event_key', self.call('--run', 'R')['jobs'][0])

    def test_bounded_incremental_log(self):
        log = self.write('train.log', 'epoch 0\nValueError: input\nRuntimeError: wrapper\n')
        first = self.call('--log', log.name, '--limit', '1')['logs'][0]
        self.assertEqual(first['first_error_in_window'], 'ValueError: input')
        self.assertEqual(len(first['last_in_window']), 1)
        with log.open('a', encoding='utf-8') as f:
            f.write('继续\n')
        second = self.call('--log', log.name, '--cursor', first['next_cursor'])['logs'][0]
        self.assertEqual(second['last_in_window'], ['继续'])
        self.assertIsNone(second['first_error_in_window'])
        self.write(log.name, 'failed retry\n' + 'xy\n' * 180000)
        third = self.call('--log', log.name, '--cursor', second['next_cursor'])['logs'][0]
        self.assertTrue(third['reset'])
        self.assertTrue(third['more'])
        self.assertLessEqual(third['scanned_bytes'][1], 512 * 1024)
        self.write('../outside.log', 'private outside text')
        proc = self.call('--log', '../outside.log', bad=True)
        self.assertNotIn('private outside text', proc.stdout + proc.stderr)

    def test_read_curves_and_code_without_importing(self):
        self.write('train.py', 'def fit(x):\n    return x * 2\nfit(3)\nraise RuntimeError("do not run")\n')
        self.write('progress.jsonl', [dict(global_step=s, metrics=dict(loss=1./s)) for s in (1, 2)])
        result = self.call('--log', 'progress.jsonl', '--limit', '1', '--symbol', 'train.py', 'fit')
        self.assertEqual(result['logs'][0]['curve_count'], 2)
        self.assertEqual(result['logs'][0]['curve'][0]['metrics']['loss'], .5)
        self.assertEqual(result['code']['definitions'][0]['line'], 1)
        self.assertEqual(result['code']['call_sites'][0]['line'], 3)

    def test_partial_accounting_and_recoveries(self):
        row = dict(turn_id='t1', type='service-error', cost_scope='engine=claude',
                   tokens_in=10, cache_read=20, cache_write=30, tokens_out=40,
                   cost_usd_delta='0.9', ts='2026-12-15T00:00:00Z')
        self.write('.autoloop-prep-ledger.jsonl', [
            row, dict(row, type='recovered-turn'),
            dict(row, turn_id='t2', type='work-turn', cost_scope='engine=codex', tokens_in=90),
            dict(turn_id='t3', type='work-turn', cost_scope='engine=claude', tokens_in=10)])
        self.write('turns/t1/work-result.json', {'summary': 'API Error: 429'})
        self.write('turns/t2/manifest.json', {'started_utc': '2026-12-15T00:02:31Z'})
        self.write('turns/t1/engine-stdout.jsonl', [
            {'type': 'assistant', 'message': {'id': 'a', 'content': [{'type': 'tool_use'}],
                'usage': dict(input_tokens=50, cache_read_input_tokens=20, cache_creation_input_tokens=0)}},
            {'type': 'user', 'message': {'content': [dict(type='tool_result', content='output')]}},
            {'type': 'result', 'usage': dict(input_tokens=999999), 'num_turns': 3}])
        report = self.call('--activity', '--prices', '1', '2', '3', '4')['costs']
        self.assertEqual(report['matching_turns'], 3)
        one, two, three = report['turns']
        self.assertEqual(one['trace']['tool_calls'], 1)
        self.assertEqual(one['trace']['tool_result_chars'], 6)
        self.assertEqual(one['trace']['observed_peak_input'], 70)
        self.assertEqual(one['reported_delta_usd'], .9)
        self.assertAlmostEqual(one['estimated_usd'], .0003)
        self.assertTrue(one['http_429'])
        self.assertEqual(one['gap_to_next_dispatch_sec'], 151)
        self.assertIsNone(two['uncached_input'])
        self.assertIsNone(three['output'])
        self.assertIsNone(report['shown_totals']['estimated_usd'])
        overridden = self.call('--turn', 't2', '--input-basis', 'includes-read')['costs']['turns'][0]
        self.assertEqual(overridden['uncached_input'], 70)
        self.assertNotIn('estimated_usd', overridden)


if __name__ == '__main__':
    unittest.main()
