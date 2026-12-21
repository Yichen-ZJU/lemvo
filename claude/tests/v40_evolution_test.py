"""Discovery and opt-in evidence updates use no live providers, credentials or experiments."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import v40_experience_store_test as source
from v40_experience_handoff_test import module, lens, wu, ledger

ps = module('paper-search')
ip = module('insightpro-client')
store = source.store


def paper(i, title=None, version=1):
    return dict(paper_id='2410.%05dv%d' % (i, version), title=title or 'Public study %s' % i,
                abstract='test abstract', date='2024-10-01')


class SurveyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'survey.json'
        self.offline = mock.patch('socket.socket.connect', side_effect=AssertionError('unexpected HTTP'))
        self.offline.start()
        self.addCleanup(self.offline.stop)

    def test_four_angles_no_repeat_version_or_title(self):
        def find(q, **kw):
            offset = 20 * int(q[-1])
            items = [paper(offset+i) for i in range(20)]
            items[-2] = paper(18, version=offset+1)
            items[-1]['title'] = 'same name across all angles'
            return {'results': items}
        with mock.patch.object(ps, 'search_papers', side_effect=find) as search:
            data = ps.survey(['area 0', ' AREA 0 ', 'area 1', 'area 2', 'area 3'])
        self.assertEqual(search.call_count, 4)
        self.assertEqual(len(data['papers']), 77)
        self.assertEqual(len(data['focus']), 12)
        self.assertEqual(data['focus'][:4], [paper(i)['paper_id'] for i in range(0, 80, 20)])
        self.assertEqual(len([q for q in data['papers'] if len(q['angles']) == 4]), 1)
        self.assertLess(len(ps.survey_summary(data)), 1900)
        source.put(self.path, data)
        self.assertEqual(len(ps.survey_selection(self.path)), 12)
        self.assertEqual(len(ps.survey_selection(self.path, 18)), 18)

    def test_partial_results_and_no_implicit_queries(self):
        with mock.patch.object(ps, 'search_papers', side_effect=[RuntimeError('offline'),
                               {'results': [paper(0), paper(1, 'same title'), paper(2, 'same title')]}]):
            data = ps.survey(['object motion', 'stereo matching'])
        self.assertEqual(len(data['errors']), 1)
        self.assertEqual(len(data['papers']), 3)
        self.assertEqual(len(data['focus']), 2)
        with mock.patch.object(ip, '_load_paper_search_module', return_value=ps), \
             mock.patch.object(ps, 'search_papers') as search, contextlib.redirect_stderr(io.StringIO()):
            for args in [['survey', 'sparse attention', '--angle', '/private/id.json'],
                         ['scout', 'model /secret/log.json', '--survey', str(self.path)]]:
                self.assertNotEqual(ip.main(args), 0)
            search.assert_not_called()

    def test_reading_coverage_is_not_a_count_of_results(self):
        papers = [paper(i) for i in range(4)]
        replies = [('No matching part at all', 'arxiv-html', []),
                   ('Method\n\nSwap the target direction.', 'alphaxiv-full-md', []),
                   ('The overview of the target.', 'alphaxiv-overview-md', []),
                   ('The target in the abstract.', 'arxiv-atom-abs', [])]
        with mock.patch.object(ps, '_fetch_full', side_effect=replies):
            result = ps.collect_passages(papers, 'target', 4)
        self.assertEqual([r['kind'] for r in result],
                         ['full text, no passage match', 'full-text excerpt', 'overview', 'abstract or metadata'])
        report = ip._format_human('scout', dict(readings=result, reading_requested=4))
        short = lens.scout_brief(report, 'target')
        self.assertIn('2 full texts | 1 keyword-matched', short)
        self.assertIn('Swap the target direction', short)
        self.assertNotIn('No matching part', short)
        self.assertNotIn('target in the abstract', short)
        folder = self.path.parent / 'literature'
        folder.mkdir()
        (folder / 'scout-note.md').write_text(report, encoding='utf8')
        card, _ = lens._local_sources(self.path.parent, 'target direction', {})
        self.assertEqual('arXiv:2410.00001v1', card[0]['ref'])
        again, _ = lens._local_sources(self.path.parent, 'target direction', {}, exclude_refs=[card[0]['ref']])
        self.assertFalse(again)
        self.assertFalse(lens._local_sources(self.path.parent, 'geometry', {})[0])

    def test_cli_reuses_survey_and_bounds_the_read(self):
        dest = self.path.with_suffix('.md')
        rows = [paper(i) for i in range(14)]
        rows[9]['title'] = 'Target direction'
        out = io.StringIO()
        with mock.patch.object(ip, '_load_paper_search_module', return_value=ps), \
             mock.patch.object(ps, 'search_papers', return_value=dict(results=rows)) as search, \
             mock.patch.object(ip.InsightProClient, 'domains', return_value={}), \
             mock.patch.object(ip.InsightProClient, 'collide', return_value={}), \
             mock.patch.object(ps, '_fetch_full', return_value=('Swap the target.', 'arxiv-html', [])) as read, \
             contextlib.redirect_stdout(out):
            self.assertEqual(0, ip.main(['survey', 'target direction', '--save', str(self.path)]))
            self.assertEqual(0, ip.main(['scout', 'target direction', '--survey', str(self.path), '--enrich', '0',
                '--peers', '0', '--read', '8', '--save', str(dest), '--brief'], brief_formatter=lens.scout_brief))
        self.assertEqual(search.call_count, 1)
        self.assertEqual(read.call_count, 8)
        self.assertEqual(read.call_args_list[0][0][0], rows[9]['paper_id'])
        self.assertIn('8 full texts', out.getvalue())
        self.assertIn('12 (backend=local survey)', dest.read_text(encoding='utf8'))
        self.assertLessEqual(out.getvalue().count('Excerpt ['), 2)

    def test_peer_expansion_stays_local_and_uses_the_survey(self):
        pc = module('peer-catalog')
        corpus = [dict(id='a', title='Background synthesis in satellite images'),
                  dict(id='b', title='Bioacoustic geolocation from species sounds')]
        with mock.patch.object(pc, 'find_catalog_dir', return_value=self.path.parent), \
             mock.patch.object(pc, 'list_catalogs', return_value=dict(available=True, presets=[])), \
             mock.patch.object(pc, '_select_presets_with_meta', return_value=([dict(venue='ICML', year=2025)], [])), \
             mock.patch.object(pc, '_load_preset_rows_checked', return_value=(corpus, 'ok', '')):
            plain = pc.search_peers('birdsong background')
            self.assertEqual(plain['hits'][0]['id'], 'a')
            expanded = pc.search_peers('birdsong background', context_titles=[
                'Bioacoustic classification of species', 'Species sounds for birdsong recognition'])
            self.assertEqual(expanded['hits'][0]['id'], 'b')
            self.assertEqual(expanded['hits'][0]['match_source'], 'survey or metadata')

    def test_no_untrusted_urls_or_paths_from_a_saved_survey(self):
        fake = {'schema':'lemvo-survey-v1', 'focus':['https://host/a'], 'papers':[dict(paper_id='https://host/a')]}
        source.put(self.path, fake)
        with self.assertRaises(ValueError):
            ps.survey_selection(self.path)
        fake['papers'] = [dict(paper(2), arxiv_url='https://invalid.example/', github_url='not-public')]
        source.put(self.path, fake)
        selected = ps.survey_selection(self.path, limit=1)
        self.assertEqual(selected[0]['arxiv_url'], 'https://arxiv.org/abs/2410.00002v1')
        self.assertNotIn('github_url', selected[0])


class SourceRefreshTest(unittest.TestCase):
    setUp = source.ExperienceStoreTest.setUp
    write = source.ExperienceStoreTest.write
    read = source.ExperienceStoreTest.read

    def sync(self):
        return store.refresh_source(self.log.parents[1], 'codex')

    def add_pair(self, suffix, seed, score, **kw):
        baseline, trial = self.ledger[:2]
        rows = [dict(baseline, exp_id='b'+suffix),
                dict(trial, exp_id='a'+suffix, baseline_exp_id='b'+suffix, metric=score, **kw)]
        for row in rows:
            row.update(seed=seed)
            row['effective_config'] = dict(row['effective_config'], seed=seed)
        self.ledger.extend(rows)

    def track(self):
        self.writer['sync_on_settle'] = True
        self.notes[0]['follow_replications'] = True
        for i, row in enumerate(self.ledger):
            row.update(method='adjust' if i else 'original', effective_config={'choice': i, 'seed': row['seed']})
        self.write()
        self.assertEqual(self.sync()['active'], 1)

    def test_sync_is_opt_in_private_target_scoped_and_unchanged_is_free(self):
        self.assertIsNone(self.sync())
        self.assertFalse(self.db.exists())
        self.writer['sync_on_settle'] = True
        self.write()
        self.assertIsNone(store.refresh_source(self.log.parents[1], 'claude'))
        self.assertIsNone(store.refresh_source(self.target, 'codex'))
        self.assertFalse(self.db.exists())
        self.assertEqual(1, self.sync()['active'])
        with mock.patch.object(store, '_compile', side_effect=AssertionError('duplicate projection')):
            self.assertIsNone(self.sync())
        self.assertNotIn(b'SECRET_RAW_PATH', self.db.read_bytes())
        self.cfg['mode'] = 'off'
        self.write()
        self.assertIsNone(self.sync())

    def test_repeats_adjust_caveat_but_never_reauthorize_changed_anchor(self):
        self.track()
        original = self.read()['cards'][0]
        self.add_pair('x', 2, 0.3, split='test')
        self.add_pair('y', 3, 0.3, method='other')
        self.write()
        self.sync()
        self.assertEqual(self.read()['cards'][0], original)
        self.add_pair('z', 4, 0.3)
        self.write()
        self.assertEqual(1, self.sync()['active'])
        card = self.read()['cards'][0]
        self.assertEqual(card['id'], original['id'])
        self.assertNotEqual(card['version'], original['version'])
        self.assertIn('both signs', card['paired_repeats'])
        self.ledger[1].update(metric=0.4, revision=1)
        self.write()
        self.assertEqual(0, self.sync()['active'])
        self.assertFalse(self.read()['cards'])

    def test_updated_caveat_reaches_the_reader_without_copying_results(self):
        self.cfg['mode'] = 'on'
        self.track()
        xp = module('lens-experience')
        frame = lens.challenge_frame('Uncertain binary decisions from masking and calibration', {})
        def ask():
            msg, metadata = lens.challenge_packet(
                self.target, 'Invert masking for calibration and compare uncertain binary decisions',
                frame, engine='codex')
            self.assertNotIn('private_dataset', msg)
            self.assertNotIn('SECRET_RAW_PATH', msg)
            self.assertNotIn('0.3', msg)
            xp.record_delivery(self.target, metadata['experience'])
            return msg
        self.assertIn('Only for reversible masks', ask())
        self.assertNotIn('Local analogy', ask())
        self.add_pair('t', 7, 0.3)
        self.write()
        self.sync()
        revised = ask()
        self.assertIn('both signs across paired seeds', revised)
        self.assertIn('source_checks', revised)
        self.assertNotIn('Local analogy', ask())
        store.revoke(self.read()['cards'][0]['id'])
        self.assertIn('no longer verified', ask())
        self.assertNotIn('Local analogy', ask())

    def test_scoped_refresh_leaves_other_sources_and_revocations_intact(self):
        self.track()
        other = self.target.parent / 'elsewhere'
        new = dict(self.writer, family='third', root=str(other))
        ledger(other, self.ledger)
        self.cfg['projects'].append(new)
        source.put(self.space, self.cfg)
        self.assertEqual(1, store.refresh_source(other, 'codex')['active'])
        self.assertEqual(2, len(self.read()['cards']))
        key = self.sync()
        self.assertIsNone(key)
        other_card = store.refresh_source(other, 'codex')
        self.assertIsNone(other_card)
        revoked = self.read()['cards'][0]['id']
        store.revoke(revoked)
        self.add_pair('p', 2, 0.75)
        self.write()
        self.sync()
        store.refresh_source(other, 'codex')
        self.assertEqual(1, len(self.read()['cards']))
        self.assertNotEqual(revoked, self.read()['cards'][0]['id'])

    def test_failed_settlement_and_recovery(self):
        self.writer['sync_on_settle'] = True
        self.write()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.log.parents[1]))
        def turn(i, rc):
            d = Path('turns/t%d' % i)
            d.mkdir(parents=True)
            wu.atomic(d/'context-plan.json', dict(engine='codex', turn_id=d.name))
            wu.atomic(d/'work-result.json', dict(status='completed', summary='Finished paired control'))
            wu.settle(d, rc=rc)
            return d
        turn(1, 1)
        self.assertFalse(self.db.exists())
        d = turn(2, 0)
        self.assertEqual(1, len(self.read()['cards']))
        with mock.patch.object(store, '_compile', side_effect=AssertionError('rescan')):
            wu.settle(d, rc=0)
        with mock.patch.object(wu, '_refresh_source', wraps=wu._refresh_source) as refresh:
            with mock.patch.dict(os.environ, LEMVO_EXPERIENCE_SPACE=''):
                turn(3, 0)
            refresh.assert_not_called()
        self.space.write_text('{', encoding='utf8')
        self.assertTrue(wu.load(turn(4, 0)/'work-settlement.json')['promoted'])


if __name__ == '__main__':
    unittest.main()
