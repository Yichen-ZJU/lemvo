#!/usr/bin/env python3
"""Local draft -> optional challenge -> ordinary promotion. No model or network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock
import unittest

import v40_experience_handoff_test as base
from v40_method_fusion_test import PEER
from v40_lens_experience_test import xp, ev
from v40_premise_test import measured
from v40_experience_handoff_test import wu, store, lens, ACTION, WITNESS


class CandidateFirst(unittest.TestCase):
    setUp = base.ExperienceHandoffTest.setUp
    _mode = base.ExperienceHandoffTest._mode
    _prepare = base.ExperienceHandoffTest._prepare
    _settle = base.ExperienceHandoffTest._settle

    def open_turn(self, n=1):
        return self._prepare(n, challenge=False)

    def test_no_external_material_or_forced_lookup_on_initial_dispatch(self):
        path = Path('literature/peer-method.json')
        wu.atomic(path, PEER)
        with mock.patch.object(lens, '_method_lead', side_effect=AssertionError('premature lookup')), \
             mock.patch('socket.socket.connect', side_effect=AssertionError('outbound connection')):
            td, plan, prompt = self.open_turn()
        self.assertIn('challenge --candidate', prompt)
        self.assertNotIn(PEER['mechanism'], prompt)
        self.assertNotIn(PEER['title'], prompt)
        self.assertNotIn(ACTION, prompt)
        self.assertNotIn('shown', plan['lens_experience'])
        self.assertFalse(plan.get('presented_peer_refs'))
        self._settle(td)
        self.assertNotIn('lens_displays', wu.load(td/'work-settlement.json'))
        self.assertFalse(Path(xp._HISTORY).exists())
        later, _, _ = self.open_turn(2)
        self.assertIn(WITNESS, lens.deliver_challenge('.', 'binding permutation', later))

    def test_actual_cli_then_success_and_idempotent_recovery(self):
        wu.atomic(Path('literature/peer-method.json'), PEER)
        td, plan, prompt = self.open_turn()
        env = dict(os.environ, LEMVO_TURN_DIR=str(td), LEMVO_TURN_ID=td.name,
                   LEMVO_ENGINE_TAG='codex', PYTHONIOENCODING='utf-8')
        # The actual engine of the work unit governs permissions, never the shell caller.
        command = [sys.executable, str(base.T/'lemvo-lens.py'), 'challenge', '--candidate', '-']
        def ask():
            return subprocess.check_output(command, input=b'private-draft binding permutation\n', env=env).decode('utf8')
        first = ask()
        self.assertNotIn(ACTION, first)
        self.assertIn(WITNESS, first)
        self.assertIn(PEER['mechanism'], first)
        neither = ask()
        self.assertNotIn(WITNESS, neither)
        self.assertNotIn(PEER['mechanism'], neither)
        receipts = lens.deliveries(td, plan)
        self.assertEqual(1, len(receipts))
        for text in ('private-draft', base.PRIVATE, WITNESS, ACTION, self.source.name, self.space.name):
            self.assertNotIn(text, json.dumps(receipts))
        self.assertEqual(plan, wu.load(td/'context-plan.json'))
        self.assertFalse(Path(xp._HISTORY).exists())
        self._settle(td)
        hist = Path(xp._HISTORY)
        data = hist.read_bytes()
        self.assertIn(self.card_id, data.decode('utf8'))
        hist.unlink()
        wu.settle(td)
        self.assertEqual(hist.read_bytes(), data)
        self.assertNotIn(WITNESS, ask())

    def test_shell_with_filtered_environment_and_stale_turn_hint(self):
        td, plan, prompt = self.open_turn()
        self.assertIn('--turn-dir turns/' + td.name, prompt)
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        env.pop('LEMVO_ENGINE_TAG', None)
        command = [sys.executable, str(base.T/'lemvo-lens.py'), 'challenge',
                   '--candidate', 'binding permutation', '--turn-dir', str(td)]
        env['LEMVO_TURN_DIR'] = 'turns/stale'
        self.assertNotIn(WITNESS, subprocess.check_output(command, env=env).decode('utf8'))
        self.assertFalse(lens.deliveries(td, plan))
        del env['LEMVO_TURN_DIR']
        self.assertIn(WITNESS, subprocess.check_output(command, env=env).decode('utf8'))
        self.assertEqual(len(lens.deliveries(td, plan)), 1)
        self.assertIn(ACTION, xp.borrow('.', 'claude', ref=self.card_id[:8]))
        self.assertFalse(xp.borrow('.', 'codex', ref=self.card_id[:8]))
        store.revoke(self.card_id)
        self.assertFalse(xp.borrow('.', 'claude', ref=self.card_id[:8]))

    def test_broken_or_moved_display_does_not_acknowledge_experience(self):
        td, plan, _ = self.open_turn()
        with self.assertRaises(OSError):
            lens.deliver_challenge('.', 'binding permutation', td,
                                   lambda s: (_ for _ in ()).throw(OSError('broken pipe')))
        self.assertFalse(lens.deliveries(td, plan))
        self.assertIn(WITNESS, lens.deliver_challenge('.', 'binding permutation', td, lambda _: None))
        file, = td.glob('lens-display-*.json')
        self.assertFalse(lens.deliveries(td, dict(plan, branch='unrelated')))
        newer, new_plan, _ = self.open_turn(2)
        (newer/file.name).write_bytes(file.read_bytes())
        self.assertFalse(lens.deliveries(newer, new_plan))
        file.write_text('{}')
        self._settle(td)
        self.assertFalse(Path(xp._HISTORY).exists())
        self.assertIn(WITNESS, lens.deliver_challenge('.', 'binding permutation', newer))

    def test_one_command_distinguishes_two_candidates_for_one_goal(self):
        for op in ('reservoir', 'histogram'):
            wu.atomic(Path('literature/peer-'+op+'.json'),
                      dict(PEER, title='Ambiguous binding permutation via '+op,
                           mechanism='Resolve ties with '+op))
        td, plan, _ = self.open_turn()
        def lookup(op):
            with mock.patch('socket.socket.connect', side_effect=AssertionError('network')):
                return lens.deliver_challenge('.', 'Use '+op+' for ambiguous binding', td)
        self.assertIn('with histogram', lookup('histogram'))
        self.assertIn('with reservoir', lookup('reservoir'))
        self.assertFalse(lens.deliveries(td, plan))
        with self.assertRaises(ValueError):
            lens.challenge_packet('.', ' ', plan['lens_frame'])
        self.assertEqual('', lens.deliver_challenge('.', 'binding', self.source))

    def test_revocation_still_reaches_previous_receiver_without_write_access(self):
        td, _, _ = self._prepare(1)
        self._settle(td)
        store.revoke(self.card_id)
        self.config['projects'][0]['write'] = False
        self._mode('on')
        td, plan, warning = self.open_turn(2)
        self.assertEqual(1, warning.count('no longer verified'))
        self.assertNotIn(ACTION, warning)
        self.assertNotIn('no longer verified', lens.deliver_challenge('.', 'binding permutation', td))
        self._settle(td)
        self.assertNotIn('no longer verified', self.open_turn(3)[2])

    def test_archived_source_disappears_without_rebuild(self):
        td, _, _ = self._prepare(1)
        self._settle(td)
        (self.source/'logs/experiments.jsonl').unlink()
        self.assertIn('no longer verified', self.open_turn(2)[2])

    def test_unpaired_difference_can_inform_design_but_never_becomes_a_pair(self):
        rows = measured(base.pair('test'))
        rows[0].pop('seed')
        view = ev.comparison_view(rows)
        gap = xp.context(view,rows,'',current=rows[1:])['contrast']
        self.assertTrue(gap['unpaired'])
        self.assertIn('unpaired',lens._choice_gap(gap))
        self.assertFalse(view['groups'][0]['paired_comparisons'])
        self.rows[0].pop('seed')
        self.rows[1]['approved_transfer']['approval_version'] = 2
        base.ledger(self.source,self.rows)
        self.assertEqual(store.build()['active'],1)
        card, = store.lookup('.', 'claude')['cards']
        self.assertIn('unpaired',xp.analogy(card))
        self.rows[0]['seed'] = 9
        self.rows[1]['approved_transfer']['approval_version'] = 3
        base.ledger(self.source,self.rows)
        self.assertEqual(store.build()['active'],0)

    def test_bad_link_does_not_hide_a_different_comparison(self):
        rows = measured(base.pair('test'))
        bad = dict(rows[1],run_id='bad',exp_id='bad',baseline_exp_id='missing',
                   family_id='other',method='ignore-this-step')
        rows.append(bad)
        q = xp.context(ev.comparison_view(rows),rows,'',current=rows[1:])
        self.assertTrue(q['contrast'])
        self.assertNotIn('ignore',q['operations'])
        q = xp.context(ev.comparison_view(rows),rows,'',current=[bad])
        self.assertIsNone(q['contrast'])

    def test_historical_configuration_is_a_local_clue_not_proof_of_an_operation(self):
        rows = base.pair('test')
        rows[1].pop('method')
        rows[1].update(effective_config={'bucket_policy':'binding_permutation','file':'/tmp/not-a-term'},
                       family_id='historical')
        q = xp.context(ev.comparison_view(rows),rows,'',current=rows[1:])
        self.assertIn('bucket',q['clues'])
        self.assertNotIn('tmp',q['clues'])
        self.assertFalse(q['operations'])
        self.assertNotIn(ACTION, xp.suggest('.', 'claude', 'branch', q)[0])

    def test_confirmation_conflicts_visible_without_idea_detour(self):
        Path('research-state.yaml').write_text('project:\n  objective: Confirm method\nresearch_plan:\n  stage: confirmation\n')
        one, two = base.pair('test')
        two.update(observation_uid='conflicted', revision=1)
        base.ledger(Path('.'),[one,two,dict(two,metric=.94)])
        wu.atomic(Path('.lemvo-receipts/r1.json'),dict(event_key='c'*64,run_id=one['run_id'],status='succeeded',
                                                      trigger='job-terminal',consumed=False,result=[one]))
        td=Path('turns/c')
        wu.atomic(td/'input.md','Confirm results.')
        with mock.patch.dict(os.environ,dict(LEMVO_TURN_DIR=str(td),LEMVO_TURN_ID=td.name,LEMVO_MESSAGE_KIND='runtime')):
            plan=wu.prepare(td,td/'input.md',td/'prompt.md','claude',run_pi_arbiter=False)
        prompt=(td/'prompt.md').read_text(encoding='utf8')
        self.assertIn('Conflicting observation versions',prompt)
        self.assertIn('conflicted',prompt)
        self.assertNotIn('lens_frame',plan)
        self.assertNotIn('challenge --candidate',prompt)


class LocalInputs(unittest.TestCase):
    def test_active_direction_scope(self):
        row=dict(status='completed',next_task=dict(expected_evidence='local forecast'))
        self.assertEqual(wu._lens_prediction(row,'x',set(),'D2'),'')
        row.update(lens_direction_id='D1')
        self.assertEqual(wu._lens_prediction(row,'x',set(),'D2'),'')
        self.assertEqual(wu._lens_prediction(row,'x',set(),'D1'),'local forecast')

    def test_reuse_limits_and_timezone(self):
        for text in ('sighted_pass@k','recall@10','precision/recall','p < 0.05; keep the scope'):
            self.assertEqual(store._text(text,80),text)
        for text in ('secret@example.org','/private/foo','foo/bar.py','<action>',r'C:\tmp\foo'):
            with self.assertRaises(ValueError):
                store._text(text,80)
        self.assertEqual(store._utc('2026-12-19T20:00:00+08:00'),store._utc('2026-12-19T12:00:00Z'))
        self.assertEqual(store._utc('2026-12-19'),store._utc('2026-12-19T00:00:00Z'))

    def test_empty_parent_and_adjacent_section(self):
        paper=base.module('paper-search')
        content='# Introduction\nIntro\n## 3 Method\n### 3.1 Encoder\nFirst mechanism.\n### 3.2 Loss\nAnother mechanism with details.\n## Results\nHidden result.'
        with mock.patch.object(paper,'_fetch_full',return_value=(content,'arxiv-html',[])):
            note=paper.read_paper('2309.00140',mode='full',section='Method')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'paper.md'
            path.write_text(paper.format_read_markdown(note),encoding='utf8')
            method=base.module('lemvo-peers')._method_note(path)[0]
            self.assertIn('3.2 Loss',method['locator'])
            self.assertIn('Another mechanism',method['mechanism'])
            self.assertNotIn('Hidden result',str(method))

    def test_incidental_word_in_a_candidate_does_not_beat_the_common_operation(self):
        q=dict(goal={'precision'},signals={'budget'},operations={'budget','cache','slot','release','mirror'},
               candidate={'preserve','slot','mirror'},common_step={'slot','release'},
               contrast=dict(axis='budget',target='precision'))
        card=dict(id='one',condition='budget',action='adjust the read',principle='limit overhead',
                  operations=['slot allocation'],opposed=True)
        other=dict(card,id='two',operations=['mirror filter'],principle='mirror use')
        self.assertEqual(xp.rank([other,card],q)['combined']['id'],'one')


if __name__=='__main__':
    unittest.main()
