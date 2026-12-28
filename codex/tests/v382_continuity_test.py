"""Continuity across decisions, corrected measurements, long jobs and multiple reviewers.

Offline. Exercise real preparation and settlement, with no model subprocess.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

T = Path(os.environ.get('LEMVO_TEMPLATE_ROOT') or
         Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates').resolve()
sys.path.insert(0, str(T))


def load(name):
    spec = importlib.util.spec_from_file_location('continuity_' + name.replace('-', '_'), str(T / (name + '.py')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


w, st, pp, adv, rt, brief, heartbeat = [load(name) for name in (
    'work-unit', 'research-strategy', 'paper-pipeline', 'research-colleague',
    'runtime-support', 'research-brief', 'runtime-heartbeat')]
ev = st._ev


def row(name='arm_main', score=0.60, **kw):
    base = dict(exp_id=name, status='completed', dataset='MathVista', metric_name='accuracy',
                metric=score, split='dev', seed=0)
    base.update(kw)
    return base


def put(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')


def write_ledger(*rows):
    Path('logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


class Continuity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.root = Path(tmp.name).resolve()
        os.chdir(str(self.root))
        env = {k: v for k, v in os.environ.items() if k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP')}
        env.update(LEMVO_QUOTA_DIR=str(self.root / 'quota'), LEMVO_MANAGED_ROOT=str(self.root),
                   LEMVO_ENGINE_TAG='claude', LEMVO_COLLEAGUE='off', LEMVO_MESSAGE_KIND='runtime',
                   HOME=str(self.root), USERPROFILE=str(self.root), LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1')
        for ctx in (mock.patch.dict(os.environ, env, clear=True),
                    mock.patch('subprocess.Popen', side_effect=AssertionError('unexpected process')),
                    mock.patch('socket.socket.connect', side_effect=AssertionError('unexpected network'))):
            ctx.start()
            self.addCleanup(ctx.stop)
        for sub in ('logs', 'turns', 'paper'):
            Path(sub).mkdir()
        Path('.lemvo-mode').write_text('unattended\n')
        Path('research-state.yaml').write_text('project:\n  objective: Improve accuracy on MathVista dev\n'
                                               'research_plan:\n  stage: experiment\n')
        write_ledger(row(role='baseline'))

    def prepare(self, name, user=None):
        td = self.root / 'turns' / str(name)
        td.mkdir()
        src = td / 'input.md'
        src.write_text(user or 'Continue research.', encoding='utf-8')
        os.environ.update(LEMVO_TURN_DIR=str(td), LEMVO_TURN_ID=td.name,
                          LEMVO_MESSAGE_KIND='user' if user else 'runtime',
                          LEMVO_CURRENT_MESSAGE_PATH=str(src) if user else '')
        plan = w.prepare(td, src, td / 'prompt.md', engine='claude', run_pi_arbiter=getattr(self,'dispatch',False))
        return td, plan, (td / 'prompt.md').read_text(encoding='utf-8')

    @staticmethod
    def settle(td, rc=0, **kw):
        data = dict(status='completed', summary='Result recorded.', artifact_refs=[])
        data.update(kw)
        put(td / 'work-result.json', data)
        put(td / 'result.json', dict(status='failed' if rc else 'succeeded', engine_rc=rc))
        return w.settle(td, rc)

    def test_successful_handoff_survives_no_session_and_new_data_survives_settlement(self):
        one, _, first = self.prepare('one')
        self.assertIn('NEW EVIDENCE', first)
        self.settle(one)
        two, _, same = self.prepare('two')
        self.assertNotIn('NEW EVIDENCE', same)
        self.assertNotIn('EVIDENCE-TO-DESIGN HANDOFF', same)
        write_ledger(row(role='baseline'), row('fresh_arm', 0.56, outcome='DISCARD'))
        self.settle(two)
        _, plan, third = self.prepare('three')
        self.assertTrue(plan['research_view']['available'])
        self.assertEqual(third.count('EVIDENCE-TO-DESIGN HANDOFF'), 1)
        self.assertIn('fresh_arm', third)

    def test_same_signal_different_notes_and_new_conflict(self):
        self.dispatch = True
        # This fixture writes measurements outside the worker's empty settlements.
        # Keep the separate unresolved-commitment scenario out of this series.
        os.environ['LEMVO_SCI_STALL_AUDIT_TURNS'] = '10'
        with mock.patch.dict(w._MOD_CACHE, {str(T / 'research-colleague.py'): adv}), \
                mock.patch.object(adv, 'invoke', return_value=dict(advice='Compare matched subsets.', usage={'input_tokens': 123})) as call:
            rows = [row(role='baseline'), row('slice', 0.35, purpose='diagnostic', outcome='reversal')]
            write_ledger(*rows)
            td, plan, _ = self.prepare(1)
            self.assertEqual(plan['colleague_usage']['input_tokens'], 123)
            lens = load('lemvo-lens')
            self.assertIn('Compare matched subsets.', (td/'prompt.md').read_text(encoding='utf8'))
            self.assertNotIn('Compare matched subsets.', lens.deliver_challenge(
                Path.cwd(), 'separate subsets using a local representation', td, lambda _: None))
            self.settle(td, contribution_update={'missing_evidence': ['Need stronger baseline']})
            td, plan, prompt = self.prepare(2)
            self.assertTrue(plan['colleague_cached'])
            self.assertNotIn('Compare matched subsets.', prompt)
            self.assertNotIn('colleague_usage', plan)
            self.settle(td)
            for turn, v in enumerate((0.63, 0.65, 0.67), 3):
                rows.append(row('next_' + str(turn), v))
                write_ledger(*rows)
                td, plan, prompt = self.prepare(turn)
                self.assertNotIn('INDEPENDENT COLLEAGUE PERSPECTIVE', prompt)
                self.settle(td)
            self.assertEqual(call.call_count, 1)
            rows[1]['metric'] = 0.60  # stale verdict still says "reversal"
            write_ledger(*rows)
            td, _, _ = self.prepare(6)
            self.assertEqual(call.call_count, 1)
            self.settle(td)
            rows[1]['metric'] = 0.78
            write_ledger(*rows)
            self.prepare(7)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(Path('.lemvo-colleague/usage.jsonl').read_text().splitlines()), 2)
            def packet_key(comparisons):
                return w.load(adv.offer(td, {}, dict(evidence_id='same-ledger'), comparisons))['key']
            self.assertEqual(packet_key(['A=1', 'B=2']), packet_key(['B=2', 'A=1']))
            self.assertNotEqual(packet_key(['A=1']), packet_key(['A=2']))

    def test_corrections_change_evidence_links_without_erasing_a_hypothesis(self):
        write_ledger(row(), row('probe', 0.32, purpose='diagnostic'), row('opposite', 0.6))
        td, _, _ = self.prepare(1)
        self.settle(td, rival_explanations=['noise', 'selection'], contribution_update={
            'candidate_claims': [dict(claim='selection effect', supporting_ids=['probe'], opposing_ids=['opposite'])]})
        write_ledger(row(), row('probe', 0.6, purpose='diagnostic'), row('opposite', 0.6))
        td, _, prompt = self.prepare(2)
        state = w.load(td/'work-unit.json')['contribution_state']
        self.assertNotIn('Contrast probe=0.32', prompt)
        claim = state['candidate_claims'][0]
        self.assertEqual(claim['claim'], 'selection effect')
        self.assertEqual(claim['changed_evidence_ids'], ['probe'])
        self.assertFalse(claim['ledger_verified'])
        self.assertEqual(claim['evidence_links'], 'opposing')
        self.settle(td, rival_explanations=[])
        td, _, _ = self.prepare(3)
        self.assertFalse(w.load(td/'work-unit.json')['contribution_state'].get('unresolved_rival_explanations'))

    def test_short_prompt_does_not_evict_old_claims_or_confuse_reused_ids(self):
        long_id = 'baseline_' + 'z' * 104
        write_ledger(row(long_id), row('shared_id'), row('shared_id', dataset='POPE'))
        obs = next(r for r in pp.build_tables()['rows'] if r['dataset'] == 'POPE')
        td, _, _ = self.prepare(1)
        items = [dict(claim='Persistent effect', supporting_ids=[long_id])]
        items.extend(dict(claim='Hypothesis %s' % i) for i in range(6))
        items.append(dict(claim='Scoped response', supporting_ids=[obs['observation_key'], 'shared_id']))
        self.settle(td, contribution_update={'candidate_claims': items})
        td, _, _ = self.prepare(2)
        visible = w.load(td/'work-unit.json')['contribution_state']
        self.assertEqual(len(visible['candidate_claims']), 4)
        self.assertIn('full_record', visible)
        self.assertEqual(visible['candidate_claims'][-1]['supporting_ids'], [obs['observation_key']])
        self.settle(td, contribution_update={'candidate_claims': [
            dict(claim='Persistent effect', opposing_ids=[obs['observation_key']])]})
        retained = w.load(w.COMMITMENT_STATE)['contribution_state']['candidate_claims']
        self.assertEqual(len(retained), 8)
        self.assertEqual(retained[-1]['supporting_ids'], [long_id])
        self.assertEqual(retained[-1]['evidence_links'], 'mixed')

    def test_supersession_is_scoped_and_does_not_delete_an_independent_arm(self):
        write_ledger(row('old'), row('old', dataset='POPE'), row('fix', 0.4, supersedes='old'))
        rows = pp.build_tables()['rows']
        self.assertEqual(sorted((r['exp_id'], r['dataset']) for r in rows), [('fix', 'MathVista'), ('old', 'POPE')])
        write_ledger(row('old'), row('proposed', 0.4, supersedes='old', status='running'))
        self.assertEqual([r['exp_id'] for r in pp.build_tables()['rows']], ['old'])

    def test_scope_progress_and_useful_negatives(self):
        def changed(r, goal='Improve accuracy on mathvista dev', primary=''):
            return ev.project_progress({}, goal, primary, [r], [], True, False, False, False, 't',
                                       extractor=st._extract_observations)['target_changed']
        self.assertFalse(changed(row(dataset='POPE')))
        self.assertFalse(changed(row(dataset='CIFAR-100'), 'Improve accuracy on CIFAR-10 dev'))
        self.assertFalse(changed(row(probe_validated=True)))
        for k in ('elapsed_seconds', 'train_samples'):
            self.assertFalse(changed(dict(status='completed', dataset='MathVista', metrics={k: 3})))
        self.assertTrue(changed(row(outcome='DISCARD')))
        self.assertTrue(changed(dict(status='completed', metrics={'accuracy': 0.6})))
        self.assertTrue(changed(row(metric_name='elapsed_seconds'), 'Improve elapsed seconds', 'elapsed_seconds'))

    def test_auxiliary_measurement_cannot_be_relabeled_as_the_target(self):
        loss = row('only-loss', None, metrics={'loss': .91})
        nested = row('nested', None, result={'metrics': {'eval': {'accuracy': .82}}})
        control = row('latency', 12, metric_name='latency_ms')
        write_ledger(loss, nested, control)
        self.assertIsNone(st._extract_observations(loss)[0])
        self.assertIsNone(brief.observation(loss)['value'])
        self.assertEqual(brief.observation(nested)['value'], .82)
        self.assertEqual(st._extract_observations(loss)[2]['loss'], .91)
        matched, _, _ = ev.target_observations('Improve accuracy on MathVista dev', '',
                                               [control, nested, loss], extractor=st._extract_observations)
        self.assertEqual(matched, [nested])
        table = {r['exp_id']: r['value'] for r in pp.build_tables()['rows']}
        self.assertEqual(table, {'latency': 12, 'nested': .82})

    def test_legacy_key_upgrade_then_corrected_nested_measurement(self):
        a = dict(exp_id='old', dataset='MathVista', split='dev', status='completed', result={'accuracy': .8})
        b = dict(a, result={'accuracy': .1})
        self.assertEqual(ev.row_key(a, 2), ev.row_key(b, 2))
        self.assertNotEqual(ev.row_key(a), ev.row_key(b))
        self.assertEqual(ev.row_key(a), ev.row_key(dict(a, notes='Edited explanation')))
        write_ledger(a)
        td, _, _ = self.prepare(1)
        plan = w.load(td/'context-plan.json')
        plan.update(initial_row_key_version=2, initial_rows=[ev.row_key(st.load_experiments(Path('.'))[0], 2)])
        put(td/'context-plan.json', plan)
        self.settle(td, contribution_update={'candidate_claims': [dict(claim='Old result', supporting_ids=['old'])]})
        memory = w.load(w.COMMITMENT_STATE)
        self.assertFalse(memory['project_progress']['target_changed'])
        self.assertEqual(memory['observed_row_key_version'], ev.ROW_KEY_VERSION)
        td, _, _ = self.prepare(2)
        write_ledger(b)
        self.settle(td)
        memory = w.load(w.COMMITMENT_STATE)
        self.assertTrue(memory['project_progress']['target_changed'])
        self.assertFalse(memory['contribution_state']['candidate_claims'][0]['supporting_ids'])
        self.assertEqual(pp.build_tables()['rows'][0]['value'], .1)
        current = st.load_experiments(Path('.'))[0]
        self.assertEqual(pp.build_tables()['rows'][0]['observation_key'], brief.observation(current)['observation_key'])

    def test_job_exit_and_other_work_cannot_close_a_writing_request(self):
        bp = w._blueprint_payload('source', 'ENTER_PAPER_MATRIX',
                                 {'paper_matrix': {'winning_comparator_runs': ['arm_main'],
                                                   'missing_critical_comparison': 'Compare MathVista dev accuracy'}}, st)
        bp.update(status='running_job', bound_run_ids=['done'])
        put(w.ACTIVE_BLUEPRINT, bp)
        with mock.patch.object(w, '_collect_job_run_states', return_value=(set(), {'done'}, set(), {})):
            self.assertEqual(w._active_blueprint_for_dispatch({}, '', '', smod=st)[0]['turn_id'], 'source')
            td, plan, _ = self.prepare(1)
            Path('context.py').write_text('print("hello")')
            put(td/'progress.json', dict(changes=[dict(path='context.py')]))
            write_ledger(row(), row('done', dataset='POPE', status='completed'))
            self.settle(td, artifact_refs=['context.py'])
            self.assertNotEqual(w.load(w.ACTIVE_BLUEPRINT)['status'], 'executed')
            matrix = Path('paper/EVIDENCE_MATRIX.md')
            matrix.write_text('The matched result for done is still missing.')
            self.assertTrue(w._matrix_delivery(bp, plan, [], st))
            self.assertFalse(bp['scientific_evidence_backed'])
            write_ledger(row(), row('done', score=.55, outcome='DISCARD'))
            self.assertFalse(w._matrix_delivery(bp, {}, [], st))
            matrix.write_text('Matched MathVista dev: done, accuracy 0.55, no gain.')
            self.assertTrue(w._matrix_delivery(bp, {}, [], st))
            self.assertTrue(bp['scientific_evidence_backed'])

    def test_review_merge_priority_and_correctly_scoped_response(self):
        Path('draft.tex').write_text('v1')
        put('A.json', {'critiques': [dict(id='W1', summary='Check paired effect', claim='Accuracy',
                                        needed_evidence='paired predictions')]})
        pp.ingest_review('A.json', manuscript_path='draft.tex')
        put('B.json', {'critiques': [dict(id='Q%d'%i, severity='MINOR', summary='Other %d'%i) for i in range(16)]
                        + [dict(id='W1', summary='Check paired effect', claim='Latency',
                                needed_evidence='timings', severity='FATAL')]})
        pp.ingest_review('B.json')
        put('empty.json', {'bad_format': 1})
        before = Path(pp.REVIEW_HISTORY).read_bytes()
        self.assertEqual(pp.ingest_review('empty.json')['total_critiques'], 0)
        self.assertEqual(Path(pp.REVIEW_HISTORY).read_bytes(), before)
        Path('draft.tex').write_text('v2')
        td, plan, text = self.prepare('first')
        self.assertEqual(len(plan['pending_review_critiques']), 18)
        self.assertEqual(plan['pending_review_critiques'][0]['severity'], 'FATAL')
        self.assertEqual(text.count('paired predictions'), 1)
        self.assertIn('stale review', text)
        self.assertEqual(len(plan['presented_review_ids']), 4)
        fp = plan['presented_review_ids'][0]
        self.assertTrue(pp.update_review(responses=[dict(id='W1', note='ambiguous')])['unmatched'])
        write_ledger(row('timing', 12, metric_name='latency_ms'))
        self.settle(td, review_responses=[dict(fingerprint=fp, evidence_id='timing', note='Reported timing by condition')])
        w.settle(td)
        self.assertEqual(pp.ingest_review('B.json')['new_actionable_critiques'], 0)
        Path('copy.json').write_bytes(Path('B.json').read_bytes())
        self.assertEqual(pp.ingest_review('copy.json')['new_actionable_critiques'], 0)
        self.assertEqual(len(pp.review_queue()), 17)
        _, next_plan, _ = self.prepare('second')
        self.assertTrue(set(plan['presented_review_ids']).isdisjoint(next_plan['presented_review_ids']))
        resolved = w.load(Path(pp.REVIEW_HISTORY))['resolved_critiques']
        self.assertEqual(len(resolved[0]['responses']), 1)
        pp.update_review(responses=[dict(fingerprint=fp, note='new setting to check', reopen=True)])
        self.assertEqual(len(pp.review_queue()), 18)

    def test_new_version_during_a_turn_and_failed_turn_are_not_acked(self):
        c = dict(id='W1', summary='Check paired effect')
        put('A.json', {'critiques': [c]})
        pp.ingest_review('A.json')
        td, plan, _ = self.prepare('first')
        put('B.json', {'critiques': [dict(c, severity='FATAL')]})
        pp.ingest_review('B.json')
        key = plan['presented_review_ids'][0]
        self.settle(td, review_responses=[dict(fingerprint=key, note='Applies to A')])
        self.assertEqual(len(pp.review_queue()), 1)
        td, plan, _ = self.prepare('second')
        self.assertEqual(plan['presented_review_ids'], [key])
        self.settle(td, rc=1, review_responses=[dict(fingerprint=key, note='Failed work')])
        self.assertFalse(pp.review_queue()[0].get('presented_turn'))
        td, plan, _ = self.prepare('third')
        result = self.settle(td, status='failed', review_responses=[dict(fingerprint=key, note='Incomplete')])
        self.assertNotIn('presented_evidence_id', result)
        self.assertFalse(pp.review_queue()[0].get('presented_turn'))

    def test_generated_rows_round_trip_with_same_id_negative_and_unknown(self):
        write_ledger(row('shared_id', outcome='DISCARD'), row('shared_id', dataset='POPE'),
                     row('running_id', status='running'), row('valid_item'))
        tables = pp.build_tables()
        for fmt in ('markdown', 'latex'):
            draft = Path('draft.' + fmt)
            draft.write_text(tables[fmt])
            report = pp.audit_manuscript(draft)
            self.assertTrue(report['ok'], report)
            self.assertIn('shared_id', report['negative_cited_runs'])
            draft.write_text(tables[fmt].replace(' | ', '   |    ').replace(' & ', '   &    '))
            self.assertTrue(pp.audit_manuscript(draft)['ok'])
            draft.write_text(tables[fmt].replace('0.6000', '0.9000', 1))
            self.assertTrue(pp.audit_manuscript(draft)['unmatched_observations'])
        draft.write_text('See running\\_id and run_id=unseen. Describing invalid_item independently.')
        report = pp.audit_manuscript(draft)
        self.assertEqual(report['invalid_cited_runs'], ['running_id'])
        self.assertEqual(report['unknown_cited_runs'], ['unseen'])
        self.assertNotIn('valid_item', report['cited_ledger_runs'])

    def test_main_stream_never_inherits_child_usage_and_brief_agrees(self):
        td = Path('turns/stream')
        td.mkdir()
        def start(mid, parent=None):
            return dict(type='message_start', message=dict(id=mid), parent_tool_use_id=parent)
        def delta(mid, n):
            return dict(type='message_delta', message_id=mid, usage=dict(input_tokens=n, cache_read_input_tokens=0))
        trace = td / 'engine-stdout.jsonl'
        events = [start('main'), delta('main', 145000), start('child', 'tool'), delta('child', 7000),
                  dict(type='message_delta', message_id='main', usage=dict(input_tokens=12))]
        trace.write_text(''.join(json.dumps(e)+'\n' for e in events))
        ctx = w.observe_request_context(trace)
        self.assertEqual(ctx['input_tokens'], 145000)
        self.assertEqual(brief.activity(td.name)['total_observed_input'], 152000)
        live = heartbeat.LiveContext(td, w)
        live.poll()
        self.assertTrue(w.load(td/'request-context-live.json')['handoff_suggested'])
        trace.write_text(''.join(json.dumps(e)+'\n' for e in [start('child', 'tool'), delta('child', 170000)]))
        live.poll()
        self.assertIsNone(w.observe_request_context(trace)['input_tokens'])
        self.assertFalse(w.load(td/'request-context-live.json')['handoff_suggested'])

    def test_legacy_child_override_cannot_bypass_parent_quota(self):
        os.environ['LEMVO_COLLEAGUE'] = 'codex'
        td = Path('turns/probe')
        td.mkdir()
        err = 'API Error: Request rejected (429) · You have reached your 5-hour usage limit.'
        self.assertEqual(rt.service_kind(json.dumps(dict(type='api_error', message=err, code=429))), 'quota')
        rt.service_quota('record', int(time.time()) + 500)
        with adv._transport_quota_env('codex', parent_engine='claude'):
            rt.service_quota('record', int(time.time()) - 5)
        with mock.patch.object(adv, 'invoke', return_value={'advice': 'test'}) as call:
            result = adv.proactive_consult(td, {}, {'evidence_id': 'q', 'series': [{'x': 1}],
                                           'notable_contrasts': [{'id': 'sample', 'delta_vs_reference': -1}]}, [])
            self.assertFalse(result)
            call.assert_not_called()
        self.assertTrue(rt.service_quota('check'))
        with adv._transport_quota_env('codex', parent_engine='claude'):
            self.assertEqual(rt.service_quota('check'), 'probe-pending')

    def test_reviewer_table_responses_evidence_retraction_and_escalation(self):
        md = ('### Summary\n- CRITICAL: 1\n| # | Finding | Severity | Suggested fix |\n'
              '|---|---|---|---|\n| 1 | Missing control A\\|B | **CRITICAL** | Pair the arms |\n')
        Path('review.md').write_text(md)
        self.assertEqual(pp.ingest_review('review.md')['total_critiques'], 1)
        item, = pp.review_queue()
        self.assertEqual((item['summary'], item['severity']), ('Missing control A|B','CRITICAL'))
        fp = item['fingerprint']
        pp.update_review(shown=[item], turn_id='read')
        self.assertEqual(pp.review_queue()[0]['response_state'], 'presented')
        def reply(**kw):
            return pp.update_review(responses=[dict(fingerprint=fp, note='Control', **kw)])
        self.assertEqual(reply(disposition='planned')['pending'], [fp])
        self.assertEqual(reply(disposition='addressed')['pending'], [fp])
        self.assertEqual(reply(evidence_id='imaginary')['invalid_evidence'], [fp])
        self.assertEqual(pp.review_queue()[0]['response_state'], 'responded')
        write_ledger(row('ctrl', status='running'))
        self.assertEqual(reply(evidence_id='ctrl')['invalid_evidence'], [fp])
        write_ledger(row('ctrl'))
        reply(evidence_id='ctrl')
        self.assertFalse(pp.review_queue())
        self.assertEqual(pp._history(Path(pp.REVIEW_HISTORY))['resolved_critiques'][0]['response_state'], 'evidenced')
        Path('review.md').write_text(md.replace('CRITICAL','FATAL'))
        pp.ingest_review('review.md')
        self.assertEqual(pp.ingest_review('review.md')['new_actionable_critiques'], 0)
        again, = pp.review_queue()
        self.assertEqual((again['severity'], again['fingerprint']), ('FATAL', fp))
        self.assertFalse(again.get('presented_turn'))
        reply(evidence_id='ctrl')
        write_ledger(row('ctrl', retracted=True))
        self.assertEqual(pp.review_queue()[0]['needs_review'], 'evidence_changed')

    def test_review_bullet_and_text_fix(self):
        Path('review.md').write_text('- CRITICAL: Clarify table caption\n')
        pp.ingest_review('review.md')
        item, = pp.review_queue()
        self.assertEqual(item['severity'], 'CRITICAL')
        pp.update_review(responses=[dict(fingerprint=item['fingerprint'], note='Revised caption', disposition='addressed')])
        self.assertFalse(pp.review_queue())

    def test_supervisor_consumes_only_requested_question_and_respects_preview(self):
        os.environ['LEMVO_COLLEAGUE'] = 'auto'
        Path('.lemvo-delegation').write_text('inline\n')
        self.assertEqual('claude', adv._resolve_colleague_transport('claude'))
        self.assertEqual('codex', adv._resolve_colleague_transport('codex'))
        write_ledger(row(role='baseline'), row('anomaly', 0.23, purpose='diagnostic'))
        with mock.patch.dict(w._MOD_CACHE, {str(T / 'research-colleague.py'): adv}), \
                mock.patch.object(adv, 'invoke', side_effect=AssertionError('preview calls a model')) as call:
            _, plan, _ = self.prepare('solo')
            call.assert_not_called()
            self.assertFalse(plan.get('colleague_usage'))
        def trigger(keys):
            return adv.detect_proactive_trigger(dict(evidence_id='x',notable_contrasts=[
                dict(id='probe',delta_vs_reference=-.07,value=0.2,reference='base')]),
                contribution_state=dict(missing_evidence=['baseline']),kind='writing',event_keys=keys)[0]
        seen = set()
        self.assertEqual(trigger(seen), 'divergent_evidence')
        self.assertEqual(len(seen), 1)
        Path('.lemvo-colleague').mkdir(exist_ok=True)
        put('.lemvo-colleague/decisions.json', dict(attempted=list(seen)))
        self.assertEqual(trigger(set()), 'escalation_missing_peers')

    def test_lens_opening_reuses_moves_without_reading_two_manuals(self):
        write_ledger()
        Path('research-state.yaml').write_text('project:\n  objective: Improve memory use\n'
                                               'research_plan:\n  stage: exploration\n')
        td, plan, prompt = self.prepare('start')
        self.assertEqual(plan.get('lens_design_stage'), 'opening')
        self.assertEqual(plan.get('lens_mode'), 'discovery')
        self.assertEqual(prompt.count('LENS DISCOVERY'), 1)
        self.assertIn('paper-to-method', prompt)
        self.assertIn('--brief --save', prompt)
        refs = w.load(td / 'work-unit.json')['relevant_skill_paths']
        for shared in ('shared-references/paper-to-method.md',
                       'shared-references/neighbor-to-method.md',
                       'shared-references/grounded-ideation.md'):
            self.assertIn(shared, refs)
        for interactive_skill in ('brainstorming-research-ideas/SKILL.md',
                                  'creative-thinking-for-research/SKILL.md'):
            self.assertNotIn(interactive_skill, refs)
        self.settle(td)
        Path('research-state.yaml').write_text('research_plan:\n  stage: confirmation\n')
        _, _, confirmed = self.prepare('fixed')
        self.assertNotIn('LENS DISCOVERY', confirmed)
        self.assertNotIn('LENS EVOLUTION', confirmed)

    def test_lens_result_context_is_scoped_cheap_and_not_stuck_on_old_diagnostics(self):
        Path('research-state.yaml').write_text(
            'project:\n  objective: Recover missing geometry coordinates reliably\n'
            'research_plan:\n  stage: exploration\n', encoding='utf8')
        Path('literature').mkdir()
        Path('literature/scout-initial.md').write_text(
            '## 2. Cards\nPAPER CARD [paper_id=42]\nMechanism: recover missing coordinates\n'
            'Why hard: occlusion breaks correspondence\n'
            'Prior attempts (pitfall audit):\n  - dense matcher -> why_insufficient: fails under truncation\n'
            'Fails when: truncated\n---\n## 5. Peers\n### 1. [test] Geometry benchmark\n'
            '- Abstract: Evaluates coordinate recovery under truncation.\n'
            + 'ignored text' * 900, encoding='utf8')
        obs = [row(role='baseline'), row('coord', 0.45, purpose='diagnostic')]
        write_ledger(*obs)
        t, _, first = self.prepare('a')
        self.assertIn('LENS EVOLUTION', first)
        self.assertIn('manipulable', first)
        self.assertNotIn('recover missing coordinates', first)
        first = load('lemvo-lens').deliver_challenge(
            Path.cwd(), 'recover coordinates from geometry under occlusion', t, lambda _: None)
        self.assertIn('recover missing coordinates', first)
        self.assertIn('occlusion breaks correspondence', first)
        self.assertIn('Geometry benchmark', first)
        self.assertIn('truncated', first)
        self.assertNotIn('ignored text' * 100, first)
        self.settle(t)
        t, _, same = self.prepare('b')
        self.assertNotIn('LENS EVOLUTION', same)
        self.settle(t)
        write_ledger(*(obs + [row('new_method', 0.78)]))
        _, _, fresh = self.prepare('c')
        self.assertEqual(fresh.count('LENS EVOLUTION'), 1)
        self.assertNotIn('manipulable', fresh)
        self.assertIn('new_method', fresh)
        self.assertNotIn('IDEA_GATE_REJECTION', fresh)

    def test_lens_console_brief_preserves_source_and_json(self):
        import contextlib
        import io
        lens, ip = load('lemvo-lens'), load('insightpro-client')
        res = dict(query='public topic', recent_papers=[dict(paper_id='A', title='Retrieval')],
                   enriched_paper_cards=[dict(paper_id=10, title='Transport',
                                              insight=dict(mechanism='Swap roles', fails_when='Unpaired'),
                                              thesis='Full source ' * 500)],
                   errors=['backend offline'], accepted_peers=[dict(title='Matched comparison')])
        target = Path('literature/scout-report.md')
        def invoke(extra):
            with mock.patch.object(ip.InsightProClient, 'scout', return_value=res), \
                    mock.patch.object(lens.runpy, 'run_path', return_value={'main': ip.main}), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(lens.main(['scout', 'public topic', '--brief'] + extra), 0)
                return out.getvalue()
        text = invoke(['--save', str(target)])
        full = target.read_text(encoding='utf8')
        self.assertEqual(full, ip._format_human('scout', res) + '\n')
        for hint in ('Retrieval', 'Swap roles', 'Unpaired', 'Matched comparison', 'backend offline'):
            self.assertIn(hint, text)
        self.assertLess(len(text), len(full))
        self.assertEqual(json.loads(invoke(['--json'])), res)

    def test_direct_writing_session_hint_preserves_the_instruction(self):
        put(w.CONTEXT, dict(sid='old', kind='experiment', engine='claude', phase='experiment'))
        Path('.autoloop-session-id').write_text('old')
        for i, request in enumerate(('Write the manuscript for this project.', '请帮我撰写论文初稿', '请根据目前结果撰写论文初稿。')):
            _, plan, prompt = self.prepare(i, request)
            self.assertIn(request, prompt)
            self.assertEqual(plan['session_action'], 'fresh')
            self.assertIn('PAPER & VENUE PIPELINE', prompt)
            self.assertNotIn('EVIDENCE-TO-DESIGN HANDOFF', prompt)
            self.assertNotIn('--page-limit 8', prompt)
        for i, request in enumerate(('Do not write the paper. Run the baseline.', '先不要写论文，请继续跑对照。')):
            _, _, prompt = self.prepare(i + 3, request)
            self.assertNotIn('PAPER & VENUE PIPELINE', prompt)


if __name__ == '__main__':
    unittest.main()
