"""Retrieval, policy neutrality and successful presentation history for P1."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

T = Path(__file__).resolve().parents[1]/'skills/research-orchestrator/templates'
sys.path.insert(0, str(T))
import lemvo_common as lc
xp = lc.load_sibling(T/'work-unit.py', 'lens-experience.py')
lens = lc.load_sibling(T/'work-unit.py', 'lemvo-lens.py')
ev = lc.load_sibling(T/'work-unit.py', 'research-evidence.py')


def item(uid='a', version='1'):
    return dict(id=uid, version=version, operations=['binding permutation'],
                condition='A change of presentation breaks syntax invariance.',
                action='Permute identifiers and align outputs with the inverse map.',
                limit='Name dependence changes program semantics.', sign='down',
                evidence='INTERNAL metric loss +0.50', metric='INTERNAL')


def question(method='binding permutation', goal='Translation', note='', **extra):
    row = dict(exp_id='e', status='completed', metric=0.73, split='dev',
               metric_name='precision', method=method, note=note, **extra)
    return xp.context(ev.comparison_view([row]), [row], goal)


class LensTransfer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = dict(mode='on', project='p', cards=[item()], invalidated=[])
        patch = mock.patch.object(xp, '_space', return_value=self.library)
        self.addCleanup(patch.stop)
        patch.start()

    def tip(self, branch='', previous=None):
        return xp.suggest(self.root, 'codex', branch, question(), previous)

    def promote(self, result, trim=False):
        line, info = result
        p = self.root/'prompt.md'
        p.write_text(line[:-1] if trim else line, encoding='utf8')
        xp.confirm(self.root, self.root, dict(info, prompt=p.name, prompt_hash=xp._digest(line)))

    def test_shared_operation_without_topic(self):
        card = xp.rank([item()], question(goal='Protein annotation'))['combined']
        self.assertEqual(card, item())
        self.assertNotIn('INTERNAL', xp.analogy(card))
        self.assertIn(card['limit'], xp.analogy(card))
        self.assertIn(card['action'], xp.analogy(card))

    def test_same_card_supplies_one_reading_and_consumes_one_display(self):
        card = self.library['cards'][0]
        card.update(principle='Undo the transformation before scoring.',
                    comparison='Check whether the reference also depends on presentation.')
        line, info = self.tip()
        self.assertEqual('operation', info['shown']['role'])
        self.assertIn('Local analogy [a]', line)
        self.assertIn(card['principle'], line)
        self.assertIn(card['limit'], line)
        self.assertNotIn(card['action'], line)
        self.assertNotIn(card['comparison'], line)
        self.assertNotIn('cheaper test', line)
        self.assertEqual(line, xp.borrow(self.root, 'codex', 'try binding permutation first'))
        q = question('other', note=card['condition'])
        self.assertFalse(xp.suggest(self.root, 'codex', '', q, previous=info)[0])
        comparison, meta = xp.suggest(self.root, 'codex', '', q)
        self.assertEqual('comparison', meta['shown']['role'])
        self.assertIn(card['comparison'], comparison)
        for private in (card['action'], card['condition'], card['principle'], 'INTERNAL'):
            self.assertNotIn(private, comparison)
        for key in ('principle', 'comparison', 'action', 'limit'):
            self.assertNotIn(card[key], str(meta) + str(info))
        self.promote((comparison, meta))
        self.assertFalse(self.tip()[0])
        self.assertEqual(line, self.tip('other')[0])

    def test_metric_contrast_is_not_an_operation_even_with_a_full_tag(self):
        card = self.library['cards'][0]
        card.update(operations=['evidence availability'])
        q = question('', metrics=dict(precision=0.73, masked=0.33, unmasked=0.73))
        self.assertFalse(q['operations'])
        line, info = xp.suggest(self.root, 'codex', '', q)
        self.assertEqual('comparison', info['shown']['role'])
        self.assertIn(card['limit'], line)
        self.assertNotIn(card['action'], line)
        self.assertNotIn(card['condition'], line)
        self.assertIn(card['action'], xp.borrow(self.root, 'codex', 'evidence availability'))

    def test_partial_or_assembled_tags_never_supply_the_action(self):
        card = self.library['cards'][0]
        card.update(operations=['binding permutation loss'])
        for q in (question('binding permutation', note=card['condition']),
                  question('binding', operations=['permutation loss'], note=card['condition']),
                  question('', purpose='binding permutation loss', note=card['condition'])):
            line, info = xp.suggest(self.root, 'codex', '', q)
            self.assertEqual('comparison', info['shown']['role'])
            self.assertNotIn(card['action'], line)
        self.assertFalse(xp.borrow(self.root, 'codex', 'binding permutation'))
        self.assertFalse(xp.suggest(self.root, 'codex', '', question('binding', goal='permutation loss'))[0])

    def test_direct_step_outranks_a_more_similar_observation(self):
        other = dict(item('b'), operations=['unrelated step'],
                     condition='Large graphs show frequent duplicate nodes and sparse edges.')
        self.library['cards'].append(other)
        line, info = xp.suggest(self.root, 'codex', '', question(note=other['condition']))
        self.assertEqual('b', info['retrieval']['lexical'])
        self.assertEqual('a', info['shown']['id'])
        self.assertEqual('operation', info['shown']['role'])
        self.assertNotIn(other['condition'], line)

    def test_direction_never_equates_larger_loss_with_higher_accuracy(self):
        cards = [dict(item('a'), direction='minimize', sign='up'),
                 dict(item('b'), direction='minimize', sign='down')]
        q = dict(question(), signs={'better'})
        self.assertEqual('b', xp.rank(cards, q)['combined']['id'])
        self.assertIsNone(xp._effect('up', 'unknown'))

    def test_similar_topic_no_operator_no_match(self):
        q = question('render program source', 'Name dependence and syntax invariance')
        self.assertIsNotNone(xp.rank([item()], q)['lexical'])
        self.assertIsNone(xp.rank([item()], q)['combined'])
        self.assertFalse(xp.borrow(self.root, 'codex', 'medical imaging'))
        self.assertIsNone(xp.context(dict(groups=[dict(reference_issues=[{}])]), [], 'test'))

    def test_ambiguous_top_and_no_shadow_consumption(self):
        self.library['cards'].append(dict(item('b'), sign='up'))
        self.assertFalse(self.tip()[0])
        self.library.update(mode='shadow', cards=[item()])
        self.assertFalse(xp.borrow(self.root, 'codex', 'binding permutation'))
        text, meta = self.tip()
        self.assertFalse(text)
        self.assertNotIn('shown', meta)
        self.assertNotIn('identifier', str(meta))
        self.assertEqual(meta['retrieval']['combined'], 'a')
        self.library.update(mode='on')
        self.assertTrue(self.tip()[0])

    def test_current_receipt_not_older_arm_in_same_group(self):
        row = dict(status='completed', metric_name='acc', direction='maximize', split='dev', seed=1)
        ledger = [dict(row, exp_id='b', metric=0.4),
                  dict(row, exp_id='old', method='binding permutation', metric=0.5, baseline_exp_id='b'),
                  dict(row, exp_id='new', method='dropout smoothing', metric=0.6, baseline_exp_id='b')]
        view = ev.comparison_view(ledger, focus_ids={'new'})
        self.assertTrue(any(len(g['rows'])==3 for g in view['groups']))
        q = xp.context(view, ledger, 'translation', current=[ledger[-1]])
        self.assertEqual(q['operations'], {'dropout','smoothing'})
        self.assertIsNone(xp.rank([item()], q)['combined'])

    def test_branch_history_and_versions(self):
        self.promote(self.tip('A'))
        self.assertTrue(self.tip('B')[0])
        self.promote(self.tip('B'))
        self.assertFalse(self.tip('A')[0])
        self.library.update(cards=[item(version='2')])
        correction = self.tip('A')
        self.assertTrue(correction[1]['shown']['correction'])
        self.promote(correction)
        self.assertEqual(self.tip('A')[1]['shown']['version'], '2')
        self.library['project'] = 'another'
        self.library['cards'] = [item()]
        self.assertTrue(self.tip('A')[0])

    def test_trim_recovery_and_revoke(self):
        line, info = self.tip()
        self.promote((line, info), trim=True)
        self.assertEqual(line, self.tip()[0])
        self.library.update(cards=[item(), item('b')])
        self.assertEqual(line, self.tip(previous=info)[0])
        self.assertFalse(xp.suggest(self.root, 'codex', '', question('different operator'), info)[0])
        self.library.update(cards=[item('b')], invalidated=['a'])
        self.assertFalse(self.tip(previous=info)[0])
        self.assertFalse(self.tip(previous={})[0])
        self.assertEqual(self.tip()[1]['shown']['id'], 'b')

    def test_borrow_and_discovery_are_separate(self):
        for stage in ('opening', 'discovery'):
            text, meta = lens.design_packet(stage, {}, {}, {}, 'goal', root=self.root, analogy='SECRET')
            self.assertNotIn('SECRET', text)
        self.assertIn('Permute', xp.borrow(self.root, 'codex', 'binding permutation'))
        self.assertTrue(self.tip()[0])
        with mock.patch.dict(os.environ, {'LEMVO_EXPERIENCE_SPACE':''}), \
                mock.patch.object(lens.runpy,'run_path',side_effect=AssertionError('network client started')), \
                mock.patch('builtins.print') as log:
            lens.main(['borrow','--candidate','binding permutation'])
            log.assert_called_once_with('No applicable local analogy.')


if __name__ == '__main__':
    unittest.main()
