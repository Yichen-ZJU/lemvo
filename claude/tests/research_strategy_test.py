"""CPU-only tests for Lemvo v2.1 strategy engine, plateau advisory/gate, and anti-incrementalism."""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
TPL_DIR = HERE.parent / 'skills/research-orchestrator/templates'
if not TPL_DIR.is_dir():
    TPL_DIR = HERE
STRATEGY_PATH = TPL_DIR / 'research-strategy.py'
WORK_UNIT_PATH = TPL_DIR / 'work-unit.py'
JOB_EVENTS_PATH = TPL_DIR / 'job-events.py'
PAPER_SEARCH_PATH = TPL_DIR / 'paper-search.py'
SUPPORT_PATH = TPL_DIR / 'runtime-support.py'
INSIGHTPRO_CLIENT_PATH = TPL_DIR / 'insightpro-client.py'
IDEA_GATE_PATH = TPL_DIR / 'idea-gate.py'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


strategy = _load(STRATEGY_PATH, 'research_strategy_test_mod')
work = _load(WORK_UNIT_PATH, 'work_unit_strategy_test_mod')


class StrategyEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = Path.cwd()
        self.root = Path(self.tmp.name)
        os.chdir(self.root)
        self.saved_env = {
            k: os.environ.get(k)
            for k in (
                'LEMVO_MESSAGE_KIND', 'LEMVO_CURRENT_MESSAGE_PATH',
                'LEMVO_MACRO_REVIEW_THRESHOLD', 'LEMVO_MACRO_REVIEW_MODE',
                'LEMVO_MACRO_REVIEW_AUTO_ESCALATE', 'LEMVO_RESOURCE_WAKE',
            )
        }
        for k in self.saved_env:
            os.environ.pop(k, None)

    def tearDown(self):
        os.chdir(self.old_cwd)
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_legacy_lemvo138_style_log_inference_saturation_and_dup(self):
        (self.root / 'logs').mkdir()
        rows = [
            {'exp_id': 'pairmargin_matched_arms', 'cycle': 1, 'outcome': 'DISCARD crashed traceback', 'metric': None},
            {'exp_id': 'steer_vec_v4', 'cycle': 4, 'outcome': 'DISCARD', 'metric': 0.325},
            {'exp_id': 'selective_v2_bleedrank_armselv2', 'cycle': 6, 'outcome': 'NULL', 'metric': 0.6111},
            {'exp_id': 'selective_v7b_budget2x_armselv7b', 'cycle': 12, 'outcome': 'PROMISING', 'metric': 0.6278},
            {'exp_id': 'selective_v7c_seedvar_armselv7c', 'cycle': 13, 'outcome': 'BUDGET LEVER CONFIRMED', 'metric': 0.6361, 'detail': 'paired vs armC +4.17pp CI [+0.28,+8.01] EXCLUDES 0'},
            {'exp_id': 'selective_v7d_budget3x_armselv7d', 'cycle': 14, 'outcome': 'SATURATING', 'metric': 0.6333},
            {'exp_id': 'selective_v9b_antibleed_all_armselv9b', 'cycle': 16, 'outcome': 'STRONG NEGATIVE', 'metric': 0.1472},
            {'exp_id': 'selective_v9d_antibleed_lex_l03_armselv9d', 'cycle': 17, 'outcome': 'NULL', 'metric': 0.5833},
            {'exp_id': 'selective_v9c_antibleed_lex_l01_armselv9c', 'cycle': 17, 'outcome': 'NULL on primary', 'metric': 0.6194},
            {'exp_id': 'selective_v10e_soup3_l00_armselv10e', 'cycle': 20, 'outcome': 'REJECTED', 'metric': 0.5778},
            {'exp_id': 'selective_v11b_budget2x_s17_armselv11b', 'cycle': 21, 'outcome': 'RECORD but same-config replicate of v7c_seedvar', 'metric': 0.6389, 'family_status': 'closed', 'detail': 'duplicate-of-v7c; Loss-level mechanism families CLOSED'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['tier_counts']['T3'], 1)
        self.assertEqual(snap['tier_counts']['T2'], 1)
        self.assertEqual(snap['families']['selective']['status'], 'CLOSED')
        self.assertEqual(snap['families']['steer_vec']['status'], 'INCUBATING')
        self.assertEqual(snap['incremental_streak'], 6)
        self.assertTrue(snap['macro_review_armed'])
        self.assertTrue(any(d['exp_id'] == 'selective_v11b_budget2x_s17_armselv11b' for d in snap['duplicate_warnings']))

    def test_structured_check_dup_blocks_identical_config_and_allow_override(self):
        r1 = subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'log-experiment', '--root', str(self.root),
             '--exp-id', 'run_a', '--family', 'focal', '--tier', 'T1',
             '--config-json', '{"lr": 1e-4, "gamma": 2.0}', '--metric', '0.70', '--outcome', 'KEEP'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        dup = subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'check-dup', '--root', str(self.root),
             '--family', 'focal', '--config-json', '{"gamma": 2.0, "lr": 1e-4}'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(dup.returncode, 2)
        self.assertEqual(json.loads(dup.stdout)['matched_exp_id'], 'run_a')
        blocked = subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'log-experiment', '--root', str(self.root),
             '--exp-id', 'run_dup', '--family', 'focal', '--tier', 'T1',
             '--config-json', '{"gamma": 2.0, "lr": 1e-4}', '--metric', '0.71'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(blocked.returncode, 2)
        forced = subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'log-experiment', '--root', str(self.root),
             '--exp-id', 'run_dup_ok', '--family', 'focal', '--tier', 'T1',
             '--config-json', '{"gamma": 2.0, "lr": 1e-4}', '--metric', '0.71', '--allow-duplicate'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(forced.returncode, 0)
        snap = strategy.analyze(self.root)
        self.assertEqual(len(snap['duplicate_warnings']), 1)

    def test_variant_rejected_preserves_family_incubation_until_explicit_close(self):
        subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'portfolio-set', '--root', str(self.root),
             '--slot', 'explore', '--family', 'new_branch', '--tier', 'T2',
             '--incubation-budget', '3', '--hypothesis', 'Orthogonal objective'],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        (self.root / 'logs').mkdir(exist_ok=True)
        rows = [
            {'exp_id': 'nb_1', 'family_id': 'new_branch', 'intervention_tier': 'T2', 'metric': 0.50, 'outcome': 'complete', 'detail': 'implementation works'},
            {'exp_id': 'nb_2', 'family_id': 'new_branch', 'intervention_tier': 'T2', 'metric': 0.49, 'outcome': 'rejected', 'detail': 'this variant rejected; family remains open'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['families']['new_branch']['status'], 'INCUBATING')
        self.assertEqual(snap['families']['new_branch']['incubation_remaining'], 1)
        self.assertTrue(snap['portfolio']['slots']['explore']['incubation_protected'])

        # Explicit family-level closure closes the family and drops incubation protection
        r_close = subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'log-experiment', '--root', str(self.root),
             '--exp-id', 'nb_3', '--family', 'new_branch', '--tier', 'T2',
             '--metric', '0.48', '--outcome', 'REJECTED', '--family-status', 'closed',
             '--detail', 'Formal family retirement after incubation diagnostic'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(r_close.returncode, 0, r_close.stderr)
        snap_closed = strategy.analyze(self.root)
        self.assertEqual(snap_closed['families']['new_branch']['status'], 'CLOSED')
        self.assertFalse(snap_closed['portfolio']['slots']['explore']['incubation_protected'])

    def test_breakthrough_direction_and_uncalibrated_noise_guard(self):
        # Negative delta + adverse CI + rejected must NEVER be breakthrough even if significant=True
        self.assertFalse(strategy.is_breakthrough(
            {'metric': 0.45, 'paired_ci': [-0.06, -0.04], 'outcome': 'rejected', 'significant': True},
            0.50, 0.01, direction='maximize',
        ))
        self.assertFalse(strategy.is_breakthrough(
            {'metric': 0.45, 'significant': True},
            0.50, 0.01, direction='maximize',
        ))
        # Tiny positive improvement without noise_band or CI/significance is NOT breakthrough
        self.assertFalse(strategy.is_breakthrough(
            {'metric': 0.5000001, 'outcome': 'KEEP'},
            0.50, None, direction='maximize',
        ))
        # Minimize direction: lower metric with negative CI is breakthrough; higher metric is not
        self.assertTrue(strategy.is_breakthrough(
            {'metric': 0.38, 'paired_ci': [-0.14, -0.09], 'outcome': 'KEEP', 'significant': True},
            0.50, 0.02, direction='minimize',
        ))
        self.assertFalse(strategy.is_breakthrough(
            {'metric': 0.55, 'paired_ci': [0.02, 0.08], 'outcome': 'rejected', 'significant': True},
            0.50, 0.02, direction='minimize',
        ))

    def test_noise_band_in_band_gain_does_not_reset_streak_but_breakthrough_does(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 4, 'noise_band': 0.03, 'direction': 'maximize'}),
            encoding='utf-8',
        )
        (self.root / 'logs').mkdir()
        in_band = [
            {'exp_id': 'base_baseline', 'family_id': 'ce', 'intervention_tier': 'T0', 'metric': 0.80, 'outcome': 'baseline'},
            {'exp_id': 'ce_t1_1', 'family_id': 'ce', 'intervention_tier': 'T1', 'metric': 0.805, 'outcome': 'KEEP minor'},
            {'exp_id': 'ce_t1_2', 'family_id': 'ce', 'intervention_tier': 'T1', 'metric': 0.810, 'outcome': 'KEEP minor'},
            {'exp_id': 'ce_t1_3', 'family_id': 'ce', 'intervention_tier': 'T1', 'metric': 0.812, 'outcome': 'KEEP minor'},
            {'exp_id': 'ce_t1_4', 'family_id': 'ce', 'intervention_tier': 'T1', 'metric': 0.815, 'outcome': 'KEEP minor'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in in_band) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['incremental_streak'], 4)
        self.assertEqual(snap['streak_since_last_review'], 4)
        self.assertTrue(snap['macro_review_armed'])

        # Adding a CI-excluding-0 breakthrough resets the streak
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'exp_id': 'ce_t1_sig', 'family_id': 'ce', 'intervention_tier': 'T1', 'metric': 0.819, 'ci_low': 0.01, 'ci_high': 0.04, 'outcome': 'KEEP'}) + '\n')
        snap2 = strategy.analyze(self.root)
        self.assertEqual(snap2['incremental_streak'], 0)
        self.assertFalse(snap2['macro_review_armed'])

    def test_default_advisory_preserves_planned_confirmations_and_full_cooldown(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 3, 'noise_band': 0.05}), encoding='utf-8'
        )
        Path('research-state.yaml').write_text(
            'project:\n  objective: Estimate fixed protocol variability\n'
            'prep:\n  next_min_probe: Complete the planned seed study\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / 'logs').mkdir()
        rows = [
            {'exp_id': 'seed0', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'},
            {'exp_id': 'seed1', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'},
            {'exp_id': 'seed2', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'},
            {'exp_id': 'seed3', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        td1 = Path('turns/t_adv_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'claude')
        self.assertFalse(plan1['macro_review_triggered'])
        self.assertTrue(plan1['macro_review_advisory'])
        unit1 = work.load(td1 / 'work-unit.json')
        self.assertEqual(unit1['kind'], 'research')
        self.assertEqual(unit1['objective'], 'Complete the planned seed study')
        self.assertIn('research-orchestrator/references/macro-strategy.md', unit1['relevant_skill_paths'])
        prompt1 = (td1 / 'out.md').read_text(encoding='utf-8')
        self.assertIn('PLATEAU ADVISORY', prompt1)
        self.assertIn('RESEARCH STRATEGY LEDGER', prompt1)

        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'completed', 'Finished planned seed 3')
        work.settle(td1, 0)

        # Adding 1 flat run must NOT immediately re-arm (cooldown = full threshold 3 new flat runs)
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'exp_id': 'seed4', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'}) + '\n')
        td2 = Path('turns/t_adv_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'claude')
        self.assertFalse(plan2['macro_review_triggered'])
        self.assertFalse(plan2['macro_review_advisory'])

        # Adding 2 more flat runs (total 3 since last review) re-arms cleanly
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'exp_id': 'seed5', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'}) + '\n')
            fh.write(json.dumps({'exp_id': 'seed6', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'completed'}) + '\n')
        td3 = Path('turns/t_adv_3')
        td3.mkdir(parents=True)
        plan3 = work.prepare(td3, 'inp.md', td3 / 'out.md', 'claude')
        self.assertTrue(plan3['macro_review_advisory'])

    def test_opt_in_macro_review_gate_in_work_unit_guards_and_cooldown(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 3, 'macro_review_mode': 'gate', 'noise_band': 0.05}), encoding='utf-8'
        )
        (self.root / '.lemvo-context.json').write_text(
            json.dumps({'schema': 'lemvo-context-runtime', 'schema_version': 1, 'sid': 'sid-1', 'engine': 'claude', 'successful_turns': 1, 'files': []}),
            encoding='utf-8',
        )
        Path('.autoloop-session-id').write_text('sid-1', encoding='utf-8')
        Path('research-state.yaml').write_text('project:\n  objective: Improve generalization\nprep:\n  next_min_probe: tweak weight 0.12\n', encoding='utf-8')
        (self.root / 'logs').mkdir()
        rows = [
            {'exp_id': 'exp_0_baseline', 'family_id': 'sft', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'},
            {'exp_id': 'sft_1', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.51, 'outcome': 'KEEP'},
            {'exp_id': 'sft_2', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.515, 'outcome': 'KEEP'},
            {'exp_id': 'sft_3', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.512, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        # 1. Suppressed when LEMVO_MESSAGE_KIND=user
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        Path('u.md').write_text('Run specific user test', encoding='utf-8')
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'u.md'
        td_u = Path('turns/t_user')
        td_u.mkdir(parents=True)
        plan_u = work.prepare(td_u, 'u.md', td_u / 'out.md', 'claude')
        self.assertFalse(plan_u['macro_review_triggered'])
        os.environ.pop('LEMVO_MESSAGE_KIND', None)
        os.environ.pop('LEMVO_CURRENT_MESSAGE_PATH', None)

        # 2. Suppressed when waiting on active job
        Path('.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'j1', 'status': 'running', 'pid': 999}]), encoding='utf-8')
        td_j = Path('turns/t_job')
        td_j.mkdir(parents=True)
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        plan_j = work.prepare(td_j, 'inp.md', td_j / 'out.md', 'claude')
        self.assertFalse(plan_j['macro_review_triggered'])
        Path('.lemvo-jobs.json').unlink()

        # 3. Armed & triggers fresh macro_review turn
        td_m = Path('turns/t_macro')
        td_m.mkdir(parents=True)
        plan_m = work.prepare(td_m, 'inp.md', td_m / 'out.md', 'claude')
        self.assertTrue(plan_m['macro_review_triggered'])
        self.assertEqual(plan_m['session_action'], 'fresh')
        self.assertEqual(plan_m['reason'], 'macro-review-plateau')
        unit_m = work.load(td_m / 'work-unit.json')
        self.assertEqual(unit_m['kind'], 'macro_review')
        self.assertEqual(unit_m['objective_source'], 'runtime-macro-review-gate')
        self.assertEqual(unit_m['strategy']['deferred_tactical_next_task'], 'tweak weight 0.12')
        self.assertIn('research-orchestrator/references/macro-strategy.md', unit_m['relevant_skill_paths'])
        prompt_m = (td_m / 'out.md').read_text(encoding='utf-8')
        self.assertIn('RESEARCH STRATEGY LEDGER', prompt_m)
        self.assertIn('OUTER_MACRO_REVIEW', prompt_m)
        self.assertTrue((td_m / 'strategy-snapshot.json').is_file())

        # 4. Settling with rc=0 marks macro review handled & respects full cooldown (+1 run stays unarmed)
        (td_m / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td_m, 'completed', 'Completed taxonomy and proposed T3 jump', next_objective='Run T3 pilot', next_kind='experiment', tier='T3', family='latent')
        work.settle(td_m, 0)
        self.assertEqual(work.load(td_m / 'work-result.json')['intervention_tier'], 'T3')

        td_next = Path('turns/t_after')
        td_next.mkdir(parents=True)
        plan_after = work.prepare(td_next, 'inp.md', td_next / 'out.md', 'claude')
        self.assertFalse(plan_after['macro_review_triggered'])

        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'exp_id': 'sft_4', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.511, 'outcome': 'NULL'}) + '\n')
        td_plus1 = Path('turns/t_plus1')
        td_plus1.mkdir(parents=True)
        plan_plus1 = work.prepare(td_plus1, 'inp.md', td_plus1 / 'out.md', 'claude')
        self.assertFalse(plan_plus1['macro_review_triggered'])

    def test_portfolio_incubation_and_failure_taxonomy_surfacing(self):
        subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'portfolio-set', '--root', str(self.root),
             '--slot', 'explore', '--family', 'latent_ctrl', '--tier', 'T3',
             '--incubation-budget', '3', '--hypothesis', 'Activation space routing'],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'record-failure-taxonomy', '--root', str(self.root),
             '--turn-id', 't_tax_1', '--summary', 'Bleed errors dominate 60%',
             '--modes-json', json.dumps([{'mode': 'edit_vocab_bleed', 'count': 18}])],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        snap = strategy.analyze(self.root)
        self.assertTrue(snap['portfolio']['slots']['explore']['incubation_protected'])
        self.assertEqual(snap['latest_failure_taxonomy']['turn_id'], 't_tax_1')
        text = strategy.render_ledger_text(snap)
        self.assertIn('INCUBATION_PROTECTED', text)
        self.assertIn('Bleed errors dominate 60%', text)

    def test_zero_regression_without_history_files(self):
        td = Path('turns/t_empty')
        td.mkdir(parents=True)
        Path('input.md').write_text('Bootstrap check', encoding='utf-8')
        Path('research-state.yaml').write_text('prep:\n  next_min_probe: Run initial task\n', encoding='utf-8')
        plan = work.prepare(td, 'input.md', td / 'prompt.md', 'codex')
        self.assertFalse(plan['macro_review_triggered'])
        unit = work.load(td / 'work-unit.json')
        self.assertNotIn('strategy', unit)
        self.assertNotIn('RESEARCH STRATEGY LEDGER', (td / 'prompt.md').read_text(encoding='utf-8'))

    def test_python36_compatibility_static_guard(self):
        forbidden = [
            r'from __future__ import annotations',
            r'\bcapture_output\b',
            r'\btext\s*=',
            r'\bfromisoformat\b',
        ]
        for path in (STRATEGY_PATH, WORK_UNIT_PATH, JOB_EVENTS_PATH, PAPER_SEARCH_PATH, INSIGHTPRO_CLIENT_PATH, IDEA_GATE_PATH):
            src = path.read_text(encoding='utf-8')
            for pat in forbidden:
                self.assertIsNone(re.search(pat, src), '%s matched forbidden py3.6 pattern %s' % (path.name, pat))
        support_src = SUPPORT_PATH.read_text(encoding='utf-8')
        for pat in (
            r'from __future__ import annotations',
            r'\bcapture_output\b',
            r'subprocess\.run\([^)]*\btext\s*=',
            r'\bfromisoformat\b',
        ):
            self.assertIsNone(re.search(pat, support_src), 'runtime-support.py matched forbidden py3.6 pattern %s' % pat)

    def test_v22_cross_metric_conditional_close_t2_escalation_and_tsv_consolidation(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        # 1) Secondary minimize metric must not flip primary accuracy direction
        cross_rows = [
            {'exp_id': 'b', 'metric': 0.80, 'intervention_tier': 'T0', 'family_id': 'cand', 'metric_name': 'accuracy'},
            {'exp_id': 'l', 'metric': 60, 'intervention_tier': 'T1', 'family_id': 'cand', 'metric_name': 'latency_ms', 'direction': 'minimize', 'significant': True},
            {'exp_id': 'c', 'metric': 0.90, 'intervention_tier': 'T1', 'family_id': 'cand', 'metric_name': 'accuracy', 'paired_ci': [0.08, 0.12]},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in cross_rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertAlmostEqual(snap['anchor_best'], 0.90)
        self.assertEqual(snap['families']['cand']['breakthroughs'], 1)
        self.assertEqual(snap['incremental_streak'], 0)

        # 2) Generic child metric inherits primary metric_name & secondary NULL does not veto primary positive CI
        pos_rows = [
            {'exp_id': 'base', 'metric': 0.50, 'intervention_tier': 'T0', 'family_id': 'cand', 'metric_name': 'accuracy'},
            {'exp_id': 'new', 'metric': 0.55, 'intervention_tier': 'T1', 'family_id': 'cand', 'paired_ci': [0.01, 0.08], 'outcome': 'primary improved vs matched comparator; secondary endpoint NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in pos_rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertAlmostEqual(snap['anchor_best'], 0.55)
        self.assertEqual(snap['families']['cand']['breakthroughs'], 1)

        # 3) Conditional blocked prose does not close family or count completed run
        cond_rows = [
            {'exp_id': 'worker', 'family_id': 'cand', 'status': 'blocked', 'outcome': 'blocked', 'detail': 'Before declaring the family closed, repair the parser.'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in cond_rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['completed_experiments'], 0)
        self.assertEqual(snap['families']['cand']['status'], 'ACTIVE')

        # 4) T2 series past incubation saturates and increments incremental_streak
        t2_rows = [{'exp_id': 'base', 'metric': 0.50, 'intervention_tier': 'T0', 'family_id': 'cand', 'metric_name': 'accuracy'}]
        t2_rows += [{'exp_id': 'w_%d' % i, 'metric': 0.48, 'intervention_tier': 'T2', 'family_id': 'cand', 'outcome': 'NULL'} for i in range(12)]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in t2_rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['incremental_streak'], 10)
        self.assertTrue(snap['macro_review_armed'])
        self.assertEqual(snap['families']['cand']['status'], 'SATURATED')

        # 5) TSV merged with non-overlapping DISPATCHED jsonl keeps completed TSV trials
        (self.root / 'logs/experiments.jsonl').write_text(json.dumps({'exp_id': 'new', 'outcome': 'DISPATCHED'}) + '\n', encoding='utf-8')
        tsv = 'iteration\ttimestamp\tcommit\tmetric\tdelta\tguard\tstatus\tmove\tdescription\n' + ''.join(
            '%d\t2026-11-22\tabc\t0.5\t0\tok\tKEEP\tfollow\t[T2] [family=hello]\n' % i for i in range(1, 7)
        )
        (self.root / 'results.tsv').write_text(tsv, encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['completed_experiments'], 6)
        self.assertAlmostEqual(snap['anchor_best'], 0.5)
        self.assertEqual(snap['families']['hello']['status'], 'SATURATED')
        self.assertEqual(snap['families']['new']['status'], 'ACTIVE')

    def test_v22_nested_result_lifecycle_retraction_and_unreadable_warning(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        (self.root / 'research-state.yaml').write_text(
            'objective: >-\n  Improve counterfactual accuracy\n'
            'eval_contract:\n  metrics: [change_pair_accuracy, invariant_pair_accuracy]\n',
            encoding='utf-8',
        )
        rows = [
            {'arm': 'sft', 'status': 'running', 'family_id': 'sft', 'intervention_tier': 'T1', 'run_id': 'r-sft'},
            {'arm': 'sft', 'status': 'complete', 'family_id': 'sft', 'run_id': 'r-sft',
             'result': {'change_pair_accuracy': 0.625, 'invariant_pair_accuracy': 0.75}},
            {'arm': 'bad_run', 'status': 'complete', 'family_id': 'cand', 'intervention_tier': 'T2',
             'retracted': True, 'result': {'change_pair_accuracy': 0.30}},
            {'arm': 'odd_run', 'status': 'complete', 'family_id': 'cand', 'intervention_tier': 'T2',
             'result': {'note_only': 'hello'}},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['total_experiments'], 3)
        self.assertEqual(snap['retracted_experiments'], 1)
        self.assertEqual(snap['retracted_ids'], ['bad_run'])
        self.assertEqual(snap['primary_metric'], 'change_pair_accuracy')
        self.assertAlmostEqual(snap['anchor_best'], 0.625)
        self.assertEqual([u['exp_id'] for u in snap['unreadable_result_warnings']], ['odd_run'])

    def test_v221_append_retraction_revokes_anchor_unreadable_neutral_and_dot_arbor(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        # 1) Appended retraction with matching exp_id revokes prior 0.90 anchor
        base = {'exp_id': 'base', 'family_id': 'baseline', 'metric_name': 'accuracy', 'metric': 0.5, 'status': 'complete', 'intervention_tier': 'T0'}
        cand = {'exp_id': 'foo', 'family_id': 'new', 'metric_name': 'accuracy', 'metric': 0.9, 'status': 'complete', 'intervention_tier': 'T1', 'paired_ci': [0.2, 0.5], 'comparator': 'base'}
        ret = {'exp_id': 'foo', 'family_id': 'new', 'status': 'retracted', 'retracted': True}
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in (base, cand, ret)) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['completed_experiments'], 1)
        self.assertEqual(snap['retracted_experiments'], 1)
        self.assertEqual(snap['retracted_ids'], ['foo'])
        self.assertAlmostEqual(snap['anchor_best'], 0.5)
        self.assertEqual(snap['incremental_streak'], 0)
        self.assertFalse(snap['macro_review_armed'])

        # 1b) Explicit erratum entry targeting retracts=['foo'] also revokes
        err = {'exp_id': 'erratum-1', 'retracts': ['foo'], 'retracted': True}
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in (base, cand, err)) + '\n', encoding='utf-8')
        snap_err = strategy.analyze(self.root)
        self.assertEqual(snap_err['completed_experiments'], 1)
        self.assertAlmostEqual(snap_err['anchor_best'], 0.5)
        self.assertEqual(snap_err['retracted_ids'], ['foo'])

        # 2) Unreadable completed rows warn without counting as scientific stagnation
        rows_unr = [base] + [{'exp_id': 'unr_%d' % i, 'family_id': 'f', 'status': 'complete', 'result': {'new_field': 0.6}} for i in range(6)]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows_unr) + '\n', encoding='utf-8')
        snap_unr = strategy.analyze(self.root)
        self.assertEqual(snap_unr['completed_experiments'], 1)
        self.assertEqual(snap_unr['unreadable_experiments'], 6)
        self.assertEqual(len(snap_unr['unreadable_result_warnings']), 6)
        self.assertEqual(snap_unr['incremental_streak'], 0)
        self.assertFalse(snap_unr['macro_review_armed'])
        self.assertEqual(snap_unr['families']['f']['status'], 'ACTIVE')

        # 3) Native .arbor/sessions/<name>/.coordinator/idea_tree.json discovery & export dedup
        (self.root / 'logs/experiments.jsonl').unlink()
        coord = self.root / '.arbor/sessions/demo/.coordinator'
        coord.mkdir(parents=True)
        tree_doc = {'nodes': {'ROOT': {'status': 'root'}, 'n1': {'status': 'done', 'score': 0.7, 'family_id': 'arbor_f'}}}
        (coord / 'idea_tree.json').write_text(json.dumps(tree_doc), encoding='utf-8')
        # Simulate Arbor export copy alongside .coordinator without double-counting
        (coord.parent / 'idea_tree.json').write_text(json.dumps(tree_doc), encoding='utf-8')
        snap_arbor = strategy.analyze(self.root)
        self.assertEqual(snap_arbor['completed_experiments'], 1)
        self.assertAlmostEqual(snap_arbor['anchor_best'], 0.7)


    def test_was_waiting_harvest_gate_and_tier_audit_downgrade(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 3, 'macro_review_mode': 'advisory', 'noise_band': 0.05}),
            encoding='utf-8',
        )
        Path('research-state.yaml').write_text('project:\n  objective: Selective vision\nprep:\n  next_min_probe: tweak vislr\n', encoding='utf-8')
        # Mix genuine baseline, inflated T2 replicates/knobs, and genuine T2/T3 mechanisms
        rows = [
            {'exp_id': 'base', 'family_id': 'sft', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'},
            {'exp_id': 'dt-w4b-mix3x-r64', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.51, 'outcome': 'KEEP'},
            {'exp_id': 'dt-w4b-seed2', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.505, 'outcome': 'NULL'},
            {'exp_id': 'dt-w6a-interp-l025', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.506, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8a-vislr25', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.507, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8b-invce1', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.508, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8c-anchor4', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.509, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8d-sweep1', 'family_id': 'dt', 'intervention_tier': 'T2', 'move': 'follow', 'metric': 0.504, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8e-lorar128', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.503, 'outcome': 'NULL'},
            {'exp_id': 'dt-w8f-relcar2', 'family_id': 'dt', 'intervention_tier': 'T2', 'metric': 0.502, 'outcome': 'NULL'},
            {'exp_id': 'new_mechanism_gate', 'family_id': 'nm', 'intervention_tier': 'T2', 'metric': 0.55, 'status': 'dispatched'},
            {'exp_id': 'steer_vec_v5', 'family_id': 'sv', 'intervention_tier': 'T3', 'metric': 0.55, 'status': 'dispatched'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        audits = {w['exp_id']: w['audited_tier'] for w in snap.get('tier_audit_warnings', [])}
        self.assertEqual(audits.get('dt-w4b-seed2'), 'T0')
        self.assertEqual(audits.get('dt-w6a-interp-l025'), 'T1')
        self.assertEqual(audits.get('dt-w8a-vislr25'), 'T1')
        self.assertNotIn('new_mechanism_gate', audits)
        self.assertNotIn('steer_vec_v5', audits)
        self.assertIn('Tier audit downgrades', strategy.render_ledger_text(snap))

        # was_waiting + pending receipt + opt-in auto-escalated streak => MACRO REVIEW HARVEST GATE
        os.environ['LEMVO_MACRO_REVIEW_AUTO_ESCALATE'] = '1'
        (self.root / '.lemvo-last-work-result.json').write_text(json.dumps({'status': 'waiting', 'summary': 'waiting gpu'}), encoding='utf-8')
        rcpt_dir = self.root / '.lemvo-receipts'
        rcpt_dir.mkdir()
        (rcpt_dir / 'j1.json').write_text(json.dumps({'name': 'dt-w9', 'run_id': 'j1', 'status': 'succeeded', 'consumed': False}), encoding='utf-8')
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        td1 = Path('turns/t_hg')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'claude')
        self.assertFalse(plan1['macro_review_triggered'])
        self.assertTrue(plan1['macro_review_harvest_gate'])
        self.assertTrue(plan1['macro_review_auto_escalated'])
        self.assertIn('MACRO REVIEW HARVEST GATE', (td1 / 'out.md').read_text(encoding='utf-8'))
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'partial', 'Harvested without breakthrough')
        work.settle(td1, 0)
        # Harvest gate alone must NOT consume cooldown
        self.assertFalse((self.root / '.lemvo-strategy-state.json').exists())

        # Consume receipt, keep status=waiting -> next non-receipt turn enters OUTER_MACRO_REVIEW even when was_waiting=True
        (self.root / '.lemvo-last-work-result.json').write_text(json.dumps({'status': 'waiting', 'summary': 'still waiting mode'}), encoding='utf-8')
        (rcpt_dir / 'j1.json').write_text(json.dumps({'name': 'dt-w9', 'run_id': 'j1', 'status': 'succeeded', 'consumed': True}), encoding='utf-8')
        td2 = Path('turns/t_mr')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'claude')
        self.assertTrue(plan2['macro_review_triggered'])
        self.assertIn('OUTER_MACRO_REVIEW', (td2 / 'out.md').read_text(encoding='utf-8'))

    def test_multi_turn_advisory_then_auto_escalates_via_cumulative_streak(self):
        os.environ['LEMVO_MACRO_REVIEW_AUTO_ESCALATE'] = '1'
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 3, 'macro_review_mode': 'advisory', 'noise_band': 0.05}),
            encoding='utf-8',
        )
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve grounding\nprep:\n  next_min_probe: tweak lambda\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'base_0', 'family_id': 'sft', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'},
            {'exp_id': 'sft_t1_1', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.50, 'outcome': 'NULL'},
            {'exp_id': 'sft_t1_2', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.50, 'outcome': 'NULL'},
            {'exp_id': 'sft_t1_3', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.50, 'outcome': 'NULL'},
            {'exp_id': 'sft_t1_4', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.50, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8'
        )
        td1 = Path('turns/t_esc_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'claude')
        self.assertTrue(plan1['macro_review_advisory'])
        self.assertFalse(plan1['macro_review_auto_escalated'])
        self.assertFalse(plan1['macro_review_triggered'])
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'completed', 'First advisory handled')
        work.settle(td1, 0)

        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            for i in range(5, 9):
                fh.write(json.dumps({
                    'exp_id': 'sft_t1_%d' % i, 'family_id': 'sft',
                    'intervention_tier': 'T1', 'metric': 0.50, 'outcome': 'NULL',
                }) + '\n')

        td2 = Path('turns/t_esc_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'claude')
        self.assertTrue(plan2['macro_review_auto_escalated'])
        self.assertTrue(plan2['macro_review_triggered'])
        self.assertEqual(plan2['session_action'], 'fresh')
        self.assertEqual(work.load(td2 / 'work-unit.json')['kind'], 'macro_review')
        self.assertIn('OUTER_MACRO_REVIEW', (td2 / 'out.md').read_text(encoding='utf-8'))

    def test_sandbox_graduation_gate_and_real_benchmark_reset_and_opt_out(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_mode': 'gate'}), encoding='utf-8'
        )
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve real VLM benchmarks\nprep:\n  next_min_probe: continue dev24 tuning\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, str(STRATEGY_PATH), 'portfolio-set', '--root', str(self.root),
             '--slot', 'explore', '--family', 'opd', '--tier', 'T2',
             '--incubation-budget', '3', '--hypothesis', 'OPD synthetic probe'],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        toy_rows = [
            {'exp_id': 'grid8-program-readout-cv', 'family_id': 'grid_fam', 'intervention_tier': 'T2', 'metric': 0.92, 'outcome': 'KEEP'},
            {'exp_id': 'opd-red-circle-v1', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'train_limit': 24, 'updates': 6}, 'intervention_tier': 'T2', 'metric': 0.70, 'outcome': 'KEEP'},
            {'exp_id': 'opd-red-circle-v2', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'train_limit': 24, 'updates': 6}, 'intervention_tier': 'T2', 'metric': 0.71, 'outcome': 'KEEP'},
            {'exp_id': 'opd-cached-spatial-readout-v3', 'family_id': 'opd', 'intervention_tier': 'T2', 'metric': 0.72, 'outcome': 'NULL'},
            {'exp_id': 'opd-dev24-v4', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'config': {'n_eval': 24, 'max_steps': 6}, 'intervention_tier': 'T2', 'metric': 0.73, 'outcome': 'NULL'},
            {'exp_id': 'opd-frozen-v5', 'family_id': 'opd', 'config': {'kind': 'frozen_probe', 'n': 32}, 'intervention_tier': 'T2', 'metric': 0.74, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in toy_rows) + '\n', encoding='utf-8'
        )
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['consecutive_toy_runs'], 6)
        self.assertTrue(snap['sandbox_retention_detected'])
        self.assertTrue(snap['sandbox_graduation_armed'])
        self.assertIn('opd', snap['saturated_explore_families'])
        audits = {w['exp_id']: w['audited_tier'] for w in snap['tier_audit_warnings']}
        self.assertEqual(audits.get('grid8-program-readout-cv'), 'T1')
        self.assertEqual(audits.get('opd-frozen-v5'), 'T1')
        ledger = strategy.render_ledger_text(snap)
        self.assertIn('SATURATED_EXPLORE_SLOT', ledger)
        self.assertIn('Fidelity & scale audit', ledger)

        td1 = Path('turns/t_sbx_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'codex')
        self.assertTrue(plan1['sandbox_graduation_triggered'])
        self.assertTrue(plan1['macro_review_triggered'])
        self.assertEqual(plan1['session_action'], 'fresh')
        self.assertEqual(plan1['reason'], 'sandbox-graduation-gate')
        prompt1 = (td1 / 'out.md').read_text(encoding='utf-8')
        self.assertIn('SANDBOX GRADUATION & REAL-BENCHMARK GATE TRIGGERED', prompt1)
        self.assertIn('PORTFOLIO SLOT WARNING', prompt1)
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'partial', 'Preparing MMStar real GPU run')
        work.settle(td1, 0)

        # Next turn with 0 new runs gets 1-turn breathing room without re-firing hard gate
        snap_wait = strategy.analyze(self.root)
        self.assertTrue(snap_wait['sandbox_retention_detected'])
        self.assertFalse(snap_wait['sandbox_graduation_armed'])
        td2 = Path('turns/t_sbx_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'codex')
        self.assertFalse(plan2['sandbox_graduation_triggered'])
        self.assertIn('SANDBOX FIDELITY NOTE', (td2 / 'out.md').read_text(encoding='utf-8'))

        # Logging >=2 more toy runs immediately re-arms the hard gate
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'exp_id': 'opd-dev24-v6', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'intervention_tier': 'T1', 'metric': 0.74, 'outcome': 'NULL'}) + '\n')
            fh.write(json.dumps({'exp_id': 'opd-dev24-v7', 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'intervention_tier': 'T1', 'metric': 0.74, 'outcome': 'NULL'}) + '\n')
        snap_refire = strategy.analyze(self.root)
        self.assertEqual(snap_refire['consecutive_toy_runs'], 8)
        self.assertTrue(snap_refire['sandbox_graduation_armed'])

        # Completing 1 real-scale benchmark run resets consecutive_toy_runs even if detail prose mentions prior toy work
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'qwen35-opd-mmstar-val', 'family_id': 'real_opd',
                'split': 'mmstar_val', 'eval_contract': 'mmstar_fixed_v1',
                'config': {'n_eval': 500, 'max_steps': 200},
                'intervention_tier': 'T2', 'metric': 0.61, 'outcome': 'KEEP',
                'detail': 'Graduated from synthetic grid8/red-circle toy probes to full MMStar',
            }) + '\n')
        snap_real = strategy.analyze(self.root)
        self.assertEqual(snap_real['consecutive_toy_runs'], 0)
        self.assertFalse(snap_real['sandbox_retention_detected'])
        self.assertFalse(snap_real['sandbox_graduation_armed'])

        # Explicit allow_synthetic_campaign opt-out suppresses sandbox graduation gate
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            for k in range(6):
                fh.write(json.dumps({'exp_id': 'synth_allowed_%d' % k, 'family_id': 'opd', 'split': 'fresh_synthetic_dev24', 'intervention_tier': 'T1', 'metric': 0.75, 'outcome': 'NULL'}) + '\n')
        (self.root / '.lemvo-strategy-policy.json').write_text(json.dumps({'macro_review_mode': 'gate', 'allow_synthetic_campaign': True}), encoding='utf-8')
        snap_opt = strategy.analyze(self.root)
        self.assertEqual(snap_opt['consecutive_toy_runs'], 6)
        self.assertFalse(snap_opt['sandbox_graduation_armed'])

    def test_tier_audit_folds_baseline_controls_frozen_probes_and_post_saturation_churn(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'base_0', 'family_id': 'baseline', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'BASELINE'},
            {'exp_id': 'ctrl_1', 'family_id': 'fam_ctrl', 'intervention_tier': 'T2', 'metric': 0.50, 'outcome': 'BASELINE_CONTROL'},
            {'exp_id': 'fold_mem_2', 'family_id': 'fam_ctrl', 'intervention_tier': 'T2', 'metric': 0.50, 'outcome': 'EXPLORATORY_TRAIN_FOLD_MEMBER'},
            {'exp_id': 'prog-transfer-fold3', 'family_id': 'fam_ctrl', 'intervention_tier': 'T2', 'metric': 0.50, 'outcome': 'KEEP'},
            {'exp_id': 'probe_frozen', 'family_id': 'fam_probe', 'intervention_tier': 'T2', 'config': {'kind': 'frozen_probe'}, 'metric': 0.51, 'outcome': 'KEEP'},
            {'exp_id': 'cached-spatial-readout-v2', 'family_id': 'fam_probe', 'intervention_tier': 'T2', 'metric': 0.51, 'outcome': 'KEEP'},
        ]
        for i in range(1, 10):
            rows.append({
                'exp_id': 'fx_new_mechanism_%d' % i, 'family_id': 'fam_x',
                'intervention_tier': 'T2', 'metric': 0.49, 'outcome': 'NULL',
            })
        rows.append({
            'exp_id': 'fx_new_mechanism_10_bt', 'family_id': 'fam_x',
            'intervention_tier': 'T2', 'metric': 0.75, 'paired_ci': [0.20, 0.30], 'outcome': 'KEEP',
        })
        (self.root / 'logs/experiments.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8'
        )
        snap = strategy.analyze(self.root)
        audits = {w['exp_id']: (w['audited_tier'], w.get('reason')) for w in snap['tier_audit_warnings']}
        self.assertEqual(audits['ctrl_1'][0], 'T0')
        self.assertEqual(audits['fold_mem_2'][0], 'T0')
        self.assertEqual(audits['prog-transfer-fold3'][0], 'T0')
        self.assertEqual(audits['probe_frozen'][0], 'T1')
        self.assertEqual(audits['cached-spatial-readout-v2'][0], 'T1')
        self.assertEqual(audits['fx_new_mechanism_8'], ('T1', 'same_family_post_saturation_churn'))
        self.assertEqual(audits['fx_new_mechanism_9'], ('T1', 'same_family_post_saturation_churn'))
        self.assertNotIn('fx_new_mechanism_7', audits)
        self.assertNotIn('fx_new_mechanism_10_bt', audits)
        self.assertEqual(snap['families']['fam_x']['breakthroughs'], 1)

        # Verify results.tsv mirror row referencing long jsonl exp_id in description is deduplicated
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'validation-v7-token-s20261204-20261204-01',
                'family_id': 'fam_x', 'intervention_tier': 'T0',
                'metric': 0.75, 'recorded_utc': '2026-12-04T08:00:00Z', 'outcome': 'KEEP',
            }) + '\n')
        (self.root / 'results.tsv').write_text(
            'iteration\ttimestamp\tcommit\tmetric\tdelta\tguard\tstatus\tmove\tdescription\n'
            '11\t2026-12-04T08:00:00Z\tabc\t0.75\t0\tok\tKEEP\tbaseline\t[T0] [family=fam_x] validation-v7-token-s20261204-20261204-01 mirror\n',
            encoding='utf-8',
        )
        snap_dedup = strategy.analyze(self.root)
        self.assertEqual(snap_dedup['completed_experiments'], snap['completed_experiments'] + 1)

    def test_hex_safe_model_size_extraction(self):
        self.assertEqual(strategy._extract_model_sizes_b('f5d60fb_smoke_dead08b_a10b_c7b'), [])
        self.assertEqual(strategy._extract_model_sizes_b('build-09b3f1a-eval'), [])
        self.assertEqual(strategy._extract_model_sizes_b('Qwen3.5-0.8B'), [0.8])
        self.assertEqual(strategy._extract_model_sizes_b('Qwen2.5-VL-7B-Instruct'), [7.0])
        self.assertEqual(
            strategy._extract_model_sizes_b('student=qwen35-08b teacher=qwen3.5-4b'),
            [0.8, 4.0],
        )

    def test_job_history_fallback_and_model_scale_graduation_gate(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_mode': 'gate'}), encoding='utf-8'
        )
        Path('CHARTER.md').write_text(
            '# Charter\n'
            'Hardware: 1x RTX A5000 (24 GB VRAM)\n'
            'Models: /data1/models/Qwen/Qwen3.5-0.8B, /data1/models/Qwen/Qwen3.5-2B, '
            '/data1/models/Qwen/Qwen3.5-4B, /data1/models/Qwen/Qwen3.5-9B\n',
            encoding='utf-8',
        )
        Path('research-state.yaml').write_text(
            'project:\n  objective: Reduce MLLM hallucination\n'
            'prep:\n  next_min_probe: Run another 0.8B proxy variant\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        results_dir = self.root / 'experiments'
        results_dir.mkdir(parents=True, exist_ok=True)
        jobs = []
        for i in range(1, 6):
            res_rel = 'experiments/j%d.json' % i
            (self.root / res_rel).write_text(
                json.dumps({'model': '/data1/models/Qwen/Qwen3.5-0.8B', 'split': 'mmhal_val', 'n': 200}),
                encoding='utf-8',
            )
            jobs.append({
                'event': 'terminal', 'status': 'succeeded',
                'run_id': 'run_08b_%d' % i, 'name': 'proxy-qwen08b-%d' % i,
                'result_file': res_rel,
            })
        (self.root / '.lemvo-jobs-history.jsonl').write_text(
            '\n'.join(json.dumps(j) for j in jobs) + '\n', encoding='utf-8'
        )

        snap = strategy.analyze(self.root)
        self.assertEqual(snap['completed_experiments'], 0)
        self.assertEqual(snap['job_history_runs'], 5)
        self.assertEqual(snap['unlogged_job_runs'], 5)
        self.assertEqual(snap['unconfirmed_job_runs'], 5)
        self.assertEqual(snap['missing_job_runs'], 0)
        self.assertEqual(snap['telemetry_source'], 'job_history')
        self.assertEqual(snap['consecutive_small_model_runs'], 5)
        self.assertEqual(snap['charter_feasible_models_b'], [0.8, 2.0, 4.0, 9.0])
        self.assertTrue(snap['small_model_retention_detected'])
        self.assertTrue(snap['model_scale_graduation_armed'])
        ledger = strategy.render_ledger_text(snap)
        self.assertNotIn('UNLOGGED JOB TELEMETRY WARNING', ledger)
        self.assertNotIn('log completed runs to logs/experiments.jsonl', ledger)
        self.assertIn('Model scale audit', ledger)

        td1 = Path('turns/t_ms_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'codex')
        self.assertTrue(plan1['model_scale_graduation_triggered'])
        self.assertTrue(plan1['macro_review_triggered'])
        self.assertEqual(plan1['reason'], 'model-scale-graduation-gate')
        prompt1 = (td1 / 'out.md').read_text(encoding='utf-8')
        self.assertIn('MODEL SCALE GRADUATION GATE TRIGGERED', prompt1)
        self.assertNotIn('UNLOGGED JOB TELEMETRY WARNING', prompt1)
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'partial', 'Preparing Qwen3.5-4B run')
        work.settle(td1, 0)

        # 1-turn cooldown breathing room
        td2 = Path('turns/t_ms_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'codex')
        self.assertFalse(plan2['model_scale_graduation_triggered'])
        self.assertIn('MODEL SCALE NOTE', (td2 / 'out.md').read_text(encoding='utf-8'))

        # Adding 2 more 0.8B runs re-arms
        with (self.root / '.lemvo-jobs-history.jsonl').open('a', encoding='utf-8') as fh:
            for k in (6, 7):
                fh.write(json.dumps({
                    'event': 'terminal', 'status': 'succeeded',
                    'run_id': 'run_08b_%d' % k, 'model': 'Qwen3.5-0.8B',
                }) + '\n')
        snap_refire = strategy.analyze(self.root)
        self.assertEqual(snap_refire['consecutive_small_model_runs'], 7)
        self.assertTrue(snap_refire['model_scale_graduation_armed'])

        # Explicit allow_small_model_campaign opt-out suppresses model scale gate
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_mode': 'gate', 'allow_small_model_campaign': True}), encoding='utf-8'
        )
        snap_opt_small = strategy.analyze(self.root)
        self.assertFalse(snap_opt_small['small_model_retention_detected'])
        self.assertFalse(snap_opt_small['model_scale_graduation_armed'])
        (self.root / '.lemvo-strategy-policy.json').write_text(json.dumps({'macro_review_mode': 'gate'}), encoding='utf-8')

        # OPD 3B + 7B jobs must NOT false-positive on small-model gate and reset prior streak
        with (self.root / '.lemvo-jobs-history.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'event': 'terminal', 'status': 'succeeded',
                'run_id': 'opd_3b_7b_real',
                'model': 'student=Qwen2.5-VL-3B teacher=Qwen2.5-VL-7B',
            }) + '\n')
        snap_opd = strategy.analyze(self.root)
        self.assertEqual(snap_opd['consecutive_small_model_runs'], 0)
        self.assertFalse(snap_opd['small_model_retention_detected'])
        self.assertFalse(snap_opd['model_scale_graduation_armed'])

    def test_micro_scale_key_string_evasion_and_interleaved_t0_retention(self):
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p1', 'config': {'scenes': 1}})[0], 'toy_or_micro')
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p2', 'config': {'scenes': '13 single-reviewer pass'}})[0], 'toy_or_micro')
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p3', 'config': {'pair_count': 5}})[0], 'toy_or_micro')
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p4', 'config': {'reviewed_targets': 33}})[0], 'toy_or_micro')
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p5', 'config': {'n_pairs': 42}})[0], 'toy_or_micro')
        self.assertEqual(strategy.classify_fidelity({'exp_id': 'p6', 'metrics': {'conditions': '16-step OPD pilot'}})[0], 'toy_or_micro')

        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'base_real', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'config': {'n_eval': 500}, 'outcome': 'baseline'},
            {'exp_id': 'pt_1', 'family_id': 'pt', 'intervention_tier': 'T2', 'config': {'scenes': 1}, 'metric': 0.52, 'outcome': 'KEEP'},
            {'exp_id': 'pt_2', 'family_id': 'pt', 'intervention_tier': 'T2', 'config': {'scenes': '13 single-reviewer pass'}, 'metric': 0.54, 'outcome': 'NULL'},
            {'exp_id': 'pt_3', 'family_id': 'pt', 'intervention_tier': 'T2', 'config': {'pair_count': 5}, 'metric': 0.55, 'outcome': 'NULL'},
            {'exp_id': 'pt_4', 'family_id': 'pt', 'intervention_tier': 'T2', 'config': {'reviewed_targets': 33}, 'metric': 0.56, 'outcome': 'NULL'},
            {'exp_id': 't0_retention_eval', 'family_id': 'ret', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'unchanged'},
            {'exp_id': 'pt_5', 'family_id': 'pt2', 'intervention_tier': 'T2', 'config': {'n_pairs': 42}, 'metric': 0.57, 'outcome': 'KEEP'},
            {'exp_id': 'pt_6', 'family_id': 'pt3', 'intervention_tier': 'T2', 'metrics': {'conditions': '16-step micro pilot'}, 'metric': 0.58, 'outcome': 'KEEP'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['consecutive_toy_runs'], 2)
        self.assertEqual(snap['effective_toy_streak'], 6)
        self.assertTrue(snap['sandbox_retention_detected'])
        self.assertTrue(snap['sandbox_graduation_armed'])
        self.assertGreaterEqual(snap['incremental_streak'], 6)

        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'pt_full_t2', 'family_id': 'pt_full', 'intervention_tier': 'T2',
                'config': {'n_eval': 600, 'max_steps': 250}, 'metric': 0.62, 'outcome': 'KEEP',
            }) + '\n')
        snap_clear = strategy.analyze(self.root)
        self.assertEqual(snap_clear['effective_toy_streak'], 0)
        self.assertFalse(snap_clear['sandbox_retention_detected'])

    def test_diagnostic_churn_gate_and_metric_rotation_streak_preservation(self):
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_mode': 'gate'}), encoding='utf-8'
        )
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve reasoning accuracy\n'
            'prep:\n  next_min_probe: Run wording sensitivity sweep 9\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'base_main', 'family_id': 'main', 'intervention_tier': 'T0', 'eval_contract': 'main_v1', 'metric_name': 'acc', 'metric': 0.50, 'outcome': 'baseline'},
        ]
        for i in range(1, 9):
            rows.append({
                'exp_id': 'diag_factorial_probe_%d' % i,
                'family_id': 'diag_fam_%d' % i,
                'move': 'diagnose' if i <= 4 else 'follow',
                'intervention_tier': 'T2',
                'eval_contract': 'adhoc_scope_%d' % i,
                'metric_name': 'probe_score_%d' % i,
                'metric': 0.51 + 0.01 * i,
                'outcome': 'KEEP',
            })
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        snap = strategy.analyze(self.root)
        self.assertEqual(snap['consecutive_diagnostic_runs'], 8)
        self.assertTrue(snap['diagnostic_churn_detected'])
        self.assertTrue(snap['diagnostic_churn_armed'])
        self.assertEqual(snap['incremental_streak'], 8)
        self.assertGreaterEqual(snap['distinct_metric_scopes_count'], 8)

        # Guard: LEMVO_MESSAGE_KIND=user suppresses gate trigger
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        Path('u_diag.md').write_text('User instruction', encoding='utf-8')
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = 'u_diag.md'
        td_u = Path('turns/t_dg_u')
        td_u.mkdir(parents=True)
        plan_u = work.prepare(td_u, 'u_diag.md', td_u / 'out.md', 'codex')
        self.assertFalse(plan_u['diagnostic_churn_triggered'])
        os.environ.pop('LEMVO_MESSAGE_KIND', None)
        os.environ.pop('LEMVO_CURRENT_MESSAGE_PATH', None)

        td1 = Path('turns/t_dg_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'codex')
        self.assertTrue(plan1['diagnostic_churn_triggered'])
        self.assertEqual(plan1['reason'], 'diagnostic-churn-gate')
        self.assertIn('DIAGNOSTIC CHURN GATE TRIGGERED', (td1 / 'out.md').read_text(encoding='utf-8'))
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'partial', 'Switching to substantive T2 intervention')
        work.settle(td1, 0)

        td2 = Path('turns/t_dg_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'codex')
        self.assertFalse(plan2['diagnostic_churn_triggered'])
        self.assertIn('DIAGNOSTIC COUNT NOTE', (td2 / 'out.md').read_text(encoding='utf-8'))

        # Substantive non-diag T2 run resets diagnostic churn
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'counterfactual_gen_full', 'family_id': 'cf',
                'intervention_tier': 'T2', 'eval_contract': 'main_v1',
                'metric_name': 'acc', 'metric': 0.56, 'paired_ci': [0.02, 0.10], 'outcome': 'KEEP',
            }) + '\n')
        snap_reset = strategy.analyze(self.root)
        self.assertEqual(snap_reset['consecutive_diagnostic_runs'], 0)
        self.assertFalse(snap_reset['diagnostic_churn_detected'])

    def test_v308_scope_bucketed_metrics_and_ledger_hygiene(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        (self.root / 'research-state.yaml').write_text('project:\n  objective: Improve grounded captioning\n', encoding='utf-8')
        rows = [
            {'exp_id': 'smoke1_check', 'family_id': 'blind_contrast', 'split': 'smoke1', 'metric_name': 'composite', 'metric': 100.0, 'outcome': 'KEEP smoke sanity'},
            {'exp_id': 'image_contrast_dev500', 'family_id': 'blind_contrast', 'intervention_tier': 'T2', 'split': 'dev500', 'metric_name': 'composite', 'metric': 56.81, 'paired_ci': [1.2, 5.4], 'outcome': 'KEEP'},
            {'exp_id': 'image_contrast_a04_test_001', 'family_id': 'blind_contrast', 'intervention_tier': 'T2', 'split': 'test', 'metric_name': 'composite', 'metric': 49.71, 'verdict': 'FINAL_TEST_PASS', 'config': {'extra_forwards': 1}, 'outcome': 'FINAL_TEST_PASS vs 45.66'},
            {'exp_id': 'adapter_train_ckpt', 'family_id': 'lora_sft', 'status': 'training_completed', 'outcome': 'training_completed'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        tsv = (
            'id\tfamily\tsplit\tmetric_name\tmetric\tstatus\tdetail\n'
            'iter_1\tblind_contrast\tdev\tcomposite\t55.20\tKEEP\tvisual contrast dev run\n'
            'iter_2\tlora_sft\tdev\tcomposite\t52.10\tNULL\twaiting full test eval\n'
        )
        (self.root / 'results.tsv').write_text(tsv, encoding='utf-8')

        snap = strategy.analyze(self.root)
        self.assertGreaterEqual(snap['engineering_smoke_runs'], 1)
        self.assertEqual(snap['pending_eval_runs'], 1)
        self.assertEqual(snap['unreadable_result_warnings'], [])
        self.assertNotIn('iter_1', snap['families'])
        self.assertNotIn('iter_2', snap['families'])

        bc = snap['families']['blind_contrast']
        self.assertTrue(bc['charter_target_met'])
        self.assertIn('image_contrast_a04_test_001', bc['verified_pass_runs'])
        self.assertTrue(any('extra_forwards' in c for c in bc['cost_notes']))
        bbs_vals = [v['value'] for v in bc['best_by_scope'].values()]
        self.assertNotIn(100.0, bbs_vals)
        self.assertLess(bc['best_metric'], 60.0)

    def test_v308_prediction_groups_and_efficiency_preservation(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'clip_grounding_selected39', 'family_id': 'clip-phrase-grounding', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'NULL 39/39 zero switch'},
            {'exp_id': 'clip_article_lookahead_selected39', 'family_id': 'clip-article-lookahead', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE 39/39 zero switch'},
            {'exp_id': 'clip_continuation_selected39', 'family_id': 'clip-continuation-selector', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.0, 'outcome': 'NULL selected 0 pairs'},
            {'exp_id': 'paired_sentence_selected39_001', 'family_id': 'paired-sentence-evidence', 'intervention_tier': 'T2', 'status': 'oom', 'outcome': 'CUDA out of memory'},
            {'exp_id': 'paired_sentence_selected39_001_retry', 'family_id': 'paired-sentence-evidence', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.1, 'outcome': 'EXPLORATORY_QUALITY_FAILURE 39/39 zero switch'},
            {'exp_id': 'visual_drift_v1_dev', 'family_id': 'selective-drift', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 47.11, 'metrics': {'global_mean_seconds': 7.326, 'selective_mean_seconds': 4.695}, 'outcome': 'PROMISING +1.45 composite latency 7.326s->4.695s (-35.9%)'},
            {'exp_id': 'wrong_img_consensus_v1', 'family_id': 'wrong-img-v1', 'intervention_tier': 'T2', 'split': 'pope', 'metric_name': 'acc', 'metric': 74.0, 'outcome': 'STRONG NEGATIVE -11.98pp 58 No->Yes flips'},
            {'exp_id': 'multi_view_consensus_v2', 'family_id': 'multi-view-v2', 'intervention_tier': 'T2', 'split': 'pope', 'metric_name': 'acc', 'metric': 75.2, 'outcome': 'collapse -10.5pp'},
            {'exp_id': 'shifted_image_margin_v3', 'family_id': 'shifted-margin-v3', 'intervention_tier': 'T2', 'split': 'pope', 'metric_name': 'acc', 'metric': 76.1, 'outcome': 'regression'},
            {'exp_id': 'black_image_consensus_v4', 'family_id': 'black-consensus-v4', 'intervention_tier': 'T2', 'split': 'pope', 'metric_name': 'acc', 'metric': 75.8, 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
            {'exp_id': 'diffusion_vcd_9b_pope', 'family_id': 'vcd-9b', 'intervention_tier': 'T2', 'split': 'pope_random', 'metric_name': 'acc', 'metric': 88.6, 'paired_ci': [0.4, 2.4], 'outcome': 'KEEP +1.40pp on POPE random'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        pgs = snap['prediction_groups']

        clip_pg = pgs.get('posthoc_continuation_branch_selection')
        self.assertIsNotNone(clip_pg)
        self.assertEqual(clip_pg['logical_attempts'], 4)
        self.assertEqual(clip_pg['status'], 'REVIEW_REQUIRED')

        drift_pg = pgs.get('selective_visual_drift_contrast')
        self.assertIsNotNone(drift_pg)
        self.assertEqual(drift_pg['status'], 'PROMISING_BOUNDED')
        self.assertTrue(drift_pg['efficiency_gains'])

        wrong_pg = pgs.get('wrong_or_black_image_logit_margin')
        self.assertIsNotNone(wrong_pg)
        self.assertEqual(wrong_pg['status'], 'REVIEW_REQUIRED')

        vcd_pg = pgs.get('diffusion_noise_visual_contrast')
        self.assertIsNotNone(vcd_pg)
        self.assertEqual(vcd_pg['status'], 'PROMISING_BOUNDED')

    def test_v308_negative_clause_matching_and_dormant_pivot_target_not_marked_dormant(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'drift_1', 'family_id': 'selective-drift-1', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 45.0, 'outcome': 'NULL'},
            {'exp_id': 'drift_2', 'family_id': 'selective-drift-2', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 45.1, 'outcome': 'NULL'},
            {'exp_id': 'drift_3', 'family_id': 'selective-drift-3', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 45.0, 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
            {'exp_id': 'drift_4', 'family_id': 'selective-drift-4', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 44.9, 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
            {'exp_id': 'struct_1', 'family_id': 'structure-shuffle', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 56.2, 'outcome': 'OK'},
            {'exp_id': 'clip_selected39_a', 'family_id': 'clip-a', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'composite', 'metric': 46.0, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        # PI marks selective_visual_drift_contrast dormant while pointing target_prediction_id at the pivot destination.
        verdict = {
            'decision': 'DORMANT_AND_PIVOT',
            'target_prediction_id': 'wrong_or_black_image_logit_margin',
            'dormant_prediction_ids': ['selective_visual_drift_contrast'],
            'preserve_prediction_ids': [],
        }
        (self.root / '.lemvo-pi-verdicts.jsonl').write_text(json.dumps(verdict) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertIn('selective_visual_drift_contrast', snap['dormant_groups'])
        self.assertNotIn('wrong_or_black_image_logit_margin', snap['dormant_groups'])

        # Negative / exclusion / defer / generic continuation phrasing must NOT match dormant groups.
        self.assertIsNone(strategy.match_text_to_prediction_group(
            'Investigate an orthogonal training-free mechanism against the preserved parent; '
            'keep selective visual drift dormant and defer shuffle final test until justified.',
            snap,
        ))
        self.assertIsNone(strategy.match_text_to_prediction_group(
            'Select a distinct mechanism addressing grounded coverage and normal continuation; '
            'preserve fixed VTS+TKD, dormant branch exclusions, avoid tuning history.',
            snap,
        ))
        # Positive proposal MUST still match its prediction group.
        self.assertEqual(
            strategy.match_text_to_prediction_group('Run selective visual drift factor controls on dev', snap),
            'selective_visual_drift_contrast',
        )
        self.assertEqual(
            strategy.match_text_to_prediction_group('Run CLIP margin recalibration on selected39', snap),
            'posthoc_continuation_branch_selection',
        )

    def test_v3082_nested_and_ratio_metrics_pending_eval_and_real_eval_reset(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            # Nested Visual-OPD / POPE style dicts + dotted keys + derived ratio / confusion matrix + parity check
            {
                'exp_id': 'opd_student_nested',
                'family_id': 'opd_pilot',
                'intervention_tier': 'T2',
                'status': 'completed',
                'metrics': {
                    'student': {'metrics': {'image_accuracy': 0.55}},
                    'teacher': {'metrics': {'image_accuracy': 0.70}},
                },
            },
            {
                'exp_id': 'pope_overall_nested',
                'family_id': 'pope_eval',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {'overall': {'accuracy': 0.872}, 'webqa': {'accuracy': 0.668}},
            },
            {
                'exp_id': 'rhbench_dotted_modes',
                'family_id': 'rh_option',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {
                    'modes.factual.n': 181,
                    'modes.factual.accuracy_counting_unparsed_wrong': 0.414,
                    'modes.black.accuracy_counting_unparsed_wrong': 0.300,
                },
            },
            {
                'exp_id': 'rhbench_ratio_counts',
                'family_id': 'rh_filter',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {
                    'counts.filtered.n': 181,
                    'counts.filtered.correct': 74,
                    'counts.empty.n': 181,
                    'counts.empty.correct': 20,
                },
            },
            {
                'exp_id': 'rhbench_black_denom',
                'family_id': 'rh_evidence',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {
                    'n': 181,
                    'counts.black_evidence_correct': 69,
                    'counts.factual_evidence_correct': 74,
                },
            },
            {
                'exp_id': 'mhaldetect_confusion_matrix',
                'family_id': 'mhal_ctx',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {
                    'total': 100,
                    'on_common.context.shift1.tp': 40,
                    'on_common.context.shift1.fp': 10,
                    'on_common.context.shift1.fn': 10,
                    'on_common.context.shift1.tn': 40,
                },
            },
            {
                'exp_id': 'rhbench_optionlikelihood_counts_only',
                'family_id': 'rh_optlik',
                'intervention_tier': 'T1',
                'status': 'completed',
                'metrics': {'counts.greedy_correct': 78, 'counts.contrast_option_correct': 79},
            },
            {
                'exp_id': 'rhbench-qwen35-08b-reason-cache-parity-v1',
                'family_id': 'rh_parity',
                'status': 'completed',
                'metrics': {'matching_argmax': 32, 'n_probes': 32},
            },
            # Pending eval + data prep milestones must NOT trigger unreadable_result_warnings
            {
                'exp_id': 'ckpt_eval_pending_flag',
                'family_id': 'train_ckpt',
                'status': 'completed',
                'evaluation_pending': True,
            },
            {
                'exp_id': 'ckpt_eval_pending_str_target',
                'family_id': 'train_ckpt',
                'status': 'completed',
                'evaluation_pending': 'ckpt_full_eval_seed42',
            },
            {
                'exp_id': 'top_level_composite_row',
                'family_id': 'branch_ev',
                'intervention_tier': 'T2',
                'split': 'dev500-selected39',
                'metric': None,
                'composite': 40.63,
            },
            {
                'exp_id': 'ckpt_eval_pending_attr',
                'family_id': 'train_ckpt',
                'status': 'completed',
                'training_status': 'completed',
                'evaluation_status': 'pending',
            },
            {
                'exp_id': 'clevrer_scale1200_frames_v1',
                'family_id': 'scaled_data',
                'status': 'completed',
                'metrics': {'processed_scenes': 1200, 'selected_train_pairs': 1200},
            },
            # Primary T2 seed42 run must NOT be downgraded to T0 (whereas seed2 replicate must)
            {
                'exp_id': 'target_motion_pertarget_rank07_seed42_v1',
                'family_id': 'pertarget_rank',
                'intervention_tier': 'T2',
                'status': 'completed',
                'metric_name': 'MovingDirection_accuracy',
                'metric': 0.42,
            },
            {
                'exp_id': 'dt-w4b-seed2',
                'family_id': 'dt_rep',
                'intervention_tier': 'T2',
                'status': 'completed',
                'metric': 0.50,
            },
            # Simulate prior toy/diag streak followed by 2 real non-diag T0 benchmark evals -> resets both streaks
            {
                'exp_id': 'micro_probe_diag',
                'family_id': 'probe_fam',
                'intervention_tier': 'T0',
                'config': {'scenes': 13},
                'metric': 0.50,
            },
            {
                'exp_id': 'balanced_target_broad_sft_full_benchmark_seed42_v1',
                'family_id': 'balanced_eval',
                'intervention_tier': 'T0',
                'move': 'harvest',
                'metric_name': 'MovingDirection_accuracy',
                'metric': 0.40,
            },
            {
                'exp_id': 'scaled_target_pertarget_full_benchmark_seed42_v1',
                'family_id': 'pertarget_eval',
                'intervention_tier': 'T0',
                'move': 'harvest',
                'metric_name': 'MovingDirection_accuracy',
                'metric': 0.415,
            },
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertEqual(snap['unreadable_result_warnings'], [])
        self.assertGreaterEqual(snap['pending_eval_runs'], 2)
        self.assertGreaterEqual(snap['engineering_smoke_runs'], 1)
        self.assertEqual(snap['effective_toy_streak'], 0)
        self.assertEqual(snap['consecutive_diagnostic_runs'], 0)
        self.assertFalse(snap['sandbox_retention_detected'])
        self.assertFalse(snap['diagnostic_churn_detected'])
        audits = {w['exp_id']: w['audited_tier'] for w in snap['tier_audit_warnings']}
        self.assertNotIn('target_motion_pertarget_rank07_seed42_v1', audits)
        self.assertEqual(audits.get('dt-w4b-seed2'), 'T0')
        # Check derived & preferred metrics
        self.assertAlmostEqual(snap['families']['rh_filter']['best_metric'], 74.0 / 181.0)
        self.assertAlmostEqual(snap['families']['mhal_ctx']['best_metric'], 0.8)

    def test_v309_posttrain_cheap_checkpoint_eval_vs_new_training_and_nonblocking_marginal_value(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve MovingDirection without retention loss\n'
            'research_plan:\n  stage: experiment\n  method_branch: balanced_broad\n',
            encoding='utf-8',
        )
        Path('logs').mkdir(parents=True, exist_ok=True)
        Path('checkpoints/balanced_broad_seed43').mkdir(parents=True, exist_ok=True)
        (Path('checkpoints/balanced_broad_seed43') / 'adapter_config.json').write_text('{"r": 8}', encoding='utf-8')
        rows = [
            {'exp_id': 'target_motion_seed42', 'family_id': 'target_motion', 'intervention_tier': 'T0', 'split': 'full9', 'metric_name': 'acc', 'metric': 0.612, 'outcome': 'baseline'},
            {'exp_id': 'balanced_broad_seed42', 'family_id': 'balanced_broad', 'intervention_tier': 'T2', 'split': 'full9', 'metric_name': 'acc', 'metric': 0.610, 'outcome': 'NULL'},
            {'exp_id': 'balanced_broad_seed43_train', 'family_id': 'balanced_broad', 'intervention_tier': 'T0', 'status': 'completed', 'evaluation_pending': True},
        ]
        Path('logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)

        # 1. Evaluating already-trained seed43 adapter is cheap matched eval of sunk artifact, never blocked
        mv_eval = strategy.assess_proposal_marginal_value(
            'Evaluate already-trained balanced_broad seed43 adapter on fixed nine-task benchmark (no new training)',
            snap, root=self.root,
        )
        self.assertNotIn('blocked', mv_eval)
        self.assertEqual(mv_eval['action_cost_class'], 'cheap_matched_eval_of_existing_artifact')
        self.assertTrue(mv_eval['is_existing_artifact_eval'])
        self.assertTrue(mv_eval['sunk_artifacts_detected'])

        # 2. Launching a fresh multi-seed training sweep produces non-blocking advisory, never hard block
        mv_train = strategy.assess_proposal_marginal_value(
            'Launch fresh multi-seed training sweep for balanced_broad across seed44 seed45',
            snap, root=self.root,
        )
        self.assertNotIn('blocked', mv_train)
        self.assertEqual(mv_train['action_cost_class'], 'new_training_or_sweep')
        self.assertFalse(mv_train['is_existing_artifact_eval'])
        self.assertTrue(mv_train['expansion_advisory'])

        # 3. work.prepare surfaces marginal value context cleanly
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve MovingDirection without retention loss\n'
            'prep:\n  next_min_probe: Evaluate already-trained balanced_broad seed43 adapter on fixed nine-task benchmark\n',
            encoding='utf-8',
        )
        td = Path('turns/t_pt_mv')
        td.mkdir(parents=True)
        work.prepare(td, 'inp.md', td / 'out.md', 'codex')
        prompt_txt = (td / 'out.md').read_text(encoding='utf-8')
        self.assertIn('MARGINAL VALUE & EXECUTABLE OPTIONS', prompt_txt)
        self.assertIn('already sunk', prompt_txt)

    def test_v309_decoding_executable_options_surfaced_without_autokill(self):
        Path('scripts').mkdir(parents=True, exist_ok=True)
        (Path('scripts') / 'eval_grounded_steps_policy.py').write_text('print("ready")\n', encoding='utf-8')
        Path('experiments').mkdir(parents=True, exist_ok=True)
        Path('experiments/queue_state.json').write_text(json.dumps({
            'jobs': [
                {'id': 'unstarted_arm_next', 'status': 'pending'},
                {'id': 'done_arm_0', 'status': 'completed'},
            ]
        }), encoding='utf-8')
        import time as _t
        Path('.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'rhbench-4b', 'status': 'running', 'pid': os.getpid(), 'started_epoch': _t.time() - 7200.0},
        ]), encoding='utf-8')

        snap = strategy.analyze(self.root)
        self.assertIn('scripts/eval_grounded_steps_policy.py', snap['unvalidated_candidate_scripts'])
        self.assertEqual([u['id'] for u in snap['unstarted_queue_items']], ['unstarted_arm_next'])
        opt_ids = [o['option_id'] for o in snap['executable_options']]
        self.assertIn('run_candidate_first_validation_on_idle_gpu', opt_ids)
        self.assertIn('adjust_or_cancel_unstarted_queue', opt_ids)

        Path('research-state.yaml').write_text(
            'project:\n  objective: Reduce MLLM hallucination\n'
            'prep:\n  next_min_probe: Monitor RH-Bench baselines\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        td = Path('turns/t_dec_opts')
        td.mkdir(parents=True)
        work.prepare(td, 'inp.md', td / 'out.md', 'codex')
        prompt_txt = (td / 'out.md').read_text(encoding='utf-8')
        self.assertIn('MARGINAL VALUE & EXECUTABLE OPTIONS', prompt_txt)
        self.assertIn('run_candidate_first_validation_on_idle_gpu', prompt_txt)
        self.assertIn('no auto-kill on runtime', prompt_txt)

    def test_v3010_split_aware_harvest_flags_runnable_ast_action_cost_and_noise_band(self):
        Path('logs').mkdir(parents=True, exist_ok=True)
        Path('results').mkdir(parents=True, exist_ok=True)
        Path('scripts').mkdir(parents=True, exist_ok=True)
        Path('checkpoints/other_family_seed43').mkdir(parents=True, exist_ok=True)
        (Path('checkpoints/other_family_seed43') / 'config.json').write_text('{"hidden_size": 64}', encoding='utf-8')

        Path('.lemvo-strategy-policy.json').write_text(json.dumps({
            'enabled': True, 'noise_band': 0.02, 'direction': 'maximize',
        }), encoding='utf-8')
        rows = [
            {'exp_id': 'base-0', 'family_id': 'base', 'intervention_tier': 'T0', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.800000, 'outcome': 'baseline'},
            {'exp_id': 'augment-v1', 'family_id': 'augment', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.800001, 'significant': False, 'paired_ci': [-0.1, 0.1], 'outcome': 'within noise'},
            {'exp_id': 'candidate-dev', 'family_id': 'candidate', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.71, 'result_path': 'results/candidate-dev.json', 'outcome': 'KEEP'},
        ]
        Path('logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        # 1. dev record must NOT mask candidate-test.json; string "false" is actionable; status="retracted" is skipped
        Path('results/candidate-dev.json').write_text(json.dumps({'exp_id': 'candidate-dev', 'split': 'dev', 'accuracy': 0.71, 'evaluation_pending': 'false'}), encoding='utf-8')
        Path('results/candidate-test.json').write_text(json.dumps({'exp_id': 'candidate-test', 'split': 'test', 'accuracy': 0.72, 'evaluation_pending': 'false'}), encoding='utf-8')
        Path('results/retracted-test.json').write_text(json.dumps({'exp_id': 'retracted-test', 'split': 'test', 'accuracy': 0.99, 'status': 'retracted'}), encoding='utf-8')

        # 2. Comment/pass-only script is excluded from unvalidated_candidate_scripts even during a long active job
        (Path('scripts') / 'candidate_eval.py').write_text('"""stub"""\nimport os\npass\n', encoding='utf-8')
        import time as _t
        Path('.lemvo-jobs.json').write_text(json.dumps([
            {'run_id': 'long-base', 'status': 'running', 'pid': os.getpid(), 'started_epoch': _t.time() - 7200.0},
        ]), encoding='utf-8')

        snap = strategy.analyze(self.root)
        self.assertEqual(snap['unharvested_eval_files'], ['results/candidate-test.json'])
        self.assertEqual(snap['unvalidated_candidate_scripts'], [])

        # 3. Noise-band delta (+1e-6 with significant=False & crossing CI) is NOT a verified improvement & preserves advisory
        fam_aug = snap['families']['augment']
        self.assertTrue(fam_aug['has_observed_positive_delta'])
        self.assertFalse(fam_aug['has_verified_improvement'])
        mv_aug = strategy.assess_proposal_marginal_value(
            'Launch fresh multi-seed training for augment', snap, root=self.root,
        )
        self.assertEqual(mv_aug['action_cost_class'], 'new_training_or_sweep')
        self.assertTrue(mv_aug['expansion_advisory'])

        # 4. Bare config.json in other_family_seed43 does NOT classify fresh family_y training as sunk eval
        mv_y = strategy.assess_proposal_marginal_value(
            'Run fresh multi-seed training for family_y and evaluate all seeds', snap, root=self.root,
        )
        self.assertEqual(mv_y['action_cost_class'], 'new_training_or_sweep')
        self.assertFalse(mv_y['is_existing_artifact_eval'])
        self.assertEqual(mv_y['sunk_artifacts_detected'], [])

    def test_v3011_harvest_contract_seed_cost_and_anchor_comparator_ci(self):
        Path('logs').mkdir(parents=True, exist_ok=True)
        Path('results').mkdir(parents=True, exist_ok=True)
        Path('.lemvo-strategy-policy.json').write_text(json.dumps({
            'enabled': True, 'noise_band': 0.02, 'direction': 'maximize',
        }), encoding='utf-8')

        # 1. Running/pending rows & contract mismatch never mask unharvested candidate-test.json
        test_res = {'run_id': 'same-run', 'split': 'test', 'metric_name': 'accuracy',
                    'metric': 0.82, 'status': 'completed', 'eval_contract': 'target-contract'}
        Path('results/candidate-test.json').write_text(json.dumps(test_res), encoding='utf-8')
        for bad_row in (
            {'exp_id': 'same-run', 'run_id': 'same-run', 'split': 'test', 'status': 'running',
             'evaluation_pending': True, 'result_path': 'results/candidate-test.json'},
            {'exp_id': 'same-run', 'run_id': 'same-run', 'split': 'test', 'status': 'completed',
             'metric_name': 'accuracy', 'metric': 0.81, 'eval_contract': 'proxy-contract'},
        ):
            Path('logs/experiments.jsonl').write_text(json.dumps(bad_row) + '\n', encoding='utf-8')
            self.assertEqual(strategy.analyze(self.root)['unharvested_eval_files'], ['results/candidate-test.json'])

        good_row = {'exp_id': 'same-run', 'run_id': 'same-run', 'split': 'test', 'status': 'completed',
                    'metric_name': 'accuracy', 'metric': 0.82, 'eval_contract': 'target-contract',
                    'result_path': 'results/candidate-test.json'}
        Path('logs/experiments.jsonl').write_text(json.dumps(good_row) + '\n', encoding='utf-8')
        self.assertEqual(strategy.analyze(self.root)['unharvested_eval_files'], [])

        # 2. Seed-matched checkpoint detection: seed42 never satisfies seed43 proposal
        Path('checkpoints/alpha_seed42').mkdir(parents=True, exist_ok=True)
        Path('checkpoints/alpha_seed42/adapter_model.safetensors').write_text('{}', encoding='utf-8')
        Path('logs/experiments.jsonl').write_text(
            json.dumps({'exp_id': 'pi_alpha_seed42', 'family_id': 'alpha', 'metric': 0.70,
                        'metric_name': 'accuracy', 'split': 'dev', 'status': 'completed'}) + '\n',
            encoding='utf-8',
        )
        snap_cost = strategy.analyze(self.root)
        mv_wrong_seed = strategy.assess_proposal_marginal_value(
            'Evaluate alpha seed43 on the full test split.', snap_cost, root=self.root,
        )
        self.assertEqual(mv_wrong_seed['sunk_artifacts_detected'], [])
        self.assertEqual(mv_wrong_seed['action_cost_class'], 'new_training_or_sweep')
        Path('checkpoints/alpha_seed43').mkdir(parents=True, exist_ok=True)
        Path('checkpoints/alpha_seed43/adapter_model.safetensors').write_text('{}', encoding='utf-8')
        mv_right_seed = strategy.assess_proposal_marginal_value(
            'Evaluate alpha seed43 on the full test split.', snap_cost, root=self.root,
        )
        self.assertEqual(mv_right_seed['sunk_artifacts_detected'], ['checkpoints/alpha_seed43'])
        self.assertEqual(mv_right_seed['action_cost_class'], 'cheap_matched_eval_of_existing_artifact')

        # 3. Positive CI against unrelated weak comparator while below anchor does NOT verify improvement
        base_row = {'exp_id': 'baseline', 'family_id': 'baseline', 'intervention_tier': 'T0',
                    'split': 'dev', 'eval_contract': 'fixed', 'metric_name': 'accuracy', 'metric': 0.80}
        weak_ci_row = {'exp_id': 'alpha_seed42', 'family_id': 'alpha', 'intervention_tier': 'T2',
                       'split': 'dev', 'eval_contract': 'fixed', 'metric_name': 'accuracy',
                       'metric': 0.70, 'comparator': 'weak-unrelated-baseline', 'paired_ci': [0.03, 0.10]}
        Path('logs/experiments.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in (base_row, weak_ci_row)) + '\n', encoding='utf-8',
        )
        snap_ci = strategy.analyze(self.root)
        self.assertFalse(snap_ci['families']['alpha']['has_verified_improvement'])
        self.assertFalse(snap_ci['families']['alpha']['has_observed_positive_delta'])
        mv_adv = strategy.assess_proposal_marginal_value('Launch new multi-seed training sweep for alpha', snap_ci, root=self.root)
        self.assertTrue(mv_adv['expansion_advisory'])

if __name__ == '__main__':
    unittest.main(verbosity=2)
