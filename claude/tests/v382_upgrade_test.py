"""Comprehensive Lemvo 3.8.2 regression & capability tests (Python 3.6+, offline)."""
import calendar
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock
import zipfile

T = Path(os.environ.get(
    'LEMVO_TEMPLATE_ROOT',
    str(Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'),
)).resolve()
if str(T) not in sys.path:
    sys.path.insert(0, str(T))


def load_tpl(name):
    mod_name = 'v382_test_' + name.replace('-', '_')
    spec = importlib.util.spec_from_file_location(mod_name, str(T / (name + '.py')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rt = load_tpl('runtime-support')
st = load_tpl('research-strategy')
ev = st._ev
wu = load_tpl('work-unit')
rb = load_tpl('research-brief')
peer = load_tpl('research-colleague')
lp = load_tpl('lemvo-peers')
pp = load_tpl('paper-pipeline')


class Lemvo382UpgradeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.root))
        (self.root / 'logs').mkdir(exist_ok=True)
        (self.root / 'turns').mkdir(exist_ok=True)
        (self.root / '.lemvo-mode').write_text('unattended\n', encoding='utf-8')
        self._env = mock.patch.dict(os.environ, {
            'LEMVO_QUOTA_DIR': str(self.root / 'quota-state'),
            'LEMVO_QUOTA_ACCOUNT': 'test-kimi-acct',
            'LEMVO_QUOTA_PROVIDER': 'kimi-provider',
            'LEMVO_ENGINE_TAG': 'claude',
            'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1',
            'LEMVO_COLLEAGUE': 'off',
            'LEMVO_QUOTA_PROBE': '0',
        })
        self._env.start()
        self.addCleanup(self._env.stop)

    # ── 1. Order-independent primary_metric & parallel scopes ──
    def test_order_independent_primary_metric_and_parallel_scopes(self):
        rows = [
            dict(exp_id='diag_js', status='completed', split='dev', metric_name='attention_js', metric=0.11, purpose='diagnostic'),
            dict(exp_id='main_acc', status='completed', split='dev', metric_name='transfer_acc', metric=0.72),
        ]
        # Multiple metrics without declared primary -> order-invariant None + parallel_scopes
        snaps = []
        for order in (rows, list(reversed(rows))):
            (self.root / 'logs/experiments.jsonl').write_text(
                ''.join(json.dumps(r) + '\n' for r in order), encoding='utf-8',
            )
            snaps.append(st.analyze(self.root))
        self.assertIsNone(snaps[0]['primary_metric'])
        self.assertIsNone(snaps[1]['primary_metric'])
        self.assertEqual(snaps[0]['parallel_scopes'], snaps[1]['parallel_scopes'])
        self.assertEqual(len(snaps[0]['parallel_scopes']), 2)

        # Single non-diagnostic metric + separate diagnostic metric -> non-diagnostic resolves cleanly
        rows_single = [
            dict(exp_id='r1', status='completed', split='dev', metric_name='transfer_acc', metric=0.68),
            dict(exp_id='r2', status='completed', split='test', metric_name='transfer_acc', metric=0.71),
        ]
        for order in (rows_single, list(reversed(rows_single))):
            (self.root / 'logs/experiments.jsonl').write_text(
                ''.join(json.dumps(r) + '\n' for r in order), encoding='utf-8',
            )
            snap = st.analyze(self.root)
            self.assertEqual(snap['primary_metric'], 'transfer_acc')

    # ── 2. Project progress attribution & diagnostic counterexamples in brief ──
    def test_project_progress_and_brief_diagnostic_visibility(self):
        prev = {'project_progress': {'work_since_target': 5, 'ancillary_turns': 5}}
        goal = 'Construct a new method for real dev benchmark X'
        # Unrelated dataset + diagnostic must NOT reset work_since_target
        p_unrel = ev.project_progress(
            prev, goal, 'accuracy',
            [dict(status='completed', dataset='Y', split='dev', purpose='diagnostic', metric_name='accuracy', metric=0.4)],
            [], True, False, True, False, 't2',
        )
        self.assertFalse(p_unrel['target_changed'])
        self.assertEqual(p_unrel['work_since_target'], 6)
        self.assertEqual(p_unrel['progress_kind'], 'diagnostic_observation')

        # Probe flag alone must NOT reset target_changed
        p_probe = ev.project_progress(
            prev, goal, 'accuracy',
            [dict(split='dev', probe_validated=True)],
            [], True, False, True, False, 't3',
        )
        self.assertFalse(p_probe['target_changed'])
        self.assertEqual(p_probe['work_since_target'], 6)

        # Matching real dev benchmark X DOES reset target_changed
        p_ok = ev.project_progress(
            prev, goal, 'accuracy',
            [dict(status='completed', dataset='X', split='dev', metric_name='accuracy', metric=0.61)],
            [], True, False, True, False, 't4',
        )
        self.assertTrue(p_ok['target_changed'])
        self.assertEqual(p_ok['work_since_target'], 0)
        self.assertEqual(p_ok['progress_kind'], 'target_measurement')

        # Brief keeps formal series pure while surfacing diagnostic counterexamples
        reg = dict(exp_id='main', scope=['X', 'dev', 'accuracy', 'maximize'], metric=0.72, is_baseline=True, diagnostic=False)
        diag = dict(reg, exp_id='contrast_drop', metric=0.30, is_baseline=False, diagnostic=True, outcome='large drop on visual subset')
        b = ev.brief([reg, diag])
        self.assertEqual(b['series'][0]['latest']['id'], 'main')
        self.assertEqual(b['series'][0]['separate_diagnostics'], 1)
        self.assertTrue(b['series'][0].get('diagnostic_highlights'))
        self.assertEqual(b['series'][0]['diagnostic_highlights'][0]['id'], 'contrast_drop')
        self.assertAlmostEqual(b['series'][0]['diagnostic_highlights'][0]['delta_vs_reference'], -0.42, places=4)
        self.assertTrue(b.get('notable_contrasts'))

    # ── 3. Paper matrix deliverable verification (no false completion on missing/stale files) ──
    def test_paper_matrix_requires_real_created_or_updated_deliverable(self):
        td = self.root / 'turns/t_pm1'
        td.mkdir(parents=True)
        bp_init = dict(status='pending_execution', turn_id='t0', derived_kind='paper_matrix',
                       derived_next_task='Fill in matched controls.')
        wu.ACTIVE_BLUEPRINT.write_text(json.dumps(bp_init), encoding='utf-8')
        # Case A: nonexistent artifact_refs must NOT verify
        res = wu.clean_result(dict(status='completed', summary='Done', artifact_refs=['missing-file.md']), td, 0)
        wu._settle_active_blueprint(td, {'blueprint_dispatched_turn_id': 't0'}, res, st)
        bp = json.loads(wu.ACTIVE_BLUEPRINT.read_text(encoding='utf-8'))
        self.assertEqual(bp['status'], 'pending_execution')
        self.assertFalse(bp['deliverable_verified'])
        self.assertIn('missing-file.md', bp.get('missing_artifact_refs', []))

        # Case B: stale pre-existing EVIDENCE_MATRIX.md untouched in this turn must NOT verify
        (self.root / 'paper').mkdir(exist_ok=True)
        em = self.root / 'paper/EVIDENCE_MATRIX.md'
        em.write_text('# Old matrix\n' + ('row | val\n' * 15), encoding='utf-8')
        old_sha = wu._file_sha256_short(em)
        wu.ACTIVE_BLUEPRINT.write_text(json.dumps(bp_init), encoding='utf-8')
        res2 = wu.clean_result(dict(status='completed', summary='No change', artifact_refs=[]), td, 0)
        wu._settle_active_blueprint(td, {'blueprint_dispatched_turn_id': 't0', 'pre_turn_matrix_sha256': old_sha}, res2, st)
        bp2 = json.loads(wu.ACTIVE_BLUEPRINT.read_text(encoding='utf-8'))
        self.assertEqual(bp2['status'], 'pending_execution')
        self.assertFalse(bp2['deliverable_verified'])

        # Case C: genuinely updated EVIDENCE_MATRIX.md closes formatting deliverable while keeping scientific_evidence_backed=False
        em.write_text('# Updated matrix\n| Arm | Dev | Test |\n|---|---|---|\n| VGS | 0.72 | 0.74 |\n' + ('x' * 80), encoding='utf-8')
        res3 = wu.clean_result(dict(status='completed', summary='Updated matrix', artifact_refs=['paper/EVIDENCE_MATRIX.md']), td, 0)
        wu._settle_active_blueprint(td, {'blueprint_dispatched_turn_id': 't0', 'pre_turn_matrix_sha256': old_sha}, res3, st)
        bp3 = json.loads(wu.ACTIVE_BLUEPRINT.read_text(encoding='utf-8'))
        self.assertEqual(bp3['status'], 'executed')
        self.assertTrue(bp3['deliverable_verified'])
        self.assertFalse(bp3['scientific_evidence_backed'])
        self.assertEqual(bp3['completion_basis'], 'paper_matrix_document_updated')

    # ── 4. Kimi 5-hour rolling window quota recovery without fake reset_epoch ──
    def test_kimi_rolling_window_quota_shared_backoff_and_single_probe(self):
        kimi_err = ("API Error: Request rejected (429) · You've reached your 5-hour usage limit. "
                    "Your quota will reset when the current 5-hour window ends.")
        self.assertEqual(rt.service_kind(kimi_err), 'quota')
        self.assertIsNone(rt._quota_reset(kimi_err, time.time()))
        info = rt._quota_window_info(kimi_err, time.time())
        self.assertEqual(info, {'mode': 'window', 'window_sec': 18000})

        # Permanent errors remain 'account'
        self.assertEqual(rt.service_kind('HTTP 401 unauthorized invalid api key'), 'account')
        self.assertEqual(rt.service_kind('HTTP 429 insufficient_quota billing exhausted'), 'account')
        # Retry-After seconds -> reset_epoch
        now = 1700000000
        ra_info = rt._quota_window_info('HTTP 429 rate_limit Retry-After: 420', now)
        self.assertEqual(ra_info, {'mode': 'reset_epoch', 'reset_epoch': now + 420})

        # Window backoff stores NO fake reset_epoch and grants only 1 leader probe
        with mock.patch.dict(os.environ, {'LEMVO_QUOTA_WINDOW_BACKOFF_BASE_SEC': '60'}):
            lbl = rt.record_service_quota_from_message(kimi_err)
            self.assertTrue(lbl.startswith('window-18000s-backoff-'))
            saved = rt.load(rt._quota_file())
            self.assertEqual(saved['mode'], 'window')
            self.assertNotIn('reset_epoch', saved)
            self.assertEqual(saved['probe_attempts'], 1)
            # While cooling down, acquire returns backoff label (no probe)
            self.assertTrue(rt.service_quota('acquire', 101).startswith('window-18000s-backoff-'))
            # Expire backoff -> exactly 1 probe acquired, second caller gets probe-active
            saved['next_probe_epoch'] = int(time.time()) - 5
            rt.atomic(rt._quota_file(), saved)
            with mock.patch.object(rt, 'process_identity', return_value='proc-ok'):
                first = rt.service_quota('acquire', 101)
                second = rt.service_quota('acquire', 102)
                self.assertTrue(first.startswith('probe:'))
                self.assertEqual(second, 'probe-active')
                tok = first[6:]
                # Failed probe (rc=8) advances stepped backoff without clearing file
                rt.service_quota('finish', tok, 8)
                saved2 = rt.load(rt._quota_file())
                self.assertEqual(saved2['probe_attempts'], 2)
                self.assertGreater(saved2['next_probe_epoch'], time.time())
                # Expire again and succeed -> clears shared quota
                saved2['next_probe_epoch'] = int(time.time()) - 5
                rt.atomic(rt._quota_file(), saved2)
                tok2 = rt.service_quota('acquire', 101)[6:]
                rt.service_quota('finish', tok2, 0)
                self.assertEqual(rt.service_quota('check'), '')

    # ── 5. Main session vs subagent usage breakdown & nested metric preservation ──
    def test_main_vs_subagent_usage_and_nested_posttrain_metrics(self):
        trace = self.root / 'turns/t_usage/engine-stdout.jsonl'
        trace.parent.mkdir(parents=True)
        events = [
            dict(type='assistant', parent_tool_use_id=None,
                 message=dict(id='m_main_1', usage=dict(input_tokens=100, cache_read_input_tokens=8000, cache_creation_input_tokens=0))),
            dict(type='assistant', parent_tool_use_id='sub_review',
                 message=dict(id='m_sub_1', usage=dict(input_tokens=200, cache_read_input_tokens=4500, cache_creation_input_tokens=0))),
            dict(type='assistant', parent_tool_use_id='sub_cite',
                 message=dict(id='m_sub_2', usage=dict(input_tokens=150, cache_read_input_tokens=3050, cache_creation_input_tokens=0))),
        ]
        trace.write_text('\n'.join(json.dumps(e) for e in events) + '\n', encoding='utf-8')
        snap = wu.observe_request_context(trace)
        self.assertEqual(snap['main_session']['requests'], 1)
        self.assertEqual(snap['main_session']['input_tokens'], 8100)
        self.assertEqual(snap['subagents']['requests'], 2)
        self.assertEqual(snap['subagents']['input_tokens'], 7900)
        self.assertAlmostEqual(snap['subagent_input_share'], 7900.0 / 16000.0, places=4)

        act = rb.activity('t_usage')
        self.assertEqual(act['main_session_usage']['total_input'], 8100)
        self.assertEqual(act['subagent_usage']['total_input'], 7900)
        self.assertAlmostEqual(act['subagent_input_share'], 7900.0 / 16000.0, places=4)

        # PostTrain 4 nested yes_no_auc rows across distinct datasets/splits preserved
        post_rows = [
            dict(exp_id='rl7-cfp_s1|L3_nohint_auc', status='completed', dataset='HallusionBench', split='val', metrics={'yes_no_auc': 0.7714}),
            dict(exp_id='rl7-cfp_s1|L3_nohint_auc', status='completed', dataset='POPE', split='adversarial', metrics={'yes_no_auc': 0.8645}),
            dict(exp_id='rl7-cfp_s1|L3_nohint_auc', status='completed', dataset='POPE', split='popular', metrics={'yes_no_auc': 0.8679}),
            dict(exp_id='rl7-cfp_s1|L3_nohint_auc', status='completed', dataset='POPE', split='random', metrics={'yes_no_auc': 0.8846}),
        ]
        (self.root / 'logs/experiments.jsonl').write_text(
            ''.join(json.dumps(r) + '\n' for r in post_rows), encoding='utf-8',
        )
        loaded = st.load_experiments(self.root)
        obs = [rb.observation(r) for r in loaded]
        self.assertEqual(len(obs), 4)
        self.assertEqual(len({o['observation_key'] for o in obs}), 4)
        self.assertEqual([round(o['value'], 4) for o in obs], [0.7714, 0.8645, 0.8679, 0.8846])
        self.assertTrue(all(o['metric_name'] == 'yes_no_auc' for o in obs))

    # ── 6. Contribution state, unified handoff, writing routing & proactive colleague ──
    def test_contribution_state_unified_handoff_and_proactive_colleague(self):
        (self.root / 'CHARTER.md').write_text('Design a selective visual distillation method for MLLMs on MathVista.\n', encoding='utf-8')
        (self.root / 'research-state.yaml').write_text('project:\n  objective: Design a selective visual distillation method on MathVista\n', encoding='utf-8')
        rows = [
            dict(exp_id='opd_base', status='completed', dataset='MathVista', split='dev', metric_name='accuracy', metric=0.60, role='baseline'),
            dict(exp_id='vgs_probe', status='completed', dataset='MathVista', split='dev', metric_name='accuracy', metric=0.35, purpose='diagnostic', outcome='subgroup reversal on general subset'),
        ]
        (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        td = self.root / 'turns/t_design'
        td.mkdir(parents=True)
        src = td / 'input.md'
        src.write_text('Continue research.\n', encoding='utf-8')
        out_prompt = td / 'prompt.txt'

        with mock.patch.dict(os.environ, {
            'LEMVO_MANAGED_ROOT': str(self.root),
            'LEMVO_TURN_ID': td.name,
            'LEMVO_TURN_DIR': str(td),
            'LEMVO_COLLEAGUE': 'auto',
        }), mock.patch.object(peer, 'invoke', return_value={'advice': 'Test label-free margin routing on discordant items.', 'usage': {'input_tokens': 120}}) as col_mock:
            # Make sure work-unit loads our patched peer module
            wu._MOD_CACHE[str((T / 'research-colleague.py').resolve())] = peer
            plan = wu.prepare(td, src, out_prompt, engine='claude', run_pi_arbiter=True)
            prompt = out_prompt.read_text(encoding='utf-8')
            self.assertIn('EVIDENCE-TO-DESIGN HANDOFF', prompt)
            self.assertIn('lemvo-lens.py collide', prompt)
            self.assertIn('lemvo-peers.py compare-local', prompt)
            self.assertTrue(plan.get('colleague_proactive'))
            self.assertEqual(plan.get('colleague_trigger'), 'divergent_evidence')
            self.assertNotIn('INDEPENDENT COLLEAGUE PERSPECTIVE', prompt)
            self.assertNotIn('Test label-free margin routing', prompt)
            lens = wu._lc.load_sibling(wu.__file__, 'lemvo-lens.py')
            answer = lens.deliver_challenge(self.root, 'route samples based on their margins', td)
            self.assertIn('Test label-free margin routing', answer)
            self.assertEqual(col_mock.call_count, 1)

            # Second turn with identical evidence must reuse cached colleague advice (0 new invoke calls!)
            td2 = self.root / 'turns/t_design2'
            td2.mkdir(parents=True)
            src2 = td2 / 'input.md'
            src2.write_text('Continue research.\n', encoding='utf-8')
            out_prompt2 = td2 / 'prompt.txt'
            os.environ['LEMVO_TURN_ID'] = td2.name
            os.environ['LEMVO_TURN_DIR'] = str(td2)
            plan2 = wu.prepare(td2, src2, out_prompt2, engine='claude', run_pi_arbiter=True)
            self.assertTrue(plan2.get('colleague_cached'))
            self.assertEqual(col_mock.call_count, 1)

        # Writing routing includes paper-production skill + paper-pipeline.py hints
        self.assertIn('paper-production/SKILL.md', wu.skill_paths('paper'))
        self.assertIn('paper-production/SKILL.md', wu.skill_paths('writing'))
        self.assertEqual(wu._phase_bucket('paper_writing'), 'writing')
        self.assertEqual(wu._phase_bucket('experiment'), 'execution')
        self.assertEqual(
            wu.choose_session({'sid': 's1', 'engine': 'claude', 'phase': 'experiment'}, 's1', 'claude', 'writing', '', wu.DEFAULT_POLICY),
            ('fresh', 'phase-changed'),
        )

    # ── 7. Lemvo Peers status / compare-local / managed evaluate guard ──
    def test_lemvo_peers_local_compare_and_authorization_guard(self):
        cdir = self.root / 'peer-cat'
        cdir.mkdir()
        rows = [
            {'title': 'Visual Guided Selective Distillation for Multimodal LLMs', 'venue': 'ICML', 'year': 2026},
            {'title': 'Fast Attention Caching in Speech Synthesis', 'venue': 'ICML', 'year': 2026},
        ]
        with gzip.open(str(cdir / 'icml_2026.json.gz'), 'wt', encoding='utf-8') as gz:
            json.dump(rows, gz)
        (cdir / 'manifest.json').write_text(json.dumps({
            'presets': [{'venue': 'ICML', 'year': 2026, 'filename': 'icml_2026.json.gz'}]
        }), encoding='utf-8')
        with mock.patch.dict(os.environ, {'LEMVO_PEER_CATALOG_DIR': str(cdir)}):
            buf = io.StringIO()
            with mock.patch.object(sys, 'stdout', buf):
                rc = lp.main(['compare-local', 'visual guided selective distillation multimodal', '--venue', 'ICML'])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out['mode'], 'screening_only_title_abstract')
            self.assertFalse(out['is_blind_review'])
            self.assertFalse(out['acceptance_probability_emitted'])
            self.assertEqual(len(out['hits']), 1)

            # Managed & unmanaged sessions BOTH default-deny without explicit user env authorization;
            # CLI --authorized flag alone cannot bypass default deny.
            with mock.patch.dict(os.environ, {'LEMVO_MANAGED_ROOT': '', 'LEMVO_ALLOW_EXTERNAL_PEER_REVIEW': ''}), \
                    mock.patch.object(lp.shutil, 'which', return_value='/usr/bin/p-accept'), \
                    mock.patch.object(lp.subprocess, 'call') as call_mock:
                err_buf = io.StringIO()
                with mock.patch.object(sys, 'stderr', err_buf):
                    rc_unm = lp.main(['evaluate', '--candidate', 'draft.pdf'])
                self.assertEqual(rc_unm, 2)
                call_mock.assert_not_called()

            with mock.patch.dict(os.environ, {'LEMVO_MANAGED_ROOT': str(self.root), 'LEMVO_ALLOW_EXTERNAL_PEER_REVIEW': ''}), \
                    mock.patch.object(lp.shutil, 'which', return_value='/usr/bin/p-accept'), \
                    mock.patch.object(lp.subprocess, 'call') as call_mock:
                err_buf = io.StringIO()
                with mock.patch.object(sys, 'stderr', err_buf):
                    rc_blk = lp.main(['evaluate', '--candidate', 'draft.pdf'])
                    rc_flag = lp.main(['evaluate', '--candidate', 'draft.pdf', '--authorized'])
                self.assertEqual(rc_blk, 2)
                self.assertEqual(rc_flag, 2)
                call_mock.assert_not_called()
                # Explicit user-side LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1 authorizes execution
                call_mock.return_value = 0
                with mock.patch.dict(os.environ, {'LEMVO_ALLOW_EXTERNAL_PEER_REVIEW': '1'}):
                    rc_ok = lp.main(['evaluate', '--candidate', 'draft.pdf'])
                self.assertEqual(rc_ok, 0)
                call_mock.assert_called_once_with(['/usr/bin/p-accept', 'evaluate', '--candidate', 'draft.pdf'])

    # ── 8. Paper Pipeline: venues, template safety, tables, audit, compile, review routing ──
    def test_paper_pipeline_end_to_end(self):
        # A. Venues parser excludes passed deadlines & never reuses prior-year dates
        now_dec16 = calendar.timegm((2026, 12, 16, 13, 0, 0))
        cvpr_html = '<h1>CVPR 2027</h1><p>Paper Submission Deadline: November 16, 2026 (AoE)</p>'
        icml_html = ('<h1>ICML 2027 Call For Papers</h1>'
                     '<p>Abstract Submission Deadline: Jan 14, 2027 AoE. Full Paper Submission Deadline: Jan 22, 2027 AoE. '
                     'Main paper is 8 pages. Double-blind anonymous submission. AI usage disclosure required. '
                     '<a href="https://media.icml.cc/Conferences/ICML2027/styles/icml2027.zip">Style</a></p>')
        unannounced_html = '<h1>NeurIPS 2027</h1><p>Dates TBA. Check back later.</p>'
        p_cvpr = pp.parse_venue_page('CVPR', 2027, cvpr_html, now_epoch=now_dec16)
        p_icml = pp.parse_venue_page('ICML', 2027, icml_html, now_epoch=now_dec16)
        p_nips = pp.parse_venue_page('NeurIPS', 2027, unannounced_html, now_epoch=now_dec16)
        self.assertEqual(p_cvpr['status'], 'closed')
        self.assertEqual(p_icml['status'], 'open')
        self.assertEqual(p_icml['abstract_deadline'], '2027-01-14')
        self.assertEqual(p_icml['full_paper_deadline'], '2027-01-22')
        self.assertEqual(p_icml['page_limit'], 8)
        self.assertTrue(p_icml['anonymous_required'])
        self.assertTrue(p_icml['ai_disclosure_mentioned'])
        self.assertEqual(p_nips['status'], 'unknown')
        self.assertEqual(p_nips['full_paper_deadline'], 'unknown')

        # B. Template zip safety (reject zip-slip; unpack safe archive with provenance)
        bad_zip = self.root / 'bad.zip'
        with zipfile.ZipFile(str(bad_zip), 'w') as zf:
            zf.writestr('../evil.txt', 'pwn')
        with self.assertRaises(ValueError):
            pp.fetch_template(root=self.root, venue='ICML', year=2027, archive=str(bad_zip))

        good_zip = self.root / 'good_icml2027.zip'
        with zipfile.ZipFile(str(good_zip), 'w') as zf:
            zf.writestr('icml2027.sty', '% official style\n')
            zf.writestr('icml2027.bst', '% official bst\n')
            zf.writestr('example_paper.tex', '\\documentclass{article}\n')
        prov = pp.fetch_template(root=self.root, venue='ICML', year=2027, archive=str(good_zip), out_dir='paper/icml2027')
        self.assertIn('icml2027.sty', prov['sty_files'])
        self.assertTrue((self.root / 'paper/icml2027/.lemvo-template-provenance.json').is_file())

        # C. Deterministic build-tables + audit-manuscript
        rows = [
            dict(exp_id='run_valid_1', status='completed', dataset='HallusionBench', split='val', seed=0, metrics={'yes_no_auc': 0.7714}),
            dict(exp_id='run_valid_1', status='completed', dataset='POPE', split='random', seed=0, metrics={'yes_no_auc': 0.8846}),
            dict(exp_id='run_discard', status='completed', dataset='POPE', split='random', seed=0, metric_name='yes_no_auc', metric=0.51, outcome='DISCARD'),
            dict(exp_id='run_running', status='running', dataset='POPE', split='random', metric_name='yes_no_auc', metric=0.99),
        ]
        (self.root / 'logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        tbl = pp.build_tables(root=self.root)
        self.assertEqual(tbl['row_count'], 3)
        self.assertEqual(tbl['skipped_count'], 1)
        self.assertTrue(all(r['seed'] == '0' for r in tbl['rows']))
        self.assertNotIn('run_running', [r['exp_id'] for r in pp.build_tables(root=self.root, include_all=True)['rows']])
        self.assertIn('HallusionBench', tbl['markdown'])
        self.assertIn('0.8846', tbl['latex'])

        (self.root / 'paper/refs.bib').write_text('@inproceedings{goodref2026, title={A}}\n', encoding='utf-8')
        draft = self.root / 'paper/draft.tex'
        draft.write_text(
            'We cite \\cite{goodref2026,missing2027} and run_valid_1 plus run_discard in /data/example-user/exp.\n',
            encoding='utf-8',
        )
        aud = pp.audit_manuscript('paper/draft.tex', root=self.root)
        self.assertFalse(aud['ok'])
        self.assertIn('run_discard', aud['invalid_or_discarded_cited_runs'])
        self.assertIn('missing2027', aud['missing_bib_keys'])
        self.assertTrue(aud['anonymity_leaks'])

        # D. Safe compile always passes -no-shell-escape (or reports tex_unavailable gracefully)
        with mock.patch.object(pp.shutil, 'which', return_value=None):
            c_unavail = pp.compile_latex('paper/draft.tex', root=self.root)
            self.assertEqual(c_unavail['status'], 'tex_unavailable')
        seen_cmds = []
        def fake_run(cmd, **kw):
            seen_cmds.append(cmd)
            (self.root / 'paper/draft.pdf').write_bytes(b'%PDF-1.4\n')
            (self.root / 'paper/draft.log').write_text('Output written on draft.pdf (8 pages).\n', encoding='utf-8')
            return mock.Mock(returncode=0, stdout=b'', stderr=b'')
        with mock.patch.object(pp.shutil, 'which', side_effect=lambda x: '/usr/bin/pdflatex' if x == 'pdflatex' else None), \
                mock.patch.object(pp.subprocess, 'run', side_effect=fake_run):
            c_ok = pp.compile_latex('paper/draft.tex', root=self.root, page_limit=8)
            self.assertEqual(c_ok['status'], 'compiled')
            self.assertEqual(c_ok['pages'], 8)
            self.assertFalse(c_ok['over_page_limit'])
            self.assertIn('-no-shell-escape', seen_cmds[0])

        # E. Review ingestion routes critiques into 4 buckets, deduplicates, ignores acceptance prob
        review_json = self.root / 'paper/p_accept_out.json'
        review_json.write_text(json.dumps({
            'p_accept': 0.12,
            'protocol_audit': {'blind_symmetric': True, 'warnings': []},
            'reference_pool': [{'title': 'Peer Paper A', 'venue': 'ICML', 'year': 2026}],
            'dossier': {
                'weaknesses': [
                    'W1: Matched compute wording overclaims matched steps; narrow the claim.',
                    'W2: Missing paired ablation baseline on out-of-domain benchmark.',
                    'W3: Reviewer missed Table 2 where seed variance is already reported.',
                    'W4: Proposed gating head collapses when visual margin is uncalibrated.',
                ],
            },
        }), encoding='utf-8')
        ing1 = pp.ingest_review('paper/p_accept_out.json', root=self.root, manuscript_path='paper/draft.tex', evidence_id='ev1')
        self.assertTrue(ing1['blind_review_valid'])
        self.assertEqual(ing1['total_critiques'], 4)
        self.assertEqual(ing1['new_actionable_critiques'], 4)
        self.assertEqual(len(ing1['routed']['writing_fix']), 1)
        self.assertEqual(len(ing1['routed']['experiment_gap']), 1)
        self.assertEqual(len(ing1['routed']['factual_reply']), 1)
        self.assertEqual(len(ing1['routed']['method_change']), 1)
        self.assertNotIn('p_accept', ing1)
        # Re-ingesting unchanged manuscript + same review detects 0 new critiques & should_re_review=False
        ing2 = pp.ingest_review('paper/p_accept_out.json', root=self.root, manuscript_path='paper/draft.tex', evidence_id='ev1')
        self.assertTrue(ing2['no_new_actionable_critiques'])
        self.assertFalse(ing2['should_re_review'])

    # ── 9. Audit regression suite: migration, scope matching, matrix strictness, quota, context, review loop, colleague isolation ──
    def test_audit_regressions_all_five_categories(self):
        import subprocess
        from email.utils import formatdate

        # 9A. Stale primary metric migration cleared on empty target_metric & nested metric symmetry
        prev = {'project_progress': {'work_since_target': 44, 'ancillary_turns': 43, 'metric_name': 'mean_attn_js_all'}}
        goal = 'Develop a principled visual on-policy distillation method that improves real-world reasoning'
        nested_row = dict(status='completed', dataset='MathVista', split='dev', metric_name='mathvista_acc', metrics={'mathvista_acc': 0.562})
        p_mig = ev.project_progress(prev, goal, '', [nested_row], [], True, False, True, False, 't2')
        self.assertEqual(p_mig['metric_name'], '')
        self.assertTrue(p_mig['target_changed'])
        self.assertEqual(p_mig['work_since_target'], 0)
        self.assertEqual(p_mig['progress_kind'], 'target_measurement')

        # 9B. Dataset scope matching: no LoRA false extraction, CJK MathVista extraction, no Math->MathVista or MMLU-Pro->MMLU leakage
        self.assertEqual(ev._goal_named_datasets('Improve LoRA accuracy on real dev'), set())
        self.assertEqual(ev._goal_named_datasets('提高MathVista上的准确率'), {'mathvista'})
        p_lora = ev.project_progress({'project_progress': {'work_since_target': 7}}, 'Improve LoRA accuracy on real dev', 'accuracy',
                                     [dict(status='completed', dataset='MathVista', split='dev', metric_name='accuracy', metric=0.65)],
                                     [], True, False, False, False, 't3')
        self.assertTrue(p_lora['target_changed'])
        p_math = ev.project_progress({'project_progress': {'work_since_target': 7}}, 'Improve accuracy on MathVista dev', 'accuracy',
                                     [dict(status='completed', dataset='Math', split='dev', metric_name='accuracy', metric=0.65)],
                                     [], True, False, False, False, 't4')
        self.assertFalse(p_math['target_changed'])
        p_mmlu = ev.project_progress({'project_progress': {'work_since_target': 7}}, 'Improve accuracy on MMLU dev', 'accuracy',
                                     [dict(status='completed', dataset='MMLU-Pro', split='dev', metric_name='accuracy', metric=0.65)],
                                     [], True, False, False, False, 't5')
        self.assertFalse(p_mmlu['target_changed'])

        # 9C. Paper matrix rejects unchanged matrix ref, unrelated doc, pending string metric, and unbound metric
        td_m = self.root / 'turns/t_mat'
        td_m.mkdir(parents=True)
        (td_m / 'progress.json').write_text('{"changes":[]}', encoding='utf-8')
        (self.root / 'paper').mkdir(exist_ok=True)
        em = self.root / 'paper/EVIDENCE_MATRIX.md'
        em.write_text('Existing matrix without updates.\n' * 6, encoding='utf-8')
        (self.root / 'old_note.md').write_text('Unrelated old note.\n' * 4, encoding='utf-8')
        sha_m = wu._file_sha256_short(em)
        for refs, met in (
            (['paper/EVIDENCE_MATRIX.md'], {}),
            (['old_note.md'], {}),
            ([], {'accuracy': 'pending'}),
            ([], {'other_dataset_accuracy': 0.6}),
        ):
            wu.ACTIVE_BLUEPRINT.write_text(json.dumps(dict(
                status='pending_execution', turn_id='t0', derived_kind='paper_matrix',
                derived_next_task='Add matched controls on MathVista.',
            )), encoding='utf-8')
            res_m = wu.clean_result(dict(status='completed', summary='No comparison performed.', artifact_refs=refs, metrics=met), td_m, 0)
            wu._settle_active_blueprint(td_m, {'blueprint_dispatched_turn_id': 't0', 'pre_turn_matrix_sha256': sha_m}, res_m, st)
            bp_m = json.loads(wu.ACTIVE_BLUEPRINT.read_text(encoding='utf-8'))
            self.assertEqual(bp_m['status'], 'pending_execution')
            self.assertFalse(bp_m['deliverable_verified'])
            self.assertFalse(bp_m['scientific_evidence_backed'])

        # 9D. Main vs subagent context separation in streaming traces & writing task-kind session switch
        td_ctx = self.root / 'turns/t_ctx'
        td_ctx.mkdir(parents=True)
        def _sframe(mid, par, n):
            return [
                dict(type='stream_event', parent_tool_use_id=par, event=dict(type='message_start', message=dict(id=mid, usage=dict(input_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)))),
                dict(type='assistant', parent_tool_use_id=par, message=dict(id=mid, usage=dict(input_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0))),
                dict(type='stream_event', parent_tool_use_id=par, event=dict(type='message_delta', usage=dict(input_tokens=n, cache_read_input_tokens=0, output_tokens=1))),
            ]
        (td_ctx / 'engine-stdout.jsonl').write_text(
            ''.join(json.dumps(e) + '\n' for e in (_sframe('m1', None, 150000) + _sframe('m2', 'sub1', 8000))),
            encoding='utf-8',
        )
        obs_big = wu.observe_request_context(td_ctx / 'engine-stdout.jsonl')
        self.assertEqual(obs_big['input_tokens'], 150000)
        self.assertEqual(obs_big['latest_input_tokens'], 150000)
        self.assertEqual(wu.choose_session({'sid': 's1', 'last_request_context': obs_big}, 's1', 'claude', '', '', wu.DEFAULT_POLICY),
                         ('fresh', 'observed-request-context-size'))
        act_big = rb.activity('t_ctx')
        self.assertEqual(act_big['main_session_usage']['total_input'], 150000)
        self.assertEqual(act_big['subagent_usage']['total_input'], 8000)
        self.assertEqual(act_big['observed_peak_input'], 150000)
        # Same phase switching task kind to writing forces a fresh session
        self.assertEqual(
            wu.choose_session({'sid': 's1', 'engine': 'claude', 'phase': 'exploration', 'kind': 'experiment'},
                              's1', 'claude', 'exploration', '', wu.DEFAULT_POLICY, kind='writing'),
            ('fresh', 'writing-kind-changed'),
        )

        # 9E. Quota edge forms: HTTP-date, JSON retry_after, ISO reset, compound duration, Chinese window, 401+1310, exact protection
        now = 1765900000
        self.assertEqual(rt._quota_window_info('HTTP 429 Too many requests. Retry-After: ' + formatdate(now + 420, usegmt=True), now)['reset_epoch'] - now, 420)
        self.assertEqual(rt._quota_window_info(json.dumps({'type': 'error', 'error': {'code': 429, 'message': 'usage limit', 'retry_after': 420}}), now)['reset_epoch'] - now, 420)
        self.assertEqual(rt._quota_window_info('HTTP 429 usage limit resets at ' + time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now + 420)), now)['reset_epoch'] - now, 420)
        self.assertEqual(rt._quota_window_info('HTTP 429 usage limit, resets in 1 hour 40 minutes', now)['reset_epoch'] - now, 6000)
        self.assertEqual(rt.service_kind('HTTP 401 unauthorized. code: 1310 quota exhausted'), 'account')
        self.assertEqual(rt.service_kind('API Error: 429 您已达到当前 5 小时使用限额，额度将在窗口结束时重置。'), 'quota')
        with mock.patch.object(rt.time, 'time', return_value=now):
            rt.service_quota('record', now + 3600)
            rt.record_service_quota_from_message("API Error: 429 You've reached your 5-hour usage limit. Your quota will reset when the current 5-hour window ends.")
            q_saved = rt.load(rt._quota_file())
            self.assertEqual(q_saved.get('reset_epoch'), now + 3600)

        # 9F. Review pipeline: P-Accept upstream schema, Markdown [W1] bullets, protocol audit, venue UTC/prior/relative, BibTeX/stale PDF, next-turn injection
        up_rev = self.root / 'paper/upstream_pa.json'
        up_rev.write_text(json.dumps({
            'protocol_audit': {'blinding_audit_passed': False, 'compliant': False},
            'reference_pool': [{'title': 'Off-topic', 'relevant': False}],
            'dossier': {'key_weaknesses_and_gaps': ['Missing matched compute control with uniqueTok99.']},
            'pairwise': {'anchor_details': [{'ref_key': 'PeerA', 'outcome': 'LOSS', 'cand_won': False, 'verdict_reason': 'Lacks OOD ablation.'}]},
        }), encoding='utf-8')
        ing_up = pp.ingest_review('paper/upstream_pa.json', root=self.root, save_history=True)
        self.assertFalse(ing_up['blind_review_valid'])
        self.assertEqual(ing_up['total_critiques'], 2)
        self.assertIn('blinding_audit_failed', ing_up['protocol_notes'])
        self.assertIn('reference_pool_mismatched_irrelevant', ing_up['protocol_notes'])
        md_rev = self.root / 'paper/local_rev.md'
        md_rev.write_text('### FATAL issues\n- **[W1] FATAL: Missing matched control.**\n### MINOR issues\n- **[W2] MINOR: Typo in caption.**\n', encoding='utf-8')
        ing_md = pp.ingest_review('paper/local_rev.md', root=self.root, save_history=False)
        self.assertEqual(ing_md['total_critiques'], 2)
        self.assertEqual(sorted(c['id'] for l in ing_md['routed'].values() for c in l), ['W1', 'W2'])
        now_u = calendar.timegm((2026, 12, 16, 18, 0, 0))
        self.assertEqual(pp.parse_venue_page('ICML', 2027, 'TestConf 2027. Full paper submission deadline: 2026-12-16 10:00 UTC.', now_epoch=now_u)['status'], 'closed')
        self.assertEqual(pp.parse_venue_page('ICML', 2027, 'TestConf 2026. Full paper submission deadline: January 10, 2026 AoE.', now_epoch=now_u)['status'], 'unknown')
        rel_v = pp.parse_venue_page('ICML', 2027, 'TestConf 2027. Abstract submission deadline: January 10, 2027 AoE. <a href="/2027/author-kit.zip">S</a>',
                                    source_url='https://icml.cc/Conferences/2027/CallForPapers', now_epoch=now_u)
        self.assertEqual(rel_v['full_paper_deadline'], 'unknown')
        self.assertEqual(rel_v['style_archive_url'], 'https://icml.cc/2027/author-kit.zip')
        # BibTeX failure & stale PDF rejection
        (self.root / 'paper/c.tex').write_text('\\documentclass{article}\n', encoding='utf-8')
        (self.root / 'paper/c.aux').write_text('\\citation{a}\\bibdata{b}\n', encoding='utf-8')
        (self.root / 'paper/c.pdf').write_bytes(b'stale')
        with mock.patch.object(pp.shutil, 'which', side_effect=lambda x: x), \
                mock.patch.object(pp.subprocess, 'run', side_effect=[mock.Mock(returncode=0), mock.Mock(returncode=2)]):
            c_bib = pp.compile_latex('paper/c.tex', root=self.root)
            self.assertEqual(c_bib['status'], 'bibtex_error')
            self.assertIsNone(c_bib['pdf_file'])

        # 9G. Zero-difference diagnostic contrast, colleague timeout safety, and contribution_state string/retraction hygiene
        b_zero = ev.brief([
            dict(exp_id='b0', scope=['MathVista', 'dev', 'accuracy', 'maximize'], metric=0.6, is_baseline=True, diagnostic=False),
            dict(exp_id='p0', scope=['MathVista', 'dev', 'accuracy', 'maximize'], metric=0.6, is_baseline=False, diagnostic=True, outcome='same'),
        ])
        self.assertFalse(b_zero.get('notable_contrasts'))
        cs_str = wu._infer_contribution_state(
            'Design a method',
            result={'rival_explanations': 'Calibration', 'contribution_update': {'candidate_claims': [{'claim': 'Gain', 'supporting_ids': ['fake_id', 'ok_id']}]}},
            valid_ids={'ok_id'}, retracted_ids=set(),
        )
        self.assertEqual(cs_str['unresolved_rival_explanations'], ['Calibration'])
        self.assertEqual(cs_str['candidate_claims'][0]['supporting_ids'], ['ok_id'])
        cs_ret = wu._infer_contribution_state('Design a method', prior=cs_str, valid_ids=set(), retracted_ids={'ok_id'})
        self.assertEqual(cs_ret['candidate_claims'][0]['supporting_ids'], [])
        # Colleague timeout does not escape invoke/proactive_consult
        with mock.patch.object(peer.shutil, 'which', return_value='/usr/bin/claude'), \
                mock.patch.object(peer.subprocess, 'run', side_effect=subprocess.TimeoutExpired('claude', 100)):
            self.assertIsNone(peer.invoke({'question': 'test'}, transport='claude'))


if __name__ == '__main__':
    unittest.main()
