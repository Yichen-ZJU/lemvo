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
import subprocess
import sys
import tempfile
import time

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_ev = _lc.load_sibling(__file__, 'research-evidence.py')
_delivery = _lc.load_sibling(__file__, 'job-delivery.py')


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
# Results and milestone observations carry the same explicit comparison context.
# Keep metrics in the existing sibling field and never copy an entire launcher.
_EVAL_KEYS = tuple(k for axis in _ev.AXES for k in axis) + (
    'n', 'n_samples', 'sample_count', 'sample_range', 'eval_seed', 'higher_is_better',
    'eval_protocol', 'eval_budget', 'training_budget', 'label_access', 'eval_contract',
    'metric_name', 'direction', 'units', 'split', 'seed')
_OBSERVATION_KEYS = _EVAL_KEYS + _lc.JOB_BINDING_KEYS + (
    'observation_uid', 'exp_id', 'experiment_id', 'direction_id', 'role', 'arm_role',
    'comparator', 'reference_exp_id', 'baseline_metric', 'checkpoint', 'checkpoint_id',
    'eval_settings', 'retracts', 'replaces') + tuple(
        prefix + suffix for prefix in ('baseline_', 'comparator_') for suffix in (
            'exp_id', 'run_id', 'run_uid', 'attempt_uid', 'observation_uid', 'arm_id', 'revision'))
# Extra context that the v3 terminal result whitelist omitted. Never project
# away retractions, actual revisions, or any fields available to the old reader.
_NEW_CONTEXT_KEYS = frozenset(_OBSERVATION_KEYS + ('effective_config',)) - frozenset((
    'exp_id', 'direction_id', 'dataset', 'metric_name', 'direction', 'baseline_metric',
    'split', 'seed', 'eval_contract', 'checkpoint', 'checkpoint_id', 'eval_version',
    'sample_range', 'sample_count', 'eval_settings', 'units', 'unit', 'retracts', 'replaces'))
_SENTINEL_META_KEYS = frozenset((
    'metric_directions',
    'run_id', 'job_id', 'status', 'state', 'exit_code', 'pid', 'pid_start', 'attempt_id',
    'resume_pid', 'resume_pid_start', 'resume_attempt_id',
    'settings', 'split', 'comparison', 'evidence_scope', 'seed', 'eval_contract',
    'attempt_uid', 'run_uid', 'arm_id',
)) | frozenset(_OBSERVATION_KEYS + _lc.JOB_ROUTING_KEYS)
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


INLINE_RESULT_LIMIT = 262144
LARGE_RESULT_PARSE_LIMIT = 16 * 1024 * 1024
MAX_SUMMARY_METRIC_KEYS = 32
MAX_COMPACT_TOP_KEYS = 40
MAX_COMPACT_JSON_BYTES = 8192
_BULKY_RESULT_KEYS = frozenset((
    'predictions', 'per_sample', 'samples', 'outputs', 'responses',
    'records', 'rows', 'items', 'trajectories', 'generations', 'traces',
    'vstar_preds', 'cvbench_preds', 'preds',
))
_PRIORITY_METRIC_HINTS = (
    'acc', 'accuracy', 'score', 'loss', 'f1', 'em', 'exact_match', 'primary',
    'mean', 'std', 'median', 'reward', 'pass', 'chair', 'bleu', 'rouge',
    'auc', 'mse', 'mae', 'rmse', 'ppl', 'perplexity', 'latency', 'throughput',
    'cvbench', 'vstar', 'blink', 'pope', 'mme', 'delta', 'ci', 'recall', 'precision',
)
_IDENTITY_AND_STATUS_KEYS = (
    'run_id', 'job_id', 'attempt_id', 'resume_attempt_id', 'attempt_uid',
    'pid', 'resume_pid', 'pid_start', 'resume_pid_start', 'status', 'state',
    'exit_code', 'retracted', 'invalidated', 'evaluation_pending', 'reason',
    'effective_config', 'resolved_config', 'observed_config', 'requested_config',
    'planned_config', 'comparison', 'evidence_scope', 'settings', 'metric',
    'value', 'revision', 'seed', 'exp_id', 'family_id', 'direction_id',
)


def _is_non_finite(val):
    return isinstance(val, float) and (math.isnan(val) or math.isinf(val))


def _find_non_finite(obj, prefix='', out=None, limit=8, budget=None):
    if out is None:
        out = []
    if budget is None:
        budget = [4096]
    if len(out) >= limit or budget[0] <= 0:
        return out
    budget[0] -= 1
    if _is_non_finite(obj):
        out.append(prefix or 'value')
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if len(out) >= limit or budget[0] <= 0:
                break
            kp = ('%s.%s' % (prefix, k)) if prefix else str(k)
            if _is_non_finite(v):
                out.append(kp)
            elif isinstance(v, (dict, list)):
                _find_non_finite(v, kp, out, limit, budget)
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            if len(out) >= limit or budget[0] <= 0:
                break
            kp = '%s[%d]' % (prefix, idx) if prefix else '[%d]' % idx
            if _is_non_finite(v):
                out.append(kp)
            elif isinstance(v, (dict, list)):
                _find_non_finite(v, kp, out, limit, budget)
    return out


def _is_priority_metric_key(name):
    low = str(name or '').lower()
    return any(h in low for h in _PRIORITY_METRIC_HINTS)


def _trim_utf8_text(s, max_bytes=240):
    raw = str(s)
    if len(raw.encode('utf-8')) <= max_bytes:
        return raw
    budget = max(16, int(max_bytes) - 3)
    out = []
    used = 0
    for ch in raw:
        cb = len(ch.encode('utf-8'))
        if used + cb > budget:
            break
        out.append(ch)
        used += cb
    return ''.join(out) + '...'


def seed_record_issue(obj):
    """Shared exclusions for batch production and offline aggregation of seed results."""
    if not isinstance(obj, dict):
        return 'non_dict_record'
    if obj.get('is_error') is True or _ev.invalid(obj):
        return 'invalidated'
    if _ev.pending(obj):
        return 'evaluation_pending'
    state = str(obj.get('status') or obj.get('state') or '').strip().lower().replace('-', '_')
    if state in _lc.FAILED_MARKER_STATES or state in (
            'missing_evidence', 'missing_metric', 'invalid_evidence', 'seed_mismatch', 'identity_mismatch'):
        return 'status_' + state
    if state in _NON_TERMINAL_JSON_STATUSES or state in (
            'launching', 'incomplete', 'partial', 'non_terminal', 'evaluation_pending'):
        return 'evaluation_pending'
    return None


def _seed_output_issue(obj, requested_seed=None, expected_run_id=None, safe_name=None, expected_attempt_id=None):
    """Validate only explicit producer metadata. Older files may omit it."""
    issue = seed_record_issue(obj)
    if issue:
        return 'non_terminal' if issue == 'evaluation_pending' else 'failed'
    if requested_seed is not None:
        raw_seed = obj.get('seed') if obj.get('seed') is not None else obj.get('eval_seed')
        if raw_seed is not None:
            cs_out = _ev.canonical_seed(raw_seed)
            cs_req = _ev.canonical_seed(requested_seed)
            if cs_out is None or cs_req is None or cs_out != cs_req:
                return 'seed_mismatch'
    if expected_attempt_id is not None:
        raw_aid = obj.get('attempt_id') if obj.get('attempt_id') is not None else obj.get('resume_attempt_id')
        if raw_aid is not None and str(raw_aid).strip() != '' and str(raw_aid).strip() != str(expected_attempt_id).strip():
            return 'identity_mismatch'
    if expected_run_id is not None:
        raw_rid = obj.get('run_id')
        if raw_rid is not None and str(raw_rid).strip() != '':
            allowed_rids = {str(expected_run_id).strip()}
            if safe_name:
                allowed_rids.add(str(safe_name).strip())
            if str(raw_rid).strip() not in allowed_rids:
                return 'identity_mismatch'
    return None


def _compact_metric_dict(d, container_name, max_keys=MAX_SUMMARY_METRIC_KEYS, preserve_keys=None):
    """Bound a metric dict to at most max_keys finite entries while scanning for non-finite values."""
    bad_nf = []
    scan_limit = 50000
    for idx, (mk, mv) in enumerate(d.items()):
        if idx >= scan_limit:
            break
        if _is_non_finite(mv):
            if len(bad_nf) < 8:
                bad_nf.append('%s.%s' % (container_name, mk))
        elif isinstance(mv, (dict, list)) and len(bad_nf) < 8:
            _find_non_finite(mv, '%s.%s' % (container_name, mk), bad_nf, limit=8, budget=[256])

    preserve_set = {str(k) for k in (preserve_keys or ()) if k}
    keys = list(d.keys())
    if len(keys) > max_keys:
        pinned = [k for k in keys if str(k) in preserve_set]
        prio = [k for k in keys if str(k) not in preserve_set and _is_priority_metric_key(k)]
        rest = [k for k in keys if str(k) not in preserve_set and not _is_priority_metric_key(k)]
        chosen_keys = (pinned + prio + rest)[:max_keys]
    else:
        pinned = [k for k in keys if str(k) in preserve_set]
        other = [k for k in keys if str(k) not in preserve_set]
        chosen_keys = pinned + other

    sub = {}
    sub_omitted = []
    for mk in chosen_keys:
        mv = d.get(mk)
        if _is_non_finite(mv):
            if len(bad_nf) < 8 and ('%s.%s' % (container_name, mk)) not in bad_nf:
                bad_nf.append('%s.%s' % (container_name, mk))
            continue
        if isinstance(mv, (int, float, bool)) or mv is None:
            sub[mk] = mv
        elif isinstance(mv, str):
            sub[mk] = _trim_utf8_text(mv, 240)
        else:
            try:
                enc = json.dumps(mv, ensure_ascii=False, allow_nan=False).encode('utf-8')
            except (TypeError, ValueError):
                enc = b''
            if enc and len(enc) <= 1024:
                sub[mk] = mv
            else:
                sub_omitted.append(str(mk))
    dropped_count = max(0, len(keys) - len(chosen_keys))
    return sub, sub_omitted, dropped_count, bad_nf


