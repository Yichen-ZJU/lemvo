"""Draft-keyed local lookup with a filtered CLI environment, no provider or network."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates/lemvo-lens.py'
lens = runpy.run_path(str(SCRIPT))
WRAPPER = ("import sys,runpy; sys.argv=sys.argv[1:]; "
           "runpy.run_path(sys.argv[0],run_name='__main__')")


class LocalChallenge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.td = self.root / 'turns' / 'demo'
        self.td.mkdir(parents=True)
        self.plan = dict(turn_id='demo', engine='claude', branch='A',
                         lens_frame={'goal': ['dispatch']})
        (self.td/'context-plan.json').write_text(json.dumps(self.plan), encoding='utf8')
        self.lit = self.root / 'literature'
        self.lit.mkdir()
        self.pid = '2501.01010'

    def survey(self, abstract='Reservoir sampling preserves records across delayed arrivals.'):
        papers = [dict(title='Other methods of dispatch', paper_id='2501.00001'),
                  dict(title='Reservoir sampling', paper_id=self.pid, abstract=abstract,
                       url='https://invalid.example/not-a-source')]
        (self.lit/'survey.json').write_text(json.dumps(dict(schema='lemvo-survey-v1',
            queries=['secret-query'], papers=papers, focus=['2501.00001'])), encoding='utf8')

    def ask(self, wrapped=True, prelude=''):
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('LEMVO_', 'PYTHONPATH'))}
        env.update(PYTHONIOENCODING='utf8', HOME=str(self.root), USERPROFILE=str(self.root))
        args = [sys.executable, '-B']
        if wrapped:
            args += ['-c', prelude + WRAPPER]
        proc = subprocess.run(args + [str(SCRIPT), 'challenge', '--candidate', '-',
                              '--turn-dir', 'turns/demo'], cwd=str(self.root), env=env,
                              input=b'private-draft reservoir sampling', timeout=30,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return proc.returncode, proc.stdout.decode('utf8'), proc.stderr.decode('utf8')

    def status(self):
        return lens['lookup_status'](self.td, self.plan)

    def test_wrapped_survey_recovery_is_local_and_displayed_once(self):
        self.survey()
        (self.root/'lemvo_common.py').write_text("raise RuntimeError('wrong directory')", encoding='utf8')
        rc, answer, err = self.ask()
        self.assertEqual(rc, 0, err)
        self.assertIn('Survey lead only', answer)
        self.assertIn('delayed arrivals', answer)
        self.assertIn('arXiv:' + self.pid, answer)
        self.assertNotIn('Mechanism lead', answer)
        self.assertNotIn('invalid.example', answer)
        self.assertEqual(self.status()['status'], 'shown')
        self.assertFalse(lens['lookup_status'](self.td, dict(self.plan, branch='other')))
        receipts = lens['deliveries'](self.td, self.plan)
        self.assertEqual([row['lens_refs'] for row in receipts], [['arXiv:' + self.pid]])
        for secret in ('private-draft', 'secret-query', 'delayed arrivals'):
            self.assertNotIn(secret, json.dumps([receipts, self.status()]))
        rc, next_answer, err = self.ask(False)
        self.assertEqual(rc, 0, err)
        self.assertIn('No new local comparison', next_answer)
        self.assertEqual(self.status()['status'], 'empty')
        self.assertEqual(receipts, lens['deliveries'](self.td, self.plan))

    def test_local_lookup_errors_are_visible_and_do_not_acknowledge_a_lead(self):
        self.survey()
        disabled = "import sys; sys.modules['lemvo_common']=None; "
        rc, answer, err = self.ask(prelude=disabled)
        self.assertNotEqual(rc, 0)
        self.assertIn('LENS_CHALLENGE_ERROR ModuleNotFoundError', err)
        self.assertNotIn('private-draft', answer + err)
        self.assertEqual(self.status(), dict(status='error', reason='ModuleNotFoundError'))
        self.assertFalse(lens['deliveries'](self.td, self.plan))
        self.assertIn('Survey lead only', self.ask()[1])
        self.assertEqual(self.status()['status'], 'shown')

    def test_bad_survey_is_not_a_clean_miss(self):
        (self.lit/'survey.json').write_text('{"papers":[', encoding='utf8')
        rc, answer, err = self.ask()
        self.assertNotEqual(rc, 0)
        self.assertIn('LENS_CHALLENGE_ERROR', err)
        self.assertNotIn('No new local comparison', answer)
        self.assertEqual(self.status()['status'], 'error')
        self.assertFalse(lens['deliveries'](self.td, self.plan))

    def test_survey_title_and_attributed_overview_never_claim_a_measured_method(self):
        self.survey('')
        with mock.patch('socket.socket.connect', side_effect=AssertionError('outbound traffic')):
            get = lambda draft: lens['challenge_packet'](self.root, draft, {})[0]
            self.assertFalse(get('stability of numerical differentiation'))
            title = get('reservoir sampling')
            self.assertIn('Survey lead only', title)
            self.assertIn('title only', title)
            self.assertNotIn('abstract', title)
            self.assertNotIn('Mechanism lead', title)
            closest = self.lit/'closest'
            closest.mkdir()
            path = closest/(self.pid+'-overview.md')
            text = ('<!-- paper_id=%s source=alphaxiv-overview-md total_chars=55 truncated=false -->\n'
                    'Source: test\n\nReservoir sampling uses an eviction probability per arrival.')
            path.write_text(text % '2501.00001', encoding='utf8')
            self.assertNotIn('eviction probability', get('reservoir sampling'))
            path.write_text(text % self.pid, encoding='utf8')
            answer = get('reservoir sampling')
            self.assertIn('"overview":', answer)
            self.assertIn('eviction probability', answer)
            self.assertNotIn('Paper excerpt', answer)
            self.assertFalse(self.status())

    def test_scout_card_precedes_survey_and_settled_turn_is_read_only(self):
        self.survey()
        (self.lit/'scout-random.md').write_text(
            '## 2. Cards\nPAPER CARD [a]\nMechanism: Replace reservoir entries by timestamp.\n',
            encoding='utf8')
        rc, first, err = self.ask()
        self.assertEqual(rc, 0, err)
        self.assertIn('Mechanism lead', first)
        self.assertNotIn('Survey lead only', first)
        (self.td/'work-settlement.json').write_text('{}', encoding='utf8')
        before = {f.name: f.read_bytes() for f in self.td.iterdir()}
        self.assertNotIn('Survey lead only', self.ask()[1])
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.td.iterdir()})


if __name__ == '__main__':
    unittest.main()
