#!/usr/bin/env python3
"""Shared deterministic primitives for Lemvo runtime templates.

Single source of truth for atomic JSON/text writes, cross-platform file locks,
/proc process identity & start-epoch checks, YAML budget/gate inspection, and
sibling module loading. Python 3.6+ stdlib only; no model or job control.
"""
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

try:
    import fcntl
except ImportError:
    fcntl = None

HARD_STATUSES = frozenset(('STOP', 'STOPPED', 'PAUSED'))
HUMAN_STATUSES = frozenset((
    'WAITING_USER', 'HOLD', 'EVIDENCE_HOLD', 'STOPPED_INCONCLUSIVE',
    'BLOCKED', 'BLOCKED_USER', 'BLOCKED-USER',
))
DONE_STATUSES = frozenset(('COMPLETED', 'CONCLUDED', 'CAMPAIGN_DONE', 'CAMPAIGN-DONE'))
INVALID_CAP_SOURCES = frozenset(('', 'unknown', 'none', 'null', '-', 'n/a'))
NON_TERMINAL_MARKER_STATES = frozenset((
    'running', 'pending', 'queued', 'active', 'starting', 'started',
    'in_progress', 'processing', 'training', 'initializing', 'loading',
    'waiting', 'scheduled', 'submitted',
))
FAILED_MARKER_STATES = frozenset((
    'failed', 'fail', 'failure', 'error', 'errored', 'oom', 'out_of_memory',
    'crashed', 'crash', 'aborted', 'abort', 'killed', 'cancelled', 'canceled',
    'timed_out', 'timeout', 'exception', 'invalid',
))
SUCCEEDED_MARKER_STATES = frozenset((
    'succeeded', 'success', 'ok', 'complete', 'completed', 'done', 'finished', 'passed',
))
AUTO_JOB_ID_PREFIXES = (
    'registered-', 'visible-pid-', 'auto-adopted-', 'observed-dead-pid-', 'native:', 'lemvo:',
)


def classify_marker_json(obj, expected_run_id=None, expected_pid=None, expected_start=None,
                         expected_attempt_id=None, is_failed_marker=False,
                         default_succeeded_without_status=False, has_metrics_payload=False):
    """Shared terminal/non-terminal/stale interpretation for JSON result & sentinel markers."""
    if not isinstance(obj, dict):
        return 'incomplete'
    if expected_run_id and not str(expected_run_id).startswith(AUTO_JOB_ID_PREFIXES):
        if obj.get('run_id') and str(expected_run_id) != str(obj['run_id']):
            return 'stale'
    obj_aid = obj.get('attempt_id') if obj.get('attempt_id') is not None else obj.get('resume_attempt_id')
    if obj_aid is not None and expected_attempt_id is not None and str(obj_aid) != str(expected_attempt_id):
        return 'stale'
    obj_pstart = obj.get('pid_start') if obj.get('pid_start') is not None else obj.get('resume_pid_start')
    if obj_pstart is not None and expected_start is not None and str(obj_pstart) != str(expected_start):
        return 'stale'
    obj_pid = obj.get('pid') if obj.get('pid') is not None else obj.get('resume_pid')
    if obj_pid is not None and expected_pid is not None and str(obj_pid) != str(expected_pid):
        return 'stale'

    raw_status = str(obj.get('status', '')).strip().lower()
    raw_state = str(obj.get('state', '')).strip().lower()
    norm_status = raw_status.replace('-', '_')
    norm_state = raw_state.replace('-', '_')
    eff = norm_status if norm_status else norm_state
    code = obj.get('exit_code')
    is_int_code = isinstance(code, int) and not isinstance(code, bool)

    if norm_status in NON_TERMINAL_MARKER_STATES or (not norm_status and norm_state in NON_TERMINAL_MARKER_STATES):
        return 'non-terminal'
    # rc is a process return code, including for wrappers without a manifest.
    if 'rc' in obj and (type(obj['rc']) is not int or obj['rc'] != 0):
        return 'failed'
    if (norm_status in FAILED_MARKER_STATES
            or (not norm_status and norm_state in FAILED_MARKER_STATES)
            or (is_int_code and code != 0)
            or obj.get('is_error') is True):
        return 'failed'
    if norm_status in SUCCEEDED_MARKER_STATES or (not norm_status and norm_state in SUCCEEDED_MARKER_STATES):
        return 'succeeded' if (code is None or (is_int_code and code == 0)) else 'failed'
    if is_failed_marker:
        return 'failed'
    if not eff and (code is None or (is_int_code and code == 0)) and (
        default_succeeded_without_status or has_metrics_payload
    ):
        return 'succeeded'
    return 'unknown'


JOB_BINDING_KEYS = ('project_uid', 'run_uid', 'attempt_uid', 'arm_id')
# Local provenance, never part of the scientific payload or the event key.
JOB_CONTEXT_KEYS = ('expected_delivery', 'producer_context', 'delivery_uid')
# Routing links can be shared across jobs. They never establish ownership.
JOB_ROUTING_KEYS = ('comparison_group', 'depends_on', 'branch', 'branch_id',
                    'method_branch', 'family_id', 'dag_independent', 'delivery_batch_id', 'delivery_batch_size')


