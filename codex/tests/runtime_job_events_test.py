"""Actual per-job reconciler/controller, CPU-only producers; no model or GPU."""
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime_liveness_test as base

SPEC = importlib.util.spec_from_file_location('job_events', str(base.TEMPLATES/'job-events.py'))
events = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(events)


class JobEvents(unittest.TestCase):
    setUp = base.Liveness.setUp
    state = base.Liveness.state
    call = base.Liveness.call
    launch = base.Liveness.launch
    start = base.Liveness.start
    until = base.Liveness.until
    calls = base.Liveness.calls

    def worker(self, name='worker', run_id='r1'):
        proc = subprocess.Popen(['sleep', '30'])
        def stop():
            if proc.poll() is None: proc.terminate()
            proc.wait()
        self.addCleanup(stop)
        job = {'name': name, 'run_id': run_id, 'pid': proc.pid,
               'pid_start': events.identity(proc.pid)['start'],
               'done_file': str(self.p/(name+'.json')), 'started_epoch': time.time()}
        return proc, job

    def journal(self, jobs):
        path = self.p/'.lemvo-jobs.json'
        path.write_text(json.dumps(jobs))
        return path

    def reconcile(self):
        return events.reconcile(self.p/'.lemvo-jobs.json', self.p/'.lemvo-jobstates.json',
                                self.p/'.lemvo-receipts')

    def receipts(self):
        return [(p, json.loads(p.read_text())) for p in (self.p/'.lemvo-receipts').glob('*.json')]

    def consume(self):
        for p, obj in self.receipts():
            obj['consumed'] = True
            events.atomic(p, obj)

    def terminal(self, name='done', run_id='r2', status='failed'):
        path = self.p/(name+'.json')
        events.atomic(path, {'run_id': run_id, 'status': status,
                             'exit_code': 0 if status=='succeeded' else 2,
                             'metrics': {'accuracy': .91}, 'split': 'dev',
                             'settings': {'seed': 4}})
        return {'name': name, 'run_id': run_id, 'pid': 999999999,
                'pid_start': '1', 'done_file': str(path), 'started_epoch': time.time()-1}

    def test_mixed_failure_wakes_before_live_sibling_and_preserves_journal(self):
        worker, live = self.worker()
        path = self.journal([live, self.terminal()]); original = path.read_bytes()
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertEqual(path.read_bytes(), original)
        self.assertIsNone(worker.poll())
        receipts = self.receipts()
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0][1]['status'], 'failed')
        self.assertNotIn('scientific_verdict', receipts[0][1])
        self.assertIn('Execution observation only', receipts[0][1]['interpretation'])

    def test_mixed_success_keeps_original_units_scope_and_one_receipt(self):
        _, live = self.worker()
        self.journal([live, self.terminal(status='succeeded')])
        self.assertEqual(self.reconcile(), 'EVENTS')
        rec = self.receipts()[0][1]
        self.assertEqual(rec['metrics']['accuracy'], .91)
        self.assertEqual(rec['result']['split'], 'dev')
        self.assertEqual(rec['result']['settings'], {'seed': 4})
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertEqual(len(self.receipts()), 1)

    def test_consumed_terminal_with_live_sibling_returns_to_wait(self):
        _, live = self.worker()
        self.journal([live, self.terminal()])
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.consume()
        for _ in range(3): self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertEqual(len(self.receipts()), 1)
        self.assertTrue(self.receipts()[0][1]['consumed'])
        history=(self.p/'.lemvo-jobs-history.jsonl').read_text().splitlines()
        self.assertEqual(len(history), 1)

    def test_restart_republishes_no_duplicates_and_delivers_existing_receipt(self):
        _, live = self.worker()
        self.journal([live, self.terminal()])
        self.assertEqual(self.reconcile(), 'EVENTS')
        key = self.receipts()[0][1]['event_key']
        result = subprocess.run([sys.executable, str(base.TEMPLATES/'job-events.py'),
            'reconcile', str(self.p/'.lemvo-jobs.json'), str(self.p/'.lemvo-jobstates.json'),
            str(self.p/'.lemvo-receipts')], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True)
        self.assertEqual(result.stdout.strip(), 'EVENTS')
        self.assertEqual([r[1]['event_key'] for r in self.receipts()], [key])
        (self.p/'.lemvo-jobs.json').unlink()
        self.assertEqual(self.reconcile(), 'EVENTS')

    def test_same_run_id_new_process_identity_creates_new_attempt(self):
        _, live = self.worker()
        first = self.terminal(run_id='retry')
        self.journal([live, first]); self.assertEqual(self.reconcile(), 'EVENTS')
        self.consume()
        retry_proc, retry = self.worker('retry', 'retry')
        self.journal([live, retry])
        events.atomic(retry['done_file'], {'run_id': 'retry', 'status': 'failed', 'exit_code': 2})
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertEqual(len(self.receipts()), 2)
        self.assertEqual(len({r[1]['event_key'] for r in self.receipts()}), 2)
        self.assertIsNone(retry_proc.poll())

    def test_new_attempt_ignores_old_done_marker_while_alive(self):
        proc, live = self.worker()
        path=Path(live['done_file'])
        events.atomic(path, {'run_id': live['run_id'], 'status': 'succeeded', 'exit_code': 0})
        os.utime(str(path), (time.time()-3600, time.time()-3600))
        self.journal([live])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())
        self.assertIsNone(proc.poll())

    def test_run_id_mismatch_does_not_finish_live_producer(self):
        _, live = self.worker()
        events.atomic(live['done_file'], {'run_id': 'other-attempt', 'status': 'succeeded'})
        self.journal([live]); self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())

    @patch.dict(os.environ, LEMVO_EXIT_GRACE_SEC='0')
    def test_partial_json_waits_then_died_producer_is_execution_failure(self):
        proc, live = self.worker()
        Path(live['done_file']).write_text('{"run_id": "r1", "status": "succ')
        self.journal([live])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())
        proc.terminate(); proc.wait()
        self.assertEqual(self.reconcile(), 'ENDED')
        self.assertEqual(self.receipts()[0][1]['status'], 'failed')

    def test_empty_or_nonterminal_json_does_not_advance_live_producer(self):
        _, live = self.worker()
        self.journal([live])
        for text in ('', '{}', '{"status": "running"}'):
            Path(live['done_file']).write_text(text)
            self.assertEqual(self.reconcile(), 'PENDING worker')
            self.assertFalse(self.receipts())

    def test_timeout_receipt_keeps_producer_identity(self):
        proc, live = self.worker()
        live.update(started_epoch=time.time()-10, timeout_min=.01)
        path=self.journal([live]); before=path.read_bytes()
        self.assertEqual(self.reconcile(), 'EVENTS')
        receipt=self.receipts()[0][1]
        self.assertEqual(receipt['status'], 'timed_out')
        self.assertEqual(receipt['pid'], proc.pid)
        self.assertEqual(receipt['pid_start'], live['pid_start'])
        self.assertIsNone(proc.poll())
        self.consume()
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertEqual(path.read_bytes(), before)

    def test_finished_marker_with_live_pid_delivers_once_and_keeps_identity(self):
        proc, live=self.worker()
        events.atomic(live['done_file'], {'run_id':'r1', 'status':'succeeded','exit_code':0})
        path=self.journal([live]); before=path.read_bytes()
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.consume()
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertEqual(path.read_bytes(), before)
        self.assertIsNone(proc.poll())
        self.assertEqual(len(self.receipts()),1)

    @patch.dict(os.environ, LEMVO_EXIT_GRACE_SEC='0')
    def test_unknown_and_malformed_dead_events_do_not_repeat_each_poll(self):
        _, live=self.worker()
        malformed=self.p/'malformed.json'; malformed.write_text('{"status":')
        self.journal([live, {'name':'unobservable','run_id':'u',
                    'started_epoch':time.time()-10000,'done_file':str(self.p/'missing')},
                    {'name':'partial-dead','run_id':'bad','pid':99999999,
                     'done_file':str(malformed)}])
        self.assertEqual(self.reconcile(),'EVENTS')
        self.assertEqual({r[1]['status'] for r in self.receipts()},{'unknown','failed'})
        self.consume()
        for _ in range(3): self.assertEqual(self.reconcile(),'PENDING worker')
        self.assertEqual(len(self.receipts()),2)

    def test_all_terminal_controller_keeps_legacy_archive_contract(self):
        self.state(); self.journal([self.terminal()])
        result=self.call('advance', FAKE_KIND='construct')
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(len(self.calls()),1)
        self.assertFalse((self.p/'.lemvo-jobs.json').exists())
        self.assertTrue(list(self.p.glob('.lemvo-jobs.json.pending-receipt-*')))
        self.assertEqual(len(self.receipts()),1)
        self.assertTrue(self.receipts()[0][1]['consumed'])

    def test_advance_mixed_event_delivers_once_without_detaching_live_job(self):
        self.state(); worker, live=self.worker()
        jobs=self.journal([live,self.terminal()]); before=jobs.read_bytes()
        result=self.call('advance', FAKE_KIND='construct')
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(len(self.calls()),1)
        message = self.calls()[0]['message']
        self.assertEqual(message.count('DELIVERED JOB RECEIPTS:'), 1)
        packet = json.loads(message.split('DELIVERED JOB RECEIPTS:', 1)[1].splitlines()[1])
        self.assertEqual([(r['run_id'], r['status'], r['exit_code']) for r in packet],
                         [('r2', 'failed', 2)])
        self.assertEqual(jobs.read_bytes(),before)
        self.assertIsNone(worker.poll())
        result=self.call('advance', FAKE_KIND='construct')
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(len(self.calls()),1, 'Consumed failure must not re-wake a live batch')

    def test_real_controller_wait_is_zero_calls_then_event_wakes_once(self):
        self.state(); worker, live=self.worker()
        other, branch=self.worker('branch','r2')
        jobs=self.journal([live,branch]); before=jobs.read_bytes()
        controller=self.start('--engine','claude','--mode','unattended',FAKE_KIND='construct')
        self.assertTrue(self.until(lambda:(self.p/'.lemvo-status').exists()))
        time.sleep(.35)
        self.assertFalse(self.calls(), 'A live producer wait must not enter the model')
        events.atomic(branch['done_file'], {'run_id':'r2','status':'failed','exit_code':2})
        self.assertTrue(self.until(lambda:len(self.calls())==1))
        self.assertTrue(self.until(lambda:bool(self.receipts()) and self.receipts()[0][1]['consumed']))
        time.sleep(.4)
        self.assertEqual(len(self.calls()),1)
        self.assertEqual(jobs.read_bytes(),before)
        self.assertIsNone(worker.poll()); self.assertIsNone(other.poll())
        self.assertIsNone(controller.poll())


    def test_blank_harvest_summary_does_not_swallow_result_or_fabricate_success(self):
        done = self.p / 'blank_done.json'
        events.atomic(done, {'run_id': 'b1', 'status': 'succeeded', 'exit_code': 0})
        self.journal([
            {'name': 'blank-with-done', 'run_id': 'b1', 'status': 'running',
             'harvest_summary': '', 'done_path': str(done), 'started_epoch': time.time() - 1000},
            {'name': 'blank-no-done', 'run_id': 'b2', 'status': 'running',
             'harvest_summary': '', 'started_epoch': time.time() - 1000},
        ])
        res = self.reconcile()
        self.assertEqual(res, 'ENDED')
        by_run = {r['run_id']: r for _, r in self.receipts()}
        self.assertEqual(by_run['b1']['status'], 'succeeded')
        self.assertEqual(by_run['b2']['status'], 'unknown')

    def test_result_path_plain_progress_text_never_declares_succeeded(self):
        prog = self.p / 'progress.txt'
        prog.write_text('training step 3 / 100', encoding='utf-8')
        _, live = self.worker()
        live.pop('done_file', None)
        live['result_path'] = str(prog)
        self.journal([live])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())

        # Stale PID-less progress text transitions to unknown, never succeeded
        self.journal([{'name': 'prog-stale', 'run_id': 'p2', 'result_path': str(prog),
                       'started_epoch': time.time() - 1000}])
        self.assertEqual(self.reconcile(), 'ENDED')
        rcpts = self.receipts()
        self.assertEqual(len(rcpts), 1)
        self.assertEqual(rcpts[0][1]['status'], 'unknown')
        self.assertNotEqual(rcpts[0][1]['status'], 'succeeded')

    def test_sentinel_path_not_preempted_by_intermediate_result_path(self):
        prog = self.p / 'progress.txt'
        prog.write_text('training step 3 / 100', encoding='utf-8')
        worker, live = self.worker()
        live['result_path'] = str(prog)
        self.journal([live])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())

    def test_resumed_live_job_ignores_unattributed_prior_failed_marker(self):
        proc, _ = self.worker()
        rstart = events.identity(proc.pid)['start']
        ff = self.p / 'failed.json'
        events.atomic(ff, {'run_id': 'r-res', 'status': 'failed', 'exit_code': 1})
        self.journal([{'name': 'resumed', 'run_id': 'r-res', 'pid': 99999999, 'pid_start': '1',
                       'resume_pid': proc.pid, 'resume_pid_start': rstart,
                       'failed_file': str(ff), 'started_epoch': time.time() - 100}])
        self.assertEqual(self.reconcile(), 'PENDING resumed')
        self.assertFalse(self.receipts())
        states = json.loads((self.p / '.lemvo-jobstates.json').read_text(encoding='utf-8'))
        self.assertEqual(states[0]['pid'], proc.pid)
        self.assertTrue(states[0]['producer_alive'])

    def test_unbound_resume_pid_rejected_without_corroboration(self):
        proc = subprocess.Popen(['sleep', '30'])
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        self.journal([{'name': 'unbound', 'run_id': 'u1', 'pid': 99999999, 'pid_start': '1',
                       'resume_pid': proc.pid, 'started_epoch': time.time() - 100}])
        self.assertEqual(self.reconcile(), 'ENDED')
        states = json.loads((self.p / '.lemvo-jobstates.json').read_text(encoding='utf-8'))
        self.assertFalse(states[0]['producer_alive'])
        self.assertTrue(states[0].get('unbound_resume_pid'))

    def test_corroborated_unbound_resume_pid_accepted_when_cmdline_matches(self):
        proc = subprocess.Popen(['python3', '-c', 'import time; time.sleep(30)', 'unique_run_v10d_token'])
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        self.journal([{'name': 'corrob', 'run_id': 'unique_run_v10d_token',
                       'pid': 99999999, 'pid_start': '1',
                       'resume_pid': proc.pid, 'started_epoch': time.time() - 100}])
        self.assertEqual(self.reconcile(), 'PENDING corrob')
        states = json.loads((self.p / '.lemvo-jobstates.json').read_text(encoding='utf-8'))
        self.assertTrue(states[0]['producer_alive'])
        self.assertEqual(states[0]['pid'], proc.pid)

    def test_resumed_exit_prefers_attributed_marker_over_prior_unattributed_marker(self):
        proc = subprocess.Popen(['python3', '-c', 'import time; time.sleep(30)'])
        rstart = events.identity(proc.pid)['start']
        proc.terminate()
        proc.wait(timeout=5)
        # Forward: unattributed prior FAILED vs attributed current DONE
        df = self.p / 'done_fwd.json'
        ff = self.p / 'fail_fwd.json'
        events.atomic(ff, {'run_id': 'r-fwd', 'status': 'failed', 'exit_code': 1})
        events.atomic(df, {'run_id': 'r-fwd', 'status': 'succeeded', 'pid': proc.pid, 'pid_start': rstart, 'metrics': {'acc': 0.81}})
        self.journal([{'name': 'fwd', 'run_id': 'r-fwd', 'pid': 99999999, 'pid_start': '1',
                       'resume_pid': proc.pid, 'resume_pid_start': rstart,
                       'done_file': str(df), 'failed_file': str(ff), 'started_epoch': time.time() - 10}])
        self.assertEqual(self.reconcile(), 'DONE')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][1]['status'], 'succeeded')

        # Reverse: unattributed prior DONE vs attributed current FAILED -> failed
        (self.p / '.lemvo-receipts').mkdir(exist_ok=True)
        for p in (self.p / '.lemvo-receipts').glob('*.json'):
            p.unlink()
        dr = self.p / 'done_rev.json'
        fr = self.p / 'fail_rev.json'
        events.atomic(dr, {'run_id': 'r-rev', 'status': 'succeeded', 'metrics': {'acc': 0.99}})
        events.atomic(fr, {'run_id': 'r-rev', 'status': 'failed', 'exit_code': 2, 'pid': proc.pid, 'pid_start': rstart})
        self.journal([{'name': 'rev', 'run_id': 'r-rev', 'pid': 99999999, 'pid_start': '1',
                       'resume_pid': proc.pid, 'resume_pid_start': rstart,
                       'done_file': str(dr), 'failed_file': str(fr), 'started_epoch': time.time() - 10}])
        self.assertEqual(self.reconcile(), 'ENDED')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][1]['status'], 'failed')

    def test_separate_sentinel_done_file_harvests_result_file_metrics(self):
        proc = subprocess.Popen(['python3', '-c', 'import sys; sys.exit(0)'])
        proc.wait(timeout=5)
        done_p = self.p / 'DONE'
        res_p = self.p / 'actual-metrics.json'
        done_p.write_text('ok\n', encoding='utf-8')
        events.atomic(res_p, {'accuracy': 0.78, 'split': 'val'})
        self.journal([{'name': 'sep', 'run_id': 'r-sep', 'pid': 99999999, 'pid_start': '1',
                       'done_file': str(done_p), 'result_file': str(res_p),
                       'accept_cached_markers': True}])
        self.assertEqual(self.reconcile(), 'DONE')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][1]['status'], 'succeeded')
        self.assertEqual(recs[0][1]['result_file'], str(res_p))
        self.assertEqual(recs[0][1]['metrics'], {'accuracy': 0.78})
        self.assertEqual(recs[0][1]['result'].get('split'), 'val')

    @patch.dict(os.environ, LEMVO_EXIT_GRACE_SEC='0')
    def test_done_sentinel_does_not_mask_incomplete_missing_or_failed_result_file(self):
        cases = [
            ('incomplete', '{"metrics":', 'ENDED', 'failed', 'corrupt_result'),
            ('missing', None, 'ENDED', 'ended', 'missing_result_file'),
            ('failed', '{"status":"failed","exit_code":1}', 'ENDED', 'failed', 'status'),
        ]
        for label, body, exp_tag, exp_status, exp_key in cases:
            case_dir = self.p / ('case_' + label)
            case_dir.mkdir(exist_ok=True)
            done_p = case_dir / 'DONE'
            done_p.write_text('done\n', encoding='utf-8')
            res_p = case_dir / 'metrics.json'
            if body is not None:
                res_p.write_text(body, encoding='utf-8')
            rdir = case_dir / 'receipts'
            jpath = case_dir / 'jobs.json'
            spath = case_dir / 'states.json'
            jpath.write_text(json.dumps([{
                'name': label, 'run_id': 'r-' + label, 'pid': 99999998, 'pid_start': '1',
                'done_file': str(done_p), 'result_file': str(res_p), 'accept_cached_markers': True,
            }]), encoding='utf-8')
            tag = events.reconcile(jpath, spath, rdir)
            self.assertEqual(tag, exp_tag, label)
            recs = [json.loads(x.read_text(encoding='utf-8')) for x in sorted(rdir.glob('*.json'))]
            self.assertEqual(len(recs), 1, label)
            self.assertEqual(recs[0]['status'], exp_status, label)
            self.assertIsNone(recs[0].get('metrics'), label)
            self.assertIn(exp_key, recs[0].get('result') or {}, label)

        # Live producer with DONE sentinel but half-written metrics.json stays running
        proc, live = self.worker()
        done_live = self.p / 'LIVE_DONE'
        res_live = self.p / 'live_metrics.json'
        done_live.write_text('done\n', encoding='utf-8')
        res_live.write_text('{"metrics":', encoding='utf-8')
        live['done_file'] = str(done_live)
        live['result_file'] = str(res_live)
        live['accept_cached_markers'] = True
        self.journal([live])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertFalse(self.receipts())

    def test_event_wait_register_and_reconcile_bidirectional_sync(self):
        proc = subprocess.Popen(['python3', '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        ew_mod = base.TEMPLATES / 'event-wait.py'
        done_path = self.p / 'experiments' / 'arm-sync-1' / 'ARM_DONE.json'
        reg = subprocess.run(
            [sys.executable, str(ew_mod), 'register', '--root', str(self.p),
             '--pid', str(proc.pid), '--job-id', 'arm-sync-1', '--done', str(done_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        reg_doc = json.loads(reg.stdout)
        self.assertEqual(reg_doc['job_id'], 'arm-sync-1')
        lj = self.p / '.lemvo-jobs.json'
        self.assertTrue(lj.is_file())
        lj_rows = json.loads(lj.read_text(encoding='utf-8'))
        self.assertEqual(lj_rows[0]['run_id'], 'arm-sync-1')
        self.assertEqual(lj_rows[0]['pid'], proc.pid)

        # Simulate split-brain: remove .lemvo-jobs.json while .runtime-events/jobs.json stays.
        lj.unlink()
        self.assertEqual(self.reconcile(), 'PENDING arm-sync-1')
        self.assertTrue(lj.is_file())

        done_path.parent.mkdir(parents=True, exist_ok=True)
        events.atomic(done_path, {'run_id': 'arm-sync-1', 'status': 'succeeded', 'metrics': {'acc': 0.87}})
        proc.terminate()
        proc.wait(timeout=5)
        self.assertEqual(self.reconcile(), 'DONE')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][1]['run_id'], 'arm-sync-1')
        self.assertEqual(recs[0][1]['metrics'], {'acc': 0.87})

        # After archive/unlink of .lemvo-jobs.json, already-receipted job is NOT resurrected.
        lj.unlink()
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertFalse(lj.exists())

    def test_multi_done_and_multi_failed_parity_with_event_wait(self):
        spec_ew = importlib.util.spec_from_file_location('ew_multi', str(base.TEMPLATES / 'event-wait.py'))
        ew_mod = importlib.util.module_from_spec(spec_ew)
        spec_ew.loader.exec_module(ew_mod)

        # 1. Partial done_files stays PENDING; all done_files triggers succeeded
        proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        rt = ew_mod.Runtime(self.p)
        job = rt.register(proc.pid, job_id='multi-done', done=['ONE', 'TWO'], failed=['F1', 'F2'])
        (self.p / 'ONE').write_text('done\n', encoding='utf-8')
        self.assertIsNone(rt.event(job))
        self.assertEqual(self.reconcile(), 'PENDING multi-done')
        self.assertFalse(self.receipts())
        (self.p / 'TWO').write_text('done\n', encoding='utf-8')
        self.assertEqual(rt.event(job)['state'], 'completed')
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertEqual([r[1]['status'] for r in self.receipts()], ['succeeded'])

        # 2. Second failed_files marker triggers failed even while producer is alive
        p_fail = self.p / 'sub_fail'
        p_fail.mkdir()
        proc2 = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc2.terminate() if proc2.poll() is None else None, proc2.wait()))
        rt2 = ew_mod.Runtime(p_fail)
        job2 = rt2.register(proc2.pid, job_id='multi-fail', done=['ONE', 'TWO'], failed=['F1', 'F2'])
        (p_fail / 'F2').write_text('failed\n', encoding='utf-8')
        self.assertEqual(rt2.event(job2)['state'], 'failed')
        tag2 = events.reconcile(p_fail / '.lemvo-jobs.json', p_fail / 'states.json', p_fail / '.lemvo-receipts')
        self.assertEqual(tag2, 'EVENTS')
        recs2 = [json.loads(x.read_text(encoding='utf-8')) for x in (p_fail / '.lemvo-receipts').glob('*.json')]
        self.assertEqual(len(recs2), 1)
        self.assertEqual(recs2[0]['status'], 'failed')
        self.assertEqual(recs2[0]['failed_file'], str((p_fail / 'F2').resolve()))

        # 3. Dead producer with only ONE of TWO done_files is ended (incomplete group), never succeeded
        p_inc = self.p / 'sub_inc'
        p_inc.mkdir()
        proc3 = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc3.terminate() if proc3.poll() is None else None, proc3.wait()))
        rt3 = ew_mod.Runtime(p_inc)
        rt3.register(proc3.pid, job_id='partial-dead', done=['ONE', 'TWO'])
        (p_inc / 'ONE').write_text('done\n', encoding='utf-8')
        proc3.terminate()
        proc3.wait(timeout=5)
        with patch.dict(os.environ, LEMVO_EXIT_GRACE_SEC='0'):
            tag3 = events.reconcile(p_inc / '.lemvo-jobs.json', p_inc / 'states.json', p_inc / '.lemvo-receipts')
        self.assertEqual(tag3, 'ENDED')
        recs3 = [json.loads(x.read_text(encoding='utf-8')) for x in (p_inc / '.lemvo-receipts').glob('*.json')]
        self.assertEqual(len(recs3), 1)
        self.assertEqual(recs3[0]['status'], 'ended')
        self.assertEqual((recs3[0].get('result') or {}).get('reason'), 'incomplete_done_files_group')

    @patch.dict(os.environ, LEMVO_EXIT_GRACE_SEC='0')
    def test_crash_before_mirror_dead_markerless_producer_emits_ended_once(self):
        spec_ew = importlib.util.spec_from_file_location('ew_crash', str(base.TEMPLATES / 'event-wait.py'))
        ew_mod = importlib.util.module_from_spec(spec_ew)
        spec_ew.loader.exec_module(ew_mod)
        rt = ew_mod.Runtime(self.p)
        proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc.terminate() if proc.poll() is None else None, proc.wait()))
        def _boom(_job):
            raise RuntimeError('interrupted before mirror')
        rt._sync_to_lemvo_jobs = _boom
        with self.assertRaises(RuntimeError):
            rt.register(proc.pid, job_id='crash-job', done=['DONE'])
        self.assertFalse((self.p / '.lemvo-jobs.json').exists())
        proc.terminate()
        proc.wait(timeout=5)
        self.assertEqual(self.reconcile(), 'ENDED')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][1]['status'], 'ended')
        self.consume()
        (self.p / '.lemvo-jobs.json').unlink()
        self.assertEqual(self.reconcile(), 'DONE')
        self.assertFalse((self.p / '.lemvo-jobs.json').exists())
        self.assertEqual(len(self.receipts()), 1)

    def test_state_field_failures_attribution_sentinel_result_and_shared_pid_jobs(self):
        spec_ew = importlib.util.spec_from_file_location('ew_v302', str(base.TEMPLATES / 'event-wait.py'))
        ew_mod = importlib.util.module_from_spec(spec_ew)
        spec_ew.loader.exec_module(ew_mod)

        # 1. JSON with state=failed / state=oom / exit_code=2 -> failed across both event-wait and job-events
        for label, payload in (
            ('state_failed', {'run_id': 'j-state-f', 'state': 'failed'}),
            ('state_oom', {'run_id': 'j-state-o', 'state': 'oom'}),
            ('exitnonzero', {'run_id': 'j-exit2', 'exit_code': 2}),
        ):
            sub = self.p / label
            sub.mkdir()
            proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
            self.addCleanup(lambda p=proc: (p.terminate() if p.poll() is None else None, p.wait()))
            rt = ew_mod.Runtime(sub)
            job = rt.register(proc.pid, job_id=payload['run_id'], done=['result.json'])
            (sub / 'result.json').write_text(json.dumps(payload), encoding='utf-8')
            self.assertEqual(rt.event(job)['state'], 'failed', label)
            tag = events.reconcile(sub / '.lemvo-jobs.json', sub / 'states.json', sub / '.lemvo-receipts')
            self.assertEqual(tag, 'EVENTS', label)
            recs = [json.loads(x.read_text(encoding='utf-8')) for x in (sub / '.lemvo-receipts').glob('*.json')]
            self.assertEqual([r['status'] for r in recs], ['failed'], label)

        # 2. Stale run_id & DONE + half-written result_file stay pending across both layers
        for label in ('stale', 'sentinel_result'):
            sub = self.p / label
            sub.mkdir()
            proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
            self.addCleanup(lambda p=proc: (p.terminate() if p.poll() is None else None, p.wait()))
            rt = ew_mod.Runtime(sub)
            if label == 'stale':
                job = rt.register(proc.pid, job_id='current', done=['result.json'])
                (sub / 'result.json').write_text(json.dumps({'run_id': 'previous', 'status': 'completed'}), encoding='utf-8')
            else:
                job = rt.register(proc.pid, job_id='current', done=['DONE'])
                rows = json.loads((sub / '.lemvo-jobs.json').read_text(encoding='utf-8'))
                rows[0]['result_file'] = str(sub / 'result.json')
                (sub / '.lemvo-jobs.json').write_text(json.dumps(rows), encoding='utf-8')
                (sub / 'DONE').write_text('ok\n', encoding='utf-8')
                (sub / 'result.json').write_text('{"score":', encoding='utf-8')
            self.assertIsNone(rt.event(job), label)
            tag = events.reconcile(sub / '.lemvo-jobs.json', sub / 'states.json', sub / '.lemvo-receipts')
            self.assertEqual(tag, 'PENDING current', label)
            self.assertFalse(list((sub / '.lemvo-receipts').glob('*.json')), label)

        # 3. Re-register clearing failed_file and interrupted A -> A+B update heal cleanly
        sub_rr = self.p / 'reregister'
        sub_rr.mkdir()
        proc_rr = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc_rr.terminate() if proc_rr.poll() is None else None, proc_rr.wait()))
        rt_rr = ew_mod.Runtime(sub_rr)
        job_rr = rt_rr.register(proc_rr.pid, job_id='current', done=['OLD'], failed=['FOLD'])
        job_rr = rt_rr.register(proc_rr.pid, job_id='current', done=['NEW'])
        (sub_rr / 'FOLD').write_text('old failure\n', encoding='utf-8')
        self.assertIsNone(rt_rr.event(job_rr))
        self.assertEqual(events.reconcile(sub_rr / '.lemvo-jobs.json', sub_rr / 's.json', sub_rr / '.lemvo-receipts'), 'PENDING current')

        sub_part = self.p / 'partial_mirror'
        sub_part.mkdir()
        proc_p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc_p.terminate() if proc_p.poll() is None else None, proc_p.wait()))
        rt_p = ew_mod.Runtime(sub_part)
        rt_p.register(proc_p.pid, job_id='train', done=['A'])
        rt_p._sync_to_lemvo_jobs = lambda _j: (_ for _ in ()).throw(OSError('crash'))
        with self.assertRaises(OSError):
            rt_p.register(proc_p.pid, job_id='train', done=['A', 'B'])
        (sub_part / 'A').write_text('done\n', encoding='utf-8')
        self.assertEqual(events.reconcile(sub_part / '.lemvo-jobs.json', sub_part / 's.json', sub_part / '.lemvo-receipts'), 'PENDING train')

        # 4. Shared PID with separate job_ids ('train' and 'eval') keeps distinct entries and delivers 'eval'
        sub_sp = self.p / 'shared_pid'
        sub_sp.mkdir()
        proc_sp = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (proc_sp.terminate() if proc_sp.poll() is None else None, proc_sp.wait()))
        rt_sp = ew_mod.Runtime(sub_sp)
        rt_sp.register(proc_sp.pid, job_id='train', done=['TRAIN'])
        rt_sp.register(proc_sp.pid, job_id='eval', done=['EVAL'])
        (sub_sp / 'EVAL').write_text('ok\n', encoding='utf-8')
        tag_sp = events.reconcile(sub_sp / '.lemvo-jobs.json', sub_sp / 's.json', sub_sp / '.lemvo-receipts')
        self.assertEqual(tag_sp, 'EVENTS')
        recs_sp = [json.loads(x.read_text(encoding='utf-8')) for x in (sub_sp / '.lemvo-receipts').glob('*.json')]
        self.assertEqual([(r.get('run_id'), r.get('status')) for r in recs_sp], [('eval', 'succeeded')])

    def test_v309_opd_milestone_receipt_while_wrapper_alive_coalesce_dedup_retract(self):
        exp_dir = self.p / 'experiments' / 'star6k_v1'
        exp_dir.mkdir(parents=True)
        worker, live = self.worker('scale300-v2', 'scale300-v2')
        live['done_file'] = str(exp_dir / 'scale300-v2-done.json')
        arm1 = exp_dir / 'arm1-dev.json'
        arm2 = exp_dir / 'arm2-dev.json'
        events.atomic(arm1, {'arm_id': 'arm1_seed42', 'attempt': 1, 'status': 'succeeded', 'split': 'dev298', 'comparison': 'arm1 vs base(39)', 'metrics': {'both_correct': 36}})
        events.atomic(arm2, {'arm_id': 'arm2_seed42', 'attempt': 1, 'status': 'succeeded', 'split': 'dev298', 'comparison': 'arm2 vs base(39)', 'metrics': {'both_correct': 37}})
        prog = exp_dir / 'scale300-progress.json'
        events.atomic(prog, {
            'run_id': 'scale300-v2',
            'steps_completed': 100,
            'total_arms': 4,
            'completed_results': ['experiments/star6k_v1/arm1-dev.json', 'experiments/star6k_v1/arm2-dev.json'],
            'unstarted_remaining': ['arm3_seed43', 'arm4_seed43'],
        })
        self.journal([live])

        # Wrapper stays alive, yet completed logical arms coalesce into ONE milestone receipt
        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertIsNone(worker.poll())
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        ms_rec = recs[0][1]
        self.assertEqual(ms_rec['trigger'], 'job-milestone')
        self.assertEqual(ms_rec['status'], 'milestone')
        self.assertEqual(ms_rec['milestone_count'], 2)
        self.assertEqual([m['milestone_id'] for m in ms_rec['milestones']], ['arm1_seed42', 'arm2_seed42'])
        self.assertEqual(ms_rec['unstarted_remaining'], ['arm3_seed43', 'arm4_seed43'])

        # Check runtime-support formatting for [MILESTONE]
        sup_spec = importlib.util.spec_from_file_location('rt_sup_ms', str(base.TEMPLATES / 'runtime-support.py'))
        sup_mod = importlib.util.module_from_spec(sup_spec)
        sup_spec.loader.exec_module(sup_mod)
        fmt_p = self.p / 'fmt_ms.md'
        sup_mod.receipts_format(str(fmt_p), [str(recs[0][0])])
        fmt_txt = fmt_p.read_text(encoding='utf-8')
        self.assertIn('[MILESTONE]', fmt_txt)
        self.assertIn('arm1_seed42', fmt_txt)
        self.assertIn('arm3_seed43', fmt_txt)

        # Consuming + ordinary step-count change + fresh subprocess restart produces ZERO duplicates
        self.consume()
        events.atomic(prog, {
            'run_id': 'scale300-v2',
            'steps_completed': 180,
            'total_arms': 4,
            'completed_results': ['experiments/star6k_v1/arm1-dev.json', 'experiments/star6k_v1/arm2-dev.json'],
            'unstarted_remaining': ['arm3_seed43', 'arm4_seed43'],
        })
        r_sub = subprocess.run(
            [sys.executable, str(base.TEMPLATES / 'job-events.py'),
             'reconcile', str(self.p / '.lemvo-jobs.json'),
             str(self.p / '.lemvo-jobstates.json'), str(self.p / '.lemvo-receipts')],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        self.assertEqual(r_sub.stdout.strip(), 'PENDING scale300-v2')
        self.assertEqual(len(self.receipts()), 1)

        # Retracting arm2 emits a retraction milestone receipt with supersedes_fingerprint
        events.atomic(arm2, {'arm_id': 'arm2_seed42', 'attempt': 1, 'status': 'retracted', 'retracted': True, 'split': 'dev298', 'metrics': {'both_correct': 37}})
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs2 = sorted(self.receipts(), key=lambda x: x[1].get('ended_epoch', 0))
        self.assertEqual(len(recs2), 2)
        ret_rec = [r for _, r in recs2 if r.get('has_retraction')][0]
        self.assertEqual(ret_rec['milestones'][0]['milestone_id'], 'arm2_seed42')
        self.assertTrue(ret_rec['milestones'][0]['retracted'])
        self.assertTrue(ret_rec['milestones'][0].get('supersedes_fingerprint'))

    def test_v371_milestone_batch_shows_late_retraction_before_confirmation(self):
        support = events._lc.load_sibling(events.__file__, 'runtime-support.py')
        arms = [dict(milestone_id='arm-%02d' % i, fingerprint=str(i), status='completed',
                     result_path='results/%02d.json' % i, metrics={'score': i})
                for i in range(1, 11)]
        arms[8].update(status='retracted', retracted=True, metrics={'detail': 'x' * 5000})
        job = dict(run_id='sweep', name='wrapper')
        row = dict(job, producer_alive=True, _extracted_milestones=arms)
        self.assertEqual(events.publish_milestones([job], [row], self.p / '.lemvo-receipts', self.p), 1)
        (path, receipt), = self.receipts()
        out = self.p / 'receipt-input.md'
        support.receipts_format(out, [path])
        rendered = out.read_text(encoding='utf-8')
        self.assertEqual(rendered.count('arm='), len(arms))
        self.assertIn('arm=arm-09 status=retracted retracted=True', rendered)
        self.assertIn('results/09.json', rendered)
        self.assertIn('arm=arm-10 status=completed', rendered)
        self.assertIn(str(path), rendered)
        self.assertIn('milestones[8]', rendered)
        self.assertNotIn('x' * 400, rendered)
        self.assertFalse(events.load(path)['consumed'])
        batch = self.p / 'job-batch.list'
        batch.write_text(str(path) + '\n', encoding='utf-8')
        support.receipts_consume(batch)
        self.assertEqual(events.load(path), dict(receipt, consumed=True))

    def test_v309_decoding_executable_alternative_one_shot_advisory_no_autokill(self):
        (self.p / 'scripts').mkdir()
        cand_py = self.p / 'scripts' / 'eval_grounded_steps_policy.py'
        cand_py.write_text('print("candidate eval script")\n', encoding='utf-8')
        worker, live = self.worker('rhbench-4b', 'rhbench-4b')
        live['started_epoch'] = time.time() - 7200.0
        self.journal([live])

        self.assertEqual(self.reconcile(), 'EVENTS')
        self.assertIsNone(worker.poll(), 'Authorized long baseline must never be auto-killed')
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        adv = recs[0][1]
        self.assertEqual(adv['trigger'], 'runtime-advisory')
        self.assertEqual(adv['advisory_kind'], 'executable_alternative_available')
        self.assertIn('scripts/eval_grounded_steps_policy.py', adv['alternatives']['unvalidated_candidate_scripts'])

        # Strictly one-shot: consumed advisory never re-emits on repeated polls
        self.consume()
        for _ in range(2):
            self.assertEqual(self.reconcile(), 'PENDING rhbench-4b')
        self.assertEqual(len(self.receipts()), 1)
        self.assertIsNone(worker.poll())

    def test_v309_emit_milestone_cli_and_severe_eta_deviation_one_shot(self):
        worker, live = self.worker('slow-bench', 'slow-bench')
        live['started_epoch'] = time.time() - 1000.0
        live['expected_duration_sec'] = 1200.0
        ms_file = self.p / 'slow-progress.json'
        live['progress_file'] = str(ms_file)
        subprocess.run(
            [sys.executable, str(base.TEMPLATES / 'job-events.py'),
             'emit-milestone', '--file', str(ms_file), '--run-id', 'slow-bench',
             '--milestone-id', 'arm_fast', '--attempt', '1',
             '--metrics-json', '{"acc": 0.61}', '--unstarted-json', '["arm_next"]'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        doc = json.loads(ms_file.read_text(encoding='utf-8'))
        doc['completed_units'] = 5
        doc['total_units'] = 100
        events.atomic(ms_file, doc)
        self.journal([live])

        self.assertEqual(self.reconcile(), 'EVENTS')
        recs = [r for _, r in self.receipts()]
        triggers = {r.get('trigger') for r in recs}
        self.assertIn('job-milestone', triggers)
        self.assertIn('runtime-advisory', triggers)
        adv = next(r for r in recs if r.get('trigger') == 'runtime-advisory')
        self.assertEqual(adv['advisory_kind'], 'severe_eta_deviation')
        self.consume()
        self.assertEqual(self.reconcile(), 'PENDING slow-bench')
        self.assertEqual(len(self.receipts()), 2)
        self.assertIsNone(worker.poll())

    def test_archived_retry_does_not_resurrect_old_writer(self):
        mirror = self.p / '.lemvo-jobs.json'
        receipts = self.p / '.lemvo-receipts'
        rt = self.p / '.runtime-events/jobs.json'
        rt.parent.mkdir(exist_ok=True)
        receipts.mkdir(exist_ok=True)
        path = self.p / 'shared.json'
        events.atomic(path, {'accuracy': .8})
        old = dict(job_id='old', pid=8000001, start='100', registered_at=1,
                   result_file=str(path), done_files=[str(path)])
        new = dict(old, job_id='new', pid=8000002, start='200', registered_at=2)
        events.atomic(rt, [old, new])
        events.atomic(receipts / 'new.json', dict(new, pid_start='200', status='succeeded'))
        for _ in range(4):
            self.assertFalse(events.sync_runtime_event_jobs(mirror, receipts))
            self.assertFalse(mirror.exists())
        # A fresh attempt sharing the same output must still get through.
        events.atomic(rt, [old, new, dict(old, job_id='next', pid=8000003, start='300', registered_at=3)])
        self.assertTrue(events.sync_runtime_event_jobs(mirror, receipts))
        self.assertEqual([j['job_id'] for j in events.load(mirror, [])], ['next'])

    def test_v309_sync_runtime_event_jobs_skips_lemvo_mirror_echo(self):
        worker, live = self.worker('worker', 'r1')
        jobs = self.journal([live])
        before = jobs.read_bytes()
        rt_dir = self.p / '.runtime-events'
        rt_dir.mkdir(parents=True, exist_ok=True)
        events.atomic(rt_dir / 'jobs.json', [{
            'job_id': 'lemvo:r1:' + str(live['pid_start']),
            'run_id': 'r1',
            'pid': live['pid'],
            'start': live['pid_start'],
            'label': 'worker',
            'done_files': [live['done_file']],
            'source_path': str(self.p / '.lemvo-jobs.json'),
        }])
        self.assertEqual(self.reconcile(), 'PENDING worker')
        self.assertEqual(jobs.read_bytes(), before)
        self.assertIsNone(worker.poll())

    def test_v3010_milestone_size_state_dict_metrics_and_retraction_reinstatement_cycle(self):
        worker, live = self.worker('wrapper', 'wrapper')
        ms_file = self.p / 'wrapper-progress.json'
        live['progress_file'] = str(ms_file)
        large_res = self.p / 'large_result.json'
        events.atomic(large_res, {
            'accuracy': 0.91,
            'per_item_predictions': ['x' * 1024 for _ in range(260)],
        })
        empty_res = self.p / 'empty_result.json'
        events.atomic(empty_res, {})
        running_res = self.p / 'running_result.json'
        events.atomic(running_res, {'state': 'running'})
        stub_res = self.p / 'dict_metric_target.json'
        events.atomic(stub_res, {'acc': 0.5, 'note': 'rev1'})
        events.atomic(ms_file, {
            'run_id': 'wrapper',
            'completed_results': {
                'arm_large': str(large_res),
                'arm_empty': str(empty_res),
                'arm_running': str(running_res),
                'arm_dict': {'result_path': str(stub_res), 'acc': 0.1, 'status': 'completed'},
            },
        })
        attempt = events.active_attempt(live)
        items, _, _ = events.extract_milestones(live, attempt, self.p)
        by_id = {it['milestone_id']: it for it in items}
        self.assertEqual(set(by_id.keys()), {'arm_large', 'arm_dict'})
        self.assertEqual(by_id['arm_dict']['metrics'].get('acc'), 0.5)
        fp_rev1 = by_id['arm_dict']['fingerprint']

        events.atomic(stub_res, {'acc': 0.3, 'note': 'rev2'})
        items_rev2, _, _ = events.extract_milestones(live, attempt, self.p)
        by_id2 = {it['milestone_id']: it for it in items_rev2}
        self.assertEqual(by_id2['arm_dict']['metrics'].get('acc'), 0.3)
        self.assertNotEqual(fp_rev1, by_id2['arm_dict']['fingerprint'])

        cyc_file = self.p / 'wrapper-cycle-progress.json'
        live['progress_file'] = str(cyc_file)
        self.journal([live])
        expected = [
            ('completed', 'EVENTS', 1),
            ('completed', 'PENDING wrapper', 1),
            ('retracted', 'EVENTS', 2),
            ('completed', 'EVENTS', 3),
            ('retracted', 'EVENTS', 4),
        ]
        for st, exp_rec, exp_cnt in expected:
            events.emit_milestone(
                cyc_file, 'arm', status=st, attempt='1',
                metrics_json='{"score": 2}', run_id='wrapper',
            )
            self.assertEqual(self.reconcile(), exp_rec)
            self.assertEqual(len(self.receipts()), exp_cnt)
            self.consume()
        self.assertIsNone(worker.poll())

    def test_v3010_jsonl_isolation_autodiscovery_and_content_dedup_advisory(self):
        worker_a, job_a = self.worker('job-a', 'job-a')
        worker_b, job_b = self.worker('job-b', 'job-b')
        shared = self.p / 'shared-milestones.jsonl'
        job_a['milestone_file'] = str(shared)
        job_b['milestone_file'] = str(shared)
        subprocess.run(
            [sys.executable, str(base.TEMPLATES / 'job-events.py'),
             'emit-milestone', '--file', str(shared), '--run-id', 'job-a',
             '--milestone-id', 'arm_a1', '--attempt', '1',
             '--metrics-json', '{"acc": 0.77}', '--unstarted-json', '["arm_a_next"]'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True,
        )
        rows = [json.loads(ln) for ln in shared.read_text(encoding='utf-8').splitlines() if ln.strip()]
        self.assertEqual(rows[0].get('run_id'), 'job-a')
        self.assertEqual(rows[0].get('unstarted_remaining'), ['arm_a_next'])
        self.journal([job_a, job_b])
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs = [r for _, r in self.receipts() if r.get('trigger') == 'job-milestone']
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]['run_id'], 'job-a')
        self.consume()

        # Attempt mismatch rejected
        att_items, _, _ = events.extract_milestones(job_a, {'attempt_id': 2}, self.p)
        self.assertEqual(att_items, [])

        # Auto-discovery requires delimiter boundary (- or _), never matching truncated 8-char prefixes
        w_cf, j_cf = self.worker('campaign-first', 'campaign-first')
        j_cf.pop('progress_file', None)
        events.atomic(self.p / 'campaign-first-progress.json', {'completed_results': {'ok': {'score': 1}}})
        events.atomic(self.p / 'campaign-second-progress.json', {'completed_results': {'leak': {'score': 9}}})
        events.atomic(self.p / 'campaign-firstalpha-progress.json', {'completed_results': {'leak2': {'score': 8}}})
        progs, _ = events._resolve_milestone_sources(j_cf, self.p)
        self.assertEqual([Path(p).name for p in progs], ['campaign-first-progress.json'])

        # Comment-only script produces 0 advisories; runnable script produces exactly 1 across A -> A+B -> B
        (self.p / 'scripts').mkdir(exist_ok=True)
        cand = self.p / 'scripts' / 'candidate_eval.py'
        cand.write_text('# comment-only placeholder\npass\n', encoding='utf-8')
        old_ts = time.time() - 90 * 86400
        os.utime(str(cand), (old_ts, old_ts))
        w_l1, j_l1 = self.worker('long-a', 'long-a')
        w_l2, j_l2 = self.worker('long-b', 'long-b')
        j_l1['started_epoch'] = time.time() - 7200.0
        j_l2['started_epoch'] = time.time() - 7200.0

        self.journal([j_l1])
        self.assertEqual(self.reconcile(), 'PENDING long-a')
        advs = [r for _, r in self.receipts() if r.get('trigger') == 'runtime-advisory' and r.get('advisory_kind') == 'executable_alternative_available']
        self.assertEqual(len(advs), 0)

        cand.write_text('print("runnable candidate eval")\n', encoding='utf-8')
        os.utime(str(cand), (old_ts, old_ts))
        for live_set, pending_lbl in (([j_l1], None), ([j_l1, j_l2], 'PENDING long-a,long-b'), ([j_l2], 'PENDING long-b')):
            self.journal(live_set)
            res = self.reconcile()
            if pending_lbl is None:
                self.assertEqual(res, 'EVENTS')
            else:
                self.assertEqual(res, pending_lbl)
            self.consume()
        advs = [r for _, r in self.receipts() if r.get('trigger') == 'runtime-advisory' and r.get('advisory_kind') == 'executable_alternative_available']
        self.assertEqual(len(advs), 1)
        self.assertIsNone(w_cf.poll())
        self.assertIsNone(w_l1.poll())
        self.assertIsNone(w_l2.poll())
        self.assertIsNone(worker_a.poll())
        self.assertIsNone(worker_b.poll())

    def test_v3011_milestone_parent_ids_distinct_arms_failures_large_stream_and_scope(self):
        # 1. failed_references + nested_run_ids + distinct_arms + retry_container + >1MiB growing JSONL
        w_st, j_st = self.worker('study', 'study')
        ev_jsonl = self.p / 'events.jsonl'
        j_st['milestone_file'] = str(ev_jsonl)
        events.atomic(self.p / 'eval.json', {'status': 'failed', 'exit_code': 137})
        events.emit_milestone(ev_jsonl, 'eval', result_path='eval.json', run_id='study')
        events.atomic(self.p / 'eval2.json', {'exit_code': 1})
        events.emit_milestone(ev_jsonl, 'eval2', result_path='eval2.json', run_id='study')
        self.journal([j_st])
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs = [r for _, r in self.receipts() if r.get('trigger') == 'job-milestone' and r.get('run_id') == 'study']
        self.assertEqual({m['milestone_id']: m['status'] for m in recs[-1]['milestones']}, {'eval': 'failed', 'eval2': 'failed'})
        self.consume()

        # >1 MiB heartbeat noise in shared JSONL must still allow subsequent study milestone
        hb = json.dumps({'run_id': 'other', 'status': 'running', 'completed_units': 9}) + '\n'
        with ev_jsonl.open('a', encoding='utf-8') as stream:
            stream.write(hb * (1048576 // len(hb) + 2))
        events.emit_milestone(ev_jsonl, 'after-1mb', metrics_json='{"acc": 0.8}', run_id='study')
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs2 = [r for _, r in self.receipts() if r.get('trigger') == 'job-milestone' and not r.get('consumed')]
        self.assertEqual([m['milestone_id'] for m in recs2[0]['milestones']], ['after-1mb'])
        self.consume()

        # Distinct arms & nested parent_run_id in completed_results dict sharing parent run_id or child run_ids
        w_n, j_n = self.worker('parent-study', 'parent-study')
        prog_n = self.p / 'parent-progress.json'
        j_n['progress_file'] = str(prog_n)
        refs = {}
        for arm, sc in (('arm_a', 0.9), ('arm_b', 0.1)):
            refs[arm] = arm + '.json'
            events.atomic(self.p / refs[arm], {
                'run_id': 'parent-study-' + arm,
                'parent_run_id': 'parent-study',
                'status': 'succeeded',
                'metrics': {'score': sc},
            })
        events.atomic(prog_n, {'run_id': 'parent-study', 'completed_results': refs})
        self.journal([j_n])
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs_n = [r for _, r in self.receipts() if r.get('run_id') == 'parent-study' and not r.get('consumed')]
        self.assertEqual({m['milestone_id'] for m in recs_n[0]['milestones']}, {'arm_a', 'arm_b'})
        self.consume()

        # Container attempt mismatch rejected via 'attempt' key
        j_att = dict(j_n, attempt_id='2', progress_file=str(self.p / 'retry-progress.json'))
        events.atomic(self.p / 'retry-progress.json', {
            'run_id': 'parent-study', 'attempt': '1',
            'milestones': [{'milestone_id': 'stale-att1', 'metrics': {'acc': 0.5}}],
        })
        att_items, _, _ = events.extract_milestones(j_att, events.active_attempt(j_att), self.p)
        self.assertEqual(att_items, [])

        # Sibling autodiscovery disambiguation (study-long vs study-long-seed2)
        w1, j1 = self.worker('study-long', 'study-long')
        w2, j2 = self.worker('study-long-seed2', 'study-long-seed2')
        events.atomic(self.p / 'study-long-seed2-progress.json', {
            'milestones': [{'milestone_id': 'seed2-done', 'metrics': {'acc': 0.77}}],
        })
        self.journal([j1, j2])
        self.assertEqual(self.reconcile(), 'EVENTS')
        recs_sib = [r for _, r in self.receipts() if not r.get('consumed')]
        self.assertEqual([r['run_id'] for r in recs_sib], ['study-long-seed2'])
        self.consume()

        # >1 MiB identical eval JSON content hash deduplication & split-aware advisory
        (self.p / 'results').mkdir(exist_ok=True)
        (self.p / 'logs').mkdir(exist_ok=True)
        (self.p / 'logs' / 'experiments.jsonl').write_text(
            json.dumps({'exp_id': 'cand-dev', 'run_id': 'cand', 'split': 'dev', 'metric': 0.81, 'status': 'completed'}) + '\n',
            encoding='utf-8',
        )
        big_eval = self.p / 'results' / 'cand-test.json'
        events.atomic(big_eval, {'run_id': 'cand', 'split': 'test', 'accuracy': 0.85, 'pad': ['x' * 1024] * 1050})
        j1['started_epoch'] = time.time() - 7200.0
        pub_counts = []
        for tick in range(3):
            os.utime(str(big_eval), (1700000100 + tick, 1700000100 + tick))
            row_j1 = dict(j1, status='running', producer_alive=True, progress={'elapsed_sec': 7200.0})
            pub_counts.append(events.publish_telemetry_advisories([j1], [row_j1], self.p / '.lemvo-receipts', self.p))
        self.assertEqual(pub_counts, [1, 0, 0])
        for ww in (w_st, w_n, w1, w2):
            self.assertIsNone(ww.poll())

if __name__=='__main__':
    unittest.main(verbosity=2)
