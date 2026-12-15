"""Exercise the actual result writer, batch projection, and next dispatch together."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import lemvo_v371_handoff_test as harness

w, support = harness.w, harness.support
events = harness.module('job-events')


class ParallelDelivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        for cm in (mock.patch.dict(os.environ, {'LEMVO_DISABLE_PREFETCH_INSIGHTPRO': '1',
                                               'LEMVO_MESSAGE_KIND': 'runtime'}),
                   mock.patch.object(w, '_load_peer_catalog_module', return_value=None),
                   mock.patch.object(w, '_load_insightpro_module', side_effect=AssertionError('offline'))):
            cm.start()
            self.addCleanup(cm.stop)
        Path('.lemvo-mode').write_text('unattended')
        Path('research-state.yaml').write_text(
            'project:\n  objective: Compare queue policies\nresearch_plan:\n  stage: exploration\n')
        self.a = dict(run_id='A', name='same name', branch='left', comparison_group='pair',
                      done_file='a.json', accept_cached_markers=True, status='running')
        self.b = dict(run_id='B', name='same name', branch='right', status='running', comparison_group='other')
        self.task = dict(kind='implementation', objective='Finish src/b.py', branch='right',
                         comparison_group='other', dag_independent=True)
        self.td = Path('turns/code')
        self.td.mkdir(parents=True)
        Path('input.md').write_text('continue')
        Path('src').mkdir()
        Path('src/b.py').write_text('ready = False\n')

    def settle(self):
        w.prepare(self.td, 'input.md', self.td/'prompt', 'claude', run_pi_arbiter=True)
        w.atomic(self.td/'work-result.json', dict(status='partial', summary='Implementation started',
                                                artifact_refs=['src/b.py'], next_task=self.task))
        w.settle(self.td, 0)
        self.assertEqual(self.task, w.load(w.LAST_RESULT)['next_task'])

    def deliver(self):
        td = Path('turns/next')
        td.mkdir()
        w.atomic('.lemvo-jobs.json', [self.a, self.b])
        w.atomic('a.json', dict(run_id='A', status='succeeded', metrics={'acc': .6}, split='dev',
                                metric_name='acc', eval_contract='heldout'))
        events.reconcile('.lemvo-jobs.json', '.lemvo-jobstates.json', '.lemvo-receipts')
        files = sorted(Path('.lemvo-receipts').glob('*.json'))
        self.assertEqual(len(files), 1)
        (td/'job-batch.list').write_text(str(files[0])+'\n')
        support.receipts_format(td/'receipt-input.md', files)
        source = (td/'receipt-input.md').read_bytes()
        (td/'input.md').write_bytes(source)
        Path('input.md').write_bytes(source)
        plan = w.prepare(td,'input.md',td/'prompt','claude',run_pi_arbiter=True)
        self.assertFalse(w.load(files[0])['consumed'])
        unit = w.load(td/'work-unit.json')
        native = w.readonly_task_summary(pending_receipts=unit['delivered_receipts'])
        self.assertNotIn('A', native['running_siblings'])
        self.assertEqual('Pending arms' in native['summary_text'], bool(plan['research_view']['outstanding_comparisons']))
        self.assertEqual('Continue the independent implementation' in native['summary_text'],
                         unit['objective'] == self.task['objective'])
        self.assertEqual(plan['resolved_objective'], unit['objective'])
        return unit, plan['research_view'], w.text(td/'prompt')

    def test_independent_implementation_survives_real_receipt_and_settlement(self):
        self.settle()
        unit, view, prompt = self.deliver()
        self.assertEqual(view['outstanding_comparisons'], [])
        self.assertEqual(unit['objective'], self.task['objective'])
        self.assertEqual(json.loads(prompt.splitlines()[1])['objective'], unit['objective'])
        self.assertNotIn('previously_suggested_next_task', unit)
        self.assertIn('Continue the assigned implementation', prompt)
        self.assertIn('A', view['affected_runs'])

    def test_required_arm_wins_over_independence_hint(self):
        self.b['comparison_group'] = self.task['comparison_group'] = 'pair'
        self.settle()
        unit, view, prompt = self.deliver()
        self.assertEqual(view['outstanding_comparisons'], ['B'])
        self.assertEqual(unit['objective_source'], 'open-evidence-handoff')
        self.assertIn('Pending arms', prompt)

    def test_explicit_dependencies_work_across_groups(self):
        self.task['depends_on'] = ['A']
        self.a['depends_on'] = ['B']
        self.settle()
        unit, view, prompt = self.deliver()
        self.assertEqual(unit['objective_source'], 'open-evidence-handoff')
        self.assertEqual(view['outstanding_comparisons'], ['B'])

    def test_mixed_batch_and_unknown_dependencies(self):
        self.assertTrue(w._independent_delivery(self.task, [dict(self.a, trigger='job-milestone')]))
        self.assertFalse(w._independent_delivery(self.task, [
            dict(self.a, trigger='job-terminal'), dict(self.b, trigger='job-milestone')]))
        self.assertFalse(w._independent_delivery({}, [dict(self.a, trigger='job-terminal')]))

    def test_goal_change_supersedes_even_an_independent_implementation(self):
        self.settle()
        Path('research-state.yaml').write_text(
            'project:\n  objective: Evaluate peak memory\nresearch_plan:\n  stage: exploration\n')
        unit, _, prompt = self.deliver()
        self.assertIn('Evaluate peak memory', unit['objective'])
        self.assertTrue(unit['previously_suggested_next_task']['superseded_by_version'])

    def test_superseded_blueprint_does_not_retake_dispatch(self):
        self.settle()
        old = w.load(self.td/'context-plan.json')
        bp = dict(turn_id='code', status='implementing', derived_next_task='Obsolete queue policy',
                  derived_kind='implementation', plan_version=old['plan_version'])
        w.atomic(w.ACTIVE_BLUEPRINT, bp)
        Path('research-state.yaml').write_text(
            'project:\n  objective: Evaluate peak memory\nresearch_plan:\n  stage: exploration\n')
        for i in range(2):
            td = Path('turns/after%d' % i)
            plan = w.prepare(td,'input.md',td/'prompt','claude',run_pi_arbiter=True)
            self.assertNotIn('Obsolete queue policy', plan['resolved_objective'])
            self.assertNotIn('ACTIVE VERIFIED BLUEPRINT HANDOFF', w.text(td/'prompt'))
            w.report(td,'partial','Memory work',next_objective='Measure memory',next_kind='implementation')
            w.settle(td,0)


if __name__ == '__main__':
    unittest.main()
