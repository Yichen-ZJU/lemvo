"""Per-attempt output accounting on local, isolated projects."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest


TEMPLATES = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
spec = importlib.util.spec_from_file_location('strategy_accounting', str(TEMPLATES / 'research-strategy.py'))
strategy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strategy)


def job(uid, expected=None, **kw):
    row = dict(event='terminal', status='succeeded', run_id=uid, attempt_uid=uid, name='task-' + uid)
    if expected:
        row['expected_delivery'] = expected
    return dict(row, **kw)


def measurement(uid, **kw):
    return dict(dict(exp_id=uid, attempt_uid=uid, run_id=uid, status='completed',
                     metric_name='acc', metric=0.73, split='dev'), **kw)


class DeliveryAccountingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'logs').mkdir()

    def snapshot(self, history, rows=()):
        for path, records in ((strategy.JOBS_HISTORY_FILE, history), (strategy.EXPERIMENTS_LOG, rows)):
            (self.root / path).write_text(''.join(json.dumps(r) + '\n' for r in records), encoding='utf-8')
        return strategy.analyze(self.root)

    def test_four_rows_of_one_job_do_not_hide_another(self):
        rows = [measurement('a', exp_id='a%d' % i, observation_uid='oid%d' % i,
                            seed=i, config={'seed': i}) for i in range(4)]
        snap = self.snapshot([job('a'), job('b')], rows)
        self.assertEqual(snap['completed_experiments'], 4)
        self.assertEqual(snap['unlogged_job_runs'], 1)
        self.assertEqual(snap['unconfirmed_job_ids'], ['b'])
        snap = self.snapshot([job('a', 'measurements'), job('b', 'measurements')], rows)
        self.assertEqual(snap['missing_job_ids'], ['b'])
        self.assertEqual(snap['unconfirmed_job_runs'], 0)

    def test_single_declared_gap_reaches_handoff_once(self):
        self.snapshot([job('missing-01', 'measurements')])
        work = strategy._lc.load_sibling(str(TEMPLATES / 'research-strategy.py'), 'work-unit.py')
        previous = Path.cwd()
        try:
            os.chdir(str(self.root))
            turn = Path('turns/first')
            turn.mkdir(parents=True)
            Path('input.md').write_text('runtime tick', encoding='utf-8')
            work.prepare(turn, 'input.md', turn / 'prompt.md', 'codex')
            text = (turn / 'prompt.md').read_text(encoding='utf-8')
            self.assertEqual(text.count('Expected outputs not located'), 1)
            self.assertIn('missing-01', text)
            self.assertNotIn('UNLOGGED JOB TELEMETRY WARNING', text)
        finally:
            os.chdir(str(previous))

    def test_retry_ambiguous_and_conflicting_ownership(self):
        jobs = [job(uid, 'measurements', run_id='train', project_uid='p', arm_id='arm')
                for uid in ('first', 'second')]
        first = measurement('first', run_id='train')
        for wrong in (dict(project_uid='other'), dict(arm_id='other'), dict(attempt_uid='other')):
            second = dict(measurement('second', run_id='train'), **wrong)
            self.assertEqual(self.snapshot(jobs, [first, second])['missing_job_ids'], ['second'])
        snap = self.snapshot(jobs, [first, measurement('second', run_id='train', attempt_uid=None)])
        self.assertEqual(snap['unconfirmed_job_ids'], ['second'])
        self.assertEqual(snap['missing_job_runs'], 0)

    def test_progress_and_withdrawals_never_regenerate_experiments(self):
        jobs = [job('a', 'measurements'), job('b', 'measurements'), job('c', 'process')]
        rows = [measurement('a', status='running'), measurement('b', retracted=True)]
        snap = self.snapshot(jobs, rows)
        self.assertEqual(snap['completed_experiments'], 0)
        self.assertEqual(snap['missing_job_ids'], ['a'])
        self.assertEqual(snap['unconfirmed_job_ids'], ['b'])
        self.assertEqual(snap['telemetry_source'], 'experiments')

    def test_no_mixed_telemetry_and_no_job_score_as_evidence(self):
        jobs = [job(str(i), model='Qwen3.5-0.8B', metric=1.0) for i in range(6)]
        rows = [measurement('0')]
        plain, mixed = self.snapshot([], rows), self.snapshot(jobs, rows)
        self.assertEqual(mixed['unconfirmed_job_runs'], 5)
        self.assertEqual(mixed['telemetry_source'], 'experiments')
        for field in ('consecutive_small_model_runs', 'fidelity_counts', 'completed_experiments',
                      'anchor_best', 'incremental_streak'):
            self.assertEqual(mixed[field], plain[field])

    def test_declared_artifacts_need_all_files_but_never_a_score(self):
        (self.root / 'raw.bin').write_bytes(b'raw')
        snap = self.snapshot([job('a', 'artifacts', result_file='raw.bin'),
                              job('b', 'artifacts', result_files=['raw.bin', 'missing.bin']),
                              job('c', 'artifacts', result_file='../outside'),
                              job('d', 'artifacts'), job('e', 'process')])
        self.assertEqual(snap['missing_job_ids'], ['b'])
        self.assertEqual(snap['unconfirmed_job_ids'], ['c', 'd'])
        self.assertEqual(snap['completed_experiments'], 0)
        self.assertEqual(snap['telemetry_source'], 'experiments')

    def test_published_receipts_keep_contract_after_registry_rotation(self):
        events = strategy._lc.load_sibling(str(TEMPLATES / 'research-strategy.py'), 'job-events.py')
        receipts = self.root / '.runtime-events'
        (self.root / 'model.bin').write_bytes(b'checkpoint')
        rows = [job('a', 'artifacts', result_file='model.bin'), job('b', 'measurements'),
                job('c', 'process'), job('d')]
        events.publish(rows, receipts)
        events.publish(rows, receipts)
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['job_history_runs'], 4)
        self.assertEqual(snap['missing_job_ids'], ['b'])
        self.assertEqual(snap['unconfirmed_job_ids'], ['d'])
        (self.root / strategy.EXPERIMENTS_LOG).write_text(json.dumps(measurement('b')) + '\n', encoding='utf-8')
        self.assertEqual(strategy.analyze(self.root)['missing_job_runs'], 0)

    def test_dangling_symlink_is_not_a_confirmed_gap(self):
        try:
            (self.root / 'link').symlink_to(self.root / 'missing')
        except (OSError, NotImplementedError):
            self.skipTest('Symlink creation unavailable')
        snap = self.snapshot([job('a', 'artifacts', result_file='link')])
        self.assertEqual(snap['unconfirmed_job_ids'], ['a'])
        self.assertEqual(snap['missing_job_runs'], 0)


if __name__ == '__main__':
    unittest.main()
