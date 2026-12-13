"""Regression tests for autonomous decisions. No model, network or GPU required."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TPL = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), str(TPL / (name + '.py')))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ev = load('research-evidence')
work = load('work-unit')
strategy = work._load_strategy_module()
jobs = load('job-events')
gate = load('idea-gate')
support = load('runtime-support')


def row(name, value, **params):
    base = dict(exp_id=name, metric=value, status='completed', family_id='context',
                tier='T2', direction_id='A', split='dev', eval_contract='matched-dev',
                metric_name='exact_match', direction='maximize', outcome='completed')
    base.update(params)
    return base


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.root = Path(tmp.name)
        self.path = self.root / 'logs/experiments.jsonl'
        self.path.parent.mkdir()
        self.frontier()

    def frontier(self):
        strategy.upsert_direction(self.root, 'A', title='Context signal', status='probing',
                                  linked_families=['context'], set_active=True)
        strategy.upsert_direction(self.root, 'B', title='Memory intervention', status='queued')

    def append(self, *rows):
        with self.path.open('a', encoding='utf8') as f:
            for r in rows:
                f.write(json.dumps(r) + '\n')

    def analyze(self):
        snapshot = strategy.analyze(self.root)
        return snapshot, snapshot['direction_frontier']['active_direction']

    def test_retain_trajectory_without_claiming_confirmation(self):
        self.append(row('baseline', .5, tier='T0'))
        self.append(*(row('retrieval_%d' % i, .5 + i * .03, baseline_metric=.5)
                      for i in range(1, 13)))
        snap, cur = self.analyze()
        series = snap['evidence_brief']['series'][0]
        self.assertAlmostEqual(.86, series['best_observed'][1])
        self.assertEqual(12, series['observed_advances'])
        self.assertEqual(0, cur['breakthroughs'])
        self.assertNotEqual(cur['status'], 'exhausted')
        self.assertGreater(cur['positive_signals'] + cur['probe_positive_signals'], 0)

    def test_relabelled_noise_cannot_hide_plateau(self):
        Path(strategy.STRATEGY_POLICY).write_text(json.dumps({'noise_band': .01}))
        self.append(row('baseline', .5, tier='T0'))
        for i in range(1, 25):
            self.append(row('alpha_sweep_%d' % i, .50 + .0001*i, tier='T1',
                            outcome='KEEP', summary='Input integrity check passed.',
                            baseline_metric=.5, config={'alpha': i * .001}))
        snap, cur = self.analyze()
        self.assertEqual(0, cur['positive_signals'] + cur['probe_positive_signals'])
        self.assertTrue(snap['direction_pivot_suggested'])
        self.assertTrue(snap['direction_pivot_escalation_armed'])

    def test_scope_and_negative_language(self):
        self.append(row('baseline', .50, tier='T0'))
        self.append(row('null_rejected', .68, baseline_metric=.50, significant=True,
                        outcome='Rejected the null hypothesis. No samples were discarded.'))
        snap, cur = self.analyze()
        self.assertEqual(.68, snap['anchor_best'])
        self.assertFalse(ev.explicit_negative('No samples were discarded.'))
        self.assertFalse(ev.explicit_negative('Rejected the null hypothesis'))
        self.assertFalse(strategy._is_probe_positive_text({}, 'input integrity check passed'))
        self.assertFalse(strategy._is_probe_positive_text({}, 'not_validated'))
        for k, a, b in (('eval_size', 10, 500), ('split', 'dev', 'test'),
                        ('dataset', 'M', 'Z'), ('seed', 1, 3), ('metric_name', 'a', 'b')):
            self.assertFalse(ev.compatible({k:a}, {k:b}), k)

    def test_ledger_corrections_do_not_displace_next_direction(self):
        rows = [row('old%d' % i, .4, outcome='DISCARD') for i in range(6)]
        self.append(*rows)
        strategy.pivot_direction(self.root, 'A', 'B')
        self.append(*(dict(r, retracted=True) for r in rows))
        self.append(*(row('new%d' % i, .4, family_id='memory', direction_id='B', outcome='DISCARD')
                      for i in range(6)))
        snap, cur = self.analyze()
        self.assertEqual('B', cur['id'])
        self.assertEqual(6, cur['completed_runs'])

    def test_old_dispatch_is_not_an_attempt_against_reopened_direction(self):
        running = [row('early%d' % i, None, status='running') for i in range(6)]
        self.append(*running)
        strategy.pivot_direction(self.root, 'A', 'B')
        strategy.upsert_direction(self.root, 'A', core_hypothesis='With new controls',
                                  reopen_when='New matched controls')
        strategy.pivot_direction(self.root, 'B', 'A')
        self.append(*(dict(r, status='completed', metric=.3, outcome='DISCARD') for r in running))
        self.assertEqual(0, self.analyze()[1]['completed_runs'])
        self.append(row('genuinely_new', .61))
        self.assertEqual(1, self.analyze()[1]['completed_runs'])

    def test_pivot_advice_cannot_overwrite_new_frontier(self):
        rev = strategy.frontier_revision(strategy.load_directions(self.root))
        strategy.upsert_direction(self.root, 'B', status='parked')
        strategy.upsert_direction(self.root, 'C', title='Different path', status='queued')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            strategy.pivot_direction(self.root, 'A', 'B', expected_revision=rev)
        self.assertEqual('A', strategy.load_directions(self.root)['active_direction_id'])
        strategy.pivot_direction(self.root, 'A', 'C')
        self.assertEqual('C', strategy.load_directions(self.root)['active_direction_id'])

    def test_true_run_parameters_are_not_the_loop_label(self):
        path = Path('measured.json')
        measured = ev.write_measurement(path, exp_id='compression', metrics={'bytes': 3984},
            effective_config={'zlib': {'level': 1}}, requested_config={'zlib': {'level': 9}})
        self.assertEqual('implementation_invalid', measured['status'])
        self.assertEqual(['zlib.level'], measured['config_check']['conflicts'])
        self.assertTrue(ev.invalid(measured))
        self.assertEqual('unknown', ev.config_check({'requested_config': {'a': 1}})['status'])
        # A detached producer only knows its effective params. The parent knows the request.
        ev.write_measurement(path, exp_id='compression', run_id='test-run', metrics={'bytes': 3984},
                             effective_config={'level': 1})
        result = jobs.marker(str(path), {'run_id': 'test-run', 'requested_config': {'level': 9}}, False)
        self.assertEqual('failed', result['state'])
        self.assertTrue(result['result']['implementation_invalid'])
        self.assertFalse(result['metrics'])
        matched = jobs.marker(str(path), {'run_id':'test-run', 'requested_config': {'level': 1}}, False)
        self.assertEqual('succeeded', matched['state'])
        self.assertEqual(3984, matched['metrics']['bytes'])

    def test_invalid_configuration_never_kills_hypothesis(self):
        self.append(row('baseline', .50, tier='T0'), row('real', .68, baseline_metric=.5, significant=True))
        self.append(*(row('err%d' % i, .99, baseline_metric=.5, significant=True,
                          requested_config={'k':9}, effective_config={'k':1}) for i in range(6)))
        snap, cur = self.analyze()
        self.assertEqual(.68, snap['anchor_best'])
        self.assertEqual(1, cur['completed_runs'])
        self.assertTrue(snap['evidence_brief']['implementation_issues'])

    def test_paper_alias_and_missing_number(self):
        self.append(row('good', .92, baseline_metric=.7, run_id='alias'))
        self.append({'exp_id':'good','retracted':True})
        self.append(row('new', .91, baseline_metric=.7, summary='No regression observed.'))
        self.append(row('unknown', 'NaN', baseline_metric=.7))
        records, _ = gate._load_exp_ledger_state(self.root)
        for bad in ('good', 'alias', 'unknown'):
            self.assertTrue(gate._validate_winning_comparator_run(bad, records), bad)
        self.assertFalse(gate._validate_winning_comparator_run('new', records))

    def test_interim_metrics_are_not_a_win_or_a_finished_experiment(self):
        self.append(row('baseline', .5, tier='T0'))
        for status in ('running', 'pending', 'queued', 'evaluating', 'evaluation_pending',
                       'cancelled', 'error', 'dispatched', 'failed', 'withdrawn'):
            self.append(row(status, .99, status=status, significant=True, baseline_metric=.5))
        self.append(row('nested-running', .99, result={'status':'running'}, significant=True))
        snap, _ = self.analyze()
        self.assertEqual(1, snap['completed_experiments'])
        self.assertEqual(.5, snap['anchor_best'])
        self.assertEqual(['baseline', .5], snap['evidence_brief']['series'][0]['best_observed'])
        records, _ = gate._load_exp_ledger_state(self.root)
        for eid, rec in records.items():
            if eid != 'baseline':
                self.assertFalse(work._row_is_valid_completed(rec), eid)
                self.assertTrue(gate._validate_winning_comparator_run(eid, records), eid)

    def test_completion_does_not_inherit_partial_score_or_significance(self):
        self.append(row('baseline', .50, tier='T0'))
        self.append(row('partial', .99, status='running', significant=True, paired_ci=[.4,.5],
                        run_id='run_partial', requested_config={'rate':1}),
                    dict(run_id='run_partial', status='completed', metrics={'exact_match':.62},
                         effective_config={'rate':1}))
        self.append(row('no_eval', .97, status='running', significant=True, baseline_metric=.5),
                    dict(exp_id='no_eval', status='completed'))
        snap, _ = self.analyze()
        self.assertEqual(.50, snap['anchor_best'])
        self.assertEqual(['partial', .62], snap['evidence_brief']['series'][0]['best_observed'])
        records, _ = gate._load_exp_ledger_state(self.root)
        self.assertEqual('matched', ev.config_check(records['partial'])['status'])
        self.assertEqual(.62, ev.primary_value(records['partial']))
        self.assertIsNone(ev.primary_value(records['no_eval']))
        self.assertTrue(gate._validate_winning_comparator_run('no_eval', records))

    def test_erratum_revokes_the_named_run_and_its_alias_in_paper_table(self):
        self.append(row('base', .5, tier='T0'), row('withdraw_this', .91, run_id='alias',
                                                   significant=True, baseline_metric=.5),
                    {'exp_id':'erratum', 'retracted':True, 'retracts':['withdraw_this']})
        records, _ = gate._load_exp_ledger_state(self.root)
        self.assertEqual(.5, self.analyze()[0]['anchor_best'])
        for rid in ('withdraw_this', 'alias'):
            self.assertTrue(gate._validate_winning_comparator_run(rid, records))

    def test_progress_is_relative_to_the_research_question(self):
        p = {}
        for i in range(16):
            p = ev.project_progress({'project_progress': p}, 'Improve dev exact match', 'exact_match',
                                    [], [{'name':'metadata_coverage','value':.99, 'shard': i}],
                                    True, False, True, False, i+1)
        self.assertEqual(16, p['ancillary_turns'])
        self.assertFalse(p['target_changed'])
        same = ev.project_progress({}, 'Measure metadata coverage', 'metadata_coverage', [],
                                   {'metadata_coverage':.99}, True, False, True, False, 1)
        self.assertTrue(same['target_changed'])
        negative = ev.project_progress({'project_progress':p}, 'Improve dev exact match', 'exact_match',
                                        [row('loss', .29, outcome='DISCARD')], [], True, False, True, False, 17)
        self.assertTrue(negative['target_changed'])
        self.assertEqual(0, negative['work_since_target'])

    def test_diagnostic_and_candidate_are_not_baselines(self):
        events = [dict(row('first', .52), is_baseline=False, scope=['dev', 'accuracy', 'maximize']),
                  dict(row('debug', 1.), is_baseline=False, scope=['dev', 'accuracy', 'maximize'],
                       diagnostic=True)]
        series = ev.brief(events)['series'][0]
        self.assertIsNone(series['reference'])
        self.assertEqual(['first', .52], series['best_observed'])
        self.assertEqual(1, series['separate_diagnostics'])
        self.assertTrue(ev.brief(events[1:])['series'][0]['diagnostic_only'])

    def test_later_edit_does_not_erase_measured_implementation(self):
        td = Path('turns/test-a')
        td.mkdir(parents=True)
        Path('method.py').write_bytes(b'level = 8\n')
        Path('credentials.py').write_bytes(b'noise')
        Path('ignore.py').write_bytes(b'ignored')
        Path('.lemvo-snapshot-exclude').write_text('ignore.py\n')
        Path('token.py').write_text('api_key = "dummy_key_not_a_secret"')
        refs = ['method.py', 'ignore.py', '../sibling.py', 'credentials.py', 'token.py']
        if os.name != 'nt':
            Path('linked.py').symlink_to(Path('ignore.py'))
            refs.append('linked.py')
        result = {'status': 'completed', 'artifact_refs':refs, 'summary':'Measured dev signal',
                  'metrics':{'exact_match':.63}}
        (td/'work-result.json').write_text(json.dumps(result))
        settled = work.settle(td, 0)
        Path('method.py').write_bytes(b'level = 1\n')
        self.assertEqual(settled, work.settle(td, 0))
        saved = json.loads(Path(settled['source_at_settlement']).read_text())
        self.assertEqual(['method.py'], list(saved['files']))
        self.assertEqual('level = 8\n', saved['files']['method.py']['source'])
        handoff = work.bounded_handoff(settled)
        self.assertIn('implementation.json', handoff)
        self.assertNotIn('level = 8', handoff)
        other = Path('turns/test-b')
        other.mkdir()
        with patch.dict(os.environ, {'LEMVO_KEEP_TURN_SOURCE':'0'}):
            self.assertIsNone(ev.implementation_record(other, settled))

    def test_local_results_reach_a_new_worker_without_claiming_a_win(self):
        Path('research-state.yaml').write_text('project:\n  objective: Lower distortion\nresearch_plan:\n  stage: exploration\n')
        Path('.lemvo-mode').write_text('unattended\n')
        Path('input').write_text('Improve the method.')
        Path('method.py').write_text('original = 17')
        for i in range(2):
            td = Path('turns') / ('local%d' % i)
            work.prepare(td, Path('input'), td/'prompt')
            (td/'work-result.json').write_text(json.dumps({
                'summary':'local attempt %s' % i, 'metrics': [
                    {'name':'distortion','value':i+.03,'condition':'local fold %d' % i}],
                'status':'done' if i else 'partial', 'artifact_refs':['method.py'],
                'next_task':{'kind':'exploration','objective':'try a small retune'}}))
            first = work.settle(td, 0)
            self.assertEqual(first, work.settle(td, 0))
        dest = Path('turns/later')
        plan = work.prepare(dest, Path('input'), dest/'prompt')
        prompt = (dest/'prompt').read_text(encoding='utf8')
        self.assertEqual(['local0','local1'], plan['reported_work_turns'])
        self.assertIn('local fold 0', prompt)
        self.assertIn('local fold 1', prompt)
        self.assertIn('same source at settlement', prompt)
        self.assertNotIn('original = 17', prompt)
        self.assertFalse(self.path.exists())
        self.assertEqual(0, self.analyze()[1]['completed_runs'])
        Path('research-state.yaml').write_text('research_plan:\n  stage: confirmation\n')
        dest = Path('turns/fixed')
        work.prepare(dest, Path('input'), dest/'prompt')
        fixed = (dest/'prompt').read_text(encoding='utf8')
        self.assertNotIn('same source at settlement', fixed)
        self.assertNotIn('Derive a competing explanation', fixed)

    def test_worker_reports_are_bounded_provisional_and_retractable(self):
        prev = {}
        def remember(i, **opts):
            info = dict(source='explicit-work-result', summary='x'*10000, turn_id=str(i), status='completed')
            info.update(opts)
            data = [{'name':'error','value':i}, {'name':'discarded','value':.72,'retracted':True},
                    {'name':'not_ready','status':'running','value':.83}, {'name':'bad','value':'NaN'}]
            prev['reported_work'] = ev.reported_work(prev,info,data,[],True)
            return prev['reported_work']
        for i in range(18):
            trail = remember(i)
        self.assertEqual(['14','15','16','17'], [v['turn'] for v in trail])
        self.assertEqual([{'name':'error','value':17.}], trail[-1]['observations'])
        self.assertEqual(220,len(trail[-1]['reported']))
        self.assertEqual(trail,remember(17))
        self.assertEqual(trail,remember(18,status='waiting'))
        context = work._supervision_context({}, prev, [])
        remember(19)
        self.assertNotEqual(context,work._supervision_context({}, prev, []))
        self.assertEqual([], remember(20,retracted=True))
        self.assertEqual([],remember(21,status='failed'))
        invalid = work.clean_result(dict(status='retracted', metrics={'error': 10}),Path('turns/a'),0)
        self.assertEqual([], invalid['metrics'])
        self.assertEqual({'error':10}, invalid['excluded_metrics'])
        self.assertTrue(json.loads(work.bounded_handoff(invalid))['invalid_observation'])

    def test_custom_local_table_survives_restart_without_promoting_partial_score(self):
        Path('.lemvo-directions.json').unlink()
        Path('research-state.yaml').write_text('research_plan:\n  stage: exploration\n')
        Path('.lemvo-mode').write_text('unattended\n')
        Path('input').write_text('Continue.')
        run = dict(run_id='m1', kind='local evaluation', conditions={'split':'dev','metric':'response error'},
                   reference_err=.31, fitted_err=.24, tail_err=.39, seed=16)
        self.append(run, dict(run, run_id='m2',status='running',fitted_err=.01),
                    dict(run, run_id='m3',status='failed'), dict(run, run_id='m4',retracted=True))
        dest = Path('turns/restart')
        p = work.prepare(dest, Path('input'), dest/'prompt')
        self.assertFalse(p['bootstrap_scout_suggested'])
        snap = strategy.analyze(self.root)
        brief = snap['evidence_brief']
        self.assertFalse(brief['series'])
        self.assertEqual(0,snap['completed_experiments'])
        self.assertEqual(['m1'],[r['id'] for r in brief['unassigned_reports']])
        self.assertEqual({'reference_err':.31,'fitted_err':.24,'tail_err':.39},
                         brief['unassigned_reports'][0]['reported_values'])
        self.assertIn('no unique primary comparison',(dest/'prompt').read_text(encoding='utf8'))

    def test_side_comparison_does_not_reset_goal(self):
        for name in ('metadata_coverage', 'act', 'dev_coverage'):
            progress = ev.project_progress({}, 'Improve dev exact match', 'exact_match',
                                           [row('check', .99, metric_name=name, baseline_exp_id='other',
                                                paired_ci=[0, 1])], {}, True, False, True, False, 1)
            self.assertFalse(progress['target_changed'])
            self.assertEqual(1, progress['ancillary_turns'])

    def test_unmeasured_efficiency_does_not_clear_stagnation(self):
        for text in ('We would reduce latency from 12s to 6s.',
                     'No speedup was observed.', 'Timeout was reduced from 12s to 6s.'):
            self.assertFalse(strategy._extract_charter_and_cost({'summary':text})['efficiency_desc'], text)

    def test_loss_and_error_narratives_do_not_reverse_a_measured_gain(self):
        base = row('baseline_1', .56, metric_name='loss', direction='minimize',
                   tier='T0', outcome='baseline', run_id='control-arm')
        for text in ('Loss decreased from .56 to .23', 'Error rate decreased from .56 to .23',
                     'Rejected H0 for the primary effect', 'Rejected the null hypothesis of no improvement.',
                     'Discarded no samples. Loss decreased.', 'Loss: 0.23', 'Error: 0.23'):
            with self.subTest(text=text):
                self.path.write_text('')
                candidate = row('candidate', .23, outcome=text, significant=True,
                                metric_name='loss', direction='minimize', baseline_run_id='control-arm')
                self.append(base, candidate)
                series = self.analyze()[0]['evidence_brief']['series'][0]
                self.assertEqual((1, 1), (series['observed_advances'], series['breakthroughs']))
                records, _ = gate._load_exp_ledger_state(self.root)
                self.assertIsNone(gate._validate_winning_comparator_run('candidate', records))
                self.assertEqual('positive', work._adjudicate_attributed_outcome(
                    [candidate], sum_txt=text, target_texts=['A vs B'], all_exps=[base, candidate]))
        for text in ('Failed to reject H0', 'DISCARD', 'rejected', 'NULL', 'loss'):
            neg = dict(candidate, outcome=text)
            self.assertFalse(strategy.is_breakthrough(neg, .56, .01, 'minimize',
                anchor_exp_id='baseline_1', anchor_row=base), text)
            self.assertTrue(gate._validate_winning_comparator_run(
                'candidate', {'candidate':neg, 'control-arm':base}), text)

    def test_comparison_is_exact_and_preserves_the_observation(self):
        base = row('baseline_1', .5, tier='T0', run_id='run1')
        cand = row('candidate', .7, paired_ci=[.05,.3], baseline_exp_id='baseline_1')
        self.append(base, dict(cand, comparator='baseline_10'))
        snap = self.analyze()[0]
        self.assertEqual(.5, snap['anchor_best'])
        self.assertEqual(['candidate', .7], snap['evidence_brief']['series'][0]['best_observed'])
        for changes in ({'baseline_exp_id':'baseline_10'}, {'comparator':'baseline_10'},
                        {'baseline_exp_id':'run10', 'paired_ci':None, 'significant':True}):
            wrong = dict(cand, **changes)
            self.assertFalse(strategy.is_breakthrough(wrong, .5, .01,
                anchor_exp_id='baseline_1', anchor_row=base))
            self.assertEqual('awaiting_comparator', work._adjudicate_attributed_outcome(
                [wrong], target_texts=['A vs B'], all_exps=[base, wrong]))
            self.assertTrue(gate._validate_winning_comparator_run(
                'candidate', {'candidate':wrong, 'baseline_1':base, 'run1':base}))
        # The same nested metric is valid on either side.
        nested = dict(base, metric=None, metrics={'exact_match':.5})
        self.assertFalse(gate._validate_winning_comparator_run(
            'candidate', {'candidate':cand, 'baseline_1':nested}))
        self.assertEqual('positive', work._adjudicate_attributed_outcome(
            [cand], target_texts=['A vs B'], all_exps=[nested, cand]))

    def test_branch_preserves_evidence_without_inventing_wins_or_negatives(self):
        self.append(row('baseline_1', .55, tier='T0'),
                    row('signal', .69, baseline_exp_id='baseline_1',
                        outcome='Rejected the null hypothesis vs baseline. No samples were discarded.'),
                    row('retained', .55, outcome='KEEP'),
                    row('bad_config', .99, requested_config={'rate':1}, effective_config={'rate':2}),
                    row('weak', .45, baseline_exp_id='baseline_1', outcome='completed'),
                    row('pending_ref', .82, baseline_exp_id='absent', outcome='completed'))
        result = work.create_clean_branch_workspace(self.root, self.root/'branch', smod=strategy)
        ids = lambda key:[r['exp_id'] for r in result[key]]
        self.assertEqual(['signal'], ids('conditioned_positives'))
        self.assertEqual(['weak'], ids('conditioned_negatives'))
        self.assertEqual(['bad_config'], ids('implementation_or_runtime_failures'))
        self.assertEqual(['retained', 'pending_ref'], ids('unadjudicated_observations'))

    def test_service_backoff_survives_replay_and_distinguishes_account(self):
        self.assertEqual('temporary', support.service_kind('API error: 503'))
        self.assertEqual('account', support.service_kind('HTTP 429 insufficient_quota'))
        self.assertEqual('unknown', support.service_kind('Neural network for 500 samples'))
        self.assertEqual('unknown', support.service_kind('{"type":"item.completed","text":"HTTP 503"}'))
        with patch.dict(os.environ, {'LEMVO_RETRY_BASE_SEC':'12','LEMVO_RETRY_MAX_SEC':'30'}), \
                patch.object(support.time, 'time', return_value=100), contextlib.redirect_stdout(io.StringIO()):
            for turn, retry in [('one',112),('one',112),('two',124),('three',130)]:
                support.service_retry('record', turn)
                self.assertEqual(retry, json.loads(support.RETRY_FILE.read_text())['retry_epoch'])
            support.service_retry('clear')
            self.assertFalse(support.RETRY_FILE.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
