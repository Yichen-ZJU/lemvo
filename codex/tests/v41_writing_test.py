"""Lemvo 4.1. Test real turn handoff and feedback with network and model calls disabled."""
import csv
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v382_continuity_test as runtime

w, pp = runtime.w, runtime.pp
SKILLS = Path(__file__).resolve().parents[1] / 'skills'


class PaperTurns(unittest.TestCase):
    setUp = runtime.Continuity.setUp
    prepare = runtime.Continuity.prepare
    settle = staticmethod(runtime.Continuity.settle)

    def test_explicit_scope_reaches_worker(self):
        cases = [
            ('把实验结果写成论文', 'paper-production'),
            ('Write the manuscript.', 'paper-production'),
            ('帮我重构论文主线', 'paper-story'),
            ('这篇论文怎么讲故事？', 'paper-story'),
            ('写一下引言', 'intro-drafter'),
            ('Polish the abstract', 'paper-writing'),
            ('Review our manuscript', 'pre-submission-reviewer'),
            ('只做投稿前检查，不要改稿', 'pre-submission-reviewer'),
        ]
        runtime.put(w.CONTEXT, dict(engine='claude', kind='experiment', phase='experiment', sid='old'))
        Path('.autoloop-session-id').write_text('old')
        for i, (request, entry) in enumerate(cases):
            td, plan, prompt = self.prepare(i, request)
            task = json.loads((td / 'work-unit.json').read_text(encoding='utf-8'))
            self.assertEqual(task['relevant_skill_paths'], [entry + '/SKILL.md'])
            self.assertIn(request, prompt)
            self.assertEqual(plan['session_action'], 'fresh')
            self.assertIn('PAPER & VENUE PIPELINE | ' + entry, prompt)
            self.assertIn('MEASURED EVIDENCE', prompt)
            for block in ('RESEARCH STRATEGY LEDGER', 'EVIDENCE-TO-DESIGN HANDOFF',
                          'fetch-template --venue', 'venues --domain ml', 'event-wait.py harvest'):
                self.assertNotIn(block, prompt)
            if entry == 'pre-submission-reviewer':
                self.assertIn('Leave files unchanged unless authorized', prompt)

    def test_other_tasks_remain_independent(self):
        for k in ('paper_reading', 'paper-search', 'paper-to-method', 'literature_review',
                  'macro_review', 'discovery', 'experiment'):
            self.assertNotEqual(w._phase_bucket(k), 'writing')
            self.assertNotIn('paper-production/SKILL.md', w.skill_paths(k))
        for req in ('先别写论文，继续做主线对照', 'do not write the paper', 'Run the comparator',
                    '检索论文并设计实验', '继续做论文主线的实验'):
            self.assertIsNone(w._writing_hint(req))
        self.assertEqual(w.skill_paths('paper_narrative'), ['paper-narrative/SKILL.md'])
        self.assertEqual(w.skill_paths('paper_story'), ['paper-story/SKILL.md'])
        self.assertEqual(w.skill_paths('tech-paper-template'), ['tech-paper-template/SKILL.md'])

    def test_managed_writing_preserves_evidence_and_return_to_experiment(self):
        first, _, _ = self.prepare('first')
        self.settle(first, next_task=dict(kind='paper-story', objective='Explain the measured effect.'))
        runtime.write_ledger(runtime.row(role='baseline'), runtime.row('negative', 0.15, outcome='DISCARD'),
                             runtime.row('broken', 0.99, retracted=True))
        with mock.patch.dict('os.environ', {'LEMVO_COLLEAGUE': 'auto'}):
            td, plan, body = self.prepare('story')
        self.assertIn('PAPER & VENUE PIPELINE | paper-story', body)
        self.assertIn('negative', body)
        self.assertIn('RETRACTION SYNC NOTICE', body)
        self.assertIn('broken', body)
        self.assertFalse(plan.get('colleague_packet'))
        self.settle(td, next_task=dict(kind='experiment', objective='Run the agreed replication.'))
        _, _, body = self.prepare('experiment')
        self.assertNotIn('PAPER & VENUE PIPELINE', body)
        self.assertIn('Run the agreed replication.', body)

    def test_claim_specific_review_disposition_survives_settlement(self):
        md = ('| Severity | Finding | Claim | Suggested fix | Bucket |\n'
              '|---|---|---|---|---|\n'
              '| MAJOR | Another workload | local speed | Extra corpus | experiment_gap |\n'
              '| MAJOR | Missing control | fixed budget | Equal memory | experiment_gap |\n'
              '| MAJOR | Unit in baseline | latency | Relabel table | writing_fix |\n')
        Path('review.md').write_text(md, encoding='utf-8')
        self.assertEqual(pp.ingest_review('review.md', save_history=False)['parse_status'], 'parsed')
        self.assertFalse(Path(pp.REVIEW_HISTORY).exists())
        report = pp.ingest_review('review.md')
        self.assertEqual(len(report['routed']['experiment_gap']), 2)
        self.assertEqual(len(report['routed']['writing_fix']), 1)
        td, _, prompt = self.prepare('respond', 'Revise the paper')
        self.assertIn('fixed budget', prompt)
        self.assertIn('Equal memory', prompt)
        by_claim = {r['claim']: r['fingerprint'] for r in pp.review_queue()}
        self.settle(td, review_responses=[
            dict(fingerprint=by_claim['local speed'], disposition='declined',
                 note='The additional workload cannot distinguish the cache explanation.'),
            dict(fingerprint=by_claim['fixed budget'], disposition='planned', note='Match memory.'),
            dict(fingerprint=by_claim['latency'], disposition='addressed', note='Table 2 units fixed.'),
        ])
        pending, = pp.review_queue()
        self.assertEqual(pending['claim'], 'fixed budget')
        self.assertEqual(pending['response_state'], 'responded')
        history = pp._history(Path(pp.REVIEW_HISTORY))
        self.assertEqual(len(history['resolved_critiques']), 2)
        self.assertFalse(any(r.get('observation_key') for r in history['resolved_critiques']))
        _, _, followup = self.prepare('revision', 'Write the manuscript')
        self.assertNotIn('Another workload', followup)
        self.assertIn('review_index', followup)

    def test_unstructured_feedback_is_not_silent_clearance(self):
        Path('prose.md').write_text('## 主要问题\n摘要里的比较没控制时间预算。', encoding='utf-8')
        response = pp.ingest_review('prose.md')
        self.assertEqual(response['parse_status'], 'needs_interpretation')
        self.assertIsNone(response['no_new_actionable_critiques'])
        self.assertFalse(Path(pp.REVIEW_HISTORY).exists())
        runtime.put('verified.json', {'critiques': []})
        self.assertEqual(pp.ingest_review('verified.json')['parse_status'], 'explicitly_empty')

    def test_story_requests_and_revision_use_existing_dispatch(self):
        cases = [
            ('纯推理这篇现在怎么讲故事好？我想先聊聊论文的价值。', 'paper-story'),
            ('投稿前准备再过一遍主线。沿用现有材料。', 'paper-story'),
            ('证据没有变化。\n请重选主线。', 'paper-story'),
            ('Use paper-narrative to rethink the central argument.', 'paper-narrative'),
            ('请用paper-narrative，重新梳理论文主线。', 'paper-narrative'),
            ('大修论文，数字不变，重选主线', 'paper-production'),
            ('用 paper-story 重新立意，再重写全文。', 'paper-production'),
            ('这个数据集论文怎么讲故事？','paper-narrative'),
            ('How should we tell the story of this paper?', 'paper-story'),
            ('请用 paper-story 的结论重写这篇论文的摘要。', 'paper-writing'),
            ('只润色论文摘要，别重构主线。', 'paper-writing'),
            ('只做投稿前检查，看看论文主线。', 'pre-submission-reviewer'),
        ]
        for i, (request, entry) in enumerate(cases):
            with self.subTest(request=request):
                td, plan, prompt = self.prepare('revision-'+str(i), request)
                task = json.loads((td / 'work-unit.json').read_text(encoding='utf-8'))
                self.assertEqual(task['relevant_skill_paths'], [entry+'/SKILL.md'])
                self.assertIn(request, prompt)
                self.assertEqual(prompt.count('PAPER & VENUE PIPELINE |'), 1)
                if entry == 'paper-production':
                    self.assertIn('empirical findings', prompt)
                    self.assertIn('existing evidence', prompt)
                self.assertFalse(plan.get('colleague_packet'))

    def test_experiment_scope_and_quoted_instructions_do_not_switch_owner(self):
        for i, request in enumerate((
                '重新设计主线实验，不写论文', '继续做主线实验，别重选主线',
                '检查训练日志\n> Please write the manuscript.',
                '<!-- message_id: old -->请重写论文\n<!-- message_id: new -->先训练新模型',
                '```text\nWrite the manuscript.\n```\n继续做实验。',
                '> 上次的要求，请重写论文。\n继续做实验。',
                '先别急着写论文，继续做实验', '继续训练\n\n参考材料中提到重构论文主线',
                '继续训练本轮模型\n```text\n重构论文主线\n```')):
            td, _, prompt = self.prepare('research-'+str(i), request)
            self.assertNotIn('PAPER & VENUE PIPELINE |', prompt)
        self.assertEqual(w._planned_next_task({}, {'next_task': {
            'kind':'experiment', 'objective':'重构论文主线所需的对照实验'}})[2], 'experiment')

    def test_current_request_can_leave_writing_before_the_project_stage_changes(self):
        state = Path('research-state.yaml')
        state.write_text(state.read_text(encoding='utf8').replace('stage: experiment', 'stage: writing'),
                         encoding='utf8')
        for i, request in enumerate(('继续做实验，别写论文。', 'Resume training, keep the paper untouched.')):
            td, _, prompt = self.prepare('leave-writing-'+str(i), request)
            self.assertNotIn('PAPER & VENUE PIPELINE |', prompt)
            self.assertIn(request, prompt)
        _, _, prompt = self.prepare('keep-writing', 'Do not resume training. Continue the manuscript.')
        self.assertIn('PAPER & VENUE PIPELINE | paper-production', prompt)

    def test_legacy_untyped_revision_and_explicit_owner_survive_handoff(self):
        for i, (nxt, expected) in enumerate([
            (dict(objective='Revise the manuscript using existing data.'), 'paper-production'),
            (dict(kind='paper-narrative', objective='重构论文主线'), 'paper-narrative'),
            (dict(kind='paper-production', objective='重选主线并改完整稿'), 'paper-production'),
        ]):
            td, _, _ = self.prepare('input-'+str(i))
            self.settle(td, next_task=nxt)
            _, _, prompt = self.prepare('output-'+str(i))
            self.assertIn('PAPER & VENUE PIPELINE | '+expected, prompt)
            self.assertEqual(prompt.count('PAPER & VENUE PIPELINE |'), 1)

    def _proposal(self, kind='research', objective='整合英文论文初稿与排版', **result):
        Path('TASK.md').write_text('Develop a new online decision method.', encoding='utf8')
        td, _, _ = self.prepare('research')
        self.settle(td, contribution_update={'desired_types':['empirical_finding']},
                    next_task=dict(kind=kind, objective=objective), **result)
        self.dispatch = True
        return w._lc.load_sibling(w.__file__, 'research-colleague.py', w._MOD_CACHE)

    @staticmethod
    def _rediscover():
        return {'advice': json.dumps(dict(
            action='REASSIGN_ACTION', deliverable_kind='discovery',
            next_action='Revisit what signal can change the online decision.',
            rationale='The tested mechanism did not distinguish the alternatives.',
            expected_deliverable='A new mechanism with a discriminating prediction.'))}

    def test_supervisor_reopens_draft_from_facts_and_assets_once(self):
        Path('.autoloop-session-id').write_text('original')
        runtime.write_ledger(runtime.row('reference_rule', role='baseline'),
                             runtime.row('tested_rule', 0.48, outcome='DISCARD'))
        asset = 'logs/score_pairs.json'
        runtime.put(asset, {'reference_rule': 0.60, 'tested_rule': 0.48})
        peer = self._proposal(objective='整合英文论文初稿与排版 OLD_DRAFT_PLAN',
                              summary='OLD_SUMMARY_ADVOCACY', artifact_refs=[asset])
        ledger = Path('logs/experiments.jsonl').read_bytes()
        with mock.patch.object(peer, 'invoke', return_value=self._rediscover()) as ask:
            for attempt in ('crash', 'retry'):
                td, plan, prompt = self.prepare(attempt)
                self.assertEqual(ask.call_count, 1)
                self.assertTrue(plan['explicit_discovery'])
                self.assertEqual(plan['lens_mode'], 'discovery')
                self.assertEqual(plan['session_action'], 'fresh')
                task = json.loads((td/'work-unit.json').read_text(encoding='utf8'))
                self.assertEqual(task['kind'], 'discovery')
                self.assertIn(asset, task['discovery_assets'])
                for fact in ('new online decision method', 'LENS DISCOVERY', 'tested_rule', asset):
                    self.assertIn(fact, prompt)
                for old in ('OLD_SUMMARY_ADVOCACY', 'OLD_DRAFT_PLAN', 'PAPER & VENUE PIPELINE',
                            'ACTIVE VERIFIED BLUEPRINT HANDOFF', 'previously_suggested_next_task'):
                    self.assertNotIn(old, prompt)
                if attempt == 'crash':
                    self.settle(td, rc=1)
            Path('.autoloop-session-id').write_text('independent')
            self.settle(td, summary='Selected a candidate based on the residual signal.',
                        next_task=dict(kind='experiment', objective='Test the residual policy.'))
            _, after, prompt = self.prepare('next')
            self.assertFalse(after['explicit_discovery'])
            self.assertIn('Test the residual policy.', prompt)
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(Path('logs/experiments.jsonl').read_bytes(), ledger)
        self.assertEqual(json.loads(Path(asset).read_text())['tested_rule'], 0.48)

    def test_user_supersedes_pending_supervisor_discovery(self):
        peer = self._proposal()
        with mock.patch.object(peer, 'invoke', return_value=self._rediscover()) as ask:
            td, plan, _ = self.prepare('interrupted')
            self.assertTrue(plan['explicit_discovery'])
            self.settle(td, rc=1)
            instruction = 'Replicate the reference on the reserved split first.'
            _, plan, prompt = self.prepare('user-first', instruction)
            self.assertFalse(plan['explicit_discovery'])
            self.assertIn(instruction, prompt)
            self.assertNotIn('LENS DISCOVERY', prompt)
            self.assertEqual(ask.call_count, 1)

    def test_continue_research_leaves_plan_and_engineering_window_alone(self):
        peer = self._proposal('research', 'Compare the two alternatives again.')
        state = w.load(w.COMMITMENT_STATE)
        state['project_progress'] = dict(work_since_target=5, ancillary_turns=5)
        runtime.put(w.COMMITMENT_STATE, state)
        reply = dict(action='CONTINUE_ENGINEERING', next_action='SHOULD_NOT_ASSIGN', next_check_after_turns=8)
        with mock.patch.object(peer,'invoke',return_value={'advice':json.dumps(reply)}) as ask:
            td, plan, prompt = self.prepare('keep')
            self.assertIn('CONTINUE_ENGINEERING', ask.call_args[1]['system'])
            self.assertEqual(plan['supervisor_action'], 'CONTINUE_ENGINEERING')
            self.assertNotIn('SHOULD_NOT_ASSIGN', prompt)
            self.assertNotIn('ASSIGNED NEXT ACTION', prompt)
            self.assertFalse(w.load(w.COMMITMENT_STATE).get('active_directive'))
            self.assertFalse(w.load(w.COMMITMENT_STATE).get('engineering_continuation_until_sci_turns'))
            self.assertFalse((w.load(w.ACTIVE_BLUEPRINT, {}) or {}).get('supervisor_decision_id'))

    def test_project_evidence_review_can_reopen_without_a_paper_proposal(self):
        peer = self._proposal('research', 'Compare the two alternatives again.')
        state = w.load(w.COMMITMENT_STATE)
        state['project_progress'] = dict(work_since_target=5, ancillary_turns=5)
        runtime.put(w.COMMITMENT_STATE, state)
        with mock.patch.object(peer, 'invoke', return_value=self._rediscover()) as ask:
            _, plan, prompt = self.prepare('project-review')
            self.assertEqual(ask.call_count, 1)
            packet = ask.call_args[0][0]
            self.assertIn('project_evidence_review', packet['triggers'])
            self.assertNotIn('proposed_transition', packet)
            self.assertTrue(plan['explicit_discovery'])
            self.assertEqual(plan['lens_mode'], 'discovery')
            self.assertIn('LENS DISCOVERY', prompt)

    def test_self_proposed_draft_reviews_contribution_despite_unchanged_results(self):
        peer = self._proposal()
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='research', draft_basis='Need more evidence.',
                     next_action='Implement the alternative policy.',
                     expected_deliverable='matched comparison', rationale='The mechanism remains untested.')
        with mock.patch.object(peer, 'invoke', return_value={'advice':json.dumps(reply)}) as ask:
            td, plan, prompt = self.prepare('decision')
            self.assertEqual(ask.call_count, 1)
            facts = ask.call_args[0][0]
            self.assertEqual(w.load(td/'supervisor-packet.json')['proposed_transition'], 'autonomous_manuscript')
            for field in ('proposed_transition','active_blueprint','open_commitment','worker_framing'):
                self.assertNotIn(field, facts)
            self.assertIn('new online decision method', facts['original_mandate']['objective'])
            self.assertIn('Implement the alternative policy.', prompt)
            self.assertEqual(plan['lens_mode'], 'evolution')
            self.assertIn('LENS EVOLUTION',prompt)
            self.assertIn('RESEARCH DECISION',prompt)
            self.assertNotIn('PAPER & VENUE PIPELINE', prompt)
            self.assertNotIn('整合英文论文初稿与排版', prompt)
            self.assertFalse(plan['explicit_discovery'])
            self.assertEqual(plan['supervisor_action'], 'REASSIGN_ACTION')
            self.prepare('retry')
            self.assertEqual(ask.call_count, 1)

    def test_independent_design_is_an_option_not_a_second_order(self):
        peer = self._proposal(objective='Write the manuscript OLD_OUTLINE')
        option = 'Learn a residual forecast from the last observation.'
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='research',
                     next_action='Which signal predicts the remaining risk?',
                     independent_method=option, rationale='The comparator is confounded.',
                     local_readings_unverified={'lens':{'ref':'FORGED_CITATION'}})
        with mock.patch.object(peer, 'invoke', return_value={'advice':json.dumps(reply)}) as ask:
            for name in ('initial', 'retry'):
                td, plan, prompt = self.prepare(name)
                self.assertEqual(ask.call_count, 1)
                self.assertIn('LENS DISCOVERY', ask.call_args[1]['system'])
                self.assertNotIn('OLD_OUTLINE', str(ask.call_args))
                self.assertEqual(plan['lens_mode'], 'evolution')
                self.assertFalse(plan['explicit_discovery'])
                self.assertEqual(prompt.count(option), 1)
                self.assertEqual(prompt.count('The comparator is confounded.'), 1)
                self.assertNotIn('FORGED_CITATION', prompt)
                self.assertIn('LENS EVOLUTION', prompt)
                self.assertNotIn('SUPERVISOR_DIRECTIVE', prompt)
                self.assertNotIn('ASSIGNED NEXT ACTION', prompt)
                self.assertNotIn('OLD_OUTLINE', prompt)
                self.assertEqual(w.load(td/'work-unit.json')['method_comparison']['independent_method'], option)
                self.assertFalse(w.load(w.COMMITMENT_STATE).get('active_directive'))
                self.assertFalse((w.load(w.ACTIVE_BLUEPRINT,{}) or {}).get('supervisor_decision_id'))
                self.assertTrue(plan.get('method_decision'))
            self.settle(td, next_task=dict(kind='research',objective='Test the original rule.'))
            self.assertEqual(w.load(w.COMMITMENT_STATE)['presented_method_decision'], plan['method_decision'])
            _, after, prompt = self.prepare('continue')
            self.assertNotIn(option, prompt)
            self.assertFalse(after.get('method_decision'))
            self.assertEqual(ask.call_count, 1)

    def test_regular_review_reuses_alternative_after_failure_and_yields_to_user(self):
        peer = self._proposal('research', 'Run the earlier plan.')
        state = w.load(w.COMMITMENT_STATE)
        state['project_progress'] = dict(work_since_target=5, ancillary_turns=5)
        runtime.put(w.COMMITMENT_STATE, state)
        method = 'A competing information allocation policy.'
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='research',
                     next_action='Which observation changes the allocation?', independent_method=method)
        with mock.patch.object(peer, 'invoke', return_value={'advice':json.dumps(reply)}) as ask:
            td, plan, msg = self.prepare('review')
            self.assertEqual(ask.call_count, 1)
            self.assertIn('project_evidence_review', ask.call_args[0][0]['triggers'])
            self.assertNotIn('active_blueprint', ask.call_args[0][0])
            self.assertIn(method, msg)
            self.settle(td, rc=1)
            _, retry, msg = self.prepare('retry')
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(plan['method_decision'], retry['method_decision'])
            self.assertEqual(msg.count(method), 1)
            _, fixed, msg = self.prepare('priority', 'Replicate the reference on the reserved split first.')
            self.assertNotIn(method, msg)
            self.assertFalse(fixed.get('method_decision'))
            self.assertEqual(ask.call_count, 1)

    def test_supported_autonomous_draft_returns_to_writing(self):
        peer = self._proposal('paper-production', 'Write the manuscript')
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='paper-production',
                     draft_basis='Paired test isolates the learned rule.',
                     next_action='Write up the supported policy.', expected_deliverable='Manuscript')
        with mock.patch.object(peer, 'invoke', return_value={'advice':json.dumps(reply)}) as ask:
            td, plan, prompt = self.prepare('decision')
            self.assertEqual(ask.call_count, 1)
            self.assertIn('PAPER & VENUE PIPELINE | paper-production', prompt)
            self.assertIn(reply['draft_basis'], prompt)
            self.assertEqual(json.loads(w.ACTIVE_BLUEPRINT.read_text())['derived_kind'], 'paper-production')

    def test_no_automatic_drafting_on_timeout_and_user_writing_still_works(self):
        peer = self._proposal('paper-production', 'Write the manuscript')
        with mock.patch.object(peer, 'invoke', return_value=None) as ask:
            for name in ('timeout','retry'):
                td, plan, prompt = self.prepare(name)
                self.assertIn('Defer full drafting', prompt)
                self.assertNotIn('PAPER & VENUE PIPELINE', prompt)
            _, _, prompt = self.prepare('author', 'Write the manuscript')
            self.assertIn('PAPER & VENUE PIPELINE | paper-production', prompt)
            self.assertEqual(ask.call_count, 1)

    def test_unsubstantiated_draft_cannot_become_a_writing_assignment(self):
        peer = self._proposal()
        reply = dict(action='REASSIGN_ACTION', deliverable_kind='paper-production',
                     next_action='Write the manuscript.', draft_basis=None)
        with mock.patch.object(peer, 'invoke', return_value={'advice':json.dumps(reply)}) as ask:
            _, _, prompt = self.prepare('decision')
            self.assertEqual(ask.call_count, 1)
            self.assertIn('Defer full drafting', prompt)
            self.assertNotIn('PAPER & VENUE PIPELINE', prompt)
            self.assertFalse(w.ACTIVE_BLUEPRINT.exists())

    def test_experiments_and_paper_reading_are_not_draft_proposals(self):
        for kind, obj in [('experiment','Run ablation then write the paper'),
                          ('research','Do not write the manuscript'), ('research','Prepare paper search'),
                          ('research','先别写论文，先测公平对照'), ('paper-story','Review the evidence'),
                          ('discovery','Read about how to draft a paper')]:
            self.assertFalse(w._manuscript_proposal(kind, obj, 'previous-work-result.next_task'))

    def test_case_index_and_cli_are_local(self):
        path = SKILLS / 'paper-story'
        with (path / 'references/method-cases.tsv').open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
        self.assertEqual(len(rows), 56)
        self.assertEqual(len({r['会议题名'] for r in rows}), 56)
        self.assertTrue(all(r['所读 PDF'].startswith('https://') and r['可问的问题（提炼）'] for r in rows))
        import runpy
        with mock.patch.object(sys, 'argv', ['find_cases.py', '--venue', 'CVPR', '--oral', '缓存', '--details']), \
                mock.patch.object(sys, 'stdout', new_callable=io.StringIO) as out:
            runpy.run_path(str(path / 'scripts/find_cases.py'), run_name='__main__')
        self.assertIn('SeaCache', out.getvalue())
        self.assertIn('SenCache', out.getvalue())
        self.assertIn('图 1 所在 PDF 页', out.getvalue())


if __name__ == '__main__':
    unittest.main()
