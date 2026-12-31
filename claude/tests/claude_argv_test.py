"""Operator-set Claude CLI argument boundaries. No real models or jobs."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


T = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
OPTIONS = (' --model same\t--allowedTools "Bash(python3 run.py:*)" Read '
           " '$(touch SHOULD_NOT_EXIST)' *.py 'a\nb' '' --permission-mode acceptEdits ")
EXPECTED = ['--model', 'same', '--allowedTools', 'Bash(python3 run.py:*)', 'Read',
            '$(touch SHOULD_NOT_EXIST)', '*.py', 'a\nb', '', '--permission-mode', 'acceptEdits']


class ClaudeArgv(unittest.TestCase):
    def parse(self, value):
        return subprocess.run(
            [sys.executable, '-B', str(T / 'runtime-support.py'), 'claude-argv'],
            env=dict(os.environ, CLAUDE_PERMS_EXTRA=value),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)

    def test_literal_arguments_and_legacy_options(self):
        for value, expected in [
                ('', []), (' \t\n ', []), (OPTIONS, EXPECTED),
                ('--allowedTools Read,Write --model same', ['--allowedTools', 'Read,Write', '--model', 'same']),
                (r'--add-dir a\ b "#data"', ['--add-dir', 'a b', '#data'])]:
            result = self.parse(value)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b''.join(os.fsencode(arg) + b'\0' for arg in expected))

    def test_malformed_input_never_exposes_or_partially_applies_options(self):
        for value in ('--model private --allowedTools "unfinished', '--model private\\'):
            result = self.parse(value)
            self.assertEqual(result.returncode, 64)
            self.assertEqual(result.stdout, b'')
            self.assertIn(b'CLAUDE_PERMS_EXTRA', result.stderr)
            self.assertNotIn(b'private', result.stderr)


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'requires POSIX adapter')
class ClaudeDispatch(unittest.TestCase):
    def setUp(self):
        import runtime_dispatch_test
        self.case = runtime_dispatch_test.Dispatch()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.env.update(CLAUDE_SKIP_PERMS='0', CLAUDE_PERMS_EXTRA=OPTIONS)

    def test_fresh_and_resume_pass_the_same_literal_arguments(self):
        (self.case.p / 'glob-hit.py').touch()
        for _ in range(2):
            result = self.case.adapter()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.case.p / 'SHOULD_NOT_EXIST').exists())
        calls = self.case.calls()
        self.assertEqual([c['resume'] for c in calls], [False, True])
        for call in calls:
            args = call['args']
            self.assertEqual(args[args.index('--include-partial-messages') + 1:], EXPECTED)
            self.assertNotIn('--dangerously-skip-permissions', args)

    def test_invalid_config_precedes_dispatch_and_does_not_affect_codex(self):
        bad = '--model private --allowedTools "unfinished'
        result = self.case.adapter(CLAUDE_PERMS_EXTRA=bad)
        self.assertEqual(result.returncode, 64, result.stdout + result.stderr)
        self.assertIn('LEMVO_RC_REASON=CONFIG_INVALID', result.stdout + result.stderr)
        self.assertNotIn('private', result.stdout + result.stderr)
        self.assertFalse((self.case.p / 'calls.jsonl').exists())
        self.assertFalse((self.case.p / '.autoloop-turn-active').exists())
        result = self.case.adapter(engine='codex', CLAUDE_PERMS_EXTRA=bad)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_explicit_skip_retains_legacy_precedence(self):
        result = self.case.adapter(CLAUDE_SKIP_PERMS='1')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = self.case.calls()[0]['args']
        self.assertEqual(args[args.index('--include-partial-messages') + 1:],
                         ['--dangerously-skip-permissions'])


if __name__ == '__main__':
    unittest.main()
