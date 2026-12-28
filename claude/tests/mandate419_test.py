"""The initial brief, current user amendments and working claims have distinct lifetimes."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import v382_continuity_test as h

w = h.w


class Mandate(unittest.TestCase):
    setUp, prepare, settle = h.Continuity.setUp, h.Continuity.prepare, staticmethod(h.Continuity.settle)

    def test_existing_project_and_worker_reframe(self):
        yaml = Path('research-state.yaml')
        yaml.write_text(yaml.read_text().replace('project:', 'project:\n  contribution_type: method'))
        h.put(w.COMMITMENT_STATE, dict(goal='Latest score', state_version=6,
                                      contribution_state=dict(desired_types=['empirical_finding'])))
        Path('TASK.md').write_text('# Brief\nCreate a transferable method.\n# Notes\nIncidental text.')
        one, _, _ = self.prepare('one')
        task = w.load(one / 'work-unit.json')
        brief = task['original_mandate']
        self.assertEqual(brief['source'], 'TASK.md')
        self.assertIn('transferable method', brief['objective'])
        self.assertNotIn('Incidental', str(brief))
        self.assertEqual(brief['requested_types'], ['method'])
        self.assertEqual(task['project_objective'], 'Improve accuracy on MathVista dev')
        self.assertEqual(task['contribution_state']['desired_types'], ['empirical_finding'])
        Path('TASK.md').write_text('Different working direction.')
        self.settle(one, contribution_update={'desired_types': ['diagnosis'], 'original_mandate': 'reassigned'})
        self.assertEqual(brief, w.load(w.COMMITMENT_STATE)['original_mandate'])
        two, _, _ = self.prepare('two')
        again = w.load(two / 'work-unit.json')
        self.assertEqual(brief, again['original_mandate'])
        self.assertEqual(['diagnosis'], again['contribution_state']['desired_types'])
        row = {'series': [{'scope': ['test'], 'n': 1}], 'evidence_id': 'same'}
        review = h.adv._packet(again, row, [], {'contribution_state': again['contribution_state']})
        self.assertEqual(review['facts']['original_mandate'], brief)
        again.pop('original_mandate')
        self.assertEqual(h.adv._packet(again, row, [])['key'], review['key'])

    def test_launch_preamble_does_not_hide_the_question_or_change_existing_goal_hash(self):
        intro = 'Start using the selected command. ' * 9
        Path('TASK.md').write_text('# Project\n' + intro + '\n## Research\n\nDesign an efficient policy.\n\n'
                                   'One illustrative example.\n## Deployment\nKeep this separate.')
        initial = w._full_project_goal({})
        view = w._mandate_context({}, {}, initial, Path('turns'))
        self.assertEqual(initial, intro.strip())
        self.assertEqual(initial, w._full_project_goal({}))
        self.assertIn('Design an efficient policy.', view['original_mandate']['objective'])
        self.assertNotIn('Keep this separate.', str(view))

    def test_explicit_local_reference_precedes_generic_project_files(self):
        Path('TASK.md').write_text('Reproduce an earlier benchmark.')
        Path('CHARTER.md').write_text('# Background\nPilot.\n## Target\nDesign an allocation policy.')
        fields = {'research_plan.goal_ref':'CHARTER.md#Target'}
        original = w._mandate_context(fields, {}, 'current', Path('turns'))['original_mandate']
        self.assertEqual(original['objective'], w._full_project_goal(fields))
        self.assertEqual(original['objective'], 'Design an allocation policy.')
        fields['research_plan.goal_ref'] = 'CHARTER.md#Missing'
        fallback = w._mandate_context(fields, {}, 'current', Path('turns'))['original_mandate']
        self.assertEqual(fallback['source'], 'TASK.md')

    def test_scoped_amendment_is_separate_and_frozen(self):
        Path('TASK.md').write_text('# Intro\nUnrelated.\n## Target\nFind an explanation.\n## Work\nLater.')
        fields = {'research_plan.goal_ref': 'TASK.md#Target'}
        h.put('.lemvo-instructions.json', {'entries': {
            'a': dict(status='superseded', persistent=True, revision=1, body='Superseded.'),
            'b': dict(status='active', persistent=True, revision=2, body='Focus on costs.'),
            'c': dict(status='active', persistent=True, revision=3, scope='authorization', body='Permissions.')}})
        td = Path('turns')
        view = w._mandate_context(fields, {}, 'current', td)
        self.assertEqual(view['current_guidance'], 'Focus on costs.')
        self.assertEqual(view['original_mandate']['objective'], 'Find an explanation.')
        h.put(td/'instructions.json', dict(active={}))
        self.assertNotIn('current_guidance', w._mandate_context(fields, {}, 'current', td))
        td, _, _ = self.prepare('steer', 'Switch to diagnosis only.\n\n> old instruction')
        self.assertEqual(w.load(td/'work-unit.json')['current_guidance'], 'Switch to diagnosis only.')

    def test_private_text_stays_out_of_queries(self):
        Path('TASK.md').write_text('Compare methods. /home/private/sample C:\\hidden\\path key token=hideMe ' +
                                   'detail ' * 150 + 'Aim for transfer.')
        view = w._mandate_context({}, {}, '', Path('turns'))
        objective = view['original_mandate']['objective']
        self.assertLessEqual(len(objective), 360)
        self.assertNotRegex(objective, 'private|hidden|hideMe')
        self.assertIn('transfer', objective)
        last = dict(status='completed', method_branch='A', next_task=dict(objective='pending checkpoint'))
        ok, external, focus = w._current_lens_cues(last, 'A', None, set(), 'adaptive evidence retention')
        self.assertTrue(ok)
        self.assertEqual(external, '')
        self.assertIn('retention', focus)
        self.assertNotIn('checkpoint', focus)
        self.assertFalse(w._current_lens_cues(last, 'B', None, set(), 'unrelated branch')[0])

    def test_research_events_only(self):
        unit = w._lc.load_sibling(w.__file__, 'research-colleague.py', w._MOD_CACHE)
        context = dict(original_mandate=dict(source='TASK.md', objective='Test a method.'),
                       current_guidance='Compare costs.', total_valid_observations=110)
        with mock.patch.object(unit, 'enabled', return_value=True), mock.patch.dict(
                os.environ, LEMVO_SUPERVISOR_MOCK_JSON=json.dumps(dict(action='CONTINUE'))):
            for name, evidence in (('research', dict(diagnostic_churn_detected=True)),
                                   ('operation', dict(repeated_blocker_armed=True))):
                td = self.root/'turns'/name
                td.mkdir()
                w._run_supervisor_if_needed(td, 'claude', 'probe', '', '', 'experiment', {},
                                            evidence, [], [], h.st, {}, research_context=context)
                packet = w.load(td/'supervisor-packet.json')
                for key, value in context.items():
                    if name == 'research':
                        self.assertEqual(packet[key], value)
                    else:
                        self.assertNotIn(key, packet)


if __name__ == '__main__':
    unittest.main()
