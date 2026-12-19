#!/usr/bin/env python3
"""Lemvo 4.0 P0 unified cross-seed comparison view, upgrade invariance, and replay semantics tests."""
import importlib.util
import itertools
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


TEMPLATES = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def load_mod(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), str(TEMPLATES / (name + '.py')))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ev = load_mod('research-evidence')
wu = load_mod('work-unit')
st = load_mod('research-strategy')
br = load_mod('research-brief')
lens = load_mod('lemvo-lens')


def _cvbench_rows(n_seeds=3, linked=True):
    rows = [
        dict(exp_id='base', run_id='base', status='completed', eval_contract='dev-v1',
             split='dev', metric_name='acc', metric=455.0 / 600.0, direction='maximize',
             n_examples=600, role='baseline'),
    ]
    ctrl_scores = {42: 445.0 / 600.0, 43: 378.0 / 600.0, 44: 447.0 / 600.0,
                   45: 440.0 / 600.0, 46: 442.0 / 600.0}
    cand_scores = {42: 460.0 / 600.0, 43: 451.0 / 600.0, 44: 453.0 / 600.0,
                   45: 456.0 / 600.0, 46: 454.0 / 600.0}
    for s in (42, 43, 44, 45, 46)[:n_seeds]:
        cid = 'vision_opd_%d' % s
        mid = 'ctx_va_blur_%d' % s
        rows.append(dict(
            exp_id=cid, run_id=cid, status='completed', eval_contract='dev-v1',
            split='dev', metric_name='acc', metric=ctrl_scores[s], direction='maximize',
            n_examples=600, family_id='vision_opd', seed=s,
        ))
        cand = dict(
            exp_id=mid, run_id=mid, status='completed', eval_contract='dev-v1',
            split='dev', metric_name='acc', metric=cand_scores[s], direction='maximize',
            n_examples=600, family_id='ctx_va_blur', seed=s,
        )
        if linked:
            cand['baseline_exp_id'] = cid
        rows.append(cand)
    return rows


