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

    def test_case_index_and_cli_are_local(self):
        path = SKILLS / 'paper-story'
        with (path / 'references/method-cases.tsv').open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
        self.assertEqual(len(rows), 56)
        self.assertEqual(len({r['会议题名'] for r in rows}), 56)
        self.assertTrue(all(r['所读 PDF'].startswith('https://') and r['可问的问题（提炼）'] for r in rows))
        import runpy
        with mock.patch.object(sys, 'argv', ['find_cases.py', '--venue', 'CVPR', '--oral', '缓存']), \
                mock.patch.object(sys, 'stdout', new_callable=io.StringIO) as out:
            runpy.run_path(str(path / 'scripts/find_cases.py'), run_name='__main__')
        self.assertIn('SeaCache', out.getvalue())
        self.assertIn('SenCache', out.getvalue())


if __name__ == '__main__':
    unittest.main()