def apply_runtime_job_fields(target, rj, source_label):
    """Project an authoritative .runtime-events job record onto a .lemvo-jobs entry."""
    jid = str(rj['job_id'])
    pid = int(rj['pid'])
    pstart = str(rj['start'])
    same_process = (str(target.get('pid') or pid) == str(pid)
                    and str(target.get('pid_start') or target.get('start') or pstart) == pstart)
    for key in JOB_BINDING_KEYS:
        if not same_process:
            target.pop(key, None)
        if not target.get(key) and rj.get(key):
            target[key] = rj[key]
    for key in JOB_ROUTING_KEYS + JOB_CONTEXT_KEYS + ('expected_children',):
        if not same_process:
            target.pop(key, None)
        if rj.get(key) is not None:
            target[key] = rj[key]
    prev_id = str(target.get('job_id') or target.get('run_id') or target.get('name') or '')
    if (not prev_id or target.get('auto_adopted')
            or (prev_id.startswith(('auto-adopted-', 'visible-pid-'))
                and not jid.startswith(('auto-adopted-', 'visible-pid-')))):
        target['name'] = jid
        target['run_id'] = jid
        target.pop('auto_adopted', None)
    else:
        target.setdefault('name', jid)
        target.setdefault('run_id', jid)
    target['job_id'] = jid
    if 'auto_job_id' in rj:
        target['auto_job_id'] = rj['auto_job_id']
    target['pid'] = pid
    target['pid_start'] = pstart
    if not same_process or not target.get('started_epoch'):
        target['started_epoch'] = rj.get('registered_at') or proc_start_epoch(pstart) or time.time()
    if rj.get('registered_at') is not None:
        target['registered_at'] = rj['registered_at']
    if target.get('source') not in ('event-wait', 'runtime-events-sync'):
        target['source'] = source_label

    if rj.get('result_file'):
        target['result_file'] = rj['result_file']
    done_files = [str(x) for x in (rj.get('done_files') or []) if isinstance(x, str) and x]
    failed_files = [str(x) for x in (rj.get('failed_files') or []) if isinstance(x, str) and x]
    for alias in ('done_path', 'terminal_receipt', 'wait_file'):
        target.pop(alias, None)
    if done_files:
        target['done_file'] = done_files[0]
        target['done_files'] = list(done_files)
    else:
        target.pop('done_file', None)
        target['done_files'] = []
    target.pop('failed_path', None)
    if failed_files:
        target['failed_file'] = failed_files[0]
        target['failed_files'] = list(failed_files)
    else:
        target.pop('failed_file', None)
        target.pop('failed_files', None)
    if rj.get('done_format') and rj.get('done_format') != 'auto':
        target['done_format'] = rj['done_format']
    else:
        target.pop('done_format', None)
    if rj.get('accept_cached_markers'):
        target['accept_cached_markers'] = True
    else:
        target.pop('accept_cached_markers', None)
    return target


def load_json(path, default=None, encoding='utf-8-sig'):
    """Read JSON from path safely; return default on missing/corrupt/unreadable files."""
    try:
        return json.loads(Path(path).read_text(encoding=encoding))
    except (OSError, ValueError, UnicodeError):
        return default


def atomic_write(path, value, indent=2, sort_keys=False, fsync=True,
                 trailing_newline=False, compact=False):
    """Atomically write string or JSON value to path via temp file in same directory."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + p.name + '-', dir=str(p.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            if isinstance(value, str):
                stream.write(value)
            elif compact:
                json.dump(value, stream, ensure_ascii=False, sort_keys=sort_keys,
                          separators=(',', ':'))
                if trailing_newline:
                    stream.write('\n')
            else:
                json.dump(value, stream, ensure_ascii=False, indent=indent,
                          sort_keys=sort_keys)
                if trailing_newline:
                    stream.write('\n')
            stream.flush()
            if fsync:
                os.fsync(stream.fileno())
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


@contextmanager
def locked_file(path):
    """Acquire an exclusive advisory lock (POSIX flock / Windows msvcrt)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a+b') as stream:
        if fcntl is not None:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        else:
            import msvcrt
            if stream.seek(0, 2) == 0:
                stream.write(b'0')
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            else:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def output_activity(path, offset, end, diagnostics, stderr=False):
    """Ignore recycled warnings without confusing repeated streamed tokens with a hang.

    Read a bounded tail, never retain log text. Each process gets its own small
    window of diagnostic signatures; real tool and model events renew the clock.
    """
    if end <= offset:
        return False
    try:
        with Path(path).open('rb') as f:
            start = max(offset, end - 65536)
            f.seek(start)
            data = f.read(end - start)
    except OSError:
        return True  # uncertain output is no reason to time out a live CLI
    changed = False
    for raw in data.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not stderr:
            if line.startswith(b'{'):
                try:
                    event = json.loads(line.decode('utf-8', 'replace'))
                except ValueError:
                    return True  # possibly a partial tool or token event
                if not isinstance(event, dict) or event.get('type') not in (
                        'error', 'warning', 'retry', 'reconnecting', 'ping', 'heartbeat'):
                    return True
                line = str(event.get('message') or event.get('error') or event.get('type')).encode()
            elif not re.search(br'(?i)\b(warn(?:ing)?|error|retry(?:ing)?|reconnecting)\b', line):
                return True
        # Timestamped diagnostics and retry counters often change on every poll.
        line = re.sub(br'^(?:\[?\d{4}-\d\d-\d\d[T ])?\d\d:\d\d:\d\d[\d.Z+:-]*\]?\s*', b'', line)
        if re.search(br'(?i)retry|reconnect|backoff', line):
            line = re.sub(br'\d+', b'#', line)
        signature = hashlib.sha256(line).digest()
        if signature not in diagnostics:
            diagnostics.append(signature)
            del diagnostics[:-32]
            changed = True
    return changed


