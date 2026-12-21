"""Offline source timing and ordinary work-unit delivery regressions."""
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest import mock

import v40_experience_handoff_test as handoff
import v40_evolution_test as evolution

store, wu = evolution.store, handoff.wu


class OrdinaryNoticeTest(unittest.TestCase):
    _mode = handoff.ExperienceHandoffTest._mode
    _prepare = handoff.ExperienceHandoffTest._prepare
    _settle = handoff.ExperienceHandoffTest._settle

    def setUp(self):
        handoff.ExperienceHandoffTest.setUp(self)
        self.rows[0]['method'] = 'original'
        for i, row in enumerate(self.rows):
            row['effective_config'] = dict(choice=i, seed=row['seed'])
        self.note = self.rows[1]['approved_transfer']
        self.note.update(follow_replications=True, approval_version=2)
        self.first = self.publish()
        td, plan, prompt = self._prepare(1)
        self.assertIn(handoff.WITNESS, prompt)
        self.info = plan['lens_experience']
        self._settle(td)

    def publish(self):
        handoff.ledger(self.source, self.rows)
        self.assertEqual(store.build()['ids'], [self.card_id])
        return store.lookup(Path.cwd(), 'claude')['cards'][0]['version']

    def repeat(self):
        for row in self.rows[:2]:
            copy = dict(row, seed=43, exp_id=row['exp_id'] + '2', run_id=row['run_id'] + '2',
                        effective_config=dict(row['effective_config'], seed=43))
            if copy.pop('approved_transfer', None):
                copy.update(metric=0.4, baseline_exp_id=copy['baseline_exp_id'] + '2')
            self.rows.append(copy)
        return self.publish()

    def history(self):
        return wu.load(Path('.lemvo-lens-history.json'))[self.info['project']]

    def test_update_notice_then_revoke_without_another_challenge(self):
        second = self.repeat()
        failed, _, msg = self._prepare(2, challenge=False)
        self.assertIn('both signs across paired seeds', msg)
        self._settle(failed, rc=1)
        self.assertEqual(self.history()['latest'][self.card_id], self.first)
        updated, _, msg = self._prepare(3, challenge=False)
        self.assertIn('was updated', msg)
        self._settle(updated)
        entry = self.history()
        self.assertEqual(entry['latest'][self.card_id], second)
        self.assertEqual(entry['engine'][self.card_id], 'claude')
        self.assertEqual(entry['shown'][self.info['scope']][self.card_id], [self.first])
        self.assertNotIn('Local analogy', self._prepare(4, challenge=False)[2])
        store.revoke(self.card_id)
        withdrawn, _, msg = self._prepare(5, challenge=False)
        self.assertIn('no longer verified', msg)
        self._settle(withdrawn)
        self._settle(updated)  # recovery of a successful old turn
        self.assertNotIn(self.card_id, self.history()['latest'])
        self.assertNotIn(self.card_id, self.history()['engine'])
        self.assertNotIn('Local analogy', self._prepare(6, challenge=False)[2])

    def test_notice_preserves_display_and_withdrawing_only_a_repeat_is_an_update(self):
        second = self.repeat()
        update, _, _ = self._prepare(2, challenge=False)
        self._settle(update)
        display, _, msg = self._prepare(3)
        self.assertIn(handoff.WITNESS, msg)
        self.assertIn('both signs across paired seeds', msg)
        self._settle(display)
        self.assertIn(second, self.history()['shown'][self.info['scope']][self.card_id])
        self.rows.append(dict(retracts=[self.rows[-1]['exp_id']]))
        self.assertEqual(self.first, self.publish())
        reverted, _, msg = self._prepare(4, challenge=False)
        self.assertIn('was updated', msg)
        self.assertNotIn('no longer verified', msg)
        self._settle(reverted)
        self.assertEqual(self.history()['latest'][self.card_id], self.first)
        self._settle(update)  # same content hash as before, different delivery
        self.assertEqual(self.history()['latest'][self.card_id], self.first)
        self.assertNotIn('Local analogy', self._prepare(5)[2])

    def test_text_only_update_and_old_recovery_cannot_undo_a_newer_notice(self):
        self.note['limit'] = 'Only tested with masked inputs'
        self.publish()
        previous, _, msg = self._prepare(2, challenge=False)
        self.assertIn('was updated', msg)
        self.assertNotIn(self.note['limit'], msg)
        self._settle(previous)
        self.note['limit'] = 'Only tested with one mask'
        latest = self.publish()
        turn, _, _ = self._prepare(3, challenge=False)
        self._settle(turn)
        self._settle(previous)
        self.assertEqual(latest, self.history()['latest'][self.card_id])