def _compact_large_result_obj(obj, path_str, size_bytes, preserve_metric_keys=None):
    """Keep identity, status, exit_code, config, and strictly bounded finite metrics."""
    out = {}
    omitted = []
    bad_nf = []
    total_dropped_metric_keys = 0
    preserve_set = {str(k) for k in (preserve_metric_keys or ()) if k}
    ordered_keys = [k for k in _IDENTITY_AND_STATUS_KEYS if k in obj]
    seen_ordered = set(ordered_keys)
    for k in ('metrics', 'summary', 'scores', 'results', 'result'):
        if k in obj and k not in seen_ordered:
            ordered_keys.append(k)
            seen_ordered.add(k)
    for k in obj.keys():
        if k not in seen_ordered:
            ordered_keys.append(k)
            seen_ordered.add(k)

    extra_top_kept = 0
    for k in ordered_keys:
        v = obj[k]
        ks = str(k)
        if ks in ('metrics', 'summary', 'scores', 'results') and isinstance(v, dict):
            sub, sub_omitted, dropped_cnt, sub_nf = _compact_metric_dict(
                v, ks, MAX_SUMMARY_METRIC_KEYS, preserve_keys=preserve_set,
            )
            bad_nf.extend(x for x in sub_nf if x not in bad_nf)
            if sub:
                out[ks] = sub
            if dropped_cnt > 0:
                total_dropped_metric_keys += dropped_cnt
                omitted.append('%s(+%d keys)' % (ks, dropped_cnt))
            if sub_omitted:
                omitted.append('%s.%s' % (ks, ','.join(sub_omitted[:4])))
            continue
        if ks.lower() in _BULKY_RESULT_KEYS and isinstance(v, (list, dict)):
            omitted.append(ks)
            if isinstance(v, list):
                out.setdefault('record_counts', {})[ks] = len(v)
            continue
        if _is_non_finite(v):
            if len(bad_nf) < 8 and ks not in bad_nf:
                bad_nf.append(ks)
            continue
        is_protected = ks in _IDENTITY_AND_STATUS_KEYS
        if not is_protected and extra_top_kept >= MAX_COMPACT_TOP_KEYS:
            omitted.append(ks)
            continue
        if isinstance(v, (int, float, bool)) or v is None:
            out[ks] = v
            if not is_protected:
                extra_top_kept += 1
            continue
        if isinstance(v, str):
            out[ks] = _trim_utf8_text(v, 512)
            if not is_protected:
                extra_top_kept += 1
            continue
        if isinstance(v, (dict, list)) and ks in ('result', 'effective_config', 'resolved_config', 'observed_config', 'comparison', 'evidence_scope', 'settings'):
            _find_non_finite(v, ks, bad_nf, limit=8, budget=[256])
        try:
            enc = json.dumps(v, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError):
            enc = b''
        if enc and len(enc) <= 2048:
            out[ks] = v
            if not is_protected:
                extra_top_kept += 1
        else:
            omitted.append(ks)

    out['result_size_bytes'] = int(size_bytes)
    out['result_summary_mode'] = 'bounded-large-json'
    if path_str:
        out['source_result_file'] = str(path_str)
    if total_dropped_metric_keys > 0:
        out['omitted_metric_keys_count'] = int(total_dropped_metric_keys)
    if omitted:
        out['omitted_large_fields'] = omitted[:12]
    if bad_nf:
        out['non_finite_fields'] = bad_nf[:8]

    # Enforce strict serialized UTF-8 byte ceiling even for multi-byte CJK or long key names.
    def _serialized_len(doc):
        try:
            return len(json.dumps(doc, ensure_ascii=False, allow_nan=False).encode('utf-8'))
        except (TypeError, ValueError):
            return MAX_COMPACT_JSON_BYTES + 1

    keep_core = set(_IDENTITY_AND_STATUS_KEYS) | {
        'metrics', 'summary', 'scores', 'results', 'result_size_bytes',
        'result_summary_mode', 'source_result_file', 'omitted_metric_keys_count',
        'omitted_large_fields', 'record_counts', 'non_finite_fields',
    }
    if _serialized_len(out) > MAX_COMPACT_JSON_BYTES:
        for k in list(out.keys()):
            if k not in keep_core:
                out.pop(k, None)
                if _serialized_len(out) <= MAX_COMPACT_JSON_BYTES:
                    break
    if _serialized_len(out) > MAX_COMPACT_JSON_BYTES:
        # First prefer keeping numeric/pinned entries over long string values inside metric dicts.
        for container_k in ('results', 'scores', 'summary', 'metrics'):
            sub = out.get(container_k)
            if not isinstance(sub, dict):
                continue
            shrunk = {}
            for mk, mv in sub.items():
                shrunk[mk] = _trim_utf8_text(mv, 96) if isinstance(mv, str) else mv
            out[container_k] = shrunk
            if _serialized_len(out) <= MAX_COMPACT_JSON_BYTES:
                break
    for cap in (12, 8, 4, 2, 1):
        if _serialized_len(out) <= MAX_COMPACT_JSON_BYTES:
            break
        for container_k in ('results', 'scores', 'summary', 'metrics'):
            sub = out.get(container_k)
            if isinstance(sub, dict) and len(sub) > cap:
                # Prefer pinned keys and finite numeric scalars ahead of prose strings.
                ordered_items = sorted(
                    sub.items(),
                    key=lambda kv: (
                        0 if str(kv[0]) in preserve_set else 1,
                        0 if isinstance(kv[1], (int, float)) and not isinstance(kv[1], bool) else 1,
                        0 if _is_priority_metric_key(kv[0]) else 1,
                    ),
                )
                kept = dict(ordered_items[:cap])
                extra_trimmed = len(sub) - len(kept)
                out[container_k] = kept
                out['omitted_metric_keys_count'] = int(out.get('omitted_metric_keys_count') or 0) + extra_trimmed
                if _serialized_len(out) <= MAX_COMPACT_JSON_BYTES:
                    break
    return out


def _metric_hints(obj):
    # Presentation metadata, not a new result or a new wake signal.
    raw = _ev.field(obj, 'metric_directions') if isinstance(obj, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in list(raw.items())[:MAX_SUMMARY_METRIC_KEYS]
            if isinstance(k, str) and len(k) <= 128 and v in ('minimize', 'maximize')}