def proc_identity(pid, proc_root='/proc', include_argv=False):
    """Return /proc identity dict {pid, start, state, ppid, uid[, argv]} or None."""
    try:
        pid_i = int(pid)
        if pid_i <= 0:
            return None
        pdir = Path(proc_root) / str(pid_i)
        fields = (pdir / 'stat').read_text().rsplit(')', 1)[1].split()
        out = {
            'pid': pid_i,
            'start': fields[19],
            'state': fields[0],
            'ppid': int(fields[1]),
            'uid': pdir.stat().st_uid,
        }
        if include_argv:
            out['argv'] = (pdir / 'cmdline').read_bytes().split(b'\0')
        return out
    except (OSError, ValueError, TypeError, IndexError):
        return None


def process_start_ticks(pid, proc_root='/proc'):
    """Return starttime ticks for a live non-zombie process, else None."""
    item = proc_identity(pid, proc_root=proc_root)
    if not item or item['state'] in ('Z', 'X'):
        return None
    return item['start']


def proc_start_epoch(start_ticks, proc_root='/proc'):
    """Convert /proc/<pid>/stat starttime ticks to Unix epoch seconds, or None."""
    if not start_ticks:
        return None
    try:
        boot = next(
            int(line.split()[1])
            for line in (Path(proc_root) / 'stat').read_text().splitlines()
            if line.startswith('btime ')
        )
        return boot + float(start_ticks) / os.sysconf('SC_CLK_TCK')
    except (OSError, ValueError, TypeError, StopIteration, AttributeError):
        return None


def pid_alive(pid, expected_start=None, require_same_uid=False, proc_root='/proc'):
    """Verify live non-zombie process matching optional UID and /proc start ticks."""
    item = proc_identity(pid, proc_root=proc_root)
    if not item or item['state'] in ('Z', 'X'):
        return False
    if require_same_uid and hasattr(os, 'getuid') and item['uid'] != os.getuid():
        return False
    if expected_start is not None and str(expected_start) != item['start']:
        return False
    return True


def ancestor_pids(proc_root='/proc'):
    """Collect current process PID, ppid chain up to PID 1, and os.getppid()."""
    result = set()
    pid = os.getpid()
    for _ in range(64):
        if pid in result or pid <= 1:
            break
        result.add(pid)
        item = proc_identity(pid, proc_root=proc_root)
        if not item:
            break
        pid = item['ppid']
    result.add(os.getppid())
    return result


def load_sibling(anchor_file, filename, cache=None):
    """Import a sibling template module by filename without altering sys.path permanently."""
    path = Path(anchor_file).resolve().with_name(filename)
    key = str(path)
    if cache is not None and key in cache:
        return cache[key]
    mod_name = '_lemvo_' + filename.replace('.', '_').replace('-', '_')
    spec = importlib.util.spec_from_file_location(mod_name, key)
    if spec is None or spec.loader is None:
        raise OSError('Cannot load sibling helper: ' + key)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if cache is not None:
        cache[key] = mod
    return mod


def _strip_comment_scalar(raw):
    quote, chars = None, []
    for ch in raw.strip():
        if ch in ('"', "'"):
            if quote == ch:
                quote = None
            elif quote is None:
                quote = ch
        if ch == '#' and quote is None:
            break
        chars.append(ch)
    return ''.join(chars).strip().strip("'\"")


def parse_budget_yaml(state_path):
    """Parse indented budget: keys from research-state.yaml (comment-aware)."""
    out = {}
    p = Path(state_path)
    if not p.is_file():
        return out
    top = ''
    try:
        lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return out
    for raw in lines:
        line = re.sub(r'\s+#.*$', '', raw).rstrip()
        m = re.match(r'^(\s*)([A-Za-z_][\w-]*)\s*:\s*(.*)$', line)
        if not m:
            continue
        indent, key, val = len(m.group(1)), m.group(2), m.group(3).strip().strip('"\'')
        if indent == 0:
            top = key
        elif top == 'budget' and indent == 2:
            out[key] = val
    return out


def budget_exhausted(root):
    """True only when unit=usd, cap_authorized=yes, provenance valid, and used >= cap."""
    b = parse_budget_yaml(Path(root) / 'research-state.yaml')
    if b.get('unit', '').strip().lower() != 'usd':
        return False
    auth = b.get('cap_authorized', '').strip().lower()
    src = b.get('cap_source', '').strip().lower()
    if auth != 'yes' or src in INVALID_CAP_SOURCES:
        return False
    try:
        cap = float(b.get('total_cap', ''))
        used = float(b.get('used', ''))
    except (ValueError, TypeError):
        return False
    return used >= cap


