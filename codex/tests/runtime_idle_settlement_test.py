"""Idle settlement, P0 job-events, Codex engine, YAML multiline, and log rotation tests."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime_liveness_test as base

TEMPLATES = base.TEMPLATES
RUN = TEMPLATES / 'lemvo-run.sh'
AUTO = TEMPLATES / 'autoloop-reference.sh'

def _load(name):
    spec = importlib.util.spec_from_file_location('lemvo_' + name.replace('-', '_'), str(TEMPLATES / name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

events = _load('job-events.py')

WAIT_CLI = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
is_claude = '-p' in args
msg = args[args.index('-p') + 1] if is_claude else args[-1]
with open('.test-calls.jsonl', 'a', encoding='utf-8') as f:
    f.write(json.dumps({'engine': 'claude' if is_claude else 'codex', 'message': msg, 'args': args}) + '\n')
td_env = os.environ.get('LEMVO_TURN_DIR')
mode_file = Path('.fake-next-mode')
mode = mode_file.read_text().strip() if mode_file.exists() else 'waiting'
if mode == 'waiting' and td_env:
    td = Path(td_env)
    work = {'schema': 'lemvo-work-result', 'schema_version': 1, 'turn_id': td.name,
            'status': 'waiting', 'summary': 'waiting on external signal',
            'artifact_refs': ['research-state.yaml'], 'metrics': [], 'engine_rc': 0,
            'next_task': {'kind': 'research', 'objective': 'wait'}}
    (td / 'work-result.json').write_text(json.dumps(work), encoding='utf-8')
elif mode == 'continue':
    Path('src').mkdir(exist_ok=True)
    Path('src/out.txt').write_text('done\n', encoding='utf-8')
    mode_file.write_text('waiting', encoding='utf-8')
sid = '11111111-2222-4333-8444-555555555555'
if is_claude:
    print(json.dumps({'type': 'result', 'session_id': sid, 'is_error': False,
                      'result': 'ok', 'usage': {'input_tokens': 10, 'output_tokens': 2}}))
else:
    print(json.dumps({'type': 'thread.started', 'thread_id': sid}))
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'ok'}}))
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 2}}))
"""


class IdleSettlementAndArchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='lemvo-arch-idle-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.p = self.root / 'project'
        self.p.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ('claude', 'codex'):
            cli = self.bin / name
            cli.write_text(WAIT_CLI, encoding='utf-8')
            cli.chmod(0o700)
        self.env = dict(
            os.environ,
            PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
            ENGINE='claude',
            CLAUDE_BIN=str(self.bin / 'claude'),
            LEMVO_RC_MODE='structured',
            LEMVO_POLL_SEC='0.05',
            TURN_GAP_SEC='0',
            LEMVO_WAIT_RECHECK_SEC='0.2',
            LEMVO_UNKNOWN_JOB_SEC='0.2',
            LEMVO_TURN_POLL_SEC='0.03',
        )

    def write_state(self, proj=None, extra=''):
        target = proj or self.p
        (target / 'research-state.yaml').write_text(
            'campaign_status: ACTIVE\nproject:\n  status: ACTIVE\n  objective: CPU verification\n'
            'budget:\n  unit: usd\n  used: 1.0\n  total_cap: null\n'
            'prep:\n  prep_turns: 0\n  last_informative_artifact: none\n' + extra,
            encoding='utf-8',
        )

    def calls(self, proj=None):
        f = (proj or self.p) / '.test-calls.jsonl'
        return [json.loads(l) for l in f.read_text(encoding='utf-8').splitlines()] if f.exists() else []

    def until(self, pred, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            time.sleep(0.05)
        return False

    def start_controller(self, proj, engine='claude'):
        out = open(self.root / ('ctrl-%s-%d.log' % (engine, int(time.time() * 1e9))), 'w', encoding='utf-8')
        self.addCleanup(out.close)
        env = dict(self.env, ENGINE=engine)
        proc = subprocess.Popen(
            ['bash', str(RUN), 'start', str(proj), '--engine', engine, '--mode', 'unattended'],
            env=env, stdout=out, stderr=out, start_new_session=True,
        )
        def stop():
            import signal
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        self.addCleanup(stop)
        return proc

    def test_claude_and_codex_idle_quiet_and_steer_wake(self):
        for engine in ('claude', 'codex'):
            with self.subTest(engine=engine):
                proj = self.root / ('proj-' + engine)
                proj.mkdir()
                self.write_state(proj)
                self.start_controller(proj, engine=engine)
                self.assertTrue(self.until(lambda: (proj / '.lemvo-idle-state.json').exists()))
                idle_doc = json.loads((proj / '.lemvo-idle-state.json').read_text(encoding='utf-8'))
                self.assertTrue(idle_doc['armed'])
                self.assertIn('has_declared_wait', idle_doc)
                self.assertIn('has_jobs_file', idle_doc)
                self.assertEqual(len(self.calls(proj)), 1)
                self.assertEqual(self.calls(proj)[0]['engine'], engine)
                txt = (proj / 'research-state.yaml').read_text(encoding='utf-8')
                (proj / 'research-state.yaml').write_text(txt.replace('used: 1.0', 'used: 2.5').replace('prep_turns: 0', 'prep_turns: 7'), encoding='utf-8')
                time.sleep(0.35)
                self.assertEqual(len(self.calls(proj)), 1)
                steer_src = self.root / f'steer-{engine}.md'
                steer_src.write_text('Handle new scoped direction once and park again.', encoding='utf-8')
                r = subprocess.run(['bash', str(RUN), 'steer', str(proj), str(steer_src)],
                                   env=dict(self.env, ENGINE=engine), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertTrue(self.until(lambda: len(self.calls(proj)) == 2))
                time.sleep(0.35)
                self.assertEqual(len(self.calls(proj)), 2)

    def test_pending_job_honors_only_new_explicit_wait_edges(self):
        ri = _load('runtime-idle.py')
        self.write_state()
        job = dict(name='B', run_id='B', done_file='b.json', timeout_min=30)
        events.atomic(self.p / '.lemvo-jobs.json', [job])
        wait = self.p / '.lemvo-wait.json'
        events.atomic(wait, {'deadline_epoch': 1})

        def poll():
            return subprocess.check_output(
                [sys.executable, str(TEMPLATES / 'runtime-idle.py'), 'reconcile-wait'],
                cwd=str(self.p), env=self.env, universal_newlines=True).strip()

        self.assertEqual(poll(), 'PENDING B')  # unarmed
        events.atomic(self.p / ri.STATE_FILE, {'turn_id': 't1', 'armed': True})
        edge = poll()
        self.assertTrue(edge.startswith('WAIT_EDGE wait-deadline '), edge)
        self.assertEqual(poll(), edge)  # not yet successfully settled
        td = self.p / 'turns/t2'
        events.atomic(td / 'work-result.json', {'status': 'waiting'})
        subprocess.check_call([sys.executable, str(TEMPLATES / 'runtime-idle.py'),
                               'capture-worker', str(td)], cwd=str(self.p),
                              env=dict(self.env, LEMVO_IDLE_DELIVERED_CONDITION=edge.split(' ', 2)[2]))
        ri.settle(self.p, td)
        self.assertEqual(poll(), 'PENDING B')
        (self.p / 'findings.md').write_text('ordinary background edits')
        self.assertEqual(poll(), 'PENDING B')
        events.atomic(wait, {'conditions': [{'kind': 'heartbeat', 'path': 'dead', 'max_age_sec': 60}]})
        self.assertTrue(poll().startswith('WAIT_EDGE wait-source-stale '))
        # An in-progress coalesced batch keeps its join window.
        job.update(delivery_batch_id='wave', delivery_batch_size=2)
        events.atomic(self.p / '.lemvo-jobs.json', [job])
        pending = self.p / '.lemvo-receipts/a.json'
        events.atomic(pending, dict(status='succeeded', run_id='A', trigger='job-terminal',
                                    consumed=False, ended_epoch=time.time(),
                                    delivery_batch_id='wave', delivery_batch_size=2))
        self.assertEqual(poll(), 'PENDING batch,B')
        self.assertFalse(events.load(pending)['consumed'])

    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux process identity and Bash')
    def test_deadline_delivered_once_while_sibling_alive(self):
        ri = _load('runtime-idle.py')
        self.write_state()
        proc = subprocess.Popen(['sleep', '90'])
        self.addCleanup(lambda: (proc.terminate(), proc.wait()))
        events.atomic(self.p / '.lemvo-jobs.json', [dict(
            name='B', run_id='B', pid=proc.pid, pid_start=events.identity(proc.pid)['start'],
            done_file='b.json', started_epoch=time.time())])
        events.atomic(self.p / '.lemvo-wait.json', {'deadline_epoch': 1})
        events.atomic(self.p / ri.STATE_FILE, {'turn_id': 't1', 'armed': True})
        self.start_controller(self.p)
        self.assertTrue(self.until(lambda: (events.load(self.p / ri.STATE_FILE, {}).get(
            'declared_wait_condition') or {}).get('reason') == 'wait-deadline', timeout=25))
        self.assertTrue(self.until(lambda: (self.p / '.lemvo-status').read_text().startswith('WAITING_JOB|B')))
        self.assertEqual(len(self.calls()), 1)
        self.assertIsNone(proc.poll())

    def test_job_events_done_path_harvested_resume_pid_and_atomic_stamp(self):
        done_file = self.p / 'sub/SELECTIVE_DONE.json'
        done_file.parent.mkdir(parents=True)
        done_file.write_text(json.dumps({'run_id': 'v11a', 'four_grid': 220}), encoding='utf-8')
        jobs_file = self.p / '.lemvo-jobs.json'
        receipts = self.p / '.lemvo-receipts'
        states = self.p / '.lemvo-jobstates.json'
        jobs_file.write_text(json.dumps([
            {'name': 'v11a', 'run_id': 'v11a', 'pid': None, 'pid_start': None,
             'status': 'succeeded', 'done_path': str(done_file),
             'harvest_summary': 'four 220/360', 'started_epoch': time.time() - 5000}
        ]), encoding='utf-8')
        res = events.reconcile(str(jobs_file), str(states), str(receipts), stamp_started_flag=True)
        self.assertEqual(res, 'DONE')
        self.assertFalse(list(receipts.glob('*.json')), 'already_harvested record must not emit wake receipt')

        resumed_proc = subprocess.Popen(['sleep', '30'])
        self.addCleanup(lambda: (resumed_proc.terminate(), resumed_proc.wait()))
        resumed_start = events.identity(resumed_proc.pid)['start']
        jobs_file.write_text(json.dumps([
            {'name': 'v10d', 'run_id': 'v10d', 'pid': 99999998, 'pid_start': '1',
             'resume_pid': resumed_proc.pid, 'resume_pid_start': resumed_start,
             'done_path': str(self.p / 'sub/missing.json')}
        ]), encoding='utf-8')
        res2 = events.reconcile(str(jobs_file), str(states), str(receipts), stamp_started_flag=True)
        self.assertEqual(res2, 'PENDING v10d')
        stamped = json.loads(jobs_file.read_text(encoding='utf-8'))
        self.assertTrue(stamped[0].get('started_epoch'))

    def test_multiline_yaml_and_campaign_log_rotation_and_malformed_idle_env(self):
        self.write_state(
            extra="  last_informative_artifact: 'outputs/cycle20_summary.json\n    (multiline note)''s'\n"
                  "  last_informative_observation: 'first line\n    second line'\n"
        )
        (self.p / 'outputs').mkdir()
        (self.p / 'outputs/cycle20_summary.json').write_text('{"ok":true}\n', encoding='utf-8')
        (self.p / 'campaign_log.txt').write_text('X' * 300 + '\n', encoding='utf-8')
        msg = self.root / 'msg.md'
        msg.write_text('Run single turn and verify YAML & rotation.', encoding='utf-8')
        r = subprocess.run(
            ['bash', str(AUTO), str(self.p), str(msg)],
            env=dict(self.env, LEMVO_CAMPAIGN_LOG_MAX_BYTES='200'),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=20,
        )
        self.assertEqual(r.returncode, 0, r.stdout)
        turn_dirs = list((self.p / 'turns').glob('*'))
        self.assertEqual(len(turn_dirs), 1)
        res = json.loads((turn_dirs[0] / 'result.json').read_text(encoding='utf-8'))
        for ref in res.get('artifact_refs', []):
            self.assertNotIn('\n', ref)
            self.assertFalse(ref.startswith("'"))
        self.assertTrue((self.p / 'campaign_log.prev.txt').is_file())
        self.assertTrue((self.p / 'campaign_log.txt').is_file())
        self.assertLess((self.p / 'campaign_log.txt').stat().st_size, 4096)

        bad_env = dict(os.environ, LEMVO_IDLE_DELIVERED_CONDITION='{not-json')
        cp = subprocess.run(
            [sys.executable, str(TEMPLATES / 'runtime-idle.py'), '--root', str(self.p),
             'capture-worker', str(Path('turns') / turn_dirs[0].name)],
            env=bad_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(cp.returncode, 0, cp.stderr)
        snap = json.loads((turn_dirs[0] / 'idle-worker-snapshot.json').read_text(encoding='utf-8'))
        self.assertIsNone(snap['delivered_condition'])

    def test_waiting_with_arm_done_marker_and_unindexed_producer_wakes(self):
        ri = _load('runtime-idle.py')
        # 1. ARM_DONE.json appearing wakes idle check() even without context_files listing it
        proj1 = self.root / 'proj-marker'
        proj1.mkdir()
        self.write_state(proj1)
        td1 = proj1 / 'turns' / 't1'
        td1.mkdir(parents=True)
        (td1 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td1 / 'work-result.json').write_text(json.dumps({
            'status': 'waiting', 'summary': 'waiting on arm', 'artifact_refs': ['research-state.yaml'],
            'metrics': [], 'engine_rc': 0,
        }), encoding='utf-8')
        ri.capture_worker(proj1, Path('turns/t1'))
        settled = ri.settle(proj1, Path('turns/t1'))
        self.assertEqual(settled['action'], 'armed')
        self.assertEqual(ri.check(proj1)['action'], 'wait')
        done_p = proj1 / 'experiments' / 'arm1' / 'ARM_DONE.json'
        done_p.parent.mkdir(parents=True)
        done_p.write_text(json.dumps({'status': 'succeeded', 'acc': 0.91}), encoding='utf-8')
        chk = ri.check(proj1)
        self.assertEqual(chk['action'], 'ready')
        self.assertEqual(chk['reason'], 'scientific-source-changed')

        # 2. Live unindexed project script running inside proj2 is auto-adopted on settle(waiting)
        proj2 = self.root / 'proj-adopt'
        proj2.mkdir()
        self.write_state(proj2)
        (proj2 / 'experiments').mkdir()
        train_script = proj2 / 'experiments' / 'train_arm.py'
        train_script.write_text('import time\ntime.sleep(30)\n', encoding='utf-8')
        td2 = proj2 / 'turns' / 't1'
        td2.mkdir(parents=True)
        (td2 / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td2 / 'work-result.json').write_text(json.dumps({
            'status': 'waiting', 'summary': 'training running', 'artifact_refs': ['research-state.yaml'],
            'metrics': [], 'engine_rc': 0,
        }), encoding='utf-8')
        proc = subprocess.Popen([sys.executable, str(train_script)], cwd=str(proj2), stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        ri.capture_worker(proj2, Path('turns/t1'))
        ri.settle(proj2, Path('turns/t1'))
        idle_doc = json.loads((proj2 / '.lemvo-idle-state.json').read_text(encoding='utf-8'))
        self.assertTrue(idle_doc['has_jobs_file'])
        jobs = json.loads((proj2 / '.lemvo-jobs.json').read_text(encoding='utf-8'))
        adopted = [j for j in jobs if j.get('pid') == proc.pid]
        self.assertEqual(len(adopted), 1)
        self.assertTrue(adopted[0].get('auto_adopted'))
        self.assertGreater(adopted[0].get('timeout_min', 0), 0)

    def test_observer_process_not_adopted_257th_marker_wakes_and_receipt_check(self):
        ri = _load('runtime-idle.py')
        # 1. Interactive/stdin-waiting inline python process is NOT auto-adopted
        proj_obs = self.root / 'proj-observer'
        proj_obs.mkdir()
        self.write_state(proj_obs)
        td_obs = proj_obs / 'turns' / 't1'
        td_obs.mkdir(parents=True)
        (td_obs / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_obs / 'work-result.json').write_text(json.dumps({
            'status': 'waiting', 'summary': 'waiting on external input', 'artifact_refs': ['research-state.yaml'],
            'metrics': [], 'engine_rc': 0,
        }), encoding='utf-8')
        obs = subprocess.Popen(
            [sys.executable, '-B', '-c', 'import sys; sys.stdin.readline()'],
            cwd=str(proj_obs), stdin=subprocess.PIPE,
        )
        def _stop_obs():
            try:
                if obs.stdin:
                    obs.stdin.close()
            except OSError:
                pass
            if obs.poll() is None:
                obs.terminate()
            obs.wait(timeout=5)
        self.addCleanup(_stop_obs)
        ri.capture_worker(proj_obs, Path('turns/t1'))
        ri.settle(proj_obs, Path('turns/t1'))
        jobs_p = proj_obs / '.lemvo-jobs.json'
        if jobs_p.exists():
            jobs = json.loads(jobs_p.read_text(encoding='utf-8'))
            self.assertFalse(any(j.get('pid') == obs.pid for j in jobs))

        # 2. 257th completion marker sorting last still wakes check()
        proj_full = self.root / 'proj-full-dir'
        proj_full.mkdir()
        self.write_state(proj_full)
        exp_dir = proj_full / 'experiments'
        exp_dir.mkdir()
        for i in range(256):
            (exp_dir / ('a%03d_DONE.json' % i)).write_text('{"status":"complete"}', encoding='utf-8')
        td_full = proj_full / 'turns' / 't1'
        td_full.mkdir(parents=True)
        (td_full / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_full / 'work-result.json').write_text(json.dumps({
            'status': 'waiting', 'summary': 'waiting on full dir', 'artifact_refs': ['research-state.yaml'],
            'metrics': [], 'engine_rc': 0,
        }), encoding='utf-8')
        ri.capture_worker(proj_full, Path('turns/t1'))
        ri.settle(proj_full, Path('turns/t1'))
        self.assertEqual(ri.check(proj_full)['action'], 'wait')
        (exp_dir / 'z-new_DONE.json').write_text('{"status":"complete"}', encoding='utf-8')
        chk_full = ri.check(proj_full)
        self.assertEqual(chk_full['action'], 'ready')
        self.assertEqual(chk_full['reason'], 'scientific-source-changed')

        # 3. Direct check() wakes when an unconsumed receipt exists in .lemvo-receipts
        rdir = proj_full / '.lemvo-receipts'
        rdir.mkdir()
        (rdir / 'job-event-test.json').write_text(json.dumps({'consumed': False, 'status': 'ended'}), encoding='utf-8')
        chk_rcpt = ri.check(proj_full)
        self.assertEqual(chk_rcpt['action'], 'ready')
        self.assertEqual(chk_rcpt['reason'], 'job-receipt')

    def test_4097_markers_stay_quiet_monitor_not_adopted_and_symlink_entrypoint_works(self):
        ri = _load('runtime-idle.py')
        # 1. >4096 completion markers remain wait across rounds, then wake on 4098th
        proj_big = self.root / 'proj-4097'
        proj_big.mkdir()
        self.write_state(proj_big)
        res_dir = proj_big / 'results'
        res_dir.mkdir()
        for n in range(4097):
            (res_dir / ('%04d.done' % n)).touch()
        for idx in (1, 2):
            td = proj_big / ('turns/t%d' % idx)
            td.mkdir(parents=True)
            (td / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
            (td / 'work-result.json').write_text(json.dumps({'status': 'waiting', 'engine_rc': 0}), encoding='utf-8')
            ri.capture_worker(proj_big, Path('turns/t%d' % idx))
            ri.settle(proj_big, Path('turns/t%d' % idx))
            chk = ri.check(proj_big)
            self.assertEqual(chk['action'], 'wait', 'round %d should stay wait' % idx)
        (res_dir / '4097.done').touch()
        self.assertEqual(ri.check(proj_big)['reason'], 'scientific-source-changed')

        # 2. monitor.py is skipped while train.py is auto-adopted
        proj_mon = self.root / 'proj-monitor'
        proj_mon.mkdir()
        self.write_state(proj_mon)
        (proj_mon / 'monitor.py').write_text('import time\nwhile True: time.sleep(60)\n', encoding='utf-8')
        (proj_mon / 'train.py').write_text('import time\ntime.sleep(30)\n', encoding='utf-8')
        mon_p = subprocess.Popen([sys.executable, 'monitor.py'], cwd=str(proj_mon),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        trn_p = subprocess.Popen([sys.executable, 'train.py'], cwd=str(proj_mon),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (mon_p.terminate() if mon_p.poll() is None else None, mon_p.wait()))
        self.addCleanup(lambda: (trn_p.terminate() if trn_p.poll() is None else None, trn_p.wait()))
        td_m = proj_mon / 'turns/t1'
        td_m.mkdir(parents=True)
        (td_m / 'result.json').write_text(json.dumps({'status': 'succeeded', 'engine_rc': 0}), encoding='utf-8')
        (td_m / 'work-result.json').write_text(json.dumps({'status': 'waiting', 'engine_rc': 0}), encoding='utf-8')
        ri.capture_worker(proj_mon, Path('turns/t1'))
        ri.settle(proj_mon, Path('turns/t1'))
        jobs_m = json.loads((proj_mon / '.lemvo-jobs.json').read_text(encoding='utf-8'))
        pids_m = {j['pid'] for j in jobs_m}
        self.assertNotIn(mon_p.pid, pids_m)
        self.assertIn(trn_p.pid, pids_m)

        # 3. Symlinked lemvo-run.sh resolves its bundle directory and exits 0 on status
        sym_dir = self.root / 'sym-entry'
        sym_dir.mkdir()
        sym_run = sym_dir / 'lemvo-run.sh'
        sym_run.symlink_to(RUN)
        st = subprocess.run(['bash', str(sym_run), 'status', str(proj_big)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(st.returncode, 0, st.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
