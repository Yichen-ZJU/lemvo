"""Managed dispatch and an optional independent interpretation."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import lemvo_v371_handoff_test as harness

w = harness.w
brief = harness.module('research-brief')
peer = harness.module('research-colleague')


class Dispatch(unittest.TestCase):
    state = harness.Dispatch.state
    render = harness.Dispatch.render

    def setUp(self):
        harness.Dispatch.setUp(self)
        os.environ.update(LEMVO_MANAGED_ROOT=os.getcwd(), LEMVO_TURN_ID=self.t.name,
                          LEMVO_TURN_DIR=str(self.t), LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1',
                          LEMVO_QUOTA_DIR=os.path.join(os.getcwd(), 'quota'),
                          LEMVO_COLLEAGUE='off', LEMVO_QUOTA_PROBE='0')
        Path('CHARTER.md').write_text('Only use the approved project directory.')
        Path('findings.md').write_text('long background text ' * 500)

    def test_managed_projection(self):
        plan, prompt = self.render()
        self.assertTrue(plan['auto_brief'])
        self.assertEqual(plan['dispatch_style'], 'compact')
        self.assertNotIn('long background text', prompt)
        for txt in ('findings.md', 'read results', 'unique_marker_92',
                    'Only use the approved project directory', 'RESEARCH BRIEF'):
            self.assertIn(txt, prompt)
        self.assertNotIn('colleague_packet', plan)
        self.assertEqual(plan['claude_profile'], 'standard')

    def test_provider_switch_keeps_evidence_but_not_old_chat(self):
        Path('.autoloop-session-id').write_text('prior-provider')
        with mock.patch.dict(os.environ, LEMVO_SESSION_ROUTE='other-route'):
            plan, prompt = self.render()
        self.assertEqual(plan['session_action'], 'fresh')
        self.assertEqual(plan['reason'], 'model-route-changed')
        self.assertIn('unique_marker_92', prompt)
        self.assertFalse(w.load(self.path)['consumed'])

    def test_control_and_brief_are_independent(self):
        for flag in ('0', '1'):
            with mock.patch.dict(os.environ, LEMVO_DISPATCH_STYLE='full', LEMVO_AUTO_BRIEF=flag):
                plan, prompt = self.render()
                self.assertIn('long background text', prompt)
                self.assertEqual('RESEARCH BRIEF' in prompt, flag == '1')

    def test_changed_progress_and_identity(self):
        job = dict(job_id='run', attempt_uid='a', status='running', progress=dict(completed_units=5))
        _, old = brief.dispatch_snapshot([job], [job], {}, [], 'id')
        prev = {'dispatch_jobs': old, 'evidence_id': 'id'}

        def snap(rows):
            return brief.dispatch_snapshot([job], rows, prev, [], 'id')[0]

        self.assertEqual(snap([job])['changed_or_new'], 0)
        self.assertFalse(snap([job])['evidence_changed'])
        self.assertEqual(snap([dict(job, attempt_uid='b')])['changed_or_new'], 1)
        self.assertEqual(snap([dict(job, progress=dict(completed_units=6))])['changed_or_new'], 1)
        self.assertIn('unverified', snap(None)['shown'][0]['state'])

    def offer(self):
        p = peer.offer(self.t, dict(project_objective='design', next_task='prior opinion'),
                       dict(series=[dict(value=2, next_task='prior opinion')]), [])
        self.assertNotIn('prior opinion', p.read_text())
        w.atomic(self.t/'context-plan.json', dict(colleague_packet=str(p)))

    def test_one_switch_and_reuse(self):
        self.offer()
        with mock.patch.object(peer, 'invoke', return_value={'advice': 'Try Y'}) as call:
            with mock.patch.dict(os.environ, LEMVO_SUPERVISOR_MODE='off'):
                self.assertIsNone(peer.ask('why?'))
            with mock.patch.dict(os.environ, LEMVO_QUOTA_PROBE='1'):
                self.assertIsNone(peer.ask('why?'))
            self.assertEqual(peer.ask('why?'), {'advice': 'Try Y'})
            self.assertEqual(peer.ask('why?'), {'advice': 'Try Y'})
            self.assertIsNone(peer.ask('new wording'))
            self.assertEqual(call.call_count, 1)
            self.assertFalse(w.load(self.path)['consumed'])

    def test_isolation(self):
        def run(args, **kw):
            self.assertEqual(args[args.index('--tools')+1], '')
            self.assertIn('--strict-mcp-config', args)
            self.assertIn('--disable-slash-commands', args)
            self.assertNotIn('LEMVO_TURN_DIR', kw['env'])
            self.assertNotEqual(Path(kw['cwd']).resolve(), Path.cwd())
            return mock.Mock(returncode=0, stdout=b'{"result":"idea","usage":{"input_tokens":4}}')

        with mock.patch.object(peer.shutil, 'which', return_value='/usr/bin/claude'), \
                mock.patch.object(peer.subprocess, 'run', side_effect=run):
            self.assertEqual(peer.invoke({})['usage']['input_tokens'], 4)

    def test_peer_failure_is_not_a_retry(self):
        self.offer()
        os.environ['LEMVO_COLLEAGUE'] = 'claude'
        with mock.patch.object(peer, 'invoke', return_value=None) as call:
            for _ in range(2):
                self.assertIsNone(peer.ask('why?'))
            self.assertEqual(call.call_count, 1)


if __name__ == '__main__':
    unittest.main()
