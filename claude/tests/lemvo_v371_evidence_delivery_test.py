"""Run real job files through both research handoff paths, in temporary projects."""
import importlib.util
import itertools
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


TEMPLATES = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def module(name):
    spec = importlib.util.spec_from_file_location(name, str(TEMPLATES / (name + '.py')))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


w = module('work-unit')
events = module('job-events')


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = mock.patch.dict(os.environ, {'LEMVO_MESSAGE_KIND': 'runtime',
                                          'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1'})
        env.start()
        self.addCleanup(env.stop)
        Path('logs').mkdir()
        Path('.lemvo-mode').write_text('unattended\n')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Compare methods\nresearch_plan:\n  stage: exploration\n')
        self.base = dict(exp_id='base', run_id='base', status='succeeded', eval_contract='K',
                         split='dev', metric_name='acc', metrics={'acc': .6, 'blind_acc': .4},
                         n=779, observation_uid='o-base')
        self.cand = dict(self.base, run_id='AH', exp_id='AH', observation_uid='o-ah',
                         baseline_exp_id='base', metrics={'acc': .85, 'blind_acc': .32})

    def dispatch(self, results, ledger=(), last=None):
        Path('logs/experiments.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in ledger))
        jobs = []
        for row in results:
            marker = row['run_id'] + '.json'
            events.atomic(marker, row)
            jobs.append(dict(run_id=row['run_id'], name=row['run_id'], status='running',
                             accept_cached_markers=True, done_file=marker))
        events.atomic('.lemvo-jobs.json', jobs)
        events.reconcile('.lemvo-jobs.json', '.lemvo-jobstates.json', '.lemvo-receipts')
        receipts = w.pending_receipts_context()
        self.assertEqual(len(receipts), len(jobs))
        if last:
            w.atomic(w.LAST_RESULT, last)
        before = json.dumps(receipts, sort_keys=True)
        native = w.readonly_task_summary(pending_receipts=receipts)
        self.assertEqual(before, json.dumps(receipts, sort_keys=True))
        td = Path('turns/actual')
        td.mkdir(parents=True)
        Path('request').write_text('Read results')
        with mock.patch.object(w, '_load_peer_catalog_module', return_value=None):
            w.prepare(td, 'request', td / 'prompt', 'claude', run_pi_arbiter=True)
        prompt = w.text(td / 'prompt')
        self.assertEqual(native['comparable_lines'], [
            ln[2:] for ln in prompt.splitlines() if ln.startswith('- [K | ')])
        return native, prompt, w.load(td / 'work-unit.json')['delivered_receipts']

    def test_normal_marker_with_only_metrics_reaches_both_paths(self):
        native, prompt, _ = self.dispatch([self.base, self.cand])
        self.assertIn('AH minus base: acc +0.25, blind_acc -0.08', prompt)
        self.assertEqual(native['comparable_groups'][0]['conditions'], ['n=779'])

    def test_explicit_reference_only_in_history(self):
        native, _, _ = self.dispatch([self.cand], [self.base])
        self.assertIn('AH minus base: acc +0.25', native['summary_text'])

    def test_ledger_and_receipt_mirror_is_one_baseline(self):
        native, _, _ = self.dispatch([self.base, self.cand], [dict(self.base, status='completed')])
        self.assertIn('AH minus base: acc +0.25', native['summary_text'])

    def test_failed_marker_does_not_become_comparable(self):
        failed = dict(self.cand, state='failed', exit_code=1, metric=.85)
        del failed['status']
        native, prompt, raw = self.dispatch([self.base, failed])
        self.assertTrue(any(r.get('status') == 'failed' for r in raw))
        self.assertNotIn('AH (acc=', native['summary_text'])
        self.assertNotIn('0.85', prompt)

    def test_revised_score_replaces_stale_receipt(self):
        corrected = dict(self.cand, revision=2, metrics={'acc': .30, 'blind_acc': .20})
        last = dict(status='completed', turn_id='prior', summary='AH achieved 0.85 on dev.',
                    artifact_refs=['src/model.py'], metrics={'acc': .85})
        native, prompt, raw = self.dispatch([self.base, self.cand], [corrected], last)
        self.assertIn('AH minus base: acc -0.3, blind_acc -0.2', native['summary_text'])
        self.assertNotIn('0.85', prompt)
        self.assertIn('src/model.py', prompt)
        self.assertTrue(any(r.get('metrics', {}).get('acc') == .85 for r in raw))

    def test_explicit_retraction_and_short_id_do_not_reappear(self):
        last = dict(status='completed', turn_id='prior', summary='AH achieved 0.85 on dev.',
                    artifact_refs=['src/model.py'])
        native, prompt, _ = self.dispatch([self.base, self.cand], [
            self.cand, dict(exp_id='withdrawal', retracts=['AH'], retracted=True)], last)
        self.assertNotIn('AH achieved', native['summary_text'])
        self.assertNotIn('AH (acc=', native['summary_text'])
        self.assertNotIn('0.85', prompt)
        self.assertIn('src/model.py', prompt)

    def test_unknown_size_cannot_bridge_conflicting_groups_in_any_order(self):
        a, b = dict(self.base, sample_count=50), dict(self.cand, sample_count=1000)
        c = dict(a, exp_id='other', run_id='other', observation_uid='other')
        for row in (a, b, c):
            row.pop('n')
        c.pop('sample_count')
        reports = [w._comparable_receipt_summary([{'result': list(perm)}])
                   for perm in itertools.permutations([a, b, c])]
        self.assertTrue(all(report == reports[0] for report in reports))
        self.assertEqual(len(reports[0][0]), 3)
        self.assertNotIn(' minus ', str(reports))

    def test_outer_failure_and_withdrawn_baseline_are_not_evidence(self):
        bad = dict(status='failed', result=[self.base, self.cand])
        self.assertEqual(w._comparable_receipt_summary([bad])[0], [])
        gone = dict(self.base, status='retracted', revision=2)
        for order in itertools.permutations([self.base, self.cand, gone]):
            lines, _ = w._comparable_receipt_summary([dict(result=list(order))])
            self.assertNotIn(' minus ', str(lines))
            self.assertNotIn('base (acc=', str(lines))
            self.assertIn('AH (acc=0.85', str(lines))

    def test_project_isolation_and_missing_metric(self):
        a, b = dict(self.base, project_uid='X'), dict(self.cand, project_uid='Y')
        self.assertNotIn(' minus ', str(w._comparable_receipt_summary([dict(result=[a, b])])))
        base = dict(self.base, metric_name=None, metric=.6)
        self.assertNotIn(' minus ', str(w._comparable_receipt_summary([dict(result=[base, self.cand])])))

    def test_milestone_and_structured_prior_ids(self):
        receipt = dict(status='milestone', trigger='job-milestone', milestones=[
            dict(self.base, milestone_id='a'), dict(self.cand, milestone_id='b')])
        self.assertIn('AH minus base: acc +0.25', str(w._comparable_receipt_summary([receipt])))
        last = dict(summary='Candidate improves.', experiment_ids=['AH'], artifact_refs=['foo.py'])
        clean = w._current_handoff(last, {'AH'})
        self.assertNotIn('summary', clean)
        self.assertEqual(clean['artifact_refs'], ['foo.py'])


if __name__ == '__main__':
    unittest.main()
