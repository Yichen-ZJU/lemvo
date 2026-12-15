"""Offline CLI trace replays for request-level context measurement (Python 3.6+)."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
MODULE = HERE.parent / 'skills/research-orchestrator/templates/work-unit.py'
if not MODULE.is_file():
    MODULE = HERE / 'work-unit.py'
spec = importlib.util.spec_from_file_location('work_unit', str(MODULE))
work = importlib.util.module_from_spec(spec)
spec.loader.exec_module(work)
spec = importlib.util.spec_from_file_location('runtime_heartbeat', str(MODULE.with_name('runtime-heartbeat.py')))
heartbeat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(heartbeat)


def usage(n, cached=0, written=0):
    return dict(input_tokens=n, cache_read_input_tokens=cached, cache_creation_input_tokens=written)


def start(mid, tokens=0, parent=None):
    event = dict(type='message_start', message=dict(id=mid, usage=usage(tokens)))
    return dict(type='stream_event', parent_tool_use_id=parent, event=event)


def delta(n, cached=0, written=0, parent=None):
    event = dict(type='message_delta', usage=usage(n, cached, written))
    return dict(type='stream_event', parent_tool_use_id=parent, event=event)


class Usage(unittest.TestCase):
    def observe(self, *events):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'engine-stdout.jsonl'
            path.write_text('\n'.join(json.dumps(e) for e in events) + '\n{"type":', encoding='utf-8')
            return work.observe_request_context(path)

    def test_last_request_not_mean_sets_next_session(self):
        # A controller round whose mean fits in 120k but final request does not.
        obs = self.observe(start('msg_a'), delta(63127),
                           start('msg_b'), delta(1097, 139000, 1000),
                           dict(type='result', num_turns=2, usage=usage(64224, 139000, 1000)))
        self.assertEqual(obs['input_tokens'], 141097)
        self.assertEqual(obs['latest_input_tokens'], 141097)
        self.assertEqual(obs['peak_input_tokens'], 141097)
        self.assertEqual(obs['observed_total_input_tokens'], 204224)
        self.assertEqual(obs['observed_requests'], 2)
        self.assertFalse(obs['estimated'])
        previous = dict(last_request_context=obs, sid='old')
        self.assertEqual(work.choose_session(previous, 'old', 'claude', '', '', work.DEFAULT_POLICY),
                         ('fresh', 'observed-request-context-size'))

    def test_cumulative_deltas_replace_by_id_not_by_event(self):
        second = dict(type='assistant', message=dict(id='msg_b', usage=usage(550)))
        result = dict(type='result', usage=usage(999999), num_turns=2)
        obs = self.observe(start('msg_a', 3), delta(800), delta(490, 500, 10),
                           start('msg_b'), second, delta(101), delta(101), second,
                           start('msg_a'), delta(490, 500, 10), result, result)
        self.assertEqual(obs['input_tokens'], 101)
        self.assertEqual(obs['peak_input_tokens'], 1000)
        self.assertEqual(obs['observed_total_input_tokens'], 1101)
        self.assertEqual(obs['observed_requests'], 2)

    def test_interleaved_parent_tool_streams_do_not_cross_charge(self):
        obs = self.observe(start('msg_a'), start('msg_b', parent='worker'),
                           delta(20, parent='worker'), delta(302))
        self.assertEqual(obs['observed_requests'], 2)
        self.assertEqual(obs['observed_total_input_tokens'], 322)
        self.assertEqual(obs['peak_input_tokens'], 302)

    def test_incomplete_cli_keeps_last_valid_delta(self):
        obs = self.observe(start('msg_a'), delta(30, 200),
                           {'type': 'message_delta', 'usage': {'output_tokens': 150}},
                           start('msg_b'), delta(-1), delta(True), delta(None))
        self.assertEqual(obs['observed_total_input_tokens'], 230)
        self.assertEqual(obs['event_line'], 2)
        self.assertFalse(obs['estimated'])

    def test_invalid_or_missing_id_cannot_inherit_previous_delta(self):
        obs = self.observe(delta(777), start('msg_a'), delta(7),
                           {'type': 'message_stop'}, delta(999),
                           start('msg_b'), start(' '), delta(333),
                           start(3), delta(123), start(None), delta(11),
                           start('null'), delta(33), start('z' * 513), delta(44))
        self.assertEqual(obs['observed_requests'], 1)
        self.assertEqual(obs['input_tokens'], 7)
        self.assertIsNone(self.observe(delta(777), start(None), delta(1)))

    def test_legacy_and_codex_sample_no_double_count(self):
        assistant = dict(type='assistant', message=dict(usage=usage(2, 13, 3)))
        obs = self.observe(assistant, assistant)
        self.assertEqual(obs['input_tokens'], 18)
        self.assertIsNone(obs['observed_total_input_tokens'])
        tick = dict(type='token_count', info=dict(last_token_usage=dict(input_tokens=420),
                                                   total_token_usage=dict(input_tokens=32000)))
        obs = self.observe(dict(type='event_msg', payload=tick), tick,
                           dict(type='turn.completed', usage=usage(7000000)))
        self.assertEqual(obs['latest_input_tokens'], 420)
        self.assertIsNone(obs['observed_total_input_tokens'])
        self.assertEqual(obs['basis'], 'codex-last-token-usage')

    def test_report_lower_bound_when_provider_omits_cache_writes(self):
        obs = self.observe(start('msg_a'), dict(type='message_delta',
                           usage=dict(input_tokens=21, cache_read_input_tokens=120000)))
        self.assertTrue(obs['latest_is_lower_bound'])
        self.assertEqual(obs['input_tokens'], 120021)

    def test_legacy_zero_stream_mean_is_never_presented_as_measured(self):
        terminal = dict(type='result', usage=usage(50, 750), num_turns=4)
        self.assertIsNone(self.observe(terminal))
        obs = self.observe(start('msg_a'), terminal, terminal)
        self.assertTrue(obs['estimated'])
        self.assertEqual(obs['input_tokens'], 200)
        self.assertIsNone(obs['latest_input_tokens'])
        self.assertIsNone(obs['peak_input_tokens'])
        self.assertIsNone(obs['observed_total_input_tokens'])
        self.assertEqual(obs['observed_requests'], 0)

    def test_incremental_snapshot_updates_without_full_file_or_result(self):
        observer = work.RequestContextObserver()
        observer.feed(start('msg_a'), 11)
        self.assertIsNone(observer.snapshot())
        observer.feed(delta(800), 12)
        self.assertEqual(observer.snapshot()['peak_input_tokens'], 800)
        observer.feed(delta(500), 13)
        self.assertEqual(observer.snapshot()['peak_input_tokens'], 500)
        self.assertEqual(observer.snapshot()['event_line'], 13)
        self.assertEqual(observer.snapshot()['observed_total_input_tokens'], 500)


class LiveUsage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.td = Path(folder.name)
        self.trace = self.td / 'engine-stdout.jsonl'
        self.report = self.td / 'request-context-live.json'
        work.atomic(self.td / 'context-plan.json', dict(policy=dict(max_context_tokens=800)))
        self.live = heartbeat.LiveContext(self.td, work)

    def append(self, *events):
        with self.trace.open('ab') as trace:
            for event in events:
                trace.write(event if isinstance(event, bytes) else (json.dumps(event) + '\n').encode())

    def test_incremental_advisory_uses_latest_and_ignores_idle_polls(self):
        self.append(start('msg_a'), delta(799))
        self.live.poll()
        self.assertFalse(work.load(self.report)['handoff_suggested'])
        fragment = json.dumps(delta(15, 785)).encode()
        self.append(fragment[:30])
        self.live.poll()
        self.assertEqual(self.live.line, 2)
        self.assertFalse(work.load(self.report)['handoff_suggested'])
        self.append(fragment[30:] + b'\n')
        self.live.poll()
        self.assertEqual(self.live.observer.number, 3)
        self.assertTrue(work.load(self.report)['handoff_suggested'])
        with patch.object(work, 'atomic') as write:
            self.live.poll()
            write.assert_not_called()
        self.append(start('msg_b'), delta(300), dict(type='result', usage=usage(1100)))
        self.live.poll()
        report = work.load(self.report)
        self.assertEqual(report['peak_input_tokens'], 800)
        self.assertEqual(report['latest_input_tokens'], 300)
        self.assertEqual(report['observed_total_input_tokens'], 1100)
        self.assertFalse(report['handoff_suggested'])
        self.assertFalse((self.td / 'work-result.json').exists())
        self.assertFalse((self.td / 'timeout.json').exists())

    def test_bounded_reads_reassemble_chunks_and_skip_large_tool_output(self):
        self.live.CHUNK = 111
        self.live.MAX_LINE = 500
        self.append(start('msg_a'), b'x' * 3300 + b'\n', b'{bad}\n', delta(810))
        size = self.trace.stat().st_size
        while self.live.pos < size:
            before = self.live.pos
            self.live.poll()
            self.assertTrue(before < self.live.pos <= before + 111)
            self.assertLessEqual(len(self.live.partial), 500)
        report = work.load(self.report)
        self.assertEqual(report['observed_total_input_tokens'], 810)
        self.assertEqual(report['event_line'], 4)
        self.assertTrue(report['handoff_suggested'])

    def test_truncation_clears_stale_advice_and_estimate_cannot_trigger(self):
        self.append(start('msg_a'), delta(802))
        self.live.poll()
        self.assertTrue(work.load(self.report)['handoff_suggested'])
        self.trace.write_bytes(b'')
        self.live.poll()
        self.assertFalse(work.load(self.report)['handoff_suggested'])
        self.append(start('msg_b'), dict(type='result', usage=usage(990), num_turns=1))
        self.live.poll()
        report = work.load(self.report)
        self.assertTrue(report['estimated'])
        self.assertFalse(report['handoff_suggested'])

    def test_live_memory_bound_never_exposes_window_sum_as_full_total(self):
        self.live.MAX_IDS = 2
        self.append(start('msg_a'), delta(10), start('msg_b'), delta(900))
        self.live.poll()
        report = work.load(self.report)
        self.assertTrue(report['live_windowed'])
        self.assertIsNone(report['observed_total_input_tokens'])
        self.assertEqual(report['latest_input_tokens'], 900)
        self.assertTrue(report['handoff_suggested'])
        self.assertEqual(work.observe_request_context(self.trace)['observed_total_input_tokens'], 910)

    def test_monitor_loads_own_observer_from_unchanged_cli_entrypoint(self):
        self.append(start('msg_a'), delta(920))
        argv = ['runtime-heartbeat.py', '--root', str(self.td.parent), '--parent', '123']
        with patch.dict(heartbeat.os.environ, {'LEMVO_TURN_DIR': self.td.name}), \
                patch.object(heartbeat.sys, 'argv', argv), \
                patch.object(heartbeat, 'identity', side_effect=['valid', 'valid', 'valid', None]), \
                patch.object(heartbeat, 'registry_adapter', return_value=None), \
                patch.object(heartbeat, 'active_waits', return_value=[]), \
                patch.object(heartbeat.time, 'sleep'), patch.object(heartbeat.sys, 'stderr') as err:
            heartbeat.main()
            err.write.assert_not_called()
        self.assertEqual(work.load(self.report)['max_context_tokens'], 800)
        self.assertTrue(work.load(self.report)['handoff_suggested'])


if __name__ == '__main__':
    unittest.main()