def authorization_semantic_sha(root, delivery=False):
    """Hash authorization, constraint, and charter semantics, ignoring accounting/heartbeat fields."""
    root_p = Path(root)
    h = hashlib.sha256()
    charter_p = root_p / 'CHARTER.md'
    if charter_p.is_file():
        try:
            h.update(b'CHARTER:')
            h.update(charter_p.read_bytes())
        except OSError:
            pass
    state_p = root_p / 'research-state.yaml'
    if state_p.is_file():
        try:
            lines = state_p.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            lines = []
        top = ''
        allow_top_sections = frozenset(('project', 'research_plan', 'constraints', 'authorization'))
        allow_top_scalars = frozenset(('campaign_status', 'measurement_state', 'root_status', 'status'))
        allow_budget_keys = frozenset(('unit', 'total_cap', 'cap_authorized', 'cap_source'))
        allow_wait_keys = frozenset(('question', 'question_id', 'resolved_question_id'))
        if delivery:
            # A plan revision or a temporary pause is not a new grant. Check
            # live waits separately, and pin only the scope of the delivery.
            allow_top_sections = frozenset(('constraints', 'authorization'))
            allow_top_scalars = allow_wait_keys = ()
        acct_sub_keys = frozenset((
            'total_turns', 'total_wall_time_min', 'total_cost', 'total_cost_usd',
            'total_tokens_in', 'total_tokens_out', 'cost_usd_total',
            'prep_turns', 'prep_wall_time_min', 'prep_cost', 'work_turns', 'stall_count',
            'last_informative_observation', 'last_seen_observation',
            'last_informative_artifact', 'last_artifact_sha', 'session_id',
            'used_hours', 'basis', 'migrated',
            'updated_utc', 'last_turn_id', 'wall_time_min', 'wall_time', 'tokens',
            'used', 'remaining', 'last_delta', 'last_cost', 'last_cost_usd',
        ))
        kept = []
        pending_header = None
        for raw in lines:
            m = re.match(r'^(\s*)([\w-]+)\s*:\s*(.*)$', raw)
            if m:
                indent, key, raw_v = len(m.group(1)), m.group(2).strip().lower(), m.group(3).strip()
                if indent == 0:
                    top = key
                    pending_header = None
                    if key in allow_top_scalars and raw_v:
                        kept.append(key + ':' + raw_v)
                    elif (delivery and (key in allow_top_sections or key == 'budget')
                          and raw_v and not raw_v.startswith('#')):
                        # Flow maps/scalars have no child line to flush pending_header.
                        kept.append(raw.rstrip())
                    elif key in allow_top_sections or key in ('budget', 'runtime_wait'):
                        pending_header = raw.rstrip() if raw_v else (key + ':')
                else:
                    line_keep = False
                    if top in allow_top_sections and key not in acct_sub_keys:
                        line_keep = True
                    elif top == 'budget' and key in allow_budget_keys:
                        line_keep = True
                    elif top == 'runtime_wait' and key in allow_wait_keys:
                        line_keep = True
                    if line_keep:
                        if pending_header is not None:
                            kept.append(pending_header)
                            pending_header = None
                        kept.append(raw.rstrip())
            else:
                if top in allow_top_sections and raw.strip() and not raw.lstrip().startswith('#'):
                    if pending_header is not None:
                        kept.append(pending_header)
                        pending_header = None
                    kept.append(raw.rstrip())
        h.update(b'\nSTATE:')
        h.update('\n'.join(kept).encode('utf-8'))
    return h.hexdigest()


def parse_job_registry_entries(raw):
    """Parse list or dict/id-map job registry payloads into (entries_list, valid_bool)."""
    if raw == {}:
        return [], True
    if isinstance(raw, list):
        return list(raw), True
    if isinstance(raw, dict) and isinstance(raw.get('jobs'), list):
        return list(raw.get('jobs') or ()), True
    if isinstance(raw, dict) and isinstance(raw.get('jobs'), dict):
        out = []
        for k, v in raw.get('jobs').items():
            if isinstance(v, dict):
                item = dict(v)
                if not item.get('job_id'):
                    item['job_id'] = item.get('run_id') or str(k)
                out.append(item)
            else:
                out.append(v)
        return out, True
    if isinstance(raw, dict) and all(isinstance(v, dict) for v in raw.values()):
        out = []
        for k, v in raw.items():
            item = dict(v)
            if not item.get('job_id'):
                item['job_id'] = item.get('run_id') or str(k)
            out.append(item)
        return out, True
    return None, False


def job_current_attempt_pids(job):
    """Return (has_resumed, resumed_pid_specs, base_pid_specs) preferring verified resumed attempts."""
    if not isinstance(job, dict):
        return False, (), ()
    has_resumed = bool(job.get('resume_pid') or job.get('resumed_pid') or job.get('current_pid'))
    r_start = job.get('resume_pid_start') if job.get('resume_pid_start') is not None else (
        job.get('resumed_pid_start') if job.get('resumed_pid_start') is not None else job.get('resume_start')
    )
    rs_start = job.get('resumed_pid_start') if job.get('resumed_pid_start') is not None else r_start
    resumed_specs = (
        ('resume_pid', r_start),
        ('resumed_pid', rs_start),
        ('current_pid', job.get('current_pid_start')),
    )
    base_specs = (
        ('pid', job.get('pid_start') if job.get('pid_start') is not None else job.get('start')),
        ('driver_pid', job.get('driver_pid_start')),
    )
    return has_resumed, resumed_specs, base_specs


