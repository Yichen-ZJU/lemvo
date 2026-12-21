"""Offline regressions for Lens passage selection and reading scope."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'skills/research-orchestrator/templates/paper-search.py'
spec = importlib.util.spec_from_file_location('passage_reader', str(SOURCE if SOURCE.exists() else HERE / SOURCE.name))
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)


class PassageTest(unittest.TestCase):
    def setUp(self):
        offline = mock.patch.object(ps, '_http_get', side_effect=AssertionError('unexpected HTTP'))
        offline.start()
        self.addCleanup(offline.stop)

    def read(self, text, query, title=''):
        paper = dict(paper_id='2411.12345v2', title=title)
        with mock.patch.object(ps, '_fetch_full', return_value=(text, 'alphaxiv-full-md', [])) as fetch:
            result = ps.collect_passages([paper], query, 1)[0]
        fetch.assert_called_once_with(paper['paper_id'])
        return result

    def test_skip_bibliography_but_resume_at_appendix(self):
        sentence = 'We compare background-only images with unmodified images [2].'
        for refs, appendix in [('## 7. References', '### Appendix A'),
                               ('**Bibliography**', 'Appendix B: Controls'),
                               ('VII. Works Cited', 'VIII. Supplementary Material'),
                               ('参考文献', '附录 A')]:
            text = '%s\n[1] A. Author. Background bias.\n%s\n%s' % (refs, appendix, sentence)
            record = self.read(text, 'background bias')
            self.assertEqual(record['passage'], sentence)
            self.assertEqual(record['section'], appendix.lstrip('# '))
            self.assertEqual(record['passage_start'], text.index(sentence))
            self.assertNotIn('Author', record['excerpt'])
            self.assertIn(sentence, record['excerpt'])
            self.assertGreater(record['passage_score'], 0)

    def test_titles_authors_and_bibliographies_are_not_body_hits(self):
        title = 'Detecting Background Bias in Photographs'
        for text in ('# ' + title + '\nAuthors: Alice Li and Bob Jones.\n## 2 Results\nWe ran two trials.',
                     title + ' Alice Li and Bob Jones, Dept. of Biology.',
                     '## References\n### Journal articles\nBackground Bias [1].',
                     '[7] J. Smith. Background bias. In CVPR, 2018. [8] Doe. Bias estimates.',
                     '## Method\n[12] Liu. Background bias. Nature, 2021.',
                     '## Background Bias\nThe training set contains ten images.'):
            record = self.read(text, 'background bias', title)
            self.assertEqual(record['kind'], 'full text, no passage match', text)
            self.assertEqual((record['excerpt'], record['passage'], record['section']), ('', '', ''))
            self.assertEqual((record['passage_score'], record['passage_start']), (0, -1))
        self.assertFalse(self.read('# A title\nAlice Li, Bob Gray\n## 1 Results\nWe ran two trials.', 'Alice')['passage'])
        sentence = title + ' requires foreground controls.'
        self.assertEqual(self.read(sentence, 'bias', title)['passage'], sentence)

    def test_query_uses_whole_words_including_short_acronyms(self):
        distractor = 'Training fairly large models requires early stopping.'
        self.assertFalse(self.read(distractor, 'in AI RL')['passage'])
        sentence = 'AI agents use RL to adjust masking strategies for biases.'
        record = self.read(distractor + ' ' + sentence, 'AI RL')
        self.assertEqual(record['passage'], sentence)
        self.assertEqual(record['section'], 'Preamble')
        self.assertEqual(ps.passage_overlap(sentence, ps.passage_terms('bias masks strategy')),
                         {'bias', 'mask', 'strategy'})
        self.assertIn('café', ps.passage_terms('Café'))
        self.assertEqual(self.read('## 结果\n我们先去掉标签。实验比较了背景噪声的影响。', '背景噪声')['passage'],
                         '实验比较了背景噪声的影响。')

    def test_plain_sections_and_later_mentions_of_abstract(self):
        sentence = 'We estimate background bias with independent controls.'
        text = '3 Methodology\r\nWe fixed the inputs.\r\n3.1 Results\r\n' + sentence + ' See Abstract. More details follow.'
        record = self.read(text, 'background bias')
        self.assertEqual(record['section'], '3.1 Results')
        self.assertEqual(record['passage'], sentence)
        self.assertEqual(record['passage_start'], text.index(sentence))
        self.assertEqual(self.read(sentence + ' See Abstract.', 'bias')['passage'], sentence)

    def test_inline_front_matter_and_legacy_flattened_notes(self):
        sentence = 'Overlapping calls and background noise mask birdsong [3, 4].'
        text = ('[Section: Preamble] Birdsong Analysis A. Author a@example.org Abstract—We compare recordings.'
                ' --- [Section: 4 Results] ' + sentence +
                ' --- [Section: References] [1] J. Jones. Birdsong background noise. 2021.')
        record = ps.select_passage(text, 'birdsong background noise', 'Birdsong Analysis')
        self.assertEqual(record['passage'], sentence)
        self.assertEqual(record['section'], '4 Results')
        self.assertEqual(record['passage_start'], text.index(sentence))

    def test_repeated_citations_and_titles_do_not_outrank_detail(self):
        title = 'A study of background bias in images'
        sentence = 'We measure bias by varying the background and fixing the object.'
        text = ('Earlier studies [1] [2] [3] estimated background bias in images. '
                'Our study of background bias in images is new. ' + sentence)
        record = self.read(text, 'background bias', title)
        self.assertEqual(record['passage'], sentence)
        self.assertIn('Earlier studies', record['excerpt'])

    def test_long_windows_retain_the_match_and_its_offset(self):
        long = 'We repeated ' + 'a series of trials ' * 150 + 'to measure background noise.'
        row = self.read(long + ' Other measurements followed.', 'background')
        self.assertIn('background noise.', row['passage'])
        self.assertNotIn('Other measurements', row['passage'])
        self.assertLessEqual(len(row['passage']), 235)
        self.assertLessEqual(len(row['excerpt']), 2500)
        self.assertIn(row['passage'], row['excerpt'])
        self.assertTrue(long.startswith(row['passage'], row['passage_start']))
        better = 'We measured background noise directly.'
        self.assertEqual(self.read(long + ' ' + better, 'background')['passage'], better)

    def test_unavailable_paper_has_no_passage(self):
        with mock.patch.object(ps, '_fetch_full', side_effect=OSError('offline')):
            row = ps.collect_passages([dict(paper_id='2411.12345')], 'target', 1)[0]
        self.assertEqual(row['kind'], 'unavailable')
        self.assertEqual((row['passage'], row['section'], row['passage_score']), ('', '', 0))


class ReadingScopeTest(unittest.TestCase):
    def test_focus_growth_priority_relevance_and_explicit_limit(self):
        papers = [dict(paper_id='2411.%05dv1' % i, title='Paper %d' % i) for i in range(20)]
        ids = [row['paper_id'] for row in papers]
        papers[19]['title'] = 'RL with paired controls'
        papers[15]['abstract'] = 'Paired controls improve stability.'
        focus = ids[2:14]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'survey.json'
            path.write_text(json.dumps(dict(schema='lemvo-survey-v1', focus=focus, papers=papers)), encoding='utf8')
            def choose(**kwargs):
                rows = ps.survey_selection(path, query='RL controls', **kwargs)
                return [r['paper_id'] for r in rows]
            self.assertEqual(choose(), focus)
            self.assertEqual(choose(read=5), focus)
            self.assertEqual(choose(read=14), focus + [ids[19], ids[15]])
            self.assertEqual(set(choose(read=20)), set(ids))
            self.assertEqual(choose(limit=1, read=20), [ids[19]])
            self.assertEqual(choose(limit=2), [ids[19], ids[15]])
            with self.assertRaises(ValueError):
                choose(read=21)


if __name__ == '__main__':
    unittest.main()
