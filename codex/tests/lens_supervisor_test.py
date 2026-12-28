"""Supervisor owns the action. Lens interprets evidence within that action."""
import json
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h


class AssignedEvolution(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def assign(self, name, action='REASSIGN_ACTION', user=None):
        self.dispatch = True
        verdict = dict(action=action, next_action='Compare two estimators with held-out residuals.',
                       triggers=['project_evidence_review'], event_fingerprint='one')
        with mock.patch.object(h.w, '_run_supervisor_if_needed', return_value=verdict), \
                mock.patch.object(h.w, '_run_pi_arbiter_if_needed', side_effect=AssertionError('extra PI')), \
                mock.patch.object(h.w, '_supervise_research', side_effect=AssertionError('extra paid review')), \
                mock.patch.object(h.w, '_load_insightpro_module', side_effect=AssertionError('external prefetch')):
            return self.prepare(name, user)

    def receipt(self):
        path = Path('.lemvo-receipts/data.json')
        path.parent.mkdir()
        h.put(path, dict(run_id='wave', trigger='job-terminal', status='succeeded', consumed=False,
                         result_file='results/wave.json'))
        return path

    def test_assignment_keeps_the_directive_and_the_paired_evidence(self):
        h.write_ledger(h.row('ref1', .5, family_id='reference', seed=1),
                       h.row('alt1', .7, family_id='alternative', seed=1, baseline_exp_id='ref1'),
                       h.row('ref2', .8, family_id='reference', seed=2),
                       h.row('alt2', .6, family_id='alternative', seed=2, baseline_exp_id='ref2'))
        td, plan, prompt = self.assign('paired')
        self.assertTrue(plan['resolved_objective'].startswith('SUPERVISOR_DIRECTIVE'))
        self.assertFalse(plan['research_view']['available'])
        self.assertTrue(plan['research_view']['assigned'])
        self.assertEqual(plan['lens_mode'], 'evolution')
        self.assertIn('lens_frame', plan)
        self.assertEqual(prompt.count('LENS EVOLUTION'), 1)
        self.assertIn('Paired rank reversal', prompt)
        self.assertIn('challenge --candidate', prompt)
        self.assertNotIn('re-scout now', prompt)
        self.assertFalse(plan['ideation_tournament_invoked'])
        self.assertFalse(plan['direction_pivot_suggested'])
        self.settle(td)
        _, repeated, replay = self.assign('unchanged')
        self.assertFalse(repeated['lens_mode'])
        self.assertNotIn('LENS EVOLUTION', replay)

    def test_unharvested_batch_can_inform_design_without_guessing_results(self):
        td, _, _ = self.prepare('before')
        self.settle(td, next_task=dict(kind='analysis_and_experiment', objective='Compare my estimates.',
                                       expected_evidence='The sign will change on held-out data.'))
        receipt = self.receipt()
        _, plan, prompt = self.assign('wave', 'REVISE_AGENT_CONSTRAINT')
        self.assertEqual(plan['lens_mode'], 'evolution')
        self.assertIn('The sign will change', prompt)
        self.assertIn('change to the method', prompt)
        self.assertNotIn('Paired rank reversal', prompt)
        self.assertFalse(json.loads(receipt.read_text())['consumed'])

    def test_non_research_verdict_and_live_dependency_do_not_start_ideation(self):
        self.receipt()
        for action in ('CONTINUE_WAIT', 'STOP_OR_ESCALATE', 'REQUEST_AUTHORIZATION', 'CONTINUE_ENGINEERING'):
            _, plan, prompt = self.assign(action, action)
            self.assertNotIn('lens_frame', plan)
            self.assertNotIn('LENS EVOLUTION', prompt)
        h.put('.lemvo-jobs.json', [dict(run_id='dependent', status='running')])
        _, plan, prompt = self.assign('busy')
        self.assertFalse(plan['lens_mode'])
        self.assertNotIn('challenge --candidate', prompt)

    def test_assignment_preserves_user_and_fixed_protocol(self):
        self.receipt()
        _, plan, _ = self.assign('user', user='Check the latest result.')
        self.assertFalse(plan['lens_mode'])
        Path('research-state.yaml').write_text('research_plan:\n  stage: confirmation\n')
        _, plan, _ = self.assign('fixed')
        self.assertFalse(plan['lens_mode'])


if __name__ == '__main__':
    unittest.main()
