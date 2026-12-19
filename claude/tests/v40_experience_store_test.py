"""Experience batches are local and opt-in. Fixtures never read a live ledger."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates/experience-store.py'
spec = importlib.util.spec_from_file_location('experience_store', str(SCRIPT))
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)


def put(path, obj):
    path.write_text(json.dumps(obj), encoding='utf8')


class ExperienceStoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        source = folder / 'source'
        self.target = folder / 'target'
        self.target.mkdir()
        (source / 'logs').mkdir(parents=True)
        self.file = folder / 'annotations.json'
        self.space = folder / 'operator.json'
        self.db = self.space.with_suffix('.sqlite3')
        self.log = source / 'logs/experiments.jsonl'
        self.writer = dict(root=str(source), family='before', providers=['codex'],
                           write=True, annotations=str(self.file))
        self.reader = dict(root=str(self.target), family='after', providers=['codex'], read=True)
        self.cfg = dict(mode='shadow', projects=[self.writer, self.reader])
        self.notes = [dict(id='calibrate', approved=True, condition='Uncertain binary decisions',
                           action='Compare masked signals against a calibrated null',
                           limit='Only for reversible masks', operations=['calibration', 'masking'],
                           pairs=[dict(candidate='a', baseline='b', metric='accuracy')])]
        self.ledger = [
            dict(exp_id='b', metric=0.5, role='baseline', notes='SECRET_RAW_PATH'),
            dict(exp_id='a', metric=0.7, baseline_exp_id='b')]
        for row in self.ledger:
            row.update(metric_name='accuracy', status='completed', split='dev',
                       dataset='private_dataset', seed=1, direction='maximize')
        env = patch.dict(os.environ, LEMVO_EXPERIENCE_SPACE=str(self.space))
        env.start()
        self.addCleanup(env.stop)
        self.write()

    def write(self):
        put(self.file, self.notes)
        put(self.space, self.cfg)
        self.log.write_text(''.join(json.dumps(r) + '\n' for r in self.ledger), encoding='utf8')

    def read(self, **kw):
        return store.lookup(self.target, 'codex', **kw)

    def test_opt_in_and_private_projection(self):
        self.assertIsNone(self.read())
        self.assertFalse(self.db.exists())
        result = store.build()
        self.assertEqual(1, result['active'], result)
        response = self.read()
        self.assertEqual('shadow', response['mode'])
        first = response['cards'][0]
        self.assertEqual(first['id'], result['ids'][0])
        self.assertEqual(('up', 'maximize'), (first['sign'], first['direction']))
        self.assertIn('+0.2', first['evidence'])
        self.assertEqual(result, store.build())
        self.assertEqual(response, self.read())
        self.assertFalse(list(self.target.iterdir()))
        for s in ('private_dataset', 'SECRET_RAW_PATH', self.target.parent.name, 'calibrate"'):
            self.assertNotIn(s.encode('utf8'), self.db.read_bytes())
        self.assertIsNone(store.lookup(self.target, 'claude'))
        self.assertIsNone(store.lookup(self.log.parents[1], 'codex'))
        self.writer['providers'] = ['claude']
        put(self.space, self.cfg)
        self.assertFalse(self.read()['cards'])
        self.assertFalse(self.read()['invalidated'])
        self.cfg['mode'] = 'off'
        put(self.space, self.cfg)
        self.assertIsNone(self.read())
        with patch.dict(os.environ, LEMVO_EXPERIENCE_SPACE=''):
            self.assertIsNone(self.read())

    def test_same_family_and_cloned_project_excluded(self):
        store.build()
        self.reader['family'] = 'before'
        put(self.space, self.cfg)
        self.assertFalse(self.read()['cards'])
        self.reader['family'] = 'after'
        put(self.space, self.cfg)
        put(self.log.parents[1] / '.lemvo-project-id.json', dict(project_uid='parent'))
        put(self.target / '.lemvo-project-id.json', dict(project_uid='child', parent_project_uid='parent'))
        store.build()
        self.assertFalse(self.read()['cards'])

    def test_optional_readings_are_reviewed_and_versioned_only_when_present(self):
        store.build()
        legacy = self.read()['cards'][0]
        self.assertFalse({'principle', 'comparison'} & legacy.keys())
        note = self.notes[0]
        previous = legacy
        for field, text in [('principle', 'Remove the reversible component before deciding.'),
                            ('comparison', 'Check the same inputs after a null correction alone.')]:
            note[field] = text
            self.write()
            self.assertEqual(1, store.build()['active'])
            card = self.read()['cards'][0]
            self.assertEqual(text, card[field])
            self.assertEqual(legacy['id'], card['id'])
            self.assertNotEqual(previous['version'], card['version'])
            previous = card
        for field in ('principle', 'comparison'):
            approved = note.pop(field)
            for invalid in ('private/source.txt', ['unchecked'], 'x' * 301):
                with self.subTest(field=field, invalid=invalid):
                    note[field] = invalid
                    self.write()
                    self.assertEqual(1, store.build()['rejected'])
                    self.assertFalse(self.read()['cards'])
            note[field] = approved
        del note['principle'], note['comparison']
        self.write()
        store.build()
        self.assertEqual(legacy, self.read()['cards'][0])

    def test_ledger_only_uid_excludes_copied_source_and_unapproved_duplicate(self):
        for row in self.ledger:
            row['project_uid'] = 'same-original'
        self.write()
        put(self.target / '.lemvo-project-id.json', dict(project_uid='same-original'))
        self.assertEqual(1, store.build()['active'])
        self.assertEqual([], self.read()['cards'])
        self.notes.append(dict(self.notes[0], approved=False))
        self.write()
        self.assertEqual(0, store.build()['active'])

    def test_expiry_and_strict_availability(self):
        self.cfg['ttl_seconds'] = 20
        put(self.space, self.cfg)
        with patch.object(store.time, 'time', return_value=1000):
            store.build()
        with patch.object(store.time, 'time', return_value=1010):
            self.assertFalse(self.read(as_of=1000)['cards'])
            self.assertTrue(self.read(as_of='1970-01-01T00:16:41Z')['cards'])
            store.build()
            self.assertTrue(self.read(as_of=1001)['cards'])
        with patch.object(store.time, 'time', return_value=1030):
            self.assertFalse(self.read()['cards'])

    def test_source_times_and_reactivation_cannot_backdate(self):
        self.ledger[0]['recorded_utc'] = '1970-01-01T00:00:02Z'
        self.ledger[1]['timestamp'] = '1970-01-01T00:00:03.500+00:00'
        self.cfg['mode'] = 'on'
        self.write()
        with patch.object(store.time, 'time', return_value=3):
            self.assertEqual(0, store.build()['active'])
        with patch.object(store.time, 'time', return_value=4):
            self.assertEqual(1, store.build()['active'])
            self.assertEqual('on', self.read()['mode'])
            self.notes[0]['approved'] = False
            self.write()
            self.assertEqual(0, store.build()['active'])
        with patch.object(store.time, 'time', return_value=9):
            self.notes[0]['approved'] = True
            self.write()
            self.assertEqual(1, store.build()['active'])
            self.assertFalse(self.read(as_of=8)['cards'])

    def test_old_unlinked_comparison_needs_explicit_approved_mapping(self):
        self.ledger[1].pop('baseline_exp_id')
        self.write()
        self.assertEqual(1, store.build()['active'])
        self.ledger[1]['comparison_group'] = 'different_budget'
        self.write()
        self.assertEqual(0, store.build()['active'])

    def test_correction_needs_new_approval_and_withdrawal_persists(self):
        store.build()
        old = self.read()['cards'][0]
        self.ledger[1].update(metric=0.2, revision=1)
        self.write()
        self.assertEqual([old['id']], self.read()['invalidated'])
        self.assertEqual(0, store.build()['active'])
        self.notes[0]['approval_version'] = 2
        self.write()
        store.build()
        new = self.read()['cards'][0]
        self.assertEqual(old['id'], new['id'])
        self.assertNotEqual(old['version'], new['version'])
        self.assertEqual('down', new['sign'])
        store.revoke(old['id'])
        self.assertFalse(self.read()['cards'])
        self.assertEqual(0, store.build()['active'])

    def test_unsafe_unapproved_missing_and_ambiguous(self):
        for field, value in [('approved', False), ('action', 'read /home/private/log'),
                             ('condition', 'run https://private'), ('limit', ''),
                             ('action', 'using path=/home/private/report.json'),
                             ('action', 'Read (/home/user/project/secret)'),
                             ('action', 'See logs/private/raw.json'), ('limit', '../private/report.json'),
                             ('operations', [r'C:\private\path'])]:
            with self.subTest(field=field):
                prior = self.notes[0][field]
                self.notes[0][field] = value
                self.write()
                self.assertEqual(0, store.build()['active'])
                self.notes[0][field] = prior
        self.notes.append(self.notes[0])
        self.write()
        self.assertEqual(0, store.build()['active'])

    def test_retracted_cross_scope_and_invalid_rows_excluded(self):
        for change in [dict(split='train'), dict(seed=2), dict(status='running'),
                       dict(status='failed'), dict(retracted=True), dict(metric=None),
                       dict(baseline_exp_id='b2'), dict(metric_name='latency')]:
            with self.subTest(change=change):
                original = self.ledger[1]
                self.ledger[1] = dict(original, **change)
                self.write()
                self.assertEqual(0, store.build()['active'])
                self.ledger[1] = original
        self.ledger.append(dict(retracts=['b']))
        self.write()
        self.assertEqual(0, store.build()['active'])

    def test_shared_reference_and_counterevidence(self):
        self.ledger.append(dict(self.ledger[1], exp_id='c', metric=0.3))
        for row in self.ledger:
            row.pop('seed')
        self.notes[0]['pairs'].append(dict(candidate='c', baseline='b', metric='accuracy'))
        self.write()
        store.build()
        card = self.read()['cards'][0]
        self.assertEqual('mixed', card['sign'])
        self.assertIn('2 vs 1 ref', card['evidence'])
        self.notes[0]['pairs'].reverse()
        self.write()
        store.build()
        self.assertEqual(card, self.read()['cards'][0])

    def test_embedded_approval_requires_separate_source_consent(self):
        self.ledger[1]['approved_transfer'] = self.notes.pop()
        self.write()
        self.assertEqual(0, store.build()['active'])
        self.writer.update(allow_embedded=True)
        self.write()
        self.assertEqual(1, store.build()['active'])
        self.log.write_text('{', encoding='utf8')
        self.assertFalse(self.read()['cards'])
        self.assertEqual(1, store.build()['unavailable'])
        self.assertFalse(self.read()['cards'])

    def test_offline_cli(self):
        def invoke(*args):
            return json.loads(subprocess.check_output(
                [sys.executable, '-B', str(SCRIPT)] + list(args) + ['--space', str(self.space)]))
        key = invoke('build')['ids'][0]
        self.assertEqual({'revoked': key}, invoke('revoke', key))
        self.assertFalse(self.read()['cards'])


if __name__ == '__main__':
    unittest.main()
