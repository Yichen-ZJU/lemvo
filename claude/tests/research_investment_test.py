"""Isolated projection tests. No experiment histories, network access or model calls."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
TEMPLATES = Path(os.environ.get('LEMVO_TEMPLATE_ROOT') or HERE.parent/'skills/research-orchestrator/templates')
sys.path.insert(0, str(TEMPLATES))
import lemvo_common as lc

review = lc.load_sibling(lc.__file__, 'research-colleague.py')
module = lc.load_sibling(lc.__file__, 'research-investment.py')


def write(file, data):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data), encoding='utf-8')
    return file


class InvestmentTest(unittest.TestCase):
    def setUp(self):
        old = Path.cwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, str(old))
        os.chdir(tmp.name)
        self.td = Path('turns/t20400420T120000Z-review')
        self.td.mkdir(parents=True)

    def settle(self, n, **row):
        path = Path('turns') / ('t20400420T11%02d00Z-ok' % n)
        meta = dict(turn_id=path.name, successful=True, promoted=True,
                    recorded_utc='2040-04-20T11:%02d:59Z' % n)
        write(path/'work-settlement.json', meta)
        write(path/'work-result.json', dict(dict(status='completed', turn_id=path.name), **row))
        return path

    def view(self):
        return module.investment(self.td, reader=review._read_local)

    def test_history_and_text_are_not_measurements(self):
        for i in (1, 2):
            self.settle(i, summary='logs/experiments.jsonl 100→200 (+100) SECRET', metrics={'n': 36},
                        evidence_scope='36 source videos' if i == 1 else '平均 36 个源视频',
                        settled_source_id='private-snapshot', handled_events=['private-event'],
                        limitations=['reported, not checked'])
        view = self.view()
        self.assertEqual(view['mentioned_ledger_rows']['change'], 100)
        self.assertNotIn('reported_ledger_rows', view)
        self.assertNotIn('reported_source_count_fields', view)
        self.assertEqual(view['unverified_scope_source_n'], dict(mentions=2, low=36, high=36))
        self.assertEqual(view['new_independent_sources'], 'unknown')
        self.assertEqual(view['activity']['reported_event_turns'], 2)
        self.assertNotRegex(json.dumps(view), 'private|SECRET')
        self.assertEqual(review._project_path(self.td)['sampled_settlements'], 2)

    def test_structured_counts_across_arms_do_not_count_new_sources(self):
        write('results/table.json', {'conditions': [{'n_source_patients_total': 27,
               'n_source_patients_nonzero_weight': 11, 'n': 600} for _ in range(80)],
               'ledger_verification': {'n_before': 33, 'n_after': 233, 'n_added': 200}})
        self.settle(1, metrics={'ledger_rows_before': 20, 'ledger_rows_after': 33})
        self.settle(2, artifact_refs=['results/table.json', {'path':'results/table.json'}])
        view = self.view()
        self.assertEqual(view['reported_ledger_rows'], dict(before=33, after=233, change=200))
        self.assertEqual(view['reported_source_count_fields'], dict(seen=80, low=27, high=27))
        self.assertEqual(view['new_independent_sources'], 'unknown')
        self.assertNotIn('reported_source_ids_last_two_turns', view)
        self.assertEqual(view, module.investment(self.td))

    def test_comparable_ids_only_and_no_raw_values(self):
        self.settle(1, metrics={'dataset_id': 'private', 'source_ids': ['hidden', 2, 2]})
        self.settle(2, metrics={'dataset_id': 'private', 'source_ids': [2, 3]})
        v = self.view()
        self.assertEqual(v['reported_source_ids_last_two_turns'],
                         dict(before=2, after=2, reused=1, new_to_prior=1))
        self.assertNotRegex(json.dumps(v), 'private|hidden')
        self.settle(3, metrics={'dataset_id': 'separate', 'source_ids': [2, 3]})
        self.assertNotIn('reported_source_ids_last_two_turns', self.view())
        self.settle(4, metrics={'source_ids': [2, 3]})
        self.settle(5, metrics={'source_ids': [2, 3]})
        self.assertNotIn('reported_source_ids_last_two_turns', self.view())

    def test_source_ids_span_empty_turns_with_explicit_offsets(self):
        self.settle(1, metrics=dict(dataset='private', source_ids=['hidden', 1, 1]))
        self.settle(2, status='partial', metrics=[], artifact_refs=['scripts/runner.py'])
        self.settle(3, status='waiting', metrics={})
        self.settle(4, metrics=dict(dataset='private', source_ids=[1, 2]))
        view = self.view()
        self.assertNotIn('reported_source_ids_last_two_turns', view)
        self.assertEqual(view.get('reported_source_ids_across_turns'),
                         dict(before=2, after=2, reused=1, new_to_prior=1, settled_turns_ago=[4,1]))
        self.assertNotRegex(json.dumps(view), 'private|hidden')
        self.assertLessEqual(len(json.dumps(view, separators=(',', ':')).encode()), 650)
        self.settle(5, status='waiting')
        self.assertEqual(self.view()['reported_source_ids_across_turns']['settled_turns_ago'], [5,2])

    def test_missing_or_incompatible_measurements_block_old_source_pairs(self):
        cohort = dict(dataset='a', split='dev', source_ids=[1, 2])
        self.settle(1, metrics=cohort)
        self.settle(2, metrics=cohort)
        self.settle(4, status='waiting')
        for row in [dict(metrics={'n': 2}), dict(metrics={'source_ids': [1,2]}),
                    dict(metrics=dict(cohort, split='test')), dict(metrics=dict(cohort,dataset='b')),
                    dict(metrics=[cohort, dict(cohort,dataset='b')]),
                    dict(metrics=dict(cohort, ledger_committed=False)),
                    dict(artifact_refs=['results/missing.json']),
                    dict(summary='logs/experiments.jsonl 17→18')]:
            with self.subTest(row=row):
                self.settle(3, **row)
                for latest in (None, cohort):
                    self.settle(5, metrics=latest)
                    view = self.view()
                    self.assertNotIn('reported_source_ids_last_two_turns', view)
                    self.assertNotIn('reported_source_ids_across_turns', view)

    def test_controller_and_claimed_totals_remain_distinct(self):
        for idx in (1, 2):
            p = self.settle(idx, metrics=dict(ledger_rows_before=100, ledger_rows_after=300))
            write(p/'context-plan.json', dict(turn_id=p.name, schema='lemvo-context-plan',
                                             macro_review_exp_count=5*idx, lens_mode='evolution'))
        view = self.view()
        self.assertEqual(view['controller_completed_at_dispatch'], dict(first=5,last=10,change=5))
        self.assertEqual(view['reported_ledger_rows']['change'], 200)
        self.assertEqual(view['activity']['evolution_dispatches'], 2)

    def test_bad_counts_and_unsettled_rows_ignored(self):
        self.settle(1, metrics=dict(ledger_rows_before=5, ledger_rows_after=11,
                                    ledger_n_added=0, n_sources=False))
        self.settle(2, invalid_observation=True)
        self.settle(3, status='failed')
        self.settle(4, turn_id='other')
        self.settle(5, retracted=True)
        self.settle(6, engine_rc=1)
        for i, edit in enumerate([dict(successful=False),dict(promoted=False),dict(turn_id='other'),
                                  dict(recorded_utc='2040-04-20T13:01:02Z')], 7):
            path = self.settle(i)
            meta = dict(turn_id=path.name, successful=True, promoted=True)
            write(path/'work-settlement.json', dict(meta, **edit))
        self.assertEqual(self.view(), dict(settled_turns={'completed':1}, new_independent_sources='unknown',
                                           activity={'reported_metric_turns':1}))
        self.assertFalse(module.investment(Path('other')/self.td))
        self.assertFalse(module.investment(self.td.parent/'bad'))
        self.assertFalse(module.investment(Path('turns/t20400420T110100Z-other')))

    def test_nested_candidate_counts_not_support(self):
        self.settle(1, metrics={'nested': [
            dict(n_sources=400,ledger_committed=False),
            dict(n_sources=200,status='failed'),
            dict(n_sources=9,status='completed')]})
        self.assertEqual(self.view()['reported_source_count_fields'],dict(low=9,high=9,seen=1))

    def test_unsafe_artifacts_not_read(self):
        names = ['.lemvo-delivery/item.json', 'logs/batches/one.json', 'turns/here/x.json',
                 'future.json', 'foreign.json', 'huge.json']
        for name in names:
            write(name, dict(n_sources=99))
        os.utime('future.json', (2230000000, 2230000000))
        original = Path.stat
        def linked(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if path.name == 'foreign.json':
                fields = list(value)
                fields[3] = 2  # st_nlink
                return os.stat_result(fields)
            return value
        with open('huge.json', 'ab') as f:
            f.truncate(5*1024*1024)
        self.settle(1, artifact_refs=names+['../x.json', str(Path('future.json').absolute())])
        with patch.object(Path, 'stat', linked):
            self.assertEqual(self.view()['settled_turns']['completed'], 1)
            self.assertNotIn('reported_source_count_fields', self.view())

    def test_bounded_pure_projection(self):
        for i in range(1, 16):
            self.settle(i, metrics=dict(source_count=i, ledger_rows_before=i, ledger_rows_after=i+1))
        before = sorted(str(p) for p in Path('.').rglob('*'))
        self.assertEqual(self.view()['settled_turns'], dict(completed=12))
        for limit in [2, 24, 80, 130, 650]:
            packet = module.investment(self.td, limit)
            self.assertLessEqual(len(json.dumps(packet,separators=(',',':')).encode('utf8')), limit)
        self.assertEqual(before, sorted(str(p) for p in Path('.').rglob('*')))


if __name__ == '__main__':
    unittest.main()
