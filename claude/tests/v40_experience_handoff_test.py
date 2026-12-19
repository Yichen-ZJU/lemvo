#!/usr/bin/env python3
"""P1 cross-project analogies through real prepare/settle and a private SQLite index."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


T = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'


def module(name):
    spec = importlib.util.spec_from_file_location('handoff_' + name.replace('-', '_'), str(T / (name + '.py')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wu = module('work-unit')
store = module('experience-store')
lens = module('lemvo-lens')
WITNESS = 'Binding permutation breaks assignment symmetry'
ACTION = 'Rotate slots before pair assignment'
PRIVATE = 'donor-internal-raw-result'


def pair(prefix):
    common = dict(status='completed', split='dev', eval_contract='match-v1', metric_name='acc',
                  direction='maximize', seed=42, n_examples=256, training_budget=120)
    base = prefix + '_baseline'
    trial = prefix + '_binding_permutation'
    return [dict(common, exp_id=base, run_id=base, role='baseline', metric=0.58),
            dict(common, exp_id=trial, run_id=trial, baseline_exp_id=base, metric=0.61,
                 family_id='binding_permutation', method='binding permutation',
                 summary='Measured binding permutation against the paired baseline')]


def ledger(root, rows):
    (root / 'logs').mkdir(parents=True, exist_ok=True)
    (root / 'logs/experiments.jsonl').write_text(
        ''.join(json.dumps(r) + '\n' for r in rows), encoding='utf8')


class ExperienceHandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='lemvo-transfer-')
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.source = root / 'private-donor'
        self.space = root / 'operator.json'
        target = root / 'recipient'
        self.config = dict(mode='on', projects=[
            dict(root=str(self.source), family='source', providers=['claude'], write=True, allow_embedded=True),
            dict(root=str(target), family='target', providers=['claude'], read=True)])
        env = mock.patch.dict(os.environ, dict(
            HOME=str(root), USERPROFILE=str(root), LEMVO_EXPERIENCE_SPACE=str(self.space),
            LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1', LEMVO_COLLEAGUE='off'))
        env.start()
        self.addCleanup(env.stop)
        for key in ('LEMVO_CURRENT_MESSAGE_PATH', 'LEMVO_MESSAGE_KIND', 'LEMVO_PEER_CATALOG_DIR'):
            os.environ.pop(key, None)
        self._mode('on')
        self.rows = pair(PRIVATE)
        self.rows[1]['approved_transfer'] = dict(
            id='transfer', approved=True, operations=['binding permutation'],
            condition=WITNESS,
            action=ACTION, limit='Observed only on paired dev examples')
        ledger(self.source, self.rows)
        ledger(target, pair('local'))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(target))
        Path('.lemvo-mode').write_text('unattended\n', encoding='utf8')
        # CRLF in an embedded source must not invalidate the delivered prompt hash.
        Path('research-state.yaml').write_bytes(
            b'project:\r\n  objective: Improve binding permutation under slot ambiguity\r\n'
            b'research_plan:\r\n  stage: exploration\r\n')
        report = store.build()
        self.assertEqual(report['active'], 1, report)
        self.card_id = report['ids'][0]

    def _mode(self, mode):
        self.config['mode'] = mode
        self.space.write_text(json.dumps(self.config), encoding='utf8')

    def _prepare(self, number, challenge=True):
        td = Path('turns') / ('turn-%04d' % number)
        td.mkdir(parents=True, exist_ok=True)
        src, dst = td / 'input.md', td / 'prompt.md'
        src.write_text('Continue open research.', encoding='utf8')
        wu.prepare(td, src, dst, 'claude', run_pi_arbiter=False)
        plan = wu.load(td / 'context-plan.json', {})
        prompt = dst.read_text(encoding='utf8')
        self.assertEqual(plan['lens_mode'], 'evolution')
        self.assertNotIn(WITNESS, prompt)
        self.assertNotIn(ACTION, prompt)
        if challenge and not plan.get('lens_experience', {}).get('shown'):
            reply = []
            lens.deliver_challenge(Path.cwd(), 'binding permutation for ambiguous slots', td, reply.append)
            prompt += '\n'.join(reply)
            for row in lens.deliveries(td, plan):
                if row.get('experience'):
                    plan = dict(plan, lens_experience=row['experience'])
        for token in (PRIVATE, self.source.name, self.space.name):
            self.assertNotIn(token, prompt)
            self.assertNotIn(token, json.dumps(plan))
        self.assertNotIn(ACTION, json.dumps(plan.get('lens_experience')))
        return td, plan, prompt

    def _settle(self, td, rc=0):
        result = dict(status='completed', summary='Considered local findings.',
                      next_task=dict(kind='ideation', objective='Improve binding permutation'))
        (td / 'work-result.json').write_text(json.dumps(result), encoding='utf8')
        wu.settle(td, rc=rc)

    def test_failed_turn_retries_but_success_consumes_display(self):
        td, plan, prompt = self._prepare(1)
        self.assertEqual(prompt.count('Local analogy'), 1)
        self.assertNotIn(ACTION, prompt)
        self.assertIn(WITNESS, prompt)
        info = plan['lens_experience']
        self.assertEqual(info['mode'], 'on')
        self.assertEqual(info['shown']['id'], self.card_id)
        self.assertTrue(info['shown']['version'])
        self._settle(td, rc=1)
        retry, _, again = self._prepare(2)
        self.assertIn(WITNESS, again)
        self._settle(retry)
        _, after, settled = self._prepare(3)
        self.assertNotIn(WITNESS, settled)
        self.assertNotIn(ACTION, settled)
        self.assertFalse((after.get('lens_experience') or {}).get('shown'))

    def test_failed_explicit_result_or_damaged_metadata_is_not_consumption(self):
        td, plan, prompt = self._prepare(1)
        self.assertNotIn(ACTION, prompt)
        self.assertIn(WITNESS, prompt)
        wu.atomic(td/'work-result.json', dict(status='failed', summary='failed'))
        wu.settle(td, rc=0)
        self.assertFalse(wu.load(td/'work-settlement.json', {}).get('analogy_delivered'))
        td, plan, prompt = self._prepare(2)
        self.assertNotIn(ACTION, prompt)
        self.assertIn(WITNESS, prompt)
        wu.atomic(td/'context-plan.json', dict(plan, lens_experience=['broken']))
        self._settle(td)
        self.assertTrue(wu.load(td/'work-settlement.json', {})['promoted'])
        self.assertIn(WITNESS, self._prepare(3)[2])

    def test_shadow_has_no_prompt_or_evidence_effect(self):
        self._mode('off')
        first, original, plain = self._prepare(0)
        self._mode('shadow')
        td, plan, shadow = self._prepare(1)
        self.assertEqual(shadow, plain.replace(first.name, td.name))
        self.assertEqual(plan['research_view']['evidence_id'], original['research_view']['evidence_id'])
        self.assertEqual(plan['lens_experience']['mode'], 'shadow')
        self.assertEqual(plan['lens_experience']['retrieval']['combined'], self.card_id)
        self.assertFalse(plan['lens_experience'].get('shown'))
        self._settle(td)
        self._mode('on')
        _, _, active = self._prepare(2)
        self.assertIn(WITNESS, active)

    def test_late_recovery_cannot_acknowledge_an_older_display(self):
        older, _, prompt = self._prepare(1)
        self.assertNotIn(ACTION, prompt)
        self.assertIn(WITNESS, prompt)
        self._mode('shadow')
        newer, _, _ = self._prepare(2)
        self._settle(newer)
        self._settle(older)
        self.assertFalse(wu.load(older / 'work-settlement.json', {})['promoted'])
        self._mode('on')
        _, _, active = self._prepare(3)
        self.assertIn(WITNESS, active)

    def test_withdrawn_source_cannot_be_redisplayed_after_failure(self):
        td, _, before = self._prepare(1)
        self.assertIn(WITNESS, before)
        self._settle(td, rc=1)
        self.rows[1]['retracted'] = True
        ledger(self.source, self.rows)
        _, plan, after = self._prepare(2)
        self.assertNotIn('Local analogy', after)
        self.assertNotIn(WITNESS, after)
        self.assertNotIn(ACTION, after)
        self.assertFalse((plan.get('lens_experience') or {}).get('shown'))

    def test_revoke_after_delivery_corrects_once_without_touching_own_measurements(self):
        td, plan, prompt = self._prepare(1)
        self.assertNotIn(ACTION, prompt)
        self.assertIn(WITNESS, prompt)
        self._settle(td)
        store.revoke(self.card_id)
        review, updated, message = self._prepare(2)
        self.assertIn('Local analogy', message)
        self.assertNotIn(WITNESS, message)
        self.assertNotIn(ACTION, message)
        self.assertTrue(updated['lens_experience']['shown']['correction'])
        self.assertEqual(updated['research_view']['evidence_id'], plan['research_view']['evidence_id'])
        self._settle(review)
        _, _, later = self._prepare(3)
        self.assertNotIn('Local analogy', later)


if __name__ == '__main__':
    unittest.main()
