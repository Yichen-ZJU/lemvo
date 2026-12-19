"""Exercise the projection at the real job-events -> prepare handoff, offline."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


def module(name):
    path = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


work = module('work-unit')
events = module('job-events')


def observation(name, value, **kwargs):
    return dict(exp_id=name, run_id=name, status='completed', metric_name='f1',
                split='dev', dataset='benchmark', metric=value, **kwargs)


class ReceiptProjectionTest(unittest.TestCase):
    def prepare(self, marker, ledger):
        # Keep stage, directions and the original run IDs the same at every
        # cut. Only the delivery's position relative to ledger sync changes.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {
                'LEMVO_MESSAGE_KIND': 'runtime', 'LEMVO_COLLEAGUE': 'off',
                'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1', 'LEMVO_MANAGED_ROOT': tmp,
                'LEMVO_TURN_DIR': str(Path(tmp) / 'turns/t1'), 'LEMVO_TURN_ID': 't1'}):
            old = os.getcwd()
            try:
                os.chdir(tmp)
                td = Path('turns/t1')
                td.mkdir(parents=True)
                Path('.lemvo-mode').write_text('unattended\n')
                Path('research-state.yaml').write_text(
                    'project:\n  objective: Compare methods\nresearch_plan:\n  stage: exploration\n')
                Path('logs').mkdir()
                Path('logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in ledger))
                events.atomic('done.json', marker)
                events.atomic('.lemvo-jobs.json', [dict(run_id=marker['run_id'], job_id='demo',
                    name='demo', status='running', accept_cached_markers=True, done_file='done.json')])
                events.reconcile('.lemvo-jobs.json', '.lemvo-jobstates.json', '.lemvo-receipts')
                receipts = work.pending_receipts_context()
                self.assertEqual(len(receipts), 1)
                original = json.dumps(receipts, sort_keys=True)
                native = work.readonly_task_summary(pending_receipts=receipts)
                self.assertEqual(json.dumps(receipts, sort_keys=True), original)
                (td / 'input.md').write_text('Review the latest results.')
                with mock.patch.object(work, '_load_peer_catalog_module', return_value=None):
                    work.prepare(td, td / 'input.md', td / 'prompt.md', engine='codex')
                self.assertEqual(json.dumps(work.pending_receipts_context(), sort_keys=True), original)
                task = work.load(td / 'work-unit.json')
                self.assertEqual(native['comparison_view']['total_valid_observations'],
                                 task['comparison_view']['total_valid_observations'])
                return task, work.load(td / 'receipt-index.json'), work.text(td / 'prompt.md')
            finally:
                os.chdir(old)

    def test_same_batch_before_partial_and_after_ledger_sync(self):
        rows = [observation('common', 80, role='baseline')]
        for seed in (1, 2, 3):
            base_id = 'anchor_%d' % seed
            rows.append(observation(base_id, 70 + seed, family_id='anchor', seed=seed))
            rows.append(observation('candidate_%d' % seed, 75 + seed, family_id='candidate',
                                    baseline_exp_id=base_id, seed=seed))
        marker = dict(exp_id='candidate_3', run_id='candidate_3', status='succeeded', result=rows)
        keys = set()
        for synced in ([], rows[-1:], rows):
            with self.subTest(ledger_size=len(synced)):
                task, index, prompt = self.prepare(marker, synced)
                receipt = task['delivered_receipts'][0]
                keys.add(receipt['event_key'])
                self.assertEqual(receipt['metrics']['result'], rows)
                self.assertEqual(task['comparison_view']['total_valid_observations'], 7)
                self.assertEqual(sum(len(g['rows']) for g in index['groups']), 7)
                self.assertEqual(index['groups'][0]['paired_comparisons'][0]['n_pairs'], 3)
                self.assertIn('"in_comparison_view":true', prompt)
                self.assertNotIn('unknown_reference', prompt)
        self.assertEqual(len(keys), 1)

    def test_partial_coverage_cannot_fold_a_whole_receipt(self):
        last = observation('tail', 70)
        for missing in [None, dict(exp_id='unmeasured', status='completed'),
                        dict(last, split='test', metric=42)]:
            receipt = dict(run_id='tail', status='succeeded', metrics={'result': [last, missing]})
            delivery = work._delivery_evidence(None, [receipt], ledger_rows=[last])
            _, _, _, covered = work._comparable_receipt_summary_with_meta(
                [receipt], delivery=delivery, max_groups=1)
            preview = work._receipt_preview(delivery['receipts'], covered, delivery['receipt_keys'])
            self.assertNotIn('in_comparison_view', preview)
        self.assertEqual(work._receipt_rows(dict(status='failed', metrics={'result': [last]}))[0]['status'],
                         'failed')

    def test_withdrawn_reference_or_candidate_does_not_survive_in_lineage(self):
        rows = [observation('full_baseline', 71.4, role='baseline'),
                observation('active_method', 66.8, baseline_exp_id='full_baseline'),
                observation('diag_drop', 41.0, purpose='diagnostic', outcome='bridge tokens evicted'),
                dict(observation('diag_sibling', 98.5, purpose='diagnostic'), dataset='sibling')]
        for withdrawn in ('full_baseline', 'diag_drop'):
            marker = dict(exp_id=withdrawn, run_id=withdrawn, status='retracted', retracted=True)
            task, _, prompt = self.prepare(marker, rows)
            self.assertIn('measurement_notice', prompt)
            self.assertIn('98.5', prompt)
            self.assertNotIn('delta=-30.4', prompt)
            self.assertNotIn('"delta_vs_reference":-30.4', prompt)
            self.assertNotIn('bridge tokens evicted', prompt)
            ids = {r['id'] for g in task['comparison_view']['groups'] for r in g['rows']}
            self.assertNotIn(withdrawn, ids)
            self.assertIn('active_method', ids)

    def test_unresolved_reference_still_visible(self):
        trial = observation('trial', 60, baseline_exp_id='absent')
        _, _, prompt = self.prepare(dict(trial, status='succeeded'), [trial])
        self.assertIn('unknown_reference', prompt)

    def test_receipt_revision_precedes_ledger_update(self):
        old = observation('diag_drop', 41.0, purpose='diagnostic', observation_uid='probe',
                          revision=1, outcome='obsolete diagnosis')
        marker = dict(old, status='succeeded', metric=72, revision=2, outcome='corrected')
        task, _, prompt = self.prepare(marker, [observation('full', 71.4, role='baseline'), old])
        self.assertNotIn('-30.4', prompt)
        self.assertNotIn('obsolete diagnosis', prompt)
        rows = task['comparison_view']['groups'][0]['rows']
        self.assertEqual([r['metrics']['f1'] for r in rows if r['id'] == 'diag_drop'], [72])


if __name__ == '__main__':
    unittest.main()