def _extract_metrics_payload(obj):
    if not isinstance(obj, dict):
        return None
    m = obj.get('metrics')
    if isinstance(m, (dict, list)) and m:
        return m
    r = obj.get('result')
    if isinstance(r, dict) and r:
        return r
    skip = set(_SENTINEL_META_KEYS) | {
        'result_size_bytes', 'result_summary_mode', 'omitted_large_fields',
        'omitted_metric_keys_count', 'record_counts', 'source_result_file', 'non_finite_fields',
    }
    extra = {k: v for k, v in obj.items() if k not in skip}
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
            tol = 0.0 if attempt.get('resumed') or job.get('_reused_output') else 1.0
            if stat.st_mtime < started - tol:
                return {'state': 'old-marker'}
        raw_bytes = None
        if stat.st_size > 0:
            if stat.st_size <= INLINE_RESULT_LIMIT:
                with p.open(encoding='utf-8', errors='replace') as stream:
                    raw = stream.read(INLINE_RESULT_LIMIT + 1)
            elif expect_json and stat.st_size <= LARGE_RESULT_PARSE_LIMIT:
                raw_bytes = p.read_bytes()
                raw = raw_bytes.decode('utf-8', errors='replace')
            else:
                with p.open(encoding='utf-8', errors='replace') as stream:
                    raw = stream.read(INLINE_RESULT_LIMIT + 1)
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
    large_json_fp = None
    if stat.st_size > LARGE_RESULT_PARSE_LIMIT or (not expect_json and len(raw) > INLINE_RESULT_LIMIT):
        return {'state': 'oversized-unparsed', 'result': {
            'unparsed_result': str(p),
            'result_size_bytes': int(stat.st_size),
            'reason': 'result-size-bound',
            'evidence_pending_parse': True,
        }}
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
        if isinstance(obj, list) and not allow_plain_text_sentinel:
            # Verify all parsed array items do not carry explicit stale provenance.
            rid_arr = job.get('run_id')
            auto_arr = (rid_arr == job.get('job_id') and str(rid_arr).startswith(_lc.AUTO_JOB_ID_PREFIXES)
                        and job.get('source') in ('event-wait', 'runtime-events-sync')
                        and job.get('auto_job_id') is not False)
            for idx, elem in enumerate(obj):
                if not isinstance(elem, dict):
                    continue
                if rid_arr and not auto_arr and elem.get('run_id') and str(rid_arr) != str(elem['run_id']):
                    return {'state': 'stale', 'result': {
                        'run_id': elem.get('run_id'),
                        'array_index': idx,
                        'reason': 'array_item_run_id_mismatch',
                        'evidence_conflict': True,
                    }}
                for bk in _lc.JOB_BINDING_KEYS:
                    exp_b = job.get('resume_attempt_uid') if bk == 'attempt_uid' and attempt.get('resumed') else job.get(bk)
                    if exp_b is not None and elem.get(bk) is not None and str(exp_b) != str(elem[bk]):
                        return {'state': 'stale', 'result': {
                            bk: elem[bk],
                            'array_index': idx,
                            'reason': 'array_item_binding_mismatch',
                            'evidence_conflict': True,
                        }}
                e_aid = elem.get('attempt_id') if elem.get('attempt_id') is not None else elem.get('resume_attempt_id')
                if e_aid is not None and attempt.get('attempt_id') is not None and str(e_aid) != str(attempt['attempt_id']):
                    return {'state': 'stale', 'result': {
                        'attempt_id': e_aid,
                        'array_index': idx,
                        'reason': 'array_item_attempt_mismatch',
                        'evidence_conflict': True,
                    }}
                e_ps = elem.get('pid_start') if elem.get('pid_start') is not None else elem.get('resume_pid_start')
                if e_ps is not None and attempt.get('pid_start') is not None and str(e_ps) != str(attempt['pid_start']):
                    return {'state': 'stale', 'result': {
                        'pid_start': e_ps,
                        'array_index': idx,
                        'reason': 'array_item_pid_start_mismatch',
                        'evidence_conflict': True,
                    }}
                e_pid = elem.get('pid') if elem.get('pid') is not None else elem.get('resume_pid')
                if e_pid is not None and attempt.get('pid') is not None and str(e_pid) != str(attempt['pid']):
                    return {'state': 'stale', 'result': {
                        'pid': e_pid,
                        'array_index': idx,
                        'reason': 'array_item_pid_mismatch',
                        'evidence_conflict': True,
                    }}
            fp_src = raw_bytes if raw_bytes is not None else raw.encode('utf-8', errors='replace')
            return {'state': 'valid-non-dict', 'result': {
                'result_file': str(p),
                'result_size_bytes': int(stat.st_size),
                'record_count': len(obj),
                'result_summary_mode': 'valid-json-array',
                'metrics_pending_parse': True,
            }, 'attributed': False, 'fingerprint': hashlib.sha256(fp_src).hexdigest()}
        return {'state': 'incomplete', 'result': {'unparsed_result': str(p)}}
    # Check the original object before compaction drops non-measurement fields.
    candidate = 'delivery_uid' in obj or _delivery.candidate_only(obj)
    needs_compact = (raw_bytes is not None) or (stat.st_size > MAX_COMPACT_JSON_BYTES)
    if not needs_compact:
        for ck in ('metrics', 'summary', 'scores', 'results'):
            cv = obj.get(ck)
            if isinstance(cv, dict):
                if len(cv) > MAX_SUMMARY_METRIC_KEYS:
                    needs_compact = True
                    break
                if any(isinstance(mv, (list, dict)) for mv in cv.values()):
                    try:
                        if len(json.dumps(cv, ensure_ascii=False, allow_nan=False).encode('utf-8')) > 2048:
                            needs_compact = True
                            break
                    except (TypeError, ValueError):
                        needs_compact = True
                        break
    if needs_compact:
        fp_raw = raw_bytes if raw_bytes is not None else raw.encode('utf-8', errors='replace')
        large_json_fp = hashlib.sha256(fp_raw).hexdigest()
        obj = _compact_large_result_obj(obj, str(p), stat.st_size)

    rid = job.get('run_id')
    if (job.get('_reused_output') and obj.get('job_id') and
            str(obj['job_id']) != str(job.get('job_id'))):
        return {'state': 'stale', 'result': {'job_id': obj['job_id']}}
    # Automatic registry labels describe the process, not the producer's run.
    # Still verify all supplied attempt, pid, start and binding fields below.
    auto_label = (rid == job.get('job_id') and str(rid).startswith(_lc.AUTO_JOB_ID_PREFIXES)
                  and job.get('source') in ('event-wait', 'runtime-events-sync')
                  and job.get('auto_job_id') is not False)
    if rid and not auto_label and obj.get('run_id') and str(rid) != str(obj['run_id']):
        return {'state': 'stale', 'result': {'run_id': obj.get('run_id'),
                                            'status': obj.get('status')}}
    for k in _lc.JOB_BINDING_KEYS:
        expected = job.get('resume_attempt_uid') if k == 'attempt_uid' and attempt.get('resumed') else job.get(k)
        if expected is not None and obj.get(k) is not None and str(expected) != str(obj[k]):
            return {'state': 'stale', 'result': {k: obj[k], 'status': obj.get('status')}}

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
    if candidate:
        return {'state': 'pending_commit'}

    if 'expected_children' in job and 'rc' in obj:
        # A process wrapper may use rc instead of exit_code. Neither can
        # override a non-zero or malformed return code from the same wrapper.
        obj = dict(obj, exit_code=_batch_code(obj))
        default_succeeded_without_status = True
    code = obj.get('exit_code')
    is_int_code = isinstance(code, int) and not isinstance(code, bool)
    metrics_payload = _extract_metrics_payload(obj)
    non_finite_fields = list(obj.get('non_finite_fields') or ())
    if metrics_payload is not None:
        for nf in _find_non_finite(metrics_payload, 'metrics'):
            if nf not in non_finite_fields:
                non_finite_fields.append(nf)
    for sk in ('metric', 'value'):
        if _is_non_finite(obj.get(sk)) and sk not in non_finite_fields:
            non_finite_fields.append(sk)
    state = _lc.classify_marker_json(
        obj,
        expected_run_id=None,
        expected_pid=None,
        expected_start=None,
        expected_attempt_id=None,
        is_failed_marker=is_failed_marker,
        default_succeeded_without_status=default_succeeded_without_status,
        has_metrics_payload=bool(metrics_payload) and not non_finite_fields,
    )

    result = {k: obj[k] for k in _OBSERVATION_KEYS + _lc.JOB_ROUTING_KEYS + (
        'run_id', 'job_id', 'status', 'state', 'exit_code', 'settings',
        'comparison', 'evidence_scope', 'metric', 'value', 'revision', 'retracted', 'invalidated',
        'result_size_bytes', 'result_summary_mode', 'omitted_large_fields',
        'omitted_metric_keys_count', 'record_counts', 'source_result_file', 'non_finite_fields')
              if k in obj and not _is_non_finite(obj[k])}
    hints = _metric_hints(obj)
    if hints:
        result['metric_directions'] = hints
    if non_finite_fields:
        state = 'failed'
        result['invalidated'] = True
        result['reason'] = 'non_finite_metric'
        result['non_finite_fields'] = non_finite_fields[:8]
        metrics_payload = {}
    # A completed producer can still report a pending or invalid evaluation.
    # Preserve that distinction without copying arbitrary verdict prose.
    if state == 'succeeded':
        if _ev.pending(obj):
            result['evaluation_pending'] = True
        if _ev.invalid(obj):
            result['invalidated'] = True
    if (obj.get('retracted') is True or obj.get('invalidated') is True or
            str(obj.get('status') or obj.get('state') or '').lower() in ('retracted', 'invalidated', 'withdrawn')):
        state = 'failed'
        result['retracted'] = True
        metrics_payload = {}
    effective = _ev.field(obj, 'effective_config', 'resolved_config', 'observed_config')
    if isinstance(effective, dict):
        result['config_sha256'] = _ev.digest(effective)
        scope = {k: effective[k] for k in _EVAL_KEYS if k in effective}
        if scope:
            result['effective_config'] = scope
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
    if large_json_fp:
        fp_hex = large_json_fp
    else:
        try:
            fp_hex = hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        except ValueError:
            fp_hex = hashlib.sha256(raw.encode('utf-8', errors='replace')).hexdigest()
    return {
        'state': state,
        'exit_code': code if is_int_code else None,
        'result': result,
        'metrics': metrics_payload,
        'attributed': _explicit_attempt_match(obj, attempt) or bool(job.get('_reused_output') and (
            obj.get('job_id') or (obj.get('attempt_uid') and obj['attempt_uid'] == job.get('attempt_uid')))),
        'fingerprint': fp_hex,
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

    if any('delivery_uid' in item or _delivery.candidate_only(item)
           for item in (src_dict, res_obj) if isinstance(item, dict)):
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
        for key in _OBSERVATION_KEYS + ('effective_config', 'metric', 'value'):
            if key in source:
                facts[key] = source[key]
    if facts:
        fp_payload.update(facts)
    fp = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ).hexdigest()
    out = {'milestone_id': mid, 'status': status, 'retracted': retracted, 'fingerprint': fp}
    out.update(facts)
    hints = _metric_hints(res_obj) or _metric_hints(src_dict)
    if hints:
        out['metric_directions'] = hints
    for src in (src_dict, res_obj or {}):
        out.update({k: src[k] for k in _lc.JOB_ROUTING_KEYS if src.get(k) is not None})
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
            if _delivery.candidate_only(doc) or not _container_matches_job(doc, job, attempt):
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


def _legacy_milestone_digest(m):
    # Only used while reading a pre-upgrade entry in the existing state file.
    fields = {k: m.get(k) for k in ('milestone_id', 'attempt', 'status', 'retracted',
                                     'result_path', 'condition', 'split', 'metrics')}
    fields.update({k: m[k] for k in ('effective_config', 'arm_id', 'regime', 'protocol_id',
                                      'role', 'n_examples', 'dataset', 'checkpoint',
                                      'sample_fingerprint') if k in m})
    return _ev.digest(fields)


def publish_milestones(jobs, rows, directory, root):
    """Emit coalesced, deduplicated, restart-safe milestone receipts for logical arm completions/retractions."""
    directory = Path(directory)
    root = Path(root)
    pending_jobs = []
    for job, row in zip(jobs, rows):
        if row.get('already_harvested'):
            continue
        ms_items = [m for m in row.get('_extracted_milestones') or () if not _delivery.candidate_only(m)]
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
                if (prev_fp and _ev.obj(raw_prev).get('schema_version') != 4
                        and not m.get('retracts') and not m.get('replaces')
                        and (prev_fp == fp or prev_fp == _legacy_milestone_digest(m))):
                    seen[mid] = {'fp': fp, 'rev': prev_rev, 'schema_version': 4}
                    changed = True
                    continue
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
                    'schema_version': 4,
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
                rec.update({k: row[k] for k in _lc.JOB_BINDING_KEYS + _lc.JOB_ROUTING_KEYS
                            if row.get(k) is not None})
                # A batch may contain several independent branches. Promote a
                # link only if every child declares it and they agree.
                for k in _lc.JOB_ROUTING_KEYS:
                    if k not in rec and delta[0].get(k) is not None and all(
                            d.get(k) == delta[0][k] for d in delta):
                        rec[k] = delta[0][k]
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
                seen[d['milestone_id']] = {'fp': d['fingerprint'], 'rev': int(d.get('revision') or 1),
                                           'schema_version': 4}
            changed = True
        if changed:
            atomic(state_path, state)
    return emitted


def _quick_logged_keys_for_audit(root):
    keys = set()
    root = Path(root)

    def records():
        yield from _delivery.committed_rows(root)
        try:
            with (root / 'logs' / 'experiments.jsonl').open(encoding='utf-8', errors='replace') as stream:
                for line in stream:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and 'delivery_uid' not in rec and not _delivery.candidate_only(rec):
                        yield rec
        except OSError:
            pass

    for rec in records():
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


def _output_slot(job):
    """Only compare registered producers with identical complete output bindings."""
    if not job.get('registered_at') or job.get('external_coordinator') or job.get('resume_pid'):
        return None
    paths = (_collect_paths(job, 'done_files', SENTINEL_KEYS) +
             _collect_paths(job, 'result_files', RESULT_KEYS))
    return tuple(sorted({os.path.normcase(os.path.abspath(p)) for p in paths})) or None


def retry_owners(jobs, root='.'):
    """Index reused output slots, including retries pruned from the controller mirror."""
    registered = load(Path(root) / '.runtime-events/jobs.json', [])
    slots = {}
    for group in (registered, jobs):
        for job in group if isinstance(group, list) else ():
            if not isinstance(job, dict):
                continue
            slot = _output_slot(job)
            start = str(job.get('pid_start') or job.get('start') or '')
            stamp = _to_float_opt(job.get('registered_at'))
            if not slot or not start.isdecimal() or not job.get('pid') or not stamp:
                continue
            proc = (str(job['pid']), start)
            slots.setdefault(slot, {})[proc] = (int(start), stamp)
    return {slot: (max(procs, key=procs.get), procs)
            for slot, procs in slots.items() if len(procs) > 1}


