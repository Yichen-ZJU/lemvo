"""Read-side publication semantics on a disposable local project. No CLI engines."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


TEMPLATES = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
sys.path.insert(0, str(TEMPLATES))
import lemvo_common as lc


def module(name):
    return lc.load_sibling(str(TEMPLATES / 'lemvo_common.py'), name + '.py')


delivery = module('job-delivery')
strategy = module('research-strategy')
store = module('experience-store')
review = module('research-colleague')
brief = module('research-brief')


def put(path, body):
    path.write_text(json.dumps(body) + '\n', encoding='utf8')


def observation(name, value, **kw):
    return dict(exp_id=name, metric=value, metric_name='accuracy', status='completed',
                direction='maximize', split='dev', dataset='private', seed=1, **kw)


class BatchSources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        home, self.root, self.target = folder/'home', folder/'source', folder/'target'
        home.mkdir()
        self.target.mkdir()
        (self.root/'logs').mkdir(parents=True)
        self.space = folder/'operator.json'
        env = patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                         LEMVO_EXPERIENCE_SPACE=str(self.space))
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.root))
        self.log = self.root / 'logs/experiments.jsonl'
        self.uid = strategy._ev.ensure_project_uid(self.root)
        self.clock = review.PatrolClock.__new__(review.PatrolClock)
        self.clock.td = self.root/'turn'

    def job(self, name):
        return dict(run_id=name, job_id='job-' + name, run_uid='run-' + name,
                    attempt_uid='attempt-' + name, project_uid=self.uid)

    def stage(self, name, *rows):
        return delivery.stage(self.root, self.job(name), list(rows), verifier='fixture-v1')

    def publish(self, batch):
        return delivery.publish_batch(self.root, batch, allow=lambda: True)

    def test_visibility_provenance_and_accounting(self):
        before = self.clock._stamp()
        batch = self.stage('wave', observation('arm-a', .5), observation('arm-b', .8))
        self.assertEqual(strategy.load_experiments(), [])
        self.assertEqual(before, self.clock._stamp())
        path = self.publish(batch)
        self.assertNotEqual(before, self.clock._stamp())
        self.assertFalse(self.log.exists())
        rows = strategy.load_experiments()
        self.assertEqual({r['exp_id'] for r in rows}, {'arm-a', 'arm-b'})
        self.assertEqual({brief.observation(r)['source'] for r in rows},
                         {path.relative_to(self.root).as_posix()})
        put(self.root/strategy.JOBS_HISTORY_FILE,
            dict(self.job('wave'), status='succeeded', event='terminal', expected_delivery='measurements'))
        snap = strategy.analyze()
        self.assertEqual((snap['telemetry_source'], snap['completed_experiments'],
                          snap['job_history_runs'], snap['unlogged_job_runs']), ('experiments', 2, 1, 0))
        self.assertFalse(self.log.exists())
        path.write_bytes(path.read_bytes() + b'{"metric":99}\n')
        self.assertEqual(strategy.load_experiments(), [])

    def test_candidate_is_not_an_artifact_or_legacy_measurement(self):
        ordinary = observation('legacy', .6, batch_uid='old-display-label')
        hidden = dict(observation('not-yet', .99), metrics={'accuracy': .99})
        candidate = dict(hidden, delivery_candidate=True)
        claimed = dict(hidden, delivery_uid='self-asserted')
        self.log.write_text(''.join(json.dumps(r) + '\n' for r in (ordinary, candidate, claimed)),
                            encoding='utf8')
        self.assertEqual([r['exp_id'] for r in strategy.load_experiments()], ['legacy'])
        refs = ['.lemvo-delivery/waiting.json', 'logs/batches/fake.json',
                'results/candidate-dev.json', 'results/claim-dev.json']
        for name, row in zip(refs, [hidden, hidden, candidate, claimed]):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            put(path, row)
        self.assertFalse(review._measurements(dict(artifact_refs=refs), []))
        self.assertFalse(brief.measurement_tables(refs))
        self.assertFalse(strategy.audit_workspace_execution(self.root, set())['unharvested_eval_files'])
        put(self.root/'actual.json', hidden)
        self.assertTrue(brief.measurement_tables(['actual.json']))
        self.assertTrue(review._measurements(dict(artifact_refs=['actual.json']), []))

    def test_root_dispatch_mirror_correction_and_withdrawal(self):
        name = 'candidate-lifecycle-1'
        put(self.log, dict(self.job('wave'), exp_id=name, status='running',
                           family_id='original', metric=99))
        self.publish(self.stage('wave', observation(name, .75)))
        mirror = self.root/'results.tsv'
        mirror.write_text('iteration\tmetric\tstatus\tdescription\n1\t0.75\tKEEP\t' +
                          name + ' mirror\n', encoding='utf8')
        rows = strategy.load_experiments()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual((rows[0]['family_id'], rows[0]['metric']), ('original', .75))
        mirror.unlink()
        uid = rows[0]['observation_uid']
        with self.log.open('a', encoding='utf8') as out:
            out.write(json.dumps(dict(self.job('wave'), observation_uid=uid, revision=1,
                                      **observation(name, .3))) + '\n')
        self.assertEqual([r['metric'] for r in strategy.load_experiments()], [.3])
        with self.log.open('a', encoding='utf8') as out:
            out.write(json.dumps(dict(status='retracted', retracts=[uid])) + '\n')
        self.assertEqual(strategy.analyze()['completed_experiments'], 0)

    def test_batch_only_source_permissions_availability_and_retraction(self):
        notes = self.space.with_name('notes.json')
        put(notes, [dict(id='approved', approved=True, condition='Uncertain decisions',
                         action='Compare masked signals', limit='Reversible masks',
                         pairs=[dict(candidate='a', baseline='b', metric='accuracy')])])
        put(self.space, dict(mode='shadow', projects=[
            dict(root=str(self.root), family='one', write=True, sync_on_settle=True,
                 annotations=str(notes), providers=['codex']),
            dict(root=str(self.target), family='two', read=True, providers=['codex'])]))
        self.publish(self.stage('base', observation('b', .5, role='baseline')))
        self.assertIsNone(store.refresh_source(self.root, 'claude'))
        self.assertEqual(store.refresh_source(self.root, 'codex')['active'], 0)
        self.assertIsNone(store.refresh_source(self.root, 'codex'))
        self.publish(self.stage('variant', observation('a', .7, baseline_exp_id='b',
                                                      completed_at='2099-01-01')))
        self.assertEqual(store.refresh_source(self.root, 'codex')['active'], 0)
        self.assertIsNone(store.refresh_source(self.root, 'codex'))
        self.assertFalse(self.log.exists())
        with patch.object(store.time, 'time', return_value=store._utc('2099-01-02')):
            self.assertEqual(store.refresh_source(self.root, 'codex')['active'], 1)
            result = store.lookup(self.target, 'codex')
            self.assertIn('+0.2', result['cards'][0]['evidence'])
            self.assertNotIn('private', json.dumps(result))
            put(self.log, dict(status='retracted', retracts=['a']))
            self.assertFalse(store.lookup(self.target, 'codex')['cards'])
            self.assertEqual(store.refresh_source(self.root, 'codex')['active'], 0)


if __name__ == '__main__':
    unittest.main()
