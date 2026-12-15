"""Isolated 3.8 account cooldown tests. Never invoke live CLIs."""
import calendar
import concurrent.futures
import datetime
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

T = Path(os.environ.get('LEMVO_TEMPLATE_ROOT', str(Path(__file__).resolve().parents[1]
                                                   / 'skills/research-orchestrator/templates'))).resolve()
SUPPORT = T / 'runtime-support.py'
SPEC = importlib.util.spec_from_file_location('v38support', str(SUPPORT))
rt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rt)


def quota_error(when):
    return ('API Error: 429 {"type":"error","error":{"type":"rate_limit_error",'
            '"code":"1310","message":"[1310][您已达到每周/每月使用上限，您的限额将在 '
            + when + ' 重置。]"}}')


class Quota(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.q = self.root / 'state'
        self.project = self.root / 'project'
        self.project.mkdir()
        env = patch.dict(os.environ, dict(LEMVO_QUOTA_DIR=str(self.q), ENGINE='claude',
                                         LEMVO_ENGINE_TAG='claude',
                                         LEMVO_QUOTA_ACCOUNT='private-account-tag',
                                         LEMVO_QUOTA_PROVIDER='provider-A',
                                         CLAUDE_BIN='claude'))
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.project))

    def test_codes_timezones_and_error_context(self):
        now = calendar.timegm((2026, 12, 15, 17, 8, 17))
        expected = calendar.timegm((2026, 12, 17, 22, 58, 25))
        for stamp in ('2026-12-18 06:58:25', '2026-12-17T22:58:25Z',
                      '2026-12-17T18:58:25-04:00'):
            error = quota_error(stamp)
            self.assertEqual('quota', rt.service_kind(error))
            self.assertEqual(expected, rt._quota_reset(error, now))
            self.assertEqual(expected, rt._quota_reset(error.replace('1310', '1308'), now))
        self.assertEqual(now + 3600, rt._quota_reset(quota_error('missing'), now))
        self.assertEqual('temporary', rt.service_kind('HTTP 429 too many requests'))
        self.assertEqual('temporary', rt.service_kind('HTTP 503 temporarily unavailable'))
        self.assertEqual('account', rt.service_kind('HTTP 429 insufficient_quota'))
        self.assertEqual('unknown', rt.service_kind(json.dumps({
            'type': 'item.completed', 'text': quota_error('missing')})))

    def test_credential_and_unknown_scopes(self):
        os.environ.pop('LEMVO_QUOTA_ACCOUNT')
        os.environ.pop('ANTHROPIC_API_KEY', None)
        os.environ['ANTHROPIC_AUTH_TOKEN'] = 'secret-credential'
        key = rt._quota_file()
        rt.service_quota('record', int(time.time())+1800)
        os.chdir(str(self.root))
        self.assertEqual(rt._quota_file(), key)
        self.assertTrue(rt.service_quota('check'))
        os.environ['ANTHROPIC_AUTH_TOKEN'] += '-different'
        self.assertFalse(rt.service_quota('check'))
        os.environ.pop('ANTHROPIC_AUTH_TOKEN')
        local = rt._quota_file()
        os.chdir(str(self.project))
        self.assertNotEqual(local, rt._quota_file())
        for path in self.q.iterdir():
            self.assertNotIn('secret-credential', path.name)
            self.assertNotIn(b'secret-credential', path.read_bytes())

    def test_alias_restart_scope_and_no_raw_error(self):
        reset = int(time.time()) + 1000
        when = datetime.datetime.fromtimestamp(reset, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        err = quota_error(when)
        proc = subprocess.run([sys.executable, '-B', str(SUPPORT), 'service-quota', 'record'],
                              input=err.encode('utf8'), stdout=subprocess.PIPE, timeout=10)
        self.assertEqual(0, proc.returncode)
        os.chdir(str(self.root))
        self.assertIn(when, rt.service_quota('check'))
        self.assertFalse(rt.service_quota('acquire', os.getpid()).startswith('probe:'))
        self.assertEqual({'reset_epoch': reset}, rt.load(rt._quota_file()))
        with patch.dict(os.environ, dict(LEMVO_QUOTA_ACCOUNT='another')):
            self.assertFalse(rt.service_quota('check'))
        with patch.dict(os.environ, dict(LEMVO_QUOTA_PROVIDER='provider-B')):
            self.assertFalse(rt.service_quota('check'))
        with patch.dict(os.environ, dict(LEMVO_ENGINE_TAG='codex')):
            self.assertIn(when, rt.service_quota('check'))

    def test_terminal_error_auto_record_and_restart(self):
        stamp = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
        when = stamp.strftime('%Y-%m-%dT%H:%M:%SZ')
        cmd = [sys.executable, '-B', str(SUPPORT)]
        with patch.dict(os.environ, {'LEMVO_TURN_DIR':str(self.project)}):
            result = subprocess.check_output(cmd + ['service-kind'],
                                             input=quota_error(when).encode('utf8'), timeout=10)
        self.assertEqual('quota', result.decode().strip())
        check = subprocess.check_output(cmd + ['service-quota', 'check'], timeout=10)
        self.assertIn(when, check.decode())

    def test_single_probe_stale_success_does_not_clear_renewed_cooldown(self):
        rt.service_quota('record', 1)
        with patch.object(rt, 'process_identity', return_value='abc'):
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda i: rt.service_quota('acquire', i), [1,2,3]))
            self.assertEqual(results.count('probe-active'), 2)
            token = next(v[6:] for v in results if v.startswith('probe:'))
            new = rt.service_quota('record', int(time.time())+3600)
            rt.service_quota('finish', token, 0)
            self.assertEqual(rt.service_quota('check'), new)

    def test_probe_death_and_success(self):
        rt.service_quota('record', 1)
        with patch.object(rt, 'process_identity', return_value='before'):
            old = rt.service_quota('acquire', 45)
        with patch.object(rt, 'process_identity', return_value='after'):
            new = rt.service_quota('acquire', 45)
            self.assertTrue(new.startswith('probe:'))
            self.assertNotEqual(old, new)
            rt.service_quota('finish', old[6:], 0)
            self.assertEqual('probe-active', rt.service_quota('check'))
            rt.service_quota('finish', new[6:], 0)
            self.assertEqual('', rt.service_quota('check'))

    def test_long_probe_releases_on_real_assistant_message(self):
        rt.service_quota('record', 1)
        with patch.object(rt, 'process_identity', return_value='ok'):
            token = rt.service_quota('acquire', 45)[6:]
            rt.service_quota('bind', token, self.project)
            out = self.project/'engine-stdout.jsonl'
            out.write_text('{"type":"system","subtype":"init"}\n')
            self.assertEqual('probe-active', rt.service_quota('check'))
            out.write_text('{"type":"assistant","message":{"usage":{"output_tokens":11},"model":"mock"}}\n')
            self.assertEqual('', rt.service_quota('check'))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc and Bash controller')
    def test_real_controller_deferred_without_starting_other_project(self):
        fake = self.root/'fake-claude'
        fake.write_text("""#!/usr/bin/env python3
import json,os
from pathlib import Path
with open('calls','a') as fp:
    fp.write('probe=' + os.environ.get('LEMVO_QUOTA_PROBE', 'no') + '\\n')
if Path('calls').read_text().count('probe=') == 1:
    print(json.dumps(dict(type='result',is_error=True,subtype='error',result=os.environ['MOCK_ERROR'])))
else:
    Path('CAMPAIGN-DONE').write_text('done')
    print(json.dumps(dict(type='result',is_error=False,result='ok',session_id='11111111-2222-4333-8444-555555555555',usage={'input_tokens':2,'output_tokens':1})))
""")
        fake.chmod(0o700)
        stamp = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
        env = dict(os.environ, MOCK_ERROR=quota_error(stamp.strftime('%Y-%m-%dT%H:%M:%SZ')),
                   CLAUDE_BIN=str(fake), LEMVO_POLL_SEC='0.1', LEMVO_TURN_POLL_SEC='0.04',
                   LEMVO_GPU_POOL_AUTOSYNC='0', LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1', TURN_GAP_SEC='0')
        run = ['bash', str(T/'lemvo-run.sh')]
        Path('research-state.yaml').write_text('project:\n  status: ACTIVE\n')
        with (self.root/'out').open('w') as log:
            p = subprocess.Popen(run+['start', str(self.project), '--engine', 'claude',
                                       '--mode', 'unattended', '--max-turns', '1'],
                                 env=env, stdout=log, stderr=log, start_new_session=True)
            def wait_for(txt):
                until = time.monotonic()+35
                while time.monotonic()<until and p.poll() is None:
                    f=Path('.lemvo-status')
                    if f.exists() and txt in f.read_text():
                        return
                    time.sleep(.1)
                self.fail((self.root/'out').read_text()[-1800:])
            try:
                wait_for('WAITING_JOB|service-quota-reset-')
                self.assertEqual(Path('calls').read_text(), 'probe=no\n')
                Path('.lemvo-paused').touch()
                wait_for('PAUSED|manual')
                other = self.root/'other'
                other.mkdir()
                (other/'.lemvo-engine').write_text('claude\n')
                subprocess.run(run+['advance',str(other)],env=env,stdout=log,stderr=log,
                               timeout=20,check=True)
                self.assertFalse((other/'calls').exists())
                self.assertFalse(list((other/'turns').glob('t*')))
                rt.atomic(rt._quota_file(), {'reset_epoch': 1})
                Path('.lemvo-paused').unlink()
                self.assertEqual(p.wait(timeout=40),0)
                self.assertEqual(Path('calls').read_text(), 'probe=no\nprobe=1\n')
                self.assertFalse(rt.service_quota('check'))
            finally:
                if p.poll() is None:
                    os.killpg(p.pid,signal.SIGTERM)
                    p.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
