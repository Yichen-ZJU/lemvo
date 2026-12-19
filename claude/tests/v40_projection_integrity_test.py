#!/usr/bin/env python3
"""Regression tests for read-only evidence grouping and comparison identity."""
import importlib.util
import itertools
from pathlib import Path
import unittest


path = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates/research-evidence.py'
spec = importlib.util.spec_from_file_location('evidence', str(path))
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def row(exp, seed, score, ref=None, **kwargs):
    r = dict(exp_id=exp, family_id='method' if ref else 'control', seed=seed, metric=score,
             status='completed', eval_contract='dev-v1', split='dev', metric_name='acc',
             direction='maximize')
    if ref:
        r['baseline_exp_id'] = ref
    r.update(kwargs)
    return r


def render(view):
    return '\n'.join(ev.render_comparison_view(view)[0])


class ProjectionIntegrity(unittest.TestCase):
    def setUp(self):
        self.b1 = row('b1', 1, .70)
        self.b2 = row('b2', 2, .70)
        self.c1 = row('c1', 1, .50, 'b1', observation_uid='u', revision=1)
        self.c2 = row('c2', 2, .70, 'b2')
        self.rows = [self.b1, self.b2, self.c1, self.c2]

    def test_disputed_version_excludes_only_affected_seed_in_any_order(self):
        rows = self.rows + [dict(self.c1, metric=.90)]
        expected = ev.comparison_view(rows)
        self.assertEqual(expected['total_valid_observations'], 3)
        self.assertEqual(expected['conflicts'][0]['ids'], ['c1', 'u'])
        self.assertEqual({r['value'] for r in expected['conflicts'][0]['observations']}, {.50, .90})
        self.assertIn('u@1', render(expected))
        pair, = expected['groups'][0]['paired_comparisons']
        self.assertEqual((pair['n_pairs'], pair['mean_delta']), (1, 0))
        self.assertEqual(pair['per_seed'][0]['seed'], 2)
        for perm in itertools.permutations(rows):
            self.assertEqual(ev.comparison_view(perm), expected)

    def test_mirror_secondary_conflicts_and_newer_revision(self):
        same = dict(self.c1, status='succeeded', note='copied from receipt')
        self.assertEqual(ev.comparison_view(self.rows + [same])['total_valid_observations'], 4)
        for key, left, right in [('metrics', {'cost': .1}, {'cost': .2}),
                                 ('method_signature', 'plain', 'augmented'),
                                 ('comparison_group', 'A', 'B')]:
            x, y = dict(self.c1, **{key: left}), dict(self.c1, **{key: right})
            cv = ev.comparison_view([x, y])
            self.assertEqual(cv['total_groups'], 0)
            self.assertIn('u@1', render(cv))
            corrected = dict(self.c1, revision=2, metric=.65)
            self.assertEqual(ev.comparison_view([x, y, corrected]), ev.comparison_view([corrected]))
        other_project = dict(self.c1, metric=.95, project_uid='other')
        self.assertEqual(ev.comparison_view(self.rows + [other_project])['total_valid_observations'], 5)

    def test_pre_merge_does_not_overwrite_a_conflicting_receipt(self):
        for left, right in [('plain', 'augmented'), ('a', 'b')]:
            first, second = dict(self.c1, arm_id=left), dict(self.c1, arm_id=right)
            self.assertEqual(ev.current_observation(ev.index_records([first, second]), second), (None, []))
            # A partial record can complete a more specific matching record.
            current, _ = ev.current_observation(ev.index_records([self.c1, first]), first)
            self.assertEqual(current['arm_id'], left)

    def test_retracted_or_conflicted_reference_never_resolves_from_unfiltered_index(self):
        base = dict(self.b1, observation_uid='ub', revision=1)
        for correction in (dict(retracts=['b1']), dict(base, status='retracted'),
                           dict(base, revision=2, status='retracted'), dict(base, metric=.99)):
            rows = [base, self.c1, correction]
            cv = ev.comparison_view(rows, index=ev.index_records(rows))
            g, = cv['groups']
            self.assertEqual(g['n_observations'], 1)
            self.assertFalse(g['paired_comparisons'])
            self.assertFalse(g['explicit_comparisons'])
            self.assertEqual(g['reference_issues'][0]['ref'], 'b1')

    def test_unknown_seed_common_reference_is_not_two_pairs(self):
        unseeded = dict(self.b1, seed=None, role='baseline')
        cv = ev.comparison_view([unseeded, self.c1, dict(self.c2, baseline_exp_id='b1')])
        group, = cv['groups']
        self.assertFalse(group['paired_comparisons'])
        self.assertFalse(group['explicit_comparisons'])
        self.assertIn('[single-run]', render(cv))
        self.assertIn('reference seed unknown', render(cv))
        self.assertEqual(len(group['unpaired_references']), 2)
        self.assertAlmostEqual(group['unpaired_references'][0]['descriptive_delta'], -.2)
        self.assertNotIn('LOO', render(cv))
        # A historical explicitly linked one-off contrast remains available.
        cv = ev.comparison_view([unseeded, dict(self.c1, seed=None)])
        self.assertIn('c1 minus b1', render(cv))
        self.assertFalse(cv['groups'][0]['paired_comparisons'])

    def test_ambiguous_seed_omitted_without_dropping_unrelated_pair(self):
        repeated = dict(self.b1, exp_id='b1-again', seed='01', metric=.5)
        cv = ev.comparison_view(self.rows + [repeated])
        group, = cv['groups']
        pair, = group['paired_comparisons']
        self.assertEqual([r['seed'] for r in pair['per_seed']], [2])
        self.assertEqual(group['reference_issues'][0]['issue'], 'duplicate_seed_pair')
        self.assertFalse(any('c1 minus' in d for d in group['explicit_comparisons']))

    def test_cross_group_or_cross_budget_reference_not_used_as_pair(self):
        for a, b in [({'comparison_group': 'A'}, {'comparison_group': 'B'}),
                     ({'training_budget': '1ep'}, {}),
                     ({'effective_config': {'eval_seed': 101}}, {'effective_config': {'eval_seed': 202}})]:
            rows = [dict(self.b1, **a), dict(self.c1, **b)]
            cv = ev.comparison_view(rows)
            if 'effective_config' in a:
                # Training seed held fixed, evaluation seed is the repeated axis.
                self.assertEqual(cv['groups'][0]['repeated_axis'], 'eval_seed')
            else:
                self.assertEqual(len(cv['groups']), 2)
            self.assertFalse(any(g['paired_comparisons'] for g in cv['groups']))
            self.assertNotIn(' minus ', render(cv))

    def test_distinct_methods_with_same_family_not_treated_as_sign_reversal(self):
        for key, left, right in [('method_signature', 'plain', 'augmented'),
                                 ('arm_id', 'plain', 'augmented'),
                                 ('effective_config', {'data': {'source': 'web'}},
                                                      {'data': {'source': 'human'}})]:
            rows = [self.b1, self.b2, dict(self.c1, **{key: left}), dict(self.c2, metric=.95, **{key: right})]
            cv = ev.comparison_view(rows)
            group, = cv['groups']
            self.assertEqual(len(group['arms']), 3)
            self.assertEqual(sorted(p['mean_delta'] for p in group['paired_comparisons']), [-.20, .25])
            self.assertNotIn('SIGN REVERSAL', render(cv))

    def test_dataset_and_random_axes_visible_in_compact_header(self):
        for key, left, right in [('dataset', 'NewsQA', 'BioQA'),
                                 ('effective_config', {'seed': 1, 'eval_seed': 101}, {'seed': 2, 'eval_seed': 202})]:
            cv = ev.comparison_view([dict(self.b1, **{key: left}), dict(self.b2, **{key: right})])
            self.assertEqual(len(cv['groups']), 2)
            for value in ('NewsQA', 'BioQA') if key == 'dataset' else ('eval_seed=101', 'eval_seed=202'):
                self.assertIn(value, render(cv))

    def test_only_reconstruct_counts_for_discrete_accuracy_with_known_denominator(self):
        for metric, offset, counted in [('roc_auc', 0, False), ('f1', 0, False),
                                        ('acc', .001, False), ('acc', 0, True)]:
            rows = [dict(r, metric_name=metric, metric=r['metric'] + offset, n_examples=100)
                    for r in self.rows]
            pair, = ev.comparison_view(rows)['groups'][0]['paired_comparisons']
            self.assertEqual('item_delta' in pair['max_influence_seed'], counted)


if __name__ == '__main__':
    unittest.main()