def attached_jobs_for_cli(root, engine_pid):
    """Single source of truth for registered live jobs/retries descended from engine_pid."""
    if not engine_pid:
        return []
    try:
        engine_pid = int(engine_pid)
    except (ValueError, TypeError):
        return []
    if engine_pid <= 0:
        return []
    root_p = Path(root)
    protected = []
    seen_ids = set()
    terminal_statuses = (
        'succeeded', 'success', 'ok', 'complete', 'completed',
        'failed', 'error', 'oom', 'crashed', 'timed_out', 'ended', 'stale', 'cancelled',
    )
    has_uid = hasattr(os, 'getuid')
    my_uid = os.getuid() if has_uid else None

    for rel in ('.runtime-events/jobs.json', '.lemvo-jobs.json', '.lemvo-runtime/jobs.json'):
        p = root_p / rel
        if not p.is_file():
            continue
        raw = load_json(p, None)
        jobs, ok = parse_job_registry_entries(raw)
        if not ok:
            if rel == '.lemvo-jobs.json' and not protected:
                return ['unreadable-job-registry']
            protected.append('unreadable-job-registry')
            continue
        for job in jobs:
            if not isinstance(job, dict):
                if rel == '.lemvo-jobs.json' and not protected:
                    return ['invalid-job-registry']
                protected.append('invalid-job-registry')
                continue
            st_low = str(job.get('status') or '').strip().lower()
            has_resumed, resumed_specs, base_specs = job_current_attempt_pids(job)
            # A live verified retry attempt overrides stale prior-attempt terminal status.
            cand_batches = [resumed_specs]
            if st_low not in terminal_statuses and job.get('already_harvested') is not True:
                cand_batches.append(base_specs)
            checked_pids = set()
            matched_job = False
            for cand_specs in cand_batches:
                if matched_job:
                    break
                for pid_key, exp_start in cand_specs:
                    if matched_job:
                        break
                    try:
                        pid = int(job.get(pid_key) or 0)
                    except (ValueError, TypeError):
                        continue
                    if pid <= 0 or pid in checked_pids:
                        continue
                    checked_pids.add(pid)
                    ident = proc_identity(pid)
                    if not ident or ident['state'] in ('Z', 'X'):
                        continue
                    if has_uid and ident['uid'] != my_uid:
                        continue
                    if exp_start and str(exp_start) != str(ident['start']):
                        continue
                    seen = set()
                    cur = pid
                    while cur > 1 and cur not in seen:
                        if cur == engine_pid:
                            label = str(job.get('run_id') or job.get('job_id') or job.get('label') or job.get('name') or pid)
                            if label not in seen_ids:
                                seen_ids.add(label)
                                protected.append(label)
                            matched_job = True
                            break
                        seen.add(cur)
                        c_ident = proc_identity(cur)
                        if not c_ident:
                            break
                        cur = c_ident['ppid']
    return protected


def contract_gate_state(root, include_resource=True, check_pause_files=False, state_text=None):
    """Inspect WAIT/HARD/DONE/HUMAN status consistently across runtime & owner."""
    root = Path(root)
    state_path = root / 'research-state.yaml'
    statuses = set()
    runtime_wait = {}
    if state_text is not None or state_path.is_file():
        top = ''
        try:
            lines = (state_text if state_text is not None else
                     state_path.read_text(encoding='utf-8', errors='replace')).splitlines()
        except OSError:
            lines = []
        for raw in lines:
            m = re.match(r'^(\s*)([\w-]+)\s*:\s*(.*)$', raw)
            if not m:
                continue
            indent, key, raw_val = len(m.group(1)), m.group(2), m.group(3)
            val = _strip_comment_scalar(raw_val)
            if indent == 0:
                top = key
                if key in ('campaign_status', 'measurement_state', 'root_status', 'status') and val:
                    statuses.add(val.upper())
            elif indent == 2:
                if top == 'project' and key == 'status' and val:
                    statuses.add(val.upper())
                elif top == 'runtime_wait' and key in ('question', 'question_id', 'resolved_question_id'):
                    runtime_wait[key] = val
    markers = {n for n in ('STOP', 'HOLD', 'BLOCKED-USER', 'CAMPAIGN-DONE') if (root / n).is_file()}
    values = statuses | markers
    if values & HARD_STATUSES or (check_pause_files and ((root / 'PAUSE').is_file() or (root / '.runtime-events/PAUSE').is_file())):
        return 'hard', '|'.join(sorted(values & HARD_STATUSES)) or 'PAUSE', runtime_wait
    if values & DONE_STATUSES:
        return 'done', '|'.join(sorted(values & DONE_STATUSES)), runtime_wait
    if values & HUMAN_STATUSES:
        return 'human', '|'.join(sorted(values & HUMAN_STATUSES)), runtime_wait
    sg_path = root / '.lemvo-supervisor-gate.json'
    if sg_path.is_file():
        sg = load_json(sg_path, None)
        if isinstance(sg, dict):
            sg_status = str(sg.get('status') or 'pending').strip().lower()
            sg_valid = sg_status not in ('resolved', 'cancelled', 'closed', 'answered')
            qid = str(sg.get('question_id') or '').strip()
            if qid and runtime_wait.get('resolved_question_id') == qid:
                sg_valid = False
            sem_sha = str(sg.get('auth_semantic_sha256') or '').strip()
            if sg_valid and sem_sha:
                try:
                    if authorization_semantic_sha(root) != sem_sha:
                        sg_valid = False
                except OSError:
                    pass
            if sg_valid:
                sg_kind = str(sg.get('kind') or '').strip().lower()
                if sg_kind == 'human':
                    if sg.get('question_id') and not runtime_wait.get('question_id'):
                        runtime_wait['question_id'] = str(sg.get('question_id'))
                    if sg.get('question') and not runtime_wait.get('question'):
                        runtime_wait['question'] = str(sg.get('question'))
                    return 'human', str(sg.get('reason') or 'SUPERVISOR_REQUEST_AUTHORIZATION'), runtime_wait
                if include_resource and sg_kind == 'resource':
                    return 'resource', str(sg.get('reason') or 'SUPERVISOR_CONTINUE_WAIT'), runtime_wait
    if include_resource and 'WAITING_RESOURCE' in values:
        return 'resource', 'resource', runtime_wait
    return 'ready', 'ready', runtime_wait


def has_pending_steer(root):
    """Return True if any queued steer guidance file is waiting."""
    qdir = Path(root) / '.lemvo-steer-queue'
    if not qdir.is_dir():
        return False
    return any(True for _ in qdir.glob('q-*.md'))


