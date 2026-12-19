#!/usr/bin/env python3
"""Regression tests for Lemvo 3.8.4 (P0+P1): large receipts, direction consistency,
Lens Discovery/Evolution, de-anchored reflection, Peers filtering, and zero-LLM stats."""
import gzip
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

T = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
sys.path.insert(0, str(T))


def load_mod(name):
    spec = importlib.util.spec_from_file_location('lemvo_v384_' + name.replace('-', '_'), str(T / (name + '.py')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


je = load_mod('job-events')
strat = load_mod('research-strategy')
pc = load_mod('peer-catalog')
lens = load_mod('lemvo-lens')
brief_mod = load_mod('research-brief')
w = load_mod('work-unit')


def put(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def write_ledger(*rows):
    Path('logs').mkdir(exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False) for r in rows]
    Path('logs/experiments.jsonl').write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')


def exp_row(eid='r1', acc=0.70, role=None, direction_id=None, family_id=None, seed=None, status='completed', purpose=None):
    r = {
        'exp_id': eid, 'run_id': eid, 'status': status,
        'metric_name': 'acc', 'metric': acc, 'direction': 'maximize',
        'eval_contract': 'dev-v1', 'split': 'dev',
    }
    if role:
        r['role'] = role
    if direction_id:
        r['direction_id'] = direction_id
    if family_id:
        r['family_id'] = family_id
    if seed is not None:
        r['seed'] = seed
    if purpose:
        r['purpose'] = purpose
    return r


class LemvoV384Test(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory(prefix='lemvo-v384-')
        os.chdir(self._tmp.name)
        self._env = os.environ.copy()
        os.environ['LEMVO_DISABLE_PREFETCH_INSIGHTPRO'] = '1'
        os.environ.pop('LEMVO_MESSAGE_KIND', None)
        os.environ.pop('LEMVO_CURRENT_MESSAGE_PATH', None)
        os.environ.pop('LEMVO_PEER_CATALOG_DIR', None)
        Path('.lemvo-mode').write_text('unattended\n', encoding='utf-8')

    def tearDown(self):
        os.chdir(self._cwd)
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def _prepare(self, tag, text='Continue open research.'):
        td = Path('turns') / ('turn-%s' % tag)
        td.mkdir(parents=True, exist_ok=True)
        src = td / 'input.md'
        src.write_text(text, encoding='utf-8')
        out_p = td / 'prompt.md'
        w.prepare(td, src, out_p, 'claude', '.autoloop-session-id', run_pi_arbiter=False)
        return td, w.load(td / 'context-plan.json', {}), out_p.read_text(encoding='utf-8')

    def _settle(self, td, res=None, rc=0):
        if res is not None:
            put(td / 'work-result.json', res)
        return w.settle(td, rc=rc, session_file='.autoloop-session-id')

    # --- P0-1: Large result_file 3-state separation ---
    def test_large_valid_json_object_succeeds_without_bloating_receipt(self):
        done_p = Path('runs/probe2.done.json')
        res_p = Path('runs/probe2.predictions.json')
        put(done_p, {'run_id': 'probe2', 'status': 'completed', 'exit_code': 0})
        big_preds = [{'id': i, 'pred': 'x' * 700, 'correct': i % 2 == 0} for i in range(1100)]
        put(res_p, {
            'run_id': 'probe2', 'status': 'completed',
            'metrics': {'cvbench_acc': 0.7783, 'vstar_acc': 0.64},
            'predictions': big_preds,
        })
        self.assertGreater(res_p.stat().st_size, 700000)
        job = {
            'name': 'probe2', 'run_id': 'probe2', 'pid': 999999,
            'started_epoch': time.time() - 10,
            'done_file': str(done_p), 'result_file': str(res_p),
        }
        row = je.classify(job)
        self.assertEqual(row['status'], 'succeeded')
        self.assertEqual(row.get('exit_code'), 0)
        self.assertFalse(row.get('unverified_exit'))
        self.assertAlmostEqual(row['metrics']['cvbench_acc'], 0.7783)
        self.assertEqual(row['result'].get('result_summary_mode'), 'bounded-large-json')
        self.assertIn('predictions', row['result'].get('omitted_large_fields', []))
        self.assertLess(len(json.dumps(row)), 8192)

    def test_large_corrupt_or_wrong_attempt_json_still_rejected(self):
        done_p = Path('runs/bad.done.json')
        res_p = Path('runs/bad.json')
        put(done_p, {'run_id': 'bad1', 'attempt_id': 'a1', 'status': 'completed', 'exit_code': 0})
        res_p.parent.mkdir(parents=True, exist_ok=True)
        # Half-written >262KB JSON must remain incomplete/failed.
        res_p.write_text('{"run_id": "bad1", "predictions": ["' + ('z' * 300000), encoding='utf-8')
        job = {
            'name': 'bad1', 'run_id': 'bad1', 'attempt_id': 'a1', 'pid': 999999,
            'started_epoch': time.time() - 10,
            'done_file': str(done_p), 'result_file': str(res_p),
        }
        row = je.classify(job)
        self.assertEqual(row['status'], 'failed')
        self.assertTrue(row.get('unverified_exit'))

        # Valid >262KB JSON belonging to a different attempt must be rejected as stale.
        put(res_p, {
            'run_id': 'bad1', 'attempt_id': 'wrong-attempt',
            'metrics': {'acc': 0.99},
            'predictions': ['a' * 1000 for _ in range(300)],
        })
        row2 = je.classify(job)
        self.assertEqual(row2['status'], 'stale')
        self.assertTrue(row2.get('unverified_exit'))

    def test_large_valid_json_array_and_oversized_unparsed_separation(self):
        done_p = Path('runs/arr.done.json')
        res_p = Path('runs/arr.json')
        put(done_p, {'run_id': 'arr1', 'status': 'completed', 'exit_code': 0})
        put(res_p, [{'id': i, 'text': 'v' * 400} for i in range(700)])
        job = {
            'name': 'arr1', 'run_id': 'arr1', 'pid': 999999,
            'started_epoch': time.time() - 10,
            'done_file': str(done_p), 'result_file': str(res_p),
        }
        row = je.classify(job)
        self.assertEqual(row['status'], 'succeeded')
        self.assertTrue(row['result'].get('metrics_pending_parse'))
        self.assertEqual(row['result'].get('record_count'), 700)

        # >16 MiB (mocked limit) stays ended + evidence_pending_parse, not silently succeeded.
        with mock.patch.object(je, 'LARGE_RESULT_PARSE_LIMIT', 100000):
            row_big = je.classify(job)
        self.assertEqual(row_big['status'], 'ended')
        self.assertTrue(row_big.get('unverified_exit'))
        self.assertTrue(row_big['result'].get('evidence_pending_parse'))
        self.assertEqual(row_big['result'].get('process_exit_status'), 'succeeded')

    # --- P0-2: Direction pointer consistency ---
    def test_direction_pointer_clears_when_parked_and_promotes_active_successor(self):
        strat.upsert_direction('.', 'A', title='CF Route', status='active', set_active=True)
        write_ledger(exp_row('a1', 0.65, direction_id='A'))
        strat.upsert_direction('.', 'A', status='parked')
        snap_parked = strat.analyze('.')
        df_p = snap_parked['direction_frontier']
        self.assertIsNone(df_p['active_direction_id'])
        self.assertTrue(df_p['awaiting_direction_selection'])
        self.assertNotIn('active_direction_marked_parked', df_p['pivot_reasons'])
        # Historical event stays attributed to A.
        a_rec = [d for d in df_p['directions'] if d['id'] == 'A'][0]
        self.assertEqual(a_rec['completed_runs'], 1)

        # Adding B as active WITHOUT set_active promotes B cleanly.
        strat.upsert_direction('.', 'B', title='BLINK RL', status='active')
        snap_b = strat.analyze('.')
        df_b = snap_b['direction_frontier']
        self.assertEqual(df_b['active_direction_id'], 'B')
        self.assertFalse(df_b['awaiting_direction_selection'])
        self.assertFalse(df_b['pivot_suggested'])

        # Legacy corrupted file with active_direction_id pointing to parked A while B is active.
        doc = strat.load_directions('.')
        doc['active_direction_id'] = 'A'
        strat.atomic_write(Path('.lemvo-directions.json'), doc)
        snap_fix = strat.analyze('.')
        self.assertEqual(snap_fix['direction_frontier']['active_direction_id'], 'B')
        self.assertEqual(snap_fix['direction_frontier']['stale_pointer_resolved_from'], 'A')

    # --- P0-3: Lens & Peers fidelity, decoupling, zero-overlap empty, single-term recall ---
    def test_lens_sources_preserve_why_hard_pitfalls_and_reject_zero_overlap(self):
        report = (
            '## 2. Lemvo Lens · Mechanism cards\n'
            'PAPER CARD [paper_id=77 | arxiv=2501.00001 | venue=ICML 2025]\n'
            'Title: InVEST Activation Steering\n'
            'Why hard: fixed steering norms distort token scale across layers\n'
            'Prior attempts (pitfall audit):\n'
            '  - static clamp -> why_insufficient: overshoots low-norm heads\n'
            'Mechanism: relative-norm projection along visual grounding subspace\n'
            'Works when: hidden norms vary across prompts\n'
            'Fails when: layer lacks visual direction\n---\n'
            '## 5. Lemvo Peers · Accepted venue papers\n'
            '### 1. [ICLR 2025 | main | sim=0.450] InVEST Calibration\n'
            '- Links: arXiv:2501.00001\n'
            '- Abstract: Calibrates visual activation steering using layerwise norms.\n'
        )
        cards, peers, _ = lens._sources(report)
        self.assertEqual(len(cards), 1)
        self.assertIn('distort token scale', cards[0]['why hard'])
        self.assertIn('static clamp', cards[0]['prior_pitfall'])
        self.assertIn('Calibrates visual activation', peers[0]['abstract'])

        # Zero-overlap query MUST return empty lists instead of unrelated first card.
        r_empty, p_empty = lens._select(cards, peers, 'quantum chemistry protein folding', 2)
        self.assertEqual(r_empty, [])
        self.assertEqual(p_empty, [])

        # Single high-specificity method name recalls cleanly.
        r_hit, p_hit = lens._select(cards, peers, 'InVEST', 2)
        self.assertEqual(len(r_hit), 1)
        self.assertIn('why_hard', r_hit[0])
        self.assertIn('prior_pitfall', r_hit[0])
        self.assertEqual(len(p_hit), 1)
        self.assertIn('abstract', p_hit[0])

    def test_peers_damps_generic_only_noise_but_keeps_single_unique_term(self):
        cdir = Path('peer-cat')
        cdir.mkdir()
        put(cdir / 'manifest.json', {'presets': [
            {'key': 'icml2025', 'venue': 'ICML', 'year': 2025, 'count': 3, 'filename': 'icml2025.json.gz'},
        ]})
        with gzip.open(str(cdir / 'icml2025.json.gz'), 'wt', encoding='utf-8') as fh:
            json.dump([
                {'id': 'p1', 'title': 'CUDA-L1: Improving CUDA Optimization via Contrastive Reinforcement Learning', 'area': 'systems'},
                {'id': 'p2', 'title': 'BLINK Visual Spatial Grounding with Counterfactual Probes', 'area': 'vision'},
                {'id': 'p3', 'title': 'InVEST: Layerwise Steering for Hallucination', 'area': 'multimodal'},
            ], fh)
        res = pc.search_peers(
            'multimodal BLINK counterfactual reinforcement learning',
            catalog_dir=str(cdir), limit=5,
        )
        titles = [h['title'] for h in res['hits']]
        self.assertTrue(any('BLINK' in t for t in titles))
        self.assertFalse(any('CUDA-L1' in t for t in titles))

        res_single = pc.search_peers('InVEST', catalog_dir=str(cdir), limit=5)
        self.assertEqual(len(res_single['hits']), 1)
        self.assertIn('InVEST', res_single['hits'][0]['title'])

    def test_peers_titles_do_not_suppress_saved_local_lens_mechanism_cards(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Mitigate visual hallucination via activation steering\n'
            '  public_query: visual hallucination activation steering\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        Path('literature').mkdir()
        Path('literature/scout-initial.md').write_text(
            '## 2. Cards\nPAPER CARD [paper_id=99]\n'
            'Mechanism: relative activation steering for hallucination\n'
            'Why hard: fixed norm clips visual signal\n---\n', encoding='utf-8')
        cdir = Path('peer-cat')
        cdir.mkdir()
        put(cdir / 'manifest.json', {'presets': [
            {'key': 'iclr2025', 'venue': 'ICLR', 'year': 2025, 'count': 1, 'filename': 'iclr2025.json.gz'},
        ]})
        with gzip.open(str(cdir / 'iclr2025.json.gz'), 'wt', encoding='utf-8') as fh:
            json.dump([
                {'id': 'p1', 'title': 'Activation Steering for Visual Hallucination Control', 'area': 'vision'},
            ], fh)
        os.environ['LEMVO_PEER_CATALOG_DIR'] = str(cdir)
        strat.upsert_direction('.', 'D1', title='Attention boost', status='probing',
                               probe_budget=1, public_query='visual hallucination activation steering', set_active=True)
        write_ledger(exp_row('b0', 0.50, role='baseline'), exp_row('r1', 0.49, direction_id='D1'))

        # First turn: de-anchored reflection fires (no stale prefetch); settle to consume reflection.
        td1, p1, pr1 = self._prepare('p1')
        self.assertTrue(p1['deanchored_reflection'])
        self.assertNotIn('relative activation steering', pr1)
        self.assertIn('relative activation steering', lens.deliver_challenge(
            Path.cwd(), 'Use activation steering to preserve evidence', td1, lambda _: None))
        self._settle(td1, {'status': 'completed', 'summary': 'Checked reflection'})

        # Second turn: direction_pivot_suggested still true with Peers hits; saved Lens card still surfaced if not already excluded,
        # or on new evidence (change branch_decision_digest) Peers hits do NOT suppress Lens cards.
        write_ledger(
            exp_row('b0', 0.50, role='baseline'),
            exp_row('r1', 0.49, direction_id='D1'),
            exp_row('r2', 0.48, direction_id='D1'),
        )
        td2, p2, pr2 = self._prepare('p2')
        self.assertNotIn('relative activation steering', pr2)
        self.assertIn('relative activation steering', lens.deliver_challenge(
            Path.cwd(), 'Use activation steering to preserve evidence', td2, lambda _: None))

    # --- P1: Explicit Discovery re-opening, crash safety, one-shot consumption & user override ---
    def test_explicit_discovery_reopen_scrubs_anchors_consumes_once_and_respects_user(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial visual distillation\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        strat.upsert_direction('.', 'D1', title='Noise OPD', status='active',
                               add_lessons=['Noise degraded spatial accuracy'], set_active=True)
        write_ledger(exp_row('b0', 0.75, role='baseline'), exp_row('r1', 0.70, direction_id='D1'))
        put(w.CONTEXT, {'sid': 'sid-1', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment', 'successful_turns': 1})
        Path('.autoloop-session-id').write_text('sid-1\n', encoding='utf-8')
        put(w.LAST_RESULT, {
            'turn_id': 'turn-prev', 'status': 'completed',
            'summary': 'Old noisy hypothesis failed; tweaking lambda again.',
            'next_task': {
                'kind': 'discovery',
                'objective': 'Re-examine local teacher reliability under blur vs noise',
            },
            'public_query': 'multimodal distillation teacher reliability',
        })

        td1, p1, pr1 = self._prepare('disc-crash')
        self.assertTrue(p1['explicit_discovery'])
        self.assertEqual(p1['lens_design_stage'], 'discovery')
        self.assertEqual(p1['lens_mode'], 'discovery')
        self.assertEqual(p1['session_action'], 'fresh')
        self.assertEqual(p1['reason'], 'explicit-discovery-reopen')
        self.assertIn('LENS DISCOVERY', pr1)
        self.assertIn('BRANCH LINEAGE', pr1)
        self.assertIn('Re-examine local teacher reliability', pr1)
        self.assertNotIn('previously_suggested_next_task', pr1)
        self.assertNotIn('Prior carryover:', pr1)

        # Crash (rc=1) must NOT swallow the discovery request!
        self._settle(td1, rc=1)
        td2, p2, _ = self._prepare('disc-retry')
        self.assertTrue(p2['explicit_discovery'])

        # Successful settlement consumes discovery request exactly once.
        Path('.autoloop-session-id').write_text('sid-2\n', encoding='utf-8')
        self._settle(td2, {'status': 'completed', 'summary': 'Selected adaptive teacher reliability route'})
        td3, p3, _ = self._prepare('after-disc')
        self.assertFalse(p3['explicit_discovery'])

        # User guidance ALWAYS overrides an explicit discovery next_task.
        put(w.LAST_RESULT, {
            'turn_id': 'turn-disc2', 'status': 'completed', 'summary': 'Want discovery',
            'next_task': {'kind': 'discovery', 'objective': 'Reopen topic'},
        })
        os.environ['LEMVO_MESSAGE_KIND'] = 'user'
        steer = Path('turns/steer.md')
        steer.parent.mkdir(parents=True, exist_ok=True)
        steer.write_text('Run seed 42 replication first.', encoding='utf-8')
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = str(steer)
        td4, p4, pr4 = self._prepare('user-override', 'Run seed 42 replication first.')
        self.assertFalse(p4['explicit_discovery'])
        self.assertIn('Run seed 42 replication first.', pr4)

    # --- P1: One-shot de-anchored reflection keyed on branch scientific evidence ---
    def test_deanchored_reflection_fires_once_per_branch_decision_evidence(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial reasoning\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        strat.upsert_direction('.', 'D1', title='Alpha sweep', status='probing', probe_budget=1, set_active=True)
        write_ledger(exp_row('b0', 0.75, role='baseline'), exp_row('r1', 0.74, direction_id='D1'))
        put(w.CONTEXT, {'sid': 'sid-old', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment', 'successful_turns': 1})
        Path('.autoloop-session-id').write_text('sid-old\n', encoding='utf-8')
        put(w.LAST_RESULT, {
            'turn_id': 'turn-0', 'status': 'completed',
            'summary': 'Will keep tuning alpha=0.25 next.',
            'next_task': {'kind': 'experiment', 'objective': 'Tune alpha to 0.25 on D1'},
        })

        td1, p1, pr1 = self._prepare('refl-1')
        self.assertTrue(p1['deanchored_reflection'])
        self.assertEqual(p1['session_action'], 'fresh')
        self.assertEqual(p1['reason'], 'deanchored-branch-reflection')
        self.assertIn('FRESH-EYES REFLECTION', pr1)
        self.assertNotIn('Tune alpha to 0.25 on D1', pr1)
        self.assertNotIn('Prior carryover:', pr1)

        Path('.autoloop-session-id').write_text('sid-new\n', encoding='utf-8')
        self._settle(td1, {
            'status': 'completed',
            'summary': 'Decided to test one more control',
            'next_task': {'kind': 'experiment', 'objective': 'Run blur control'},
        })

        # Adding an engineering failure (not scientific decision evidence) must NOT re-trigger reflection!
        write_ledger(
            exp_row('b0', 0.75, role='baseline'),
            exp_row('r1', 0.74, direction_id='D1'),
            {'exp_id': 'eng_err', 'run_id': 'eng_err', 'status': 'failed', 'error': 'CUDA OOM'},
        )
        td2, p2, pr2 = self._prepare('refl-2')
        self.assertFalse(p2['deanchored_reflection'])
        self.assertNotIn('FRESH-EYES REFLECTION', pr2)

    # --- P1: Deterministic zero-LLM paired stats & multi-seed batch runner ---
    def test_paired_stats_seed_summary_and_run_seeds(self):
        put('preds_base.json', {'predictions': [
            {'id': 'q1', 'correct': 1}, {'id': 'q2', 'correct': 0},
            {'id': 'q3', 'correct': 0}, {'id': 'q4', 'correct': 0},
            {'id': 'q5', 'correct': 1}, {'id': 'q6', 'correct': 0},
        ]})
        put('preds_cand.json', {'predictions': [
            {'id': 'q1', 'correct': 1}, {'id': 'q2', 'correct': 1},
            {'id': 'q3', 'correct': 1}, {'id': 'q4', 'correct': 1},
            {'id': 'q5', 'correct': 1}, {'id': 'q6', 'correct': 0},
        ]})
        ps = brief_mod.paired_stats('preds_cand.json', 'preds_base.json', n_boot=500, seed=7)
        self.assertEqual(ps['n_paired'], 6)
        self.assertAlmostEqual(ps['delta'], 0.5, places=5)
        self.assertEqual(ps['mcnemar']['cand_only'], 3)
        self.assertEqual(ps['mcnemar']['base_only'], 0)
        self.assertEqual(ps['mcnemar']['both_right'], 2)
        self.assertAlmostEqual(ps['mcnemar']['exact_p_two_sided'], 0.25, places=5)

        # Deterministic multi-seed runner (zero LLM, separated done/summary/raw).
        py = sys.executable
        script = (
            "import json, sys; s = int(sys.argv[1]); out = sys.argv[2]; "
            "json.dump({'seed': s, 'metrics': {'acc': 0.70 + 0.01 * s}, "
            "'predictions': [{'id': i, 'ok': True} for i in range(50)]}, open(out, 'w'))"
        )
        Path('eval_seed.py').write_text(script, encoding='utf-8')
        agg = je.run_seeds_batch(
            'opd_blur', ['0', '1', '2'],
            '"%s" eval_seed.py {seed} {raw_file}' % py,
            out_dir='runs/seeds', metric_key='acc',
        )
        self.assertEqual(agg['status'], 'completed')
        self.assertEqual(agg['exit_code'], 0)
        self.assertEqual(agg['metrics']['n_seeds'], 3)
        self.assertAlmostEqual(agg['metrics']['mean'], 0.71, places=5)
        self.assertTrue(Path('runs/seeds/opd_blur-seed0.done.json').is_file())
        self.assertTrue(Path('runs/seeds/opd_blur-seed0.summary.json').is_file())
        self.assertTrue(Path('runs/seeds/opd_blur-seed0.raw.json').is_file())

        ss = brief_mod.seed_summary(files=[
            'runs/seeds/opd_blur-seed0.summary.json',
            'runs/seeds/opd_blur-seed1.summary.json',
            'runs/seeds/opd_blur-seed2.summary.json',
        ], metric_key='acc')
        self.assertEqual(ss['n_seeds'], 3)
        self.assertAlmostEqual(ss['mean'], 0.71, places=5)

    # --- Audit regressions (all 6 concrete failure modes) ---
    def test_audit_bug1_run_seeds_rejects_stale_empty_missing_metric_and_dup_seeds(self):
        # Pre-existing stale summary file MUST NEVER be read as current seed output.
        put('seed_out/x-seed42.summary.json', {'seed': 42, 'metrics': {'score': 0.987}})
        py = sys.executable
        r_stale = je.run_seeds_batch(
            'x', ['42', '43', '42'],
            '"%s" -B -c "pass"' % py,
            out_dir='seed_out', metric_key='score',
        )
        self.assertEqual(r_stale['status'], 'incomplete')
        self.assertEqual(r_stale['exit_code'], 1)
        self.assertEqual(r_stale['seeds_requested'], ['42', '43'])
        self.assertEqual(r_stale['duplicate_seeds_ignored'], ['42'])
        self.assertEqual(r_stale['seeds_completed'], [])
        self.assertEqual(r_stale['missing_evidence_seeds'], ['42', '43'])
        self.assertNotIn('metrics', r_stale)
        self.assertTrue(all(row['status'] == 'missing_evidence' and row['summary_file'] is None for row in r_stale['per_seed']))

        # No-op command producing zero files MUST NOT report completed.
        r_empty = je.run_seeds_batch(
            'y', ['1'], '"%s" -B -c "pass"' % py, out_dir='seed_out', metric_key='score',
        )
        self.assertEqual(r_empty['status'], 'incomplete')
        self.assertEqual(r_empty['exit_code'], 1)
        self.assertEqual(r_empty['seeds_completed'], [])

        # Missing requested metric or NaN metric MUST NOT count as completed.
        Path('emit_bad.py').write_text(
            "import json, sys; mode, out = sys.argv[1], sys.argv[2]\n"
            "if mode == 'missing': json.dump({'metrics': {'other': 0.5}}, open(out, 'w'))\n"
            "else: open(out, 'w').write('{\"metrics\": {\"score\": NaN}}')\n",
            encoding='utf-8',
        )
        r_miss = je.run_seeds_batch(
            'z_miss', ['7'], '"%s" emit_bad.py missing {summary_file}' % py,
            out_dir='seed_out', metric_key='score',
        )
        self.assertEqual(r_miss['status'], 'incomplete')
        self.assertEqual(r_miss['seeds_completed'], [])
        self.assertEqual(r_miss['per_seed'][0]['status'], 'missing_metric')

        r_nan = je.run_seeds_batch(
            'z_nan', ['7'], '"%s" emit_bad.py nan {summary_file}' % py,
            out_dir='seed_out', metric_key='score',
        )
        self.assertEqual(r_nan['status'], 'incomplete')
        self.assertEqual(r_nan['seeds_completed'], [])
        self.assertEqual(r_nan['per_seed'][0]['status'], 'invalid_evidence')

    def test_audit_bug2_paired_stats_pred_gt_vstar_and_duplicate_id_protection(self):
        # Real CVBench / V* format (vstar_preds container, gt + pred, no 'correct' field).
        put('vstar_base.json', {'vstar_preds': [
            {'id': 'v1', 'gt': 'A', 'pred': 'A', 'text': 'ans1'},
            {'id': 'v2', 'gt': 'B', 'pred': 'C', 'text': 'ans2'},
            {'id': 'v3', 'gt': 'D', 'pred': 'D', 'text': 'ans3'},
        ]})
        put('vstar_cand.json', {'vstar_preds': [
            {'id': 'v1', 'gt': 'A', 'pred': 'a', 'text': 'ans1'},
            {'id': 'v2', 'gt': 'B', 'pred': 'B', 'text': 'ans2'},
            {'id': 'v3', 'gt': 'D', 'pred': 'A', 'text': 'ans3'},
        ]})
        ps = brief_mod.paired_stats('vstar_cand.json', 'vstar_base.json', n_boot=300, seed=1)
        self.assertEqual(ps['scoring_mode'], 'pred_eq_gt')
        self.assertEqual(ps['n_paired'], 3)
        self.assertEqual(ps['mcnemar']['cand_only'], 1)
        self.assertEqual(ps['mcnemar']['base_only'], 1)
        self.assertAlmostEqual(ps['mcnemar']['exact_p_two_sided'], 1.0, places=5)

        # Duplicate IDs MUST NOT inflate n_paired or produce fake significance.
        put('dup_base.json', {'predictions': [{'id': 'q', 'correct': 0}]})
        put('dup_cand.json', {'predictions': [{'id': 'q', 'correct': 1}] * 12})
        ps_dup = brief_mod.paired_stats('dup_cand.json', 'dup_base.json')
        self.assertEqual(ps_dup.get('issue'), 'duplicate_sample_ids')
        self.assertEqual(ps_dup.get('duplicate_cand_rows'), 11)
        self.assertNotIn('mcnemar', ps_dup)

        # Opt-in dedupe_identical collapses exact repeats to 1 sample (p=1.0), still rejects conflicts.
        ps_dedup = brief_mod.paired_stats('dup_cand.json', 'dup_base.json', n_boot=200, dedupe_identical=True)
        self.assertEqual(ps_dedup['n_paired'], 1)
        self.assertAlmostEqual(ps_dedup['mcnemar']['exact_p_two_sided'], 1.0, places=5)
        self.assertEqual(ps_dedup['duplicate_cand_rows_collapsed'], 11)

        put('conflict_cand.json', {'predictions': [{'id': 'q', 'correct': 1}, {'id': 'q', 'correct': 0}]})
        ps_conf = brief_mod.paired_stats('conflict_cand.json', 'dup_base.json', dedupe_identical=True)
        self.assertEqual(ps_conf.get('issue'), 'conflicting_duplicate_ids')

        # Ground-truth mismatch between candidate and baseline MUST fail explicitly.
        put('gt_bad_cand.json', {'predictions': [{'id': 'q', 'gt': 'B', 'pred': 'B'}]})
        put('gt_bad_base.json', {'predictions': [{'id': 'q', 'gt': 'A', 'pred': 'A'}]})
        ps_gtm = brief_mod.paired_stats('gt_bad_cand.json', 'gt_bad_base.json')
        self.assertEqual(ps_gtm.get('issue'), 'gt_mismatch')

    def test_audit_bug3_pending_discovery_survives_active_job_and_receipt_turn(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial reasoning\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        strat.upsert_direction('.', 'D1', title='Old route', status='probing', probe_budget=1, set_active=True)
        write_ledger(exp_row('b0', 0.50, role='baseline'), exp_row('r1', 0.49, direction_id='D1'))
        put(w.CONTEXT, {'sid': 'sid-1', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment', 'successful_turns': 1})
        Path('.autoloop-session-id').write_text('sid-1\n', encoding='utf-8')
        put(w.LAST_RESULT, {
            'turn_id': 'prev', 'status': 'completed', 'summary': 'old route failed',
            'next_task': {'kind': 'discovery', 'objective': 'explore a new causal route'},
        })
        # Live parallel sibling + unrelated receipt -> busy turn defers discovery instead of dropping it.
        put('.lemvo-jobs.json', [{'job_id': 'j1', 'run_id': 'parallel', 'status': 'running', 'pid': os.getpid()}])
        put('.lemvo-receipts/a.json', {'run_id': 'r1', 'status': 'succeeded', 'consumed': False, 'metrics': {'acc': 0.48}})
        td_busy, p_busy, _ = self._prepare('busy')
        self.assertFalse(p_busy['explicit_discovery'])
        self.assertTrue(p_busy['discovery_deferred_by_active_job'])
        self._settle(td_busy, {'status': 'completed', 'summary': 'collected the unrelated job'})

        # Once the parallel job clears, deferred discovery opens cleanly and consumes exactly once.
        put('.lemvo-jobs.json', [])
        td_clear, p_clear, pr_clear = self._prepare('clear')
        self.assertTrue(p_clear['explicit_discovery'])
        self.assertEqual(p_clear['session_action'], 'fresh')
        self.assertEqual(p_clear['lens_mode'], 'discovery')
        self.assertEqual(p_clear['discovery_request_from_turn'], 'prev')
        self.assertIn('LENS DISCOVERY', pr_clear)
        self.assertIn('explore a new causal route', pr_clear)

        Path('.autoloop-session-id').write_text('sid-2\n', encoding='utf-8')
        self._settle(td_clear, {'status': 'completed', 'summary': 'Selected causal route'})
        td_after, p_after, _ = self._prepare('after-clear')
        self.assertFalse(p_after['explicit_discovery'])

    def test_audit_bug4_and_bug5_reflection_scrubs_suggestion_with_receipt_and_isolates_sibling_direction(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial reasoning\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        strat.upsert_direction('.', 'D1', title='Alpha tweak', status='probing', probe_budget=1, set_active=True)
        write_ledger(exp_row('b0', 0.50, role='baseline'), exp_row('r1', 0.49, direction_id='D1'))
        put(w.CONTEXT, {'sid': 'sid-1', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment', 'successful_turns': 1})
        Path('.autoloop-session-id').write_text('sid-1\n', encoding='utf-8')
        put(w.LAST_RESULT, {
            'turn_id': 't0', 'status': 'completed', 'summary': 'still tweaking alpha',
            'next_task': {'kind': 'experiment', 'objective': 'TUNE_OLD_ALPHA_025'},
        })
        put('.lemvo-receipts/a.json', {'run_id': 'r1', 'status': 'succeeded', 'consumed': False, 'metrics': {'acc': 0.49}})

        # Bug 4: de-anchored reflection with pending receipt MUST keep receipt AND scrub TUNE_OLD_ALPHA_025.
        td1, p1, pr1 = self._prepare('refl-rcpt')
        self.assertTrue(p1['deanchored_reflection'])
        self.assertIn('DELIVERED JOB RECEIPTS', pr1)
        self.assertNotIn('TUNE_OLD_ALPHA_025', pr1)
        Path('.autoloop-session-id').write_text('sid-2\n', encoding='utf-8')
        self._settle(td1, {'status': 'completed', 'summary': 'Reviewed D1 with fresh eyes'})

        # Bug 5: unrelated D2 experiment MUST NOT re-trigger reflection on unchanged D1.
        (Path('.lemvo-receipts/a.json')).unlink()
        write_ledger(
            exp_row('b0', 0.50, role='baseline'),
            exp_row('r1', 0.49, direction_id='D1'),
            exp_row('other_d2', 0.45, direction_id='D2', family_id='other'),
        )
        td2, p2, _ = self._prepare('refl-d2-isolated')
        self.assertFalse(p2['deanchored_reflection'])
        self.assertEqual(p2['branch_decision_digest'], p1['branch_decision_digest'])

    def test_audit_bug6_large_result_bounds_metric_keys_rejects_nan_and_checks_array_provenance(self):
        done_p = Path('runs/j1.done.json')
        put(done_p, {'run_id': 'j1', 'attempt_id': 'a1', 'status': 'completed', 'exit_code': 0})

        # 22,000 metric keys MUST compact to bounded summary (< 8 KiB), never 462 KB.
        res_many = Path('runs/many.json')
        put(res_many, {
            'run_id': 'j1', 'attempt_id': 'a1', 'status': 'completed',
            'metrics': {'value_%d' % i: i for i in range(22000)},
        })
        job_many = {
            'name': 'j1', 'run_id': 'j1', 'attempt_id': 'a1', 'pid': 999999,
            'started_epoch': time.time() - 10, 'done_file': str(done_p), 'result_file': str(res_many),
        }
        row_many = je.classify(job_many)
        self.assertEqual(row_many['status'], 'succeeded')
        self.assertLess(len(json.dumps(row_many, allow_nan=False)), 8192)
        self.assertLessEqual(len(row_many['metrics']), je.MAX_SUMMARY_METRIC_KEYS)
        self.assertGreater(row_many['result'].get('omitted_metric_keys_count', 0), 21000)

        # NaN metric (large OR small) MUST fail with non_finite_metric and emit valid strict JSON.
        res_nan = Path('runs/nan.json')
        res_nan.write_text(
            json.dumps({'run_id': 'j1', 'attempt_id': 'a1', 'status': 'completed',
                        'metrics': {'acc': float('nan')}, 'records': ['x' * 400000]}),
            encoding='utf-8',
        )
        job_nan = dict(job_many, result_file=str(res_nan))
        row_nan = je.classify(job_nan)
        self.assertEqual(row_nan['status'], 'failed')
        self.assertEqual(row_nan['result'].get('reason'), 'non_finite_metric')
        self.assertEqual(row_nan.get('metrics'), {})
        json.dumps(row_nan, allow_nan=False)

        # JSON array carrying wrong run_id / attempt_id MUST be marked stale.
        res_arr = Path('runs/arr_stale.json')
        put(res_arr, [{'id': 1, 'run_id': 'WRONG', 'attempt_id': 'OLD', 'correct': True}])
        job_arr = dict(job_many, result_file=str(res_arr))
        row_arr = je.classify(job_arr)
        self.assertEqual(row_arr['status'], 'stale')
        self.assertTrue(row_arr.get('unverified_exit'))

    # --- Second audit recheck regressions (all 4 newly uncovered edge cases) ---
    def test_recheck_multi_seed_validity_canonical_aliases_and_seed_summary(self):
        py = sys.executable
        Path('emit_payload.py').write_text(
            "import shutil, sys; shutil.copyfile('payload.json', sys.argv[1])\n",
            encoding='utf-8',
        )
        cmd = '"%s" -B emit_payload.py "{summary_file}"' % py

        # Failed payload despite rc=0 MUST fail, never report completed/mean.
        put('payload.json', {'status': 'failed', 'exit_code': 1, 'seed': 42, 'metrics': {'score': 0.88}})
        r_fail = je.run_seeds_batch('s_fail', ['42'], cmd, 'seed_out', 'score')
        self.assertEqual(r_fail['status'], 'failed')
        self.assertEqual(r_fail['seeds_completed'], [])
        self.assertIsNone(r_fail.get('metrics'))
        self.assertEqual(r_fail['per_seed'][0]['status'], 'failed')

        # Mismatched seed, mismatched attempt/run_id, and non-terminal status MUST be rejected.
        put('payload.json', {'seed': 999, 'metrics': {'score': 0.99}})
        r_ws = je.run_seeds_batch('s_ws', ['42'], cmd, 'seed_out', 'score')
        self.assertEqual(r_ws['status'], 'incomplete')
        self.assertEqual(r_ws['seeds_completed'], [])
        self.assertEqual(r_ws['per_seed'][0]['status'], 'seed_mismatch')

        put('payload.json', {'attempt_id': 'wrong', 'run_id': 'wrong', 'seed': 42, 'metrics': {'score': 0.89}})
        r_wa = je.run_seeds_batch('s_wa', ['42'], cmd, 'seed_out', 'score')
        self.assertEqual(r_wa['status'], 'incomplete')
        self.assertEqual(r_wa['per_seed'][0]['status'], 'identity_mismatch')

        put('payload.json', {'status': 'running', 'seed': 42})
        r_nt = je.run_seeds_batch('s_nt', ['42'], cmd, 'seed_out', None)
        self.assertEqual(r_nt['status'], 'incomplete')
        self.assertEqual(r_nt['per_seed'][0]['status'], 'non_terminal')

        # Explicitly requested metric past 32 keys MUST be preserved, not dropped by compaction.
        wide_m = {'diag_%d' % i: i for i in range(50)}
        wide_m['custom_nonprio_target'] = 0.95
        put('payload.json', {'seed': 42, 'metrics': wide_m})
        r_wide = je.run_seeds_batch('s_wide', ['42'], cmd, 'seed_out', 'custom_nonprio_target')
        self.assertEqual(r_wide['status'], 'completed')
        self.assertAlmostEqual(r_wide['metrics']['mean'], 0.95, places=5)

        # Canonical seed aliases ('42' and '042') MUST deduplicate to a single seed.
        r_alias = je.run_seeds_batch(
            's_alias', ['42', '042'],
            cmd.replace('summary_file', 'raw_file'), 'seed_out', 'diag_1',
        )
        self.assertEqual(r_alias['seeds_completed'], [42])
        self.assertEqual(r_alias['metrics']['n_seeds'], 1)
        self.assertEqual(r_alias.get('duplicate_seeds_ignored'), ['042'])

        # seed_summary MUST exclude failed records, flag duplicate valid canonical seeds, and allow legacy dicts.
        put('ss_ok.json', {'seed': 42, 'metrics': {'score': 0.70}, 'status': 'completed'})
        put('ss_bad.json', {'seed': 42, 'metrics': {'score': 0.99}, 'status': 'failed'})
        ss = brief_mod.seed_summary(['ss_ok.json', 'ss_bad.json'], 'score')
        self.assertEqual(ss['n_seeds'], 1)
        self.assertAlmostEqual(ss['mean'], 0.70, places=5)
        self.assertEqual(len(ss.get('excluded_entries') or []), 1)

        put('ss_dup.json', {'seed': '042', 'metrics': {'score': 0.72}, 'status': 'completed'})
        ss_dup = brief_mod.seed_summary(['ss_ok.json', 'ss_dup.json'], 'score')
        self.assertEqual(ss_dup.get('issue'), 'duplicate_seed_entries')
        self.assertEqual(ss_dup.get('duplicate_seeds'), [42])

        # Legacy files without status/seed remain accepted without requiring backfill.
        put('ss_leg1.json', {'metrics': {'score': 0.60}})
        put('ss_leg2.json', {'metrics': {'score': 0.80}})
        ss_leg = brief_mod.seed_summary(['ss_leg1.json', 'ss_leg2.json'], 'score')
        self.assertEqual(ss_leg['n_seeds'], 2)
        self.assertAlmostEqual(ss_leg['mean'], 0.70, places=5)

    def test_recheck_paired_stats_id_aliases_and_score_mode_gt_mismatch(self):
        # Asymmetric ID columns with duplicates MUST NOT fall back to positional pairing.
        put('pa.json', [{'id': 'q', 'correct': True}] * 12)
        put('pb.json', [{'sample_id': 'q', 'correct': False}] * 12)
        r_alias_dup = brief_mod.paired_stats('pa.json', 'pb.json')
        self.assertEqual(r_alias_dup.get('issue'), 'duplicate_sample_ids')
        self.assertNotIn('mcnemar', r_alias_dup)

        # Unique rows with different ID column names require explicit mapping (or allow_positional).
        put('ua.json', [{'id': 'q1', 'correct': True}, {'id': 'q2', 'correct': False}])
        put('ub.json', [{'sample_id': 'q1', 'correct': False}, {'sample_id': 'q2', 'correct': False}])
        r_mm = brief_mod.paired_stats('ua.json', 'ub.json')
        self.assertEqual(r_mm.get('issue'), 'id_key_mismatch')
        r_mapped = brief_mod.paired_stats('ua.json', 'ub.json', cand_id_key='id', base_id_key='sample_id', n_boot=200)
        self.assertEqual(r_mapped['n_paired'], 2)
        self.assertAlmostEqual(r_mapped['delta'], 0.5, places=5)

        # Ground-truth mismatch MUST fail even when direct score column ('correct') is present.
        put('ga.json', [{'id': 'q', 'gt': 'A', 'pred': 'A', 'correct': True}])
        put('gb.json', [{'id': 'q', 'gt': 'B', 'pred': 'A', 'correct': False}])
        r_gtm = brief_mod.paired_stats('ga.json', 'gb.json')
        self.assertEqual(r_gtm.get('issue'), 'gt_mismatch')

    def test_recheck_receipt_byte_bound_utf8_and_full_array_provenance(self):
        done_p = Path('runs/p.done.json')
        put(done_p, {'run_id': 'p', 'status': 'completed', 'exit_code': 0})
        job = {
            'name': 'p', 'run_id': 'p', 'pid': 999999,
            'started_epoch': time.time() - 10, 'done_file': str(done_p), 'result_file': 'runs/p.json',
        }

        # Middle element (index 8 of 17) with wrong run_id MUST be caught as stale.
        put('runs/p.json', [{'run_id': 'old' if i == 8 else 'p', 'id': i} for i in range(17)])
        r_mid = je.classify(job)
        self.assertEqual(r_mid['status'], 'stale')
        self.assertEqual(r_mid['result'].get('array_index'), 8)

        # Clean array with matching run_id stays succeeded.
        put('runs/p.json', [{'run_id': 'p', 'id': i} for i in range(20)])
        r_ok_arr = je.classify(job)
        self.assertEqual(r_ok_arr['status'], 'succeeded')

        # Sub-262KB JSON with bulky metrics.raw (165KB) MUST compact strictly < 8192 bytes on publish too.
        put('runs/p.json', {'metrics': {'score': 0.81, 'raw': ['data' * 60] * 680}})
        r_under = je.classify(job)
        self.assertEqual(r_under['status'], 'succeeded')
        self.assertAlmostEqual(r_under['metrics']['score'], 0.81, places=5)
        self.assertNotIn('raw', r_under['metrics'])
        self.assertLess(len(json.dumps(r_under, ensure_ascii=False, allow_nan=False).encode('utf-8')), 4096)
        je.publish([r_under], 'rcpt_under', [job])
        rcpt_files = list(Path('rcpt_under').glob('*.json'))
        self.assertEqual(len(rcpt_files), 1)
        self.assertLess(rcpt_files[0].stat().st_size, 4096)

        # Wide multi-byte UTF-8 CJK metrics MUST stay <= MAX_COMPACT_JSON_BYTES on publish.
        put('runs/p.json', {
            'metrics': {'诊断项%d' % i: '分' * 220 for i in range(44)},
            'predictions': ['d' * 320000],
        })
        r_zh = je.classify(job)
        self.assertEqual(r_zh['status'], 'succeeded')
        je.publish([r_zh], 'rcpt_zh', [job])
        zh_files = list(Path('rcpt_zh').glob('*.json'))
        self.assertEqual(len(zh_files), 1)
        self.assertLessEqual(zh_files[0].stat().st_size, je.MAX_COMPACT_JSON_BYTES)

        # Both sub-limit NaN and nested-predictions NaN MUST fail.
        for payload in (
            {'predictions': [{'id': i} for i in range(5000)], 'metrics': {'score': float('nan')}},
            {'metrics': {'score': float('nan')}},
        ):
            Path('runs/p.json').write_text(json.dumps(payload), encoding='utf-8')
            r_nan = je.classify(job)
            self.assertEqual(r_nan['status'], 'failed')
            self.assertEqual(r_nan['result'].get('reason'), 'non_finite_metric')

    def test_recheck_deferred_discovery_preserves_public_query(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial reasoning\n'
            'research_plan:\n  stage: exploration\n', encoding='utf-8')
        strat.upsert_direction('.', 'D1', title='Alpha sweep', status='probing', probe_budget=1, set_active=True)
        write_ledger(exp_row('b0', 0.75, role='baseline'), exp_row('r1', 0.70, direction_id='D1'))
        put(w.CONTEXT, {'sid': 'sid-old', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment', 'successful_turns': 1})
        Path('.autoloop-session-id').write_text('sid-old\n', encoding='utf-8')
        pq = 'multimodal representation distillation'
        obj = 'explore a new causal route'
        put(w.LAST_RESULT, {
            'turn_id': 'prev', 'status': 'completed', 'summary': 'choose new direction',
            'public_query': pq,
            'next_task': {'kind': 'discovery', 'objective': obj},
        })
        put('.lemvo-jobs.json', [{'job_id': 'j1', 'run_id': 'parallel', 'status': 'running', 'pid': os.getpid()}])
        put('.lemvo-receipts/a.json', {'run_id': 'r1', 'status': 'succeeded', 'consumed': False, 'metrics': {'acc': 0.70}})
        td_busy, p_busy, _ = self._prepare('busy-pq')
        self.assertFalse(p_busy['explicit_discovery'])
        self._settle(td_busy, {'status': 'completed', 'summary': 'collected unrelated job'})

        put('.lemvo-jobs.json', [])
        td_clear, p_clear, pr_clear = self._prepare('clear-pq')
        self.assertTrue(p_clear['explicit_discovery'])
        self.assertEqual(p_clear['session_action'], 'fresh')
        self.assertEqual(p_clear.get('discovery_public_query'), pq)
        self.assertIn(obj, pr_clear)
        self.assertIn(pq, pr_clear)
        self.assertIn('Public search query', pr_clear)

    def test_seed_batch_and_offline_replay_use_same_metric_before_compaction(self):
        Path('emit.py').write_text("import shutil, sys; shutil.copyfile('source.json', sys.argv[1])\n",
                                    encoding='utf-8')
        wide = {'extra_%d' % i: 'a' * 220 for i in range(50)}
        wide['custom_primary'] = 0.89
        for tag, source, key, target in (
                ('implicit', {'seed': 42, 'num_samples': 100, 'score': 0.89}, None, 'summary_file'),
                ('flat', wide, 'custom_primary', 'raw_file'),
                ('mixed', {'metrics': {'aux': 0.25}, 'score': 0.89}, 'score', 'summary_file')):
            with self.subTest(tag=tag):
                put('source.json', source)
                cmd = '"%s" -B emit.py "{%s}"' % (sys.executable, target)
                agg = je.run_seeds_batch(tag, ['42'], cmd, 'out', key)
                self.assertEqual(agg['status'], 'completed')
                self.assertEqual(agg['metric'], key or 'score')
                self.assertAlmostEqual(agg['metrics']['mean'], 0.89)
                row = agg['per_seed'][0]
                for path in ('source.json', row['summary_file'], 'out/%s-seed42.done.json' % tag):
                    self.assertAlmostEqual(brief_mod.seed_summary([path], key)['mean'], 0.89)
        self.assertIsNone(je._ev.seed_metric({'seed': 42, 'num_samples': 100})[1])

    def test_seed_batch_preserves_producer_failure_when_wrapper_exits_zero(self):
        Path('emit.py').write_text(
            "import shutil, sys\nshutil.copyfile('score.json', sys.argv[1])\n"
            "shutil.copyfile('marker.json', sys.argv[2])\n", encoding='utf-8')
        put('score.json', {'metrics': {'score': 0.89}})
        marker = {'status': 'failed', 'exit_code': 1, 'reason': 'late worker failure'}
        put('marker.json', marker)
        cmd = '"%s" -B emit.py "{summary_file}" "{done_file}"' % sys.executable
        agg = je.run_seeds_batch('late', ['42'], cmd, 'out', 'score')
        self.assertEqual(agg['status'], 'failed')
        self.assertEqual(agg['seeds_completed'], [])
        self.assertNotIn('metrics', agg)
        self.assertFalse(Path('out/late-seed42.summary.json').exists())
        saved = next(Path('out/.attempts').glob('*/late-seed42.done.json'))
        self.assertEqual(json.loads(saved.read_text(encoding='utf-8')), marker)

    def test_seed_family_keeps_named_method_separate_from_its_baseline(self):
        rows = [exp_row('vcd-seed42', .71, family_id='vcd', seed=42),
                exp_row('vcd-control', .51, family_id='vcd-baseline', seed=43),
                exp_row('no-vcd', .1, family_id='no-vcd', seed=44)]
        def summary(query):
            return brief_mod.seed_summary(ledger_rows=rows, seed_family=query)
        self.assertEqual(summary('VCD')['mean'], .71)
        self.assertEqual(summary('vcd*')['n_seeds'], 2)
        self.assertEqual(summary('vcd-seed')['n_seeds'], 1)
        rows[0]['status'] = 'failed'
        self.assertEqual(summary('vcd')['issue'], 'no_numeric_values')

    def _plateau(self, queued=False, kind='experiment'):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve spatial reasoning\nresearch_plan:\n  stage: exploration\n',
            encoding='utf-8')
        strat.upsert_direction('.', 'A', title='spatial reasoning', status='probing',
                               probe_budget=2, set_active=True)
        if queued:
            strat.upsert_direction('.', 'B', title='alternative', status='queued', entry_probe='test B')
        rows = [dict(exp_row('a%d' % i, .5 - .01 * i, direction_id='A', family_id='fam_a'),
                     tier='T2', outcome='DISCARD') for i in range(5)]
        write_ledger(*rows)
        put(w.LAST_RESULT, dict(turn_id='prev', status='completed', summary='scope known',
                                next_task=dict(kind=kind, objective='REASSESS_THIS', public_query='public words')))
        os.environ['LEMVO_SUPERVISOR_MOCK_JSON'] = json.dumps(dict(
            action='REASSIGN_ACTION', next_action='Compare alternative B', expected_deliverable='B comparison',
            rationale='Probe results are flat', target_constraint_id=''))
        return rows

    def test_discovery_owns_the_review_even_with_a_queued_direction(self):
        self._plateau(queued=True, kind='discovery')
        td, p, prompt = self._prepare('request')
        self.assertTrue(p['explicit_discovery'])
        self.assertFalse(p['supervisor_invoked'])
        self.assertIn('public words', prompt)
        self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', prompt)
        self._settle(td, rc=1)
        td, retry, _ = self._prepare('retry')
        self.assertTrue(retry['explicit_discovery'])
        self._settle(td, dict(status='completed', summary='tested alternative'))
        _, follow, text = self._prepare('after-discovery')
        self.assertFalse(follow['supervisor_invoked'] or follow['explicit_discovery'] or follow['deanchored_reflection'])
        self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', text)

    def test_same_direction_review_is_not_reassigned_after_settlement(self):
        self._plateau(queued=True)
        td, p, _ = self._prepare('escalate')
        self.assertTrue(p['supervisor_invoked'])
        self.assertIn('direction_pivot_review', w.load(td / 'supervisor-packet.json')['triggers'])
        self._settle(td, dict(status='completed', summary='prepared new comparison'))
        _, follow, text = self._prepare('continue')
        self.assertFalse(follow['supervisor_invoked'] or follow['deanchored_reflection'])
        self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', text)

    def test_repeat_measurements_are_delivered_without_forcing_fresh_each_seed(self):
        rows = self._plateau()
        td, p, _ = self._prepare('first')
        self.assertTrue(p['deanchored_reflection'])
        Path('.autoloop-session-id').write_text('session-A\n', encoding='utf8')
        self._settle(td, dict(status='completed', summary='test alternative',
                              next_task=dict(kind='experiment', objective='measure again')))
        rows.append(dict(exp_row('another_seed', .44, seed=42, direction_id='A'), outcome='DISCARD'))
        write_ledger(*rows)
        _, p2, text = self._prepare('next')
        self.assertEqual(p2['session_action'], 'resume')
        self.assertIn('another_seed', text)
        self.assertIn('LENS EVOLUTION', text)
        self.assertNotIn('DIRECTION FRONTIER & PIVOT CHECK', text)
        self.assertNotIn('REASSESS_THIS', text)
        self.assertFalse(p2['deanchored_reflection'])
        # A real change of premise / direction gets its own review.
        strat.upsert_direction('.', 'B', title='another premise', status='probing', probe_budget=1, set_active=True)
        write_ledger(*(rows + [dict(exp_row('other', .43, direction_id='B'), outcome='DISCARD')]))
        _, p3, text = self._prepare('other-branch')
        self.assertTrue(p3['deanchored_reflection'])
        self.assertNotIn('REASSESS_THIS', text)

    def test_discovery_does_not_suppress_a_real_job_alert(self):
        self._plateau(queued=True, kind='discovery')
        put('.lemvo-receipts/eta.json', dict(job_id='a0', run_id='a0', trigger='runtime-advisory',
                                             advisory_kind='severe_eta_deviation', status='running',
                                             event_key='a' * 64))
        td, p, _ = self._prepare('alert')
        self.assertTrue(p['supervisor_invoked'])
        self.assertIn('severe_eta_deviation', w.load(td / 'supervisor-packet.json')['triggers'])
        self.assertFalse(p['explicit_discovery'])


if __name__ == '__main__':
    unittest.main()
