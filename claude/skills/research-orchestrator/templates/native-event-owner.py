#!/usr/bin/env python3
"""CPU lifecycle owner for an ORIGINAL native scientist CLI, not a science loop.

Adopts a live CLI; a stream result is NOT process exit. Once it really exits,
producer terminal events wake the same session exactly once. No metric, method,
team, seed, scientific stop or promotion policy belongs in this module.
Python 3.6+ stdlib only.
"""
from pathlib import Path
import argparse
import datetime
import fcntl
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import time

try:
    BOOT_EPOCH = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
except (AttributeError, OSError):
    BOOT_EPOCH = time.time() - float(Path('/proc/uptime').read_text().split()[0])
TICKS_PER_SECOND = os.sysconf('SC_CLK_TCK')

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_SUPPORT_MOD_CACHE = {}
_WORK_UNIT_MOD_CACHE = {}


def _load_runtime_support():
    try:
        return _lc.load_sibling(__file__, 'runtime-support.py', _SUPPORT_MOD_CACHE)
    except OSError:
        return None


def _load_work_unit():
    try:
        return _lc.load_sibling(__file__, 'work-unit.py', _WORK_UNIT_MOD_CACHE)
    except (OSError, ImportError):
        return None


def _watchdog_cfg():
    sup = _load_runtime_support()
    if sup is not None and hasattr(sup, 'watchdog_config'):
        try:
            return sup.watchdog_config()
        except Exception:
            pass
    defaults = {'SOFT_IDLE_SEC': 1800.0, 'HARD_IDLE_SEC': 3600.0,
                'MAX_SEC': 0.0, 'POLL_SEC': 5.0, 'TERM_GRACE_SEC': 15.0}
    values = {}
    for k, d in defaults.items():
        try:
            v = float(os.environ.get('LEMVO_TURN_' + k, d))
            values[k] = v if (math.isfinite(v) and v >= 0 and not (k == 'POLL_SEC' and v == 0)) else d
        except (ValueError, TypeError):
            values[k] = d
    return values


def _attached_jobs_for_cli(root, engine_pid):
    """Align with runtime-support.attached_jobs via shared live-attempt protection helper."""
    return _lc.attached_jobs_for_cli(root, engine_pid)

def read(path, default=None):
    res = _lc.load_json(path, None)
    if res is not None:
        return res
    return {} if default is None else default


def save(path, value):
    _lc.atomic_write(path, value, indent=2, fsync=False)


def identity(pid):
    item = _lc.proc_identity(pid, include_argv=True)
    if not item:
        return None
    return dict(pid=item['pid'], start=item['start'], state=item['state'],
                uid=item['uid'], argv=item['argv'])


def alive(record):
    if not isinstance(record, dict):
        return False
    expected = record.get('start', record.get('pid_start'))
    return _lc.pid_alive(record.get('pid'), str(expected), require_same_uid=True)


def append(path, item):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.write(json.dumps(item, ensure_ascii=False) + '\n')


def valid_session_id(value):
    if isinstance(value, str) and re.fullmatch(
            r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}',
            value):
        return value.lower()
    return None


def tail_session_id(path):
    """Recover identity only; never replay an old result/action/usage record."""
    try:
        with Path(path).open('rb') as stream:
            stream.seek(max(0, stream.seek(0, 2) - 1024 * 1024))
            lines = stream.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            value = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(value, dict):
            sid = valid_session_id(value.get('session_id') or value.get('thread_id'))
            if sid:
                return sid
    return None


def _budget_exhausted(root):
    return _lc.budget_exhausted(root)


def _contract_state(root):
    kind, reason, _ = _lc.contract_gate_state(root, include_resource=False, check_pause_files=True)
    return kind, reason


def _guidance(root, activate=False):
    """Share eligibility, supersession and activation with the Bash controller."""
    if not _lc.has_pending_steer(root):
        return ([], []) if activate else False
    contract = _lc.load_sibling(__file__, 'runtime-contract.py', _SUPPORT_MOD_CACHE)
    previous = Path.cwd()
    try:
        os.chdir(str(root))
        return contract.active_batch() if activate else contract.has_guidance()
    finally:
        os.chdir(str(previous))


def _has_eligible_guidance(root):
    return _guidance(root)


def _advances(root):
    return [name for name in ('.lemvo-advance-once', '.lemvo-advance-request')
            if (root / name).is_file()]


def _wait_intent(message):
    # Prefer actual dependencies. This hint only controls inline continuation.
    text = re.sub(r"\b(?:no need to|need not|do not|don't|without|not)\s+(?:await|wait)(?:ing)?\b"
                  r"|(?:不必|不需要|无需|不用|不要)等待", '', message.lower())
    return bool(re.search(r'\b(?:waiting|awaiting|parked|in.flight|wait|await)\b|等待|待.{0,16}完成', text))


def terminal(job):
    """A terminal observation, NEVER a scientific-success determination."""
    if 'delivery_uid' in job:
        return None  # The legacy marker path cannot authenticate managed deliveries.
    marks = []
    producer_started = _lc.proc_start_epoch(job.get('start'))
    exp_run = job.get('run_id') or job.get('job_id')
    exp_pid = job.get('pid')
    exp_start = job.get('start')

    def _eval_one(name, is_failed=False, require_json=False):
        p = Path(name)
        try:
            st = p.stat()
            if producer_started is not None and not job.get('accept_cached_markers') and st.st_mtime < producer_started - 1.0:
                return None, None
            expect_json = (require_json or job.get('done_format') == 'json'
                           or (job.get('done_format') != 'file' and p.suffix.lower() == '.json'))
            if expect_json:
                content = json.loads(p.read_text(encoding='utf-8'))
                outcome = _lc.classify_marker_json(
                    content,
                    expected_run_id=exp_run,
                    expected_pid=exp_pid,
                    expected_start=exp_start,
                    is_failed_marker=is_failed,
                    default_succeeded_without_status=True,
                )
                if outcome not in ('succeeded', 'failed'):
                    return None, None
                return outcome, [str(p), st.st_mtime_ns, st.st_size]
            return ('failed' if is_failed else 'succeeded'), [str(p), st.st_mtime_ns, st.st_size]
        except (OSError, ValueError, UnicodeError):
            return None, None

    failed_marks = []
    for name in job.get('failed_files', []):
        st_out, m = _eval_one(name, is_failed=True)
        if st_out == 'failed' and m is not None:
            failed_marks.append(m)
    if failed_marks:
        kind = 'failed_marker'
        marks = failed_marks
    else:
        done_names = list(job.get('done_files') or [])
        res_names = [r for r in (job.get('result_files') or []) if r not in done_names]
        d_evals = [_eval_one(name, is_failed=False, require_json=False) for name in done_names]
        r_evals = [_eval_one(name, is_failed=False, require_json=True) for name in res_names]
        all_evals = d_evals + r_evals
        fail_in_done = [m for st_out, m in all_evals if st_out == 'failed' and m is not None]
        if fail_in_done:
            kind = 'failed_marker'
            marks = fail_in_done
        elif all_evals and all(st_out == 'succeeded' for st_out, _ in all_evals):
            kind = 'done_marker'
            marks = [m for _, m in (d_evals if d_evals else r_evals)]
        else:
            kind = 'producer_exited'
            if not job.get('pid') or not job.get('start') or alive(job):
                return None
    payload = dict(job_id=job.get('job_id'), observation=kind,
                   producer=dict(pid=job.get('pid'), start=job.get('start')),
                   markers=marks)
    payload['signature'] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload


