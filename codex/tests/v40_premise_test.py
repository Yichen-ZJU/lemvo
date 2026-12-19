"""Check local measurement disagreements and optional transfer in real handoffs."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import v40_experience_handoff_test as base
from v40_lens_experience_test import ev, lens, xp


GOAL = 'Improve binding permutation under slot ambiguity'
PRINCIPLE = 'Extra matching passes can increase latency even when they resolve ambiguous pairs.'
TABLE = [['arm', 'latency', 'acc'], ['local_baseline', 4, 0.58],
         ['local_binding_permutation', 8, 0.61]]


def measured(rows, latency=8):
    for row, value in zip(rows, (4, latency)):
        row.update(metrics=dict(acc=row['metric'], latency=value),
                   metric_directions=dict(latency='minimize'))
    return rows


def query(rows, current=None):
    return xp.context(ev.comparison_view(rows), rows, GOAL, current=current)


def tables(prompt):
    start = prompt.find('[["arm",')
    return [] if start < 0 else json.JSONDecoder().raw_decode(prompt[start:])[0]


class LocalContrast(unittest.TestCase):
    def test_only_a_shared_method_step_can_anchor_a_challenge(self):
        rows = measured(base.pair('local'))
        common = 'Binding uses a common slot index.'
        rows[0]['method'] = common + ' Keep one match.'
        rows[1]['method'] = common + ' Repeat twice.'
        with tempfile.TemporaryDirectory() as root:
            q = query(rows)
            gap = lens.join_contrast(root, q, GOAL)
            self.assertEqual(gap['step'], common)
            text = lens.design_packet('result', {}, {}, {}, GOAL, root=root, choice_gap=gap)[0]
            self.assertEqual(tables(text), TABLE)
            self.assertIn(common, text)
            self.assertNotIn('Repeat twice', text)
            self.assertNotIn('If the first measure', text)
            rows[1]['method'] = 'Binding now ignores slot indices.'
            self.assertFalse(lens.join_contrast(root, query(rows), GOAL)['step'])

    def test_metric_hints_do_not_create_a_terminal_event(self):
        jobs = base.module('job-events')
        row = dict(status='succeeded', run_id='a', job_id='b', metrics=dict(acc=.6),
                   result=dict(exp_id='trial'))
        before = jobs.event_key(row)
        row['result']['metric_directions'] = {'acc':'maximize'}
        self.assertEqual(jobs.event_key(row), before)
        row['metrics']['acc'] = .7
        self.assertNotEqual(jobs.event_key(row), before)

    def test_cost_and_benefit_choose_different_arms(self):
        q = query(measured(base.pair('local')))
        gap = q['contrast']
        self.assertTrue(gap['directed'])
        self.assertEqual(gap['values'], TABLE[1:])
        self.assertEqual(gap['preferred'], dict(latency='local_baseline', acc='local_binding_permutation'))
        with tempfile.TemporaryDirectory() as root:
            choice = lens.join_contrast(root, q, GOAL)
            text, meta = lens.design_packet('result', {}, {}, {}, GOAL, root=root, choice_gap=choice)
            self.assertEqual(tables(text), TABLE)
            self.assertIn(gap['ref'], meta['shown_lens_refs'])
            self.assertIsNone(lens.join_contrast(root, q, GOAL, meta['shown_lens_refs']))
            for stage, view in [('discovery', {}), ('result', dict(outstanding_comparisons=['open']))]:
                text, meta = lens.design_packet(stage, {}, view, {}, GOAL, root=root, choice_gap=choice)
                self.assertNotIn(gap['ref'], meta['shown_lens_refs'])
                self.assertFalse(tables(text))

    def test_improved_or_tied_cost_does_not_disagree(self):
        for cost in (3, 4):
            self.assertIsNone(query(measured(base.pair('local'), cost))['contrast'])

    def test_unknown_directions_require_a_second_ordering(self):
        rows = measured(base.pair('local'))
        for row in rows:
            row.pop('direction')
            row.pop('metric_directions')
        self.assertIsNone(query(rows)['contrast'])
        rows.append(dict(rows[1], exp_id='third', run_id='third', family_id='third',
                         metric=0.62, metrics=dict(acc=0.62, latency=3)))
        gap = query(rows)['contrast']
        self.assertFalse(gap['directed'])
        self.assertFalse(gap['preferred'])
        self.assertCountEqual(gap['values'], TABLE[1:] + [['third', 3, 0.62]])
        self.assertEqual(gap['ref'], query(rows, current=[rows[1]])['contrast']['ref'])
        rows[1]['retracted'] = True
        self.assertIsNone(query(rows)['contrast'])

    def test_old_or_incompatible_pairs_do_not_supply_the_current_contrast(self):
        rows = measured(base.pair('local'))
        fresh = dict(rows[1], exp_id='fresh', run_id='fresh', family_id='fresh',
                     metric=0.62, metrics=dict(acc=0.62, latency=3))
        self.assertIsNone(query(rows + [fresh], current=[fresh])['contrast'])
        for change in (dict(seed=43), dict(split='test'), dict(eval_contract='other'),
                       dict(retracted=True), dict(baseline_exp_id='missing')):
            with self.subTest(change=change):
                candidate = dict(rows[1], **change)
                q = query([rows[0], candidate], current=[candidate])
                self.assertTrue(q is None or q['contrast'] is None)


class PremiseHandoff(unittest.TestCase):
    _mode = base.ExperienceHandoffTest._mode
    _prepare = base.ExperienceHandoffTest._prepare
    _settle = base.ExperienceHandoffTest._settle

    def setUp(self):
        base.ExperienceHandoffTest.setUp(self)
        base.ledger(Path.cwd(), measured(base.pair('local')))

    def test_local_contrast_does_not_require_an_experience_space(self):
        os.environ.pop('LEMVO_EXPERIENCE_SPACE', None)
        td, plan, prompt = self._prepare(1)
        self.assertEqual(tables(prompt), TABLE)
        self.assertNotIn('Local analogy', prompt)
        self.assertFalse(plan.get('lens_experience'))
        self._settle(td)
        self.assertFalse(tables(self._prepare(2)[2]))

    def test_only_approved_explanation_once_for_same_decision(self):
        self.rows[1]['approved_transfer'].update(principle=PRINCIPLE)
        base.ledger(self.source, measured(self.rows))
        self.assertEqual(base.store.build()['active'], 1)
        self._mode('off')
        _, off, plain = self._prepare(1)
        self.assertEqual(tables(plain), TABLE)
        self.assertNotIn(PRINCIPLE, plain)
        self._mode('on')
        td, plan, prompt = self._prepare(2)
        self.assertEqual(plan['research_view']['evidence_id'], off['research_view']['evidence_id'])
        self.assertEqual(tables(prompt), TABLE)
        self.assertEqual(plan['lens_experience']['shown']['role'], 'contrast')
        self.assertEqual(prompt.count(base.WITNESS), 1)
        self.assertNotIn(PRINCIPLE, prompt)
        advice = xp.borrow(Path.cwd(), 'claude', ref=self.card_id[:8])
        self.assertIn(PRINCIPLE, advice)
        self.assertNotIn(base.ACTION, advice)
        self.assertNotIn(base.ACTION, prompt)
        self._settle(td)
        _, _, later = self._prepare(3)
        self.assertNotIn(base.WITNESS, later)
        self.assertNotIn(PRINCIPLE, later)
        self.assertFalse(tables(later))


class ContrastCompatibility(unittest.TestCase):
    @staticmethod
    def card(rows):
        pair = dict(metric='acc', candidate=rows[1]['exp_id'], baseline=rows[0]['exp_id'])
        note = dict(id='n1', condition='Slot ambiguity', action=base.ACTION,
                    operations=['binding permutation'], principle=PRINCIPLE,
                    limit='Dev examples only', pairs=[pair])
        index = base.store._observations(rows, ev)
        return base.store._entry(dict(key='donor'), note, index, ev)[0]

    def test_reference_alias_can_differ_from_display_label(self):
        for field in ('observation_uid', 'run_uid', 'run_id'):
            with self.subTest(field=field):
                ref, trial = measured(base.pair('local'))
                ref[field] = 'source-alias'
                trial.pop('baseline_exp_id')
                trial['baseline_' + field] = ref[field]
                gap = query([ref, trial])['contrast']
                self.assertIsNotNone(gap)
                self.assertEqual(gap['values'], TABLE[1:])

    def test_another_arms_label_cannot_override_the_resolved_reference(self):
        ref, trial = measured(base.pair('local'), latency=3)
        ref.update(observation_uid='obsB', arm_id='reference')
        trial.pop('baseline_exp_id')
        trial.update(baseline_observation_uid='obsB', baseline_arm_id='reference', arm_id='winner')
        other = dict(ref, exp_id='obsB', run_id='obsB', observation_uid='other', arm_id='other',
                     role='candidate', metric=0.55, metrics=dict(acc=0.55, latency=2))
        rows = [ref, trial, other]
        pair = ev.comparison_view(rows)['groups'][0]['paired_comparisons'][0]['per_seed'][0]
        self.assertEqual(pair['ref_id'], ref['exp_id'])
        self.assertIsNone(query(rows, current=[trial])['contrast'])

    def test_reference_arriving_last_completes_the_same_pair(self):
        ref, trial = measured(base.pair('local'))
        receipt = dict(trigger='job-terminal', result=ref)
        delivery = base.wu._delivery_evidence(None, [receipt], ledger_rows=[trial])
        gap = query(delivery['ledger'], current=delivery['rows'])['contrast']
        self.assertIsNotNone(gap)
        self.assertEqual(gap['values'], TABLE[1:])
        self.assertEqual(gap['ref'], query([ref, trial])['contrast']['ref'])

    def test_unrelated_group_cannot_supply_an_explanation_for_this_pair(self):
        rows = measured(base.pair('local'))
        other = dict(exp_id='image_trial', dataset='images', split='dev', method='rotation',
                     metric_name='coverage', direction='maximize', metrics=dict(coverage=0.9))
        q = query(rows + [other], current=[rows[1], other])
        self.assertEqual(q['contrast']['values'], TABLE[1:])
        relevant = self.card(rows)
        unrelated = dict(relevant, id='other', operations=['rotation'], condition='Image rotation',
                         action='Rotate the image', limit='Cropped pictures only',
                         principle='Rotation may cut off the corners.')
        self.assertIsNone(xp.rank([unrelated], q)['combined'])
        self.assertEqual(xp.rank([relevant], q)['combined'], relevant)

    def test_terminal_markers_preserve_metric_directions_without_a_ledger_copy(self):
        jobs = base.module('job-events')
        receipts = []
        with tempfile.TemporaryDirectory() as root:
            for row in measured(base.pair('local')):
                path = Path(root) / (row['run_id'] + '.json')
                path.write_text(json.dumps(row), encoding='utf8')
                marker = jobs.marker(path, dict(run_id=row['run_id']), running=False,
                                     allow_plain_text_sentinel=False)
                self.assertEqual(marker['state'], 'succeeded')
                receipts.append(dict(trigger='job-terminal', run_id=row['run_id'],
                                     result=marker['result'], metrics=marker['metrics']))
            delivery = base.wu._delivery_evidence(None, receipts, ledger_rows=[])
            gap = query(delivery['ledger'], current=delivery['rows'])['contrast']
            self.assertIsNotNone(gap)
            self.assertEqual(gap['values'], TABLE[1:])
            self.assertEqual(gap['preferred'], dict(acc='local_binding_permutation', latency='local_baseline'))

    def test_secondary_metric_outside_display_columns_survives_in_both_paths(self):
        rows = measured(base.pair('local'))
        for row in rows:
            row['metrics'].update(dict(aa=1, ab=2, ac=3, ad=4, ae=5))
        self.assertTrue(self.card(rows).get('opposed'))
        self.assertEqual(query(rows)['contrast']['values'], TABLE[1:])

    def test_retrieval_flag_preserves_preexisting_card_version(self):
        card = self.card(measured(base.pair('local')))
        self.assertTrue(card.get('opposed'))
        # Same approved text and measurements indexed before contrast retrieval.
        self.assertEqual(card['version'], '1731b3cac03a93818b64')

    def test_live_and_indexed_directions_agree_for_supported_row_formats(self):
        for source in ('higher_is_better', 'measurement', 'result'):
            with self.subTest(source=source):
                rows = measured(base.pair('local'))
                for row in rows:
                    if source == 'higher_is_better':
                        row.pop('direction')
                        row['higher_is_better'] = True
                    else:
                        row[source] = {k: row.pop(k) for k in (
                            'metric_name', 'direction', 'metrics', 'metric_directions')}
                self.assertTrue(self.card(rows).get('opposed'))
                self.assertEqual(query(rows)['contrast']['preferred'],
                                 dict(acc=rows[1]['exp_id'], latency=rows[0]['exp_id']))


if __name__ == '__main__':
    unittest.main()