def child_manifest(rows, resolve=None):
    """A launch-time snapshot, independent of what the wrapper manages to finish."""
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a nonempty JSON array of child descriptors')
    ids, markers, children = set(), set(), []
    for r in rows:
        rid = r.get('run_id') if isinstance(r, dict) else None
        if not isinstance(rid, str) or not rid.strip() or rid in ids:
            raise ValueError('Each child needs a distinct run_id')
        ids.add(rid)
        child = {'run_id': rid}
        if 'attempt_id' in r:
            if type(r['attempt_id']) not in (str, int) or not str(r['attempt_id']).strip():
                raise ValueError('Expected a nonempty child attempt_id')
            child['attempt_id'] = r['attempt_id']
        for field in ('done_file', 'failed_file'):
            if field == 'failed_file' and not r.get(field):
                continue
            path = r.get(field)
            if not isinstance(path, str) or not path.strip() or '\0' in path:
                raise ValueError('Each child needs a valid ' + field)
            path = resolve(path) if resolve else os.path.normpath(path)
            if path in markers:
                raise ValueError('Use distinct terminal markers for each child')
            markers.add(path)
            child[field] = path
        children.append(child)
    return children


def _batch_code(doc):
    codes = [doc[k] for k in ('rc', 'exit_code') if k in doc]
    return next((v if type(v) is int else 1 for v in codes if type(v) is not int or v), 0)


def _child_state(child, started):
    """Read small terminal JSON markers only. Child and parent PIDs need not match."""
    states = []
    for field in ('done_file', 'failed_file'):
        if not child.get(field):
            continue
        path = Path(child[field])
        try:
            if not path.is_file() or (started and path.stat().st_mtime < started):
                continue
            doc, _ = _load_bounded_json(path)
        except (OSError, RecursionError):
            return 'unverified'
        if not isinstance(doc, dict) or doc.get('run_id') != child['run_id']:
            return 'unverified'
        if 'attempt_id' in child and (doc.get('attempt_id') is None or
                                       str(doc['attempt_id']) != str(child['attempt_id'])):
            return 'unverified'
        if _delivery.candidate_only(doc):
            return 'pending_commit'
        coded = 'rc' in doc or 'exit_code' in doc
        obj = dict(doc, exit_code=_batch_code(doc)) if coded else doc
        state = _lc.classify_marker_json(obj, default_succeeded_without_status=coded,
                                         is_failed_marker=field == 'failed_file')
        if field == 'failed_file' or _ev.invalid(obj) or _ev.pending(obj):
            state = 'failed' if state == 'failed' else 'unverified'
        if obj.get('state') and obj.get('status'):
            other = str(obj['state']).strip().lower().replace('-', '_')
            if other not in _lc.SUCCEEDED_MARKER_STATES and not (
                    state == 'failed' and other in _lc.FAILED_MARKER_STATES):
                state = 'unverified'
        states.append(state)
    return states[0] if len(states) == 1 and states[0] in ('succeeded', 'failed') else 'unverified'


def _batch_outcome(job, attempt, observed, running):
    """The parent's exit is necessary but not sufficient for batch success."""
    if not observed or observed.get('state') not in ('succeeded', 'failed'):
        return observed
    try:
        children = child_manifest(job['expected_children'])
    except ValueError:
        return {'state': 'failed', 'result': {'reason': 'invalid_child_manifest'}}
    started = producer_started(job, attempt) or _to_float_opt(job.get('started_epoch') or job.get('registered_at'))
    batch = dict(total=len(children), succeeded=0, failed=[], unverified=[])
    for child in children:
        state = _child_state(child, started)
        if state == 'pending_commit':
            return {'state': state}
        if state == 'succeeded':
            batch['succeeded'] += 1
        else:
            batch[state].append(child['run_id'])
    if running and batch['unverified']:
        return {'state': 'running'}
    result = dict(observed.get('result') or {}, batch=batch)
    if batch['succeeded'] != batch['total']:
        result.update(status='failed', reason='incomplete_child_batch', wrapper_status=observed['state'])
        result.pop('state', None)
        observed = dict(observed, state='failed', metrics=None)
    return dict(observed, result=result, fingerprint=_ev.digest([observed.get('fingerprint'), batch]))


def _waiting_delivery(row):
    """Producer exit is observable, but candidate values and paths are private."""
    keep = _lc.JOB_BINDING_KEYS + _lc.JOB_ROUTING_KEYS + (
        'name', 'run_id', 'job_id', 'attempt_id', 'pid', 'pid_start', 'delivery_uid', 'producer_alive')
    return dict({k: row[k] for k in keep if k in row},
                status='running' if row.get('producer_alive') else 'pending_commit')


def classify(job, now=None, owners=None, root=None):
    now = time.time() if now is None else now
    external = bool(job.get('external_coordinator'))
    attempt = active_attempt(job)
    running = bool(not external and attempt.get('alive'))

    if isinstance(job.get('done_files'), (list, tuple)):
        sentinel_paths = _collect_paths(job, 'done_files', ())
    else:
        sp = _select_path(job, SENTINEL_KEYS)
        sentinel_paths = [sp] if sp is not None else []
    results = _collect_paths(job, 'result_files', RESULT_KEYS)
    result_path = results[0] if results else None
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
    for k in _lc.JOB_BINDING_KEYS:
        value = job.get('resume_attempt_uid') if k == 'attempt_uid' and attempt.get('resumed') else job.get(k)
        if value is not None:
            row[k] = value
    row.update({k: job[k] for k in _lc.JOB_ROUTING_KEYS if job.get(k) is not None})
    if not attempt.get('resumed'):
        row.update({k: job[k] for k in _lc.JOB_CONTEXT_KEYS if job.get(k) is not None})
    if attempt.get('resumed') and job.get('pid') is not None:
        row['original_pid'] = job.get('pid')
    if attempt.get('unbound_resume_pid'):
        row['unbound_resume_pid'] = True
    row.update(done_file=done_path, result_file=result_path, external=external, producer_alive=running)
    if 'delivery_uid' in job:
        # Read-only: only the owner can turn an immutable batch into a receipt.
        row['delivery_uid'] = job['delivery_uid']
        terminal = _delivery.published_terminal(Path(root or '.'), row)
        return terminal or _waiting_delivery(row)
    if _delivery.candidate_only(job):
        return _waiting_delivery(row)
    if len(results) > 1:
        row['result_files'] = results
    if len(sentinel_paths) > 1:
        row['done_files'] = sentinel_paths

    slot = _output_slot(job)
    reuse = (retry_owners([job]) if owners is None else owners).get(slot) if slot else None
    if reuse:
        job = dict(job, _reused_output=True)

    failed_obs = None
    matched_failed_path = None
    for fp in failed_paths:
        cand = marker(
            fp, job, running,
            allow_plain_text_sentinel=True, is_failed_marker=True, attempt=attempt,
        )
        if cand and cand['state'] == 'pending_commit':
            return _waiting_delivery(row)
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
        if any(obs and obs['state'] == 'pending_commit' for _, obs in evals):
            return _waiting_delivery(row)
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
            default_succeeded_without_status=default_done_ok,
        )

    if done_obs and done_obs['state'] == 'pending_commit':
        return _waiting_delivery(row)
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
    for result_path in results:
        if result_path in (sentinel_paths or [done_path]):
            continue
        res_obs = marker(
            result_path, job, running,
            allow_plain_text_sentinel=False, is_failed_marker=False,
            attempt=attempt, default_succeeded_without_status=True,
        )
        if res_obs and res_obs.get('state') == 'pending_commit':
            return _waiting_delivery(row)
        if res_obs and res_obs.get('state') == 'failed':
            observed = dict(res_obs)
            break
        if not observed or observed.get('state') != 'succeeded':
            continue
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
            extra = res_obs.get('metrics')
            if not observed.get('metrics') and extra:
                observed['metrics'] = extra
            elif isinstance(observed.get('metrics'), dict) and isinstance(extra, dict):
                # Retain the marker's original values when fields collide.
                # The sidecar digest below also records corrections to those fields.
                observed['metrics'] = dict(extra, **observed['metrics'])
            if isinstance(res_obs.get('result'), dict):
                merged_res = dict(res_obs['result'])
                if isinstance(observed.get('result'), dict):
                    merged_res.update(observed['result'])
                observed['result'] = merged_res
            # A single fully represented result must retain its legacy key.
            # Preserve provenance for additional files or shadowed fields.
            source = _scientific_payload(res_obs, 'succeeded')
            merged = _scientific_payload(observed, 'succeeded')
            if len(results) > 1 or any(not _payload_contains(m, s) for m, s in zip(merged, source)):
                files = observed.setdefault('result', {}).setdefault('result_versions', [])
                files.append(_ev.digest(source))
            observed['fingerprint'] = hashlib.sha256(
                (str(observed.get('fingerprint') or '') + ':' + str(res_obs.get('fingerprint') or '')).encode()
            ).hexdigest()
        elif res_obs.get('state') == 'valid-non-dict':
            # Separate process exit from raw per-sample JSON arrays: DONE sentinel
            # confirmed exit_code=0 and the JSON array is syntactically complete.
            merged_res = dict(res_obs.get('result') or {})
            if isinstance(observed.get('result'), dict):
                merged_res.update(observed['result'])
            observed['result'] = merged_res
            observed['fingerprint'] = hashlib.sha256(
                (str(observed.get('fingerprint') or '') + ':' + str(res_obs.get('fingerprint') or '')).encode()
            ).hexdigest()
        elif res_obs.get('state') == 'oversized-unparsed':
            if running:
                observed = {'state': 'running'}
            else:
                ov = dict(res_obs.get('result') or {})
                ov['done_sentinel'] = done_path
                ov['process_exit_status'] = 'succeeded'
                if observed.get('exit_code') is not None:
                    ov['process_exit_code'] = observed.get('exit_code')
                observed = {
                    'state': 'oversized-unparsed',
                    'exit_code': observed.get('exit_code'),
                    'result': ov,
                    'attributed': bool(observed.get('attributed')),
                }
        else:
            if running:
                observed = {'state': 'running'}
            else:
                observed = dict(res_obs)

    if reuse and not (observed or {}).get('attributed'):
        # Only the latest producer can own an anonymous retry result. Explicit
        # evidence still belongs to its named producer, including late corrections.
        owner, procs = reuse
        proc = (str(attempt.get('pid')), str(attempt.get('pid_start')))
        if proc != owner:
            row['status'] = 'running' if running else 'superseded'
            return row
        if observed and any(_alive_identity(int(p), s) for p, s in procs if (p, s) != proc):
            observed = None  # concurrent writers, no reliable attribution yet

    if 'expected_children' in job:
        observed = _batch_outcome(job, attempt, observed, running)
        if observed and observed['state'] == 'pending_commit':
            return _waiting_delivery(row)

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
        if state in ('incomplete', 'non-terminal', 'stale', 'old-marker', 'unknown', 'valid-non-dict', 'oversized-unparsed') and not running:
            row['unverified_exit'] = True
        if state in ('old-marker', 'stale', 'incomplete', 'unknown', 'non-terminal', 'valid-non-dict', 'oversized-unparsed') and running:
            state = 'running'
        elif state == 'old-marker':
            state = 'stale'
        elif state == 'oversized-unparsed':
            # Process finished, but >16 MiB file was not parsed; keep distinct from failed crash.
            state = 'ended' if (observed.get('result') or {}).get('process_exit_status') == 'succeeded' else (
                'failed' if attempt.get('pid') and not external else 'unknown'
            )
        elif state in ('incomplete', 'valid-non-dict'):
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
        # A producer can supply links absent from its registration. A stale
        # marker never changes the routing of a different live attempt.
        if observed['state'] in ('succeeded', 'failed'):
            result = _ev.obj(observed.get('result'))
            for k in _lc.JOB_ROUTING_KEYS:
                if result.get(k) is not None:
                    row.setdefault(k, result[k])
    elif running:
        row['status'] = 'running'
    elif attempt.get('pid') and not external:
        row['status'] = 'ended'
        if failed_paths:
            row['failed_file'] = failed_paths[0]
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