class Owner:
    def __init__(self, root, poll=3, launcher=None, engine='claude', session_id=None, initial_prompt_file=None):
        self.root = Path(root).resolve()
        self.runtime = self.root / '.runtime-events'
        self.runtime.mkdir(exist_ok=True)
        self.path = self.runtime / 'native_owner_state.json'
        self.state = read(self.path)
        if not isinstance(self.state, dict):
            self.state = {}
        if not isinstance(self.state.get('consumed'), dict):
            self.state['consumed'] = {}
        if engine not in ('claude', 'codex'):
            raise ValueError('Unsupported engine')
        self.engine = engine
        self.poll = max(0.01, poll)
        self.launcher = launcher or [engine]
        if not isinstance(self.launcher, list) or not self.launcher or not all(
                isinstance(arg, str) and arg for arg in self.launcher):
            raise ValueError('--launcher-json must be a nonempty JSON argv list')
        self.initial_prompt_file = Path(initial_prompt_file).resolve() if initial_prompt_file else None
        if session_id:
            sid = valid_session_id(session_id)
            if not sid:
                raise ValueError('Invalid session id')
            self.state['session_id'] = sid
        previous_engine = self.state.get('engine')
        if previous_engine and previous_engine != engine and self.state.get('session_id'):
            raise ValueError('An existing native session belongs to another engine')
        self.state['engine'] = engine
        self.child = None
        self.cli = None
        self._active_registered_job = False
        self._pending_commit = False
        self.partial = b''
        self.tools = {}
        self.useful = False
        self.last_result = {}
        self.fingerprint_before = self.science_fingerprint()
        self._reset_cli_watchdog()

    def _reset_cli_watchdog(self):
        now_m = time.monotonic()
        self.cli_started_mono = now_m
        self.cli_last_output_mono = now_m
        self.cli_stdout_size = 0
        self.cli_stderr_size = 0
        self.cli_diagnostics = []
        self.cli_idle_warned = False
        self.cli_protected_logged = False
        self.cli_term_sent_mono = None
        self.cli_timeout_reason = None

    def _check_cli_watchdog(self):
        cfg = _watchdog_cfg()
        now_m = time.monotonic()
        if isinstance(self.cli, dict):
            stdout_p = Path(self.cli.get('stdout') or (self.root / 'native-stdout.jsonl'))
        else:
            stdout_p = self.root / 'native-stdout.jsonl'
        stderr_p = self.root / 'execution-stderr.log'
        for attr, p in (('cli_stdout_size', stdout_p), ('cli_stderr_size', stderr_p)):
            try:
                sz = p.stat().st_size
            except OSError:
                sz = 0
            if _lc.output_activity(p, getattr(self, attr, 0), sz, self.cli_diagnostics,
                                   stderr=attr == 'cli_stderr_size'):
                self.cli_last_output_mono = now_m
            setattr(self, attr, sz)

        idle = now_m - self.cli_last_output_mono
        elapsed = now_m - self.cli_started_mono
        pid = int(self.cli.get('pid') or 0) if isinstance(self.cli, dict) else 0
        start_s = str(self.cli.get('start') or '') if isinstance(self.cli, dict) else ''

        lease = read(self.root / '.lemvo-turn-lease.json', {})
        try:
            leased = bool(
                isinstance(lease, dict)
                and int(lease.get('engine_pid') or 0) == pid
                and str(lease.get('engine_start') or '') == start_s
                and float(lease.get('until_epoch') or 0) > time.time()
            )
        except (ValueError, TypeError):
            leased = False

        hard = bool(
            (cfg['HARD_IDLE_SEC'] and idle >= cfg['HARD_IDLE_SEC'])
            or (cfg['MAX_SEC'] and elapsed >= cfg['MAX_SEC'])
        )
        if self.cli_term_sent_mono is not None:
            if (now_m - self.cli_term_sent_mono) >= cfg['TERM_GRACE_SEC'] and pid > 0 and alive(self.cli):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            return 'terminating', round(idle, 3), round(elapsed, 3), cfg
        if hard and not leased and pid > 0:
            protected = _attached_jobs_for_cli(self.root, pid)
            if protected:
                if not self.cli_protected_logged:
                    self.cli_protected_logged = True
                    self.event('cli_timeout_protected_job', cli=self.cli, protected_jobs=protected,
                               idle_sec=round(idle, 3), elapsed_sec=round(elapsed, 3))
                return 'timeout-protected-job', round(idle, 3), round(elapsed, 3), cfg
            reason = 'wall-timeout' if (cfg['MAX_SEC'] and elapsed >= cfg['MAX_SEC']) else 'idle-timeout'
            self.cli_timeout_reason = reason
            self.cli_term_sent_mono = now_m
            if alive(self.cli):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            self.event('cli_watchdog_terminate', reason=reason, cli=self.cli,
                       idle_sec=round(idle, 3), elapsed_sec=round(elapsed, 3))
            return 'terminating', round(idle, 3), round(elapsed, 3), cfg
        if cfg['SOFT_IDLE_SEC'] and idle >= cfg['SOFT_IDLE_SEC']:
            if not self.cli_idle_warned:
                self.cli_idle_warned = True
                self.event('cli_idle_warning', cli=self.cli,
                           idle_sec=round(idle, 3), elapsed_sec=round(elapsed, 3))
            return 'idle-warning', round(idle, 3), round(elapsed, 3), cfg
        return 'active', round(idle, 3), round(elapsed, 3), cfg

    def event(self, kind, **extra):
        append(self.runtime / 'owner_events.jsonl',
               dict(at=time.time(), type=kind, **extra))

    def status(self, phase, **extra):
        self.state.update(state=phase, observed_at=time.time(), **extra)
        save(self.path, self.state)
        save(self.runtime / 'native_owner_heartbeat.json',
             dict(pid=os.getpid(), state=phase, at=time.time(),
                  cli=self.cli, session_id=self.state.get('session_id')))

    def dispatch_blocked(self, wake=None):
        """Enforce WAIT/HOLD/BLOCKED-USER, guided mode, and authorized USD cap pre-dispatch."""
        if self.stopped() or (self.root / '.lemvo-paused').exists():
            return 'owner_paused_no_further_dispatch', 'stop_or_pause_file'
        kind, reason = _contract_state(self.root)
        if kind in ('hard', 'done'):
            return 'owner_paused_no_further_dispatch', reason
        user_wake = (
            bool(_advances(self.root))
            or _has_eligible_guidance(self.root)
            or (isinstance(wake, dict) and str(wake.get('reason') or '') in ('user-advance', 'advance'))
        )
        if kind == 'human' and not user_wake:
            return 'waiting_user', reason
        mode_file = self.root / '.lemvo-mode'
        if mode_file.is_file():
            try:
                mode_val = mode_file.read_text(encoding='utf-8').strip().lower()
            except OSError:
                mode_val = ''
            if mode_val == 'guided' and not user_wake:
                return 'waiting_user', 'guided-idle'
        if _budget_exhausted(self.root):
            return 'over_budget', 'authorized_usd_budget_exhausted'
        return None

    def _registered_telemetry_paths(self):
        tel_paths = set()
        has_registered = False
        keys = (
            'progress_file', 'progress_path', 'milestone_file', 'milestones_file',
            'log_file', 'output_file',
        )
        list_keys = ('progress_files', 'milestone_files')
        for reg_path in (self.root / '.lemvo-jobs.json', self.runtime / 'jobs.json'):
            reg = read(reg_path, None)
            items = reg.get('jobs', []) if isinstance(reg, dict) else (reg if isinstance(reg, list) else [])
            for item in items:
                if not isinstance(item, dict):
                    continue
                has_registered = True
                managed = 'delivery_uid' in item
                for k in keys + (('done_file', 'failed_file', 'result_file') if managed else ()):
                    val = item.get(k)
                    if isinstance(val, str) and val.strip():
                        p = Path(val.strip())
                        rp = (p if p.is_absolute() else (self.root / p))
                        try:
                            tel_paths.add(str(rp.resolve()))
                        except OSError:
                            tel_paths.add(str(rp))
                for lk in list_keys + (('done_files', 'failed_files', 'result_files') if managed else ()):
                    vals = item.get(lk)
                    if isinstance(vals, (list, tuple)):
                        for val in vals:
                            if isinstance(val, str) and val.strip():
                                p = Path(val.strip())
                                rp = (p if p.is_absolute() else (self.root / p))
                                try:
                                    tel_paths.add(str(rp.resolve()))
                                except OSError:
                                    tel_paths.add(str(rp))
        return tel_paths, has_registered

    def _load_job_events(self):
        mod = getattr(self, '_job_events_mod', None)
        if mod is not None:
            return mod
        je_path = Path(__file__).resolve().with_name('job-events.py')
        if not je_path.is_file():
            return None
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location('lemvo_native_job_events', str(je_path))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self._job_events_mod = mod
            return mod
        except Exception:
            return None

    @staticmethod
    def _to_job_event_entry(nj):
        if not isinstance(nj, dict):
            return None
        rid = nj.get('run_id') or nj.get('job_id') or nj.get('label') or nj.get('name')
        out = dict(nj)
        if nj.get('source_job_id'):
            out['job_id'] = nj['source_job_id']
        if rid and not out.get('run_id'):
            out['run_id'] = rid
        if nj.get('label') and not out.get('name'):
            out['name'] = nj['label']
        if nj.get('start') is not None and not out.get('pid_start'):
            out['pid_start'] = nj['start']
        if isinstance(nj.get('done_files'), (list, tuple)) and nj['done_files'] and not out.get('done_file'):
            out['done_file'] = nj['done_files'][0]
        if isinstance(nj.get('failed_files'), (list, tuple)) and nj['failed_files'] and not out.get('failed_file'):
            out['failed_file'] = nj['failed_files'][0]
        if isinstance(nj.get('result_files'), (list, tuple)) and nj['result_files'] and not out.get('result_file'):
            out['result_file'] = nj['result_files'][0]
        return out

    def pending_lemvo_receipts(self, events=()):
        je = self._load_job_events()
        jobs_file = self.root / '.lemvo-jobs.json'
        lemvo_raw = []
        if je is not None and jobs_file.is_file() and hasattr(je, 'reconcile_non_terminal_events'):
            try:
                loaded_jobs = read(jobs_file, [])
                if isinstance(loaded_jobs, dict):
                    loaded_jobs = loaded_jobs.get('jobs', [])
                if isinstance(loaded_jobs, list):
                    lemvo_raw = [j for j in loaded_jobs if isinstance(j, dict)]
                je.reconcile_non_terminal_events(
                    jobs_file, self.root / '.lemvo-jobstates.json', self.root / '.lemvo-receipts',
                )
            except Exception:
                pass
        if je is not None and hasattr(je, 'reconcile_non_terminal_job_list'):
            try:
                lemvo_ids = set()
                lemvo_pids = set()
                for lj in lemvo_raw:
                    for lk in ('run_id', 'job_id', 'name'):
                        lv = lj.get(lk)
                        if lv:
                            lemvo_ids.add(str(lv))
                    lp, ls = lj.get('pid'), lj.get('pid_start', lj.get('start'))
                    if lp is not None and ls is not None:
                        lemvo_pids.add((str(lp), str(ls)))
                extra_jobs = []
                for nj in self.jobs():
                    jid = str(nj.get('job_id') or '')
                    srcp = str(nj.get('source_path') or '').replace('\\', '/')
                    if jid.startswith('lemvo:') or srcp == '.lemvo-jobs.json' or srcp.endswith('/.lemvo-jobs.json'):
                        continue
                    rid = str(nj.get('run_id') or jid or nj.get('label') or '')
                    pair = (str(nj.get('pid')), str(nj.get('start') or nj.get('pid_start') or ''))
                    if (rid and rid in lemvo_ids) or pair in lemvo_pids:
                        continue
                    conv = self._to_job_event_entry(nj)
                    if conv is not None:
                        extra_jobs.append(conv)
                if extra_jobs:
                    je.reconcile_non_terminal_job_list(
                        extra_jobs, None, self.root / '.lemvo-receipts',
                        root=self.root, write_states=False,
                    )
            except Exception:
                pass
        rdir = self.root / '.lemvo-receipts'
        if not rdir.is_dir():
            return []
        consumed_keys = set(str(k) for k in (self.state.get('consumed_receipt_keys') or []) if k)
        terminal_files = {e.get('receipt_file') for e in events}
        out = []
        for rp in sorted(rdir.glob('*.json')):
            rec = read(rp, None)
            if not isinstance(rec, dict) or rec.get('consumed', True):
                continue
            trig = rec.get('trigger')
            # The owner may have recovered a committed batch after both job
            # registries rotated. Do not enqueue it again as a second event.
            managed = trig == 'job-terminal' and 'delivery_uid' in rec
            if (trig not in ('job-milestone', 'runtime-advisory') and not managed
                    or rp.name in terminal_files or rp.is_symlink()
                    or (managed and je is None) or (je and not je.deliverable(rec, rdir))):
                continue
            ev_key = str(rec.get('event_key') or rp.name)
            if ev_key in consumed_keys:
                continue
            out.append((rp, rec))
        return out

    def science_fingerprint(self):
        """Bounded stat-only change detection; excludes telemetry/weights/images."""
        tel_paths, has_registered = self._registered_telemetry_paths()
        paths = []
        for name in ['TASK.md', 'CLAUDE.md', 'AGENTS.md', 'CHARTER.md', 'START.md',
                     'runbook.md', 'RUNBOOK.md']:
            p = self.root / name
            if p.is_file():
                paths.append(p)
        for pattern in ['USER*.md', 'task/*.md', 'teams/**/*.md',
                        'reports/**/*', 'champion/*', '*.py', '*.sh', '*.yaml', '*.yml', '*.toml']:
            for p in self.root.glob(pattern):
                if not p.is_file():
                    continue
                lname = p.name.lower()
                if p.name.startswith('.') or lname.endswith(('.tmp', '.lock', '.bak')) or '.tmp.' in lname:
                    continue
                if has_registered and 'reports' in p.parts:
                    if (
                        lname in ('progress.json', 'milestones.jsonl', 'events.jsonl', 'telemetry.jsonl')
                        or lname.endswith(('-progress.json', '_progress.json', '-milestones.jsonl', '_milestones.jsonl', '-events.jsonl', '_events.jsonl'))
                    ):
                        continue
                paths.append(p)
        allowed = {'.py', '.sh', '.md', '.yaml', '.yml', '.toml'}
        for base in self.root.glob('agents/*/workspace'):
            seen = 0
            for here, dirs, names in os.walk(base):
                dirs[:] = [d for d in dirs if d not in
                           ('images', 'data', '.git', '__pycache__', 'node_modules',
                            'initial_adapter', 'train_out', 'logs') and
                           not d.startswith('checkpoint-')]
                for name in names:
                    seen += 1
                    if seen > 5000:
                        break
                    p = Path(here) / name
                    if p.suffix in allowed or name in ('RESULTS.json', 'cycle_result.json'):
                        paths.append(p)
                if seen > 5000:
                    break
        values = []
        for p in sorted(set(paths)):
            try:
                rp_str = str(p.resolve())
                if rp_str in tel_paths:
                    continue
                st = p.stat()
                values.append([str(p), st.st_mtime_ns, st.st_size])
            except OSError:
                pass
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()

    def jobs(self):
        """Merge original framework receipts into the runtime registry under lock."""
        registry = self.runtime / 'jobs.json'
        with (self.runtime / 'jobs.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            raw_existing = read(registry, [])
            existing, reg_ok = _lc.parse_job_registry_entries(raw_existing)
            changed = False
            if not reg_ok:
                self.event('registry_schema_error', path=str(registry))
                existing = []
            elif isinstance(raw_existing, dict) and raw_existing and existing:
                changed = True
            merged = {}
            for item in existing:
                if isinstance(item, dict):
                    ek = str(item.get('job_id') or item.get('run_id') or '').strip()
                    if ek:
                        if not item.get('job_id'):
                            item = dict(item, job_id=ek)
                        merged[ek] = item
            candidates = []
            for p in self.root.glob('agents/*/workspace/result_latest.json'):
                j = read(p)
                if not isinstance(j, dict):
                    continue
                for key in ('driver_pid', 'pid'):
                    x = identity(j.get(key))
                    if not x or x['state'] in ('Z', 'X') or x['uid'] != os.getuid():
                        continue
                    argv = b' '.join(x['argv']).decode(errors='replace')
                    try:
                        cwd = (Path('/proc') / str(x['pid']) / 'cwd').resolve()
                        cwd_owned = cwd == self.root or self.root in cwd.parents
                    except OSError:
                        cwd_owned = False
                    if str(self.root) not in argv and not cwd_owned:
                        continue
                    claimed_start = j.get('pid_start', j.get('driver_pid_start'))
                    if claimed_start is not None and str(claimed_start) != x['start']:
                        continue
                    candidates.append(dict(
                        job_id='native:' + str(p.relative_to(self.root)) + ':' + str(x['pid']) + ':' + x['start'],
                        pid=x['pid'], start=x['start'], label=j.get('exp_id', p.parent.name),
                        done_files=[j[k] for k in ('done_file', 'result_path')
                                    if isinstance(j.get(k), str) and j[k].startswith('/')],
                        failed_files=[j[k] for k in ('failed_file',)
                                      if isinstance(j.get(k), str) and j[k].startswith('/')],
                        source_path=str(p)))
                    break
            raw_lj = read(self.root / '.lemvo-jobs.json', [])
            lemvo_jobs, lj_ok = _lc.parse_job_registry_entries(raw_lj)
            if not lj_ok or not isinstance(lemvo_jobs, list):
                lemvo_jobs = []
            def _resolve_marker_list(entry, list_key, fallback_keys):
                items = []
                raw_list = entry.get(list_key)
                if isinstance(raw_list, (list, tuple)):
                    items = [v.strip() for v in raw_list if isinstance(v, str) and v.strip()]
                else:
                    for fk in fallback_keys:
                        val = entry.get(fk)
                        if isinstance(val, str) and val.strip():
                            items = [val.strip()]
                            break
                resolved = []
                for item in items:
                    mp = Path(item)
                    resolved.append(str((self.root / mp).resolve()) if not mp.is_absolute() else item)
                return resolved
            changed = locals().get('changed', False)
            for j in lemvo_jobs:
                if not isinstance(j, dict) or j.get('verification_only'):
                    continue
                x = None
                _, resumed_specs, base_specs = _lc.job_current_attempt_pids(j)
                for pkey, exp_st in resumed_specs + base_specs:
                    cand_x = identity(j.get(pkey))
                    if not cand_x or cand_x['state'] in ('Z', 'X') or cand_x['uid'] != os.getuid():
                        continue
                    if exp_st is not None and str(exp_st) != cand_x['start']:
                        continue
                    x = cand_x
                    break
                if not x:
                    continue
                d_files = _resolve_marker_list(j, 'done_files', ('done_file', 'done_path'))
                r_files = _resolve_marker_list(j, 'result_files', ('result_file', 'result_path'))
                f_files = _resolve_marker_list(j, 'failed_files', ('failed_file', 'failed_path'))
                raw_jid = str(j.get('job_id') or '').strip()
                raw_rid = str(j.get('run_id') or '').strip()
                binding = {k: j[k] for k in ('project_uid', 'run_uid', 'attempt_uid', 'attempt_id', 'arm_id',
                                             'requested_config', 'auto_job_id') if j.get(k) is not None}
                binding.update({k: j[k] for k in _lc.JOB_ROUTING_KEYS + _lc.JOB_CONTEXT_KEYS if j.get(k) is not None})
                if raw_jid and raw_rid and raw_jid != raw_rid:
                    binding.update(source_job_id=raw_jid, run_id=raw_rid)
                if str(x['pid']) == str(j.get('resume_pid')):
                    for key in ('attempt_id', 'attempt_uid'):
                        if j.get('resume_' + key):
                            binding[key] = j['resume_' + key]
                existing_key = raw_jid if raw_jid in merged else (raw_rid if raw_rid in merged else None)
                if existing_key:
                    if (str(merged[existing_key].get('pid')) == str(x['pid']) and
                            str(merged[existing_key].get('start')) == str(x['start']) and
                            any(merged[existing_key].get(k) != v for k, v in binding.items())):
                        merged[existing_key].update(binding)
                        changed = True
                    cur_rf = merged[existing_key].get('result_files') or []
                    if cur_rf != r_files:
                        upd = dict(merged[existing_key])
                        if r_files:
                            upd['result_files'] = r_files
                        else:
                            upd.pop('result_files', None)
                        merged[existing_key] = upd
                        changed = True
                    continue
                cand = dict(
                    job_id='lemvo:' + str(j.get('run_id') or j.get('job_id') or x['pid']) + ':' + x['start'],
                    pid=x['pid'], start=x['start'], label=j.get('name'),
                    done_files=d_files,
                    failed_files=f_files,
                    source_path=str(self.root / '.lemvo-jobs.json'))
                cand.update(binding)
                if j.get('arm_id') is not None:
                    cand['job_id'] += ':' + str(j['arm_id'])
                if raw_rid or raw_jid:
                    cand['run_id'] = raw_rid or raw_jid
                if r_files:
                    cand['result_files'] = r_files
                if j.get('done_format'):
                    cand['done_format'] = j['done_format']
                if j.get('accept_cached_markers'):
                    cand['accept_cached_markers'] = True
                candidates.append(cand)
            for j in candidates:
                if j['job_id'] not in merged or merged[j['job_id']] != j:
                    merged[j['job_id']] = j
                    changed = True
            if changed:
                save(registry, list(merged.values()))
            return [j for j in merged.values() if not j.get('verification_only')]

    def pending_terminals(self, jobs):
        je = self._load_job_events()
        if je is not None and hasattr(je, 'terminal_identity'):
            entries = [self._to_job_event_entry(j) for j in jobs]
            for entry in entries:
                entry.setdefault('source', 'event-wait')
            owners = je.retry_owners(entries, self.root)
            rows = [je.classify(entry, owners=owners, root=self.root) for entry in entries]
            rdir = self.root / '.lemvo-receipts'
            versions = je.publish(rows, rdir, entries)
            self._active_registered_job = any(
                r.get('producer_alive') or r['status'] in ('running', 'exit_pending', 'pending_commit') for r in rows)
            self._pending_commit = (any(r.get('status') == 'pending_commit' for r in rows)
                                    or je._delivery.awaiting_delivery(self.root))
            self._active_registered_job |= self._pending_commit
            out = []
            for job, row in zip(jobs, rows):
                pair = versions.pop(je.terminal_identity(row), None)
                if not pair:
                    continue
                path, rec = pair
                if rec.get('consumed'):
                    continue
                key = rec['event_key']
                last = self.state['consumed'].get(job['job_id'])
                # Old signatures used path + mtime. Honor a prior successful
                # dispatch only if its original marker signature still matches.
                if last == key or (last and rec.get('terminal_revision', 1) == 1
                                   and (terminal(job) or {}).get('signature') == last):
                    self._ack_terminal(path.name, key)
                    continue
                kind = ('done_marker' if rec['status'] == 'succeeded' else
                        'failed_marker' if rec['status'] == 'failed' and je.confirmable(rec) else
                        'producer_exited')
                event = dict(job_id=job['job_id'], observation=kind, signature=key,
                             producer=dict(pid=row.get('pid'), start=row.get('pid_start')),
                             receipt_file=path.name, status=rec['status'])
                event.update({k: rec[k] for k in ('delivery_uid', 'batch_uid', 'delivery_error') if k in rec})
                if rec.get('supersedes_event_key'):
                    event['supersedes'] = rec['supersedes_event_key']
                out.append(event)
            return out
        out = []
        self._active_registered_job = False
        for job in jobs:
            event = terminal(job)
            if not event:
                self._active_registered_job = True
            if event and self.state['consumed'].get(job['job_id']) != event['signature']:
                out.append(event)
        return out

    def _summary_receipts(self, events, receipt_items):
        """Read only the terminal revisions being delivered, without altering acknowledgement."""
        rows = [r for _, r in receipt_items if isinstance(r, dict)]
        seen = {r.get('event_key') for r in rows}
        for event in events or ():
            if not isinstance(event, dict):
                continue
            name, key = event.get('receipt_file'), event.get('signature')
            if (not isinstance(name, str) or Path(name).name != name
                    or not name.startswith('job-event-') or not key or key in seen):
                continue
            path = self.root / '.lemvo-receipts' / name
            rec = None if path.is_symlink() else read(path, None)
            if (isinstance(rec, dict) and rec.get('event_key') == key
                    and rec.get('trigger') == 'job-terminal' and not rec.get('consumed')):
                rows.append(rec)
                seen.add(key)
        return rows

    def _ack_terminal(self, name, key):
        if not name or Path(name).name != name or not name.startswith('job-event-'):
            return
        directory = self.root / '.lemvo-receipts'
        with _lc.locked_file(directory / '.events.lock'):
            path = directory / name
            rec = read(path, None)
            if isinstance(rec, dict) and rec.get('event_key') == key and not rec.get('consumed'):
                rec['consumed'] = True
                save(path, rec)

    def pending_wake(self):
        event = read(self.runtime / 'wake.json')
        if not isinstance(event, dict):
            return None
        event_id = event.get('event_id')
        if event_id and str(event_id) not in self.state.get('consumed_wakes', []):
            return dict(event_id=str(event_id), reason=str(event.get('reason', 'runtime event')))
        return None

    def _format_receipt_summaries(self, receipt_items, max_chars=9600):
        """Serialize receipt summaries without mid-JSON truncation; chunk cleanly if huge."""
        delivered_map = self.state.get('delivered_receipt_milestones')
        if not isinstance(delivered_map, dict):
            delivered_map = {}

        def _rel_receipt(rp):
            try:
                return rp.relative_to(self.root).as_posix()
            except ValueError:
                return str(rp)

        def _compact_ms(m):
            if not isinstance(m, dict):
                return m
            cm = {}
            for k in ('milestone_id', 'status', 'metrics', 'result_path', 'split'):
                if m.get(k) is not None:
                    cm[k] = m.get(k)
            if m.get('retracted'):
                cm['retracted'] = True
            return cm

        def _base_summary(rp, rec, ev_key):
            item = {k: rec.get(k) for k in (
                'trigger', 'status', 'advisory_kind', 'name', 'run_id', 'delivery_uid', 'batch_uid', 'delivery_error',
                'producer_alive', 'milestone_count', 'has_retraction',
                'unstarted_remaining', 'job_telemetry', 'alternatives',
            ) if rec.get(k) is not None}
            item['receipt_file'] = _rel_receipt(rp)
            item['receipt_name'] = rp.name
            item['event_key'] = ev_key
            return item

        prepared = []
        full_summaries = []
        compact_summaries = []
        all_keys = []
        all_paths = []
        for rp, rec in receipt_items:
            ev_key = str(rec.get('event_key') or rp.name)
            all_keys.append(ev_key)
            all_paths.append(str(rp))
            prev_ids = set(str(x) for x in (delivered_map.get(ev_key) or []) if x)
            base_full = _base_summary(rp, rec, ev_key)
            base_compact = dict(base_full)
            raw_ms = rec.get('milestones')
            if isinstance(raw_ms, list):
                rem_ms = [
                    m for m in raw_ms
                    if not (isinstance(m, dict) and m.get('milestone_id') and str(m.get('milestone_id')) in prev_ids)
                ]
                if not rem_ms and raw_ms:
                    rem_ms = list(raw_ms)
                base_full['milestones'] = rem_ms
                base_compact['milestones'] = [_compact_ms(m) for m in rem_ms]
                if prev_ids:
                    base_full['chunk_resume'] = True
                    base_compact['chunk_resume'] = True
                prepared.append((rp, rec, ev_key, base_compact, rem_ms))
            else:
                prepared.append((rp, rec, ev_key, base_compact, None))
            full_summaries.append(base_full)
            compact_summaries.append(base_compact)

        full_json = json.dumps(full_summaries, ensure_ascii=False)
        if len(full_json) <= max_chars:
            return full_json, {
                'fully_delivered_keys': all_keys,
                'fully_delivered_paths': all_paths,
                'partial_ids': {},
            }

        compact_json = json.dumps(compact_summaries, ensure_ascii=False)
        if len(compact_json) <= max_chars:
            return compact_json, {
                'fully_delivered_keys': all_keys,
                'fully_delivered_paths': all_paths,
                'partial_ids': {},
            }

        # Huge batch fallback: deliver a valid JSON subset of complete milestones and keep
        # remaining arms unconsumed until delivered on subsequent turns.
        out_list = []
        fully_keys = []
        fully_paths = []
        partial_ids = {}
        used_chars = 2
        for rp, rec, ev_key, base_compact, rem_ms in prepared:
            if not isinstance(rem_ms, list) or not rem_ms:
                item_json = json.dumps(base_compact, ensure_ascii=False)
                if not out_list or used_chars + len(item_json) + 1 <= max_chars:
                    out_list.append(base_compact)
                    used_chars += len(item_json) + 1
                    fully_keys.append(ev_key)
                    fully_paths.append(str(rp))
                continue
            skeleton = dict(base_compact)
            skeleton['milestones'] = []
            skel_len = len(json.dumps(skeleton, ensure_ascii=False)) + 64
            if out_list and used_chars + skel_len >= max_chars:
                continue
            packed_ms = []
            packed_ids = []
            local_used = used_chars + skel_len
            for m in rem_ms:
                cm = _compact_ms(m)
                m_len = len(json.dumps(cm, ensure_ascii=False)) + 2
                if packed_ms and local_used + m_len > max_chars:
                    break
                packed_ms.append(cm)
                mid = m.get('milestone_id') if isinstance(m, dict) else None
                if mid:
                    packed_ids.append(str(mid))
                local_used += m_len
            if packed_ms:
                chunk_item = dict(base_compact)
                chunk_item['milestones'] = packed_ms
                if len(packed_ms) < len(rem_ms):
                    chunk_item['chunk_partial'] = True
                    chunk_item['pending_remaining_milestones'] = len(rem_ms) - len(packed_ms)
                    partial_ids[ev_key] = packed_ids
                else:
                    fully_keys.append(ev_key)
                    fully_paths.append(str(rp))
                out_list.append(chunk_item)
                used_chars = local_used + 1
                if len(packed_ms) < len(rem_ms):
                    break
        return json.dumps(out_list, ensure_ascii=False), {
            'fully_delivered_keys': fully_keys,
            'fully_delivered_paths': fully_paths,
            'partial_ids': partial_ids,
        }

    def acknowledge_delivery(self):
        delivery = self.state.pop('pending_delivery', {})
        if not delivery:
            return
        for name, modified in delivery.get('advances', {}).items():
            path = self.root / name
            if name in _advances(self.root) and path.stat().st_mtime_ns == modified:
                path.unlink()
        for name, digest in delivery.get('instructions', {}).items():
            if Path(name).name != name or not name.startswith('q-') or not name.endswith('.md'):
                continue
            path = self.root / '.lemvo-steer-queue' / name
            if path.is_file() and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
                archive = self.root / '.lemvo-steer-archive'
                archive.mkdir(exist_ok=True)
                path.replace(archive / name)
        for event in delivery.get('events', []):
            self._ack_terminal(event.get('receipt_file'), event['signature'])
            self.state['consumed'][event['job_id']] = event['signature']
        if delivery.get('wake'):
            self.state.setdefault('consumed_wakes', []).append(delivery['wake']['event_id'])
        full_keys = delivery.get('fully_delivered_receipt_keys')
        if full_keys is None:
            full_keys = delivery.get('receipt_keys', [])
        full_paths = delivery.get('fully_delivered_receipt_paths')
        if full_paths is None:
            full_paths = delivery.get('receipt_paths', [])
        delivered_map = self.state.setdefault('delivered_receipt_milestones', {})
        for ev_key, mids in (delivery.get('partial_ids') or {}).items():
            cur_list = delivered_map.setdefault(str(ev_key), [])
            for mid in mids:
                if mid and str(mid) not in cur_list:
                    cur_list.append(str(mid))
        consumed_rkeys = self.state.setdefault('consumed_receipt_keys', [])
        for rkey in full_keys:
            if rkey and rkey not in consumed_rkeys:
                consumed_rkeys.append(rkey)
            delivered_map.pop(str(rkey), None)
        for rp_str in full_paths:
            rp = Path(rp_str)
            rec = read(rp, None)
            if isinstance(rec, dict) and not rec.get('consumed', False):
                rec['consumed'] = True
                save(rp, rec)
        save(self.path, self.state)
        self.event('continuation_delivery_acknowledged',
                   event_signatures=[e['signature'] for e in delivery.get('events', [])],
                   wake=delivery.get('wake'),
                   receipt_keys=list(full_keys),
                   partial_receipt_keys=list((delivery.get('partial_ids') or {}).keys()))

    def adopt(self):
        entry = read(self.root / 'EXECUTION_PRODUCER.json')
        if not isinstance(entry, dict):
            entry = {}
        if not alive(entry):
            # A dead CLI whose controller was interrupted may still have unread
            # final output. Reconcile this exact stream before retrying its wake.
            saved = self.state.get('offset_cli') or {}
            if (saved and not saved.get('exited') and self.state.get('pending_delivery')
                    and saved.get('pid') and saved.get('start') is not None
                    and all(saved.get(k) == entry.get(k) for k in ('pid', 'start', 'stdout'))
                    and saved.get('stdout') == str(self.root / 'native-stdout.jsonl')):
                self.cli = dict(saved)
                self.last_result = dict(self.state.get('last_result') or {})
                self.event('cli_recover_tail', cli=self.cli)
                return True
            for path in Path('/proc').iterdir():
                if not path.name.isdigit():
                    continue
                x = identity(int(path.name))
                if not x or x['state'] in ('Z', 'X') or x['uid'] != os.getuid():
                    continue
                argv = [a.decode(errors='replace') for a in x['argv'] if a]
                try:
                    cwd_matches = (path / 'cwd').resolve() == self.root
                except OSError:
                    continue
                command_is_cli = bool(argv and
                    (Path(argv[0]).name in (self.engine, self.engine + '.exe') or
                     any(a in self.launcher[1:] for a in argv) or
                     (len(self.launcher) == 1 and argv[0] == self.launcher[0])))
                if cwd_matches and command_is_cli:
                    entry.update(pid=x['pid'], start=x['start'],
                                 stdout=str(self.root / 'native-stdout.jsonl'))
                    break
        if alive(entry):
            self.cli = dict(pid=entry['pid'], start=str(entry['start']),
                            stdout=entry.get('stdout', str(self.root / 'native-stdout.jsonl')))
            self.state['session_id'] = (valid_session_id(entry.get('session_id')) or
                                        valid_session_id(self.state.get('session_id')) or
                                        tail_session_id(self.cli['stdout']))
            try:
                cur_size = Path(self.cli['stdout']).stat().st_size
            except OSError:
                cur_size = 0
            def _align_offset_to_line_boundary(stdout_path, off, max_rewind=1048576):
                if off <= 0:
                    return 0
                try:
                    with Path(stdout_path).open('rb') as sfh:
                        sfh.seek(off - 1)
                        if sfh.read(1) == b'\n':
                            return off
                        win_start = max(0, off - max_rewind)
                        sfh.seek(win_start)
                        prefix = sfh.read(off - win_start)
                        nl_pos = prefix.rfind(b'\n')
                        if nl_pos >= 0:
                            return win_start + nl_pos + 1
                        return 0 if win_start == 0 else None
                except OSError:
                    return None

            saved_off = self.state.get('offset')
            saved_cli = self.state.get('offset_cli') or self.state.get('cli')
            same_cli = False
            restored_off = None
            if isinstance(saved_cli, dict):
                same_cli = (
                    (not saved_cli.get('exited'))
                    and str(saved_cli.get('pid') or '') == str(self.cli['pid'])
                    and str(saved_cli.get('start') or '') == str(self.cli['start'])
                    and (not saved_cli.get('stdout') or str(saved_cli.get('stdout')) == str(self.cli['stdout']))
                )
                if same_cli and isinstance(saved_off, int) and not isinstance(saved_off, bool) and 0 <= saved_off <= cur_size:
                    restored_off = _align_offset_to_line_boundary(self.cli['stdout'], saved_off)
            elif saved_cli is None and isinstance(saved_off, int) and not isinstance(saved_off, bool) and 0 <= saved_off <= cur_size:
                same_cli = True
                restored_off = _align_offset_to_line_boundary(self.cli['stdout'], saved_off)
            if same_cli and restored_off is not None:
                self.state['offset'] = restored_off
                saved_lr = self.state.get('last_result')
                self.last_result = dict(saved_lr) if isinstance(saved_lr, dict) else {}
            else:
                aligned_off = cur_size
                if cur_size > 0:
                    try:
                        with Path(self.cli['stdout']).open('rb') as sfh:
                            tail_start = max(0, cur_size - 1024 * 1024)
                            sfh.seek(tail_start)
                            chunk = sfh.read(cur_size - tail_start)
                            nl_pos = chunk.rfind(b'\n')
                            if nl_pos >= 0:
                                aligned_off = tail_start + nl_pos + 1
                            elif tail_start == 0:
                                aligned_off = 0
                    except OSError:
                        aligned_off = cur_size
                self.state['offset'] = aligned_off
                self.last_result = {}
                self.state['last_result'] = {}
            self.state['offset_cli'] = dict(self.cli)
            self.partial = b''
            self.useful = False
            self.event('cli_adopted', cli=self.cli, session_id=self.state.get('session_id'),
                       offset=self.state['offset'], stdout_size=cur_size)
            self._reset_cli_watchdog()
            self.cli_stdout_size = cur_size
            self.status('adopted_cli_running', cli=self.cli)
            return True
        self.state['session_id'] = (valid_session_id(self.state.get('session_id')) or
                                    valid_session_id(entry.get('session_id')) or
                                    tail_session_id(entry.get('stdout', self.root / 'native-stdout.jsonl')))
        return False

    def consume_stream(self):
        path = Path(self.cli['stdout'])
        start_off = int(self.state.get('offset') or 0)
        try:
            st_size = path.stat().st_size
            if start_off < 0 or start_off > st_size:
                start_off = 0
                self.partial = b''
            with path.open('rb') as stream:
                stream.seek(start_off)
                raw = stream.read(8 * 1024 * 1024)
                end_pos = stream.tell()
        except OSError:
            return
        if not raw:
            return
        last_nl = raw.rfind(b'\n')
        if last_nl >= 0:
            buf = self.partial + raw[:last_nl + 1]
            self.partial = b''
            self.state['offset'] = start_off + last_nl + 1
            lines = buf.split(b'\n')[:-1]
        elif len(raw) >= 8 * 1024 * 1024:
            self.partial = self.partial + raw
            self.state['offset'] = end_pos
            lines = []
        else:
            # Wait until trailing partial JSON line receives its newline before advancing offset
            return
        for line in lines:
            try:
                j = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(j, dict):
                continue
            sid = valid_session_id(j.get('session_id') or j.get('thread_id'))
            if sid:
                self.state['session_id'] = sid
            if self.engine == 'codex':
                typ = j.get('type')
                if typ in ('turn.completed', 'turn.failed'):
                    self.last_result = dict(type='result',
                        subtype='success' if typ == 'turn.completed' else 'error',
                        is_error=typ == 'turn.failed', usage=j.get('usage'),
                        result=self.last_result.get('result', '') if typ == 'turn.completed' else str(j.get('error', '')))
                    self.state['last_result'] = dict(self.last_result)
                    self.event('cli_result_observed_not_exit', subtype=typ, cli=self.cli)
                item = j.get('item', {})
                if typ == 'item.completed' and isinstance(item, dict):
                    if item.get('type') == 'agent_message':
                        self.last_result['result'] = str(item.get('text', ''))
                        self.state['last_result'] = dict(self.last_result)
                    if item.get('type') == 'file_change' and item.get('status') == 'completed':
                        self.useful = True
            if j.get('type') == 'result' and not j.get('parent_tool_use_id'):
                self.last_result = j
                self.state['last_result'] = dict(self.last_result)
                self.event('cli_result_observed_not_exit',
                           subtype=j.get('subtype'), is_error=j.get('is_error'),
                           cli=self.cli)
            message = j.get('message', {})
            if not isinstance(message, dict):
                continue
            for item in message.get('content', []):
                if not isinstance(item, dict):
                    continue
                if item.get('type') == 'tool_use':
                    self.tools[item.get('id')] = item.get('name')
                elif item.get('type') == 'tool_result' and not item.get('is_error'):
                    if self.tools.get(item.get('tool_use_id')) in (
                            'Write', 'Edit', 'NotebookEdit'):
                        self.useful = True

    def settle_exit(self):
        """Read the *last* protocol event and persist delivery before announcing exit."""
        if not self.cli or alive(self.cli) or (self.child is not None and self.child.poll() is None):
            return None
        while True:
            before = self.state.get('offset')
            self.consume_stream()
            if before == self.state.get('offset'):
                break
        rc = self.child.poll() if self.child else None
        result, exited = self.last_result, self.cli
        self.state['offset_cli'] = dict(exited, exited=True)
        self.cli = self.child = self.state['cli'] = None
        last = str(result.get('result', ''))
        ok = (not result.get('is_error') and rc in (None, 0)
              and result.get('type') == 'result' and result.get('subtype') == 'success')
        # Do not infer provider quota errors from research text in a successful response.
        reset = self.quota(last) if not ok else None
        if reset:
            self.state['retry_not_before'] = reset
            self.state['retry_reason'] = 'provider_quota'
        elif not ok:
            self.state['failure_retries'] = self.state.get('failure_retries', 0) + 1
            if self.state['failure_retries'] <= 3:
                self.state['retry_not_before'] = time.time() + 60
                self.state['retry_reason'] = 'bounded_runtime_recovery'
        else:
            self.state.update(failure_retries=0, retry_not_before=0)
            self.acknowledge_delivery()
        save(self.path, self.state)
        self.event('cli_os_exit', cli=exited, returncode=rc,
                   result_subtype=result.get('subtype'), result_error=result.get('is_error'),
                   watchdog_timeout_reason=self.cli_timeout_reason,
                   result_usage_snapshot=result.get('usage'),
                   cumulative_model_usage_do_not_sum=result.get('modelUsage'))
        self._reset_cli_watchdog()
        return ok

    def spawn(self, reason, events=None, wake=None, receipts=None):
        blocked = self.dispatch_blocked(wake=wake)
        if blocked:
            phase, fault = blocked
            self.event('dispatch_blocked', reason=reason, phase=phase, fault=fault)
            self.status(phase, fault=fault)
            return
        if self.child is not None and self.child.poll() is None:
            return
        if self.adopt():
            return
        sid = valid_session_id(self.state.get('session_id'))
        # Never acknowledge a terminal that was cut off while rendering the
        # prompt. Undelivered versions remain visible on the next owner pass.
        if events:
            batch, total = [], 2
            for ev in events:
                size = len(json.dumps(ev, ensure_ascii=False)) + 2
                if batch and total + size > 10000:
                    break
                batch.append(ev)
                total += size
            events = batch
        receipt_items = list(receipts or [])
        receipt_summary_text = ''
        delivery_plan = {'fully_delivered_keys': [], 'fully_delivered_paths': [], 'partial_ids': {}}
        if receipt_items:
            receipt_summary_text, delivery_plan = self._format_receipt_summaries(receipt_items)
        selected, superseded = _guidance(self.root, activate=True)
        instructions = {}
        for msg in selected + superseded:
            path = self.root / msg['file']
            instructions[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        advances = {n: (self.root / n).stat().st_mtime_ns for n in _advances(self.root)}
        if events or wake or receipt_items or instructions or advances:
            self.state['pending_delivery'] = dict(
                instructions=instructions, advances=advances,
                reason=reason,
                events=events or [],
                wake=wake,
                receipt_paths=[str(rp) for rp, _ in receipt_items],
                receipt_keys=[str(rec.get('event_key') or rp.name) for rp, rec in receipt_items],
                fully_delivered_receipt_paths=delivery_plan['fully_delivered_paths'],
                fully_delivered_receipt_keys=delivery_plan['fully_delivered_keys'],
                partial_ids=delivery_plan['partial_ids'],
                at=time.time(),
            )
            save(self.path, self.state)
        brief = json.dumps(events or [], ensure_ascii=False)
        wu_summary_text = ''
        wu = _load_work_unit()
        if wu is not None and hasattr(wu, 'readonly_task_summary'):
            try:
                ro = wu.readonly_task_summary(
                    self.root,
                    pending_receipts=self._summary_receipts(events, receipt_items),
                    user_guidance=selected,
                )
                if isinstance(ro, dict) and ro.get('summary_text'):
                    wu_summary_text = str(ro['summary_text']).strip()
            except Exception:
                wu_summary_text = ''
        prompt = (
            'Runtime event continuation, SAME original research workspace/session. '
            'Reason: ' + reason + '. Event observations: ' + brief + '. '
            'A producer exit or marker is not proof of scientific success: inspect actual '
            'result/failed receipts in .lemvo-receipts once, preserve completed stages and adopt live work. '
            'Follow the user’s objective, instructions and assigned work. For open research, '
            'use the result to choose the next action: carry forward a useful approach or '
            'replace it when it cannot address the observed problem. The last suggested '
            'step is revisable. If no independent work remains, '
            'register real producer identities/DONE/FAILED using the runtime wait tools '
            'and park without timed model polling. Do not terminate other jobs. '
            'Runtime owner—not the model—will wake this same session on the next event.')
        if wu_summary_text:
            prompt += '\nRead-only task & evidence summary:\n' + wu_summary_text
        if receipt_items:
            prompt += '\nRuntime milestone/advisory receipts: ' + receipt_summary_text
        if wake:
            prompt += '\nExplicit operational wake event: ' + json.dumps(wake, ensure_ascii=False)
        if selected:
            prompt += '\nUser guidance for this turn (respect scope and supersession):\n'
            prompt += '\n\n'.join('[%s, %s] %s' % (i['instruction_id'], i['scope'], i['body']) for i in selected)
        if not sid:
            files = ([self.initial_prompt_file] if self.initial_prompt_file else
                     [self.root / name for name in ('START.md', 'runbook.md', 'RUNBOOK.md')])
            initial = next((p for p in files if p and p.is_file()), None)
            if initial is None:
                self.state['failure_retries'] = 4
                self.event('configuration_fault', fault='missing_initial_prompt_without_session_id')
                self.status('runtime_fault', fault='missing_initial_prompt_without_session_id')
                return
            prompt = initial.read_text(encoding='utf-8') + '\n' + prompt
        if reason == 'repair_missing_runtime_handoff':
            prompt += (' Your previous CLI returned a wait/idle response without a live '
                       'registered dependency. Repair that runtime handoff once or '
                       'continue actual independent native work; do not repeatedly '
                       'return identical status or invent a user confirmation.')
        if self.engine == 'claude':
            args = list(self.launcher) + ['-p', prompt, '--verbose', '--output-format', 'stream-json']
            if sid:
                args += ['--resume', sid]
        else:
            args = list(self.launcher) + ['exec', '--skip-git-repo-check', '--json',
                                        '-s', os.environ.get('CODEX_SANDBOX', 'workspace-write')]
            if sid:
                args += ['resume', sid, prompt]
            else:
                args += [prompt]
        stdout = self.root / 'native-stdout.jsonl'
        stderr = self.root / 'execution-stderr.log'
        self.state['offset'] = stdout.stat().st_size if stdout.exists() else 0
        self.partial = b''
        self.tools = {}
        self.useful = False
        self.last_result = {}
        self.state['last_result'] = {}
        self.fingerprint_before = self.science_fingerprint()
        templates = Path(__file__).resolve().parent
        installer = templates / 'configure-event-runtime.py'
        if installer.is_file():
            try:
                configured = subprocess.run([sys.executable, str(installer), 'install',
                    '--root', str(self.root), '--engine', self.engine,
                    '--templates', str(templates)], stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=30)
                self.event('runtime_hooks_configured', returncode=configured.returncode)
                settings = self.root / '.claude' / 'settings.local.json'
                if self.engine == 'claude' and configured.returncode == 0 and settings.is_file():
                    args += ['--settings', str(settings)]
            except (OSError, subprocess.TimeoutExpired) as error:
                self.event('runtime_hooks_configuration_warning', error=type(error).__name__)
        env = os.environ.copy()
        if self.engine == 'claude':
            env['CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS'] = '0'
        try:
            with stdout.open('ab') as out, stderr.open('ab') as err:
                self.child = subprocess.Popen(args, cwd=self.root, stdin=subprocess.DEVNULL,
                                              stdout=out, stderr=err, start_new_session=True, env=env)
                heartbeat = templates / 'runtime-heartbeat.py'
                if heartbeat.is_file():
                    subprocess.Popen([sys.executable, str(heartbeat), '--root', str(self.root),
                        '--parent', str(self.child.pid)], cwd=self.root, stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=err, start_new_session=True)
        except OSError as exc:
            retries = self.state.get('failure_retries', 0) + 1
            self.state['failure_retries'] = retries
            if retries <= 3:
                self.state['retry_not_before'] = time.time() + 60
                self.state['retry_reason'] = 'bounded_launch_recovery'
            self.event('cli_launch_failed', error=type(exc).__name__, retries=retries)
            self.status('cpu_backoff' if retries <= 3 else 'runtime_fault',
                        fault='cli_launch_failed')
            return
        x = identity(self.child.pid)
        self.cli = dict(pid=self.child.pid, start=x['start'] if x else None, stdout=str(stdout))
        self.state['offset_cli'] = dict(self.cli)
        entry = dict(self.cli, session_id=sid, engine=self.engine,
                     execution='direct native research',
                     lifecycle_owner_pid=os.getpid(), at=time.time())
        entry['continuation_id'] = 'native-cont-' + str(int(time.time() * 1000000000))
        entry['dispatch_event_id'] = wake.get('event_id') if wake else None
        save(self.root / 'EXECUTION_PRODUCER.json', entry)
        self.state['last_dispatch_at'] = time.time()
        self.state['launch_count'] = self.state.get('launch_count', 0) + 1
        self.event('cli_spawned', reason=reason, cli=self.cli, session_id=sid,
                   terminal_signatures=[e['signature'] for e in events or []],
                   continuation_id=entry['continuation_id'], wake=wake)
        self._reset_cli_watchdog()
        self.cli_stdout_size = int(self.state.get('offset') or 0)
        self.status('cli_running', cli=self.cli)

    def quota(self, text):
        lower = text.lower()
        hit = ('429' in text or '1308' in text) and any(
            word in lower for word in ('quota', 'limit', '1308', '额度', '上限'))
        if not hit:
            return None
        helper = self.runtime / 'quota_runtime.py'
        if helper.exists():
            try:
                spec = importlib.util.spec_from_file_location('project_quota_runtime', helper)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                info = module.quota_info(429, text)
                if info.get('reset_not_before_epoch'):
                    return max(time.time() + 10, float(info['reset_not_before_epoch']) + 10)
            except Exception as exc:
                self.event('quota_parser_error_cpu_fallback', error=type(exc).__name__)
        match = re.search(r'(?:reset_at|reset_not_before_epoch)[\s\":=]+(\d{10}(?:\.\d+)?)', text)
        if match:
            return max(time.time() + 10, float(match.group(1)) + 10)
        return time.time() + 1800

    def stopped(self):
        return any((self.root / name).exists() for name in ('PAUSE', 'STOP', 'CAMPAIGN-DONE')) or (self.runtime / 'PAUSE').exists()

    def run(self):
        with (self.runtime / 'execution-owner.lock').open('a+') as common:
            try:
                fcntl.flock(common, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.event('execution_owner_busy_no_dispatch')
                return
            self._run_owned()

    def _drain_delivery(self):
        """Commit only at a free owner boundary. Guidance gets the first turn."""
        if self.cli or self.state.get('pending_delivery') or not (self.root / '.lemvo-delivery').is_dir():
            return
        def allowed():
            return not (self.dispatch_blocked() or _has_eligible_guidance(self.root) or _advances(self.root))
        if allowed():
            je = self._load_job_events()
            if je is not None:
                je._delivery.drain(self.root, allow=allowed, native=True)

    def _run_owned(self):
        with (self.runtime / 'native_owner.lock').open('a+') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            me = identity(os.getpid())
            save(self.runtime / 'native_owner.json',
                 dict(pid=os.getpid(), start=me['start'], root=str(self.root),
                      scientific_policy=False))
            adopted = self.adopt()
            idle_fp = self.science_fingerprint()
            self.state.setdefault('handoff_repair_used', False)
            self.state.setdefault('failure_retries', 0)
            self.state.setdefault('retry_not_before', 0)
            if not adopted:
                self.status('waiting_event', cli=None)
            while not self.stopped():
                jobs = self.jobs()
                if not self.cli:
                    self._drain_delivery()
                if self.cli:
                    self.consume_stream()
                    if alive(self.cli) or (self.child is not None and self.child.poll() is None):
                        wd_state, wd_idle, wd_elapsed, wd_cfg = self._check_cli_watchdog()
                        steer_dir = self.root / '.lemvo-steer-queue'
                        pend_steer = sum(1 for _ in steer_dir.glob('q-*.md')) if steer_dir.is_dir() else 0
                        self.status('cli_running', cli=self.cli, watchdog_state=wd_state,
                                    idle_sec=wd_idle, elapsed_sec=wd_elapsed, pending_steer=pend_steer)
                        time.sleep(min(self.poll, wd_cfg['POLL_SEC']) if wd_cfg.get('POLL_SEC') else self.poll)
                        continue
                    if self.settle_exit():
                        self._drain_delivery()
                        last = str(self.last_result.get('result', ''))
                        changed = self.science_fingerprint() != self.fingerprint_before
                        wait_intent = _wait_intent(last)
                        event_pending = bool(
                            self.pending_terminals(jobs)
                            or self.pending_wake()
                            or self.pending_lemvo_receipts()
                            or _has_eligible_guidance(self.root) or _advances(self.root)
                        )
                        if (self.useful or changed) and not wait_intent and not event_pending and not self._pending_commit:
                            self.state['handoff_repair_used'] = False
                            self.spawn('native_work_handoff')
                            continue
                        # Only an actual repair dispatch spends the one repair.
                        # A watch-only job turn parks without a second model call.
                        if self._active_registered_job:
                            self.state['handoff_repair_used'] = False
                    idle_fp = self.science_fingerprint()
                    self.status('waiting_event', idle_fingerprint=idle_fp)
                wake = self.pending_wake()
                blocked = self.dispatch_blocked(wake=wake)
                if blocked:
                    self.status(blocked[0], fault=blocked[1])
                    time.sleep(self.poll)
                    continue
                retry = float(self.state.get('retry_not_before', 0))
                if self.state.get('failure_retries', 0) > 3:
                    changed = self.science_fingerprint() != idle_fp
                    prior = self.state.get('pending_delivery') or {}
                    same_wake = not wake or wake == prior.get('wake')
                    new_input = any(p.name not in (prior.get('instructions') or {}) for p in
                                    (self.root / '.lemvo-steer-queue').glob('q-*.md')) and _has_eligible_guidance(self.root)
                    if same_wake and not changed and not new_input:
                        self.status('runtime_fault', fault='bounded_runtime_retries_exhausted')
                        time.sleep(self.poll)
                        continue
                    self.state['failure_retries'] = 0
                    self.state['retry_not_before'] = 0
                    if not same_wake:
                        self.spawn('explicit_runtime_repair_wake', wake=wake)
                        continue
                    idle_fp = self.science_fingerprint()
                if retry and time.time() < retry:
                    self.status('cpu_backoff')
                    time.sleep(self.poll)
                    continue
                delivery = self.state.get('pending_delivery')
                if delivery:
                    self.state['retry_not_before'] = 0
                    retry_receipts = []
                    for rp_str in delivery.get('receipt_paths', []):
                        rp = Path(rp_str)
                        rec = read(rp, None)
                        if isinstance(rec, dict):
                            retry_receipts.append((rp, rec))
                    self.spawn(delivery['reason'], delivery.get('events'), delivery.get('wake'), receipts=retry_receipts)
                    continue
                events = self.pending_terminals(jobs)
                lemvo_recs = self.pending_lemvo_receipts(events)
                guided_input = _has_eligible_guidance(self.root) or _advances(self.root)
                if events or wake or lemvo_recs or guided_input:
                    self.state['handoff_repair_used'] = False
                    self.state['retry_not_before'] = 0
                    if guided_input:
                        spawn_reason = 'user_guidance'
                    elif wake:
                        spawn_reason = 'explicit_operational_wake'
                    elif events or any(rec.get('trigger') == 'job-terminal' for _, rec in lemvo_recs):
                        spawn_reason = 'registered_producer_terminal'
                    elif any(rec.get('trigger') == 'job-milestone' for _, rec in lemvo_recs):
                        spawn_reason = 'lemvo_job_milestone'
                    else:
                        spawn_reason = 'lemvo_runtime_advisory'
                    self.spawn(spawn_reason, events, wake, receipts=lemvo_recs)
                    continue
                if retry:
                    if time.time() >= retry:
                        reason = self.state.pop('retry_reason', 'runtime_recovery')
                        self.state['retry_not_before'] = 0
                        self.spawn(reason)
                        continue
                    self.status('cpu_backoff')
                else:
                    current = self.science_fingerprint()
                    active = self._active_registered_job
                    if current != idle_fp:
                        idle_fp = current
                        self.state['handoff_repair_used'] = False
                        self.spawn('actual_native_handoff_file_change')
                        continue
                    if not active and not self.state['handoff_repair_used']:
                        self.state['handoff_repair_used'] = True
                        self.spawn('repair_missing_runtime_handoff')
                        continue
                    if not active:
                        self.status('runtime_fault', fault='missing_event_dependency_after_repair')
                    else:
                        self.status('cpu_waiting_registered_jobs')
                time.sleep(self.poll)
            self.status('owner_paused_no_further_dispatch')
            self.event('owner_paused', active_cli_preserved=self.cli)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--poll', type=float, default=3)
    parser.add_argument('--engine', choices=['claude', 'codex'], default='claude')
    parser.add_argument('--launcher-json', help='JSON argv prefix for the actual CLI or provider launcher; no shell interpolation')
    parser.add_argument('--session-id', help='Existing Claude session UUID or Codex thread UUID')
    parser.add_argument('--initial-prompt-file', type=Path, help='First-launch authorized task; defaults to START.md or runbook.md')
    args = parser.parse_args()
    try:
        Owner(args.root, args.poll,
              json.loads(args.launcher_json) if args.launcher_json else None,
              args.engine, args.session_id, args.initial_prompt_file).run()
    except (ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
