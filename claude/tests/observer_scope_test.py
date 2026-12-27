"""Offline checks for the scope of progress and the comparison shown to a reviewer."""
import importlib.util
import os
from pathlib import Path
import unittest


T = Path(os.environ.get('LEMVO_TEMPLATE_ROOT') or
         Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates').resolve()
spec = importlib.util.spec_from_file_location('observer_strategy', str(T / 'research-strategy.py'))
strategy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strategy)
ev = strategy._ev


def result(name, **fields):
    row = dict(exp_id=name, status='completed', dataset='arena', metric_name='accuracy',
               metric=0.51, split='dev', direction='maximize')
    row.update(fields)
    return row


def progress(row, goal='Improve accuracy on real held-out examples'):
    return ev.project_progress({'project_progress': {'work_since_target': 3}}, goal, 'accuracy',
                               [row], [], True, False, False, False, 'current')


class ObserverScope(unittest.TestCase):
    def test_dataset_name_does_not_mask_simulated_source(self):
        for kwargs in (dict(provenance='synthetic'),
                       dict(effective_config={'dataset': 'arena', 'provenance': 'simulated'}),
                       dict(result={'provenance': {'source': '仿真'}})):
            row = result('run', **kwargs)
            self.assertEqual(progress(row)['work_since_target'], 4)
            self.assertTrue(ev.controlled_source(row))
            self.assertNotEqual(strategy.classify_fidelity(row)[0], 'toy_or_micro')
            self.assertTrue(progress(row, 'Improve accuracy in simulation')['target_changed'])
            self.assertTrue(progress(row, '比较仿真和真实样本的准确率')['target_changed'])
            self.assertEqual(ev.comparison_view([row])['total_valid_observations'], 1)

    def test_effective_source_and_missing_provenance(self):
        row = result('run', provenance='synthetic', effective_config={'provenance': 'field'})
        for sample in (row, result('run'), result('run', dataset='Toyota')):
            self.assertTrue(progress(sample)['target_changed'])
            self.assertNotEqual(strategy.classify_fidelity(sample)[0], 'toy_or_micro')
        declared = result('run', effective_config={'is_target_benchmark': True, 'provenance': 'synthetic'})
        self.assertNotEqual(strategy.classify_fidelity(declared)[0], 'toy_or_micro')
        self.assertTrue(progress(declared, 'Improve synthetic accuracy')['target_changed'])
        self.assertFalse(progress(declared)['target_changed'])

    def test_primary_contract_beats_lookalike_without_hiding_local_results(self):
        rows = [result('proxy', eval_contract='lab'), result('reference', eval_contract='public'),
                result('different_direction', eval_contract='public', direction='minimize')]
        scope = ['public', 'dev', 'accuracy', 'maximize']
        for ordered in (rows, list(reversed(rows))):
            groups = ev.comparison_view(ordered, primary_scope=scope)['groups']
            self.assertEqual(len(groups), 3)
            self.assertEqual([(g['eval_contract'], g['direction']) for g in groups if g['is_primary_scope']],
                             [('public', 'maximize')])
            self.assertTrue(groups[0]['is_primary_scope'])
        self.assertFalse(any(g['is_primary_scope'] for g in ev.comparison_view(
            rows, primary_scope=['other', 'dev', 'accuracy'])['groups']))

    def test_strategy_signature_preserves_recorded_axes(self):
        target = result('target', eval_contract='field', eval_size=300)
        other = result('other', eval_contract='field', eval_size=20)
        scope = [ev.scope_contract(target), 'dev', 'accuracy', 'maximize']
        groups = ev.comparison_view([other, target], primary_scope=scope)['groups']
        self.assertEqual([g['is_primary_scope'] for g in groups], [True, False])
        self.assertEqual(groups[0]['rows'][0]['id'], 'target')


if __name__ == '__main__':
    unittest.main()
