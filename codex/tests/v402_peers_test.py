"""Offline checks for query ranking, survey provenance and standalone Peers."""
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


TEMPLATES = Path(__file__).resolve().parents[1] / 'skills' / 'research-orchestrator' / 'templates'
spec = importlib.util.spec_from_file_location('peers402', str(TEMPLATES / 'peer-catalog.py'))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

Q = 'birdsong background bias'
SOURCE = 'Birdsong embeddings for bioacoustic classification'
SURVEY = [SOURCE, 'Recognition of unseen species', 'Cross domain deepfake detection']


class PeersTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        manifest = {'presets': [dict(venue='ICML', year=2026, filename='papers.json.gz')]}
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
        offline = mock.patch('socket.socket.connect', side_effect=AssertionError('unexpected network'))
        offline.start()
        self.addCleanup(offline.stop)
        self.rows = [
            dict(id='a', title='Background synthesis for satellite images'),
            dict(id='b', title='Bioacoustic geolocation from species sounds'),
            dict(id='c', title='Deepfake detection across domains'),
            dict(id='d', title='Image segmentation', keywords=['birdsong', 'background bias']),
            dict(id='e', title='Training robust models', area='computer_vision'),
        ]

    def search(self, q=Q, **options):
        with gzip.open(str(self.root / 'papers.json.gz'), 'wt', encoding='utf8') as out:
            json.dump(self.rows, out)
        return pc.search_peers(q, catalog_dir=self.root, **options)

    def test_standalone_distinguishes_partial_and_metadata_from_title_coverage(self):
        self.rows.append(dict(id='f', title='Background bias in birdsong recordings'))
        result = self.search()
        self.assertEqual([(h['id'], h['match_kind']) for h in result['hits']], [
            ('f', 'query_title'), ('a', 'query_partial'), ('d', 'query_metadata')])
        self.assertEqual(result['hits'][1]['matched_terms'], ['background'])
        self.assertEqual(result['hits'][2]['matched_terms'], sorted(Q.split()))
        self.assertTrue(all(h['verified_direct'] is False for h in result['hits']))
        text = pc._format_human('search', result)
        self.assertIn('Partial title match', text)
        self.assertIn('Metadata lead', text)
        self.assertIn('do not establish a direct competitor', text)

    def test_analogy_preserves_actual_source_per_term_without_claiming_a_direct_peer(self):
        result = self.search(context_titles=SURVEY, limit=2)
        lead, partial = result['hits']
        self.assertEqual((lead['id'], lead['match_kind']), ('b', 'analogy'))
        self.assertEqual(lead['source_title'], SOURCE)
        self.assertEqual(lead['matched_terms'], ['bioacoustic'])
        self.assertEqual(lead['source_matches'], {SOURCE: ['bioacoustic'], SURVEY[1]: ['species']})
        self.assertEqual(partial['match_kind'], 'query_partial')
        self.assertFalse(any(h['verified_direct'] for h in result['hits']))
        self.assertIn(SOURCE, pc._format_human('search', result))

    def test_query_scores_and_order_are_independent_of_survey(self):
        self.rows.extend([
            dict(id='f', title='Background bias in birdsong recordings'),
            dict(id='g', title='Inductive bias in deepfake detection'),
        ])
        original = self.search()['hits']
        expanded = self.search(context_titles=SURVEY)['hits']
        self.assertEqual(expanded[0]['id'], 'f')
        self.assertEqual([(h['id'], h['similarity']) for h in original],
                         [(h['id'], h['similarity']) for h in expanded if h['match_kind'] != 'analogy'])
        self.assertEqual(len({h['title'] for h in expanded}), len(expanded))
        self.assertEqual(expanded, self.search(context_titles=SURVEY * 3)['hits'])

    def test_unshared_vocabulary_and_generic_words(self):
        hits = self.search('avian', context_titles=['Bioacoustic classification', 'Robust training'])['hits']
        self.assertEqual([(h['id'], h['match_kind']) for h in hits], [('b', 'analogy')])
        self.assertEqual(self.search('avian', context_titles=['Robust training'])['status'], 'no_match')
        self.assertEqual(self.search('鸟鸣', context_titles=SURVEY)['status'], 'non_english_query')
        self.assertEqual(self.search(context_titles=SURVEY, min_sim=1.1)['hits'], [])

    def test_survey_expansion_uses_titles_only_and_honors_exclusions(self):
        self.rows.append(dict(id='f', title='Other domains', keywords='bioacoustic'))
        result = self.search('avian', context_titles=[SOURCE], exclude_title=self.rows[1]['title'])
        self.assertEqual(result['hits'], [])
        self.assertEqual(result['status'], 'no_match')


if __name__ == '__main__':
    unittest.main()