class ReplicationTest(unittest.TestCase):
    setUp = evolution.SourceRefreshTest.setUp
    write = evolution.SourceRefreshTest.write
    read = evolution.SourceRefreshTest.read
    sync = evolution.SourceRefreshTest.sync
    track = evolution.SourceRefreshTest.track
    add_pair = evolution.SourceRefreshTest.add_pair

    def test_multiple_approved_pairs_require_one_explicit_recipe(self):
        self.track()
        self.add_pair('2', 2, 0.8)
        self.notes[0]['pairs'].append(dict(candidate='a2', baseline='b2', metric='accuracy'))
        self.notes[0]['approval_version'] = 2
        self.write()
        self.assertFalse(self.sync()['replication_untracked'])
        anchors = self.read()['cards'][0]
        self.assertIn('same sign', anchors['paired_repeats'])
        self.add_pair('3', 3, 0.2)
        self.notes[0]['pairs'].reverse()
        self.write()
        self.assertEqual(self.sync()['active'], 1)
        card = self.read()['cards'][0]
        self.assertIn('both signs', card['paired_repeats'])
        self.assertEqual(anchors['evidence'], card['evidence'])
        self.ledger[3].update(metric=0.4, revision=1)
        self.write()
        self.assertEqual(self.sync()['rejected'], 1)
        self.assertFalse(self.read()['cards'])
        self.notes[0]['approval_version'] = 3
        self.ledger[3]['method'] = 'different'
        self.write()
        self.assertEqual(self.sync()['replication_untracked'], [card['id']])
        self.assertNotIn('paired_repeats', self.read()['cards'][0])

    def test_no_guess_from_config_only_and_stable_arm_ids_are_supported(self):
        self.track()
        self.add_pair('2', 2, 0.2)
        for row in self.ledger:
            row.pop('method')
        self.notes[0]['approval_version'] = 2
        self.write()
        report = self.sync()
        self.assertEqual(report['replication_untracked'], report['ids'])
        self.assertNotIn('paired_repeats', self.read()['cards'][0])
        for row in self.ledger:
            row['arm_id'] = 'control' if row.get('role') else 'variant'
        self.notes[0]['approval_version'] = 3
        self.write()
        self.assertFalse(self.sync()['replication_untracked'])
        self.assertIn('both signs', self.read()['cards'][0]['paired_repeats'])

    def test_filter_before_duplicate_seed_detection_but_after_withdrawals(self):
        self.track()
        initial = self.read()['cards']
        for i, stamp in enumerate(('2099-01-01T00:00:00Z', 'bad', [], False, float('inf'))):
            self.add_pair(str(i), 1, 0.2)
            for row in self.ledger[-2:]:
                row['timestamp'] = stamp
        self.write()
        self.assertEqual(self.sync()['active'], 1)
        self.assertEqual(self.read()['cards'], initial)
        self.ledger.append(dict(retracts=['a'], timestamp='bad'))
        self.write()
        self.assertEqual(self.sync()['active'], 0)

    def test_future_revision_or_supersession_never_revives_the_previous_measurement(self):
        self.track()
        self.ledger[1]['observation_uid'] = 'original'
        self.ledger.append(dict(self.ledger[1], revision=2, recorded_utc='2099-01-01', metric=0.1))
        self.write()
        self.assertEqual(store.build()['active'], 0)
        self.ledger[-1].update(observation_uid='new', exp_id='new', supersedes='original')
        self.write()
        self.assertEqual(store.build()['active'], 0)

    def test_unchanged_source_refreshes_once_per_due_time_at_successful_settlement(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.log.parents[1]))
        runtime = wu._lc.load_sibling(wu.__file__, 'experience-store.py', wu._MOD_CACHE)

        def settle(i, rc=0):
            td = Path('turns/t%d' % i)
            td.mkdir(parents=True)
            wu.atomic(td/'context-plan.json', dict(engine='codex', turn_id=td.name))
            wu.atomic(td/'work-result.json', dict(status='completed', summary='Checked the control'))
            wu.settle(td, rc=rc)

        with mock.patch.object(store.time, 'time', return_value=100) as clock:
            self.track()
            self.add_pair('2', 2, 0.8, timestamp=110, completed_at='1970-01-01T00:02:00Z')
            self.add_pair('3', 3, 0.2, recorded_utc=150)
            self.write()
            self.assertEqual(store.build()['active'], 1)
            # A 4.0.1 cache contains only a bare file stamp. Recompute once.
            with closing(sqlite3.connect(str(self.db))) as db, db:
                db.execute('UPDATE refreshed SET stamp=(SELECT stamp FROM methods LIMIT 1)')
            with mock.patch.object(runtime, '_compile', wraps=runtime._compile) as compile_source:
                settle(1)
                clock.return_value = 119
                settle(2)
                self.assertEqual(compile_source.call_count, 1)
                self.assertNotIn('paired_repeats', self.read()['cards'][0])
                clock.return_value = 120
                settle(3, rc=1)
                self.assertEqual(compile_source.call_count, 1)
                settle(4)
                settle(5)
                self.assertEqual(compile_source.call_count, 2)
                self.assertIn('same sign', self.read()['cards'][0]['paired_repeats'])
                self.assertFalse(self.read(as_of=120)['cards'])
                clock.return_value = 151
                settle(6)
                settle(7)
                self.assertEqual(compile_source.call_count, 3)
                self.assertIn('both signs', self.read()['cards'][0]['paired_repeats'])


if __name__ == '__main__':
    unittest.main()