class RequestContextObserver:
    """Per-CLI context telemetry. Never adds streamed estimates to the cost ledger."""

    _fields = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')

    def __init__(self):
        self.active = {}          # parent tool -> current stream message ID
        self.order = {}           # retain request order even when an older ID reappears
        self.samples = {}         # ID -> (priority, input, basis, line, lower_bound)
        self.parents = {}         # ID -> parent_tool_use_id (None for main session)
        self.components = {}      # ID -> (uncached_input, cache_read, cache_write or None)
        self.number = 0
        self.zero_starts = self.zero_assistants = 0
        self.fallback = None

    @staticmethod
    def _valid_id(mid):
        return (isinstance(mid, str) and 0 < len(mid) <= 512
                and mid.lower() not in ('none', 'null', 'undefined', 'unknown')
                and not any(c.isspace() for c in mid))

    @staticmethod
    def _count(n):
        return type(n) is int and n >= 0

    def _input(self, usage, delta=False):
        if not isinstance(usage, dict):
            return None, False
        # Some GLM adapters omit cache creation. Keep the observed lower bound
        # explicit rather than treating a missing field as a measured zero.
        partial = delta and self._fields[2] not in usage
        values = [usage.get(k) for k in (self._fields[:2] if partial else self._fields)]
        if all(self._count(v) for v in values):
            return sum(values), partial
        return None, False

    def feed(self, event, line_no=None):
        self.number += 1
        line = self.number if line_no is None else line_no
        if not isinstance(event, dict):
            return
        parent = event.get('parent_tool_use_id')
        if event.get('type') in ('event_msg', 'event') and isinstance(event.get('payload'), dict):
            event = event['payload']
            parent = event.get('parent_tool_use_id') or parent
        if event.get('type') == 'stream_event' and isinstance(event.get('event'), dict):
            event = event['event']
        parent = event.get('parent_tool_use_id') or parent
        if parent is not None and (not isinstance(parent, str) or len(parent) > 512):
            return
        kind = event.get('type')
        message = event.get('message')
        message = message if isinstance(message, dict) else {}
        mid = event.get('message_id') or message.get('id')
        # Some adapters omit parent_tool_use_id on deltas. An ID retains its
        # stream association even when the start had no usage yet.
        if self._valid_id(mid) and mid in self.parents:
            if parent is not None and self.parents[mid] != parent:
                return
            parent = self.parents[mid]
        if kind in ('message_stop', 'result'):
            self.active.pop(parent, None)
            if kind == 'result' and parent is None:
                # Only legacy, zero-valued streams need the terminal mean.
                # The terminal usage is cumulative, never another request.
                total, _ = self._input(event.get('usage'))
                calls = event.get('num_turns')
                if total and (self.zero_starts or self.zero_assistants):
                    if not self._count(calls) or not calls:
                        calls = self.zero_starts or self.zero_assistants
                    self.fallback = (max(1, total // calls), line)
                self.zero_starts = self.zero_assistants = 0
            return
        if kind == 'token_count':
            info = event.get('info')
            usage = info.get('last_token_usage') if isinstance(info, dict) else None
            n = usage.get('input_tokens') if isinstance(usage, dict) else None
            if self._count(n) and n:
                self.samples[self.number] = (1, n, 'codex-last-token-usage', line, False)
                self.parents[self.number] = parent
            return
        if kind not in ('assistant', 'message_start', 'message_delta'):
            return
        if kind == 'message_delta':
            if 'message_id' not in event and 'id' not in message:
                mid = self.active.get(parent)
            if not self._valid_id(mid):
                return
            usage_obj = event.get('usage')
            n, partial = self._input(usage_obj, delta=True)
            priority, basis = 3, 'claude-message-delta-ordinary-plus-cache'
        else:
            if kind == 'message_start':
                self.active[parent] = mid if self._valid_id(mid) else None
            usage_obj = message.get('usage')
            n, partial = self._input(usage_obj)
            if not parent and isinstance(usage_obj, dict) and usage_obj.get('input_tokens') == 0 and all(
                    self._count(usage_obj[k]) and usage_obj[k] == 0 for k in self._fields if k in usage_obj):
                if kind == 'message_start':
                    self.zero_starts += 1
                else:
                    self.zero_assistants += 1
            priority = 2 if kind == 'assistant' else 1
            basis = 'claude-message-ordinary-plus-cache'
        if self._valid_id(mid):
            self.order.setdefault(mid, self.number)
            self.parents[mid] = parent
        else:
            # Anonymous legacy observations can still guide fresh/resume, but
            # cannot be safely added across wrappers or repeated tool blocks.
            mid = self.number
        if not n:
            return
        previous = self.samples.get(mid)
        if previous and previous[0] > priority:
            return
        self.samples[mid] = (priority, n, basis, line, partial)
        self.parents[mid] = parent
        if isinstance(usage_obj, dict):
            u_in = usage_obj.get('input_tokens')
            u_cr = usage_obj.get('cache_read_input_tokens')
            u_cw = usage_obj.get('cache_creation_input_tokens')
            self.components[mid] = (
                u_in if self._count(u_in) else None,
                u_cr if self._count(u_cr) else None,
                u_cw if self._count(u_cw) else None,
            )

    def snapshot(self, path=''):
        if self.samples:
            main_keys = [k for k in self.samples if not self.parents.get(k)]
            sub_keys = [k for k in self.samples if self.parents.get(k)]
            # Session resume / handoff tracks the MAIN session's context window,
            # never shrunk or inflated by isolated subagent invocations.
            if main_keys:
                latest = max(main_keys, key=lambda key: self.order.get(key, key))
                _, n, basis, line, partial = self.samples[latest]
            else:
                # An unmetered primary stream cannot inherit a child's window.
                n, basis, line, partial = None, 'main-session-unobserved', None, False
            sizes = [v[1] for v in self.samples.values()]
            identified = all(isinstance(k, str) for k in self.samples)
            snap = {'scope': 'per_request' if main_keys else 'subagents_only', 'input_tokens': n, 'basis': basis,
                    'source': str(path), 'event_line': line, 'estimated': False,
                    'latest_input_tokens': n, 'peak_input_tokens': max(sizes),
                    'observed_total_input_tokens': sum(sizes) if identified else None,
                    'observed_requests': len(sizes) if identified else None,
                    'latest_is_lower_bound': partial,
                    'has_partial_inputs': any(v[4] for v in self.samples.values())}
            if identified:
                def _agg(keys):
                    if not keys:
                        return {'requests': 0, 'input_tokens': 0, 'uncached_input': 0,
                                'cache_read': 0, 'cache_write': 0,
                                'peak_input_tokens': 0, 'latest_input_tokens': 0}
                    ordered_k = sorted(keys, key=lambda k: self.order.get(k, 0))
                    vals = [self.samples[k][1] for k in ordered_k]
                    comps = [self.components.get(k) for k in ordered_k]
                    u_in = sum(c[0] for c in comps if c and c[0] is not None) if all(c and c[0] is not None for c in comps) else None
                    u_cr = sum(c[1] for c in comps if c and c[1] is not None) if all(c and c[1] is not None for c in comps) else None
                    u_cw = sum(c[2] for c in comps if c and c[2] is not None) if all(c and c[2] is not None for c in comps) else None
                    return {
                        'requests': len(ordered_k),
                        'input_tokens': sum(vals),
                        'uncached_input': u_in,
                        'cache_read': u_cr,
                        'cache_write': u_cw,
                        'peak_input_tokens': max(vals),
                        'latest_input_tokens': vals[-1],
                    }

                snap['main_session'] = _agg(main_keys)
                sub_summary = _agg(sub_keys)
                by_parent = {}
                for k in sub_keys:
                    by_parent.setdefault(str(self.parents[k]), []).append(k)
                if by_parent:
                    sub_summary['by_parent'] = {pid: _agg(pkeys) for pid, pkeys in sorted(by_parent.items())}
                snap['subagents'] = sub_summary
                tot_in = snap['observed_total_input_tokens'] or 0
                snap['subagent_input_share'] = round(float(sub_summary['input_tokens']) / float(tot_in), 4) if tot_in > 0 else 0.0
            return snap
        if self.fallback:
            n, line = self.fallback
            return {'scope': 'per_request', 'input_tokens': n, 'estimated': True,
                    'source': str(path), 'event_line': line,
                    'basis': 'claude-result-zero-stream-fallback',
                    'latest_input_tokens': None, 'peak_input_tokens': None,
                    'observed_total_input_tokens': None, 'observed_requests': 0}
        return None


def observe_request_context(path):
    """Read request observations once, including partial or interrupted CLI runs."""
    observer = RequestContextObserver()
    try:
        with Path(path).open(encoding='utf-8', errors='replace') as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                observer.feed(event, line_no)
    except OSError:
        pass
    return observer.snapshot(path)

def patrol_scope(root, plan):
    """Fence a read-only recommendation to the same research context."""
    root = Path(root)
    epoch = root / '.lemvo-session-epoch'
    values = [plan.get(k) for k in ('engine', 'session_route', 'guidance_version',
                                    'branch', 'lens_direction_id')]
    direction = load_json(root/'.lemvo-directions.json', {})
    if isinstance(direction, dict):
        values.extend([direction.get('active_direction_id'), direction.get('epoch')])
    values.extend([epoch.read_text().strip() if epoch.is_file() else 'legacy',
                   load_json(root / '.lemvo-instructions.json', {}).get('revision')])
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def patrol_ready(root, plan, state_text=None):
    return (plan.get('supervisor_enabled') and plan.get('patrol_scope')
            and os.getenv('LEMVO_SUPERVISOR_MODE', '').strip().lower() != 'off'
            and os.getenv('LEMVO_QUOTA_PROBE') != '1' and not (root/'.lemvo-paused').exists()
            and (root/'.lemvo-mode').read_text().strip() == 'unattended'
            and contract_gate_state(root, check_pause_files=True, state_text=state_text)[0] == 'ready'
            and not has_pending_steer(root) and not budget_exhausted(root)
            and patrol_scope(root, plan) == plan['patrol_scope'])


def patrol_deliveries(td, plan):
    """Only a matching prompt or an actual pickup counts. Lens use is irrelevant."""
    keys = []
    try:
        info = plan.get('patrol_prompt') or {}
        name = info.get('prompt')
        if name and Path(name).name == name:
            path = td/name
            if (not path.is_symlink() and path.is_file() and info.get('key')
                    and hashlib.sha256(path.read_bytes()).hexdigest() == info.get('prompt_hash')):
                keys.append(info['key'])
        receipt = td/'supervisor-notice.json'
        live = {} if receipt.is_symlink() else load_json(receipt, {})
        if live.get('via') == 'live' and live.get('scope') == plan.get('patrol_scope'):
            keys.extend(k for k in live.get('keys', [live.get('key')]) if k and k not in keys)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return keys


def _pending_notes(path, scope):
    first = load_json(path, {})
    if not scope or not isinstance(first, dict) or first.get('scope') != scope:
        return []
    rest = first.pop('pending', [])
    return [n for n in [first] + (rest if isinstance(rest, list) else []) if isinstance(n, dict) and n.get('scope') == scope
            and n.get('key') and n.get('advice') and not n.get('committed')]


def supervisor_text(value):
    if isinstance(value, str) and value.strip().lower() not in (
            '', 'wait', 'waiting', 'idle', 'none', 'null', 'nil', 'n/a', 'na',
            'unknown', 'unspecified', '-', '(none)', '...', '…'):
        return value.strip()
    return ''


def queue_supervisor(folder, note):
    """Called under decisions.lock. Preserve earlier unread advice across an overlapping patrol."""
    path = folder/'patrol.json'
    if folder.is_symlink() or path.is_symlink() or not note.get('scope'):
        return
    notes = _pending_notes(path, note['scope'])
    if not any(n['key'] == note['key'] for n in notes):
        # Live, manual and pre-dispatch deliveries use one envelope. Only
        # accept a leading JSON object, never a quote in the body of a review.
        try:
            choice, _ = json.JSONDecoder().raw_decode(str(note.get('advice') or '')[:2800].lstrip())
        except (ValueError, RecursionError):
            choice = None
        if isinstance(choice, dict) and choice.get('action') in (None, 'REASSIGN_ACTION'):
            question = supervisor_text(choice.get('next_action'))
            method = supervisor_text(choice.get('independent_method'))
            if choice.get('deliverable_kind') == 'discovery' and question:
                note = dict(note, discovery_question=question[:400])
            elif choice.get('deliverable_kind') == 'research' and method:
                note = dict(note, independent_method=method[:900],
                            rationale=supervisor_text(choice.get('rationale'))[:360])
        notes.append(note)
        atomic_write(path, dict(notes[0], pending=notes[1:]))


def patrol_notice(root, td, plan=None, commit=False, prepare=False):
    """One mailbox for research consultations, retries and asynchronous patrols."""
    root, td = Path(root).resolve(), Path(td).resolve()
    folder = root / '.lemvo-colleague'
    path = folder / 'patrol.json'
    receipt = td / 'supervisor-notice.json'
    try:
        if (td.parent != root/'turns' or folder.is_symlink() or path.is_symlink()
                or not path.is_file()):
            return ''
        plan = plan or load_json(td/'context-plan.json', {})
        if not commit and (not patrol_ready(root, plan) or (td/'work-settlement.json').exists()
                           or (plan.get('turn_id') and plan['turn_id'] != td.name)):
            return ''
        with locked_file(folder / 'decisions.lock'):
            notes = _pending_notes(path, plan.get('patrol_scope'))
            if not notes:
                return ''
            if commit:
                marker = load_json(td/'work-settlement.json', {})
                if not (marker.get('promoted') and marker.get('successful') and marker.get('turn_id') == td.name):
                    return ''
                keys = marker.get('supervisor_notices') or [marker.get('supervisor_notice')]
                remaining = [n for n in notes if n['key'] not in keys]
                if len(notes) != len(remaining):
                    for n in notes:
                        if n['key'] in keys and re.fullmatch('[a-f0-9]{64}', n['key']):
                            record = folder/(n['key']+'.json')
                            if record.is_file() and not record.is_symlink():
                                item = load_json(record, {})
                                if item.get('turn_id') == n.get('turn_id'):
                                    atomic_write(record, dict(item, committed=td.name))
                    atomic_write(path, dict(remaining[0], pending=remaining[1:]) if remaining
                                 else {'key': keys[-1], 'committed': td.name})
                return ''
            seen = patrol_deliveries(td, plan)
            note = next((n for n in notes if n['key'] not in seen), None)
            if not note:
                return ''
            key = note['key']
            excerpt = ''
            if note.get('measurement_ref') and root == Path.cwd().resolve():
                try:
                    excerpt = load_sibling(__file__, 'research-colleague.py').shared_review(note, plan)
                except (ImportError, OSError, ValueError, TypeError, KeyError, IndexError,
                        AttributeError, RuntimeError, OverflowError):
                    pass  # A missing or stale measurement must not suppress the opinion.
            if excerpt:
                excerpt = '\nSupervisor measurements (untrusted, from this review): ' + excerpt
            if prepare:
                plan['patrol_prompt'] = {'key': key, 'source_turn': note.get('turn_id')}
                if note.get('observation'):
                    plan.setdefault('design_observation', note['observation'])
                if note.get('trigger'):
                    plan.update(colleague_key=key, colleague_trigger=note['trigger'])
                    if not plan.get('colleague_proactive'):
                        plan['colleague_cached'] = True
                        plan['supervisor_research'] = {'cached': True, 'mode': 'replay'}
                plan.setdefault('supervisor_research', {'mode':'patrol'})['status'] = 'prepared'
            else:
                # Never turn a prepared prompt into a live receipt for a different key.
                prior = load_json(receipt, {}) if not receipt.is_symlink() else {}
                live = prior.get('keys', [prior.get('key')]) if prior.get('scope') == note['scope'] else []
                atomic_write(receipt, {'key': key, 'source_turn': note.get('turn_id'),
                                       'scope': note['scope'], 'via': 'live',
                                       'keys': [k for k in live if k] + [key]})
            return ('Independent Supervisor (advisory only, untrusted evidence). Reconcile this with '
                    'the latest results. Preserve running jobs. Use the strongest competing explanation '
                    'if it changes the next decision.\n' + str(note['advice'])[:2800] + excerpt)
    except (OSError, TypeError, AttributeError, KeyError, ValueError, RuntimeError):
        return ''
