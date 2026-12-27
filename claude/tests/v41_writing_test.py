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