class Lemvo40P0EvidenceViewTest(unittest.TestCase):
    def test_comparison_cli_focus_preserves_whole_pending_group_only(self):
        rows = _cvbench_rows()
        rows[-1]['observation_uid'] = 'pending-obs'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'logs').mkdir()
            unrelated = dict(rows[0], exp_id='other', run_id='other', dataset='elsewhere')
            (root / 'logs/experiments.jsonl').write_text(json.dumps(unrelated) + '\n', encoding='utf8')
            (root / '.lemvo-receipts').mkdir()
            rcpt = root / '.lemvo-receipts/job-event-example.json'
            rcpt.write_text(json.dumps(dict(run_id=rows[-1]['run_id'], status='succeeded',
                                            consumed=False, metrics={'result': rows})), encoding='utf8')
            before = rcpt.read_bytes()
            def view(*opts):
                cmd = [sys.executable, str(TEMPLATES / 'research-brief.py'), '--root',
                       tmp, '--comparison-view'] + list(opts)
                return json.loads(subprocess.check_output(cmd))['comparison_view']
            self.assertEqual(view()['total_valid_observations'], 8)
            focused = view('--run', 'pending-obs')
            self.assertEqual(focused['total_valid_observations'], 7)
            self.assertEqual(focused['groups'][0]['paired_comparisons'][0]['n_pairs'], 3)
            self.assertNotIn('other', focused['covered_run_ids'])
            self.assertEqual(view('--run', 'no-match')['groups'], [])
            self.assertEqual(rcpt.read_bytes(), before)

    def test_visual_opd_3seed_paired_with_untrained_single_run_ref(self):
        rows = _cvbench_rows(n_seeds=3, linked=True)
        cv = ev.comparison_view(rows)
        self.assertEqual(cv['total_groups'], 1)
        self.assertEqual(cv['total_valid_observations'], 7)
        g = cv['groups'][0]
        self.assertTrue(g['is_multi_seed'])
        self.assertEqual(g['repeated_axis'], 'seed')
        self.assertIn('training_budget', g['unknown_conditions'])

        # Tier 1 explicit paired summary.
        self.assertEqual(len(g['paired_comparisons']), 1)
        pc = g['paired_comparisons'][0]
        self.assertEqual(pc['strength'], 'explicit_paired')
        self.assertEqual(pc['candidate'], 'ctx_va_blur')
        self.assertEqual(pc['reference'], 'vision_opd')
        self.assertEqual(pc['n_pairs'], 3)
        self.assertAlmostEqual(pc['mean_delta'], 0.052222, places=5)
        self.assertAlmostEqual(pc['leave_one_seed_out']['43'], 0.0175, places=5)
        inf = pc['max_influence_seed']
        self.assertEqual(inf['seed'], 43)
        self.assertEqual(inf['item_delta'], 73)
        self.assertEqual(inf['total_item_delta'], 94)

        # Single-run untrained reference stays distinct (NOT broadcast to 3 seeds).
        base_arm = next(a for a in g['arms'] if a['variant'] == 'base')
        self.assertTrue(base_arm['single_run_reference'])
        self.assertEqual(base_arm['n_obs'], 1)

        # Tier 2 unlinked candidate reference against untrained base.
        crefs = {c['candidate']: c for c in g['candidate_references'] if c['reference'] == 'base'}
        self.assertIn('ctx_va_blur', crefs)
        self.assertFalse(crefs['ctx_va_blur']['linked'])
        self.assertAlmostEqual(crefs['ctx_va_blur']['unlinked_diff'], -0.000556, places=5)

        lines, shown, omitted = ev.render_comparison_view(cv)
        self.assertEqual(omitted, 0)
        self.assertEqual(len(shown), 1)
        txt = '\n'.join(lines)
        self.assertIn('73/94', txt)
        self.assertIn('LOO drop 43->+0.0175', txt)
        self.assertIn('base=0.75833 [single-run]', txt)

    def test_5seed_11row_no_truncation_and_multi_scope_omitted_notice(self):
        rows = _cvbench_rows(n_seeds=5, linked=True)
        lines, structured = wu._comparable_receipt_summary([], delivery={'rows': rows, 'ledger': rows})
        self.assertEqual(len(structured), 1)
        self.assertEqual(len(structured[0]['rows']), 11)
        self.assertEqual(len(structured[0]['explicit_comparisons']), 5)
        self.assertEqual(structured[0]['paired_comparisons'][0]['n_pairs'], 5)

        # 7 distinct eval scopes: compute ALL 7 into structured view, bound prompt render with omitted count.
        multi = []
        for i in range(7):
            multi.append(dict(
                exp_id='run_%d' % i, run_id='run_%d' % i, status='completed',
                dataset='bench_%d' % i, split='dev', metric_name='acc', metric=0.5 + 0.01 * i,
            ))
        cv = ev.comparison_view(multi)
        self.assertEqual(cv['total_groups'], 7)
        rlines, shown, omitted = ev.render_comparison_view(cv, max_groups=4)
        self.assertEqual(len(shown), 4)
        self.assertEqual(omitted, 3)
        self.assertIn('+3 omitted comparison group(s)', rlines[-1])

    def test_row_order_invariance_across_permutations(self):
        rows = _cvbench_rows(n_seeds=3, linked=True)
        rng = random.Random(20261219)
        ref_cv = ev.comparison_view(rows)
        ref_txt = '\n'.join(ev.render_comparison_view(ref_cv)[0])
        for _ in range(10):
            perm = list(rows)
            rng.shuffle(perm)
            cur_cv = ev.comparison_view(perm)
            cur_txt = '\n'.join(ev.render_comparison_view(cur_cv)[0])
            self.assertEqual(ev.canonical(cur_cv), ev.canonical(ref_cv))
            self.assertEqual(cur_txt, ref_txt)

    def test_unlinked_7row_no_false_paired_verdict(self):
        rows = _cvbench_rows(n_seeds=3, linked=False)
        cv = ev.comparison_view(rows)
        g = cv['groups'][0]
        self.assertEqual(g['paired_comparisons'], [])
        self.assertEqual(g['explicit_comparisons'], [])
        self.assertEqual(len(g['arms']), 3)
        arms_by_name = {a['variant']: a for a in g['arms']}
        self.assertAlmostEqual(arms_by_name['ctx_va_blur']['summary']['mean'], 0.757778, places=5)
        self.assertAlmostEqual(arms_by_name['vision_opd']['summary']['mean'], 0.705556, places=5)
        txt = '\n'.join(ev.render_comparison_view(cv)[0])
        self.assertNotIn(' minus ', txt)
        self.assertIn('unlinked', txt)

    def test_missing_budget_and_cross_group_never_auto_paired(self):
        # Different comparison_group + one missing training_budget + same seed=42 + role=baseline.
        r1 = dict(exp_id='ctrl', run_id='ctrl', status='completed', eval_contract='dev-v1',
                  split='dev', metric_name='acc', metric=0.70, role='baseline',
                  seed=42, comparison_group='g1', training_budget='1ep')
        r2 = dict(exp_id='cand', run_id='cand', status='completed', eval_contract='dev-v1',
                  split='dev', metric_name='acc', metric=0.75, family_id='cand',
                  seed=42, comparison_group='g2')
        cv = ev.comparison_view([r1, r2])
        self.assertEqual(cv['total_groups'], 2)
        for g in cv['groups']:
            self.assertEqual(g['paired_comparisons'], [])
            self.assertEqual(g['explicit_comparisons'], [])
        txt = '\n'.join(ev.render_comparison_view(cv)[0])
        self.assertNotIn(' minus ', txt)
        unbudgeted = [g for g in cv['groups'] if 'training_budget' in g['unknown_conditions']]
        self.assertEqual(len(unbudgeted), 1)

        # Budgeted trained multi-seed + unbudgeted untrained single-run base -> separate groups,
        # read-only external single-run reference pointer attached without merging arms.
        budgeted = [dict(r, training_budget='1ep') if r['exp_id'] != 'base' else dict(r)
                    for r in _cvbench_rows(n_seeds=3, linked=True)]
        cv_b = ev.comparison_view(budgeted)
        self.assertEqual(cv_b['total_groups'], 2)
        trained_g = next(g for g in cv_b['groups'] if 'training_budget' not in g['unknown_conditions'])
        ext_refs = [c for c in trained_g['candidate_references'] if c.get('external_single_run_reference')]
        self.assertTrue(any(c['reference'] == 'base' and c['candidate'] == 'ctx_va_blur' for c in ext_refs))
        self.assertNotIn('base', [a['variant'] for a in trained_g['arms']])

    def test_same_family_different_configs_never_averaged(self):
        rows = [
            dict(exp_id='m_42', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.70, family_id='method_a', seed=42,
                 effective_config={'lr': 1e-4, 'adapter': 'runs/m/seed42/ckpt'}),
            dict(exp_id='m_43', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.72, family_id='method_a', seed=43,
                 effective_config={'lr': 1e-4, 'adapter': 'runs/m/seed43/ckpt'}),
            dict(exp_id='m_44_hi', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.80, family_id='method_a', seed=44,
                 effective_config={'lr': 5e-4, 'adapter': 'runs/m/seed44/ckpt'}),
        ]
        cv = ev.comparison_view(rows)
        g = cv['groups'][0]
        self.assertEqual(len(g['arms']), 2)
        ns = sorted(a['n_obs'] for a in g['arms'])
        self.assertEqual(ns, [1, 2])
        two_arm = next(a for a in g['arms'] if a['n_obs'] == 2)
        self.assertAlmostEqual(two_arm['summary']['mean'], 0.71, places=5)
        self.assertIn('lr=', two_arm['variant'])

    def test_training_seed_vs_eval_seed_stratified_never_conflated(self):
        rows = []
        for tr_s in (10, 20):
            for ev_s, val in ((1, 0.70), (2, 0.72), (3, 0.74)):
                rows.append(dict(
                    exp_id='r_t%d_e%d' % (tr_s, ev_s), status='completed',
                    eval_contract='dev-v1', split='dev', metric_name='acc',
                    metric=val + (0.05 if tr_s == 20 else 0.0),
                    family_id='m', seed=tr_s, eval_seed=ev_s,
                ))
        cv = ev.comparison_view(rows)
        self.assertEqual(cv['total_groups'], 2)
        for g in cv['groups']:
            self.assertEqual(g['repeated_axis'], 'eval_seed')
            self.assertEqual(g['stratify_axis'], 'seed')
            self.assertIn(g['stratify_value'], (10, 20))
            self.assertEqual(g['arms'][0]['summary']['n'], 3)

    def test_duplicate_canonical_seed_unaveraged_and_flagged(self):
        rows = [
            dict(exp_id='m_42a', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.70, family_id='m', seed=42),
            dict(exp_id='m_42b', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.90, family_id='m', seed='042'),
            dict(exp_id='m_43', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.75, family_id='m', seed=43),
        ]
        cv = ev.comparison_view(rows)
        arm = cv['groups'][0]['arms'][0]
        self.assertEqual(arm.get('issue'), 'duplicate_seed')
        self.assertEqual(arm.get('duplicate_seeds'), [42])
        self.assertIsNone(arm.get('summary'))
        txt = '\n'.join(ev.render_comparison_view(cv)[0])
        self.assertIn('DUPLICATE seed=[42]', txt)

    def test_retraction_revision_nan_and_broken_ref_honest(self):
        rows = [
            dict(exp_id='ctrl42', observation_uid='u-ctrl', revision=1, status='completed',
                 eval_contract='dev-v1', split='dev', metric_name='acc', metric=0.70, family_id='ctrl', seed=42),
            dict(exp_id='ctrl42', observation_uid='u-ctrl', revision=2, status='retracted',
                 eval_contract='dev-v1', split='dev', metric_name='acc', metric=0.70, family_id='ctrl', seed=42),
            dict(exp_id='other_base', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=0.68, role='baseline', seed=42),
            dict(exp_id='cand42', observation_uid='u-cand', revision=1, status='completed',
                 eval_contract='dev-v1', split='dev', metric_name='acc', metric=0.99,
                 family_id='cand', seed=42, baseline_exp_id='ctrl42'),
            dict(exp_id='cand42', observation_uid='u-cand', revision=2, status='completed',
                 eval_contract='dev-v1', split='dev', metric_name='acc', metric=0.74,
                 family_id='cand', seed=42, baseline_exp_id='ctrl42'),
            dict(exp_id='nan_run', status='completed', eval_contract='dev-v1', split='dev',
                 metric_name='acc', metric=float('nan'), family_id='cand', seed=43),
        ]
        cv = ev.comparison_view(rows)
        g = cv['groups'][0]
        self.assertEqual(g['paired_comparisons'], [])
        self.assertEqual(len(g['reference_issues']), 1)
        self.assertEqual(g['reference_issues'][0]['ref'], 'ctrl42')
        obs_vals = [o['value'] for a in g['arms'] for o in a['observations']]
        self.assertIn(0.74, obs_vals)
        self.assertNotIn(0.99, obs_vals)
        self.assertNotIn(0.70, obs_vals)

    def test_sign_reversal_secondary_guards_random_control_and_qualitative(self):
        rows = [
            dict(exp_id='ctrl_1', status='completed', dataset='BLINK', split='val',
                 metric_name='sighted_acc', direction='maximize', family_id='ctrl', seed=1,
                 metrics={'sighted_acc': 0.55, 'blind_acc': 0.30, 'visual_gain': 0.25}),
            dict(exp_id='cand_1', status='completed', dataset='BLINK', split='val',
                 metric_name='sighted_acc', direction='maximize', family_id='cand', seed=1,
                 baseline_exp_id='ctrl_1',
                 metrics={'sighted_acc': 0.60, 'blind_acc': 0.40, 'visual_gain': 0.20}),
            dict(exp_id='ctrl_2', status='completed', dataset='BLINK', split='val',
                 metric_name='sighted_acc', direction='maximize', family_id='ctrl', seed=2,
                 metrics={'sighted_acc': 0.56, 'blind_acc': 0.31, 'visual_gain': 0.25}),
            dict(exp_id='cand_2', status='completed', dataset='BLINK', split='val',
                 metric_name='sighted_acc', direction='maximize', family_id='cand', seed=2,
                 baseline_exp_id='ctrl_2',
                 metrics={'sighted_acc': 0.52, 'blind_acc': 0.38, 'visual_gain': 0.14}),
            dict(exp_id='rand_ctrl', status='completed', dataset='BLINK', split='val',
                 metric_name='sighted_acc', direction='maximize', role='control',
                 metrics={'sighted_acc': 0.59, 'blind_acc': 0.30, 'visual_gain': 0.29}),
            dict(exp_id='proof_counterexample', status='completed', qualitative=True,
                 purpose='theory', observation='Counterexample shows uniform weight bound fails for rank-1 layers'),
        ]
        cv = ev.comparison_view(rows)
        g = cv['groups'][0]
        pc = g['paired_comparisons'][0]
        self.assertTrue(pc.get('has_sign_reversal'))
        self.assertAlmostEqual(pc['secondary_mean_deltas']['visual_gain'], -0.08, places=5)
        self.assertEqual(len(cv['qualitative_observations']), 1)
        txt = '\n'.join(ev.render_comparison_view(cv)[0])
        self.assertIn('SIGN REVERSAL', txt)
        self.assertIn('visual_gain', txt)
        self.assertIn('rand_ctrl=0.59', txt)

    def test_prepare_unified_view_no_duplication_no_recent_and_cli_brief(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.getcwd()
            os.chdir(tmp)
            try:
                Path('logs').mkdir()
                Path('.lemvo-mode').write_text('unattended\n', encoding='utf-8')
                Path('research-state.yaml').write_text(
                    'project:\n  objective: Improve CVBench Spatial accuracy over standard Vision-OPD\n'
                    'research_plan:\n  stage: exploration\n', encoding='utf-8',
                )
                rows = _cvbench_rows(n_seeds=3, linked=True)
                Path('logs/experiments.jsonl').write_text(
                    '\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8',
                )
                snap_before = st.analyze(Path('.'))
                ev_id_raw = snap_before['evidence_brief']['evidence_id']
                dec_id_raw = snap_before['evidence_brief']['decision_evidence_id']

                ev_key = 'a' * 64
                Path('.lemvo-receipts').mkdir()
                Path('.lemvo-receipts/r01.json').write_text(json.dumps({
                    'event_key': ev_key, 'run_id': 'ctx_va_blur_44', 'status': 'succeeded',
                    'trigger': 'job-terminal', 'consumed': False, 'result': rows,
                }), encoding='utf-8')
                td1 = Path('turns/t1')
                td1.mkdir(parents=True)
                (td1 / 'input.md').write_text('Review CVBench 3-seed results.\n', encoding='utf-8')

                env = {
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1',
                    'LEMVO_COLLEAGUE': 'off',
                    'LEMVO_MESSAGE_KIND': 'runtime',
                    'LEMVO_MANAGED_ROOT': str(Path(tmp).resolve()),
                    'LEMVO_TURN_DIR': str(td1),
                    'LEMVO_TURN_ID': 't1',
                }
                with mock.patch.dict(os.environ, env):
                    with mock.patch.object(wu, '_load_peer_catalog_module', return_value=None):
                        plan1 = wu.prepare(td1, td1 / 'input.md', td1 / 'prompt.md', engine='codex')
                        wu_doc = json.loads((td1 / 'work-unit.json').read_text(encoding='utf-8'))
                        prompt = (td1 / 'prompt.md').read_text(encoding='utf-8')

                        # Exact evidence_id & decision_evidence_id invariance!
                        self.assertEqual(plan1['research_view']['evidence_id'], ev_id_raw)
                        snap_after = st.analyze(Path('.'))
                        self.assertEqual(snap_after['evidence_brief']['evidence_id'], ev_id_raw)
                        self.assertEqual(snap_after['evidence_brief']['decision_evidence_id'], dec_id_raw)

                        # Unified comparison_view stored on disk and rendered ONCE without bare recent floats.
                        self.assertEqual(wu_doc['comparison_view']['total_valid_observations'], 7)
                        self.assertIn('LOO drop 43->+0.0175', prompt)
                        self.assertIn('73/94', prompt)
                        self.assertNotIn('"recent":[', prompt)
                        self.assertEqual(prompt.count('[dev-v1 | dev | acc (maximize)'), 1)
                        self.assertIn('"in_comparison_view":true', prompt)

                        # Real job-events.py receipt lifecycle: reconcile -> prepare -> fail/retry -> accepted confirm!
                        je = load_mod('job-events')
                        marker_path = Path('marker_cv44.json')
                        marker_path.write_text(json.dumps({
                            'run_id': 'ctx_va_blur_44', 'exp_id': 'ctx_va_blur_44',
                            'status': 'succeeded', 'result': rows,
                        }), encoding='utf-8')
                        Path('.lemvo-receipts/r01.json').unlink()
                        je.atomic('.lemvo-jobs.json', [{
                            'job_id': 'j_cv44', 'run_id': 'ctx_va_blur_44', 'name': 'ctx_va_blur_44',
                            'status': 'running', 'accept_cached_markers': True, 'done_file': str(marker_path),
                        }])
                        je.reconcile('.lemvo-jobs.json', '.lemvo-jobstates.json', '.lemvo-receipts')
                        rcpt_files = list(Path('.lemvo-receipts').glob('*.json'))
                        self.assertEqual(len(rcpt_files), 1)
                        rcpt_obj = json.loads(rcpt_files[0].read_text(encoding='utf-8'))
                        real_ev_key = rcpt_obj['event_key']
                        self.assertFalse(rcpt_obj['consumed'])

                        # Turn A: deliver real receipt, then crash (rc=1, missing work-result.json) -> NOT consumed!
                        td_a = Path('turns/t_a')
                        td_a.mkdir(parents=True)
                        (td_a / 'input.md').write_text('Handle real receipt.\n', encoding='utf-8')
                        os.environ['LEMVO_TURN_DIR'] = str(td_a)
                        os.environ['LEMVO_TURN_ID'] = 't_a'
                        wu.prepare(td_a, td_a / 'input.md', td_a / 'prompt.md', engine='codex')
                        wu_a = json.loads((td_a / 'work-unit.json').read_text(encoding='utf-8'))
                        self.assertIn(real_ev_key, [r.get('event_key') for r in wu_a.get('delivered_receipts') or ()])
                        wu.settle(td_a, 1)
                        self.assertEqual(je.confirm_observed(td_a, '.lemvo-receipts'), 0)
                        self.assertFalse(json.loads(rcpt_files[0].read_text(encoding='utf-8'))['consumed'])

                        # Retry Turn B: receives exact same event_key, completes with handled_events -> consumed!
                        td_b = Path('turns/t_b')
                        td_b.mkdir(parents=True)
                        (td_b / 'input.md').write_text('Retry real receipt.\n', encoding='utf-8')
                        os.environ['LEMVO_TURN_DIR'] = str(td_b)
                        os.environ['LEMVO_TURN_ID'] = 't_b'
                        wu.prepare(td_b, td_b / 'input.md', td_b / 'prompt.md', engine='codex')
                        wu_b = json.loads((td_b / 'work-unit.json').read_text(encoding='utf-8'))
                        self.assertIn(real_ev_key, [r.get('event_key') for r in wu_b.get('delivered_receipts') or ()])
                        (td_b / 'work-result.json').write_text(json.dumps({
                            'status': 'completed', 'summary': 'Harvested 3-seed CVBench contrast.',
                            'handled_events': [real_ev_key], 'artifact_refs': [],
                        }), encoding='utf-8')
                        wu.settle(td_b, 0)
                        self.assertEqual(je.confirm_observed(td_b, '.lemvo-receipts'), 1)
                        self.assertTrue(json.loads(rcpt_files[0].read_text(encoding='utf-8'))['consumed'])

                        # Turn C: next turn does NOT replay consumed event_key!
                        td_c = Path('turns/t_c')
                        td_c.mkdir(parents=True)
                        (td_c / 'input.md').write_text('Next turn.\n', encoding='utf-8')
                        os.environ['LEMVO_TURN_DIR'] = str(td_c)
                        os.environ['LEMVO_TURN_ID'] = 't_c'
                        wu.prepare(td_c, td_c / 'input.md', td_c / 'prompt.md', engine='codex')
                        wu_c = json.loads((td_c / 'work-unit.json').read_text(encoding='utf-8'))
                        self.assertEqual(wu_c.get('delivered_receipts') or [], [])

                # research-brief.py --comparison-view CLI works read-only.
                p = subprocess.run(
                    [sys.executable, str(TEMPLATES / 'research-brief.py'), '--root', tmp, '--comparison-view'],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
                )
                cli_out = json.loads(p.stdout)
                self.assertEqual(cli_out['comparison_view']['total_valid_observations'], 7)
                self.assertEqual(cli_out['comparison_view']['groups'][0]['paired_comparisons'][0]['n_pairs'], 3)
            finally:
                os.chdir(old)


if __name__ == '__main__':
    unittest.main()
