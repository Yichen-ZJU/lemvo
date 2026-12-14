#!/usr/bin/env python3
"""Project-local job facts and idempotent receipts. No model or process control.

A finished branch can wake the researcher while other producers remain alive.
Receipts represent execution observations, never a scientific verdict.
Python 3.6+ stdlib only.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import sys
import tempfile
import time

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_ev = _lc.load_sibling(__file__, 'research-evidence.py')


SENTINEL_KEYS = ('done_file', 'done_path', 'terminal_receipt', 'wait_file')
RESULT_KEYS = ('result_path', 'result_file')
FAILED_KEYS = ('failed_file', 'failed_path')
PROGRESS_KEYS = ('progress_file', 'progress_path')
MILESTONE_KEYS = ('milestone_file', 'milestones_file')
_MOD_CACHE = {}
TERMINAL_REGISTRY_STATUSES = (
    'succeeded', 'success', 'ok', 'complete', 'completed',
    'failed', 'error', 'oom', 'crashed', 'timed_out', 'ended', 'stale',
)
_NON_TERMINAL_JSON_STATUSES = _lc.NON_TERMINAL_MARKER_STATES
_GENERIC_DIR_NAMES = frozenset((
    'tmp', 'temp', 'work', 'workspace', 'sub', 'logs', 'log', 'outputs', 'output',
    'data', 'home', 'root', 'runs', 'run', 'test', 'tests', 'agents',
))
_SENTINEL_META_KEYS = frozenset((
    'run_id', 'job_id', 'status', 'state', 'exit_code', 'pid', 'pid_start', 'attempt_id',
    'resume_pid', 'resume_pid_start', 'resume_attempt_id',
    'settings', 'split', 'comparison', 'evidence_scope', 'seed', 'eval_contract',
))
_MILESTONE_META_KEYS = _SENTINEL_META_KEYS | frozenset((
    'milestone_id', 'arm_id', 'exp_id', 'id', 'name', 'attempt',
    'retracted', 'invalidated', 'result_path', 'result_file',
    'done_file', 'done_path', 'failed_file', 'failed_path',
    'progress_file', 'progress_path', 'milestone_file', 'milestones_file', 'log_file',
    'unstarted_remaining', 'evaluation_pending', 'ts', 'timestamp', 'recorded_utc',
    'notes', 'description', 'summary', 'metadata', 'config', 'params',
    'examples', 'predictions', 'items', 'rows', 'samples',
))


load = _lc.load_json
locked = _lc.locked_file
_proc_start_epoch = _lc.proc_start_epoch


def atomic(path, value):
    _lc.atomic_write(path, value, indent=1, fsync=True)


def identity(pid):
    item = _lc.proc_identity(pid)
    if not item:
        return None
    return {'pid': item['pid'], 'start': item['start'], 'state': item['state'], 'uid': item['uid']}


def _alive_identity(pid, expected_start=None):
    return bool(pid) and _lc.pid_alive(pid, expected_start if expected_start else None)


def alive(job):
    expected = job.get('pid_start') or job.get('start')
    return _alive_identity(job.get('pid'), expected)


def _to_float_opt(val):
    if isinstance(val, bool) or val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _corroborated_unbound_resume(pid, job):
    """Verify an unbound resume_pid (lacking resume_pid_start) against /proc cmdline tokens."""
    item = identity(pid)
    if not item or item['state'] in ('Z', 'X'):
        return None
    if hasattr(os, 'getuid') and item.get('uid') != os.getuid():
        return None
    ref_epoch = _to_float_opt(job.get('resume_started_epoch'))
    if ref_epoch is None:
        ref_epoch = _to_float_opt(job.get('started_epoch'))
    proc_epoch = _proc_start_epoch(item['start'])
    if ref_epoch is not None and proc_epoch is not None and proc_epoch < ref_epoch - 60.0:
        return None
    try:
        cmd_raw = (Path('/proc') / str(item['pid']) / 'cmdline').read_bytes()
    except OSError:
        return None
    cmd_args = [a.decode('utf-8', 'replace') for a in cmd_raw.split(b'\0') if a]
    cmd_text = ' '.join(cmd_args)
    if not cmd_text.strip():
        return None

    rcmd = job.get('resume_cmdline')
    if isinstance(rcmd, str) and rcmd.strip():
        rcmd_s = rcmd.strip()
        tail = os.path.basename(rcmd_s.split()[-1])
        if rcmd_s in cmd_text or (len(tail) >= 4 and tail in cmd_text):
            return item
        return None

    tokens = []
    for k in ('run_id', 'job_id'):
        v = job.get(k)
        if isinstance(v, str) and len(v.strip()) >= 4:
            tokens.append(v.strip())
    for k in ('recovery', 'producer_cmdline'):
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            for scr in re.findall(r'[A-Za-z0-9_.-]+\.(?:sh|py)\b', v):
                if scr.lower() not in ('python.py', 'python3.py'):
                    tokens.append(scr)
    for k in SENTINEL_KEYS + RESULT_KEYS + FAILED_KEYS + ('progress_path', 'progress_file'):
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            pname = Path(v.strip()).parent.name
            if len(pname) >= 4 and pname.lower() not in _GENERIC_DIR_NAMES:
                tokens.append(pname)
    for k in ('done_files', 'failed_files'):
        vals = job.get(k)
        if isinstance(vals, (list, tuple)):
            for v in vals:
                if isinstance(v, str) and v.strip():
                    pname = Path(v.strip()).parent.name
                    if len(pname) >= 4 and pname.lower() not in _GENERIC_DIR_NAMES:
                        tokens.append(pname)

    if not tokens:
        return None
    for tok in tokens:
        if tok in cmd_text:
            return item
    return None


def active_attempt(job):
    """Return canonical active producer attempt identity (preferring verified resumed attempt)."""
    orig_pid = job.get('pid')
    orig_start = job.get('pid_start') or job.get('start')
    orig_aid = job.get('attempt_id')
    if job.get('resume_pid'):
        rpid = job.get('resume_pid')
        rstart = job.get('resume_pid_start') or job.get('resume_start')
        raid = job.get('resume_attempt_id') or orig_aid
        r_epoch = job.get('resume_started_epoch')
        if rstart:
            return {
                'pid': rpid,
                'pid_start': str(rstart),
                'attempt_id': raid,
                'resumed': True,
                'bound': True,
                'alive': _alive_identity(rpid, rstart),
                'started_epoch': r_epoch,
                'unbound_resume_pid': False,
            }
        corrob = _corroborated_unbound_resume(rpid, job)
        if corrob:
            return {
                'pid': rpid,
                'pid_start': corrob['start'],
                'attempt_id': raid,
                'resumed': True,
                'bound': True,
                'corroborated': True,
                'alive': True,
                'started_epoch': r_epoch,
                'unbound_resume_pid': False,
            }
        return {
            'pid': orig_pid,
            'pid_start': orig_start,
            'attempt_id': orig_aid,
            'resumed': False,
            'bound': bool(orig_start),
            'alive': _alive_identity(orig_pid, orig_start),
            'started_epoch': job.get('started_epoch'),
            'unbound_resume_pid': True,
        }
    return {
        'pid': orig_pid,
        'pid_start': orig_start,
        'attempt_id': orig_aid,
        'resumed': False,
        'bound': bool(orig_start),
        'alive': _alive_identity(orig_pid, orig_start),
        'started_epoch': job.get('started_epoch'),
        'unbound_resume_pid': False,
    }


def producer_started(job, attempt=None):
    if attempt is None:
        attempt = active_attempt(job)
    expected = attempt.get('pid_start')
    epoch = _proc_start_epoch(expected)
    if epoch is not None:
        return epoch
    if attempt.get('resumed'):
        return _to_float_opt(attempt.get('started_epoch'))
    return None


def _matches_resumed_attempt(obj, attempt):
    obj_pid = obj.get('pid') if obj.get('pid') is not None else obj.get('resume_pid')
    obj_pstart = obj.get('pid_start') if obj.get('pid_start') is not None else obj.get('resume_pid_start')
    obj_aid = obj.get('attempt_id') if obj.get('attempt_id') is not None else obj.get('resume_attempt_id')
    if attempt.get('attempt_id') is not None and obj_aid is not None:
        return str(obj_aid) == str(attempt['attempt_id'])
    if attempt.get('pid_start') is not None and obj_pstart is not None:
        return str(obj_pstart) == str(attempt['pid_start']) and (
            obj_pid is None or str(obj_pid) == str(attempt.get('pid'))
        )
    if attempt.get('pid') is not None and obj_pid is not None and obj_pstart is None and obj_aid is None:
        return str(obj_pid) == str(attempt['pid'])
    return False


def _explicit_attempt_match(obj, attempt):
    """True when marker JSON explicitly names a matching attempt_id / pid_start / pid."""
    if not isinstance(obj, dict):
        return False
    obj_aid = obj.get('attempt_id') if obj.get('attempt_id') is not None else obj.get('resume_attempt_id')
    obj_pstart = obj.get('pid_start') if obj.get('pid_start') is not None else obj.get('resume_pid_start')
    obj_pid = obj.get('pid') if obj.get('pid') is not None else obj.get('resume_pid')
    att_aid = attempt.get('attempt_id')
    att_pstart = attempt.get('pid_start')
    att_pid = attempt.get('pid')
    if att_aid is not None and obj_aid is not None:
        if str(obj_aid) != str(att_aid):
            return False
        if att_pstart is not None and obj_pstart is not None and str(obj_pstart) != str(att_pstart):
            return False
        if att_pid is not None and obj_pid is not None and str(obj_pid) != str(att_pid):
            return False
        return True
    if att_pstart is not None and obj_pstart is not None:
        return str(obj_pstart) == str(attempt['pid_start']) and (
            obj_pid is None or str(obj_pid) == str(att_pid)
        )
    if att_pid is not None and obj_pid is not None:
        return str(obj_pid) == str(att_pid)
    return False


def _extract_metrics_payload(obj):
    if not isinstance(obj, dict):
        return None
    m = obj.get('metrics')
    if isinstance(m, (dict, list)) and m:
        return m
    r = obj.get('result')
    if isinstance(r, dict) and r:
        return r
    extra = {k: v for k, v in obj.items() if k not in _SENTINEL_META_KEYS}
    return extra if extra else None


def _collect_paths(job, list_key, scalar_keys):
    out = []
    raw_list = job.get(list_key)
    if isinstance(raw_list, (list, tuple)):
        for item in raw_list:
            if isinstance(item, str) and item.strip():
                s = item.strip()
                if s not in out:
                    out.append(s)
    for k in scalar_keys:
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip()
            if s not in out:
                out.append(s)
    return out


def marker(path, job, running, allow_plain_text_sentinel=True, is_failed_marker=False,
           attempt=None, default_succeeded_without_status=False):
    """Return an owned, complete producer result or an explicit observation."""
    if not path:
        return None
    if attempt is None:
        attempt = active_attempt(job)
    p = Path(path)
    done_fmt = str(job.get('done_format') or 'auto').lower() if (allow_plain_text_sentinel or is_failed_marker) else 'auto'
    expect_json = (not allow_plain_text_sentinel) or done_fmt == 'json' or (done_fmt != 'file' and p.suffix.lower() == '.json')
    try:
        stat = p.stat()
        if not p.is_file():
            return None
        started = producer_started(job, attempt)
        if started is not None and not job.get('accept_cached_markers'):
            tol = 0.0 if attempt.get('resumed') else 1.0
            if stat.st_mtime < started - tol:
                return {'state': 'old-marker'}
        if stat.st_size > 0:
            with p.open(encoding='utf-8', errors='replace') as stream:
                raw = stream.read(262145)
        else:
            raw = ''
    except OSError:
        return None
    if stat.st_size == 0 or not raw.strip():
        if expect_json:
            return None
        if is_failed_marker and attempt.get('resumed') and running:
            return {'state': 'old-marker'}
        return {
            'state': 'failed' if is_failed_marker else 'succeeded',
            'result': {'sentinel': 'non-json'},
            'attributed': False,
            'fingerprint': hashlib.sha256(('empty:' + str(stat.st_size)).encode()).hexdigest(),
        }
    if len(raw) > 262144:
        return {'state': 'incomplete', 'result': {'unparsed_result': str(p),
                                                 'reason': 'result-size-bound'}}
    try:
        obj = json.loads(raw)
    except ValueError:
        if done_fmt != 'file' and raw.lstrip()[:1] in ('{', '['):
            return {'state': 'incomplete', 'result': {'corrupt_result': str(p)}}
        if done_fmt == 'json':
            return {'state': 'incomplete', 'result': {'corrupt_result': str(p)}}
        if is_failed_marker and attempt.get('resumed') and running:
            pid_s = str(attempt.get('pid') or '')
            aid_s = str(attempt.get('attempt_id') or '')
            if (not pid_s or pid_s not in raw) and (not aid_s or aid_s not in raw):
                return {'state': 'old-marker'}
        if not allow_plain_text_sentinel:
            return {'state': 'non-terminal',
                    'result': {'non_terminal_result': str(p), 'reason': 'non_json_result_path'}}
        return {'state': 'failed' if is_failed_marker else 'succeeded',
                'result': {'sentinel': 'non-json'}, 'attributed': False,
                'fingerprint': hashlib.sha256(raw.encode()).hexdigest()}
    if not isinstance(obj, dict):
        if done_fmt == 'file' and allow_plain_text_sentinel:
            return {'state': 'failed' if is_failed_marker else 'succeeded',
                    'result': {'sentinel': 'non-json'}, 'attributed': False,
                    'fingerprint': hashlib.sha256(raw.encode()).hexdigest()}
        return {'state': 'incomplete', 'result': {'unparsed_result': str(p)}}

    rid = job.get('run_id')
    if rid and obj.get('run_id') and str(rid) != str(obj['run_id']):
        return {'state': 'stale', 'result': {'run_id': obj.get('run_id'),
                                            'status': obj.get('status')}}

    obj_pid = obj.get('pid') if obj.get('pid') is not None else obj.get('resume_pid')
    obj_pstart = obj.get('pid_start') if obj.get('pid_start') is not None else obj.get('resume_pid_start')
    obj_aid = obj.get('attempt_id') if obj.get('attempt_id') is not None else obj.get('resume_attempt_id')
    if obj_aid is not None and attempt.get('attempt_id') is not None and str(obj_aid) != str(attempt['attempt_id']):
        return {'state': 'stale', 'result': {'attempt_id': obj_aid, 'status': obj.get('status')}}
    if obj_pstart is not None and attempt.get('pid_start') is not None and str(obj_pstart) != str(attempt['pid_start']):
        return {'state': 'stale', 'result': {'pid_start': obj_pstart, 'status': obj.get('status')}}
    if obj_pid is not None and attempt.get('pid') is not None and str(obj_pid) != str(attempt['pid']):
        return {'state': 'stale', 'result': {'pid': obj_pid, 'status': obj.get('status')}}

    if is_failed_marker and attempt.get('resumed') and running and not _matches_resumed_attempt(obj, attempt):
        return {'state': 'old-marker'}

    code = obj.get('exit_code')
    is_int_code = isinstance(code, int) and not isinstance(code, bool)
    metrics_payload = _extract_metrics_payload(obj)
    state = _lc.classify_marker_json(
        obj,
        expected_run_id=None,
        expected_pid=None,
        expected_start=None,
        expected_attempt_id=None,
        is_failed_marker=is_failed_marker,
        default_succeeded_without_status=default_succeeded_without_status,
        has_metrics_payload=bool(metrics_payload),
    )

    result = {k: obj[k] for k in ('run_id', 'job_id', 'status', 'state', 'exit_code', 'settings',
                                  'exp_id', 'direction_id', 'dataset', 'metric_name', 'direction', 'baseline_metric',
                                  'split', 'comparison', 'evidence_scope', 'seed', 'eval_contract') if k in obj}
    effective = _ev.field(obj, 'effective_config', 'resolved_config', 'observed_config')
    if isinstance(effective, dict):
        result['config_sha256'] = _ev.digest(effective)
    requested = _ev.field(job, 'requested_config', 'planned_config')
    observed_config = dict(obj, requested_config=requested) if isinstance(requested, dict) else obj
    check = _ev.config_check(observed_config)
    if check['status'] != 'unknown':
        result['config_check'] = check
    if _ev.disputed(observed_config) or _ev.disputed(obj) or str(obj.get('status') or '').lower() == 'implementation_invalid':
        result['config_check'] = dict(check, status='mismatch')
        result['reason'] = 'effective_config_mismatch'
        result['implementation_invalid'] = True
        if state not in ('running', 'non-terminal'):
            state = 'failed'
        metrics_payload = {}
    return {
        'state': state,
        'exit_code': code if is_int_code else None,
        'result': result,
        'metrics': metrics_payload,
        'attributed': _explicit_attempt_match(obj, attempt),
        'fingerprint': hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
    }


def _select_path(job, keys):
    fallback = None
    for k in keys:
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip()
            if fallback is None:
                fallback = s
            if Path(s).is_file():
                return s
    return fallback


def _nonempty_harvest_val(val):
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, str):
        return bool(val.strip())
    return True


def _load_bounded_json(path, max_bytes=524288):
    """Read bounded JSON object from disk; return (parsed_or_None, corrupt_or_partial_bool)."""
    p = Path(path)
    try:
        st = p.stat()
        if not p.is_file() or st.st_size == 0 or st.st_size > max_bytes:
            return None, False
        raw = p.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None, False
    if not raw.strip():
        return None, False
    try:
        return json.loads(raw), False
    except ValueError:
        is_partial = raw.lstrip()[:1] in ('{', '[')
        return None, is_partial


def _resolve_job_path(raw_path, root):
    p = Path(str(raw_path))
    return p if p.is_absolute() else (Path(root) / p)


def _resolve_ref_path(ref_str, src_dir, root):
    p = Path(str(ref_str))
    if p.is_absolute():
        return p
    cand_root = Path(root) / p
    if cand_root.exists():
        return cand_root
    cand_src = Path(src_dir) / p
    if cand_src.exists():
        return cand_src
    return cand_root


def _nonzero_exit_code(obj):
    if not isinstance(obj, dict):
        return None
    ec = obj.get('exit_code')
    if isinstance(ec, bool) or ec is None:
        return None
    try:
        eci = int(ec)
    except (ValueError, TypeError):
        return None
    return eci if eci != 0 else None


def _resolve_milestone_sources(job, root, all_jobs=None):
    """Find declared progress/milestone files, or conservatively match a *-progress.json sibling."""
    root = Path(root)
    prog_paths = []
    ms_paths = []
    for k in PROGRESS_KEYS:
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            rp = _resolve_job_path(v.strip(), root)
            if rp not in prog_paths:
                prog_paths.append(rp)
    if isinstance(job.get('progress_files'), (list, tuple)):
        for v in job['progress_files']:
            if isinstance(v, str) and v.strip():
                rp = _resolve_job_path(v.strip(), root)
                if rp not in prog_paths:
                    prog_paths.append(rp)
    stages = job.get('stage_done_files')
    if isinstance(stages, dict):
        for v in stages.values():
            if isinstance(v, str) and v.strip():
                rp = _resolve_job_path(v.strip(), root)
                if rp not in ms_paths:
                    ms_paths.append(rp)
    for k in MILESTONE_KEYS:
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            rp = _resolve_job_path(v.strip(), root)
            if rp not in ms_paths:
                ms_paths.append(rp)
    if isinstance(job.get('milestone_files'), (list, tuple)):
        for v in job['milestone_files']:
            if isinstance(v, str) and v.strip():
                rp = _resolve_job_path(v.strip(), root)
                if rp not in ms_paths:
                    ms_paths.append(rp)
    if prog_paths or ms_paths:
        return prog_paths, ms_paths

    # Conservative auto-discovery for legacy wrapper scripts writing `<prefix>-progress.json`.
    search_dirs = []
    id_stems = []
    rid = str(job.get('run_id') or job.get('job_id') or '').strip().lower()
    if rid:
        id_stems.append(rid)
    for key in SENTINEL_KEYS + RESULT_KEYS:
        val = job.get(key)
        if isinstance(val, str) and val.strip():
            jp = _resolve_job_path(val.strip(), root)
            if jp.parent not in search_dirs and jp.parent.is_dir():
                search_dirs.append(jp.parent)
            if jp.stem:
                id_stems.append(jp.stem.lower())
    sibling_stems = []
    if isinstance(all_jobs, (list, tuple)):
        for sj in all_jobs:
            if not isinstance(sj, dict) or sj is job:
                continue
            s_same = (
                str(sj.get('run_id') or '').strip() == str(job.get('run_id') or '').strip()
                and str(sj.get('job_id') or '').strip() == str(job.get('job_id') or '').strip()
                and str(sj.get('name') or '').strip() == str(job.get('name') or '').strip()
            )
            if s_same:
                continue
            s_rid = str(sj.get('run_id') or sj.get('job_id') or '').strip().lower()
            if len(s_rid) >= 5 and s_rid not in sibling_stems:
                sibling_stems.append(s_rid)
            for key in SENTINEL_KEYS + RESULT_KEYS:
                sval = sj.get(key)
                if isinstance(sval, str) and sval.strip():
                    s_stem = Path(sval.strip()).stem.lower()
                    if len(s_stem) >= 5 and s_stem not in sibling_stems:
                        sibling_stems.append(s_stem)

    def _stem_match_rank(st_val, pref):
        if st_val == pref:
            return (2, len(st_val))
        if (st_val.startswith(pref + '-') or st_val.startswith(pref + '_')
                or pref.startswith(st_val + '-') or pref.startswith(st_val + '_')):
            return (1, len(st_val))
        return (0, 0)

    for d in search_dirs:
        try:
            cands = sorted(d.glob('*-progress.json'))
        except OSError:
            continue
        for cand in cands:
            fname = cand.name.lower()
            pref = fname[:-len('-progress.json')]
            if len(pref) < 5:
                continue
            self_ranks = [_stem_match_rank(st, pref) for st in id_stems if len(st) >= 5]
            best_self = max(self_ranks) if self_ranks else (0, 0)
            if best_self[0] == 0:
                continue
            if sibling_stems:
                sib_ranks = [_stem_match_rank(ost, pref) for ost in sibling_stems if ost not in id_stems]
                best_sib = max(sib_ranks) if sib_ranks else (0, 0)
                if best_sib > best_self:
                    continue
            doc, _ = _load_bounded_json(cand)
            if isinstance(doc, dict) and ('completed_results' in doc or 'milestones' in doc):
                if cand not in prog_paths:
                    prog_paths.append(cand)
    return prog_paths, ms_paths


def _is_truthy_flag(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ('1', 'true', 'yes', 'y', 'on')
    return False


def _extract_milestone_metrics(obj):
    if not isinstance(obj, dict):
        return None
    m = obj.get('metrics')
    if isinstance(m, (dict, list)) and m:
        return m
    r = obj.get('result')
    if isinstance(r, dict):
        cleaned = {k: v for k, v in r.items() if k not in _MILESTONE_META_KEYS}
        if cleaned:
            return cleaned
    for sk in ('scores', 'summary'):
        sv = obj.get(sk)
        if isinstance(sv, dict):
            num_sv = {k: v for k, v in sv.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
            if num_sv:
                return num_sv
    extra = {
        k: v for k, v in obj.items()
        if k not in _MILESTONE_META_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool)
    }
    return extra if extra else None


def _item_matches_job(src_dict, res_obj, job, attempt):
    rid = str(job.get('run_id') or job.get('job_id') or '').strip()
    if rid and not rid.startswith(_lc.AUTO_JOB_ID_PREFIXES):
        for obj in (src_dict, res_obj):
            if not isinstance(obj, dict):
                continue
            parent_rid = str(obj.get('parent_run_id') or obj.get('parent_job_id') or '').strip()
            if parent_rid:
                if parent_rid != rid:
                    return False
                continue
            item_rid = str(obj.get('run_id') or obj.get('job_id') or '').strip()
            if item_rid and item_rid != rid:
                return False
    att_id = attempt.get('attempt_id') if isinstance(attempt, dict) else None
    if att_id is not None and str(att_id).strip() != '':
        for obj in (src_dict, res_obj):
            if isinstance(obj, dict):
                item_att = None
                for ak in ('attempt_id', 'resume_attempt_id', 'attempt'):
                    av = obj.get(ak)
                    if av is not None and str(av).strip() != '':
                        item_att = av
                        break
                if item_att is not None and str(item_att).strip() != str(att_id).strip():
                    return False
    att_pstart = attempt.get('pid_start') if isinstance(attempt, dict) else None
    if att_pstart is not None and str(att_pstart).strip() != '':
        for obj in (src_dict, res_obj):
            if isinstance(obj, dict):
                item_ps = obj.get('pid_start') if obj.get('pid_start') is not None else obj.get('resume_pid_start')
                if item_ps is not None and str(item_ps).strip() != '' and str(item_ps).strip() != str(att_pstart).strip():
                    return False
    return True


def _container_matches_job(doc, job, attempt):
    if not isinstance(doc, dict):
        return False
    rid = job.get('run_id') or job.get('job_id')
    if rid and not str(rid).startswith(_lc.AUTO_JOB_ID_PREFIXES):
        parent_rid = doc.get('parent_run_id') or doc.get('parent_job_id')
        if parent_rid:
            if str(parent_rid).strip() != str(rid).strip():
                return False
        elif doc.get('run_id') and str(doc['run_id']).strip() != str(rid).strip():
            return False
    doc_aid = None
    for ak in ('attempt_id', 'resume_attempt_id', 'attempt'):
        av = doc.get(ak)
        if av is not None and str(av).strip() != '':
            doc_aid = av
            break
    if doc_aid is not None and attempt.get('attempt_id') is not None and str(doc_aid).strip() != str(attempt['attempt_id']).strip():
        return False
    doc_pstart = doc.get('pid_start') if doc.get('pid_start') is not None else doc.get('resume_pid_start')
    if doc_pstart is not None and attempt.get('pid_start') is not None and str(doc_pstart) != str(attempt['pid_start']):
        return False
    return True


def _normalize_milestone_item(raw_item, default_id, src_dir, root, default_attempt=None, job=None, attempt=None):
    """Normalize a milestone string path or dict entry; return None if incomplete/non-terminal."""
    res_obj = None
    ref_str = None
    src_dict = None
    if isinstance(raw_item, str):
        ref_str = raw_item.strip()
        if not ref_str:
            return None
        res_p = _resolve_ref_path(ref_str, src_dir, root)
        res_obj, corrupt = _load_bounded_json(res_p, max_bytes=16777216)
        if corrupt or not isinstance(res_obj, dict):
            return None
        src_dict = res_obj
    elif isinstance(raw_item, dict):
        src_dict = raw_item
        ref_raw = raw_item.get('result_path') or raw_item.get('result_file')
        if isinstance(ref_raw, str) and ref_raw.strip():
            ref_str = ref_raw.strip()
            res_p = _resolve_ref_path(ref_str, src_dir, root)
            res_obj, corrupt = _load_bounded_json(res_p, max_bytes=16777216)
            if corrupt and not isinstance(raw_item.get('metrics'), (dict, list)):
                return None
    else:
        return None

    if isinstance(job, dict) and not _item_matches_job(src_dict, res_obj, job, attempt or {}):
        return None

    retracted = bool(
        _is_truthy_flag(src_dict.get('retracted'))
        or _is_truthy_flag(src_dict.get('invalidated'))
        or (isinstance(res_obj, dict) and (_is_truthy_flag(res_obj.get('retracted')) or _is_truthy_flag(res_obj.get('invalidated'))))
    )
    raw_st_src = str(src_dict.get('status') or src_dict.get('state') or '').strip().lower().replace('-', '_')
    raw_st_res = str(res_obj.get('status') or res_obj.get('state') or '').strip().lower().replace('-', '_') if isinstance(res_obj, dict) else ''
    raw_st = raw_st_res or raw_st_src
    if raw_st_src in ('retracted', 'invalidated') or raw_st_res in ('retracted', 'invalidated'):
        retracted = True
    if not retracted:
        if raw_st_src in _NON_TERMINAL_JSON_STATUSES or raw_st_res in _NON_TERMINAL_JSON_STATUSES:
            return None
        pending_flag = _is_truthy_flag(src_dict.get('evaluation_pending')) or (
            isinstance(res_obj, dict) and _is_truthy_flag(res_obj.get('evaluation_pending'))
        )
        if pending_flag and raw_st not in _lc.SUCCEEDED_MARKER_STATES and raw_st not in _lc.FAILED_MARKER_STATES:
            return None

    res_nz_ec = _nonzero_exit_code(res_obj)
    src_nz_ec = _nonzero_exit_code(src_dict)
    explicit_fail = (
        raw_st_res in _lc.FAILED_MARKER_STATES
        or raw_st_src in _lc.FAILED_MARKER_STATES
        or (isinstance(res_obj, dict) and res_obj.get('is_error') is True)
        or src_dict.get('is_error') is True
        or res_nz_ec is not None
        or src_nz_ec is not None
    )
    if retracted:
        status = 'retracted'
    elif explicit_fail:
        status = 'failed'
    else:
        status = 'completed'

    mid = None
    for src in (src_dict, res_obj if isinstance(res_obj, dict) else {}):
        for k in ('milestone_id', 'arm_id', 'exp_id', 'id', 'name'):
            v = src.get(k)
            if isinstance(v, str) and v.strip():
                mid = v.strip()
                break
        if mid:
            break
    if not mid:
        if default_id:
            mid = str(default_id)
        elif ref_str:
            ref_stem = Path(ref_str).stem
            if ref_stem and ref_stem.lower() not in ('summary', 'result', 'metrics', 'done', 'output'):
                mid = ref_stem
        if not mid:
            for src in (src_dict, res_obj if isinstance(res_obj, dict) else {}):
                v = src.get('run_id')
                if isinstance(v, str) and v.strip():
                    mid = v.strip()
                    break
        if not mid and ref_str:
            mid = Path(ref_str).stem
        if not mid:
            return None

    attempt_val = None
    for src in (src_dict, res_obj if isinstance(res_obj, dict) else {}):
        for k in ('attempt', 'attempt_id'):
            if src.get(k) is not None and str(src.get(k)).strip() != '':
                attempt_val = src.get(k)
                break
        if attempt_val is not None:
            break
    if attempt_val is None and default_attempt is not None:
        attempt_val = default_attempt

    file_metrics = _extract_milestone_metrics(res_obj) if isinstance(res_obj, dict) else None
    inline_metrics = _extract_milestone_metrics(src_dict) if isinstance(raw_item, dict) else None
    if file_metrics is not None and inline_metrics is not None:
        if isinstance(file_metrics, dict) and isinstance(inline_metrics, dict):
            merged_m = dict(inline_metrics)
            merged_m.update(file_metrics)
            metrics = merged_m
        else:
            metrics = file_metrics
    else:
        metrics = file_metrics if file_metrics is not None else inline_metrics

    has_exit_code = (src_dict.get('exit_code') is not None) or (isinstance(res_obj, dict) and res_obj.get('exit_code') is not None)
    if not retracted and not raw_st and metrics is None and not has_exit_code:
        return None

    condition = None
    for src in (src_dict, res_obj if isinstance(res_obj, dict) else {}):
        for k in ('comparison', 'condition', 'evidence_scope', 'settings'):
            if src.get(k) is not None:
                condition = src.get(k)
                break
        if condition is not None:
            break
    split = src_dict.get('split')
    if split is None and isinstance(res_obj, dict):
        split = res_obj.get('split')

    fp_payload = {
        'milestone_id': mid,
        'attempt': attempt_val,
        'status': status,
        'retracted': retracted,
        'result_path': ref_str,
        'condition': condition,
        'split': split,
        'metrics': metrics,
    }
    facts = {}
    for source in (src_dict, res_obj or {}):
        for key in ('effective_config', 'arm_id', 'regime', 'protocol_id', 'role',
                    'n_examples', 'dataset', 'checkpoint', 'sample_fingerprint'):
            if key in source:
                facts[key] = source[key]
    if facts:
        fp_payload.update(facts)
    fp = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ).hexdigest()
    out = {'milestone_id': mid, 'status': status, 'retracted': retracted, 'fingerprint': fp}
    out.update(facts)
    if attempt_val is not None:
        out['attempt'] = attempt_val
    if ref_str:
        out['result_path'] = ref_str
    if split is not None:
        out['split'] = split
    if condition is not None:
        out['condition'] = condition
    if metrics is not None:
        out['metrics'] = metrics
    return out


def extract_milestones(job, attempt, root, all_jobs=None):
    """Extract logical milestone observations and progress metadata for one job."""
    root = Path(root)
    prog_paths, ms_paths = _resolve_milestone_sources(job, root, all_jobs=all_jobs)
    by_id = {}
    ordered_ids = []
    unstarted = []
    prog_meta = {}
    default_att = attempt.get('attempt_id')

    def _add_ms(item):
        if not item:
            return
        mid = item['milestone_id']
        if mid not in by_id:
            ordered_ids.append(mid)
        by_id[mid] = item

    def _parse_doc(doc, src_dir, src_mtime=None):
        if isinstance(doc, dict):
            if not _container_matches_job(doc, job, attempt):
                return
            doc_aid = None
            for ak_i in ('attempt_id', 'resume_attempt_id', 'attempt'):
                av_i = doc.get(ak_i)
                if av_i is not None and str(av_i).strip() != '':
                    doc_aid = str(av_i).strip()
                    break
            doc_pstart = doc.get('pid_start') if doc.get('pid_start') is not None else doc.get('resume_pid_start')
            if attempt.get('resumed') and doc_aid is None and doc_pstart is None:
                att_started = _to_float_opt(attempt.get('started_epoch'))
                if att_started is not None and src_mtime is not None and src_mtime < att_started - 1.0:
                    return
                prog_meta['unattributed_resumed_progress'] = True
            elif doc_aid is not None:
                prog_meta['attempt_id'] = doc_aid
            comp = doc.get('completed_results')
            valid_comp_count = 0
            if isinstance(comp, list):
                for elem in comp:
                    norm_e = _normalize_milestone_item(elem, None, src_dir, root, default_att, job=job, attempt=attempt)
                    if norm_e:
                        _add_ms(norm_e)
                        valid_comp_count += 1
            elif isinstance(comp, dict):
                for k, v in sorted(comp.items()):
                    norm_e = _normalize_milestone_item(v, k, src_dir, root, default_att, job=job, attempt=attempt)
                    if norm_e:
                        _add_ms(norm_e)
                        valid_comp_count += 1
            ms_list = doc.get('milestones')
            if isinstance(ms_list, list):
                for elem in ms_list:
                    _add_ms(_normalize_milestone_item(elem, None, src_dir, root, default_att, job=job, attempt=attempt))
            for uk in ('unstarted_remaining', 'pending_arms', 'remaining_arms', 'queued_arms'):
                uval = doc.get(uk)
                if isinstance(uval, list):
                    for u in uval:
                        us = str(u.get('arm_id') or u.get('id') or u.get('name')) if isinstance(u, dict) else str(u)
                        if us.strip() and us.strip() not in unstarted:
                            unstarted.append(us.strip())
            if isinstance(doc.get('arms'), dict):
                for ak, av in sorted(doc['arms'].items()):
                    if isinstance(av, dict) and str(av.get('status') or '').lower() in ('pending', 'queued', 'unstarted'):
                        if ak not in unstarted:
                            unstarted.append(ak)
            for mk, dst_k in (
                ('completed', 'completed_units'),
                ('completed_units', 'completed_units'),
                ('completed_count', 'completed_units'),
                ('total', 'total_units'),
                ('total_units', 'total_units'),
                ('total_arms', 'total_units'),
                ('planned_arms', 'total_units'),
                ('total_items', 'total_units'),
                ('target_items', 'total_units'),
                ('unit_name', 'unit_name'),
                ('stage', 'stage'),
                ('phase', 'stage'),
                ('expected_duration_sec', 'expected_duration_sec'),
                ('expected_sec_per_unit', 'expected_sec_per_unit'),
                ('metrics', 'metrics'),
                ('checkpoint_metrics', 'metrics'),
                ('interim_metrics', 'metrics'),
                ('split', 'split'),
                ('eval_split', 'split'),
                ('condition', 'condition'),
                ('comparison', 'condition'),
            ):
                if doc.get(mk) is not None and dst_k not in prog_meta:
                    prog_meta[dst_k] = doc.get(mk)
            if 'completed_units' not in prog_meta and isinstance(comp, (list, dict)):
                prog_meta['completed_units'] = valid_comp_count
                prog_meta.setdefault('unit_name', 'arms')
        elif isinstance(doc, list):
            for elem in doc:
                _add_ms(_normalize_milestone_item(elem, None, src_dir, root, default_att, job=job, attempt=attempt))

    for sp in prog_paths:
        doc, _ = _load_bounded_json(sp)
        if doc is not None:
            try:
                sp_mtime = sp.stat().st_mtime
            except OSError:
                sp_mtime = None
            _parse_doc(doc, sp.parent, src_mtime=sp_mtime)

    max_stream_bytes = 67108864
    for mp in ms_paths:
        if not mp.is_file():
            continue
        if mp.suffix.lower() == '.jsonl':
            try:
                fsize = mp.stat().st_size
                with mp.open('r', encoding='utf-8', errors='replace') as stream:
                    if fsize > max_stream_bytes:
                        stream.seek(fsize - max_stream_bytes)
                        stream.readline()
                    for line in stream:
                        s = line.strip()
                        if not s or not s.startswith('{'):
                            continue
                        try:
                            ev = json.loads(s)
                        except ValueError:
                            continue
                        if isinstance(ev, dict):
                            if not _item_matches_job(ev, None, job, attempt):
                                continue
                            norm_ev = _normalize_milestone_item(ev, None, mp.parent, root, default_att, job=job, attempt=attempt)
                            if norm_ev:
                                _add_ms(norm_ev)
                            ev_un = ev.get('unstarted_remaining')
                            if isinstance(ev_un, list):
                                unstarted = [
                                    str(u.get('arm_id') or u.get('id') or u.get('name') if isinstance(u, dict) else u).strip()
                                    for u in ev_un if str(u.get('arm_id') or u.get('id') or u.get('name') if isinstance(u, dict) else u).strip()
                                ]
            except OSError:
                continue
        else:
            doc, _ = _load_bounded_json(mp)
            if doc is not None:
                mapping = job.get('stage_done_files')
                stages = [str(k) for k, path in mapping.items()
                          if isinstance(path, str) and _resolve_job_path(path, root) == mp] if isinstance(mapping, dict) else []
                if stages and isinstance(doc, dict) and not ('milestones' in doc or 'completed_results' in doc):
                    started = attempt.get('started_epoch') or job.get('started_epoch')
                    try:
                        if started and mp.stat().st_mtime < float(started):
                            continue
                    except (ValueError, TypeError, OSError):
                        continue
                    for stage in stages:
                        entry = dict(doc, milestone_id=stage)
                        _add_ms(_normalize_milestone_item(entry, stage, mp.parent, root,
                                                         default_att, job=job, attempt=attempt))
                else:
                    _parse_doc(doc, mp.parent)

    return [by_id[mid] for mid in ordered_ids], unstarted, prog_meta


_JSONL_PROGRESS_CACHE = {}


def _jsonl_disk_cache_path(resolved_key):
    uid_tag = str(os.getuid()) if hasattr(os, 'getuid') else 'u'
    cache_dir = Path(tempfile.gettempdir()) / ('lemvo-jsonl-cache-' + uid_tag)
    hkey = hashlib.sha256(str(resolved_key).encode('utf-8')).hexdigest()[:24]
    return cache_dir / (hkey + '.txt')


def _read_jsonl_disk_cache(resolved_key):
    cp = _jsonl_disk_cache_path(resolved_key)
    try:
        if not cp.is_file():
            return None
        parsed = {}
        for line in cp.read_text(encoding='utf-8', errors='replace').splitlines():
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            parsed[k.strip()] = v.strip()
        if not parsed.get('ino'):
            return None
        return {
            'ino': int(parsed['ino']),
            'head_sig': bytes.fromhex(parsed.get('head_hex', '')),
            'size': int(parsed['size']),
            'mtime_ns': float(parsed['mtime_ns']) if '.' in parsed.get('mtime_ns', '') else int(parsed['mtime_ns']),
            'offset': int(parsed['offset']),
            'count': int(parsed['count']),
        }
    except (OSError, ValueError):
        return None


def _write_jsonl_disk_cache(resolved_key, entry):
    cp = _jsonl_disk_cache_path(resolved_key)
    try:
        cp.parent.mkdir(parents=True, exist_ok=True)
        body = (
            'ino=%d\nhead_hex=%s\nsize=%d\nmtime_ns=%r\noffset=%d\ncount=%d\n' % (
                int(entry['ino']),
                entry['head_sig'].hex(),
                int(entry['size']),
                entry['mtime_ns'],
                int(entry['offset']),
                int(entry['count']),
            )
        )
        _lc.atomic_write(cp, body, fsync=False)
    except OSError:
        pass


def _count_jsonl_lines_bounded(path, max_bytes=536870912):
    """Count complete, non-empty, valid JSONL records incrementally, bounded by max_bytes."""
    p = Path(path)
    try:
        st = p.stat()
        if not p.is_file() or st.st_size > max_bytes:
            return None
        key = str(p.resolve())
        use_cache = (st.st_size > 1048576)
        with p.open('rb') as stream:
            head_sig = stream.read(128) if use_cache else b''
            cached = _JSONL_PROGRESS_CACHE.get(key) if use_cache else None
            if use_cache and cached is None:
                cached = _read_jsonl_disk_cache(key)
                if cached is not None:
                    _JSONL_PROGRESS_CACHE[key] = cached
            if (
                isinstance(cached, dict)
                and cached.get('ino') == st.st_ino
                and cached.get('head_sig') == head_sig
                and cached.get('size') == st.st_size
                and cached.get('mtime_ns') == getattr(st, 'st_mtime_ns', st.st_mtime)
            ):
                return int(cached['count'])
            if (
                isinstance(cached, dict)
                and cached.get('ino') == st.st_ino
                and cached.get('head_sig') == head_sig
                and cached.get('size', 0) < st.st_size
                and cached.get('offset', 0) <= st.st_size
            ):
                scan_from = int(cached['offset'])
                cnt = int(cached['count'])
            else:
                scan_from = 0
                cnt = 0
            stream.seek(scan_from)
            buf = b''
            cur_off = scan_from
            last_nl_off = scan_from
            first_line = (scan_from == 0)
            while True:
                chunk = stream.read(262144)
                if not chunk:
                    break
                buf += chunk
                while True:
                    nl_idx = buf.find(b'\n')
                    if nl_idx < 0:
                        break
                    line = buf[:nl_idx]
                    buf = buf[nl_idx + 1:]
                    cur_off += nl_idx + 1
                    last_nl_off = cur_off
                    if first_line:
                        first_line = False
                        if line.startswith(b'\xef\xbb\xbf'):
                            line = line[3:]
                    s = line.strip()
                    if not s:
                        continue
                    if not (s.startswith(b'{') or s.startswith(b'[')):
                        continue
                    try:
                        json.loads(s.decode('utf-8'))
                        cnt += 1
                    except (ValueError, UnicodeDecodeError):
                        continue
        if use_cache:
            entry = {
                'ino': st.st_ino,
                'head_sig': head_sig,
                'size': st.st_size,
                'mtime_ns': getattr(st, 'st_mtime_ns', st.st_mtime),
                'offset': last_nl_off,
                'count': cnt,
            }
            _JSONL_PROGRESS_CACHE[key] = entry
            _write_jsonl_disk_cache(key, entry)
        return cnt
    except OSError:
        return None


_COLD_START_STAGES = frozenset(('loading', 'compiling', 'warmup', 'init', 'starting'))


def _infer_total_units_from_manifest(job, root):
    """Best-effort inference of total_units ONLY from explicit manifest file on disk (never fabricated)."""
    cand = None
    for k in ('manifest_file', 'manifest', 'dataset_manifest'):
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            cand = v.strip()
            break
    if cand is None:
        cmd = job.get('cmd') or job.get('command')
        if isinstance(cmd, (list, tuple)):
            toks = [str(x) for x in cmd]
            for i, tok in enumerate(toks):
                if tok == '--manifest' and i + 1 < len(toks):
                    cand = toks[i + 1].strip()
                    break
                if tok.startswith('--manifest='):
                    cand = tok.split('=', 1)[1].strip()
                    break
        elif isinstance(cmd, str) and cmd.strip():
            mm = re.search(r'--manifest(?:=|\s+)([^\s"\']+)', cmd)
            if mm:
                cand = mm.group(1).strip()
    if not cand:
        return None
    mp = _resolve_job_path(cand, root)
    if not mp.is_file():
        return None
    suf = mp.suffix.lower()
    if suf == '.jsonl':
        cnt = _count_jsonl_lines_bounded(mp)
        return float(cnt) if cnt is not None and cnt > 0 else None
    if suf == '.json':
        doc, _ = _load_bounded_json(mp)
        if isinstance(doc, list):
            return float(len(doc)) if doc else None
        if isinstance(doc, dict):
            for tk in ('total_units', 'total_items', 'num_items', 'count'):
                fv = _to_float_opt(doc.get(tk))
                if fv is not None and fv > 0:
                    return fv
            for lk in ('items', 'rows', 'samples', 'examples', 'data'):
                lv = doc.get(lk)
                if isinstance(lv, list) and lv:
                    return float(len(lv))
    return None


def _attempt_scope_key(job, attempt):
    """Build composite attempt key combining attempt_id, pid/start, epoch, and resumed flag."""
    parts = []
    aid = None
    pstart = None
    pid = None
    sep = None
    resumed = False
    if isinstance(attempt, dict) and attempt:
        aid = attempt.get('attempt_id')
        pstart = attempt.get('resumed_pid_start') or attempt.get('resume_pid_start') or attempt.get('pid_start')
        pid = attempt.get('pid')
        sep = attempt.get('started_epoch')
        resumed = bool(attempt.get('resumed'))
    if isinstance(job, dict):
        if aid is None:
            aid = job.get('resume_attempt_id') or job.get('attempt_id')
        if pstart is None:
            pstart = job.get('resume_pid_start') or job.get('pid_start') or job.get('start')
        if pid is None:
            pid = job.get('resume_pid') or job.get('pid')
        if sep is None:
            sep = job.get('resume_started_epoch') if resumed else job.get('started_epoch')
    if aid is not None and str(aid).strip():
        parts.append('aid=%s' % str(aid).strip())
    if pstart is not None and str(pstart).strip():
        parts.append('pstart=%s' % str(pstart).strip())
    elif pid is not None and str(pid).strip():
        parts.append('pid=%s' % str(pid).strip())
    if sep is not None and str(sep).strip():
        parts.append('start=%s' % str(sep).strip())
    if resumed:
        parts.append('resumed=1')
    return '|'.join(parts)


def _update_progress_history_rate(progress_history, scope_id, now_ts, comp_u, stage, attempt_key=''):
    """Track (ts, completed_units, stage) samples per attempt to compute steady-state recent_sec_per_unit."""
    if not isinstance(progress_history, dict) or not scope_id or comp_u is None:
        return None, False
    st_low = str(stage or '').strip().lower()
    entry = progress_history.get(scope_id)
    if not isinstance(entry, dict):
        entry = {'samples': [], 'attempt_key': attempt_key}
        progress_history[scope_id] = entry
    prev_ak = entry.get('attempt_key')
    samples = entry.get('samples')
    if not isinstance(samples, list):
        samples = []
        entry['samples'] = samples

    changed = False
    if comp_u is not None:
        reset_hist = False
        if attempt_key and prev_ak not in (None, '', attempt_key):
            reset_hist = True
        elif samples and float(comp_u) < float(samples[-1][1]):
            reset_hist = True
        if reset_hist:
            samples[:] = [[float(now_ts), float(comp_u), st_low]]
            entry['attempt_key'] = attempt_key
            changed = True
        elif not samples:
            samples.append([float(now_ts), float(comp_u), st_low])
            if attempt_key:
                entry['attempt_key'] = attempt_key
            changed = True
        else:
            if attempt_key and not prev_ak:
                entry['attempt_key'] = attempt_key
            last_t, last_u, last_st = samples[-1][0], samples[-1][1], samples[-1][2]
            if float(comp_u) > float(last_u) or (st_low != str(last_st) and float(comp_u) >= float(last_u)):
                samples.append([float(now_ts), float(comp_u), st_low])
                if len(samples) > 16:
                    del samples[:-16]
                changed = True

    if st_low in _COLD_START_STAGES:
        return None, changed

    # Exclude cold-start samples (u == 0 or explicit loading/compiling stage) from rolling steady-state throughput
    steady = [
        s for s in samples
        if len(s) >= 3 and float(s[1]) >= 1.0 and str(s[2] or '') not in _COLD_START_STAGES
    ]
    if len(steady) < 2:
        return None, changed
    window = steady[-6:]
    du = float(window[-1][1]) - float(window[0][1])
    dt = float(window[-1][0]) - float(window[0][0])
    if du >= 1.0 and dt > 0.0:
        return dt / du, changed
    return None, changed


def _extract_job_progress(job, attempt, root, ms_meta, unstarted, now, progress_history=None):
    """Build CPU-only elapsed/throughput/ETA dict without generating LLM events."""
    started = attempt.get('started_epoch') if attempt.get('resumed') and attempt.get('started_epoch') else job.get('started_epoch')
    started_f = _to_float_opt(started)
    elapsed_sec = max(0.0, float(now) - started_f) if started_f is not None else None
    dyn_stage = ms_meta.get('stage')
    stage = dyn_stage if dyn_stage is not None else job.get('stage')
    comp_u = _to_float_opt(ms_meta.get('completed_units') if ms_meta.get('completed_units') is not None else job.get('completed_units'))
    tot_u = _to_float_opt(ms_meta.get('total_units') if ms_meta.get('total_units') is not None else (
        job.get('total_units') or job.get('total_items') or job.get('target_items')
    ))
    tot_inferred = False
    unit_name = ms_meta.get('unit_name') or job.get('unit_name')
    if comp_u is None:
        out_cand = (
            job.get('raw_result_file')
            or job.get('output_file')
            or job.get('result_file')
            or job.get('result_path')
        )
        if isinstance(out_cand, str) and out_cand.strip():
            op = _resolve_job_path(out_cand.strip(), root)
            if op.suffix.lower() != '.jsonl':
                cand_jsonl = op.with_suffix('.jsonl')
                if not cand_jsonl.is_file() and '.summary.' in op.name:
                    cand_jsonl = op.with_name(op.name.replace('.summary.json', '.jsonl'))
                if cand_jsonl.is_file():
                    op = cand_jsonl
            if op.suffix.lower() == '.jsonl' and op.is_file():
                lcnt = _count_jsonl_lines_bounded(op)
                if lcnt is not None:
                    comp_u = float(lcnt)
                    unit_name = unit_name or 'items'
    if (
        dyn_stage is None
        and str(stage or '').strip().lower() in _COLD_START_STAGES
        and job.get('completed_units') is None
        and comp_u is not None
        and comp_u >= 1.0
    ):
        stage = 'running'
    if tot_u is None:
        inferred_tot = _infer_total_units_from_manifest(job, root)
        if inferred_tot is not None:
            tot_u = inferred_tot
            tot_inferred = True

    exp_dur = _to_float_opt(ms_meta.get('expected_duration_sec') if ms_meta.get('expected_duration_sec') is not None else job.get('expected_duration_sec'))
    exp_spu = _to_float_opt(ms_meta.get('expected_sec_per_unit') if ms_meta.get('expected_sec_per_unit') is not None else job.get('expected_sec_per_unit'))
    spu = None
    recent_spu = None
    if progress_history is not None:
        scope_id = _job_scope_id(job, job)
        ak = _attempt_scope_key(job, attempt)
        recent_spu, _ = _update_progress_history_rate(progress_history, scope_id, now, comp_u, stage, attempt_key=ak)
    eta_rem = None
    if comp_u is not None and comp_u >= 1.0 and elapsed_sec is not None and elapsed_sec > 0.0:
        spu = elapsed_sec / comp_u
    rate_for_eta = recent_spu if recent_spu is not None else (
        None if str(stage or '').strip().lower() in _COLD_START_STAGES else spu
    )
    if comp_u is not None and tot_u is not None and rate_for_eta is not None and rate_for_eta > 0.0:
        eta_rem = max(0.0, (tot_u - comp_u) * rate_for_eta)
    if elapsed_sec is None and comp_u is None and tot_u is None and not unstarted and not stage:
        return None
    out = {}
    if elapsed_sec is not None:
        out['elapsed_sec'] = round(elapsed_sec, 1)
    if comp_u is not None:
        out['completed_units'] = int(comp_u) if comp_u.is_integer() else round(comp_u, 2)
    if tot_u is not None:
        out['total_units'] = int(tot_u) if tot_u.is_integer() else round(tot_u, 2)
        if tot_inferred:
            out['total_units_inferred'] = True
    if unit_name:
        out['unit_name'] = str(unit_name)
    if stage:
        out['stage'] = str(stage)
    if spu is not None:
        out['sec_per_unit'] = round(spu, 3)
    if recent_spu is not None:
        out['recent_sec_per_unit'] = round(recent_spu, 3)
    if eta_rem is not None:
        out['eta_remaining_sec'] = round(eta_rem, 1)
    if exp_dur is not None:
        out['expected_duration_sec'] = round(exp_dur, 1)
    if exp_spu is not None:
        out['expected_sec_per_unit'] = round(exp_spu, 3)
    if unstarted:
        out['unstarted_remaining'] = list(unstarted[:24])
    if ms_meta.get('metrics') is not None:
        out['metrics'] = ms_meta.get('metrics')
    elif isinstance(job, dict) and job.get('checkpoint_metrics') is not None:
        out['metrics'] = job.get('checkpoint_metrics')
    if ms_meta.get('split') is not None:
        out['split'] = ms_meta.get('split')
    elif isinstance(job, dict) and job.get('split') is not None:
        out['split'] = job.get('split')
    if ms_meta.get('condition') is not None:
        out['condition'] = ms_meta.get('condition')
    elif isinstance(job, dict) and job.get('condition') is not None:
        out['condition'] = job.get('condition')
    if ms_meta.get('attempt_id') is not None:
        out['attempt_id'] = ms_meta.get('attempt_id')
    if ms_meta.get('unattributed_resumed_progress'):
        out['unattributed_resumed_progress'] = True
    return out


def _job_scope_id(job, row):
    for src in (row, job):
        for k in ('run_id', 'job_id', 'name'):
            v = src.get(k)
            if v:
                return str(v)
    return '%s:%s' % (row.get('pid'), row.get('pid_start'))


def publish_milestones(jobs, rows, directory, root):
    """Emit coalesced, deduplicated, restart-safe milestone receipts for logical arm completions/retractions."""
    directory = Path(directory)
    root = Path(root)
    pending_jobs = []
    for job, row in zip(jobs, rows):
        if row.get('already_harvested'):
            continue
        ms_items = row.get('_extracted_milestones')
        if not ms_items:
            continue
        pending_jobs.append((job, row, ms_items))
    if not pending_jobs:
        return 0

    directory.mkdir(parents=True, exist_ok=True)
    state_path = directory.parent / '.lemvo-milestone-state.json'
    history = directory.parent / '.lemvo-jobs-history.jsonl'
    emitted = 0
    with locked(directory / '.events.lock'):
        raw_state = load(state_path, {})
        state = raw_state if isinstance(raw_state, dict) else {}
        changed = False
        for job, row, ms_items in pending_jobs:
            scope_id = _job_scope_id(job, row)
            seen = state.get(scope_id)
            if not isinstance(seen, dict):
                seen = {}
                state[scope_id] = seen
            delta = []
            for m in ms_items:
                mid = m['milestone_id']
                fp = m['fingerprint']
                raw_prev = seen.get(mid)
                if isinstance(raw_prev, dict):
                    prev_fp = raw_prev.get('fp')
                    prev_rev = int(raw_prev.get('rev') or 1)
                elif isinstance(raw_prev, str):
                    prev_fp = raw_prev
                    prev_rev = 1
                else:
                    prev_fp = None
                    prev_rev = 0
                if prev_fp != fp:
                    m_rec = dict(m)
                    new_rev = (prev_rev + 1) if prev_fp is not None else 1
                    m_rec['revision'] = new_rev
                    if prev_fp is not None:
                        m_rec['supersedes_fingerprint'] = prev_fp
                    delta.append(m_rec)
            if not delta:
                continue
            ev_payload = {
                'scope_id': scope_id,
                'pid': row.get('pid'),
                'pid_start': row.get('pid_start'),
                'milestones': [
                    (d['milestone_id'], d['fingerprint'], d.get('supersedes_fingerprint'), d.get('revision', 1))
                    for d in delta
                ],
            }
            ev_key = hashlib.sha256(
                json.dumps(ev_payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
            ).hexdigest()
            rpath = directory / ('job-milestone-' + ev_key + '.json')
            unstarted = (row.get('progress') or {}).get('unstarted_remaining') or []
            if not rpath.exists():
                rec = {
                    'schema_version': 3,
                    'schema': 'lemvo-job-receipt',
                    'trigger': 'job-milestone',
                    'status': 'milestone',
                    'name': row.get('name'),
                    'run_id': row.get('run_id'),
                    'pid': row.get('pid'),
                    'pid_start': row.get('pid_start'),
                    'producer_alive': bool(row.get('producer_alive')),
                    'milestones': delta,
                    'milestone_count': len(delta),
                    'has_retraction': any(bool(d.get('retracted')) for d in delta),
                    'unstarted_remaining': unstarted,
                    'event_key': ev_key,
                    'host': socket.gethostname(),
                    'ended_epoch': time.time(),
                    'consumed': False,
                    'interpretation': 'Decision-point milestone observation while parent job may remain alive; harvest completed arm(s) and update/cancel unstarted downstream work before it launches if this changes the decision.',
                }
                if row.get('job_id') is not None:
                    rec['job_id'] = row.get('job_id')
                if row.get('attempt_id') is not None:
                    rec['attempt_id'] = row.get('attempt_id')
                atomic(rpath, rec)
                with history.open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps({
                        'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                        'event': 'milestone',
                        'name': row.get('name'),
                        'status': 'milestone',
                        'run_id': row.get('run_id'),
                        'job_id': row.get('job_id'),
                        'pid': row.get('pid'),
                        'pid_start': row.get('pid_start'),
                        'milestone_ids': [d['milestone_id'] for d in delta],
                        'milestone_count': len(delta),
                        'has_retraction': rec['has_retraction'],
                        'trigger': 'job-milestone',
                        'event_key': ev_key,
                    }) + '\n')
                emitted += 1
            for d in delta:
                seen[d['milestone_id']] = {'fp': d['fingerprint'], 'rev': int(d.get('revision') or 1)}
            changed = True
        if changed:
            atomic(state_path, state)
    return emitted


def _quick_logged_keys_for_audit(root):
    keys = set()
    root = Path(root)
    exp_p = root / 'logs' / 'experiments.jsonl'
    if exp_p.is_file():
        try:
            for line in exp_p.read_text(encoding='utf-8', errors='replace').splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                for k in ('exp_id', 'id', 'arm', 'run_id', 'name'):
                    v = rec.get(k)
                    if v:
                        keys.add(str(v).strip().lower())
                for pk in ('result_path', 'result_file', 'done_file'):
                    pv = rec.get(pk)
                    if isinstance(pv, str) and pv.strip():
                        pp = Path(pv.strip())
                        keys.add(pp.stem.lower())
                        if pp.parent.name:
                            keys.add(pp.parent.name.lower())
                if isinstance(rec.get('artifact_refs'), list):
                    for ap in rec['artifact_refs']:
                        if isinstance(ap, str) and ap.strip().lower().endswith('.json'):
                            app = Path(ap.strip())
                            keys.add(app.stem.lower())
        except OSError:
            pass
    return keys


def _file_content_sig(root, rel_path):
    p = _resolve_job_path(rel_path, root)
    try:
        st = p.stat()
        if not p.is_file():
            return 'missing'
        if st.st_size <= 33554432:
            h = hashlib.sha256()
            with p.open('rb') as stream:
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest()[:16]
        return '%d:%s' % (st.st_size, getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
    except OSError:
        return 'unreadable'


def _extract_checkpoint_metric_value(prog, job, metric_name):
    if not metric_name:
        return None
    m_low = str(metric_name).strip().lower()
    sources = []
    if isinstance(prog, dict):
        if isinstance(prog.get('metrics'), dict):
            sources.append(prog['metrics'])
        elif isinstance(prog.get('metrics'), list):
            for elem in prog['metrics']:
                if isinstance(elem, dict):
                    if str(elem.get('name') or '').strip().lower() == m_low and elem.get('value') is not None:
                        sources.append({metric_name: elem['value']})
                    else:
                        sources.append(elem)
        sources.append(prog)
    if isinstance(job, dict) and isinstance(job.get('checkpoint_metrics'), dict):
        sources.append(job['checkpoint_metrics'])
    for src in sources:
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if str(k).strip().lower() == m_low:
                fv = _to_float_opt(v)
                if fv is not None and math.isfinite(fv):
                    return fv
    return None


def evaluate_authorized_interim_stop(job, row, attempt=None, root=None, execute=False):
    """Enforce default one-shot reminder vs 3-gate strictly guarded interim auto-stop."""
    out = {
        'permitted': False,
        'triggered': False,
        'stopped': False,
        'blocked_reasons': [],
        'target_pid': None,
        'target_pid_start': None,
        'observed_value': None,
        'comparator_value': None,
        'delta': None,
    }
    if not isinstance(job, dict):
        out['blocked_reasons'].append('invalid_job')
        return out
    prog = (row.get('progress') if isinstance(row, dict) else None) or {}
    policy = job.get('stop_policy')
    if not isinstance(policy, dict):
        out['blocked_reasons'].append('missing_launch_stop_policy')
        return out

    metric_name = str(policy.get('metric') or '').strip()
    direction = str(policy.get('direction') or '').strip().lower()
    min_u = _to_float_opt(policy.get('min_units'))
    raw_margin = policy.get('margin') if policy.get('margin') is not None else policy.get('max_drop')
    margin = _to_float_opt(raw_margin)
    comp_val = _to_float_opt(policy.get('comparator_value'))
    obs_val = _extract_checkpoint_metric_value(prog, job, metric_name)
    done_u = _to_float_opt(prog.get('completed_units'))

    if obs_val is not None:
        out['observed_value'] = obs_val
    if comp_val is not None:
        out['comparator_value'] = comp_val

    # Gate 1: explicit launch-time authorization provenance & required unit threshold
    _placeholder_sources = frozenset((
        'unknown', 'none', 'null', 'nil', 'n/a', 'na', 'tbd', 'todo',
        'placeholder', 'unspecified', 'auto', 'default', '?', '-',
    ))
    auth_prov = str(
        policy.get('authorization_source')
        or policy.get('authorized_by')
        or policy.get('launch_turn_id')
        or ''
    ).strip()
    auth_prov_valid = bool(auth_prov and auth_prov.lower() not in _placeholder_sources)
    auth_ok = bool(
        policy.get('authorized') is True
        and auth_prov_valid
        and metric_name
        and direction in ('higher', 'lower')
        and min_u is not None and math.isfinite(min_u) and min_u > 0.0
        and margin is not None and math.isfinite(margin) and margin >= 0.0
    )
    if policy.get('authorized') is not True:
        out['blocked_reasons'].append('stop_not_authorized_at_launch')
    elif not auth_prov_valid:
        out['blocked_reasons'].append('unverifiable_stop_authorization')
    if not metric_name or direction not in ('higher', 'lower') or min_u is None or min_u <= 0.0 or margin is None or margin < 0.0:
        out['blocked_reasons'].append('incomplete_stop_policy_parameters')

    # Gate 2: interpretable matched checkpoint comparator (missing split/condition stays advisory-only)
    pol_split = str(policy.get('split') or '').strip().lower()
    cur_split = str(prog.get('split') or job.get('split') or '').strip().lower()
    pol_cond = str(policy.get('condition') or '').strip().lower()
    cur_cond = str(prog.get('condition') or job.get('condition') or '').strip().lower()
    split_missing = bool(pol_split and not cur_split)
    cond_missing = bool(pol_cond and not cur_cond)
    split_match = (not pol_split) or (bool(cur_split) and pol_split == cur_split)
    cond_match = (not pol_cond) or (bool(cur_cond) and pol_cond == cur_cond)
    if split_missing or cond_missing:
        out['blocked_reasons'].append('missing_comparator_split_or_condition')
    elif not split_match or not cond_match:
        out['blocked_reasons'].append('comparator_split_or_condition_mismatch')
    numeric_ok = bool(
        metric_name
        and direction in ('higher', 'lower')
        and obs_val is not None and math.isfinite(obs_val)
        and comp_val is not None and math.isfinite(comp_val)
    )
    comp_ok = bool(numeric_ok and split_match and cond_match)
    if obs_val is None or comp_val is None:
        out['blocked_reasons'].append('missing_interpretable_checkpoint_or_comparator')

    threshold_reached = bool(
        min_u is not None and done_u is not None and done_u >= min_u
    )
    breached = False
    if numeric_ok and threshold_reached:
        if direction == 'higher':
            delta = comp_val - obs_val
            out['delta'] = round(obs_val - comp_val, 6)
        else:
            delta = obs_val - comp_val
            out['delta'] = round(obs_val - comp_val, 6)
        m_req = margin if (margin is not None and margin >= 0.0) else 0.0
        if delta >= m_req:
            breached = True
    out['triggered'] = breached

    # Gate 3: verified live current attempt PID + start identity (never signal stale/old PIDs)
    if attempt is None:
        attempt = active_attempt(job)
    att_bound_ok = True
    if isinstance(attempt, dict) and attempt.get('resumed'):
        prog_aid = prog.get('attempt_id') if isinstance(prog, dict) else None
        att_aid = attempt.get('attempt_id')
        if isinstance(prog, dict) and prog.get('unattributed_resumed_progress'):
            att_bound_ok = False
        elif att_aid is not None and str(att_aid).strip() != '':
            if prog_aid is None or str(prog_aid).strip() != str(att_aid).strip():
                att_bound_ok = False
        if not att_bound_ok:
            out['blocked_reasons'].append('unattributed_or_stale_attempt_progress')
    pid_raw = attempt.get('pid') if isinstance(attempt, dict) else None
    pstart = attempt.get('pid_start') if isinstance(attempt, dict) else None
    try:
        pid_i = int(pid_raw or 0)
    except (ValueError, TypeError):
        pid_i = 0
    ident_live = False
    if (
        isinstance(attempt, dict)
        and attempt.get('alive')
        and attempt.get('bound')
        and pid_i > 0
        and pstart
    ):
        cur_id = _lc.proc_identity(pid_i)
        if cur_id and cur_id['state'] not in ('Z', 'X') and str(cur_id['start']) == str(pstart):
            if not hasattr(os, 'getuid') or cur_id['uid'] == os.getuid():
                ident_live = True
                out['target_pid'] = pid_i
                out['target_pid_start'] = str(pstart)
    if not ident_live:
        out['blocked_reasons'].append('unverified_or_non_live_current_attempt_pid')

    out['permitted'] = bool(auth_ok and comp_ok and threshold_reached and ident_live and att_bound_ok)
    if out['permitted'] and out['triggered'] and execute:
        # Final atomic re-check right before SIGTERM
        recheck = _lc.proc_identity(pid_i)
        if recheck and recheck['state'] not in ('Z', 'X') and str(recheck['start']) == str(pstart):
            try:
                os.kill(pid_i, signal.SIGTERM)
                out['stopped'] = True
            except OSError:
                out['blocked_reasons'].append('signal_failed')
    return out


def publish_telemetry_advisories(jobs, rows, directory, root):
    """Emit strictly one-shot CPU advisories for severe ETA deviation or unvalidated executable alternatives."""
    directory = Path(directory)
    root = Path(root)
    live_pairs = [(job, row) for job, row in zip(jobs, rows) if row.get('status') == 'running' and row.get('producer_alive')]
    if not live_pairs:
        return 0

    candidates = []
    for job, row in live_pairs:
        prog = row.get('progress')
        if not isinstance(prog, dict):
            continue
        stage_low = str(prog.get('stage') or '').strip().lower()
        if stage_low in _COLD_START_STAGES:
            continue
        done_u = prog.get('completed_units')
        eta_rem = prog.get('eta_remaining_sec')
        spu = prog.get('recent_sec_per_unit') if prog.get('recent_sec_per_unit') is not None else prog.get('sec_per_unit')
        exp_dur = prog.get('expected_duration_sec')
        exp_spu = prog.get('expected_sec_per_unit')
        severe_eta = False
        if done_u is not None and done_u >= 5 and eta_rem is not None:
            if exp_dur is not None and exp_dur > 0 and eta_rem > max(3600.0, 3.0 * exp_dur):
                severe_eta = True
            elif exp_spu is not None and exp_spu > 0 and spu is not None and spu >= 3.0 * exp_spu and eta_rem >= 1800.0:
                severe_eta = True
        scope_id = _job_scope_id(job, row)
        ak = _attempt_scope_key(job, row)
        if severe_eta:
            sig_src = ('%s:%s:severe_eta_deviation' % (scope_id, ak)) if ak else ('%s:severe_eta_deviation' % scope_id)
            sig = hashlib.sha256(sig_src.encode('utf-8')).hexdigest()[:16]
            candidates.append({
                'scope_id': scope_id,
                'advisory_kind': 'severe_eta_deviation',
                'sig': sig,
                'row': row,
                'job_telemetry': [dict(run_id=row.get('run_id') or row.get('name'), **prog)],
                'alternatives': {},
            })
        if isinstance(job.get('stop_policy'), dict):
            att_cur = active_attempt(job)
            istop = evaluate_authorized_interim_stop(job, row, attempt=att_cur, root=root, execute=False)
            if istop.get('triggered'):
                allow_auto_stop = str(os.environ.get('LEMVO_INTERIM_AUTO_STOP', '0')).strip().lower() in ('1', 'true', 'yes', 'on')
                do_stop = bool(istop.get('permitted') and allow_auto_stop)
                kind_s = 'authorized_futile_stop_executed' if do_stop else 'interim_checkpoint_warning'
                sig_src = ('%s:%s:%s' % (scope_id, ak, kind_s)) if ak else ('%s:%s' % (scope_id, kind_s))
                sig = hashlib.sha256(sig_src.encode('utf-8')).hexdigest()[:16]
                b_reasons = list(istop.get('blocked_reasons') or [])
                if istop.get('permitted') and not allow_auto_stop and 'auto_stop_disabled_by_default' not in b_reasons:
                    b_reasons.append('auto_stop_disabled_by_default')
                cand_obj = {
                    'scope_id': scope_id,
                    'advisory_kind': kind_s,
                    'sig': sig,
                    'row': row,
                    'job_telemetry': [dict(run_id=row.get('run_id') or row.get('name'), **prog)],
                    'alternatives': {
                        'stop_evaluation': istop,
                        'auto_stop_permitted': do_stop,
                        'auto_stopped': False,
                        'blocked_reasons': b_reasons,
                    },
                }
                if do_stop:
                    cand_obj['_stop_exec'] = (job, row, att_cur)
                candidates.append(cand_obj)

    try:
        alt_min_sec = float(os.environ.get('LEMVO_ALT_ADVISORY_MIN_SEC', '3600'))
    except (ValueError, TypeError):
        alt_min_sec = 3600.0
    long_live = [
        (job, row) for job, row in live_pairs
        if isinstance(row.get('progress'), dict) and (row['progress'].get('elapsed_sec') or 0.0) >= alt_min_sec
    ]
    alt_candidate = None
    if long_live:
        try:
            smod = _lc.load_sibling(__file__, 'research-strategy.py', _MOD_CACHE)
        except OSError:
            smod = None
        if smod is not None and hasattr(smod, 'audit_workspace_execution'):
            try:
                logged_entries = smod.load_experiments(root) if hasattr(smod, 'load_experiments') else None
                logged_keys = _quick_logged_keys_for_audit(root)
                audit = smod.audit_workspace_execution(root, logged_keys, logged_entries=logged_entries)
            except Exception:
                audit = {}
            ucs = audit.get('unvalidated_candidate_scripts') or []
            uhf = audit.get('unharvested_eval_files') or []
            if ucs or uhf:
                alt_candidate = {
                    'ucs': list(ucs[:6]),
                    'uhf': list(uhf[:8]),
                    'ucs_sigs': {p: _file_content_sig(root, p) for p in ucs[:6]},
                    'uhf_sigs': {p: _file_content_sig(root, p) for p in uhf[:8]},
                    'row': long_live[0][1],
                    'job_telemetry': [
                        dict(run_id=r.get('run_id') or r.get('name'), **(r.get('progress') or {}))
                        for _, r in long_live[:6]
                    ],
                }

    if not candidates and not alt_candidate:
        return 0

    directory.mkdir(parents=True, exist_ok=True)
    adv_state_path = directory.parent / '.lemvo-telemetry-advisories.json'
    emitted = 0
    with locked(directory / '.events.lock'):
        raw_adv = load(adv_state_path, {})
        adv_state = raw_adv if isinstance(raw_adv, dict) else {}
        changed = False
        if alt_candidate is not None:
            advised_items = adv_state.get('_advised_alternatives')
            if not isinstance(advised_items, dict):
                advised_items = {}
                adv_state['_advised_alternatives'] = advised_items
            fresh_ucs = [p for p in alt_candidate['ucs'] if advised_items.get(p) != alt_candidate['ucs_sigs'][p]]
            fresh_uhf = [p for p in alt_candidate['uhf'] if advised_items.get(p) != alt_candidate['uhf_sigs'][p]]
            if fresh_ucs or fresh_uhf:
                alt_payload = {'unvalidated_candidate_scripts': fresh_ucs, 'unharvested_eval_files': fresh_uhf}
                sig_input = {
                    'scripts': [(p, alt_candidate['ucs_sigs'][p]) for p in fresh_ucs],
                    'evals': [(p, alt_candidate['uhf_sigs'][p]) for p in fresh_uhf],
                }
                sig = hashlib.sha256(
                    json.dumps(sig_input, sort_keys=True, separators=(',', ':')).encode('utf-8')
                ).hexdigest()[:16]
                candidates.append({
                    'scope_id': 'workspace',
                    'advisory_kind': 'executable_alternative_available',
                    'sig': sig,
                    'row': alt_candidate['row'],
                    'job_telemetry': alt_candidate['job_telemetry'],
                    'alternatives': alt_payload,
                })
                for p in fresh_ucs:
                    advised_items[p] = alt_candidate['ucs_sigs'][p]
                for p in fresh_uhf:
                    advised_items[p] = alt_candidate['uhf_sigs'][p]
                changed = True
        for cand in candidates:
            one_shot_key = '%s|%s|%s' % (cand['scope_id'], cand['advisory_kind'], cand['sig'])
            if adv_state.get(one_shot_key):
                continue
            stop_did_fire = False
            if '_stop_exec' in cand:
                sj, sr, sa = cand['_stop_exec']
                istop_exec = evaluate_authorized_interim_stop(sj, sr, attempt=sa, root=root, execute=True)
                cand['alternatives']['stop_evaluation'] = istop_exec
                stop_did_fire = bool(istop_exec.get('stopped'))
                cand['alternatives']['auto_stopped'] = stop_did_fire
                cand['alternatives']['blocked_reasons'] = list(istop_exec.get('blocked_reasons') or [])
                if not stop_did_fire and cand['advisory_kind'] == 'authorized_futile_stop_executed':
                    cand['advisory_kind'] = 'interim_checkpoint_warning'
            ev_key = hashlib.sha256(one_shot_key.encode('utf-8')).hexdigest()
            rpath = directory / (('job-authorized-stop-' if stop_did_fire else 'job-advisory-') + ev_key + '.json')
            row = cand['row']
            if not rpath.exists():
                rec = {
                    'schema_version': 3,
                    'schema': 'lemvo-job-receipt',
                    'trigger': 'job-authorized-stop' if stop_did_fire else 'runtime-advisory',
                    'status': 'stopped_futile' if stop_did_fire else 'advisory',
                    'advisory_kind': cand['advisory_kind'],
                    'name': row.get('name'),
                    'run_id': row.get('run_id'),
                    'pid': row.get('pid'),
                    'pid_start': row.get('pid_start'),
                    'producer_alive': (not stop_did_fire),
                    'job_telemetry': cand['job_telemetry'],
                    'alternatives': cand['alternatives'],
                    'event_key': ev_key,
                    'host': socket.gethostname(),
                    'ended_epoch': time.time(),
                    'consumed': False,
                    'interpretation': (
                        'Strictly guarded launch-authorized interim futility stop executed against verified live current attempt PID.'
                        if stop_did_fire else
                        'One-shot CPU monitoring advisory; never auto-kill authorized running jobs for wall time, slow-kernel logs, or unpermitted comparisons.'
                    ),
                }
                atomic(rpath, rec)
                if stop_did_fire:
                    hist = directory.parent / '.lemvo-jobs-history.jsonl'
                    try:
                        with hist.open('a', encoding='utf-8') as hfh:
                            hfh.write(json.dumps({
                                'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                'event': 'authorized_interim_stop',
                                'status': 'stopped_futile',
                                'name': row.get('name'),
                                'run_id': row.get('run_id'),
                                'pid': cand['alternatives'].get('stop_evaluation', {}).get('target_pid') or row.get('pid'),
                                'pid_start': cand['alternatives'].get('stop_evaluation', {}).get('target_pid_start') or row.get('pid_start'),
                                'trigger': 'job-authorized-stop',
                                'event_key': ev_key,
                            }, ensure_ascii=False) + '\n')
                    except OSError:
                        pass
                emitted += 1
            adv_state[one_shot_key] = {'ts': time.time(), 'event_key': ev_key, 'auto_stopped': stop_did_fire}
            changed = True
        if changed:
            atomic(adv_state_path, adv_state)
    return emitted


def emit_milestone(file_path, milestone_id, attempt=None, status='completed', result_path=None,
                   condition=None, metrics_json=None, retracted=False, unstarted_json=None, run_id=None):
    """Atomically append/update a logical milestone entry in a progress JSON or milestone JSONL file."""
    p = Path(file_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    metrics_val = json.loads(metrics_json) if metrics_json else None
    unstarted_val = json.loads(unstarted_json) if unstarted_json else None
    eff_status = 'retracted' if retracted else status
    entry = {'milestone_id': milestone_id, 'status': eff_status, 'retracted': bool(retracted)}
    if run_id:
        entry['run_id'] = run_id
    if attempt is not None:
        entry['attempt'] = attempt
    if result_path:
        entry['result_path'] = result_path
    if condition:
        entry['comparison'] = condition
    if metrics_val is not None:
        entry['metrics'] = metrics_val
    if p.suffix.lower() == '.jsonl':
        if unstarted_val is not None:
            entry['unstarted_remaining'] = unstarted_val
        with locked(p.with_suffix('.jsonl.lock')):
            with p.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(entry, ensure_ascii=False) + '\n')
        return entry
    with locked(p.with_suffix('.json.lock')):
        doc = load(p, {})
        if not isinstance(doc, dict):
            doc = {}
        if run_id:
            doc['run_id'] = run_id
        ms_list = doc.get('milestones')
        if not isinstance(ms_list, list):
            ms_list = []
        replaced = False
        for i, old in enumerate(ms_list):
            if isinstance(old, dict) and (old.get('milestone_id') or old.get('arm_id') or old.get('id')) == milestone_id:
                ms_list[i] = entry
                replaced = True
                break
        if not replaced:
            ms_list.append(entry)
        doc['milestones'] = ms_list
        if unstarted_val is not None:
            doc['unstarted_remaining'] = unstarted_val
        atomic(p, doc)
    return entry


def classify(job, now=None):
    now = time.time() if now is None else now
    external = bool(job.get('external_coordinator'))
    attempt = active_attempt(job)
    running = bool(not external and attempt.get('alive'))

    if isinstance(job.get('done_files'), (list, tuple)):
        sentinel_paths = _collect_paths(job, 'done_files', ())
    else:
        sp = _select_path(job, SENTINEL_KEYS)
        sentinel_paths = [sp] if sp is not None else []
    result_path = _select_path(job, RESULT_KEYS)
    if sentinel_paths:
        done_path = sentinel_paths[0]
        allow_plain_sentinel = (str(job.get('done_format') or 'auto').lower() != 'json')
    else:
        done_path = result_path
        allow_plain_sentinel = False
    failed_paths = _collect_paths(job, 'failed_files', FAILED_KEYS)
    default_done_ok = job.get('source') in ('event-wait', 'runtime-events-sync')

    raw_status = str(job.get('status', '')).strip().lower().replace('-', '_')
    row = {
        'name': job.get('name'),
        'run_id': job.get('run_id'),
        'pid': attempt.get('pid'),
        'pid_start': attempt.get('pid_start'),
    }
    if job.get('job_id') is not None:
        row['job_id'] = job.get('job_id')
    if attempt.get('attempt_id') is not None:
        row['attempt_id'] = attempt.get('attempt_id')
    if attempt.get('resumed') and job.get('pid') is not None:
        row['original_pid'] = job.get('pid')
    if attempt.get('unbound_resume_pid'):
        row['unbound_resume_pid'] = True
    row.update(done_file=done_path, result_file=result_path, external=external, producer_alive=running)
    if len(sentinel_paths) > 1:
        row['done_files'] = sentinel_paths

    failed_obs = None
    matched_failed_path = None
    for fp in failed_paths:
        cand = marker(
            fp, job, running,
            allow_plain_text_sentinel=True, is_failed_marker=True, attempt=attempt,
        )
        if cand and cand['state'] not in ('old-marker', 'incomplete', 'stale', 'unknown', 'non-terminal'):
            cand = dict(cand, state='failed')
            if failed_obs is None or (cand.get('attributed') and not failed_obs.get('attributed')):
                failed_obs = cand
                matched_failed_path = fp

    done_obs = None
    if len(sentinel_paths) == 1:
        done_obs = marker(
            done_path, job, running,
            allow_plain_text_sentinel=allow_plain_sentinel, is_failed_marker=False,
            attempt=attempt, default_succeeded_without_status=default_done_ok,
        )
    elif len(sentinel_paths) > 1:
        evals = [
            (dp, marker(
                dp, job, running,
                allow_plain_text_sentinel=allow_plain_sentinel, is_failed_marker=False,
                attempt=attempt, default_succeeded_without_status=default_done_ok,
            ))
            for dp in sentinel_paths
        ]
        failed_in_done = next((obs for _, obs in evals if obs and obs.get('state') == 'failed'), None)
        if failed_in_done is not None:
            done_obs = failed_in_done
        elif all(obs is not None and obs.get('state') == 'succeeded' for _, obs in evals):
            merged_result = {}
            merged_metrics = None
            for _, obs in evals:
                if isinstance(obs.get('result'), dict):
                    merged_result.update(obs['result'])
                m = obs.get('metrics')
                if m is not None:
                    if merged_metrics is None:
                        merged_metrics = dict(m) if isinstance(m, dict) else (list(m) if isinstance(m, list) else m)
                    elif isinstance(merged_metrics, dict) and isinstance(m, dict):
                        merged_metrics.update(m)
                    elif isinstance(merged_metrics, list) and isinstance(m, list):
                        merged_metrics.extend(m)
            done_obs = {
                'state': 'succeeded',
                'exit_code': next((obs.get('exit_code') for _, obs in evals if obs.get('exit_code') is not None), None),
                'result': merged_result,
                'metrics': merged_metrics,
                'attributed': any(obs.get('attributed') for _, obs in evals),
                'fingerprint': hashlib.sha256(
                    '|'.join(dp + '=' + str(obs.get('fingerprint') or '') for dp, obs in evals).encode()
                ).hexdigest(),
            }
        elif running:
            done_obs = {'state': 'running'}
        else:
            inc_obs = next((obs for _, obs in evals if obs and obs.get('state') in ('incomplete', 'non-terminal')), None)
            if inc_obs is not None:
                done_obs = inc_obs
            elif any(obs and obs.get('state') in ('stale', 'old-marker') for _, obs in evals) and not any(
                    obs and obs.get('state') == 'succeeded' for _, obs in evals):
                done_obs = next(obs for _, obs in evals if obs and obs.get('state') in ('stale', 'old-marker'))
            elif any(obs and obs.get('state') == 'succeeded' for _, obs in evals):
                done_obs = {
                    'state': 'ended' if attempt.get('pid') and not external else 'unknown',
                    'result': {
                        'missing_done_files': [dp for dp, obs in evals if not obs or obs.get('state') != 'succeeded'],
                        'completed_done_files': [dp for dp, obs in evals if obs and obs.get('state') == 'succeeded'],
                        'reason': 'incomplete_done_files_group',
                    },
                }
    elif done_path:
        done_obs = marker(
            done_path, job, running,
            allow_plain_text_sentinel=False, is_failed_marker=False, attempt=attempt,
        )

    observed = None
    if failed_obs and done_obs and done_obs.get('state') == 'succeeded':
        if done_obs.get('attributed') and not failed_obs.get('attributed'):
            observed = done_obs
        else:
            observed = failed_obs
            row['failed_file'] = matched_failed_path
    elif failed_obs:
        observed = failed_obs
        row['failed_file'] = matched_failed_path
    elif done_obs:
        observed = done_obs

    # Separate declared result_file must confirm scientific outcome; a DONE sentinel
    # cannot mask a missing, half-written, or explicitly failed result_file.
    if observed and observed.get('state') == 'succeeded' and result_path and result_path not in (sentinel_paths or [done_path]):
        res_obs = marker(
            result_path, job, running,
            allow_plain_text_sentinel=False, is_failed_marker=False,
            attempt=attempt, default_succeeded_without_status=True,
        )
        if res_obs is None:
            if running:
                observed = {'state': 'running'}
            else:
                observed = {
                    'state': 'ended' if attempt.get('pid') and not external else 'unknown',
                    'result': {
                        'missing_result_file': result_path,
                        'reason': 'declared_result_file_missing',
                        'done_sentinel': done_path,
                    },
                }
        elif res_obs.get('state') == 'succeeded':
            if not observed.get('metrics') and res_obs.get('metrics'):
                observed['metrics'] = res_obs['metrics']
            if isinstance(res_obs.get('result'), dict):
                merged_res = dict(res_obs['result'])
                if isinstance(observed.get('result'), dict):
                    merged_res.update(observed['result'])
                observed['result'] = merged_res
            observed['fingerprint'] = hashlib.sha256(
                (str(observed.get('fingerprint') or '') + ':' + str(res_obs.get('fingerprint') or '')).encode()
            ).hexdigest()
        elif res_obs.get('state') == 'failed':
            observed = dict(res_obs)
        else:
            if running:
                observed = {'state': 'running'}
            else:
                observed = dict(res_obs)

    harvested = False
    if not running:
        if job.get('harvested') is True:
            harvested = True
        elif raw_status in TERMINAL_REGISTRY_STATUSES and (
            _nonempty_harvest_val(job.get('harvest_summary'))
            or _nonempty_harvest_val(job.get('harvest_cycle'))
        ):
            harvested = True

    if harvested:
        if attempt.get('resumed') and job.get('harvested_attempt_pid') != attempt.get('pid'):
            harvested = False
        elif job.get('harvested_fingerprint') and observed and observed.get('fingerprint') and job.get('harvested_fingerprint') != observed.get('fingerprint'):
            harvested = False
        elif job.get('harvested_run_id') and str(job.get('harvested_run_id')) != str(job.get('run_id')):
            harvested = False
        elif observed and observed.get('state') == 'failed' and raw_status in ('succeeded', 'success', 'ok', 'complete', 'completed'):
            harvested = False

    if harvested:
        row['already_harvested'] = True

    if observed:
        state = observed['state']
        if state in ('old-marker', 'stale', 'incomplete', 'unknown', 'non-terminal') and running:
            state = 'running'
        elif state == 'old-marker':
            state = 'stale'
        elif state == 'incomplete':
            state = 'failed' if attempt.get('pid') and not external else 'unknown'
        elif state == 'non-terminal':
            state = 'failed' if attempt.get('pid') and not external else 'running'
        if harvested and state in ('unknown', 'stale', 'old-marker'):
            if raw_status in _lc.SUCCEEDED_MARKER_STATES:
                state = 'succeeded'
            elif raw_status in _lc.FAILED_MARKER_STATES:
                state = 'failed'
        row.update({k: v for k, v in observed.items() if k not in ('state', 'attributed')})
        row['status'] = state
    elif running:
        row['status'] = 'running'
    elif attempt.get('pid') and not external:
        row['status'] = 'ended'
    elif harvested and raw_status in _lc.SUCCEEDED_MARKER_STATES:
        row['status'] = 'succeeded'
    elif harvested and raw_status in _lc.FAILED_MARKER_STATES:
        row['status'] = 'failed'
    elif harvested and raw_status in ('timed_out', 'ended', 'stale'):
        row['status'] = raw_status
    elif external:
        row['status'] = 'unknown'
    else:
        row['status'] = 'running'

    started = attempt.get('started_epoch') if attempt.get('resumed') and attempt.get('started_epoch') else job.get('started_epoch')
    if row['status'] == 'running' and started and job.get('timeout_min'):
        try:
            if now - float(started) > float(job['timeout_min']) * 60:
                row['status'] = 'timed_out'
        except (ValueError, TypeError):
            pass
    if (row['status'] == 'running' and (not attempt.get('pid') or not attempt.get('pid_start'))
            and started and not job.get('timeout_min')):
        try:
            if now - float(started) >= float(os.environ.get('LEMVO_UNKNOWN_JOB_SEC', '900')):
                row['status'] = 'unknown'
                if not row.get('result'):
                    row['result'] = {'reason': 'no_observable_producer_or_result',
                                     'done_file': row['done_file']}
        except (ValueError, TypeError):
            pass
    return row


def event_key(row):
    value = {k: row.get(k) for k in ('run_id', 'name', 'pid', 'pid_start', 'done_file',
                                    'result_file', 'failed_file', 'status', 'fingerprint', 'external')}
    if row.get('done_files') is not None:
        value['done_files'] = row.get('done_files')
    if row.get('attempt_id') is not None:
        value['attempt_id'] = row.get('attempt_id')
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def publish(rows, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with locked(directory / '.events.lock'):
        for row in rows:
            if row['status'] == 'running' or row.get('already_harvested'):
                continue
            key = event_key(row)
            p = directory / ('job-event-' + key + '.json')
            if p.exists():
                continue
            rec = {k: row.get(k) for k in ('name', 'run_id', 'status', 'pid', 'pid_start',
                                          'done_file', 'result_file', 'failed_file', 'exit_code', 'external',
                                          'metrics', 'result')}
            if row.get('job_id') is not None:
                rec['job_id'] = row.get('job_id')
            if row.get('attempt_id') is not None:
                rec['attempt_id'] = row.get('attempt_id')
            rec.update(schema_version=3, schema='lemvo-job-receipt', event_key=key,
                       trigger='job-terminal', host=socket.gethostname(),
                       ended_epoch=time.time(), consumed=False,
                       interpretation='Execution observation only; preserve tested conditions and live jobs.')
            atomic(p, rec)
            history = directory.parent / '.lemvo-jobs-history.jsonl'
            with history.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                         'event': 'terminal', 'name': row.get('name'),
                                         'status': row['status'], 'run_id': row.get('run_id'),
                                         'job_id': row.get('job_id'),
                                         'pid': row.get('pid'), 'pid_start': row.get('pid_start'),
                                         'trigger': 'job-terminal', 'event_key': key}) + '\n')


def pending(directory):
    for p in Path(directory).glob('*.json'):
        r = load(p)
        if isinstance(r, dict) and not r.get('consumed', True):
            return True
    return False


def stamp_started(jobs_file):
    p = Path(jobs_file)
    if not p.exists():
        return False
    with locked(p.parent / '.jobs.lock'):
        jobs = load(p, None)
        if not isinstance(jobs, list):
            return False
        changed = False
        now = time.time()
        for j in jobs:
            if isinstance(j, dict) and not j.get('started_epoch'):
                j['started_epoch'] = now
                changed = True
        if changed:
            atomic(p, jobs)
        return changed


def sync_runtime_event_jobs(jobs_file, receipts_dir=None):
    """Merge unarchived entries from .runtime-events/jobs.json into .lemvo-jobs.json."""
    p = Path(jobs_file)
    if p.name != '.lemvo-jobs.json':
        return False
    root = p.resolve().parent
    rt_file = root / '.runtime-events' / 'jobs.json'
    if not rt_file.is_file():
        return False
    rt_jobs = load(rt_file, None)
    if not isinstance(rt_jobs, list) or not rt_jobs:
        return False
    with locked(root / '.jobs.lock'):
        if p.exists():
            cur = load(p, None)
            if cur is None:
                try:
                    if not p.read_text(encoding='utf-8').strip():
                        cur = []
                    else:
                        return False
                except OSError:
                    return False
            elif not isinstance(cur, list) or any(not isinstance(x, dict) for x in cur):
                return False
        else:
            cur = []

        receipted_ids = set()
        receipted_all_pids = set()
        receipted_anon_pids = set()
        def _record_receipt_identity(item):
            has_id = False
            for k in ('run_id', 'job_id', 'name'):
                v = item.get(k)
                if v:
                    receipted_ids.add(str(v))
                    has_id = True
            ip, ist = item.get('pid'), item.get('pid_start')
            if ip is not None and ist is not None:
                pair = (str(ip), str(ist))
                receipted_all_pids.add(pair)
                if not has_id:
                    receipted_anon_pids.add(pair)

        rdir = Path(receipts_dir) if receipts_dir else (root / '.lemvo-receipts')
        if rdir.is_dir():
            for rp in rdir.glob('*.json'):
                rec = load(rp, None)
                if isinstance(rec, dict):
                    _record_receipt_identity(rec)
        hist_path = root / '.lemvo-jobs-history.jsonl'
        if hist_path.is_file():
            try:
                for line in hist_path.read_text(encoding='utf-8', errors='replace').splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    if isinstance(item, dict):
                        _record_receipt_identity(item)
            except (OSError, ValueError):
                pass

        changed = False
        for rj in rt_jobs:
            if not isinstance(rj, dict):
                continue
            jid = rj.get('job_id')
            pid = rj.get('pid')
            pstart = rj.get('start')
            if not jid or not str(pid).isdigit() or not str(pstart).isdigit():
                continue
            jid_s = str(jid)
            src_path = str(rj.get('source_path') or '').replace('\\', '/')
            if jid_s.startswith('lemvo:') or src_path == '.lemvo-jobs.json' or src_path.endswith('/.lemvo-jobs.json'):
                continue
            pid_i = int(pid)
            pstart_s = str(pstart)
            idx = None
            for i, entry in enumerate(cur):
                e_ids = {str(entry.get(k)) for k in ('job_id', 'run_id', 'name') if entry.get(k)}
                if jid_s in e_ids:
                    idx = i
                    break
            if idx is None:
                for i, entry in enumerate(cur):
                    e_pid = entry.get('pid')
                    e_start = str(entry.get('pid_start') or entry.get('start') or '')
                    e_id = str(entry.get('job_id') or entry.get('run_id') or entry.get('name') or '')
                    if str(e_pid) == str(pid_i) and e_start == pstart_s:
                        is_anon_entry = (not e_id or entry.get('auto_adopted')
                                         or e_id.startswith(('auto-adopted-', 'visible-pid-')))
                        if is_anon_entry or jid_s.startswith('visible-pid-'):
                            idx = i
                            break
            if idx is not None:
                updated = _lc.apply_runtime_job_fields(dict(cur[idx]), rj, 'runtime-events-sync')
                if updated != cur[idx]:
                    cur[idx] = updated
                    changed = True
                continue
            if jid_s in receipted_ids:
                continue
            if jid_s.startswith(('visible-pid-', 'auto-adopted-')) and (str(pid_i), pstart_s) in receipted_all_pids:
                continue
            if (str(pid_i), pstart_s) in receipted_anon_pids:
                continue
            cur.append(_lc.apply_runtime_job_fields({}, rj, 'runtime-events-sync'))
            changed = True
        if changed:
            atomic(p, cur)
        return changed


def reconcile(jobs_file, states_file, receipts, stamp_started_flag=False):
    sync_runtime_event_jobs(jobs_file, receipts)
    if stamp_started_flag:
        stamp_started(jobs_file)
    p = Path(jobs_file)
    if p.exists():
        jobs = load(p, None)
        if jobs is None:
            try:
                if not p.read_text(encoding='utf-8').strip():
                    jobs = []
            except OSError:
                pass
        if jobs is None:
            time.sleep(.02)
            jobs = load(p, None)
        if not isinstance(jobs, list) or any(not isinstance(j, dict) for j in jobs):
            return 'CORRUPT'
    else:
        jobs = []
    rows = [classify(j) for j in jobs]
    root = p.resolve().parent
    now_ts = time.time()
    hist_path = Path(receipts).parent / '.lemvo-jobs-progress-history.json'
    raw_hist = load(hist_path, {})
    prog_hist = dict(raw_hist) if isinstance(raw_hist, dict) else {}
    hist_before = json.dumps(prog_hist, sort_keys=True)
    for job, row in zip(jobs, rows):
        attempt = active_attempt(job)
        ms_items, unstarted, ms_meta = extract_milestones(job, attempt, root, all_jobs=jobs)
        if ms_items:
            row['_extracted_milestones'] = ms_items
        prog = _extract_job_progress(job, attempt, root, ms_meta, unstarted, now_ts, progress_history=prog_hist)
        if prog is not None:
            row['progress'] = prog
    if prog_hist and json.dumps(prog_hist, sort_keys=True) != hist_before:
        Path(receipts).mkdir(parents=True, exist_ok=True)
        with locked(Path(receipts) / '.events.lock'):
            atomic(hist_path, prog_hist)
    public_rows = [{k: v for k, v in r.items() if k != '_extracted_milestones'} for r in rows]
    atomic(states_file, public_rows)
    publish(public_rows, receipts)
    publish_milestones(jobs, rows, receipts, root)
    publish_telemetry_advisories(jobs, public_rows, receipts, root)
    active = [r['name'] or '?' for r in public_rows
              if r['status'] == 'running' or r.get('producer_alive')]
    if active:
        return 'EVENTS' if pending(receipts) else 'PENDING ' + ','.join(active)
    if not public_rows and pending(receipts):
        return 'EVENTS'
    if any(r['status'] == 'timed_out' for r in public_rows):
        return 'TIMEOUT'
    if any(r['status'] in ('ended', 'failed', 'stale', 'unknown') for r in public_rows):
        return 'ENDED'
    return 'DONE'


def reconcile_non_terminal_job_list(jobs, states_file, receipts, root=None, write_states=True):
    """Publish milestone/advisory receipts from an in-memory job list without mutating .lemvo-jobs.json."""
    if not isinstance(jobs, list) or not jobs:
        return 0
    jobs = [j for j in jobs if isinstance(j, dict)]
    if not jobs:
        return 0
    rows = [classify(j) for j in jobs]
    root_p = Path(root).resolve() if root is not None else Path(states_file).resolve().parent
    now_ts = time.time()
    hist_path = Path(receipts).parent / '.lemvo-jobs-progress-history.json'
    raw_hist = load(hist_path, {})
    prog_hist = dict(raw_hist) if isinstance(raw_hist, dict) else {}
    hist_before = json.dumps(prog_hist, sort_keys=True)
    for job, row in zip(jobs, rows):
        attempt = active_attempt(job)
        ms_items, unstarted, ms_meta = extract_milestones(job, attempt, root_p, all_jobs=jobs)
        if ms_items:
            row['_extracted_milestones'] = ms_items
        prog = _extract_job_progress(job, attempt, root_p, ms_meta, unstarted, now_ts, progress_history=prog_hist)
        if prog is not None:
            row['progress'] = prog
    if prog_hist and json.dumps(prog_hist, sort_keys=True) != hist_before:
        Path(receipts).mkdir(parents=True, exist_ok=True)
        with locked(Path(receipts) / '.events.lock'):
            atomic(hist_path, prog_hist)
    public_rows = [{k: v for k, v in r.items() if k != '_extracted_milestones'} for r in rows]
    if write_states and states_file is not None:
        atomic(states_file, public_rows)
    emitted = publish_milestones(jobs, rows, receipts, root_p)
    emitted += publish_telemetry_advisories(jobs, public_rows, receipts, root_p)
    return emitted


def reconcile_non_terminal_events(jobs_file, states_file, receipts):
    """Publish milestone/advisory receipts from live registered jobs without mutating .lemvo-jobs.json."""
    p = Path(jobs_file)
    if not p.is_file():
        return 0
    jobs = load(p, None)
    if not isinstance(jobs, list) or any(not isinstance(j, dict) for j in jobs):
        return 0
    return reconcile_non_terminal_job_list(jobs, states_file, receipts, root=p.resolve().parent, write_states=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')
    p = sub.add_parser('reconcile')
    p.add_argument('--stamp-started', action='store_true')
    p.add_argument('jobs')
    p.add_argument('states')
    p.add_argument('receipts')
    p = sub.add_parser('publish')
    p.add_argument('states')
    p.add_argument('receipts')
    p = sub.add_parser('stamp-started')
    p.add_argument('jobs')
    p = sub.add_parser('emit-milestone')
    p.add_argument('--file', required=True)
    p.add_argument('--milestone-id', required=True)
    p.add_argument('--attempt')
    p.add_argument('--status', default='completed', choices=('completed', 'failed', 'retracted'))
    p.add_argument('--result-path')
    p.add_argument('--condition')
    p.add_argument('--metrics-json')
    p.add_argument('--retracted', action='store_true')
    p.add_argument('--unstarted-json')
    p.add_argument('--run-id')
    args = parser.parse_args()
    if args.command == 'reconcile':
        print(reconcile(args.jobs, args.states, args.receipts, stamp_started_flag=args.stamp_started))
    elif args.command == 'publish':
        rows = load(args.states, [])
        publish(rows if isinstance(rows, list) else [], args.receipts)
    elif args.command == 'stamp-started':
        stamp_started(args.jobs)
    elif args.command == 'emit-milestone':
        doc = emit_milestone(
            args.file, args.milestone_id, attempt=args.attempt, status=args.status,
            result_path=args.result_path, condition=args.condition,
            metrics_json=args.metrics_json, retracted=bool(args.retracted),
            unstarted_json=args.unstarted_json, run_id=args.run_id,
        )
        print(json.dumps(doc, ensure_ascii=False))
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