def terminal_identity(row):
    """Process/attempt scope; PID is a fallback, not a terminal status."""
    run = row.get('run_uid') or row.get('run_id') or row.get('job_id')
    job_id = row.get('job_id') or run
    if row.get('run_uid') or str(job_id).startswith('lemvo:'):
        job_id = run
    attempt = row.get('attempt_uid') or [str(row.get(k) or '') for k in ('attempt_id', 'pid', 'pid_start')]
    # Legacy wrappers may share a PID and have no IDs. Preserve their separate arms.
    if not run:
        path = row.get('done_file') or row.get('result_file') or row.get('failed_file')
        run = os.path.normpath(str(path)) if path else row.get('name')
    identity = [str(run), str(job_id), attempt, row.get('arm_id')]
    if 'delivery_uid' in row:
        identity.append(row['delivery_uid'])
    if row.get('project_uid'):
        identity.insert(0, row['project_uid'])
    return _ev.digest(identity)


def _payload_contains(merged, source):
    if isinstance(source, dict) and isinstance(merged, dict):
        return all(k in merged and merged[k] == v for k, v in source.items())
    return source is None or merged == source


def _scientific_payload(row, status):
    metrics = row.get('metrics')
    if isinstance(metrics, dict):
        metrics = {k: v for k, v in metrics.items() if k not in (
            'timestamp', 'recorded_utc', 'updated_at', 'ts', 'name', 'notes', 'progress', 'heartbeat')}
    result = row.get('result')
    if isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in _lc.JOB_ROUTING_KEYS and k != 'metric_directions'}
        if status == 'succeeded':
            # A wrapper may write success first and backfill exit_code=0 later.
            for key in ('status', 'state', 'run_id', 'job_id'):
                result.pop(key, None)
            if result.get('exit_code') in (None, 0):
                result.pop('exit_code', None)
    return [result or None, metrics or None]


def event_key(row):
    """Stable content key, independent of file mtime, display name and path spelling."""
    if 'delivery_uid' in row:
        return _ev.digest([terminal_identity(row), row.get('status'), row.get('batch_uid'), row.get('delivery_error')])
    code = row.get('exit_code')
    if row.get('status') == 'succeeded' and code == 0:
        code = None
    return _ev.digest([terminal_identity(row), row.get('status'), code]
                      + _scientific_payload(row, row.get('status')))


def current_history(records):
    """Fold obsolete versions without deleting history or guessing from a display name."""
    rows = [r for r in records if isinstance(r, dict) and not _delivery.candidate_only(r)]
    superseded = {r['supersedes_event_key'] for r in rows if isinstance(r.get('supersedes_event_key'), str)}
    def known_attempt(r):
        return bool(r.get('attempt_uid') or (r.get('pid') and r.get('pid_start')))
    confirmed = {terminal_identity(r) for r in rows if known_attempt(r) and confirmable(r)}
    return [r for r in rows if str(r.get('event_key') or '') not in superseded
            and not (r.get('status') == 'ended' and known_attempt(r) and terminal_identity(r) in confirmed)]


def confirmable(row):
    return (row.get('status') in ('succeeded', 'failed') and not _delivery.candidate_only(row)
            and not row.get('unverified_exit')
            and not row.get('already_harvested'))


def deliverable(row, directory):
    """An owner-published reference, never a producer's claim of commitment."""
    return (not _delivery.candidate_only(row) and
            ('delivery_uid' not in row or _delivery.verified_terminal(Path(directory).parent, row)))


def _awaiting_marker(row, directory, scope):
    """One durable deadline, no sleep, no delay for a known failure or a PID-only job."""
    if not (row.get('pid') and not row.get('external') and
            (row.get('status') == 'ended' or row.get('unverified_exit')) and
            any(row.get(k) for k in ('done_file', 'result_file', 'failed_file'))):
        return False
    grace = _to_float_opt(os.environ.get('LEMVO_EXIT_GRACE_SEC'))
    if grace is None or not math.isfinite(grace):
        grace = 20.0
    if grace <= 0:
        return False
    path = directory / '.exit-grace' / scope
    now = time.time()
    first = _to_float_opt(load(path))
    if first is None or not math.isfinite(first) or first > now:
        first = now
        atomic(path, first)
    row['first_exit_epoch'] = first
    if now - first >= grace:
        return False
    row.update(status='exit_pending', producer_alive=False)
    return True


def _terminal_records(directory, wanted):
    """Recover from the receipts themselves, including pre-3.7.1 receipts."""
    groups = {}
    if wanted:
        for p in directory.glob('job-event-*.json'):
            rec = load(p)
            if (not isinstance(rec, dict) or rec.get('trigger') != 'job-terminal'
                    or not rec.get('event_key')):
                continue
            key = terminal_identity(rec)
            if key in wanted and deliverable(rec, directory):
                groups.setdefault(key, []).append((p, rec))
    return groups


def _latest_terminal(past):
    return max(past, default=(None, {}), key=lambda item: (
        confirmable(item[1]), item[1].get('terminal_revision') or 0, item[1].get('ended_epoch') or 0))


def _same_terminal(row, prev, content):
    # Recompute from stored evidence so a legacy exit_code=0 hash still matches.
    previous = prev.get('terminal_content') if prev.get('schema_version') == 4 else None
    previous = previous or event_key(prev)
    if previous == content:
        return True
    if (prev.get('schema_version') not in (None, 1, 2, 3)
            or prev.get('status') != 'succeeded' or row.get('status') != 'succeeded'):
        return False
    # Upgrade once when the old representation agrees exactly. A conflict
    # with a binding that was already present is a new observation.
    details = _ev.obj(row.get('result'))
    old = _ev.obj(prev.get('result'))
    if any(prev.get(k) is not None and details.get(k) is not None and prev[k] != details[k]
           for k in _lc.JOB_BINDING_KEYS + ('observation_uid',)):
        return False
    projected = {k: v for k, v in details.items() if k in old or k not in _NEW_CONTEXT_KEYS}
    return previous == event_key(dict(row, result=projected))


def _versioned_key(row, prev):
    content = event_key(row)
    if not prev:
        return content
    if _same_terminal(row, prev, content):
        return prev['event_key']
    return _ev.digest([content, int(prev.get('terminal_revision') or 0) + 1])


def _loses_measurement(row, prev):
    # Some wrappers replace an already measured DONE.json with a bare final
    # sentinel. It carries no new result and cannot erase the earlier values.
    result = _ev.obj(row.get('result'))
    return (prev.get('status') == row.get('status') == 'succeeded'
            and bool(prev.get('metrics')) and not row.get('metrics')
            and 'revision' not in result and not any(result.get(k) for k in (
                'retracts', 'replaces', 'invalidated', 'retracted')))


def terminal_keys(rows, directory='.lemvo-receipts'):
    """Read-only distinct version keys for complete, attributable observations."""
    groups = _terminal_records(Path(directory), {terminal_identity(r) for r in rows if confirmable(r)})
    keys = []
    for row in rows:
        prev = _latest_terminal(groups.get(terminal_identity(row), []))[1]
        keys.append(_versioned_key(row, prev) if confirmable(row) and deliverable(row, directory)
                    and not _loses_measurement(row, prev)
                    else None)
    return keys


def _publish_terminal(row, directory, past, confirm=False):
    if not deliverable(row, directory):
        return 0
    scope = terminal_identity(row)
    # A marker can disappear after its wrapper rotates files. Keep the measured
    # outcome; the subsequent PID exit never invalidates it.
    prev_path, prev = _latest_terminal(past)
    if prev and confirmable(prev) and (not confirmable(row) or _loses_measurement(row, prev)):
        row.update(status=prev['status'], result=prev.get('result'), metrics=prev.get('metrics'),
                   exit_code=prev.get('exit_code'))
        row.pop('unverified_exit', None)
    if not prev and _awaiting_marker(row, directory, scope):
        return 0

    content = event_key(row)
    same = bool(prev and _same_terminal(row, prev, content))
    # An unresolved exit is reported once, not once per malformed partial file.
    if prev and not confirmable(prev) and not confirmable(row):
        return 0
    if same:
        path, rec = prev_path, prev
        if rec.get('schema_version') in (None, 1, 2, 3) and row.get('fingerprint'):
            # Preserve original delivery identity, revision and consumption.
            # Pin the expanded context so a later scope change is detectable.
            rec.update(schema_version=4, terminal_content=content, result=row.get('result'))
            rec.update({k: row[k] for k in _lc.JOB_ROUTING_KEYS if k in row})
            atomic(path, rec)
    else:
        rev = int(prev.get('terminal_revision') or 0) + 1
        key = _versioned_key(row, prev)
        path = directory / ('job-event-' + key + '.json')
        extra = (('delivery_uid', 'batch_uid', 'delivery_error', 'exit_code', 'expected_delivery') if 'delivery_uid' in row else
                 _lc.JOB_CONTEXT_KEYS + ('done_file', 'done_files', 'result_file', 'result_files', 'failed_file',
                                         'exit_code', 'external', 'metrics', 'result', 'unverified_exit', 'first_exit_epoch'))
        rec = {k: row[k] for k in _lc.JOB_ROUTING_KEYS + _lc.JOB_BINDING_KEYS + extra + (
            'name', 'run_id', 'job_id', 'attempt_id', 'status', 'pid', 'pid_start') if k in row}
        rec.update(schema_version=4, schema='lemvo-job-receipt', event_key=key,
                   trigger='job-terminal', host=socket.gethostname(), terminal_content=content,
                   terminal_revision=rev, ended_epoch=time.time(), consumed=bool(confirm),
                   interpretation='Execution observation only; preserve tested conditions and live jobs.')
        if prev:
            rec['supersedes_event_key'] = prev.get('event_key')
        atomic(path, rec)
        with (directory.parent / '.lemvo-jobs-history.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(dict(
                {k: rec.get(k) for k in ('name', 'status', 'run_id', 'job_id', 'pid', 'pid_start',
                                         'attempt_id', 'attempt_uid', 'arm_id', 'project_uid', 'run_uid', 'trigger', 'event_key',
                                         'terminal_revision', 'supersedes_event_key', 'unverified_exit')},
                **{k: rec[k] for k in ('delivery_uid', 'batch_uid', 'delivery_error') if k in rec},
                **{k: rec[k] for k in ('expected_delivery', 'result_file', 'result_files')
                   if k in rec and rec.get('expected_delivery')},
                event='terminal', ts=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))) + '\n')
        past.append((path, rec))
    # Write the replacement first. A restart also repairs a torn supersession.
    for p, other in past:
        if p != path and not other.get('consumed') and confirmable(rec):
            other.update(consumed=True, superseded_by=rec['event_key'])
            atomic(p, other)
    if confirm and not rec.get('consumed'):
        rec['consumed'] = True
        atomic(path, rec)
        return 1
    return int(confirm and not same)


