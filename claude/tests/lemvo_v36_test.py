#!/usr/bin/env python3
"""Regression and integration tests for Lemvo 3.6.0.

Covers:
  - P0 InsightPro /papers/by-arxiv list vs /papers/:id object handling & SHA-256 ledger integrity
  - P0 _literature_preview valid-JSON compaction preserving entries, paper_cards (flat/nested), peers, and full path
  - P1 Pure-stdlib peer-catalog.py (unigram+bigram TF-IDF, English hit quality, Chinese zero-match guard, enrichment)
  - P1 insightpro-client.py scout joint Paper x InsightPro x Accepted Peers workflow & graceful degradation
  - P1 direction-add/update --public-query privacy-safe prefetch (no raw private hypothesis/Chinese API leaks)
  - P2 paper-production / pre-submission-reviewer optional P-Accept integration without hard gates
  - Python 3.6 AST compatibility across all touched templates
"""
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error


TESTS_DIR = Path(__file__).resolve().parent
TREE_ROOT = TESTS_DIR.parent
TPL_DIR = TREE_ROOT / 'skills' / 'research-orchestrator' / 'templates'


def _load_tpl(name, mod_name):
    if str(TPL_DIR) not in sys.path:
        sys.path.insert(0, str(TPL_DIR))
    spec = importlib.util.spec_from_file_location(mod_name, str(TPL_DIR / name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_sample_peer_catalog(catalog_dir):
    cdir = Path(catalog_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    neurips = [
        {
            'id': 'NEURIPS2025_wGeQr5cARm',
            'title': 'The Mirage of Performance Gains: Why Contrastive Decoding Fails to Mitigate Object Hallucinations in MLLMs?',
            'tier': 'poster',
            'area': 'multimodal_learning',
            'keywords': 'contrastive decoding, object hallucination, MLLM, POPE',
            'pdf_url': 'https://openreview.net/pdf?id=wGeQr5cARm',
            'openreview_id': 'wGeQr5cARm',
        },
        {
            'id': 'NEURIPS2025_PAYYkls0WD',
            'title': 'Decoupling Contrastive Decoding: Robust Hallucination Mitigation in Multimodal Large Language Models',
            'tier': 'spotlight',
            'area': 'multimodal_learning',
            'keywords': 'visual contrastive decoding, hallucination mitigation',
            'pdf_url': 'https://openreview.net/pdf?id=PAYYkls0WD',
            'openreview_id': 'PAYYkls0WD',
        },
        {
            'id': 'NEURIPS2025_004uTlSufe',
            'title': 'How Well Can Differential Privacy Be Audited in One Run?',
            'tier': 'oral',
            'area': 'privacy',
            'keywords': 'differential privacy, auditing',
            'pdf_url': 'https://openreview.net/pdf?id=004uTlSufe',
        },
    ]
    cvpr = [
        {
            'id': 'CVPR2025_34761',
            'title': 'Octopus: Alleviating Hallucination via Dynamic Contrastive Decoding',
            'tier': 'spotlight',
            'arxiv_id': '2503.00361',
            'pdf_url': 'https://openaccess.thecvf.com/content/CVPR2025/papers/Suo_Octopus.pdf',
        },
        {
            'id': 'CVPR2025_99999',
            'title': 'Event-based Video Super-Resolution via State Space Models',
            'tier': 'poster',
            'pdf_url': 'https://openaccess.thecvf.com/content/CVPR2025/papers/EventSR.pdf',
        },
    ]
    for fname, rows in (('neurips_2025.json.gz', neurips), ('cvpr_2025.json.gz', cvpr)):
        with gzip.open(str(cdir / fname), 'wt', encoding='utf-8') as fh:
            json.dump(rows, fh)
    manifest = {
        'presets': [
            {'key': 'neurips_2025', 'venue': 'NeurIPS', 'year': 2025, 'count': len(neurips), 'filename': 'neurips_2025.json.gz'},
            {'key': 'cvpr_2025', 'venue': 'CVPR', 'year': 2025, 'count': len(cvpr), 'filename': 'cvpr_2025.json.gz'},
        ],
    }
    (cdir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return cdir


class _MockInsightProV36Handler(BaseHTTPRequestHandler):
    recorded_queries = []

    def log_message(self, format, *args):
        return

    def _send(self, code, payload):
        raw = json.dumps(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.__class__.recorded_queries.append(self.path)
        if self.path.startswith('/api/v1/papers/by-arxiv'):
            if 'id=2311.16922' in self.path:
                # Real InsightPro API returns a LIST for /papers/by-arxiv
                self._send(200, {
                    'ok': True,
                    'data': [
                        {
                            'paper_id': 339284,
                            'arxiv': '2311.16922v2',
                            'title': 'Mitigating Object Hallucinations in Large Vision-Language Models through Visual Contrastive Decoding',
                            'venue': 'CVPR',
                            'year': 2024,
                            'insight': {
                                'mechanism': 'Contrast output distributions from original and distorted visual inputs.',
                                'works_when': 'Visual distortion selectively amplifies language prior bias.',
                                'fails_when': 'Distortion degrades true visual cues equally or shifts global Yes/No prior.',
                            },
                        },
                        {
                            'paper_id': 999999,
                            'arxiv': '2401.00001',
                            'title': 'Unrelated paper that must be filtered by requested arxiv',
                        },
                    ],
                })
                return
            self._send(404, {'ok': False, 'error': 'not found'})
            return
        if self.path.startswith('/api/v1/papers/339284'):
            # /papers/:id returns a DICT
            self._send(200, {
                'ok': True,
                'data': {
                    'paper_id': 339284,
                    'arxiv': '2311.16922',
                    'title': 'Mitigating Object Hallucinations in Large Vision-Language Models through Visual Contrastive Decoding',
                    'insight': {'mechanism': 'Contrast original vs distorted visual logits.'},
                },
            })
            return
        if self.path.startswith('/api/v1/domains'):
            self._send(200, {
                'ok': True,
                'data': [{
                    'id': 'mllm-hallucination',
                    'name': 'MLLM Hallucination',
                    'counts': {'problems': 12, 'insights': 24, 'papers': 40},
                    'matches': [{'id': 'mllm-hallucination-I0001', 'statement': 'Prior suppression via contrast.'}],
                }],
            })
            return
        if self.path.startswith('/api/v1/search') or self.path.startswith('/api/v1/semantic'):
            self._send(200, {
                'ok': True,
                'data': [
                    {
                        'id': 'domain-shift-adaptation-I0468',
                        'kind': 'insight',
                        'unit': 'domain-shift-adaptation',
                        'statement': 'Hold generative process fixed while varying target attribute pairings.',
                        'mechanism': 'Matched counterfactual pairs isolate spurious prior shift from visual grounding.',
                        'scope': 'Binary and open-ended vision-language evaluation',
                        'supporting_papers': [339284],
                    },
                    {
                        'id': 'calibration-I0112',
                        'kind': 'insight',
                        'unit': 'calibration',
                        'statement': 'Compare against a single-scalar prior threshold baseline.',
                        'mechanism': 'Separates global Yes/No threshold shift from genuine discriminative improvement.',
                        'scope': 'Binary VQA / POPE',
                        'supporting_papers': [339284],
                    },
                    {
                        'id': 'representation-I0205',
                        'kind': 'problem',
                        'unit': 'representation',
                        'statement': 'Global image distortion can erase small-object visual cues.',
                        'mechanism': 'Region-conditional visual perturbation preserves fine-grained evidence.',
                        'scope': 'Dense captioning and object detection',
                        'supporting_papers': [],
                    },
                ],
            })
            return
        if self.path.startswith('/api/v1/entries/'):
            eid = self.path.split('/')[-1].split('?')[0]
            self._send(200, {'ok': True, 'data': {'id': eid, 'kind': 'insight', 'statement': 'Detail for ' + eid}})
            return
        self._send(404, {'ok': False, 'error': 'unknown endpoint'})

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        _ = self.rfile.read(length)
        self.__class__.recorded_queries.append('POST:' + self.path)
        if self.path.startswith('/api/v1/papers/batch'):
            self._send(200, {
                'ok': True,
                'data': {
                    'papers': [
                        {
                            'paper_id': 339284,
                            'arxiv': '2311.16922',
                            'title': 'Visual Contrastive Decoding',
                            'insight': {
                                'mechanism': 'Subtract distorted visual logits with adaptive plausibility constraint. ' + ('detail ' * 40),
                                'works_when': 'Distortion selectively amplifies hallucinated priors over true objects.',
                                'fails_when': 'Global Yes/No bias shifts or greedy collapse explains apparent POPE gains.',
                            },
                            'problem': {'prior_attempts': [{'approach': 'Global noise', 'why_insufficient': 'Hurts small objects'}]},
                        },
                    ],
                },
            })
            return
        self._send(404, {'ok': False})


class LemvoV36Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.peer = _load_tpl('peer-catalog.py', 'lemvo_v36_peer_catalog')
        cls.ip = _load_tpl('insightpro-client.py', 'lemvo_v36_insightpro_client')
        cls.strategy = _load_tpl('research-strategy.py', 'lemvo_v36_research_strategy')
        cls.work = _load_tpl('work-unit.py', 'lemvo_v36_work_unit')

        cls.server = HTTPServer(('127.0.0.1', 0), _MockInsightProV36Handler)
        cls.port = cls.server.server_address[1]
        cls.base_url = 'http://127.0.0.1:%d' % cls.port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _MockInsightProV36Handler.recorded_queries.clear()

    def test_insightpro_by_arxiv_list_and_object_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = self.ip.InsightProClient(base_url=self.base_url, root=root, retries=0)
            # 1) /papers/by-arxiv returns list; _paper_matches extracts matching card & ignores mismatch
            r_ax = client.paper('2311.16922v1')
            self.assertIsInstance(r_ax['data'], list)
            matches = list(self.ip._paper_matches(r_ax['data'], '2311.16922v1'))
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]['paper_id'], 339284)

            # 2) /papers/:id returns dict; _paper_matches also supports object shape
            r_id = client.paper('339284')
            self.assertIsInstance(r_id['data'], dict)
            matches_id = list(self.ip._paper_matches(r_id['data'], '339284'))
            self.assertEqual(len(matches_id), 1)
            self.assertEqual(matches_id[0]['paper_id'], 339284)

            # 3) Human formatter renders list-shaped paper response cleanly
            human = self.ip._format_human('paper', r_ax)
            self.assertIn('PAPER CARD [paper_id=339284', human)
            self.assertIn('Contrast output distributions', human)

            # 4) Raw snapshot ledger preserved unmodified with valid SHA-256
            ledger = (root / '.lemvo-evidence' / 'ledger.jsonl').read_text(encoding='utf-8').splitlines()
            self.assertGreaterEqual(len(ledger), 2)
            first_row = json.loads(ledger[0])
            snap_file = root / '.lemvo-evidence' / 'snapshots' / ('%s.json' % first_row['sha256'])
            self.assertTrue(snap_file.is_file())
            self.assertIsInstance(json.loads(snap_file.read_text(encoding='utf-8'))['data'], list)

    def test_peer_catalog_stdlib_search_english_and_chinese_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            cdir = _write_sample_peer_catalog(Path(tmp) / 'presets')

            # English query hits relevant papers, excludes unrelated privacy/SR papers
            res = self.peer.search_peers(
                'visual contrastive decoding object hallucination',
                venues=['NeurIPS', 'CVPR'],
                limit=5,
                catalog_dir=cdir,
            )
            self.assertTrue(res['ok'])
            self.assertEqual(res['status'], 'ok')
            titles = [h['title'] for h in res['hits']]
            self.assertEqual(len(titles), 3)
            self.assertIn('The Mirage of Performance Gains', titles[0])
            self.assertTrue(all(h['similarity'] > 0.05 for h in res['hits']))
            self.assertFalse(any('Differential Privacy' in t for t in titles))
            self.assertFalse(any('Super-Resolution' in t for t in titles))

            # Comma-separated venue list (as passed via --peers-venue "NeurIPS,CVPR") also works
            res_csv = self.peer.search_peers(
                'visual contrastive decoding object hallucination',
                venues=['NeurIPS,CVPR'],
                limit=5,
                catalog_dir=cdir,
            )
            self.assertEqual(res_csv['status'], 'ok')
            self.assertEqual(len(res_csv['hits']), 3)

            # Self-exclusion works via exclude_title
            res_ex = self.peer.search_peers(
                'visual contrastive decoding object hallucination',
                venues=['NeurIPS', 'CVPR'],
                limit=5,
                catalog_dir=cdir,
                exclude_title='The Mirage of Performance Gains: Why Contrastive Decoding Fails to Mitigate Object Hallucinations in MLLMs?',
            )
            self.assertFalse(any('Mirage' in h['title'] for h in res_ex['hits']))

            # Chinese-only query MUST return non_english_query and 0 hits (never arbitrary filler!)
            res_zh = self.peer.search_peers(
                '缓解视觉语言大模型的物体幻觉，视觉对比解码',
                venues=['NeurIPS', 'CVPR'],
                limit=5,
                catalog_dir=cdir,
            )
            self.assertTrue(res_zh['ok'])
            self.assertEqual(res_zh['status'], 'non_english_query')
            self.assertEqual(res_zh['hits'], [])

            # Missing catalog degrades gracefully
            with mock.patch.dict(os.environ, {'LEMVO_PEER_CATALOG_DIR': '', 'P_ACCEPT_PRESETS_DIR': ''}):
                res_miss = self.peer.search_peers(
                    'visual contrastive decoding',
                    catalog_dir=Path(tmp) / 'nonexistent',
                )
            # If user doesn't have ~/.lemvo/peer-catalog, status is unavailable; either way ok=True
            self.assertTrue(res_miss['ok'])

    def test_peer_catalog_enrich_via_paper_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            cdir = _write_sample_peer_catalog(Path(tmp) / 'presets')
            fake_ps = mock.MagicMock()
            fake_ps.bare_paper_id = lambda s: str(s).split('v')[0]
            fake_ps.search_papers.return_value = {
                'backend': 'mock',
                'results': [{
                    'paper_id': '2505.12345',
                    'title': 'The Mirage of Performance Gains: Why Contrastive Decoding Fails to Mitigate Object Hallucinations in MLLMs?',
                    'abstract': 'We show that POPE gains from contrastive decoding can arise from global Yes/No prior shift and near-greedy sampling.',
                    'alphaxiv_url': 'https://www.alphaxiv.org/overview/2505.12345',
                }],
            }
            with mock.patch.object(self.peer, '_load_sibling_module', return_value=fake_ps):
                res = self.peer.search_peers(
                    'visual contrastive decoding object hallucination',
                    venues=['NeurIPS'],
                    limit=2,
                    catalog_dir=cdir,
                    enrich=1,
                )
            self.assertEqual(res['status'], 'ok')
            top = res['hits'][0]
            self.assertEqual(top['arxiv_id'], '2505.12345')
            self.assertIn('global Yes/No prior shift', top['abstract'])
            self.assertIn('paper-search.py read 2505.12345', top['read_command'])

    def test_scout_joint_paper_insightpro_and_accepted_peers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _write_sample_peer_catalog(root / 'presets')
            fake_ps = mock.MagicMock()
            fake_ps.search_papers.return_value = {
                'backend': 'mock-alphaxiv',
                'results': [
                    {'paper_id': '2311.16922', 'title': 'Visual Contrastive Decoding', 'date': '2023-11-28', 'abstract': 'VCD'},
                    {'paper_id': '2601.99999', 'title': 'Unindexed New Preprint', 'date': '2026-01-10', 'abstract': 'New'},
                ],
            }
            client = self.ip.InsightProClient(base_url=self.base_url, root=root, retries=0)
            with mock.patch.object(self.ip, '_load_paper_search_module', return_value=fake_ps):
                res = client.scout(
                    'visual contrastive decoding object hallucination',
                    papers_limit=4,
                    enrich_papers=2,
                    peers_venues=['NeurIPS', 'CVPR'],
                    peers_limit=3,
                    peers_dir=str(cdir),
                    enrich_peers=0,
                )
            self.assertTrue(res['ok'])
            # P0 fix verified: list-shaped /papers/by-arxiv enriched card is captured!
            self.assertEqual(len(res['enriched_paper_cards']), 1)
            self.assertEqual(res['enriched_paper_cards'][0]['paper_id'], 339284)
            self.assertEqual(res['unindexed_arxiv_ids'], ['2601.99999'])
            # P1 peer catalog verified inside scout
            self.assertEqual(res['peer_catalog_status'], 'ok')
            self.assertGreaterEqual(len(res['accepted_peers']), 2)
            md = self.ip._format_human('scout', res)
            self.assertIn('## 2. Lemvo Lens · Mechanism cards', md)
            self.assertIn('PAPER CARD [paper_id=339284', md)
            self.assertIn('## 5. Lemvo Peers · Accepted venue papers', md)
            self.assertIn('The Mirage of Performance Gains', md)
            self.assertIn('--public-query', md)

    def test_literature_preview_valid_json_preserves_entries_cards_and_peers(self):
        long_text = 'Long detailed experimental caveat about distribution shift and baseline alignment. ' * 25
        packet = {
            'queries': ['visual contrastive decoding object hallucination', 'global yes no prior bias'],
            'paper_cards': [
                {
                    'paper_id': '339284',
                    'arxiv': '2311.16922',
                    'title': 'Visual Contrastive Decoding',
                    'insight': {
                        'mechanism': 'Nested insight mechanism: ' + long_text,
                        'works_when': 'Nested works_when: ' + long_text,
                        'fails_when': 'Nested fails_when: ' + long_text,
                    },
                },
                {
                    'paper_id': '400001',
                    'arxiv': '2405.11111',
                    'title': 'Flat Card Mechanism One',
                    'mechanism': 'Flat mechanism 1: ' + long_text,
                    'works_when': 'Flat works 1: ' + long_text,
                    'fails_when': 'Flat fails 1: ' + long_text,
                },
                {
                    'paper_id': '400002',
                    'arxiv': '2406.22222',
                    'title': 'Flat Card Mechanism Two',
                    'mechanism': 'Flat mechanism 2: ' + long_text,
                    'works_when': 'Flat works 2: ' + long_text,
                    'fails_when': 'Flat fails 2: ' + long_text,
                },
            ],
            'entries': [
                {'id': 'domain-shift-adaptation-I0468', 'kind': 'insight', 'mechanism': 'Entry 1 ' + long_text, 'scope': 'VQA'},
                {'id': 'calibration-I0112', 'kind': 'insight', 'mechanism': 'Entry 2 ' + long_text, 'scope': 'POPE'},
                {'id': 'representation-I0205', 'kind': 'problem', 'statement': 'Entry 3 ' + long_text, 'scope': 'Caption'},
            ],
            'peer_hits': [
                {'venue': 'NeurIPS', 'year': 2025, 'tier': 'poster', 'similarity': 0.597, 'title': 'The Mirage of Performance Gains', 'pdf_url': 'https://openreview.net/pdf?id=wGeQr5cARm'},
                {'venue': 'CVPR', 'year': 2025, 'tier': 'spotlight', 'similarity': 0.537, 'title': 'Octopus Dynamic Contrastive Decoding', 'arxiv_id': '2503.00361'},
            ],
            'local_notes': [{'path': 'literature/scout-initial.md', 'excerpt': 'notes'}],
        }
        out = self.work._literature_preview(packet, 'turns/t_demo/pivot-prefetched-literature.json', 2800)
        self.assertLessEqual(len(out), 2800)
        parsed = json.loads(out)  # Must ALWAYS be valid JSON
        self.assertEqual(parsed['full_records'], 'turns/t_demo/pivot-prefetched-literature.json')
        self.assertTrue(parsed['excerpts_only'])
        self.assertEqual(len(parsed['paper_cards']), 3)
        self.assertTrue(parsed['paper_cards'][0]['mechanism'].startswith('Nested insight mechanism:'))
        self.assertEqual([e['id'] for e in parsed['entries']], [
            'domain-shift-adaptation-I0468', 'calibration-I0112', 'representation-I0205',
        ])
        self.assertEqual(len(parsed['accepted_peers']), 2)
        self.assertEqual(parsed['local_notes'], ['literature/scout-initial.md'])

    def test_direction_public_query_privacy_and_pivot_prefetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _write_sample_peer_catalog(root / 'presets')
            (root / 'logs').mkdir()
            (root / 'turns/t_piv').mkdir(parents=True)
            (root / 'CHARTER.md').write_text('# Objective\nReduce MLLM object hallucination.\n', encoding='utf-8')
            (root / 'research-state.yaml').write_text(
                'project:\n  objective: Reduce MLLM object hallucination\n  metric_name: chair_s\n',
                encoding='utf-8',
            )
            (root / 'input.md').write_text('Continue exploring hallucination mitigation.\n', encoding='utf-8')

            self.strategy.upsert_direction(
                root, 'D_vcd', title='Global Noise Contrast', priority=1, status='probing',
                public_query='visual contrastive decoding object hallucination',
                core_hypothesis='SECRET_PROPRIETARY_HYPOTHESIS_TOKEN_XYZ',
                entry_probe='Run dev50 probe',
                exit_criteria='SECRET_EXIT_TOKEN_999',
                add_lessons=['SECRET_PRIVATE_LESSON_ABC'],
                probe_budget=2, linked_families=['fam_vcd'], set_active=True,
            )
            self.strategy.upsert_direction(
                root, 'D_local', title='Region-Conditional Evidence', priority=2, status='queued',
                public_query='region visual grounding hallucination',
                entry_probe='Test local crop attention contrast',
            )
            exps = [
                {'exp_id': 'vcd_0', 'direction_id': 'D_vcd', 'family_id': 'fam_vcd', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric_name': 'chair_s', 'direction': 'minimize', 'metric': 0.45, 'outcome': 'DISCARD no gain'},
                {'exp_id': 'vcd_1', 'direction_id': 'D_vcd', 'family_id': 'fam_vcd', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric_name': 'chair_s', 'direction': 'minimize', 'metric': 0.46, 'outcome': 'DISCARD worse'},
            ]
            (root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in exps), encoding='utf-8')

            snap = self.strategy.analyze(root)
            self.assertEqual(snap['strategy_version'], '4.1.15')
            self.assertEqual(snap['direction_frontier']['active_direction']['public_query'], 'visual contrastive decoding object hallucination')
            self.assertTrue(snap['direction_pivot_suggested'])

            old_cwd = os.getcwd()
            try:
                os.chdir(str(root))
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td = Path('turns/t_piv')
                    plan = self.work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                prompt_txt = (td / 'prompt.md').read_text(encoding='utf-8')
            finally:
                os.chdir(old_cwd)

            self.assertTrue(plan['direction_pivot_suggested'])
            # Privacy check: none of the SECRET tokens ever went out in external API queries
            joined_reqs = ' '.join(_MockInsightProV36Handler.recorded_queries)
            self.assertIn('visual+contrastive+decoding', joined_reqs.lower().replace('%20', '+'))
            self.assertNotIn('SECRET_PROPRIETARY_HYPOTHESIS_TOKEN_XYZ', joined_reqs)
            self.assertNotIn('SECRET_PRIVATE_LESSON_ABC', joined_reqs)
            self.assertNotIn('SECRET_EXIT_TOKEN_999', joined_reqs)

            # Keep the location visible but deliver mechanisms and peer titles only after a draft.
            self.assertIn('turns/t_piv/pivot-prefetched-literature.json', prompt_txt.replace('\\', '/'))
            self.assertNotIn('domain-shift-adaptation-I0468', prompt_txt)
            self.assertNotIn('The Mirage of Performance Gains', prompt_txt)
            lens = _load_tpl('lemvo-lens.py', 'turn_lens')
            reply = lens.deliver_challenge(root, 'Matched counterfactual pairs isolate spurious prior shift '
                                           'from visual grounding in contrastive decoding', td)
            self.assertIn('domain-shift-adaptation-I0468', reply)
            self.assertIn('The Mirage of Performance Gains', reply)
            self.assertIn('--lens-status checked_hits --lens-checked', prompt_txt)

    def test_chinese_only_project_skips_external_api_without_leaking_or_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'literature').mkdir()
            (root / 'literature/local-notes.md').write_text('# 本地文献笔记\n这是一份本地调研摘要，长度超过四十个字符以便载入。\n' * 2, encoding='utf-8')
            fields = {'project.objective': '减少多模态大模型的物体幻觉问题，不使用外部私有数据'}
            cards = [{'kind': 'ANOMALY_PROBLEM', 'statement': '单图涨分但多图交换崩盘，未公开实验细节'}]
            with mock.patch.dict(os.environ, {
                'INSIGHTPRO_API_BASE_URL': self.base_url,
                'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                'LEMVO_PEER_CATALOG_DIR': str(root / 'no-catalog'),
            }):
                out = self.work._prefetch_ideation_literature(fields, {}, cards, root=root)
            self.assertEqual(out['queries'], [])
            self.assertEqual(out.get('skipped_reason'), 'no_explicit_public_query')
            self.assertEqual(len(out['local_notes']), 1)
            # Zero external API requests were issued for Chinese-only private text!
            self.assertEqual(_MockInsightProV36Handler.recorded_queries, [])

    def test_peer_only_prefetch_when_insightpro_disabled_preserves_honest_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _write_sample_peer_catalog(root / 'presets')
            (root / 'logs').mkdir()
            (root / 'turns/t_po').mkdir(parents=True)
            (root / 'CHARTER.md').write_text('# Goal\nReduce MLLM hallucination.\n', encoding='utf-8')
            (root / 'research-state.yaml').write_text('project:\n  objective: Reduce MLLM hallucination\n', encoding='utf-8')
            (root / 'input.md').write_text('Continue.\n', encoding='utf-8')
            self.strategy.upsert_direction(
                root, 'D1', title='Contrastive Decoding', priority=1, status='probing',
                public_query='visual contrastive decoding object hallucination',
                probe_budget=1, linked_families=['f1'], set_active=True,
            )
            self.strategy.upsert_direction(root, 'D2', title='Backup', priority=2, status='queued')
            (root / 'logs/experiments.jsonl').write_text(
                json.dumps({'exp_id': 'e1', 'direction_id': 'D1', 'family_id': 'f1', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.5, 'outcome': 'DISCARD'}) + '\n',
                encoding='utf-8',
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(str(root))
                with mock.patch.dict(os.environ, {
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td = Path('turns/t_po')
                    self.work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                prompt_txt = (td / 'prompt.md').read_text(encoding='utf-8')
            finally:
                os.chdir(old_cwd)
            self.assertNotIn('The Mirage of Performance Gains', prompt_txt)
            lens = _load_tpl('lemvo-lens.py', 'turn_lens')
            self.assertIn('The Mirage of Performance Gains', lens.deliver_challenge(
                root, 'contrastive decoding to mitigate object hallucinations', td))
            # Must NOT claim --insightpro-checked when InsightPro was disabled!
            self.assertIn('--lens-status not_checked', prompt_txt)
            self.assertNotIn('--lens-checked', prompt_txt)

    def test_bootstrap_and_paper_skill_docs_stay_non_gating(self):
        pp = (TREE_ROOT / 'skills' / 'paper-production' / 'SKILL.md').read_text(encoding='utf-8')
        psr = (TREE_ROOT / 'skills' / 'pre-submission-reviewer' / 'SKILL.md').read_text(encoding='utf-8')
        macro = (TREE_ROOT / 'skills' / 'research-orchestrator' / 'references' / 'macro-strategy.md').read_text(encoding='utf-8')
        tools = (TREE_ROOT / 'skills/paper-production/references/submission.md').read_text(encoding='utf-8')
        self.assertIn('references/submission.md', pp)
        self.assertIn('不自动投稿', pp)
        self.assertIn('不向外部服务发送未获授权的稿件', pp)
        self.assertIn('默认本地审阅，不外传稿件', psr)
        self.assertIn('paper-production', psr)
        self.assertIn('lemvo-peers.py evaluate', tools)
        self.assertIn('LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1', tools)
        self.assertIn('环境变量不能代替本次授权', tools)
        self.assertIn('录用概率不作自动门槛', tools)
        self.assertIn('研究决策与方向管理', macro)
        self.assertIn('survey ', macro)
        self.assertIn('--survey literature/survey.json', macro)
        self.assertIn('日常结果回流无需反复做整轮调研', macro)
        self.assertIn('lemvo-peers.py', macro)
        self.assertIn('lemvo-lens.py', macro)
        self.assertIn('--public-query', macro)

    def test_lemvo_lens_and_peers_cli_compatibility(self):
        import subprocess
        for name, label in [('lemvo-lens.py', 'Lemvo Lens'), ('lemvo-peers.py', 'Lemvo Peers')]:
            help_text = subprocess.check_output([sys.executable, str(TPL_DIR / name), '--help'],
                                                env=dict(os.environ, PYTHONIOENCODING='utf-8')).decode('utf-8')
            self.assertIn(name, help_text)
            self.assertIn(label, help_text)
        with tempfile.TemporaryDirectory() as tmp:
            _write_sample_peer_catalog(tmp)
            args = ['search', 'visual contrastive decoding', '--catalog-dir', tmp, '--limit', '1', '--json']
            def hits(name):
                raw = subprocess.check_output([sys.executable, str(TPL_DIR / name)] + args)
                return json.loads(raw.decode('utf-8'))['hits']
            found = hits('lemvo-peers.py')
            self.assertTrue(found)
            self.assertEqual(found, hits('peer-catalog.py'))
        peers = _load_tpl('lemvo-peers.py', 'lemvo_peers_cli')
        with mock.patch.dict(os.environ, {'LEMVO_ALLOW_EXTERNAL_PEER_REVIEW': ''}), \
                mock.patch.object(peers.shutil, 'which', return_value='/bin/p-accept'), \
                mock.patch.object(peers.subprocess, 'call', return_value=0) as invoke:
            self.assertEqual(peers.main(['evaluate', '--candidate', 'paper draft.pdf']), 2)
            invoke.assert_not_called()
        with mock.patch.dict(os.environ, {'LEMVO_ALLOW_EXTERNAL_PEER_REVIEW': '1'}), \
                mock.patch.object(peers.shutil, 'which', return_value='/bin/p-accept'), \
                mock.patch.object(peers.subprocess, 'call', return_value=2) as invoke:
            self.assertEqual(peers.main(['evaluate', '--candidate', 'paper draft.pdf']), 2)
            invoke.assert_called_once_with(['/bin/p-accept', 'evaluate', '--candidate', 'paper draft.pdf'])

    def test_v36_templates_python36_ast_clean(self):
        drift_path = TREE_ROOT.parent / 'scripts' / 'check-runtime-drift.py'
        if not drift_path.is_file():
            drift_path = TREE_ROOT / 'scripts' / 'check-runtime-drift.py'
        spec = importlib.util.spec_from_file_location('lemvo_v36_drift', str(drift_path))
        drift = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(drift)
        errs = []
        for fname in ('lemvo-lens.py', 'lemvo-peers.py', 'peer-catalog.py', 'insightpro-client.py', 'research-strategy.py', 'work-unit.py', 'runtime-support.py'):
            drift.check_py36_compat(TPL_DIR / fname, errs)
        self.assertEqual(errs, [])

    def test_p1_privacy_blocks_contaminated_and_implicit_outbound_queries_and_refreshes_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _write_sample_peer_catalog(root / 'presets')
            (root / 'logs').mkdir()
            (root / 'turns/t_contam').mkdir(parents=True)
            (root / 'turns/t_implicit').mkdir(parents=True)
            (root / 'turns/t_cache1').mkdir(parents=True)
            (root / 'turns/t_cache2').mkdir(parents=True)
            (root / 'turns/t_hp').mkdir(parents=True)
            (root / 'CHARTER.md').write_text('# Goal\nReduce hallucination.\n', encoding='utf-8')
            (root / 'input.md').write_text('Continue.\n', encoding='utf-8')
            old_cwd = os.getcwd()
            try:
                os.chdir(str(root))
                # A) Contaminated public_query (fictional project codename + path + Chinese + seed) -> ZERO external HTTP!
                (root / 'research-state.yaml').write_text(
                    'project:\n  objective: ProjectOrion internal test\n  public_query: "ProjectOrion /data/secret/train.py 内部想法 seed42 visual contrastive decoding"\n',
                    encoding='utf-8',
                )
                self.strategy.upsert_direction(
                    root, 'D_priv', title='OrionSecretBranch', priority=1, status='probing',
                    public_query='ProjectOrion /data/secret/train.py 内部未公开想法 seed42 visual contrastive decoding',
                    core_hypothesis='ORION_PRIVATE_HYPOTHESIS', probe_budget=2, linked_families=['fam_priv'], set_active=True,
                )
                self.strategy.upsert_direction(root, 'D_bak', title='Backup', priority=2, status='queued')
                # Write completed runs AFTER direction activation so probe_budget=2 is reached inside activation window
                (root / 'logs/experiments.jsonl').write_text(
                    '\n'.join(json.dumps({
                        'exp_id': 'e%d' % i, 'direction_id': 'D_priv', 'family_id': 'fam_priv',
                        'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.50 + 0.01 * i,
                        'outcome': 'DISCARD',
                    }) for i in range(2)) + '\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td = Path('turns/t_contam')
                    plan_c = self.work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                self.assertTrue(plan_c['direction_pivot_suggested'])
                # ZERO bytes sent to external HTTP, yet local offline peer catalog still found VCD peers!
                self.assertEqual(_MockInsightProV36Handler.recorded_queries, [])
                pref_c = json.loads((root / 'turns/t_contam/pivot-prefetched-literature.json').read_text(encoding='utf-8'))
                self.assertEqual(pref_c.get('skipped_reason'), 'contaminated_public_query')
                self.assertEqual(pref_c.get('external_queries'), [])
                self.assertTrue(pref_c.get('peer_hits'))

                # B) Missing explicit public_query -> NEVER sends direction.title, ANOMALY_PROBLEM or project.objective!
                (root / 'research-state.yaml').write_text(
                    'project:\n  objective: ConfidentialProjectDelta internal objective\n',
                    encoding='utf-8',
                )
                self.strategy.upsert_direction(
                    root, 'D_priv', title='ConfidentialTitleAlpha', priority=1, status='probing',
                    public_query='', core_hypothesis='PRIVATE_HYP', probe_budget=2, linked_families=['fam_priv'], set_active=True,
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    out_imp = self.work._prefetch_ideation_literature(
                        {'project.objective': 'ConfidentialProjectDelta internal objective'},
                        self.strategy.analyze(root),
                        [{'kind': 'ANOMALY_PROBLEM', 'statement': 'InternalAnomalyTokenZeta stalled on private split'}],
                        root=root,
                    )
                self.assertEqual(_MockInsightProV36Handler.recorded_queries, [])
                self.assertEqual(out_imp.get('skipped_reason'), 'no_explicit_public_query')

                # C) Changing project.public_query invalidates pivot prefetch cache immediately!
                (root / '.lemvo-pivot-prefetch-cache.json').unlink() if (root / '.lemvo-pivot-prefetch-cache.json').exists() else None
                (root / 'research-state.yaml').write_text(
                    'project:\n  objective: Reduce hallucination\n  public_query: visual contrastive decoding\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td1 = Path('turns/t_cache1')
                    self.work.prepare(td1, Path('input.md'), td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                req1 = ' '.join(_MockInsightProV36Handler.recorded_queries).lower().replace('%20', '+')
                self.assertIn('visual+contrastive+decoding', req1)

                (root / 'research-state.yaml').write_text(
                    'project:\n  objective: Reduce hallucination\n  public_query: speculative decoding verification\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td2 = Path('turns/t_cache2')
                    self.work.prepare(td2, Path('input.md'), td2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                req2 = ' '.join(_MockInsightProV36Handler.recorded_queries).lower().replace('%20', '+')
                self.assertIn('speculative+decoding+verification', req2)
                pref2 = json.loads((root / 'turns/t_cache2/pivot-prefetched-literature.json').read_text(encoding='utf-8'))
                self.assertEqual(pref2['external_queries'], ['speculative decoding verification'])

                # D) Strict hard_pivot path passes active direction public_query cleanly
                (root / 'research-state.yaml').write_text('project:\n  objective: Strict mode test\n', encoding='utf-8')
                self.strategy.upsert_direction(
                    root, 'D_priv', title='StrictBranch', priority=1, status='probing',
                    public_query='mixture of experts routing', probe_budget=2, linked_families=['fam_priv'], set_active=True,
                )
                (root / '.lemvo-strategy-policy.json').write_text(json.dumps({
                    'idea_cadence_logical_runs': 4, 'noise_band': 0.02, 'idea_checkpoint_mode': 'gate',
                }), encoding='utf-8')
                (root / 'logs/experiments.jsonl').write_text(
                    '\n'.join(json.dumps({
                        'exp_id': 'hp_%d' % i, 'direction_id': 'D_priv', 'family_id': 'fam_priv',
                        'intervention_tier': 'T0' if i == 0 else 'T1', 'status': 'completed',
                        'split': 'dev', 'metric': 0.60, 'outcome': 'baseline' if i == 0 else 'NULL',
                    }) for i in range(5)) + '\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_IDEATION_MOCK_TOURNAMENT_JSON': json.dumps({'recommended_candidates': [], 'rationale': 'ok'}),
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td_hp = Path('turns/t_hp')
                    self.work.prepare(td_hp, Path('input.md'), td_hp / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                req_hp = ' '.join(_MockInsightProV36Handler.recorded_queries).lower().replace('%20', '+')
                self.assertIn('mixture+of+experts+routing', req_hp)
                self.assertNotIn('fam_priv', req_hp)
            finally:
                os.chdir(old_cwd)

    def test_p1_peer_enrichment_never_splices_mismatched_arxiv_papers_and_paper_cli_filters_id(self):
        # Exact CVPR 2025 vs CVPR 2024 counterexample (title Jaccard = 0.778)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / 'presets'
            pdir.mkdir()
            manifest = {
                'presets': [
                    {'key': 'cvpr_2025', 'venue': 'CVPR', 'year': 2025, 'filename': 'cvpr_2025.json.gz', 'count': 2},
                ]
            }
            (pdir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
            rows = [
                {
                    'id': 'cvpr25_tta',
                    'title': 'Realistic Test-Time Adaptation of Vision-Language Models',
                    'tier': 'poster',
                    'arxiv_id': '2501.03729',
                    'pdf_url': 'https://openaccess.thecvf.com/cvpr2025/2501.03729.pdf',
                    'keywords': ['test-time adaptation', 'vision-language models'],
                },
                {
                    'id': 'cvpr25_unlabeled',
                    'title': 'Adaptive Vision-Language Alignment at Inference',
                    'tier': 'poster',
                    'pdf_url': 'https://openreview.net/pdf?id=unlabeled123',
                    'keywords': ['vision-language alignment', 'inference'],
                },
            ]
            with gzip.open(str(pdir / 'cvpr_2025.json.gz'), 'wt', encoding='utf-8') as fh:
                json.dump(rows, fh)

            class _FakeWrongPaperSearch(object):
                @staticmethod
                def search_papers(q, limit=5, backend='auto'):
                    if '2501.03729' in q:
                        # Upstream mistakenly returns ONLY the 2024 paper with 0.778 title Jaccard
                        return {
                            'backend': 'mock',
                            'results': [{
                                'paper_id': '2403.18293v1',
                                'title': 'Efficient Test-Time Adaptation of Vision-Language Models',
                                'abstract': 'WRONG 2024 ABSTRACT THAT MUST NEVER BE SPLICED.',
                                'arxiv_url': 'https://arxiv.org/abs/2403.18293',
                            }],
                        }
                    # For unlabeled paper, return two close ambiguous candidates (Jaccard=0.714 each)
                    return {
                        'backend': 'mock',
                        'results': [
                            {'paper_id': '2501.11111', 'title': 'Adaptive Vision-Language Alignment for Inference', 'abstract': 'Cand A', 'arxiv_url': 'https://arxiv.org/abs/2501.11111'},
                            {'paper_id': '2501.22222', 'title': 'Adaptive Vision-Language Alignment during Inference', 'abstract': 'Cand B', 'arxiv_url': 'https://arxiv.org/abs/2501.22222'},
                        ],
                    }

            with mock.patch.object(self.peer, '_load_sibling_module', return_value=_FakeWrongPaperSearch):
                res = self.peer.search_peers(
                    'realistic test-time adaptation vision-language models',
                    venues=['CVPR'], limit=5, catalog_dir=pdir, enrich=2,
                )
            h0 = res['hits'][0]
            self.assertEqual(h0['title'], 'Realistic Test-Time Adaptation of Vision-Language Models')
            # Must preserve original 2501.03729 and NEVER splice 2403.18293 abstract or read_command!
            self.assertEqual(h0['arxiv_id'], '2501.03729')
            self.assertEqual(h0.get('enrichment_status'), 'id_mismatch_skipped')
            self.assertNotIn('abstract', h0)
            self.assertNotIn('read_command', h0)
            self.assertTrue(any('2501.03729' in e for e in res['enrich_errors']))

            # Unlabeled ambiguous hit keeps candidate_links without fabricating arxiv_id/abstract
            with mock.patch.object(self.peer, '_load_sibling_module', return_value=_FakeWrongPaperSearch):
                res_amb = self.peer.search_peers(
                    'adaptive vision-language alignment inference',
                    venues=['CVPR'], limit=5, catalog_dir=pdir, enrich=1,
                )
            ha = res_amb['hits'][0]
            self.assertEqual(ha.get('enrichment_status'), 'ambiguous_candidates_only')
            self.assertNotIn('arxiv_id', ha)
            self.assertNotIn('abstract', ha)
            self.assertEqual(len(ha.get('candidate_links') or []), 2)

        # Single `paper` command formatter filters mixed list response by requested ID
        mixed_resp = {
            'ok': True,
            'data': [
                {'paper_id': 339284, 'arxiv': '2311.16922', 'title': 'VCD Requested Paper', 'insight': {'mechanism': 'VCD mech'}},
                {'paper_id': 999999, 'arxiv': '2401.00001', 'title': 'Unrelated Second Paper', 'insight': {'mechanism': 'Other mech'}},
            ],
        }
        rendered_one = self.ip._format_human('paper', mixed_resp, requested='2311.16922v2')
        self.assertIn('VCD Requested Paper', rendered_one)
        self.assertNotIn('Unrelated Second Paper', rendered_one)

    def test_academic_keyword_preservation_and_year_or_corrupt_catalog_guards(self):
        # Noise filter must NOT eat 'experts' or 'exploration'/'exploitation'
        q_moe = self.peer.inspect_public_query('mixture of experts')
        self.assertEqual(q_moe['status'], 'ok')
        self.assertEqual(q_moe['outbound_query'], 'mixture of experts')
        self.assertIn('experts', q_moe['clean_query'])

        q_ee = self.peer.inspect_public_query('exploration exploitation tradeoff')
        self.assertEqual(q_ee['status'], 'ok')
        self.assertEqual(q_ee['outbound_query'], 'exploration exploitation tradeoff')
        self.assertIn('exploration', q_ee['clean_query'])
        self.assertIn('exploitation', q_ee['clean_query'])

        # Explicit numbered/prefixed IDs and paths are still flagged contaminated
        q_dirty = self.peer.inspect_public_query('mixture of experts exp_01 seed42')
        self.assertTrue(q_dirty['contaminated'])
        self.assertEqual(q_dirty['outbound_query'], '')
        self.assertNotIn('seed42', q_dirty['clean_query'])
        self.assertIn('experts', q_dirty['clean_query'])

        with tempfile.TemporaryDirectory() as tmp:
            cdir = _write_sample_peer_catalog(Path(tmp) / 'presets')
            # Requesting year <= 2022 against 2025-only CVPR catalog MUST return no_year_coverage, NOT 2025!
            res_old = self.peer.search_peers('visual contrastive decoding', venues=['CVPR'], year=2022, catalog_dir=cdir)
            self.assertEqual(res_old['status'], 'no_year_coverage')
            self.assertEqual(res_old['hits'], [])

            # Missing .json.gz -> catalog_missing (not silent no_match)
            (cdir / 'cvpr_2025.json.gz').unlink()
            res_miss = self.peer.search_peers('visual contrastive decoding', venues=['CVPR'], catalog_dir=cdir)
            self.assertFalse(res_miss['ok'])
            self.assertEqual(res_miss['status'], 'catalog_missing')
            self.assertEqual(res_miss['catalogs_searched'], [])

            # Truncated / corrupt .json.gz -> catalog_corrupt (never crashes with EOFError)
            (cdir / 'cvpr_2025.json.gz').write_bytes(b'\x1f\x8b\x08\x00truncated')
            res_bad = self.peer.search_peers('visual contrastive decoding', venues=['CVPR'], catalog_dir=cdir)
            self.assertFalse(res_bad['ok'])
            self.assertEqual(res_bad['status'], 'catalog_corrupt')

            # Mixed valid (NeurIPS) + corrupt (CVPR) -> continues with NeurIPS and reports catalog_warnings
            res_mix = self.peer.search_peers('visual contrastive decoding', venues=['NeurIPS', 'CVPR'], catalog_dir=cdir)
            self.assertTrue(res_mix['ok'])
            self.assertEqual(res_mix['status'], 'ok')
            self.assertTrue(res_mix['hits'])
            self.assertTrue(res_mix.get('catalog_warnings'))

    def test_existing_scout_reused_without_repeating_bootstrap_and_doctor_checks_retrieval_clients(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'literature').mkdir()
            (root / 'turns/t_boot').mkdir(parents=True)
            (root / 'CHARTER.md').write_text('# Goal\nReduce hallucination.\n', encoding='utf-8')
            (root / 'research-state.yaml').write_text('project:\n  objective: Reduce hallucination\nresearch_plan:\n  stage: exploration\n', encoding='utf-8')
            (root / 'input.md').write_text('Start exploration.\n', encoding='utf-8')
            (root / 'literature/scout-initial.md').write_text('# Paper x InsightPro Scout\nFound VCD and Mirage papers.\n' * 3, encoding='utf-8')
            old_cwd = os.getcwd()
            try:
                os.chdir(str(root))
                td = Path('turns/t_boot')
                self.work.prepare(td, Path('input.md'), td / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                prompt_txt = (td / 'prompt.md').read_text(encoding='utf-8')
            finally:
                os.chdir(old_cwd)
            self.assertIn('OPEN-EXPLORATION NEXT STEP (existing scout note(s) detected)', prompt_txt)
            self.assertNotIn('OPEN-EXPLORATION SCOUTING WORKFLOW', prompt_txt)

            # Doctor check detects missing insightpro-client.py / peer-catalog.py in an isolated copy
            iso_dir = root / 'iso_tpl'
            iso_dir.mkdir()
            for f in TPL_DIR.iterdir():
                if f.is_file() and f.name not in ('insightpro-client.py', 'peer-catalog.py'):
                    (iso_dir / f.name).write_bytes(f.read_bytes())
            spec_rs = importlib.util.spec_from_file_location('lemvo_v36_rsup', str(TPL_DIR / 'runtime-support.py'))
            rsup = importlib.util.module_from_spec(spec_rs)
            spec_rs.loader.exec_module(rsup)
            import io
            buf = io.StringIO()
            with mock.patch('sys.stdout', buf):
                rsup.doctor(str(iso_dir / 'lemvo-run.sh'))
            rep = json.loads(buf.getvalue())
            self.assertFalse(rep['complete_bundle'])
            self.assertFalse(rep['retrieval_capabilities']['insightpro_client'])
            self.assertFalse(rep['retrieval_capabilities']['peer_catalog_script'])
            self.assertTrue(rep['retrieval_capabilities']['offline_ready_without_catalog'])

    def test_p1_legacy_search_keywords_local_only_and_clean_model_version_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _write_sample_peer_catalog(root / 'presets')
            (root / 'logs').mkdir()
            (root / 'turns/t_kw1').mkdir(parents=True)
            (root / 'turns/t_kw2').mkdir(parents=True)
            (root / 'CHARTER.md').write_text('# Goal\nReduce hallucination.\n', encoding='utf-8')
            (root / 'input.md').write_text('Continue.\n', encoding='utf-8')
            old_cwd = os.getcwd()
            try:
                os.chdir(str(root))
                # 1) Legacy project.search_keywords ONLY -> ZERO external HTTP requests!
                (root / 'research-state.yaml').write_text(
                    'project:\n  objective: Reduce hallucination\n  search_keywords: internal ProjectViolet unpublished preference objective\n',
                    encoding='utf-8',
                )
                self.strategy.upsert_direction(
                    root, 'D_kw', title='Visual Contrastive Decoding', priority=1, status='probing',
                    probe_budget=1, linked_families=['fam_kw'], set_active=True,
                )
                self.strategy.upsert_direction(root, 'D_bak', title='Backup', priority=2, status='queued')
                (root / 'logs/experiments.jsonl').write_text(
                    json.dumps({'exp_id': 'e0', 'direction_id': 'D_kw', 'family_id': 'fam_kw', 'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.5, 'outcome': 'DISCARD'}) + '\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td1 = Path('turns/t_kw1')
                    self.work.prepare(td1, Path('input.md'), td1 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                self.assertEqual(_MockInsightProV36Handler.recorded_queries, [])

                # 2) BOTH direction.public_query AND legacy project.search_keywords -> ONLY public_query leaves machine!
                self.strategy.upsert_direction(
                    root, 'D_kw', title='Visual Contrastive Decoding', priority=1, status='probing',
                    public_query='visual contrastive decoding', probe_budget=1, linked_families=['fam_kw'], set_active=True,
                )
                (root / 'logs/experiments.jsonl').write_text(
                    '\n'.join(json.dumps({
                        'exp_id': 'e%d' % i, 'direction_id': 'D_kw', 'family_id': 'fam_kw',
                        'tier': 'T2', 'status': 'completed', 'split': 'dev', 'metric': 0.5, 'outcome': 'DISCARD',
                    }) for i in range(2)) + '\n',
                    encoding='utf-8',
                )
                _MockInsightProV36Handler.recorded_queries = []
                with mock.patch.dict(os.environ, {
                    'INSIGHTPRO_API_BASE_URL': self.base_url,
                    'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '0',
                    'LEMVO_PEER_CATALOG_DIR': str(cdir),
                }):
                    td2 = Path('turns/t_kw2')
                    self.work.prepare(td2, Path('input.md'), td2 / 'prompt.md', 'codex', '.autoloop-session-id', run_pi_arbiter=False)
                joined = ' '.join(_MockInsightProV36Handler.recorded_queries).lower().replace('%20', '+')
                self.assertIn('visual+contrastive+decoding', joined)
                self.assertNotIn('projectviolet', joined)
                self.assertNotIn('unpublished', joined)
            finally:
                os.chdir(old_cwd)

        # 3) Clean model versions & slash academic terms pass; emails and .safetensors are blocked
        for ok_q in ('Qwen3.5 visual grounding', 'Llama 3.1 quantization', 'image/text retrieval'):
            info = self.peer.inspect_public_query(ok_q)
            self.assertEqual(info['status'], 'ok', ok_q)
            self.assertEqual(info['outbound_query'], ok_q)
        for bad_q in ('alice@lab.org visual contrastive decoding', 'model.safetensors visual contrastive decoding'):
            info = self.peer.inspect_public_query(bad_q)
            self.assertTrue(info['contaminated'], bad_q)
            self.assertEqual(info['outbound_query'], '')

    def test_p2_no_arxiv_id_requires_unique_exact_title_and_rejects_near_or_multi_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / 'presets'
            pdir.mkdir()
            manifest = {'presets': [{'key': 'neurips_2025', 'venue': 'NeurIPS', 'year': 2025, 'filename': 'neurips_2025.json.gz', 'count': 2}]}
            (pdir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
            rows = [
                {
                    'id': 'nips25_ac',
                    'title': 'On the Convergence of Single-Timescale Actor-Critic',
                    'tier': 'poster',
                    'pdf_url': 'https://openreview.net/pdf?id=orig_neurips_2025',
                    'keywords': ['actor-critic', 'single-timescale', 'convergence'],
                },
                {
                    'id': 'nips25_dup',
                    'title': 'Exact Duplicate Title Paper',
                    'tier': 'poster',
                    'pdf_url': 'https://openreview.net/pdf?id=orig_dup_2025',
                    'keywords': ['exact duplicate title'],
                },
            ]
            with gzip.open(str(pdir / 'neurips_2025.json.gz'), 'wt', encoding='utf-8') as fh:
                json.dump(rows, fh)

            class _NearAndMultiFake(object):
                @staticmethod
                def search_papers(q, limit=5, backend='auto'):
                    if 'Actor-Critic' in q:
                        # 0.889 Jaccard near-match from ICML 2025 -> MUST NOT auto-enrich!
                        return {
                            'backend': 'mock',
                            'results': [{
                                'paper_id': '2505.99999v1',
                                'title': 'On the Convergence of Continuous Single-timescale Actor-critic',
                                'abstract': 'WRONG ICML CONTINUOUS ABSTRACT.',
                                'arxiv_url': 'https://arxiv.org/abs/2505.99999',
                            }],
                        }
                    # Exact title but TWO distinct IDs -> MUST NOT pick first!
                    return {
                        'backend': 'mock',
                        'results': [
                            {'paper_id': '2501.11111', 'title': 'Exact Duplicate Title Paper', 'abstract': 'ID 1', 'arxiv_url': 'https://arxiv.org/abs/2501.11111'},
                            {'paper_id': '2501.22222', 'title': 'Exact Duplicate Title Paper', 'abstract': 'ID 2', 'arxiv_url': 'https://arxiv.org/abs/2501.22222'},
                        ],
                    }

            with mock.patch.object(self.peer, '_load_sibling_module', return_value=_NearAndMultiFake):
                r_near = self.peer.search_peers('convergence single-timescale actor-critic', venues=['NeurIPS'], limit=2, catalog_dir=pdir, enrich=1)
                r_dup = self.peer.search_peers('exact duplicate title paper', venues=['NeurIPS'], limit=2, catalog_dir=pdir, enrich=1)

            h_near = r_near['hits'][0]
            self.assertEqual(h_near['enrichment_status'], 'ambiguous_candidates_only')
            self.assertNotIn('arxiv_id', h_near)
            self.assertNotIn('abstract', h_near)
            self.assertNotIn('read_command', h_near)
            self.assertEqual(h_near['pdf_url'], 'https://openreview.net/pdf?id=orig_neurips_2025')
            self.assertEqual(len(h_near.get('candidate_links') or []), 1)

            h_dup = r_dup['hits'][0]
            self.assertEqual(h_dup['enrichment_status'], 'multiple_exact_ids_skipped')
            self.assertNotIn('arxiv_id', h_dup)
            self.assertNotIn('abstract', h_dup)
            self.assertEqual(len(h_dup.get('candidate_links') or []), 2)

            # Platform summary_snippet (without abstract) is labeled as platform-summary, not raw Abstract
            class _SummaryOnlyFake(object):
                @staticmethod
                def search_papers(q, limit=5, backend='auto'):
                    return {'backend': 'mock', 'results': [{
                        'paper_id': '2410.08868v2',
                        'title': 'On the Convergence of Single-Timescale Actor-Critic',
                        'summary_snippet': 'Platform overview summary text.',
                    }]}

            with mock.patch.object(self.peer, '_load_sibling_module', return_value=_SummaryOnlyFake):
                r_ok = self.peer.search_peers('convergence single-timescale actor-critic', venues=['NeurIPS'], limit=2, catalog_dir=pdir, enrich=1)
            h_ok = r_ok['hits'][0]
            self.assertEqual(h_ok['enrichment_status'], 'enriched')
            self.assertEqual(h_ok['arxiv_id'], '2410.08868v2')
            self.assertTrue(h_ok['abstract_source'].startswith('platform-summary:'))
            rendered = self.peer._format_human('search', r_ok)
            self.assertIn('Platform summary (platform-summary:', rendered)

        # _paper_matches rejects single missing-arxiv card when arXiv ID was requested, and deduplicates versions
        missing_ax = [{'paper_id': 77, 'title': 'Missing Arxiv Field'}]
        self.assertEqual(list(self.ip._paper_matches(missing_ax, requested='2311.16922')), [])
        dup_versions = [
            {'paper_id': 339284, 'arxiv': '2311.16922v1', 'title': 'VCD v1'},
            {'paper_id': 339284, 'arxiv': '2311.16922v2', 'title': 'VCD v2'},
        ]
        self.assertEqual(len(list(self.ip._paper_matches(dup_versions, requested='2311.16922'))), 1)

    def test_dead_proxy_direct_fallback_rebuilds_request_and_preserves_404(self):
        ps_mod = _load_tpl('paper-search.py', 'lemvo_v36_paper_search_proxy_test')
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(('127.0.0.1', 0))
        dead_port = sock.getsockname()[1]
        sock.close()
        dead_proxy = 'http://127.0.0.1:%d' % dead_port
        import urllib.request
        from unittest import mock
        for guard in (mock.patch.object(urllib.request, '_opener', None),
                      mock.patch.object(urllib.request, 'proxy_bypass', return_value=False)):
            guard.start()
            self.addCleanup(guard.stop)
        env_patch = {
            'http_proxy': dead_proxy,
            'https_proxy': dead_proxy,
            'HTTP_PROXY': dead_proxy,
            'HTTPS_PROXY': dead_proxy,
            'all_proxy': '',
            'ALL_PROXY': '',
            'no_proxy': '',
            'NO_PROXY': '',
        }
        with mock.patch.dict(os.environ, env_patch):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                # 1) InsightPro 200 OK succeeds directly after dead proxy mutates initial Request.host
                client = self.ip.InsightProClient(base_url=self.base_url, root=root, timeout=3, retries=0, use_cache=False)
                r_ax = client.paper('2311.16922')
                self.assertIsInstance(r_ax['data'], list)
                self.assertEqual(r_ax['data'][0]['paper_id'], 339284)

                # 2) InsightPro 404 after dead-proxy fallback preserves 'HTTP 404:' format and does NOT retry
                before_hits = len(_MockInsightProV36Handler.recorded_queries)
                client_404 = self.ip.InsightProClient(base_url=self.base_url, root=root, timeout=3, retries=2, use_cache=False)
                with self.assertRaises(self.ip.InsightProError) as ctx_404:
                    client_404.paper('2599.99999')
                self.assertIn('HTTP 404', str(ctx_404.exception))
                self.assertEqual(len(_MockInsightProV36Handler.recorded_queries) - before_hits, 1)

                # 3) paper-search.py direct fallback succeeds on 200 and propagates HTTPError on 404
                raw_ok = ps_mod._http_get(self.base_url + '/api/v1/papers/339284', timeout=3)
                self.assertIn('339284', raw_ok)
                with self.assertRaises(urllib.error.HTTPError) as ps_404:
                    ps_mod._http_get(self.base_url + '/api/v1/papers/by-arxiv?id=2599.99999', timeout=3)
                self.assertEqual(ps_404.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
