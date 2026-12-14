"""CPU-only tests for Lemvo v3.1: InsightPro client, local card distiller, proactive ideation triggers, and deterministic idea-gate."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest


HERE = Path(__file__).resolve().parent
TPL_DIR = HERE.parent / 'skills/research-orchestrator/templates'
if not TPL_DIR.is_dir():
    TPL_DIR = HERE

STRATEGY_PATH = TPL_DIR / 'research-strategy.py'
WORK_UNIT_PATH = TPL_DIR / 'work-unit.py'
INSIGHTPRO_PATH = TPL_DIR / 'insightpro-client.py'
IDEA_GATE_PATH = TPL_DIR / 'idea-gate.py'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


strategy = _load(STRATEGY_PATH, 'lemvo_v31_strategy_mod')
work = _load(WORK_UNIT_PATH, 'lemvo_v31_work_mod')
insightpro = _load(INSIGHTPRO_PATH, 'lemvo_v31_insightpro_mod')
idea_gate = _load(IDEA_GATE_PATH, 'lemvo_v31_ideagate_mod')


class _MockInsightProHandler(BaseHTTPRequestHandler):
    routes = {}

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        handler = self.routes.get(('GET', path))
        if handler is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"ok":false,"error":"not found"}')
            return
        body = handler(self.path)
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        length = int(self.headers.get('Content-Length') or 0)
        payload = self.rfile.read(length) if length > 0 else b'{}'
        handler = self.routes.get(('POST', path))
        if handler is None:
            self.send_response(404)
            self.end_headers()
            return
        body = handler(json.loads(payload.decode('utf-8')))
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _start_mock_server(routes):
    class Handler(_MockInsightProHandler):
        pass
    Handler.routes = routes
    srv = HTTPServer(('127.0.0.1', 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, 'http://127.0.0.1:%d' % srv.server_port


class LemvoV31IdeationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._old_cwd = os.getcwd()
        self._saved_env = {
            k: os.environ.get(k)
            for k in (
                'INSIGHTPRO_API_BASE_URL',
                'LEMVO_DISABLE_PREFETCH_INSIGHTPRO',
                'LEMVO_IDEATION_MOCK_TOURNAMENT_JSON',
                'LEMVO_IDEA_CHECKPOINT_MODE',
                'LEMVO_IDEA_CADENCE_RUNS',
                'LEMVO_MESSAGE_KIND',
                'LEMVO_CURRENT_MESSAGE_PATH',
            )
        }
        os.environ['LEMVO_DISABLE_PREFETCH_INSIGHTPRO'] = '1'
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self._old_cwd)
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _valid_candidate_decision(self, decision='INCUBATE_T2_T3', tier='T3',
                                    operator_diff='Replace single-pass decoding logit penalty with two-stage crop-and-zoom visual re-encoding module',
                                    bottleneck_layer='input_view_or_crop',
                                    intervention_layer='multi_stage_architecture',
                                    stalled_layers=None, train_n=400, bench_n=2000,
                                    dose_override='', entry_ids=None, paper_ids=None, lit_files=None):
        sel = {
            'family_id': 'region_zoom_v1',
            'intervention_tier': tier,
            'challenged_assumption': 'Single full-frame forward pass retains small-object details accurately',
            'operator_diff': operator_diff,
            'intervention_layer': intervention_layer,
            'falsifiable_prediction': 'Two-stage region zoom improves CHAIR and small-object accuracy without hurting DocVQA',
            'failure_conditions': 'Fails if two-stage zoom drops DocVQA retention > 1% or fails on grounded swap pairs',
            'delta_vs_neighbor': {
                'closest_prior_work': 'ZoomVLM 2025 heuristic box cropping',
                'borrowed_mechanism': 'Adaptive entropy-triggered region re-encoding from InsightPro active vision card',
                'concrete_delta': 'Triggers high-res region crop only on visual-token entropy spikes to avoid global resolution cost',
                'prior_pitfall_avoided': 'Avoids blind logit contrast amplification that caused syntax hallucination drift',
            },
            'minimum_viable_dose': {
                'is_training': train_n is not None,
                'train_examples_min': train_n,
                'benchmark_eval_size': bench_n,
                'eval_units_min': 500,
                'rationale': 'Minimum 400 diverse training examples and 500 eval queries exceed 2x CI noise band',
            },
        }
        if dose_override:
            sel['minimum_viable_dose']['dose_override_reason'] = dose_override
        return {
            'decision': decision,
            'summary': 'Selected cross-domain region zoom mechanism targeting visual input bottleneck instead of scalar sweep.',
            'bottleneck_diagnosis': {
                'bottleneck_layer': bottleneck_layer,
                'evidence': 'CHAIR improves +0.04 while visual swap invariance drops -0.05 under logit decoding sweeps.',
                'stalled_unaligned_layers': stalled_layers if stalled_layers is not None else ['decoding_distribution_calibration'],
            },
            'candidates_evaluated': [
                {'family_id': 'region_zoom_v1', 'intervention_tier': tier, 'intervention_layer': intervention_layer},
                {'family_id': 'rep_align_t2', 'intervention_tier': 'T2', 'intervention_layer': 'internal_representation_or_attention'},
            ],
            'selected_candidate': sel,
            'evidence_refs': {
                'insightpro_entry_ids': entry_ids if entry_ids is not None else ['cv-I42'],
                'insightpro_paper_ids': paper_ids if paper_ids is not None else ['9001'],
                'literature_files': lit_files if lit_files is not None else [],
            },
        }

    def test_insightpro_client_ledger_snapshots_collide_and_offline_error(self):
        routes = {
            ('GET', '/api/v1/domains/search'): lambda _p: {
                'ok': True,
                'data': [{'id': 'cv-grounding', 'name': 'Visual Grounding', 'counts': {'problems': 12, 'insights': 20, 'papers': 55}}],
            },
            ('GET', '/api/v1/search/semantic'): lambda _p: {
                'ok': True,
                'data': [
                    {'id': 'nlp-I1', 'kind': 'insight', 'unit': 'nlp-decoding', 'statement': 'Same-domain logit penalty', 'supporting_papers': [100]},
                    {'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'statement': 'Crop-and-zoom foveal re-encoding', 'supporting_papers': [9001]},
                ],
            },
            ('GET', '/api/v1/search'): lambda _p: {
                'ok': True,
                'data': [
                    {'id': 'bio-I7', 'kind': 'insight', 'unit': 'microscopy-zoom', 'statement': 'Coarse-to-fine tile gating', 'supporting_papers': [9002]},
                ],
            },
            ('GET', '/api/v1/entries/cv-I42'): lambda _p: {
                'ok': True,
                'data': {'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'statement': 'Foveal zoom mechanism', 'supporting_papers': [9001]},
            },
            ('POST', '/api/v1/papers/batch'): lambda body: {
                'ok': True,
                'data': {'papers': [{'id': pid, 'paper_id': pid, 'arxiv': '2501.01234', 'title': 'Active Foveal Zoom', 'venue': 'ICLR', 'year': 2025} for pid in body.get('ids', [])]},
            },
        }
        srv, base_url = _start_mock_server(routes)
        try:
            client = insightpro.InsightProClient(base_url=base_url, root=self.root, retries=0)
            doms = client.domains('grounding')
            self.assertEqual(doms['data'][0]['id'], 'cv-grounding')
            col = client.collide('hallucination vs swap invariance', exclude_domains=('nlp-decoding',), limit=5)
            returned_ids = [r['id'] for r in col['data']]
            self.assertNotIn('nlp-I1', returned_ids)
            self.assertIn('cv-I42', returned_ids)
            self.assertIn('bio-I7', returned_ids)
            ent = client.entry('cv-I42')
            self.assertEqual(ent['data']['id'], 'cv-I42')
            paps = client.papers_batch([9001])
            self.assertEqual(paps['data']['papers'][0]['arxiv'], '2501.01234')
            self.assertIn('Active Foveal Zoom', insightpro._format_human('papers', paps))

            # CLI flags work both before and after subcommand without resetting --root
            cli_root_a = self.root / 'cli_before'
            cli_root_b = self.root / 'cli_after'
            self.assertEqual(insightpro.main(['--root', str(cli_root_a), '--base-url', base_url, 'entry', 'cv-I42']), 0)
            self.assertEqual(insightpro.main(['domains', '--q', 'grounding', '--root', str(cli_root_b), '--base-url', base_url]), 0)
            self.assertTrue((cli_root_a / '.lemvo-evidence/ledger.jsonl').is_file())
            self.assertTrue((cli_root_b / '.lemvo-evidence/ledger.jsonl').is_file())

            # Second identical entry call uses cache hit and preserves SHA-256 snapshot
            _ = client.entry('cv-I42')
            ledger = idea_gate._load_verified_ledger(self.root)
            self.assertTrue(ledger['ledger_exists'])
            self.assertEqual(ledger['sha_mismatches'], [])
            self.assertIn('cv-I42', ledger['verified_entry_ids'])
            self.assertIn('9001', ledger['verified_paper_ids'])
            self.assertIn('2501.01234', ledger['verified_arxiv_ids'])
        finally:
            srv.shutdown()
            srv.server_close()

        # Verify unreachable port logs honest error to ledger
        bad_client = insightpro.InsightProClient(base_url='http://127.0.0.1:1', root=self.root, timeout=2, retries=0, use_cache=False)
        with self.assertRaises(insightpro.InsightProError):
            bad_client.stats()
        ledger2 = idea_gate._load_verified_ledger(self.root)
        self.assertTrue(len(ledger2['api_errors']) >= 1)

    def test_idea_gate_checks_ledger_t1_reskin_layer_dose_and_paper_matrix(self):
        routes = {
            ('GET', '/api/v1/entries/cv-I42'): lambda _p: {
                'ok': True,
                'data': {'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'statement': 'Foveal zoom', 'supporting_papers': [9001]},
            },
            ('POST', '/api/v1/papers/batch'): lambda body: {
                'ok': True,
                'data': {'papers': [{'id': pid, 'paper_id': pid, 'arxiv': '2501.01234', 'title': 'Zoom'} for pid in body.get('ids', [])]},
            },
        }
        srv, base_url = _start_mock_server(routes)
        try:
            client = insightpro.InsightProClient(base_url=base_url, root=self.root, retries=0)
            client.entry('cv-I42')
            client.papers_batch([9001])
        finally:
            srv.shutdown()
            srv.server_close()

        # 1. Valid T3 candidate passes
        p_valid = self.root / 'valid.json'
        p_valid.write_text(json.dumps(self._valid_candidate_decision()), encoding='utf-8')
        res_ok = idea_gate.verify_idea_decision(p_valid, root=self.root, mode='hard_pivot', t1_locked=True)
        self.assertTrue(res_ok['ok'], res_ok['errors'])

        # 2. Forged entry_id fails
        forged = self._valid_candidate_decision(entry_ids=['forged-I999'])
        p_forged = self.root / 'forged.json'
        p_forged.write_text(json.dumps(forged), encoding='utf-8')
        res_forged = idea_gate.verify_idea_decision(p_forged, root=self.root, mode='idea_checkpoint')
        self.assertFalse(res_forged['ok'])
        self.assertTrue(any('forged-I999' in e for e in res_forged['errors']))

        # 3. Reskinned T1 scalar tweak fails under strict_legacy, allowed in open-research default
        reskin = self._valid_candidate_decision(
            operator_diff='Adjust lr=1e-5, alpha=0.35 and decoding threshold=0.6 across epochs'
        )
        p_reskin = self.root / 'reskin.json'
        p_reskin.write_text(json.dumps(reskin), encoding='utf-8')
        res_reskin_open = idea_gate.verify_idea_decision(p_reskin, root=self.root, mode='idea_checkpoint')
        self.assertTrue(res_reskin_open['ok'], res_reskin_open['errors'])
        self.assertTrue(any('reskinned' in w.lower() or 'scalar hyperparameter' in w.lower() for w in res_reskin_open['warnings']))
        res_reskin = idea_gate.verify_idea_decision(p_reskin, root=self.root, mode='idea_checkpoint', strict_legacy=True)
        self.assertFalse(res_reskin['ok'])
        self.assertTrue(any('reskinned' in e.lower() or 'scalar hyperparameter' in e.lower() for e in res_reskin['errors']))

        # 4. Prompt wrapper on visual input bottleneck fails under strict_legacy
        prompt_wrap = self._valid_candidate_decision(
            operator_diff='Add prompt template for self-verify chain-of-thought reflection before answering',
            bottleneck_layer='input_view_or_crop',
            intervention_layer='decoding_distribution_calibration',
        )
        p_pw = self.root / 'pw.json'
        p_pw.write_text(json.dumps(prompt_wrap), encoding='utf-8')
        res_pw = idea_gate.verify_idea_decision(p_pw, root=self.root, mode='idea_checkpoint', strict_legacy=True)
        self.assertFalse(res_pw['ok'])

        # 5. Stalled unaligned layer repeat fails under strict_legacy
        bad_layer = self._valid_candidate_decision(
            intervention_layer='decoding_distribution_calibration',
            stalled_layers=['decoding_distribution_calibration'],
        )
        p_bl = self.root / 'bl.json'
        p_bl.write_text(json.dumps(bad_layer), encoding='utf-8')
        res_bl = idea_gate.verify_idea_decision(p_bl, root=self.root, mode='idea_checkpoint', strict_legacy=True)
        self.assertFalse(res_bl['ok'])
        self.assertTrue(any('Bottleneck-layer mismatch' in e for e in res_bl['errors']))

        # 6. Micro-dose training mismatch fails without override under strict_legacy, passes with override
        micro = self._valid_candidate_decision(train_n=100, bench_n=2000)
        p_micro = self.root / 'micro.json'
        p_micro.write_text(json.dumps(micro), encoding='utf-8')
        res_micro = idea_gate.verify_idea_decision(p_micro, root=self.root, mode='idea_checkpoint', strict_legacy=True)
        self.assertFalse(res_micro['ok'])
        self.assertTrue(any('Micro-dose' in e for e in res_micro['errors']))
        micro['selected_candidate']['minimum_viable_dose']['dose_override_reason'] = (
            'Paired preference batch contains 100 high-signal counterfactual pairs = 10x compute density'
        )
        p_micro.write_text(json.dumps(micro), encoding='utf-8')
        self.assertTrue(idea_gate.verify_idea_decision(p_micro, root=self.root, mode='idea_checkpoint', strict_legacy=True)['ok'])

        # 7. hard_pivot without T3 candidate or with EXPLOIT_BOUNDED fails under strict_legacy
        no_t3 = self._valid_candidate_decision(tier='T2')
        no_t3['candidates_evaluated'] = [
            {'family_id': 'a', 'intervention_tier': 'T2', 'intervention_layer': 'multi_stage_architecture'},
            {'family_id': 'b', 'intervention_tier': 'T2', 'intervention_layer': 'internal_representation_or_attention'},
        ]
        p_not3 = self.root / 'not3.json'
        p_not3.write_text(json.dumps(no_t3), encoding='utf-8')
        res_not3 = idea_gate.verify_idea_decision(p_not3, root=self.root, mode='hard_pivot', t1_locked=True, strict_legacy=True)
        self.assertFalse(res_not3['ok'])

        exp_bounded = {'decision': 'EXPLOIT_BOUNDED', 'summary': 'Try another minor hyperparameter tweak on stalled branch'}
        p_eb = self.root / 'eb.json'
        p_eb.write_text(json.dumps(exp_bounded), encoding='utf-8')
        self.assertFalse(idea_gate.verify_idea_decision(p_eb, root=self.root, mode='hard_pivot', t1_locked=True, strict_legacy=True)['ok'])

        # 8. Paper matrix requires paper/EVIDENCE_MATRIX.md
        pm_doc = {
            'decision': 'ENTER_PAPER_MATRIX',
            'summary': 'Promote verified dg-tkd-only winner into multi-backbone and multi-benchmark paper evidence matrix.',
            'paper_matrix': {
                'winning_comparator_runs': ['dg-tkd-only'],
                'second_backbone_plan': 'Evaluate identically on ConvNeXt-Base and ViT-B/16 checkpoints',
                'cross_benchmarks_plan': ['PACS-4domain', 'VLCS-4domain', 'OfficeHome'],
                'sota_baselines_from_cards': ['ERM+SAM', 'CLIP-Adapter-DG'],
                'ablation_plan': ['w/o teacher gating', 'w/o cross-domain temperature calibration'],
            },
            'evidence_refs': {'insightpro_entry_ids': ['cv-I42'], 'insightpro_paper_ids': ['9001']},
        }
        p_pm = self.root / 'pm.json'
        p_pm.write_text(json.dumps(pm_doc), encoding='utf-8')
        self.assertFalse(idea_gate.verify_idea_decision(p_pm, root=self.root, mode='paper_matrix')['ok'])
        (self.root / 'paper').mkdir(exist_ok=True)
        (self.root / 'paper/EVIDENCE_MATRIX.md').write_text(
            '# Evidence Matrix\n\n| Run | Score | Notes |\n| dg-tkd-only | 51.13 | Verified baseline comparison |\n' + ('| col | val | ok |\n' * 8),
            encoding='utf-8',
        )
        # Missing experiments log cannot validate winning_comparator_runs; adding real completed winner passes
        self.assertFalse(idea_gate.verify_idea_decision(p_pm, root=self.root, mode='paper_matrix')['ok'])
        (self.root / 'logs').mkdir(exist_ok=True)
        (self.root / 'logs/experiments.jsonl').write_text(
            json.dumps({'exp_id': 'dg-tkd-only', 'family_id': 'dg', 'intervention_tier': 'T2', 'metric': 51.13, 'baseline_metric': 50, 'status': 'completed', 'charter_target_met': True}) + '\n',
            encoding='utf-8',
        )
        self.assertTrue(idea_gate.verify_idea_decision(p_pm, root=self.root, mode='paper_matrix')['ok'])

        # 9. Tampered snapshot SHA fails integrity check even for valid file
        for snap in (self.root / '.lemvo-evidence/snapshots').glob('*.json'):
            snap.write_text('{"ok":true,"data":{}}', encoding='utf-8')
        res_tamper = idea_gate.verify_idea_decision(p_valid, root=self.root, mode='idea_checkpoint')
        self.assertFalse(res_tamper['ok'])
        self.assertTrue(any('sha256 mismatch' in e for e in res_tamper['errors']))

    def test_v31_advisory_no_reset_cadence_tension_t1_lock_two_stage_settle_and_paper_matrix(self):
        (self.root / 'logs').mkdir()
        Path('CHARTER.md').write_text('# Charter\nPrimary metric: accuracy_all (maximize)\nNoise band: 0.01\n', encoding='utf-8')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Improve fine-grained visual grounding accuracy\n'
            'prep:\n  next_min_probe: Run another alpha=0.25 tweak\n'
            'HISTORICAL_TUNING_ANCHOR_MARKER: do_not_load_in_ideation_turn\n',
            encoding='utf-8',
        )
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        # Opt into gate + tournament explicitly to exercise the strict gate flow
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({
                'macro_review_threshold': 3,
                'noise_band': 0.05,
                'idea_cadence_logical_runs': 4,
                'idea_checkpoint_mode': 'gate',
                'ideation_tournament_enabled': True,
            }),
            encoding='utf-8',
        )

        # Populate baseline + 4 logical non-T0 T1 runs with tension anomaly (accuracy up, retention down)
        rows = [
            {'exp_id': 'base_0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.60, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.80}, 'outcome': 'baseline'},
            {'exp_id': 'dec_t1_a', 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.605, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.79}, 'outcome': 'NULL'},
            {'exp_id': 'dec_t1_a-seed2', 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.604, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.795}, 'outcome': 'NULL'},
            {'exp_id': 'dec_t1_b', 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.606, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.785}, 'outcome': 'NULL'},
            {'exp_id': 'dec_t1_c', 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.625, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.72}, 'retention_delta': -0.08, 'outcome': 'KEEP_UNVERIFIED'},
            {'exp_id': 'dec_t1_d', 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.601, 'metric_name': 'accuracy', 'metrics': {'docvqa_accuracy': 0.79}, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        # A. mark_macro_review(advisory_only=True) MUST NOT reset v3.1 ideation checkpoint counter!
        strategy.mark_macro_review(self.root, 't_adv_only', exp_count=6, advisory_only=True)
        snap0 = strategy.analyze(self.root)
        self.assertEqual(snap0['last_idea_checkpoint_exp_count'], 0)
        self.assertTrue(snap0['idea_cadence_armed'])
        self.assertTrue(snap0['t1_quota_gate_armed'])
        self.assertTrue(snap0['tension_anomaly_armed'])

        # B. prepare() enters hard_pivot with tournament mock + stripped history + .lemvo-cards.jsonl
        mock_tourn = {
            'recommended_candidates': [
                {'family_id': 'region_zoom_v1', 'intervention_tier': 'T3', 'intervention_layer': 'multi_stage_architecture'}
            ],
            'recommended_insightpro_queries': ['collide --anomaly "accuracy up retention down" --exclude-domain nlp-decoding'],
            'rejected_conservative_traps': ['scalar alpha/temp sweep in dec_t1'],
            'rationale': 'Physical visual crop directly targets lost fine details instead of logit penalty.',
        }
        os.environ['LEMVO_IDEATION_MOCK_TOURNAMENT_JSON'] = json.dumps(mock_tourn)
        td1 = Path('turns/t_hp_1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out.md', 'codex')
        self.assertTrue(plan1['ideation_checkpoint_triggered'])
        self.assertEqual(plan1['ideation_mode'], 'hard_pivot')
        self.assertTrue(plan1['t1_locked'])
        self.assertTrue(plan1['ideation_tournament_invoked'])
        self.assertEqual(plan1['session_action'], 'fresh')
        prompt1 = (td1 / 'out.md').read_text(encoding='utf-8')
        self.assertIn('HARD_PIVOT_IDEATION_CHECKPOINT', prompt1)
        self.assertIn('DISTILLED EMPIRICAL & ANOMALY CARDS', prompt1)
        self.assertIn('DUAL-EXPLORER (G02 vs G03/G05 T3)', prompt1)
        self.assertIn('insightpro-client.py', prompt1)
        self.assertIn('idea-gate.py verify', prompt1)
        self.assertNotIn('HISTORICAL_TUNING_ANCHOR_MARKER', prompt1)
        self.assertTrue((self.root / '.lemvo-cards.jsonl').is_file())
        self.assertTrue((self.root / '.lemvo-ideation-tournaments.jsonl').is_file())

        # C. Stage-1 failure: settle WITHOUT idea-decision.json does NOT crash and arms IDEA_GATE_REJECTION
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td1, 'completed', 'Forgot idea-decision.json')
        res1 = work.settle(td1, 0)
        self.assertEqual(res1['status'], 'completed')
        self.assertFalse(res1['idea_gate']['ok'])
        snap_after_fail = strategy.analyze(self.root)
        self.assertTrue(snap_after_fail['idea_gate_rejection_armed'])
        self.assertEqual(snap_after_fail['last_idea_checkpoint_exp_count'], 0)

        # D. Next turn receives IDEA_GATE_REJECTION, records valid API evidence + idea-decision.json -> clears!
        td2 = Path('turns/t_hp_2')
        td2.mkdir(parents=True)
        plan2 = work.prepare(td2, 'inp.md', td2 / 'out.md', 'codex')
        self.assertTrue(plan2['ideation_checkpoint_triggered'])
        self.assertTrue(plan2['idea_gate_retry'])
        prompt2 = (td2 / 'out.md').read_text(encoding='utf-8')
        self.assertIn('IDEA_GATE_REJECTION (retry 1/2', prompt2)

        routes = {
            ('GET', '/api/v1/entries/cv-I42'): lambda _p: {
                'ok': True, 'data': {'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'supporting_papers': [9001]},
            },
            ('POST', '/api/v1/papers/batch'): lambda body: {
                'ok': True, 'data': {'papers': [{'id': pid, 'paper_id': pid, 'arxiv': '2501.01234', 'title': 'Zoom'} for pid in body.get('ids', [])]},
            },
        }
        srv, base_url = _start_mock_server(routes)
        try:
            ip_cli = insightpro.InsightProClient(base_url=base_url, root=self.root, retries=0)
            ip_cli.entry('cv-I42')
            ip_cli.papers_batch([9001])
        finally:
            srv.shutdown()
            srv.server_close()

        (td2 / 'idea-decision.json').write_text(
            json.dumps(self._valid_candidate_decision(paper_ids=[])), encoding='utf-8'
        )
        (td2 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td2, 'completed', 'Verified T3 region zoom blueprint')
        res2 = work.settle(td2, 0)
        self.assertTrue(res2['idea_gate']['ok'], res2['idea_gate'])
        self.assertTrue((self.root / '.lemvo-active-blueprint.json').is_file())
        snap_after_pass = strategy.analyze(self.root)
        self.assertFalse(snap_after_pass['idea_gate_rejection_armed'])
        self.assertFalse(snap_after_pass['idea_cadence_armed'])
        self.assertFalse(snap_after_pass['t1_quota_gate_armed'])
        self.assertFalse(snap_after_pass['tension_anomaly_armed'])

        # E. Verify Paper Matrix checkpoint triggers once CHARTER_TARGET_MET exists
        with (self.root / 'logs/experiments.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({
                'exp_id': 'region_zoom_v1_eval',
                'baseline_metric': 0.60,
                'family_id': 'region_zoom_v1',
                'intervention_tier': 'T3',
                'metric': 0.85,
                'outcome': 'CHARTER_TARGET_MET (verified paired improvement +0.25 over anchor)',
            }) + '\n')
        td3 = Path('turns/t_pm_3')
        td3.mkdir(parents=True)
        plan3 = work.prepare(td3, 'inp.md', td3 / 'out.md', 'codex')
        self.assertTrue(plan3['ideation_checkpoint_triggered'])
        self.assertEqual(plan3['ideation_mode'], 'paper_matrix')
        self.assertIn('PAPER_MATRIX_CHECKPOINT', (td3 / 'out.md').read_text(encoding='utf-8'))

        # Settle paper matrix cleanly
        (self.root / 'paper').mkdir(exist_ok=True)
        (self.root / 'paper/EVIDENCE_MATRIX.md').write_text(
            '# Paper Evidence Matrix\n\n| Run | Delta | Status |\n| region_zoom_v1_eval | +0.25 | CHARTER_TARGET_MET |\n' + ('| M | R | ok |\n' * 10),
            encoding='utf-8',
        )
        (td3 / 'idea-decision.json').write_text(json.dumps({
            'decision': 'ENTER_PAPER_MATRIX',
            'summary': 'Transition validated winner into multi-backbone and multi-benchmark matrix.',
            'paper_matrix': {
                'winning_comparator_runs': ['region_zoom_v1_eval'],
                'second_backbone_plan': 'Evaluate on second 7B+ VLM backbone with matched seed contract',
                'cross_benchmarks_plan': ['POPE', 'CHAIR', 'DocVQA'],
                'sota_baselines_from_cards': ['VCD', 'OPERA'],
                'ablation_plan': ['w/o entropy trigger', 'w/o foveal zoom crop'],
            },
            'evidence_refs': {'insightpro_entry_ids': ['cv-I42']},
        }), encoding='utf-8')
        (td3 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        work.report(td3, 'completed', 'Prepared full paper matrix')
        res3 = work.settle(td3, 0)
        self.assertTrue(res3['idea_gate']['ok'])
        snap_final = strategy.analyze(self.root)
        self.assertFalse(snap_final['paper_matrix_armed'])

    def test_incubation_budget_suppresses_cadence_and_rejection_auto_releases_after_two_retries(self):
        (self.root / 'logs').mkdir()
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'idea_cadence_logical_runs': 4}), encoding='utf-8'
        )
        rows = [{'exp_id': 'b0', 'family_id': 'base', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'}]
        rows += [{'exp_id': 'exp_k_%d' % i, 'family_id': 'latent_t3', 'intervention_tier': 'T2', 'metric': 0.51, 'outcome': 'NULL'} for i in range(4)]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        # Protect explore slot via incubation budget -> idea_cadence_armed stays False
        strategy._write_portfolio(self.root, {
            'slots': {'explore': {'family_id': 'latent_t3', 'tier': 'T3', 'incubation_budget': 5}}
        }) if hasattr(strategy, '_write_portfolio') else None
        Path('.lemvo-portfolio.json').write_text(json.dumps({
            'schema': 'lemvo-portfolio',
            'slots': {
                'explore': {
                    'family_id': 'latent_t3',
                    'tier': 'T3',
                    'incubation_budget': 5,
                    'hypothesis': 'Structural representation alignment',
                }
            },
        }), encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertTrue(snap['explore_incubating'])
        self.assertFalse(snap['idea_cadence_armed'])

        # Two consecutive gate rejections stay armed; third auto-releases to avoid deadlock
        strategy.record_idea_gate_rejection(self.root, 't1', ['err1'])
        self.assertTrue(strategy.analyze(self.root)['idea_gate_rejection_armed'])
        strategy.record_idea_gate_rejection(self.root, 't2', ['err2'])
        self.assertTrue(strategy.analyze(self.root)['idea_gate_rejection_armed'])
        strategy.record_idea_gate_rejection(self.root, 't3', ['err3'])
        self.assertFalse(strategy.analyze(self.root)['idea_gate_rejection_armed'])

    def test_v311_blueprint_auto_dispatch_without_worker_next_task_and_causal_diagnose(self):
        (self.root / 'logs').mkdir()
        (self.root / 'literature').mkdir()
        (self.root / 'literature/local-zoom.md').write_text(
            '# Two-stage Foveal Crop\nUse high-resolution crop re-encoding on uncertain regions instead of decoding alpha scaling.\n',
            encoding='utf-8',
        )
        Path('CHARTER.md').write_text('# Charter\nPrimary metric: accuracy (maximize)\nNoise band: 0.02\n', encoding='utf-8')
        Path('research-state.yaml').write_text('prep:\n  next_min_probe: Run another alpha=0.25 tweak\n', encoding='utf-8')
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'idea_cadence_logical_runs': 4, 'noise_band': 0.02, 'idea_checkpoint_mode': 'gate'}), encoding='utf-8',
        )
        rows = [{'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.60, 'outcome': 'baseline'}]
        rows += [{'exp_id': 'dec_k_%d' % i, 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.60, 'outcome': 'NULL'} for i in range(4)]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

        td_hp = Path('turns/t_bp_hp')
        td_hp.mkdir(parents=True)
        self.assertEqual(work.prepare(td_hp, 'inp.md', td_hp / 'out.md', 'codex')['ideation_mode'], 'hard_pivot')
        dec = self._valid_candidate_decision(entry_ids=[], paper_ids=[], lit_files=['literature/local-zoom.md'])
        (td_hp / 'idea-decision.json').write_text(json.dumps(dec), encoding='utf-8')
        (td_hp / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        # Worker intentionally omits next_task; stale research-state.yaml still says alpha=0.25!
        work.report(td_hp, 'completed', 'Selected region_zoom_v1 blueprint via local note')
        res_hp = work.settle(td_hp, 0)
        self.assertTrue(res_hp['idea_gate']['ok'], res_hp['idea_gate'])
        bp = work.load(Path('.lemvo-active-blueprint.json'))
        self.assertEqual(bp['status'], 'pending_execution')

        td_next = Path('turns/t_bp_exec')
        td_next.mkdir(parents=True)
        plan_next = work.prepare(td_next, 'inp.md', td_next / 'out.md', 'codex')
        unit_next = work.load(td_next / 'work-unit.json')
        self.assertTrue(plan_next['blueprint_in_context'])
        self.assertEqual(plan_next['blueprint_dispatched_turn_id'], 't_bp_hp')
        self.assertNotIn('alpha=0.25', unit_next['objective'])
        self.assertIn('region_zoom_v1', unit_next['objective'])
        self.assertTrue(unit_next['objective_source'].startswith('active-blueprint:'))
        self.assertIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', (td_next / 'out.md').read_text(encoding='utf-8'))

        # Settling execution turn transitions blueprint status to executed once real metrics are observed
        (td_next / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_next / 'metrics.json').write_text(json.dumps([{'name': 'accuracy', 'value': 0.85}]), encoding='utf-8')
        work.report(td_next, 'completed', 'Executed region_zoom_v1', next_objective='Run matched follow-up', next_kind='experiment', metrics_file=td_next / 'metrics.json')
        work.settle(td_next, 0)
        self.assertEqual(work.load(Path('.lemvo-active-blueprint.json'))['status'], 'executed')

        # CAUSAL_DIAGNOSE also writes pending blueprint & overrides stale research-state.yaml
        diag_bp = work._blueprint_payload('t_diag_1', 'CAUSAL_DIAGNOSE', {
            'summary': 'Check early trigger latency hypothesis',
            'discriminating_prediction': 'Compare early token trigger vs original 12-token-late trigger on identical dev500 subset',
        })
        work.atomic(Path('.lemvo-active-blueprint.json'), diag_bp)
        work.atomic(Path('.lemvo-last-work-result.json'), {'turn_id': 't_diag_1', 'status': 'completed', 'summary': 'Diag selected'})
        td_dexec = Path('turns/t_diag_exec')
        td_dexec.mkdir(parents=True)
        work.prepare(td_dexec, 'inp.md', td_dexec / 'out.md', 'codex')
        self.assertIn('Compare early token trigger', work.load(td_dexec / 'work-unit.json')['objective'])

    def test_v311_seed_dedup_collapse_latency_and_charter_pass_hygiene(self):
        (self.root / 'logs').mkdir()
        Path('.lemvo-strategy-policy.json').write_text(
            json.dumps({'noise_band': 0.02, 'idea_cadence_logical_runs': 4, 'idea_checkpoint_mode': 'gate'}), encoding='utf-8',
        )
        # 1. Four seeds of ONE T1 method must count as 1 logical attempt, NOT 4 T1 churn runs
        seed_rows = [{'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.80, 'metrics': {'latency_ms': 40.0}, 'outcome': 'baseline'}]
        seed_rows += [{'exp_id': 'alpha_sweep-seed%d' % s, 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.79, 'outcome': 'NULL'} for s in (1, 2, 3, 4)]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in seed_rows) + '\n', encoding='utf-8')
        snap_seeds = strategy.analyze(self.root)
        self.assertEqual(snap_seeds['non_t0_logical_since_checkpoint'], 1)
        self.assertEqual(snap_seeds['t1_window_count'], 1)
        self.assertFalse(snap_seeds['t1_quota_gate_armed'])

        # 2. Primary collapse (0.80 -> 0.26) triggers tension_anomaly_armed
        collapse_rows = [
            {'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.80, 'outcome': 'baseline'},
            {'exp_id': 'bad_drop', 'family_id': 'dec', 'intervention_tier': 'T2', 'metric': 0.26, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in collapse_rows) + '\n', encoding='utf-8')
        snap_col = strategy.analyze(self.root)
        self.assertTrue(snap_col['tension_anomaly_armed'])
        self.assertEqual(snap_col['tension_anomalies'][0]['kind'], 'primary_collapse')

        # 3. Accuracy up + latency blowup (40ms -> 900ms) triggers tension_anomaly_armed
        lat_rows = [
            {'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.60, 'metrics': {'latency_ms': 40.0}, 'outcome': 'baseline'},
            {'exp_id': 'slow_win', 'family_id': 'dec', 'intervention_tier': 'T2', 'metric': 0.66, 'metrics': {'latency_ms': 900.0}, 'outcome': 'KEEP'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in lat_rows) + '\n', encoding='utf-8')
        snap_lat = strategy.analyze(self.root)
        self.assertTrue(snap_lat['tension_anomaly_armed'])
        self.assertTrue(any('latency_ms' in d for d in snap_lat['tension_anomalies'][0]['secondary_drops']))

        # 4. Future-goal CHARTER_TARGET_MET note + charter_target_met=false must NOT false-fire paper_matrix_armed
        goal_rows = [
            {'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.80, 'outcome': 'baseline'},
            {'exp_id': 'plan_run', 'family_id': 'dec', 'intervention_tier': 'T2', 'metric': 0.72, 'charter_target_met': False, 'outcome': 'below threshold', 'notes': 'Future goal is CHARTER_TARGET_MET'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in goal_rows) + '\n', encoding='utf-8')
        snap_goal = strategy.analyze(self.root)
        self.assertEqual(snap_goal['verified_pass_runs'], [])
        self.assertFalse(snap_goal['paper_matrix_armed'])

        # 5. Empty paper/main.tex or empty EVIDENCE_MATRIX.md does NOT suppress paper_matrix_armed, and >2 failed retries auto-release!
        win_rows = [
            {'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'},
            {'exp_id': 'win_run_1', 'family_id': 'dec', 'intervention_tier': 'T2', 'metric': 0.85, 'charter_target_met': True, 'outcome': 'CHARTER_TARGET_MET'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in win_rows) + '\n', encoding='utf-8')
        (self.root / 'paper').mkdir()
        (self.root / 'paper/main.tex').write_text('', encoding='utf-8')
        (self.root / 'paper/EVIDENCE_MATRIX.md').write_text('', encoding='utf-8')
        snap_empty_pm = strategy.analyze(self.root)
        self.assertFalse(snap_empty_pm['has_paper_matrix_artifact'])
        self.assertTrue(snap_empty_pm['paper_matrix_armed'])

        pm_dig = snap_empty_pm['paper_matrix_pass_digest']
        for i in range(1, 4):
            strategy.record_idea_gate_rejection(self.root, 'pm_%d' % i, ['missing matrix'], mode='paper_matrix', paper_matrix_digest=pm_dig)
        snap_released = strategy.analyze(self.root)
        self.assertFalse(snap_released['paper_matrix_armed'])
        self.assertFalse(snap_released['idea_gate_rejection_armed'])

    def test_v311_evidence_separation_claim_matrix_prefetch_and_parallel_branches(self):
        routes = {
            ('GET', '/api/v1/search/semantic'): lambda _p: {
                'ok': True,
                'data': [{'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'statement': 'Crop-and-zoom foveal re-encoding', 'supporting_papers': [9001]}],
            },
            ('GET', '/api/v1/search'): lambda _p: {'ok': True, 'data': []},
            ('GET', '/api/v1/entries/cv-I42'): lambda _p: {
                'ok': True, 'data': {'id': 'cv-I42', 'kind': 'insight', 'unit': 'active-vision', 'supporting_papers': [9001]},
            },
            ('POST', '/api/v1/papers/batch'): lambda body: {
                'ok': True,
                'data': {'papers': [{
                    'id': pid, 'paper_id': pid, 'arxiv': '2501.01234', 'title': 'Foveal Zoom',
                    'insight': {'mechanism': 'Crop high-res ROI', 'works_when': 'Small objects', 'fails_when': 'Dense occlusion'},
                    'problem': {'prior_attempts': [{'approach': 'Logit scaling', 'why_insufficient': 'Lacks visual resolution'}]},
                } for pid in body.get('ids', [])]},
            },
        }
        srv, base_url = _start_mock_server(routes)
        try:
            # 1. entry alone puts 9001 ONLY in referenced_paper_ids; citing unopened 9001 fails gate!
            ent_only = insightpro.InsightProClient(base_url=base_url, root=self.root, retries=0).entry('cv-I42')
            self.assertIn('cv-I42', ent_only['data']['id'])
            ledger = idea_gate._load_verified_ledger(self.root)
            self.assertNotIn('9001', ledger['verified_paper_ids'])

            unopened = self._valid_candidate_decision(entry_ids=[], paper_ids=['9001'])
            p_unopened = self.root / 'unopened.json'
            p_unopened.write_text(json.dumps(unopened), encoding='utf-8')
            self.assertFalse(idea_gate.verify_idea_decision(p_unopened, root=self.root, mode='idea_checkpoint')['ok'])

            # 2. Local literature passes even when API has zero logged errors; real claim-matrix validates existing run + rejects fabricated runs/dups
            (self.root / 'literature').mkdir()
            (self.root / 'literature/local-note.md').write_text('# Mechanism Note\nDirect crop avoids single-pass small object blur and preserves DocVQA retention cleanly.\n', encoding='utf-8')
            local_dec = self._valid_candidate_decision(entry_ids=[], paper_ids=[], lit_files=['literature/local-note.md'])
            p_local = self.root / 'local.json'
            p_local.write_text(json.dumps(local_dec), encoding='utf-8')
            res_local = idea_gate.verify_idea_decision(p_local, root=self.root, mode='idea_checkpoint')
            self.assertTrue(res_local['ok'], res_local['errors'])

            (self.root / 'logs').mkdir()
            (self.root / 'logs/experiments.jsonl').write_text(json.dumps({'exp_id': 'prefix_cache_test', 'family_id': 'dg', 'intervention_tier': 'T2', 'metric': 51.13, 'baseline_metric': 50.90, 'charter_target_met': True}) + '\n', encoding='utf-8')
            (self.root / 'paper').mkdir()
            (self.root / 'paper/EVIDENCE_MATRIX.md').write_text('# Matrix\n\n| Method | Score |\n| prefix_cache_test | 51.13 |\n' + ('| x | y |\n' * 8), encoding='utf-8')

            bad_claim = {
                'decision': 'ENTER_PAPER_MATRIX',
                'summary': 'Claim matrix check with nonexistent run and duplicate benchmarks.',
                'paper_matrix': {
                    'winning_comparator_runs': ['nonexistent_run'],
                    'direct_parent_comparator': 'prefix_parent (+0.23)',
                    'missing_critical_comparison': 'Measure paired latency and held-out confirmation',
                    'cross_benchmarks_plan': ['CHAIR', 'CHAIR'],
                },
                'evidence_refs': {'literature_files': ['literature/local-note.md']},
            }
            p_bad_cm = self.root / 'bad_cm.json'
            p_bad_cm.write_text(json.dumps(bad_claim), encoding='utf-8')
            res_bad_cm = idea_gate.verify_idea_decision(p_bad_cm, root=self.root, mode='paper_matrix')
            self.assertFalse(res_bad_cm['ok'])
            self.assertTrue(any('nonexistent_run' in e for e in res_bad_cm['errors']))
            self.assertTrue(any('duplicate' in e.lower() for e in res_bad_cm['errors']))

            good_claim = {
                'decision': 'ENTER_PAPER_MATRIX',
                'summary': 'Claim-focused paper matrix separating full-method gain from direct-parent delta.',
                'paper_matrix': {
                    'winning_comparator_runs': ['prefix_cache_test'],
                    'direct_parent_comparator': 'prefix_parent (+5.47 vs TKD, +0.23 vs direct parent in noise)',
                    'missing_critical_comparison': 'Run matched hardware latency and quality pairing against direct parent',
                    'cross_benchmarks_plan': ['CHAIR-test'],
                },
                'evidence_refs': {'literature_files': ['literature/local-note.md']},
            }
            p_good_cm = self.root / 'good_cm.json'
            p_good_cm.write_text(json.dumps(good_claim), encoding='utf-8')
            res_good_cm = idea_gate.verify_idea_decision(p_good_cm, root=self.root, mode='paper_matrix')
            self.assertTrue(res_good_cm['ok'], res_good_cm['errors'])

            # 3. Pre-tournament prefetch fetches paper cards into ideation-clean-packet.json BEFORE tournament, and disjoint sibling job does not block
            os.environ.pop('LEMVO_DISABLE_PREFETCH_INSIGHTPRO', None)
            os.environ['INSIGHTPRO_API_BASE_URL'] = base_url
            os.environ['LEMVO_IDEATION_MOCK_TOURNAMENT_JSON'] = json.dumps({
                'recommended_candidates': [{'family_id': 'foveal_t3', 'intervention_tier': 'T3'}],
                'rationale': 'Uses prefetched paper card 9001',
            })
            Path('CHARTER.md').write_text('# Charter\nPrimary metric: accuracy (maximize)\n', encoding='utf-8')
            Path('research-state.yaml').write_text('project:\n  public_query: visual grounding crop zoom\nresearch_plan:\n  method_branch: dec\nprep:\n  next_min_probe: refine dec\n', encoding='utf-8')
            Path('inp.md').write_text('runtime tick', encoding='utf-8')
            (self.root / '.lemvo-strategy-policy.json').write_text(json.dumps({
                'idea_cadence_logical_runs': 4, 'noise_band': 0.02, 'idea_checkpoint_mode': 'gate',
            }), encoding='utf-8')
            dec_rows = [{'exp_id': 'b0', 'family_id': 'dec', 'intervention_tier': 'T0', 'metric': 0.60, 'outcome': 'baseline'}]
            dec_rows += [{'exp_id': 'dec_%d' % i, 'family_id': 'dec', 'intervention_tier': 'T1', 'metric': 0.60, 'outcome': 'NULL'} for i in range(4)]
            (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in dec_rows) + '\n', encoding='utf-8')

            # Same-branch running job MUST block and wait; disjoint parallel sibling MUST NOT block idle branch
            Path('.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'dec_ctrl', 'family_id': 'dec', 'status': 'running', 'pid': 999}]), encoding='utf-8')
            td_wait = Path('turns/t_wait_ctrl')
            td_wait.mkdir(parents=True)
            self.assertFalse(work.prepare(td_wait, 'inp.md', td_wait / 'out.md', 'codex')['ideation_checkpoint_triggered'])

            Path('.lemvo-jobs.json').write_text(json.dumps([{'run_id': 'other_branch_train', 'family_id': 'world_opd', 'parallel_branch': True, 'status': 'running', 'pid': 888}]), encoding='utf-8')
            td_par = Path('turns/t_par_hp')
            td_par.mkdir(parents=True)
            plan_par = work.prepare(td_par, 'inp.md', td_par / 'out.md', 'codex')
            self.assertTrue(plan_par['ideation_checkpoint_triggered'])
            self.assertEqual(plan_par['ideation_mode'], 'hard_pivot')
            clean_pkt = work.load(td_par / 'ideation-clean-packet.json')
            self.assertEqual(clean_pkt['prefetched_literature']['paper_cards'][0]['paper_id'], '9001')
            self.assertIn('PREFETCHED LITERATURE & INSIGHTPRO PAPER CARDS', (td_par / 'out.md').read_text(encoding='utf-8'))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_dormant_hold_preservation_clauses_do_not_retrigger_pi_arbiter(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        rows = [
            {'exp_id': 'b0', 'family_id': 'base', 'intervention_tier': 'T0', 'split': 'dev500', 'metric': 0.50, 'outcome': 'baseline'}
        ] + [
            {
                'exp_id': 'cont_branch_%d' % i,
                'family_id': 'posthoc_cont_%d' % i,
                'intervention_tier': 'T1',
                'split': 'dev500',
                'metric': 0.50,
                'outcome': 'NULL',
                'hypothesis': 'Posthoc continuation branch selection threshold sweep',
            }
            for i in range(4)
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        verdict_doc = {
            'turn_id': 't_hold',
            'decision': 'DORMANT_AND_PIVOT',
            'target_prediction_id': 'posthoc_continuation_branch_selection',
            'dormant_prediction_ids': ['posthoc_continuation_branch_selection'],
            'summary': 'Hold continuation branch selection dormant.',
        }
        (self.root / strategy.PI_VERDICTS_FILE).write_text(json.dumps(verdict_doc) + '\n', encoding='utf-8')
        snap = strategy.analyze(self.root)
        self.assertIn('posthoc_continuation_branch_selection', snap.get('dormant_groups') or [])
        non_reopen_phrases = [
            'Select a distinct fixed-base hypothesis, preserving the scoped negative and continuation-selection hold.',
            'Build early entropy detector while retaining the posthoc continuation-selection hold and avoiding old sweeps.',
            'Continuation selection remains dormant; evaluate held-out contrastive gate on dev500.',
            'Respect continuation-selection hold intact and design a T3 internal representation intervention.',
        ]
        for txt in non_reopen_phrases:
            self.assertIsNone(strategy.match_text_to_prediction_group(txt, snap), 'False dormant match on: %s' % txt)
        reopen_phrases = [
            'Reopen continuation-selection hold and test oracle replay',
            'Lift continuation branch selection hold after new evidence',
        ]
        for txt in reopen_phrases:
            self.assertEqual(
                strategy.match_text_to_prediction_group(txt, snap),
                'posthoc_continuation_branch_selection',
                'Expected reopen match on: %s' % txt,
            )

    def test_cross_family_smoke_churn_arms_hard_pivot_and_resets_on_dev_eval(self):
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        os.environ['LEMVO_IDEATION_MOCK_TOURNAMENT_JSON'] = json.dumps({
            'recommended_candidates': [{'family_id': 'famE_t3', 'intervention_tier': 'T3'}],
            'rationale': 'Exit smoke loop with T3 mechanism',
        })
        Path('CHARTER.md').write_text('# Charter\nPrimary metric: chair_i (minimize)\n', encoding='utf-8')
        Path('research-state.yaml').write_text('research_plan:\n  method_branch: smoke_loop\nprep:\n  next_min_probe: test next T2 tweak on 5-image smoke\n', encoding='utf-8')
        Path('inp.md').write_text('runtime tick', encoding='utf-8')
        (self.root / '.lemvo-strategy-policy.json').write_text(json.dumps({
            'direction': 'minimize', 'max_consecutive_smoke_failures': 4, 'idea_checkpoint_mode': 'gate',
        }), encoding='utf-8')

        rows = [
            {'exp_id': 'base_dev', 'family_id': 'base_vts', 'intervention_tier': 'T0', 'split': 'dev500', 'metric': 0.12, 'outcome': 'baseline'},
        ]
        # Control/collection smokes + 3 failing candidate smokes: should NOT arm at 3
        rows += [
            {'exp_id': 'famA_smoke', 'family_id': 'famA', 'intervention_tier': 'T2', 'split': 'smoke', 'status': 'completed', 'outcome': 'EXPLORATORY_QUALITY_FAILURE'},
            {'exp_id': 'famA_off_smoke', 'family_id': 'famA', 'intervention_tier': 'T2', 'split': 'smoke', 'status': 'completed', 'outcome': 'FUNCTIONAL_OFF'},
            {'exp_id': 'famA_collect_smoke', 'family_id': 'famA', 'intervention_tier': 'T2', 'split': 'smoke', 'status': 'completed', 'outcome': 'FUNCTIONAL_COLLECTION'},
            {'exp_id': 'famB_smoke', 'family_id': 'famB', 'intervention_tier': 'T2', 'split': 'smoke5', 'status': 'completed', 'verdict': 'SMOKE_NEGATIVE'},
            {'exp_id': 'famC_smoke', 'family_id': 'famC', 'intervention_tier': 'T3', 'split': 'smoke', 'status': 'failed', 'outcome': 'SMOKE_QUALITY_FAIL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap3 = strategy.analyze(self.root)
        self.assertEqual(snap3['consecutive_smoke_failures'], 3)
        self.assertFalse(snap3['smoke_churn_armed'])

        # 4th rotating-family failing smoke -> arms smoke_churn and hard_pivot
        rows.append({'exp_id': 'famD_smoke', 'family_id': 'famD', 'intervention_tier': 'T2', 'split': 'smoke', 'status': 'completed', 'outcome': 'EXPLORATORY_SELECTOR_FAIL'})
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap4 = strategy.analyze(self.root)
        self.assertEqual(snap4['consecutive_smoke_failures'], 4)
        self.assertEqual(len(snap4['consecutive_smoke_fail_families']), 4)
        self.assertTrue(snap4['smoke_churn_detected'])
        self.assertTrue(snap4['smoke_churn_armed'])

        td_hp = Path('turns/t_smoke_hp')
        td_hp.mkdir(parents=True)
        plan_hp = work.prepare(td_hp, 'inp.md', td_hp / 'out.md', 'codex')
        self.assertTrue(plan_hp['ideation_checkpoint_triggered'])
        self.assertTrue(plan_hp['smoke_churn_triggered'])
        self.assertEqual(plan_hp['ideation_mode'], 'hard_pivot')
        self.assertTrue(plan_hp['t1_locked'])
        self.assertIn('SMOKE_CHURN_BREAK', (td_hp / 'out.md').read_text(encoding='utf-8'))

        # Passing ideation checkpoint cools down smoke_churn without wiping raw count until real dev eval
        strategy.mark_idea_checkpoint(self.root, td_hp.name, snap4['completed_experiments'])
        snap_cool = strategy.analyze(self.root)
        self.assertEqual(snap_cool['last_idea_checkpoint_smoke_fail_count'], 4)
        self.assertFalse(snap_cool['smoke_churn_armed'])

        # Advisory macro review must NOT erase or advance cooldown
        strategy.mark_macro_review(self.root, 't_adv', snap_cool['completed_experiments'], advisory_only=True)
        self.assertEqual(strategy.analyze(self.root)['last_idea_checkpoint_smoke_fail_count'], 4)

        # Substantive non-smoke dev evaluation resets consecutive_smoke_failures and cooldown to 0
        rows.append({'exp_id': 'famE_dev500', 'family_id': 'famE', 'intervention_tier': 'T3', 'split': 'dev500', 'metric': 0.13, 'outcome': 'NULL'})
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        snap_reset = strategy.analyze(self.root)
        self.assertEqual(snap_reset['consecutive_smoke_failures'], 0)
        self.assertFalse(snap_reset['smoke_churn_detected'])
        strategy.mark_macro_review(self.root, 't_adv2', snap_reset['completed_experiments'], advisory_only=True)
        self.assertEqual(strategy.load_json(self.root / strategy.STRATEGY_STATE, {}).get('last_idea_checkpoint_smoke_fail_count'), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
