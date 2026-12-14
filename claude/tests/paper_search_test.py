#!/usr/bin/env python3
"""Offline unit tests for paper-search.py and constructive literature wiring in work-unit.py."""
import importlib.util
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error


HERE = Path(__file__).resolve().parent
TPL_DIR = HERE.parent / 'skills/research-orchestrator/templates'
if not TPL_DIR.is_dir():
    TPL_DIR = HERE
PAPER_SEARCH_PATH = TPL_DIR / 'paper-search.py'
WORK_UNIT_PATH = TPL_DIR / 'work-unit.py'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ps = _load(PAPER_SEARCH_PATH, 'paper_search_mod')
work = _load(WORK_UNIT_PATH, 'work_unit_lit_mod')


class PaperSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = Path.cwd()
        self.root = Path(self.tmp.name)
        os.chdir(self.root)
        self.orig_http_get = ps._http_get
        self.orig_environ = {
            k: os.environ.get(k)
            for k in (
                'LEMVO_MESSAGE_KIND', 'LEMVO_CURRENT_MESSAGE_PATH',
                'LEMVO_MACRO_REVIEW_THRESHOLD', 'LEMVO_MACRO_REVIEW_MODE',
                'LEMVO_RESOURCE_WAKE', 'http_proxy', 'https_proxy',
            )
        }
        for k in self.orig_environ:
            os.environ.pop(k, None)

    def tearDown(self):
        ps._http_get = self.orig_http_get
        os.chdir(self.old_cwd)
        for k, v in self.orig_environ.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_normalize_paper_id_formats(self):
        self.assertEqual(ps.normalize_paper_id('2609.16567'), '2609.16567')
        self.assertEqual(ps.normalize_paper_id('arXiv:2609.16567v2'), '2609.16567v2')
        self.assertEqual(ps.normalize_paper_id('https://arxiv.org/abs/2609.16567'), '2609.16567')
        self.assertEqual(ps.normalize_paper_id('https://arxiv.org/pdf/2609.16567v2.pdf'), '2609.16567v2')
        self.assertEqual(ps.normalize_paper_id('https://arxiv.org/html/2609.16567v1/'), '2609.16567v1')
        self.assertEqual(ps.normalize_paper_id('https://www.alphaxiv.org/abs/2609.16567.md?foo=1'), '2609.16567')
        self.assertEqual(ps.normalize_paper_id('https://www.alphaxiv.org/overview/2609.16567.md'), '2609.16567')
        self.assertEqual(ps.normalize_paper_id('https://arxiv.org/abs/cs/0501001v1'), 'cs/0501001v1')

    def test_search_cascades_alphaxiv_v1_v2_to_arxiv_atom(self):
        # 1) alphaXiv v1 rich path
        v1_payload = [{
            'canonical_id': '2609.16567',
            'title': 'Counterfactual Visual Calibration',
            'abstract': 'We align visual counterfactual gradients with foreground masks.',
            'full_authors': [{'full_name': 'Alice Smith'}, {'full_name': 'Bob Chen'}],
            'publication_date': '2026-09-15T00:00:00Z',
            'citations_count': 12,
            'github_url': 'https://github.com/example/cvc',
            'topics': ['VQA', 'Counterfactuals'],
        }]
        ps._http_get = lambda url, accept='*/*', timeout=15: json.dumps(v1_payload)
        res = ps.search_papers('counterfactual VQA', limit=3)
        self.assertEqual(res['backend'], 'alphaxiv-v1')
        self.assertEqual(res['results'][0]['paper_id'], '2609.16567')
        self.assertEqual(res['results'][0]['github_url'], 'https://github.com/example/cvc')
        md = ps.format_search_markdown(res)
        self.assertIn('Constructive use only', md)
        self.assertIn('never use partial overlap to veto', md)

        # 2) alphaXiv v1 fails -> falls back cleanly to v2 fast search
        def v2_only(url, accept='*/*', timeout=15):
            if '/v1/search/paper' in url:
                raise RuntimeError('v1 down')
            return json.dumps([{'paperId': '2501.09999', 'title': 'Fast Fallback Paper', 'snippet': 'Snippet text', 'link': '/abs/2501.09999'}])

        ps._http_get = v2_only
        res2 = ps.search_papers('fast query', limit=3)
        self.assertEqual(res2['backend'], 'alphaxiv-v2')
        self.assertEqual(res2['results'][0]['paper_id'], '2501.09999')

        # 3) alphaXiv v1 + v2 fail -> falls back cleanly to arXiv Atom XML
        atom_xml = '''<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2402.01234v1</id>
            <published>2024-02-02T00:00:00Z</published>
            <title>Atom Fallback Counterfactual Learning</title>
            <summary>Uses latent causal intervention for VLM robustness.</summary>
            <author><name>Jane Doe</name></author>
          </entry>
        </feed>'''

        def atom_only(url, accept='*/*', timeout=15):
            if 'api.alphaxiv.org' in url:
                raise urllib.error.URLError('timeout')
            return atom_xml

        ps._http_get = atom_only
        res3 = ps.search_papers('latent causal intervention', limit=3)
        self.assertEqual(res3['backend'], 'arxiv-atom')
        self.assertEqual(res3['results'][0]['paper_id'], '2402.01234v1')
        self.assertEqual(res3['results'][0]['authors'], ['Jane Doe'])

    def test_read_sections_query_html_fallback_and_atomic_save(self):
        sample_md = (
            '# Paper Title\n\nIntro paragraph.\n\n'
            '## 2 Related Work\n\nPrior stuff.\n\n'
            '## 3 Method: Counterfactual Margin Transport\n\n'
            'We compute foreground delta representations rho_fg.\n\n'
            'Then we apply an asymmetric ranking loss over matched pairs.\n\n'
            '## 4 Experiments\n\nTables and plots.'
        )

        def fake_get(url, accept='*/*', timeout=15):
            if '/overview/' in url:
                return '# Overview Title\n\n## Summary\n\nCompact overview text describing key idea.'
            if '/abs/' in url and url.endswith('.md'):
                return sample_md
            raise RuntimeError('unexpected ' + url)

        ps._http_get = fake_get

        ov = ps.read_paper('2609.16567', mode='auto')
        self.assertEqual(ov['source'], 'alphaxiv-overview-md')
        self.assertIn('Compact overview', ov['content'])

        sec = ps.read_paper('2609.16567', mode='auto', section='Method')
        self.assertEqual(sec['source'], 'alphaxiv-full-md')
        self.assertIn('asymmetric ranking loss', sec['content'])
        self.assertNotIn('Tables and plots', sec['content'])

        miss = ps.read_paper('2609.16567', mode='full', section='NonExistentHeading')
        self.assertIn('Available headings:', miss['content'])
        self.assertIn('3 Method: Counterfactual Margin Transport', miss['content'])

        qry = ps.read_paper('2609.16567', mode='full', query='asymmetric ranking')
        self.assertIn('asymmetric ranking loss', qry['content'])
        self.assertIn('[Section: 3 Method: Counterfactual Margin Transport]', qry['content'])

        # Test arXiv HTML fallback when alphaXiv .md fails
        def html_only(url, accept='*/*', timeout=15):
            if 'alphaxiv.org' in url:
                raise RuntimeError('404')
            return (
                '<html><head><style>.x{}</style></head><body>'
                '<nav>Nav junk</nav>'
                '<h1>HTML Paper Title</h1>'
                '<h2>2 Approach</h2>'
                '<p>We decouple visual attention heads during decoding.</p>'
                '</body></html>'
            )

        ps._http_get = html_only
        hf = ps.read_paper('2609.16567', mode='full', section='Approach')
        self.assertEqual(hf['source'], 'arxiv-html')
        self.assertIn('decouple visual attention heads', hf['content'])
        self.assertNotIn('Nav junk', hf['content'])

        # Test atomic --save via main() with patched _http_get
        ps._http_get = fake_get
        rc = ps.main(['read', '2609.16567', '--section', 'Method', '--save', 'literature/note.md'])
        self.assertEqual(rc, 0)
        saved = Path('literature/note.md')
        self.assertTrue(saved.is_file())
        self.assertIn('asymmetric ranking loss', saved.read_text(encoding='utf-8'))

    def test_similar_papers_and_proxy_direct_retry(self):
        sim_payload = [{
            'canonical_id': '2601.00002',
            'title': 'Adjacent Causal Adapter',
            'abstract': 'Modulates cross-attention layers for counterfactual shifts.',
            'authors': [{'name': 'Linus Lee'}],
            'publication_date': '2026-01-10',
        }]
        ps._http_get = lambda url, accept='*/*', timeout=15: json.dumps(sim_payload)
        res = ps.similar_papers('https://arxiv.org/abs/2609.16567', limit=2)
        self.assertEqual(res['backend'], 'alphaxiv-similar')
        self.assertEqual(res['results'][0]['paper_id'], '2601.00002')

        # Test _http_get proxy -> direct retry without real network
        os.environ['http_proxy'] = 'http://127.0.0.1:59999'
        calls = []

        class _FakeResp:
            def __init__(self, body):
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self._body

        orig_urlopen = ps.urllib.request.urlopen
        orig_build_opener = ps.urllib.request.build_opener

        def fail_urlopen(req, timeout=15):
            calls.append('proxy')
            raise urllib.error.URLError('dead proxy')

        class _DirectOpener:
            def open(self, req, timeout=15):
                calls.append('direct')
                return _FakeResp(b'{"ok": true}')

        ps.urllib.request.urlopen = fail_urlopen
        ps.urllib.request.build_opener = lambda *handlers: _DirectOpener()
        try:
            body = self.orig_http_get('https://api.alphaxiv.org/test')
        finally:
            ps.urllib.request.urlopen = orig_urlopen
            ps.urllib.request.build_opener = orig_build_opener
        self.assertEqual(body, '{"ok": true}')
        self.assertEqual(calls, ['proxy', 'direct'])

    def test_dead_proxy_direct_fallback_rebuilds_request_real_urllib(self):
        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path == '/ok':
                    raw = b'{"direct_ok": true}'
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    raw = b'{"error": "missing"}'
                    self.send_response(404)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        server = HTTPServer(('127.0.0.1', 0), _Handler)
        srv_port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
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
        old_env = {k: os.environ.get(k) for k in env_patch}
        try:
            for k, v in env_patch.items():
                if v:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)
            # Confirm real urllib mutates req.host on the dead proxy before fallback succeeds.
            body = self.orig_http_get('http://127.0.0.1:%d/ok' % srv_port, timeout=3)
            self.assertEqual(json.loads(body), {'direct_ok': True})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.orig_http_get('http://127.0.0.1:%d/missing' % srv_port, timeout=3)
            self.assertEqual(ctx.exception.code, 404)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            server.shutdown()
            server.server_close()

    def test_work_unit_surfaces_literature_on_plateau_and_ideation_only(self):
        # 1) Normal initial experiment turn without plateau must NOT surface literature noise
        Path('research-state.yaml').write_text('project:\n  objective: Improve VQA accuracy\nprep:\n  next_min_probe: Run baseline eval\n', encoding='utf-8')
        Path('inp.md').write_text('run baseline', encoding='utf-8')
        td0 = Path('turns/t0')
        td0.mkdir(parents=True)
        plan0 = work.prepare(td0, 'inp.md', td0 / 'out0.md', 'claude')
        self.assertFalse(plan0.get('literature_inspiration_surfaced'))
        self.assertNotIn('CONSTRUCTIVE LITERATURE INSPIRATION', (td0 / 'out0.md').read_text(encoding='utf-8'))

        # 2) Plateau / macro_review turn + literature/*.md notes MUST surface grounded-ideation, paper-search.py & note refs
        (self.root / 'literature').mkdir()
        (self.root / 'literature/counterfactual-margin.md').write_text('# Notes\nMethod delta\n', encoding='utf-8')
        (self.root / '.lemvo-strategy-policy.json').write_text(
            json.dumps({'macro_review_threshold': 3, 'macro_review_mode': 'gate', 'noise_band': 0.05}),
            encoding='utf-8',
        )
        (self.root / 'logs').mkdir()
        rows = [
            {'exp_id': 'base', 'family_id': 'sft', 'intervention_tier': 'T0', 'metric': 0.50, 'outcome': 'baseline'},
            {'exp_id': 'sft_1', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.51, 'outcome': 'KEEP'},
            {'exp_id': 'sft_2', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.512, 'outcome': 'NULL'},
            {'exp_id': 'sft_3', 'family_id': 'sft', 'intervention_tier': 'T1', 'metric': 0.511, 'outcome': 'NULL'},
        ]
        (self.root / 'logs/experiments.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        td1 = Path('turns/t1')
        td1.mkdir(parents=True)
        plan1 = work.prepare(td1, 'inp.md', td1 / 'out1.md', 'claude')
        self.assertTrue(plan1['macro_review_triggered'])
        self.assertTrue(plan1['literature_inspiration_surfaced'])
        unit1 = work.load(td1 / 'work-unit.json')
        self.assertIn('shared-references/grounded-ideation.md', unit1['relevant_skill_paths'])
        self.assertIn('shared-references/neighbor-to-method.md', unit1['relevant_skill_paths'])
        self.assertTrue(any(r['path'] == 'literature/counterfactual-margin.md' for r in unit1['source_refs']))
        prompt1 = (td1 / 'out1.md').read_text(encoding='utf-8')
        self.assertIn('CONSTRUCTIVE LITERATURE INSPIRATION', prompt1)
        self.assertIn('paper-search.py search', prompt1)
        self.assertIn('NO post-breakthrough check, NO novelty-veto', prompt1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
