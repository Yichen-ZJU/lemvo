"""End-to-end local reads from a public shortlist, plus the private read-only turn lookup."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import v40_experience_handoff_test as handoff
from v40_evolution_test import ip, ps, paper, lens


class ScoutIntegration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        block = mock.patch('socket.socket.connect', side_effect=AssertionError('outbound connection'))
        block.start()
        self.addCleanup(block.stop)
        self.path = self.root / 'survey.json'
        self.out = self.root / 'scout.md'

    def scout(self, count, extra=(), timed=False):
        data = [paper(i) for i in range(count)]
        data[0]['title'] = 'Rare memory analysis'
        with mock.patch.object(ps, 'search_papers', return_value={'results': data}):
            survey = ps.survey(['cache eviction'])
        self.path.write_text(json.dumps(survey), encoding='utf8')
        stream = io.StringIO()
        with mock.patch.object(ip, '_load_paper_search_module', return_value=ps), \
                mock.patch.object(ip.InsightProClient, 'domains', return_value={}), \
                mock.patch.object(ip.InsightProClient, 'collide', return_value={}), \
                mock.patch.object(ps, '_fetch_full', return_value=(
                    '## Ablation\nWe compare cache eviction with uniform sampling.', 'arxiv-html', [])), \
                contextlib.redirect_stdout(stream):
            def collect(*args):
                if timed:
                    return []
                return original(*args)
            original = ps.collect_passages
            with mock.patch.object(ps, 'collect_passages', side_effect=collect):
                rc = ip.main(['scout', 'cache eviction', '--survey', str(self.path), '--enrich', '0',
                              '--peers', '0', '--read', '20', '--save', str(self.out), '--brief'] + list(extra),
                             brief_formatter=lens.scout_brief)
        self.assertEqual(rc, 0)
        return stream.getvalue(), self.out.read_text(encoding='utf8')

    def test_read_depth_and_explanations_survive_brief(self):
        brief, full = self.scout(20)
        self.assertIn('20 requested | 20 attempted', brief)
        self.assertEqual(full.count('- Selected passage: '), 20)
        self.assertNotIn('shortfall', brief)
        self.assertLessEqual(brief.count('Excerpt ['), 2)
        self.assertIn('6 attempted', self.scout(20, ['--papers', '6'])[0])
        self.assertIn('--papers cap 6', self.out.read_text(encoding='utf8'))
        self.assertIn('3 eligible survey papers', self.scout(3)[0])
        self.assertIn('time budget reached', self.scout(20, timed=True)[0])

    def test_brief_and_challenge_reuse_the_same_text_and_location(self):
        quote = 'The controller suppresses stale cache entries before eviction.'
        item = dict(paper_id='2501.00001', source='arxiv-html', kind='full-text excerpt',
                    section='3.2 Design', passage=quote, passage_start=81,
                    excerpt='A misleading cache eviction title. A. Author. More irrelevant text.')
        report = ip._format_human('scout', dict(reading_requested=1, readings=[item]))
        (self.root/'literature').mkdir()
        (self.root/'literature'/'scout.md').write_text(report, encoding='utf8')
        brief = lens.scout_brief(report, 'cache eviction')
        answer, meta = lens.challenge_packet(self.root, 'eviction policy', {})
        for view in (brief, answer):
            self.assertIn(quote, view)
            self.assertIn('3.2 Design', view)
            self.assertIn('char 81', view)
            self.assertNotIn('misleading', view)
        self.assertEqual(meta['lens_refs'], ['arXiv:2501.00001'])
        self.assertNotIn(quote, lens.challenge_packet(self.root, 'speech synthesis', {})[0])
        old = report.replace('- Selected passage: '+quote+'\n', '').replace('- Location: 3.2 Design · char 81\n', '')
        old = old.replace(item['excerpt'], '[Section: Methods] ' + quote)
        self.assertIn(quote, lens.scout_brief(old, 'cache eviction'))

    def test_local_analogy_survives_markdown_without_claiming_a_direct_peer(self):
        hits = [dict(title='Cache scheduling for storage', match_kind='query_partial',
                     matched_terms=['cache']),
                dict(title='Attention sink retention', match_kind='analogy', matched_terms=['sink'],
                     source_title='The role of attention sinks in cache eviction')]
        report = ip._format_human('scout', dict(accepted_peers=hits))
        self.assertIn('no full title match', report)
        self.assertIn('Cross-field leads', report)
        brief = lens.scout_brief(report, 'cache eviction')
        self.assertIn('analogy | sink', brief)
        self.assertIn(hits[1]['source_title'], brief)
        self.assertIn('query_partial', brief)
        (self.root/'literature').mkdir()
        (self.root/'literature'/'scout.md').write_text(report, encoding='utf8')
        answer = lens.challenge_packet(self.root, 'attention sink', {})[0]
        self.assertIn('analogy | sink', answer)
        self.assertIn(hits[1]['source_title'], answer)


class BorrowFromWorkUnit(unittest.TestCase):
    setUp = handoff.ExperienceHandoffTest.setUp
    _mode = handoff.ExperienceHandoffTest._mode
    _prepare = handoff.ExperienceHandoffTest._prepare

    def test_read_only_live_turn_when_shell_filters_engine(self):
        td, plan, _ = self._prepare(1, challenge=False)
        env = dict(os.environ, PYTHONIOENCODING='utf8')
        for name in ('LEMVO_ENGINE_TAG', 'LEMVO_TURN_DIR'):
            env.pop(name, None)
        def ask(turn):
            return subprocess.check_output([sys.executable, str(handoff.T/'lemvo-lens.py'), 'borrow',
                    '--ref', self.card_id[:8], '--turn-dir', str(turn)], env=env).decode('utf8')
        self.assertIn(handoff.ACTION, ask(td))
        self.assertEqual(lens.deliveries(td, plan), [])
        self.assertFalse(Path('.lemvo-lens-history.json').exists())
        self.assertNotIn(handoff.ACTION, ask(td.parent/'stale'))
        env['LEMVO_TURN_DIR'] = 'turns/another'
        self.assertNotIn(handoff.ACTION, ask(td))
        del env['LEMVO_TURN_DIR']
        handoff.store.revoke(self.card_id)
        self.assertNotIn(handoff.ACTION, ask(td))


if __name__ == '__main__':
    unittest.main()
