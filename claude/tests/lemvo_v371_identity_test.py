"""Offline replay of legacy aliases, explicit observations and concurrent writers."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


TPL = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def load(name):
    spec = importlib.util.spec_from_file_location(name, str(TPL / (name + '.py')))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


strategy = load('research-strategy')
gate = load('idea-gate')
ev = strategy._ev


class Identity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / 'logs/experiments.jsonl'
        self.log.parent.mkdir()

    def write(self, rows):
        self.log.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        return gate._load_exp_ledger_state(self.root)[0]

    def test_alias_order_does_not_choose_winner(self):
        first = dict(exp_id='p1-rkl_bc-L512', run_id='r1', value=.4433)
        second = dict(first, run_id='r2', value=.4783)
        candidate = dict(exp_id='new', value=.46, baseline_exp_id=first['exp_id'])
        for a, b in ((first, second), (second, first)):
            table = self.write([a, b, candidate])
            self.assertIn('ambiguous_reference', gate._validate_winning_comparator_run('new', table))
            self.assertIn('_ambiguous_reference', strategy.load_experiments(self.root)[-1])
            self.assertIn('ambiguous_reference', gate._validate_winning_comparator_run(first['exp_id'], table))
            table = self.write([a, b, dict(candidate, baseline_run_id='r1')])
            self.assertIsNone(gate._validate_winning_comparator_run('new', table))
            table = self.write([a, b, dict(candidate, baseline_run_id='r2')])
            self.assertIn('degraded', gate._validate_winning_comparator_run('new', table))

    def test_seed_and_arm_disambiguation_and_targeted_withdrawal(self):
        a = dict(exp_id='base', run_uid='r', arm_id='a', seed=1, metric=.4)
        b = dict(a, arm_id='b', seed=2, metric=.6)
        c = dict(exp_id='new', seed=1, metric=.5, baseline_exp_id='base')
        for rows in ([a, b], [b, a]):
            self.assertIsNone(gate._validate_winning_comparator_run('new', self.write(rows + [c])))
            withdrawn = dict(exp_id='base', arm_id='a', retracted=True)
            table = self.write(rows + [c, withdrawn])
            self.assertTrue(gate._validate_winning_comparator_run('new', table))
            results = {r['arm_id']: ev.invalid(r) for r in table['base']}
            self.assertEqual(results, {'a': True, 'b': False})
            self.write(rows + [dict(exp_id='erratum', retracts=['base'], retracted=True)])
            merged = strategy.load_experiments(self.root)
            self.assertEqual(len([r for r in merged if not ev.invalid(r)]), 2)
            self.assertEqual(merged[-1]['_unresolved_retraction'], ['base'])

    def test_lifecycle_uses_specific_run(self):
        first = dict(exp_id='x', run_id='r1', status='running', seed=11)
        other = dict(first, run_id='r2', seed=22)
        done = dict(exp_id='x', run_id='r1', status='completed', value=.20)
        merged = strategy._consolidate_records([first, other, done])
        self.assertEqual([(r['run_id'], r['seed']) for r in merged], [('r2', 22), ('r1', 11)])
        self.assertNotIn('seed', strategy._consolidate_records([other, done])[-1])

    def test_revision_and_distinct_observations(self):
        first = dict(exp_id='same', run_uid='r', attempt_uid='a', observation_uid='obs1',
                     metric_name='f1', value=.2, revision=1)
        second = dict(first, revision=2, value=.3)
        third = dict(first, observation_uid='obs2', metric_name='precision')
        self.assertEqual(ev.attempt_key(first), ev.attempt_key(third))
        for a, b in ((first, second), (second, first)):
            table = self.write([a, b, dict(second, timestamp=123), third])
            self.assertEqual(len(table['same']), 2)
            self.assertEqual(ev.primary_value(table['obs1']), .3)
            self.assertEqual(ev.primary_value(table['obs2']), .2)

    def test_zero_negative_and_conflicting_fields(self):
        for row in (dict(value=-1), dict(metric=0), dict(metric_name='loss', metrics={'loss': 0}),
                    dict(result={'value': 0}), dict(measurement={'value': 0})):
            self.assertEqual(ev.primary_value(row), strategy._extract_metric(row))
            self.assertIsNotNone(ev.primary_value(row))
        conflict = dict(metric=.4, value=.3)
        self.assertIsNone(ev.primary_value(conflict))
        self.assertTrue(ev.invalid(conflict))
        self.assertIsNone(strategy._extract_metric(conflict))
        self.assertEqual(ev.legacy_row_key(dict(value=1)), ev.legacy_row_key(dict(value=2)))
        self.assertNotEqual(ev.row_key(dict(value=1)), ev.row_key(dict(value=2)))
        self.assertNotEqual(ev.row_key(dict(seed=1)), ev.row_key(dict(seed=2)))
        self.assertNotEqual(ev.row_key(dict(baseline_run_id='a')), ev.row_key(dict(baseline_run_id='b')))

    def test_cli_locked_append_and_replay(self):
        command = [sys.executable, str(TPL / 'research-strategy.py'), 'log-experiment',
                   '--root', str(self.root), '--exp-id', 'same', '--family', 'one', '--tier', 'T2',
                   '--metric', '0.7', '--config-json', '{"seed":123}']
        env = dict(os.environ)
        env.pop('LEMVO_RUN_UID', None)
        env.pop('LEMVO_ATTEMPT_UID', None)
        def start(*args):
            return subprocess.Popen(command + list(args), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        jobs = [start() for _ in range(2)]
        for job in jobs:
            job.communicate(timeout=30)
        self.assertEqual(sorted(j.returncode for j in jobs), [0, 2])
        old = strategy.load_experiments(self.root)[0]
        self.assertTrue(old['attempt_uid'])
        again = start('--observation-uid', old['observation_uid'])
        again.communicate(timeout=30)
        self.assertEqual(again.returncode, 0)
        self.assertEqual(len(strategy.load_experiments(self.root)), 1)
        repeat = start('--allow-duplicate')
        repeat.communicate(timeout=30)
        self.assertEqual(repeat.returncode, 0)
        results = strategy.load_experiments(self.root)
        self.assertEqual(len(results), 2)
        self.assertNotEqual(results[0]['run_uid'], results[1]['run_uid'])

    def test_read_only_legacy_then_move_and_explicit_branch(self):
        original = self.root / 'old'
        original.mkdir()
        self.assertEqual(ev.project_uid(original), '')
        self.assertEqual(list(original.iterdir()), [])
        parent_id = ev.ensure_project_uid(original)
        moved = self.root / 'renamed'
        original.rename(moved)
        self.assertTrue(parent_id)
        self.assertEqual(ev.ensure_project_uid(moved), parent_id)
        child = self.root / 'fork'
        fork_id = ev.ensure_project_uid(child, parent_root=moved)
        self.assertNotEqual(parent_id, fork_id)
        self.assertEqual(ev.ensure_project_uid(child, parent_root=moved), fork_id)
        identity = json.loads((child / '.lemvo-project-id.json').read_text(encoding='utf-8'))
        self.assertEqual(identity['parent_project_uid'], parent_id)

    def test_tsv_mirror_and_independent_run_same_name(self):
        self.write([dict(exp_id='base', run_id='one', metric=.4, metric_name='acc')])
        (self.root / 'results.tsv').write_text('exp_id\trun_id\tmetric\tmetric_name\n'
                                              'base\tone\t0.4\tacc\nbase\ttwo\t0.4\tacc\n', encoding='utf-8')
        rows = strategy.load_experiments(self.root)
        self.assertEqual([r['run_id'] for r in rows], ['one', 'two'])
        self.assertEqual(len({r['_display_id'] for r in rows}), 2)
        index = gate._load_exp_ledger_state(self.root)[0]
        self.assertEqual(ev.resolve_record(index, 'base')[1], 'ambiguous_reference')
        self.assertEqual(ev.resolve_record(index, 'base@two')[0]['run_id'], 'two')

    def test_reference_revision_and_arm(self):
        a = dict(exp_id='both', run_uid='r', arm_id='a', observation_uid='oa', value=.4, revision=1)
        b = dict(a, arm_id='b', observation_uid='ob', value=.6)
        candidate = dict(exp_id='candidate', value=.5, baseline_run_uid='r', baseline_arm_id='a')
        table = self.write([a, b, candidate])
        self.assertIsNone(gate._validate_winning_comparator_run('candidate', table))
        stale = dict(candidate, baseline_revision=0)
        self.assertTrue(gate._validate_winning_comparator_run('candidate', self.write([a, b, stale])))
        self.write([a, b, dict(observation_uid='oa', retracted=True, revision=0)])
        self.assertFalse(any(ev.invalid(r) for r in strategy.load_experiments(self.root)))

    def test_unrelated_budget_is_not_a_matched_reference(self):
        a = dict(exp_id='old', metric=.1, eval_budget=100)
        b = dict(exp_id='new', value=.2, eval_budget=500, baseline_exp_id='old')
        table = self.write([a, b])
        self.assertTrue(gate._validate_winning_comparator_run('new', table))
        self.assertEqual(strategy.load_experiments(self.root)[1]['_reference_error'],
                         'incompatible_reference')

    def test_single_attempt_two_arms_and_corrected_terminal_history(self):
        baseline = dict(exp_id='base', run_uid='same', arm_id='left', value=.4)
        candidate = dict(exp_id='candidate', run_uid='same', arm_id='right', value=.5,
                         baseline_run_uid='same', baseline_arm_id='left')
        table = self.write([baseline, candidate])
        self.assertIsNone(gate._validate_winning_comparator_run('candidate', table))
        first = dict(run_id='alias', run_uid='first', attempt_uid='a', status='succeeded',
                     event='terminal', event_key='v1')
        second = dict(first, run_uid='second', attempt_uid='b', event_key='v2')
        correction = dict(first, status='failed', supersedes_event_key='v1', event_key='v3')
        history = self.root / '.lemvo-jobs-history.jsonl'
        for rows in ([first, second, correction], [correction, second, first]):
            history.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
            self.assertEqual(strategy.load_job_history(self.root), [second])

    def test_reserve_propagate_retry_and_replay(self):
        cli = [sys.executable, str(TPL / 'research-strategy.py'), 'reserve', '--root', str(self.root),
               '--launch-id', 'independent:42']
        first = json.loads(subprocess.check_output(cli))
        self.assertFalse(first['already_reserved'])
        replay = json.loads(subprocess.check_output(cli))
        self.assertTrue(replay['already_reserved'])
        self.assertEqual(first['env'], replay['env'])
        retry = ev.reserve_launch(self.root, 'independent:42', attempt=2)
        self.assertEqual(retry['run_uid'], first['run_uid'])
        self.assertNotEqual(retry['attempt_uid'], first['attempt_uid'])
        new = ev.reserve_launch(self.root, 'independent:43')
        self.assertNotEqual(new['run_uid'], first['run_uid'])
        with mock.patch.dict(os.environ, first['env']):
            measured = ev.measurement('m', {'acc': .8}, {'seed': 3})
        self.assertEqual(measured['attempt_uid'], first['attempt_uid'])
        self.assertEqual(measured['run_uid'], first['run_uid'])
        self.assertEqual(measured['project_uid'], first['project_uid'])
        log_command = [sys.executable, str(TPL / 'research-strategy.py'), 'log-experiment',
                       '--root', str(self.root), '--exp-id', 'm', '--family', 'x', '--tier', 'T2',
                       '--metric', '0.8', '--arm-id', 'arm1']
        env = dict(os.environ, **first['env'])
        for name in ('accuracy', 'accuracy', 'recall'):
            subprocess.check_output(log_command + ['--metric-name', name], env=env)
        rows = strategy.load_experiments(self.root)
        self.assertEqual(len(rows), 2)
        self.assertEqual(ev.attempt_key(rows[0]), ev.attempt_key(rows[1]))
        self.assertNotEqual(rows[0]['observation_uid'], rows[1]['observation_uid'])

    def test_queue_reservation_is_durable_before_handoff(self):
        qm = load('../../experiment-queue/scripts/queue_manager')
        folder = str(self.root)
        state_file = str(self.root / 'state.json')
        job = dict(id='long' * 16, cmd='python train.py')
        manifest = dict(project='demo', cwd=folder, conda_hook='true', gpus=[0],
                        phases=[dict(name='one', jobs=[job])])
        state = qm.load_state(state_file, manifest)
        qm.assign_jobs_to_phases(manifest, state)
        qm.screen_exists = lambda name: False
        qm.free_gpus = lambda *args: [0]
        qm.try_claim_gpu = lambda *args: True
        qm.update_wait_ticket_and_filter_gpus = lambda vals, *args: vals
        qm.release_gpu_claim = lambda *args: None
        qm.kill_screen = mock.Mock()
        child_commands = []
        def stub(cmd):
            if cmd.startswith('screen -dmS'):
                child_commands.append(cmd)
                active = qm.load_state(state_file, manifest)['jobs'][0]
                for key in ('project_uid', 'run_uid', 'attempt_uid'):
                    self.assertIn('LEMVO_%s=%s' % (key.upper(), active[key]), cmd)
                Path(active['exit_file']).write_text('0', encoding='utf-8')
                raise RuntimeError('mock interruption after handoff before queue state update')
            return '', 0
        qm.run = stub
        with self.assertRaisesRegex(RuntimeError, 'mock interruption'):
            qm.step(manifest, state, state_file, folder)
        pending = qm.load_state(state_file, manifest)
        self.assertEqual(pending['jobs'][0]['status'], 'pending')
        qm.step(manifest, pending, state_file, folder)
        finished = pending['jobs'][0]
        self.assertEqual(len(child_commands), 1)
        self.assertEqual(finished['status'], 'completed')
        self.assertEqual(finished['attempts'], 1)
        old = dict(finished)
        qm.reserve_job(finished, pending['meta'], folder, folder)
        self.assertEqual(finished['run_uid'], old['run_uid'])
        self.assertNotEqual(finished['attempt_uid'], old['attempt_uid'])
        self.assertNotEqual(finished['exit_file'], old['exit_file'])
        qm.screen_exists = lambda name: True
        qm.kill_screen.reset_mock()
        qm.launch_job(finished, 0, 'base', folder, folder, 'true', pending['meta'])
        self.assertEqual(len(child_commands), 1)
        qm.kill_screen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
