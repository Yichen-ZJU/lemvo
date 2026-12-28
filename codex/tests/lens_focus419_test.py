"""Local scientific questions drive the same reading index on both sides."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock


TEMPLATES = Path(__file__).resolve().parents[1]/'skills/research-orchestrator/templates'
lens = runpy.run_path(str(TEMPLATES/'lemvo-lens.py'))
peers = runpy.run_path(str(TEMPLATES/'lemvo-peers.py'))


class FocusTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        lit = self.root/'literature'
        lit.mkdir()
        self.survey = lit/'survey.json'
        papers = [
            dict(paper_id='2402.00011', title='Battery cooling',
                 abstract='Temperature regulation in battery packs uses liquid cooling.'),
            dict(paper_id='2402.00012', title='Delayed arrivals',
                 abstract='Reservoir sampling stores replacement records for delayed arrivals. '
                          'Reservoir sampling exceeds 75.2%, 79.3%, and 92.1% on delayed arrivals.')]
        self.survey.write_text(json.dumps(dict(schema='lemvo-survey-v1', papers=papers,
                                               queries=['battery cooling'], focus=[])), encoding='utf8')

    def test_anchor_and_local_support(self):
        q = lens['question_focus']('Why delayed arrivals?', 'temperature regulation battery cooling',
                                   'replacement records', root=self.root)
        self.assertEqual(q, 'delayed arrivals replacement records')
        self.assertEqual(lens['question_focus']('nebulae', 'battery cooling', root=self.root), 'nebulae')
        self.assertFalse(lens['question_focus']('还有什么风险？', 'run_delay_v3 logs/battery.jsonl',
                                                root=self.root))

    def test_mixed_language_and_reader_request(self):
        with mock.patch('socket.socket.connect', side_effect=AssertionError('local only')):
            q = lens['question_focus']('采样的时序会改变结果吗？',
                                       'run_id=42, logs/replacement.json, Claude Code',
                                       '延迟到达 delayed reservoir sampling', root=self.root)
            self.assertEqual(q, 'delayed reservoir sampling')
            self.assertEqual(lens['question_focus']('Delayed arrivals', root=self.root), 'delayed arrivals')
            before = self.survey.read_bytes()
            note = peers['comparison_passage'](self.root, q, [], '')
            self.assertIn('replacement records', note['survey_abstract'])
            self.assertNotIn('75.2%', note['survey_abstract'])
            self.assertEqual(self.survey.read_bytes(), before)

    def test_partial_titles_do_not_outrank_a_supported_comparison(self):
        titles = [{'title': 'Sampling in a different domain'}]
        q = 'reservoir sampling'
        self.assertEqual(lens['_select']([], titles, q, 1)[1], titles)
        self.assertFalse(lens['_select']([], titles, 'nebulae', 1)[1])
        self.assertTrue(lens['_select']([], titles, q, 1, require_match=False)[1])
        self.assertTrue(lens['_select']([], [{'title':'Method InVEST'}], 'InVEST', 1)[1])
        titles.append({'title':'A different sampler', 'abstract':'Reservoir sampling deals with delays.'})
        self.assertEqual(lens['_select']([], titles, q, 1)[1][0]['title'], titles[-1]['title'])

    def test_local_measurement_bridge_requires_a_matching_paper(self):
        doc = self.survey.parent/'2402.00012-read.md'
        q = '\u4e0b\u4e00\u6b65\u5462'
        def focus(axis):
            return lens['question_focus'](q, root=self.root, measurements=[axis])
        with mock.patch('socket.socket.connect', side_effect=AssertionError('local only')):
            self.assertEqual(focus('trial42_avg_retention_rate'), '')
            doc.write_text('<!-- paper_id=2402.00012 source=alphaxiv-full-md total_chars=170 -->\n'
                           '[Section: Method]\nDelayed arrivals change retention under reservoir sampling.')
            self.assertFalse(focus('trial42_thermodynamics'))
            anchored = focus('trial42_avg_retention_rate')
            self.assertIn('retention', anchored)
            self.assertIn('arrivals', anchored)
            self.assertNotIn('trial42', anchored)
            self.assertNotIn('battery', anchored)
            self.assertEqual(lens['question_focus']('laser', root=self.root,
                                                    measurements=['retention']), 'laser')


if __name__ == '__main__':
    unittest.main()
