"""Controller-to-worker handoff, independent of vendor, model and GPU."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

tpl = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
def module(name):
    spec = importlib.util.spec_from_file_location(name, str(tpl / (name + '.py')))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

w = module('work-unit')
support = module('runtime-support')

class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = mock.patch.dict(os.environ, {'LEMVO_MESSAGE_KIND':'runtime'})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('LEMVO_DISABLE_PREFETCH_INSIGHTPRO', None)
        self.t = Path('turns/test')
        self.t.mkdir(parents=True)
        Path('input').write_text('read results', encoding='utf8')
        Path('.lemvo-mode').write_text('unattended')
        self.state('exploration')
        self.b = dict(name='同一个实验', run_id='B', status='running', comparison_group='two')
        w.atomic('.lemvo-jobs.json', [self.b])
        w.atomic(w.LAST_RESULT, dict(status='partial', next_task=dict(kind='experiment', objective='旧实现建议')))
        self.path = Path('.lemvo-receipts/a.json')
        self.path.parent.mkdir()
        self.a = dict(name='同一个实验', run_id='A', status='succeeded', consumed=False,
                      trigger='job-terminal', metrics={'unique_marker_92':42}, comparison_group='one')
        w.atomic(self.path, self.a)
    def state(self, stage):
        Path('research-state.yaml').write_text('project:\n  objective: 比较两种缓存淘汰算法\nresearch_plan:\n  stage: '+stage+'\n',encoding='utf8')
    def render(self):
        # A mocked local directory is deterministic even on installed hosts.
        with mock.patch.object(w, '_load_peer_catalog_module', return_value=None), \
             mock.patch.object(w, '_load_insightpro_module', side_effect=AssertionError('unexpected external prefetch')):
            plan = w.prepare(self.t, 'input', self.t/'prompt', 'claude')
        return plan, w.text(self.t/'prompt')
    def test_chinese_label_unknown_job_scope_can_think_without_disrupting_job(self):
        plan, prompt = self.render()
        self.assertTrue(plan['research_view']['parallel'])
        self.assertIn('previously_suggested_next_task',prompt)
        self.assertIn('lemvo-lens.py',prompt)
        self.assertNotIn('--status exhausted',prompt)
        self.assertNotIn('fork-branch .',prompt)
        self.assertFalse(plan['ideation_checkpoint_triggered'])
        self.assertEqual(w.load('.lemvo-jobs.json'),[self.b])
        self.assertFalse(w.load(self.path)['consumed'])
    def test_matching_comparison_waits_only_for_its_answer(self):
        w.atomic(self.path,dict(self.a,comparison_group='two'))
        plan,prompt=self.render()
        self.assertEqual(plan['research_view']['outstanding_comparisons'],['B'])
        self.assertIn('Pending arms',prompt)
        self.assertIn('NEW EVIDENCE',prompt)
        self.assertIn('within its constraints',prompt)
        self.assertIn('Aggregate differences alone',prompt)
    def test_only_explicit_parallel_metadata_allows_an_exclusive_workflow(self):
        b=dict(self.b,branch='任务乙',parallel_branch=True)
        self.assertFalse(w._active_job_blocks_ideation([b],'同一个实验','任务甲',{}))
        self.assertTrue(w._active_job_blocks_ideation([b],'完全不同','任务乙',{}))
        self.assertTrue(w._active_job_blocks_ideation([self.b],'完全不同','任务甲',{}))
        self.assertTrue(w._dag_handoff_override({},[b],[self.a]))
    def test_user_and_receipt_have_single_lossless_source(self):
        os.environ['LEMVO_MESSAGE_KIND']='user'
        guidance='<!-- message_id: one -->\n先保留对照\n<!-- message_id: two -->\n改用 CPU\n'
        (self.t/'job-batch.list').write_text(str(self.path)+'\n')
        support.receipts_format(self.t/'receipt-input.md',[self.path])
        receipt=w.text(self.t/'receipt-input.md')
        for p,s in [(self.t/'steer-message.md',guidance),(self.t/'input.md',receipt+guidance),
                    (Path('input'),'system guard\n'+receipt+guidance)]:
            p.write_text(s, encoding='utf8')
        plan,prompt=self.render()
        self.assertEqual(prompt.count('unique_marker_92'),1)
        self.assertEqual(prompt.count(guidance),1)
        self.assertIn('system guard',prompt)
        self.assertNotIn('previously_suggested_next_task',prompt)
        self.assertIn('unique_marker_92',w.text(self.t/'work-unit.json'))
        self.assertFalse(plan['direction_pivot_suggested'])
    def test_empty_batch_no_fallthrough_and_receipt_retained(self):
        (self.t/'job-batch.list').write_text('')
        _,prompt=self.render()
        self.assertNotIn('unique_marker_92',prompt)
        self.assertEqual(w.pending_receipts_context()[0]['run_id'],'A')
    def test_fixed_and_guided(self):
        for stage in ('replication','confirmation','reproduction'):
            self.state(stage)
            plan,prompt=self.render()
            self.assertFalse(plan['research_view']['available'])
            self.assertNotIn('NEW EVIDENCE:',prompt)
            self.assertNotIn('previously_suggested_next_task',prompt)
        self.state('exploration')
        Path('.lemvo-mode').write_text('guided')
        _,prompt=self.render()
        self.assertIn('In guided mode',prompt)
        self.assertNotIn('previously_suggested_next_task',prompt)
    def test_failure_and_no_new_evidence_do_not_trigger_lookup(self):
        evidence={'evidence_brief':dict(evidence_id='same',series=[1])}
        for fixed,locked,st in [(True,False,'succeeded'),(False,True,'succeeded'),(False,False,'failed')]:
            view=w._research_view(fixed,locked,True,[dict(self.a,status=st)],evidence,dict(evidence_id='same'))
            self.assertFalse(view['available'])
    def test_large_receipts_project_all_and_preserve_full_data(self):
        rows=[dict(self.a,run_id=str(i),result='x'*8000) for i in range(20)]
        preview=json.loads(w._receipt_preview(rows))
        self.assertEqual([x['run_id'] for x in preview],[str(i) for i in range(20)])
        self.assertIn('[19]',preview[-1]['read_full'])
        self.assertEqual(len(rows[19]['result']),8000)
    def test_recovery_preserves_invalid_path_and_retries_before_ack(self):
        batch=self.t/'job-batch.list'
        batch.write_text(str(self.path)+'\n.lemvo-receipts/b.json\n')
        with self.assertRaises(ValueError):
            support.receipts_consume(batch)
        self.assertTrue(w.load(self.path)['consumed'])
        w.atomic('.lemvo-receipts/b.json',dict(self.a,run_id='B'))
        support.receipts_consume(batch)
        self.assertTrue(w.load('.lemvo-receipts/b.json')['consumed'])
    def test_history_correction_survives_partial_line(self):
        Path('.lemvo-jobs-history.jsonl').write_text('{"run_id":"r","status":"ended","event_key":"a"}\n'
            '{"run_id":"r","status":"succeeded","supersedes_event_key":"a"}\n{"par')
        _,ok,bad,_=w._collect_job_run_states([])
        self.assertEqual(ok,{'r'})
        self.assertFalse(bad)
    def test_failed_turn_cannot_acknowledge_an_observation(self):
        result=dict(status='partial',handled_events=['a'*64,'not-a-key','a'*64])
        self.assertEqual(w.clean_result(result,self.t,0)['handled_events'],['a'*64])
        self.assertNotIn('handled_events',w.clean_result(result,self.t,429))

    def test_scope_counts_and_unreported_settings_stay_separate(self):
        rows=[dict(exp_id='base_scale9',scope=['m','dev','acc','maximize'],metric=.7,
                   sample_count=81,config_recorded=True),
              dict(exp_id='base_other',scope=['m','heldout','acc','maximize'],metric=.8)]
        table=w._ev.brief([dict(r,is_baseline=True) for r in rows])['series']
        self.assertEqual(table[0]['latest']['settings'],'unspecified')
        self.assertNotIn('sample_count',table[0]['latest'])
        self.assertEqual(table[1]['latest']['sample_count'],81)
        self.assertEqual(table[1]['observation_count'],1)

    def test_comparable_summary_is_order_and_rename_invariant_and_uses_explicit_refs(self):
        self.assertFalse(hasattr(w, '_contrast_note'))
        base = dict(exp_id='base', run_id='base', eval_contract='K2-single-seed', split='HallusionBench',
                    metric_name='sighted_acc', n=779, status='completed',
                    metrics={'sighted_acc': 0.7439, 'blind_acc': 0.4698, 'auc': 0.7798})
        vanilla = dict(exp_id='vanilla', run_id='vanilla', eval_contract='K2-single-seed', split='HallusionBench',
                       metric_name='sighted_acc', n=779, status='completed',
                       metrics={'sighted_acc': 0.7375, 'blind_acc': 0.4936, 'auc': 0.7732})
        ah = dict(exp_id='AH', run_id='AH', eval_contract='K2-single-seed', split='HallusionBench',
                  metric_name='sighted_acc', n=779, status='completed',
                  metrics={'sighted_acc': 0.7657, 'blind_acc': 0.3838, 'auc': 0.8066})
        lines1, st1 = w._comparable_receipt_summary([dict(result=[base, vanilla, ah])])
        lines2, st2 = w._comparable_receipt_summary([dict(result=[vanilla, ah, base])])
        self.assertEqual(lines1, lines2)
        self.assertEqual(st1, st2)
        self.assertEqual(st1[0]['columns'][0], 'sighted_acc')
        self.assertEqual(st1[0]['explicit_comparisons'], [])

        # Renaming auc -> z_auc keeps primary metric sighted_acc first and never invents an implicit baseline
        renamed = [dict(r, metrics={('z_auc' if k == 'auc' else k): v for k, v in r['metrics'].items()})
                   for r in (base, vanilla, ah)]
        _, st_ren = w._comparable_receipt_summary([dict(result=renamed)])
        self.assertEqual(st_ren[0]['columns'][0], 'sighted_acc')
        self.assertEqual(st_ren[0]['explicit_comparisons'], [])

        # Explicit baseline_exp_id='vanilla' resolves vanilla regardless of row order
        ah_ref = dict(ah, baseline_exp_id='vanilla')
        l_ref1, st_ref1 = w._comparable_receipt_summary([dict(result=[base, vanilla, ah_ref])])
        l_ref2, st_ref2 = w._comparable_receipt_summary([dict(result=[ah_ref, base, vanilla])])
        self.assertEqual(l_ref1, l_ref2)
        self.assertEqual(len(st_ref1[0]['explicit_comparisons']), 1)
        self.assertIn('AH minus vanilla: sighted_acc +0.0282', st_ref1[0]['explicit_comparisons'][0])

        # Incompatible scopes stay separated and noise_band is omitted from prompt evidence
        row = dict(run_id='x', metric_name='quality', split='dev', eval_contract='m', n=150,
                   metrics={'quality': .6, 'cost': 2}, status='completed')
        other_diff_n = dict(row, run_id='y', n=99, baseline_exp_id='x', metrics={'quality': .7, 'cost': 1})
        _, st_incompat = w._comparable_receipt_summary([dict(result=[row, other_diff_n])])
        self.assertEqual(len(st_incompat), 2)
        self.assertEqual(st_incompat[0]['explicit_comparisons'], [])
        self.assertEqual(st_incompat[1]['explicit_comparisons'], [])
        self.assertEqual(w._ev.legacy_row_key(row), w._ev.legacy_row_key(dict(row, n=90)))
        self.assertNotEqual(w._ev.row_key(row), w._ev.row_key(dict(row, n=90)))
        brief = dict(series=[dict(noise_band=0, observation_count=2)])
        self.assertEqual(w._prompt_evidence(brief)['series'], [dict(observation_count=2)])
        self.assertIn('noise_band', brief['series'][0])

    def test_goal_body_change_replaces_inflight_implementation_on_next_dispatch(self):
        self.path.unlink()
        w.atomic('.lemvo-jobs.json', [])
        w.atomic(w.LAST_RESULT, {})
        Path('research-state.yaml').write_text(
            'project:\n  objective: Compare caches\nresearch_plan:\n  stage: exploration\n'
            '  goal_ref: "goal.md#当前目标"\n', encoding='utf8')
        goal = Path('goal.md')
        prefix = '# 已归档\nThe archived task\n# 当前目标\n'
        goal.write_text(prefix + 'Reduce queue latency\n', encoding='utf8')
        Path('kernel.py').write_text('pass\n')
        plan1, _ = self.render()
        self.assertEqual(w.load(self.t / 'work-unit.json')['project_objective'], 'Reduce queue latency')
        w.report(self.t, 'partial', 'Implemented a latency harness', next_kind='implementation',
                 next_objective='Optimize latency in kernel.py', artifacts=['kernel.py'])
        w.settle(self.t, 0)
        self.assertEqual(w.load(w.LAST_RESULT)['next_task_plan_version'], plan1['plan_version'])
        self.t = Path('turns/changed')
        self.t.mkdir()
        new_goal = 'Measure peak memory under fixed throughput'
        goal.write_text(prefix + new_goal + '\n# Deadline\nLater\n', encoding='utf8')
        plan2, prompt = self.render()
        unit = w.load(self.t / 'work-unit.json')
        self.assertNotEqual(plan1['plan_version'], plan2['plan_version'])
        self.assertEqual(unit['project_objective'], new_goal)
        self.assertEqual(w.readonly_task_summary()['project_objective'], new_goal)
        self.assertEqual(unit['objective_source'], 'open-research-handoff')
        self.assertIn(new_goal, prompt)
        self.assertTrue(unit['previously_suggested_next_task']['superseded_by_version'])
        self.assertNotIn('Optimize latency', unit['objective'])

    def test_goal_selection_fallback_and_unclipped_version(self):
        doc = Path('goal.md')
        fields = {'research_plan.goal_ref': 'goal.md', 'project.objective': 'Fallback objective'}
        def version():
            return w._plan_and_guidance_versions(fields, {})['plan_version']

        doc.write_text('# Research objective\nReduce latency', encoding='utf8')
        v1 = version()
        self.assertEqual(w._read_project_goal(fields), 'Reduce latency')
        doc.write_text('# Research objective\nReduce cost', encoding='utf8')
        self.assertNotEqual(version(), v1)
        self.assertEqual(w._read_project_goal(fields), 'Reduce cost')
        doc.write_text('# 第一节\nArchived\n# 当前 目标\nMeasure cost\n# 当前-目标\nActual goal\n', encoding='utf8')
        fields['research_plan.goal_ref'] = 'goal.md#当前-目标'
        self.assertEqual(w._read_project_goal(fields), 'Actual goal')
        for bad in ('missing', '当前_目标', '!!!', ''):
            fields['research_plan.goal_ref'] = 'goal.md#' + bad
            self.assertEqual(w._read_project_goal(fields), 'Fallback objective')
        Path('CHARTER.md').write_text('---\ntitle: metadata\n---\n# Project charter\n<!-- note -->\n目标正文\n',
                                      encoding='utf8')
        self.assertEqual(w._read_project_goal({}), '目标正文')
        bad_ref = {'research_plan.goal_ref': 'CHARTER.md#missing'}
        self.assertEqual(w._read_project_goal(bad_ref), '')
        self.assertNotIn('Project charter', w.next_task(bad_ref, None, {})[0])
        fields.clear()
        fields['project.objective'] = 'A' * 240 + 'X' + 'B' * 200
        v1, compact = version(), w._read_project_goal(fields)
        fields['project.objective'] = fields['project.objective'].replace('X', 'Y')
        self.assertEqual(w._read_project_goal(fields), compact)
        self.assertNotEqual(version(), v1)

    def test_child_inherits_effective_goal_without_rewriting_existing_branches(self):
        parent, child = Path('parent'), Path('child')
        parent.mkdir()
        state = parent / 'research-state.yaml'
        state.write_text('project:\n  objective: fallback\nresearch_plan:\n  goal_ref: "plan.md#目标"\n',
                         encoding='utf8')
        original = state.read_bytes()
        doc = parent / 'plan.md'
        doc.write_text('# 历史\nIgnore this.\n# 目标\nMeasure memory.\n', encoding='utf8')
        w.create_clean_branch_workspace(parent, child)
        doc.write_text('# 目标\nChanged after branch creation.\n', encoding='utf8')
        with self.assertRaises(ValueError):
            w.create_clean_branch_workspace(parent, child)
        self.assertEqual(w.state_fields(child / 'research-state.yaml')['project.objective'], 'Measure memory.')
        self.assertEqual(state.read_bytes(), original)

    def test_guidance_tracks_real_queue_activation_and_frozen_turn(self):
        import contextlib
        import io
        contract = module('runtime-contract')
        os.environ.pop('LEMVO_GUIDANCE_VERSION', None)
        def version(td=None):
            return w._plan_and_guidance_versions({}, {}, td)['guidance_version']

        def enqueue(name):
            Path('instruction.md').write_text('Compare costs', encoding='utf8')
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                contract.enqueue(['instruction.md', 'steer', '--id', name])
            return stream.getvalue().strip()

        msg1 = enqueue('scope-a')
        msg2 = enqueue('scope-b')
        # Legacy/direct callers can supply a snapshot without a populated registry.
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = msg1
        first = version()
        contract.freeze(self.t)
        self.assertEqual(first, version(self.t))
        os.environ['LEMVO_CURRENT_MESSAGE_PATH'] = msg2
        self.assertNotEqual(first, version())
        contract.active_batch()
        active = version(self.t)
        contract.freeze(self.t)
        os.environ.pop('LEMVO_CURRENT_MESSAGE_PATH')
        self.assertEqual(active, version())
        enqueue('scope-c')
        self.assertEqual(active, version())  # Publication alone does not activate.
        contract.active_batch()
        self.assertNotEqual(active, version())
        self.assertEqual(active, version(self.t))  # Recovery keeps the old revision.

    def test_goal_ref_resolution_and_single_task_across_lifecycle_and_recovery(self):
        # 1) Unresolved goal_ref falls back to actual project.objective; resolvable file wins
        sample = {'research_plan.goal_ref': 'plan/goal-1', 'project.objective': 'Current objective'}
        self.assertEqual(w._read_project_goal(sample), 'Current objective')
        Path('plan').mkdir(exist_ok=True)
        Path('plan/goal-1.md').write_text('# Goal 1\nReduce tail latency under fixed accuracy\n', encoding='utf8')
        self.assertEqual(w._read_project_goal(sample), 'Reduce tail latency under fixed accuracy')

        # 2) Receipt turn unifies prompt and work-unit.json objective with zero duplicate harvest/parallel rules
        plan, prompt = self.render()
        unit = w.load(self.t / 'work-unit.json')
        self.assertEqual(unit['objective_source'], 'open-evidence-handoff')
        self.assertIn('比较两种缓存淘汰算法', unit['objective'])
        self.assertEqual(unit['previously_suggested_next_task']['suggestion'], '旧实现建议')
        self.assertEqual(prompt.count('These events are already delivered.'), 1)
        self.assertEqual(prompt.count('PARALLEL DAG HANDOFF RULE'), 1)
        self.assertNotIn('Parallel work:', prompt)
        packet = json.loads(prompt.splitlines()[1])
        self.assertEqual(list(packet.keys())[-1], 'previously_suggested_next_task')

        # 3) Old plan -> new evidence -> user changes objective -> next turn recovery preserves snapshots
        t1 = Path('turns/t_old_plan')
        t1.mkdir(parents=True)
        w.report(t1, 'completed', 'Ruled out label misalignment; prompt reliance remains open.',
                 next_objective='Follow up with paired prompt test', next_kind='research',
                 artifacts=['scripts/eval_cache.py'])
        w.atomic(t1 / 'work-unit.json', {'turn_id': 't_old_plan', 'objective': 'Check label misalignment',
                                         'project_objective': '比较两种缓存淘汰算法', 'current_input_kind': 'runtime'})
        w.atomic(t1 / 'context-plan.json', {'turn_id': 't_old_plan', 'plan_version': plan['plan_version'],
                                            'resolved_objective': 'Check label misalignment'})
        w.settle(t1, 0)
        com1 = w.load(w.COMMITMENT_STATE)
        self.assertEqual(com1['goal'], '比较两种缓存淘汰算法')
        self.assertNotEqual(com1['active_question'], 'Follow up with paired prompt test')
        self.assertEqual(com1['active_question'], 'Check label misalignment')

        # User changes project objective; next open turn sees updated goal and supersedes stale next_task
        Path('research-state.yaml').write_text(
            'project:\n  objective: 降低多核锁竞争延迟\nresearch_plan:\n  stage: exploration\n', encoding='utf8')
        t2 = Path('turns/t_after_goal_change')
        t2.mkdir(parents=True)
        self.path.unlink()
        w.atomic('.lemvo-jobs.json', [])
        w.atomic(w.LAST_RESULT, dict(
            turn_id='t_old_plan', status='completed',
            summary='Ruled out label misalignment; prompt reliance remains open.',
            artifact_refs=['scripts/eval_cache.py'],
            next_task=dict(kind='implementation', objective='旧锁实现步骤'),
            next_task_plan_version=plan['plan_version'],
        ))
        with mock.patch.object(w, '_load_peer_catalog_module', return_value=None), \
             mock.patch.object(w, '_load_insightpro_module', side_effect=AssertionError('unexpected external prefetch')):
            plan2 = w.prepare(t2, 'input', t2 / 'prompt', 'claude')
        u2 = w.load(t2 / 'work-unit.json')
        p2 = w.text(t2 / 'prompt')
        self.assertEqual(u2['project_objective'], '降低多核锁竞争延迟')
        self.assertEqual(u2['objective_source'], 'open-research-handoff')
        self.assertTrue(u2['previously_suggested_next_task'].get('superseded_by_version'))
        self.assertIn('Ruled out label misalignment', p2)

        # Replay/recovery of t1 after goal changed must keep t1's frozen project_objective, not overwrite with today's goal
        t1_replay = Path('turns/t_replay')
        t1_replay.mkdir(parents=True)
        w.atomic(t1_replay / 'work-unit.json', {'turn_id': 't_replay', 'objective': 'Verify cache hit ratio',
                                                'project_objective': '比较两种缓存淘汰算法', 'current_input_kind': 'runtime'})
        w.atomic(t1_replay / 'context-plan.json', {'turn_id': 't_replay', 'resolved_objective': 'Verify cache hit ratio'})
        w.atomic(w.COMMITMENT_STATE, {})
        com_rep = w._update_commitment_state(t1_replay, {'resolved_objective': 'Verify cache hit ratio'},
                                             {'status': 'partial', 'summary': 'Measured cache hit ratio', 'next_task': {'objective': 'Next unrelated step'}},
                                             {}, None)
        self.assertEqual(com_rep['goal'], '比较两种缓存淘汰算法')
        self.assertEqual(com_rep['active_question'], 'Verify cache hit ratio')

    def test_readonly_task_summary_has_no_side_effects_and_skips_retracted_notes(self):
        Path('logs').mkdir(exist_ok=True)
        Path('logs/experiments.jsonl').write_text(json.dumps({
            'exp_id': 'bad_run_99', 'status': 'completed', 'retracted': True, 'metric': 0.99,
        }) + '\n', encoding='utf8')
        w.atomic(w.LAST_RESULT, {
            'turn_id': 't_prev', 'status': 'completed',
            'summary': 'bad_run_99 achieved 0.99 on dev.',
            'artifact_refs': ['scripts/model.py'],
        })
        before = sorted(p.relative_to('.').as_posix() for p in Path('.').rglob('*'))
        ro = w.readonly_task_summary('.', pending_receipts=[self.a])
        after = sorted(p.relative_to('.').as_posix() for p in Path('.').rglob('*'))
        self.assertEqual(before, after)
        self.assertEqual(ro['project_objective'], '比较两种缓存淘汰算法')
        self.assertEqual(ro['running_siblings'], ['B'])
        self.assertEqual(ro['prior_note']['summary'], '')
        self.assertIn('scripts/model.py', ro['prior_note']['code_refs'])

    def test_independent_receipt_preserves_ongoing_code_and_pi_cli_path_stays_single_decision(self):
        # 1) Ongoing implementation without receipts continues unbroken; independent sibling receipt keeps code refs visible
        w.atomic('.lemvo-jobs.json', [])
        self.path.unlink()
        w.atomic(w.LAST_RESULT, {
            'turn_id': 't_code', 'status': 'partial',
            'summary': 'Implemented half of the custom kernel.',
            'artifact_refs': ['src/kernel.py'],
            'next_task': {'kind': 'implementation', 'objective': 'Finish src/kernel.py unit wiring'},
        })
        t_impl = Path('turns/t_impl')
        t_impl.mkdir(parents=True)
        with mock.patch.object(w, '_load_peer_catalog_module', return_value=None), \
             mock.patch.object(w, '_load_insightpro_module', side_effect=AssertionError('unexpected external prefetch')):
            w.prepare(t_impl, 'input', t_impl / 'prompt', 'codex')
        u_impl = w.load(t_impl / 'work-unit.json')
        self.assertEqual(u_impl['objective'], 'Finish src/kernel.py unit wiring')
        self.assertNotIn('previously_suggested_next_task', u_impl)

        # 2) Shell --run-pi-arbiter CLI path: default PI stays off; when explicitly opted in via policy + mock, single decision wins
        Path('logs').mkdir(exist_ok=True)
        Path('logs/experiments.jsonl').write_text('\n'.join([
            json.dumps({'exp_id': 'e1', 'family_id': 'f_st', 'prediction_id': 'p_st', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.5, 'outcome': 'NULL'}),
            json.dumps({'exp_id': 'e2', 'family_id': 'f_st2', 'prediction_id': 'p_st', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.5, 'outcome': 'NULL'}),
            json.dumps({'exp_id': 'e3', 'family_id': 'f_st3', 'prediction_id': 'p_st', 'intervention_tier': 'T2', 'split': 'dev', 'metric_name': 'acc', 'metric': 0.5, 'outcome': 'NULL'}),
        ]) + '\n', encoding='utf8')
        t_pi_def = Path('turns/t_pi_def')
        t_pi_def.mkdir(parents=True)
        rc_def = w.main(['prepare', str(t_pi_def), 'input', str(t_pi_def / 'prompt'), '--engine', 'codex', '--run-pi-arbiter'])
        self.assertEqual(rc_def, 0)
        self.assertFalse(w.load(t_pi_def / 'context-plan.json')['pi_arbiter_invoked'])

        w.atomic('.lemvo-strategy-policy.json', {'pi_arbiter_mode': 'always'})
        t_pi_on = Path('turns/t_pi_on')
        t_pi_on.mkdir(parents=True)
        mock_pi = json.dumps({
            'decision': 'DORMANT_AND_PIVOT',
            'target_prediction_id': 'p_st',
            'dormant_prediction_ids': ['p_st'],
            'preserve_prediction_ids': [],
            'approved_next_action': 'Switch to orthogonal mechanism B on dev.',
            'rationale': 'Repeated nulls on p_st.',
        })
        with mock.patch.dict(os.environ, {'LEMVO_PI_MOCK_VERDICT_JSON': mock_pi, 'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1'}):
            rc_on = w.main(['prepare', str(t_pi_on), 'input', str(t_pi_on / 'prompt'), '--engine', 'codex', '--run-pi-arbiter'])
        self.assertEqual(rc_on, 0)
        plan_on = w.load(t_pi_on / 'context-plan.json')
        unit_on = w.load(t_pi_on / 'work-unit.json')
        self.assertTrue(plan_on['pi_arbiter_invoked'])
        self.assertIn('Switch to orthogonal mechanism B on dev.', unit_on['objective'])
        self.assertNotIn('previously_suggested_next_task', unit_on)
        self.assertFalse(plan_on['research_view']['available'])

if __name__ == '__main__':
    unittest.main()