def publish(rows, directory, jobs=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    sources = {terminal_identity(r): j for r, j in zip(rows, jobs or [])}
    rows = [row for row in rows if row['status'] not in ('running', 'exit_pending', 'pending_commit') and
            not row.get('already_harvested') and not _delivery.candidate_only(row)]
    if not rows:
        return {}
    with locked(directory / '.events.lock'):
        groups = _terminal_records(directory, {terminal_identity(r) for r in rows})
        for row in rows:
            scope = terminal_identity(row)
            if row['status'] == 'superseded':
                # Leave the old receipt available to its own consumer.
                continue
            _publish_terminal(row, directory, groups.setdefault(scope, []))
            # A batch may be archived as soon as its last producer exits. Retain
            # only the unresolved marker bindings, never an executable command.
            watch = directory / '.late-markers' / scope
            if confirmable(row):
                if watch.is_file():
                    watch.unlink()
            elif (scope in sources and row.get('pid') and row.get('status') != 'exit_pending'
                  and not row.get('external') and not watch.exists()
                  and (row.get('status') == 'ended' or row.get('unverified_exit'))
                  and any(row.get(k) for k in ('done_file', 'result_file', 'failed_file'))):
                fields = (SENTINEL_KEYS + RESULT_KEYS + FAILED_KEYS + _lc.JOB_ROUTING_KEYS + _lc.JOB_CONTEXT_KEYS + (
                    'name', 'run_id', 'job_id', 'attempt_id', 'pid', 'pid_start', 'start', 'project_uid', 'run_uid',
                    'attempt_uid', 'arm_id', 'done_format', 'done_files', 'failed_files', 'result_files', 'source',
                    'resume_pid', 'resume_pid_start', 'resume_attempt_id', 'resume_attempt_uid',
                    'started_epoch', 'resume_started_epoch', 'accept_cached_markers', 'requested_config',
                    'expected_children'))
                atomic(watch, {k: sources[scope][k] for k in fields if k in sources[scope]})
        return {scope: _latest_terminal(past) for scope, past in groups.items() if past}


def _check_late_markers(directory, rows):
    folder = Path(directory) / '.late-markers'
    if not folder.is_dir():
        return
    def paths(r):
        return {os.path.abspath(p) for p in [r.get(k) for k in ('done_file', 'result_file', 'failed_file')]
                + list(r.get('done_files') or []) if p}
    active = {terminal_identity(r) for r in rows}
    bound = set().union(*(paths(r) for r in rows))
    for watch in folder.glob('*'):
        if watch.name in active:
            continue
        job = load(watch)
        if not isinstance(job, dict):
            continue
        row = classify(job, root=Path(directory).parent)
        if paths(row) & bound:
            # This file now belongs to a different attempt.
            with locked(Path(directory) / '.events.lock'):
                if watch.exists():
                    watch.unlink()
        elif confirmable(row) and terminal_identity(row) == watch.name:
            publish([row], directory)


def observe_in_turn(td, job, directory='.lemvo-receipts'):
    """Record availability only. Explicit disposition and successful settlement are separate."""
    row = classify(job, root=Path(directory).parent)
    if not confirmable(row):
        return None
    key = terminal_keys([row], directory)[0]
    if key is None:
        return None
    record_observed(td, row, key)
    return key


def record_observed(td, row, key):
    """Bind the delivered version without re-reading a possibly revised marker."""
    if not confirmable(row):
        return
    path = Path(td) / 'observed-terminals.json'
    with locked(Path(td) / '.observations.lock'):
        seen = load(path, {})
        if not isinstance(seen, dict):
            seen = {}
        seen[key] = row
        atomic(path, seen)


def confirm_observed(td, directory='.lemvo-receipts'):
    """Called only on successful settlement or replay of that same commit."""
    td, directory = Path(td), Path(directory)
    result = load(td / 'work-result.json')
    if (not isinstance(result, dict) or result.get('status') in ('failed', 'error')
            or result.get('engine_rc') not in (None, 0, '0')
            or _ev.obj(load(td / 'work-settlement.json')).get('promoted') is False):
        return 0
    handled = result.get('handled_events')
    if not isinstance(handled, list) or not handled:
        return 0
    keys = {x for x in handled if isinstance(x, str)}
    seen = load(td / 'observed-terminals.json', {})
    if not isinstance(seen, dict):
        seen = {}
    observed = {k: v for k, v in seen.items() if k in keys and isinstance(v, dict)
                and confirmable(v) and deliverable(v, directory)}
    jobs = load(directory.parent / '.lemvo-jobs.json')
    owners = retry_owners(jobs, directory.parent)
    current = [classify(job, owners=owners, root=directory.parent) for job in jobs
               if isinstance(job, dict)] if isinstance(jobs, list) else []
    count = 0
    with locked(directory / '.events.lock'):
        groups = _terminal_records(directory, {terminal_identity(r) for r in current + list(observed.values())})
        for row in current:
            if confirmable(row):
                prev = _latest_terminal(groups.get(terminal_identity(row), []))[1]
                if _loses_measurement(row, prev):
                    continue
                key = _versioned_key(row, prev)
                if key in keys:
                    observed[key] = row
        for key, row in observed.items():
            past = groups.setdefault(terminal_identity(row), [])
            prev = _latest_terminal(past)[1]
            if _loses_measurement(row, prev) or _versioned_key(row, prev) != key:
                # Never re-publish a stale in-turn snapshot on top of a correction.
                for p, rec in past:
                    if rec.get('event_key') == key and event_key(rec) == event_key(row) and not rec.get('consumed'):
                        rec['consumed'] = True
                        atomic(p, rec)
                        count += 1
            else:
                count += _publish_terminal(row, directory, past, confirm=True)
    return count


def pending(directory, merge_legacy=False, snapshot=None):
    # An upgrade can find an archived batch with both a completed marker and
    # an unconsumed PID-only exit from older releases. No live job is needed.
    weak = set()
    found = False
    for p in Path(directory).glob('*.json'):
        r = load(p)
        if not isinstance(r, dict) or (r.get('consumed', True) and not (snapshot is not None and r.get('delivery_batch_id'))):
            continue
        if not deliverable(r, directory):
            continue
        if snapshot is not None:
            snapshot.append(r)
        if not r.get('consumed', True):
            if not merge_legacy:
                return True
            found = True
            if (r.get('trigger') == 'job-terminal' and r.get('status') == 'ended' and
                    (r.get('attempt_uid') or (r.get('pid') and r.get('pid_start')))):
                weak.add(terminal_identity(r))
    if weak:
        with locked(Path(directory) / '.events.lock'):
            for group in _terminal_records(Path(directory), weak).values():
                prev = _latest_terminal(group)[1]
                if confirmable(prev):
                    for p, other in group:
                        if other.get('status') == 'ended' and not other.get('consumed'):
                            other.update(consumed=True, superseded_by=prev['event_key'])
                            atomic(p, other)
        return pending(directory)
    return found


class PairedHandoff:
    """Trusted backend integration for a new, externally run paired evaluation.

    Construct alongside the original launch, using the approved plan, not a
    workspace request. The launcher tracks its process, releases its resources,
    then calls finish. It must not also register a second legacy terminal.
    This interface starts no process and confers no authority on a result file.
    """
    def __init__(self, root, job, *, allow, outputs, expected_ids, exp_id,
                 eval_contract, split, metric_name, direction='maximize', verifier=None):
        self.root = Path(root).resolve()
        self.allow = allow
        if not allow():
            raise PermissionError('paired assessment not authorized')
        self.scope = _delivery._scope(self.root)
        if (not isinstance(outputs, (tuple, list)) or not 0 < len(outputs) <= 128
                or not isinstance(expected_ids, (tuple, list))
                or not all(job.get(k) for k in _delivery._ID + ('input_version',))
                or len(set(outputs)) != len(outputs) or 'delivery_uid' in job
                or job.get('resume_attempt_uid')):
            raise ValueError('expected fresh attempt and distinct outputs')
        for path in outputs:
            _delivery._result_path(self.root, path)
        self.outputs = frozenset(outputs)
        self.verifier = verifier
        self.params = dict(scope=self.scope, allow=allow, expected_ids=tuple(expected_ids),
                           exp_id=exp_id, eval_contract=eval_contract, split=split,
                           metric_name=metric_name, direction=direction)
        fields = _delivery._ID + _lc.JOB_ROUTING_KEYS + (
            'name', 'attempt_id', 'arm_id', 'input_version', 'pid', 'pid_start')
        self.job = {k: job[k] for k in fields if job.get(k) is not None}
        self.job.setdefault('name', self.job['job_id'])

    def finish(self, *, exit_code, shards, verification=None):
        """Enrol one immutable snapshot. A backend can replay this exit callback."""
        if (not isinstance(shards, dict) or set(shards) != self.outputs
                or ((verification is None) != (self.verifier is None))
                or verification is not None and (not isinstance(verification, dict)
                                                  or verification.get('verifier') != self.verifier)):
            raise ValueError('paired outputs or verifier differ from the launch')
        job = dict(self.job, producer_alive=False, exit_code=exit_code)
        registry = self.root / '.lemvo-jobs.json'
        with locked(self.root / '.jobs.lock'):
            jobs = json.loads(_delivery._read(registry)) if os.path.lexists(str(registry)) else []
            if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
                raise ValueError('unreadable job registry')
            previous = [j for j in jobs if _delivery.registration_conflicts(j, job)]
            if previous:
                if (len(previous) != 1 or not previous[0].get('delivery_uid')
                        or not _delivery._matches(previous[0], job)
                        or previous[0].get('input_version') != job.get('input_version')
                        or previous[0].get('resume_attempt_uid')):
                    raise ValueError('cannot replace an existing attempt')
                job['delivery_uid'] = previous[0]['delivery_uid']
            uid = _delivery.queue_paired(self.root, job, shards, verification=verification, **self.params)
            if not previous and not _delivery.published_terminal(self.root, dict(job, delivery_uid=uid)):
                jobs.append(dict(self.job, delivery_uid=uid, expected_delivery='measurements'))
                atomic(registry, jobs)
            return uid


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
            ip, ist = item.get('pid'), item.get('pid_start')
            for k in ('run_id', 'job_id', 'name'):
                v = item.get(k)
                if v:
                    receipted_ids.add((str(v), str(ip or ''), str(ist or '')))
                    has_id = True
            if ip is not None and ist is not None:
                pair = (str(ip), str(ist))
                receipted_all_pids.add(pair)
                if not has_id:
                    receipted_anon_pids.add(pair)

        rdir = Path(receipts_dir) if receipts_dir else (root / '.lemvo-receipts')
        if rdir.is_dir():
            for rp in rdir.glob('*.json'):
                rec = load(rp, None)
                if isinstance(rec, dict) and deliverable(rec, rdir):
                    _record_receipt_identity(rec)
        hist_path = root / '.lemvo-jobs-history.jsonl'
        if hist_path.is_file():
            try:
                for line in hist_path.read_text(encoding='utf-8', errors='replace').splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    if isinstance(item, dict) and deliverable(item, rdir):
                        _record_receipt_identity(item)
            except (OSError, ValueError):
                pass

        changed = False
        owners = None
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
            if ((jid_s, str(pid_i), pstart_s) in receipted_ids or
                    (jid_s, str(pid_i), '') in receipted_ids or (jid_s, '', '') in receipted_ids):
                continue
            if jid_s.startswith(('visible-pid-', 'auto-adopted-')) and (str(pid_i), pstart_s) in receipted_all_pids:
                continue
            if (str(pid_i), pstart_s) in receipted_anon_pids:
                continue
            candidate = _lc.apply_runtime_job_fields({}, rj, 'runtime-events-sync')
            # Superseded writers intentionally have no receipt. Recheck their
            # ownership before restoring the mirror, including late named results.
            slot = _output_slot(candidate)
            if slot:
                if owners is None:
                    owners = retry_owners(cur, root)
                reuse = owners.get(slot)
                if (reuse and (str(pid_i), pstart_s) != reuse[0]
                        and classify(candidate, owners=owners, root=root)['status'] == 'superseded'):
                    continue
            cur.append(candidate)
            changed = True
        if changed:
            atomic(p, cur)
        return changed



def _delay_seconds(name, default):
    seconds = _to_float_opt(os.environ.get(name))
    return max(0., seconds) if seconds is not None and math.isfinite(seconds) else default


def binding(row):
    """A physical job, including its marker. Never use experiment names as a join."""
    start = row.get('pid_start') or row.get('start')
    job = row.get('job_id') or row.get('run_id')
    marker_path = row.get('done_file') or row.get('result_file')
    if not (job and start and row.get('pid') and marker_path):
        return None
    return _ev.digest([str(job), str(row['pid']), str(start), str(marker_path),
                       row.get('attempt_uid'), row.get('arm_id')])


def returned_jobs(plan, root):
    """Remember removed bindings only for co-delivery. Disappearance is never an ACK."""
    started = plan.get('dispatch_bindings')
    if not isinstance(started, list) or not started:
        return []
    jobs = load(Path(root)/'.lemvo-jobs.json', [])
    if not isinstance(jobs, list):
        return []
    present = {binding(j) for j in jobs if isinstance(j, dict)}
    removed = set(k for k in started if isinstance(k, str)) - present
    source = load(Path(root)/'.runtime-events/jobs.json', [])
    rows = []
    for j in source if removed and isinstance(source, list) else ():
        if not isinstance(j, dict) or not j.get('job_id') or not j.get('start') or not str(j.get('pid')).isdigit():
            continue
        entry = _lc.apply_runtime_job_fields({}, j, 'runtime-events-sync')
        if binding(entry) in removed:
            row = classify(entry, root=root)
            if row.get('status') == 'succeeded':
                rows.append(row)
    return [k for k in terminal_keys(rows, Path(root)/'.lemvo-receipts') if k]


def _routine_success(rec):
    return (rec.get('trigger') == 'job-terminal' and rec.get('status') == 'succeeded'
            and confirmable(rec) and not rec.get('supersedes_event_key')
            and rec.get('terminal_revision', 1) == 1 and not rec.get('depends_on')
            and not _ev.invalid(rec) and not _ev.invalid(_ev.obj(rec.get('result')))
            and not _ev.pending(_ev.obj(rec.get('result'))))


def coalesce_reason(directory, rows, now, snapshot=None):
    """Delay only the wake. Pending receipts stay durable, visible and unconsumed.

    Any independent decision, failure, milestone, correction or operator command
    can take the entire snapshot immediately. No waiting on a guessed series.
    """
    directory = Path(directory)
    records = []
    if snapshot is None:
        snapshot = [load(p) for p in directory.glob('*.json')]
    cohorts = {}
    for rec in snapshot:
        if isinstance(rec, dict) and not deliverable(rec, directory):
            continue
        if isinstance(rec, dict) and isinstance(rec.get('delivery_batch_id'), str) and rec.get('trigger') == 'job-terminal':
            cohorts.setdefault(rec['delivery_batch_id'], []).append(rec)
        if isinstance(rec, dict) and not rec.get('consumed', True):
            if not _routine_success(rec):
                return None
            records.append(rec)
    if not records:
        return None
    idle = _ev.obj(load(directory.parent/'.lemvo-idle-state.json'))
    removed = idle.get('removed_while_waiting') if idle.get('armed') is True else []
    live = [r for r in rows if r.get('status') in ('running', 'exit_pending', 'pending_commit')]
    cap = _delay_seconds('LEMVO_BATCH_MAX_SEC', 7200.)
    gap = _delay_seconds('LEMVO_BATCH_JOIN_SEC', 90.)
    reasons = set()
    for rec in records:
        ts = _to_float_opt(rec.get('ended_epoch'))
        if ts is None or not 0 <= now - ts < cap:
            return None
        batch, size = rec.get('delivery_batch_id'), rec.get('delivery_batch_size')
        if isinstance(batch, str) and batch and type(size) is int and size > 1:
            series = cohorts[batch]
            if not all(_routine_success(r) for r in series):
                return None
            waiting = [r for r in live if r.get('delivery_batch_id') == batch]
            members = series + waiting
            ids = {str(r.get('job_id') or r.get('run_id') or '') for r in members}
            if (len(ids) != len(members) or '' in ids or len(series) >= size or len(ids) > size
                    or any(r.get('delivery_batch_size') != size or r.get('depends_on') for r in members)):
                return None
            # A sequential producer may register the next arm after the previous
            # one has exited. Never strand its last result if the chain dies.
            if not waiting and now - max(_to_float_opt(r.get('ended_epoch')) or 0 for r in series) >= gap:
                return None
            reasons.add('batch')
        elif (live and isinstance(removed, list) and rec.get('event_key') in removed
              and now - ts < _delay_seconds('LEMVO_LATE_JOIN_SEC', 3600.)
              and not any(r.get('depends_on') for r in live)):
            reasons.add('late-success')
        else:
            return None
    return '+'.join(sorted(reasons)) if reasons else None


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
    root = p.resolve().parent
    owners = retry_owners(jobs, root)
    rows = [classify(j, owners=owners, root=root) for j in jobs]
    now_ts = time.time()
    hist_path = Path(receipts).parent / '.lemvo-jobs-progress-history.json'
    raw_hist = load(hist_path, {})
    prog_hist = dict(raw_hist) if isinstance(raw_hist, dict) else {}
    hist_before = json.dumps(prog_hist, sort_keys=True)
    for job, row in zip(jobs, rows):
        if row.get('status') == 'superseded':
            continue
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
    publish(public_rows, receipts, jobs)
    _check_late_markers(receipts, public_rows)
    atomic(states_file, public_rows)
    publish_milestones(jobs, rows, receipts, root)
    publish_telemetry_advisories(jobs, public_rows, receipts, root)
    active = [r.get('name') or '?' for r in public_rows
              if r['status'] in ('running', 'exit_pending', 'pending_commit') or r.get('producer_alive')]
    if not active and _delivery.awaiting_delivery(root):
        active.append('pending_commit')
    snapshot = []
    queued = pending(receipts, merge_legacy=True, snapshot=snapshot)
    if queued and not any(r.get('status') in ('timed_out', 'ended', 'failed', 'stale', 'unknown') for r in public_rows):
        join = coalesce_reason(receipts, public_rows, time.time(), snapshot)
        if join:
            return 'PENDING ' + join + (',' + ','.join(active) if active else '')
    if active:
        return 'EVENTS' if queued else 'PENDING ' + ','.join(active)
    if not public_rows and queued:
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
    root_p = Path(root).resolve() if root is not None else Path(states_file).resolve().parent
    owners = retry_owners(jobs, root_p)
    rows = [classify(j, owners=owners, root=root_p) for j in jobs]
    now_ts = time.time()
    hist_path = Path(receipts).parent / '.lemvo-jobs-progress-history.json'
    raw_hist = load(hist_path, {})
    prog_hist = dict(raw_hist) if isinstance(raw_hist, dict) else {}
    hist_before = json.dumps(prog_hist, sort_keys=True)
    for job, row in zip(jobs, rows):
        if row.get('status') == 'superseded':
            continue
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


def run_seeds_batch(name, seeds, cmd_template, out_dir, metric_key=None,
                    continue_on_error=False, timeout_sec=None, dry_run=False):
    """Run identical code across distinct canonical seeds with isolated per-attempt outputs and zero LLM calls."""
    out_p = Path(out_dir)
    safe_name = re.sub(r'[^A-Za-z0-9_.-]+', '-', str(name or 'seed-run')).strip('-') or 'seed-run'
    clean_seeds = []
    seen_seeds = set()
    dup_seeds = []
    for tok in seeds:
        for part in str(tok).split(','):
            s = part.strip()
            if not s:
                continue
            cs = _ev.canonical_seed(s) or s
            if cs in seen_seeds:
                dup_seeds.append(s)
                continue
            seen_seeds.add(cs)
            clean_seeds.append(cs)
    if not clean_seeds:
        raise ValueError('At least one seed is required')

    attempt_nonce = hashlib.sha256(
        ('%s|%s|%.6f|%d' % (safe_name, ','.join(clean_seeds), time.time(), os.getpid())).encode('utf-8')
    ).hexdigest()[:8]
    attempt_id = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + attempt_nonce
    attempt_dir = out_p / '.attempts' / ('%s-%s' % (safe_name, attempt_id))

    planned = []
    for s in clean_seeds:
        att_done = attempt_dir / ('%s-seed%s.done.json' % (safe_name, s))
        att_summary = attempt_dir / ('%s-seed%s.summary.json' % (safe_name, s))
        att_raw = attempt_dir / ('%s-seed%s.raw.json' % (safe_name, s))
        pub_done = out_p / ('%s-seed%s.done.json' % (safe_name, s))
        pub_summary = out_p / ('%s-seed%s.summary.json' % (safe_name, s))
        pub_raw = out_p / ('%s-seed%s.raw.json' % (safe_name, s))
        cmd = cmd_template.format(
            seed=s,
            done_file=str(att_done),
            summary_file=str(att_summary),
            raw_file=str(att_raw),
            out_dir=str(out_p),
            attempt_dir=str(attempt_dir),
        )
        planned.append({
            'seed': s, 'command': cmd,
            'done_file': str(att_done),
            'summary_file': str(att_summary),
            'raw_file': str(att_raw),
            'published_done_file': str(pub_done),
            'published_summary_file': str(pub_summary),
            'published_raw_file': str(pub_raw),
        })
    if dry_run:
        return {
            'dry_run': True, 'name': safe_name, 'attempt_id': attempt_id,
            'out_dir': str(out_p), 'attempt_dir': str(attempt_dir),
            'seeds': clean_seeds, 'duplicate_seeds_ignored': dup_seeds,
            'runs': planned,
        }

    out_p.mkdir(parents=True, exist_ok=True)
    attempt_dir.mkdir(parents=True, exist_ok=True)
    results = []
    process_failed_seeds = []
    missing_evidence_seeds = []
    failed_seeds = []
    values = []
    resolved_metric = metric_key
    for item in planned:
        s = item['seed']
        expected_run_id = '%s-seed%s' % (safe_name, s)
        att_done = Path(item['done_file'])
        att_summary = Path(item['summary_file'])
        att_raw = Path(item['raw_file'])
        pub_done = Path(item['published_done_file'])
        pub_summary = Path(item['published_summary_file'])
        pub_raw = Path(item['published_raw_file'])
        t0 = time.time()
        try:
            proc = subprocess.run(
                item['command'], shell=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout_sec,
            )
            rc = int(proc.returncode)
        except subprocess.TimeoutExpired:
            rc = 124
        elapsed = round(time.time() - t0, 3)

        # Only trust files inside this attempt. A producer-owned completion marker
        # can report failure even when its wrapper exits zero.
        summary_obj = None
        non_finite_fields = []
        output_issue = None
        metric_val = None
        if rc == 0:
            for src in (att_done, att_summary, att_raw):
                if not src.is_file():
                    continue
                try:
                    size = src.stat().st_size
                    if size > LARGE_RESULT_PARSE_LIMIT:
                        continue
                    payload = json.loads(src.read_text(encoding='utf-8-sig', errors='replace'))
                except (OSError, ValueError):
                    continue
                if not isinstance(payload, dict):
                    continue
                output_issue = _seed_output_issue(
                    payload, requested_seed=s, expected_run_id=expected_run_id,
                    safe_name=safe_name, expected_attempt_id=attempt_id,
                )
                if output_issue:
                    break
                if src == att_done:
                    continue
                if src == att_summary:
                    non_finite_fields = _find_non_finite(payload, 'summary')
                    if non_finite_fields:
                        break
                # Choose the actual measurement before bounding the receipt. A
                # top-level endpoint can follow many diagnostics or coexist with metrics.
                key, metric_val = _ev.seed_metric(payload, resolved_metric)
                summary_obj = payload
                if src == att_raw or size > MAX_COMPACT_JSON_BYTES or any(
                        isinstance(payload.get(k), dict) and len(payload[k]) > MAX_SUMMARY_METRIC_KEYS
                        for k in ('metrics', 'summary', 'scores', 'results')):
                    summary_obj = _compact_large_result_obj(
                        payload, str(src), size, preserve_metric_keys=[key],
                    )
                    non_finite_fields = summary_obj.get('non_finite_fields') or []
                if metric_val is not None and not non_finite_fields:
                    resolved_metric = key
                    summary_obj['metrics'] = dict(_ev.obj(summary_obj.get('metrics')))
                    summary_obj['metrics'][key] = metric_val
                if src == att_raw and not non_finite_fields:
                    summary_obj['seed'] = int(s) if s.lstrip('-').isdigit() else s
                    summary_obj['attempt_id'] = attempt_id
                    atomic(att_summary, summary_obj)
                break

        evidence_produced = bool(summary_obj) and not output_issue and not non_finite_fields
        metric_found = metric_val is not None
        if rc != 0:
            seed_status = 'failed'
        elif output_issue is not None:
            seed_status = output_issue
        elif non_finite_fields:
            seed_status = 'invalid_evidence'
        elif not evidence_produced:
            seed_status = 'missing_evidence'
        elif not metric_found:
            seed_status = 'missing_metric'
        else:
            seed_status = 'completed'

        published_summary_path = None
        published_raw_path = None
        if seed_status == 'completed':
            if att_raw.is_file():
                try:
                    raw_tmp = pub_raw.with_name(pub_raw.name + '.tmp.%d' % os.getpid())
                    raw_tmp.write_bytes(att_raw.read_bytes())
                    os.replace(str(raw_tmp), str(pub_raw))
                    published_raw_path = str(pub_raw)
                except OSError:
                    published_raw_path = str(att_raw)
            pub_sum_obj = dict(summary_obj)
            pub_sum_obj['attempt_id'] = attempt_id
            if published_raw_path:
                pub_sum_obj['source_result_file'] = published_raw_path
            atomic(pub_summary, pub_sum_obj)
            published_summary_path = str(pub_summary)

        done_doc = {
            'run_id': expected_run_id,
            'attempt_id': attempt_id,
            'seed': int(s) if s.lstrip('-').isdigit() else s,
            'status': seed_status,
            'exit_code': rc,
            'process_exited_zero': (rc == 0),
            'evidence_produced': evidence_produced,
            'metric_found': metric_found,
            'elapsed_sec': elapsed,
            'summary_file': published_summary_path,
            'raw_file': published_raw_path,
            'recorded_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        }
        if non_finite_fields:
            done_doc['non_finite_fields'] = non_finite_fields[:8]
        if seed_status == 'completed' and isinstance(summary_obj.get('metrics'), dict):
            done_doc['metrics'] = summary_obj['metrics']
        if not att_done.exists():
            atomic(att_done, done_doc)
        atomic(pub_done, done_doc)

        row_res = dict(done_doc)
        if seed_status == 'completed' and metric_val is not None:
            row_res['metric_value'] = metric_val
            values.append(metric_val)
        results.append(row_res)
        if seed_status != 'completed':
            failed_seeds.append(s)
            if rc != 0 or seed_status == 'failed':
                process_failed_seeds.append(s)
                if rc != 0 and not continue_on_error:
                    break
            else:
                missing_evidence_seeds.append(s)

    seeds_completed = [r['seed'] for r in results if r.get('status') == 'completed']
    all_completed = (len(seeds_completed) == len(planned) and not failed_seeds)
    batch_status = 'completed' if all_completed else ('failed' if process_failed_seeds else 'incomplete')
    agg = {
        'name': safe_name,
        'attempt_id': attempt_id,
        'status': batch_status,
        'exit_code': 0 if all_completed else 1,
        'seeds_requested': clean_seeds,
        'seeds_completed': seeds_completed,
        'failed_seeds': failed_seeds,
        'process_failed_seeds': process_failed_seeds,
        'missing_evidence_seeds': missing_evidence_seeds,
        'metric': resolved_metric,
        'per_seed': results,
        'recorded_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    }
    if dup_seeds:
        agg['duplicate_seeds_ignored'] = dup_seeds
    if values:
        n = len(values)
        mean_v = sum(values) / float(n)
        std_v = math.sqrt(sum((v - mean_v) ** 2 for v in values) / float(n - 1)) if n > 1 else 0.0
        sv = sorted(values)
        med = sv[n // 2] if n % 2 == 1 else 0.5 * (sv[n // 2 - 1] + sv[n // 2])
        agg['metrics'] = {
            'n_seeds': n,
            'mean': round(mean_v, 6),
            'std': round(std_v, 6),
            'min': round(sv[0], 6),
            'median': round(med, 6),
            'max': round(sv[-1], 6),
        }
    batch_summary = out_p / ('%s-seeds-summary.json' % safe_name)
    atomic(batch_summary, agg)
    agg['summary_file'] = str(batch_summary)
    return agg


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
    p = sub.add_parser('confirm-observed')
    p.add_argument('td')
    p.add_argument('receipts', nargs='?', default='.lemvo-receipts')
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
    p = sub.add_parser('run-seeds')
    p.add_argument('--name', required=True)
    p.add_argument('--seeds', nargs='+', required=True)
    p.add_argument('--cmd', required=True, help='Command template with {seed}, optional {summary_file}, {raw_file}, {done_file}, {out_dir}')
    p.add_argument('--out-dir', required=True)
    p.add_argument('--metric', default=None)
    p.add_argument('--timeout-sec', type=int, default=None)
    p.add_argument('--continue-on-error', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.command == 'reconcile':
        print(reconcile(args.jobs, args.states, args.receipts, stamp_started_flag=args.stamp_started))
    elif args.command == 'publish':
        rows = load(args.states, [])
        publish(rows if isinstance(rows, list) else [], args.receipts)
    elif args.command == 'stamp-started':
        stamp_started(args.jobs)
    elif args.command == 'confirm-observed':
        print(confirm_observed(args.td, args.receipts))
    elif args.command == 'emit-milestone':
        doc = emit_milestone(
            args.file, args.milestone_id, attempt=args.attempt, status=args.status,
            result_path=args.result_path, condition=args.condition,
            metrics_json=args.metrics_json, retracted=bool(args.retracted),
            unstarted_json=args.unstarted_json, run_id=args.run_id,
        )
        print(json.dumps(doc, ensure_ascii=False))
    elif args.command == 'run-seeds':
        doc = run_seeds_batch(
            args.name, args.seeds, args.cmd, args.out_dir,
            metric_key=args.metric,
            continue_on_error=bool(args.continue_on_error),
            timeout_sec=args.timeout_sec,
            dry_run=bool(args.dry_run),
        )
        print(json.dumps(doc, ensure_ascii=False))
        if not doc.get('dry_run') and int(doc.get('exit_code') or 0) != 0:
            raise SystemExit(1)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
