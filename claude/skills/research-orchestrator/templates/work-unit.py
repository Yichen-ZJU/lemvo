#!/usr/bin/env python3
"""Concrete runtime work packets; no scientific admission or resource authority.

This module only reads existing research state. It never changes a SID, budget,
job, research verdict, user instruction, or authorization. Python 3.6+ stdlib.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_MOD_CACHE = {}


def _load_idle_module():
    try:
        return _lc.load_sibling(__file__, 'runtime-idle.py', _MOD_CACHE)
    except OSError:
        return None


def _load_strategy_module():
    try:
        return _lc.load_sibling(__file__, 'research-strategy.py', _MOD_CACHE)
    except OSError:
        return None


def _load_job_events_module():
    try:
        return _lc.load_sibling(__file__, 'job-events.py', _MOD_CACHE)
    except OSError:
        return None


def _load_idea_gate_module():
    try:
        return _lc.load_sibling(__file__, 'idea-gate.py', _MOD_CACHE)
    except OSError:
        return None


VERSION = 1
CONTEXT = Path('.lemvo-context.json')
POLICY = Path('.lemvo-context-policy.json')
LAST_RESULT = Path('.lemvo-last-work-result.json')
PI_VERDICTS = Path('.lemvo-pi-verdicts.jsonl')
HYPOTHESIS_LEDGER = Path('.lemvo-hypothesis-ledger.json')
EMPIRICAL_CARDS = Path('.lemvo-cards.jsonl')
ACTIVE_BLUEPRINT = Path('.lemvo-active-blueprint.json')
IDEATION_TOURNAMENTS = Path('.lemvo-ideation-tournaments.jsonl')
DEFAULT_POLICY = {'mode': 'auto', 'max_session_turns': 12,
                  'max_context_tokens': 120000, 'file_excerpt_chars': 5000,
                  'cache_ttl_sec': 1500}
VALID_STATUS = ('completed', 'partial', 'waiting', 'failed', 'unknown')
VALID_PI_DECISIONS = ('ALLOW_BOUNDED_PROBE', 'DORMANT_AND_PIVOT', 'WAIT_INFLIGHT', 'REQUEST_USER_DECISION')
MISSING = object()


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def atomic(path, value):
    _lc.atomic_write(path, value, indent=2, trailing_newline=True, fsync=False)


def load(path, default=None):
    return _lc.load_json(path, default=default, encoding='utf-8')


def text(path, default=''):
    try:
        return Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return default


def _quote_state_before_comment(raw):
    s = raw.strip()
    if not s:
        return False, ''
    if s[0] not in ('"', "'"):
        cut = len(s)
        for i, c in enumerate(s):
            if c == '#' and (i == 0 or s[i - 1].isspace()):
                cut = i
                break
        return False, s[:cut].strip()
    quote, esc = None, False
    cut = len(s)
    for i, c in enumerate(s):
        if esc:
            esc = False
            continue
        if quote == '"' and c == '\\':
            esc = True
        elif quote:
            if c == quote:
                quote = None
        elif c in ('"', "'"):
            quote = c
        elif c == '#' and (i == 0 or s[i - 1].isspace()):
            cut = i
            break
    return quote is not None, s[:cut].strip()


def scalar(raw):
    """YAML scalar subset: quotes/comments respected; never guess units."""
    _, s = _quote_state_before_comment(raw)
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        if s[0] == '"':
            try:
                return json.loads(s)
            except ValueError:
                pass
        return s[1:-1].replace("''", "'")
    return None if s.lower() in ('null', 'none', '~', 'unknown', '') else s


def state_fields(path='research-state.yaml'):
    """Scalar + YAML block ('>', '>-', '|', '|-') and multiline quoted navigation."""
    fields, stack = {}, []
    lines = text(path).splitlines()
    idx, total_n = 0, len(lines)
    while idx < total_n:
        line = lines[idx]
        idx += 1
        m = re.match(r'^( *)([A-Za-z_][\w-]*):(?:\s*(.*))?$', line)
        if not m:
            continue
        depth, key, raw = len(m.group(1)), m.group(2), m.group(3) or ''
        while stack and stack[-1][0] >= depth:
            stack.pop()
        keypath = '.'.join([s[1] for s in stack] + [key])
        stripped = raw.strip()
        if re.match(r'^[|>][+-]?\d*(?:\s+#.*)?$', stripped):
            indicator = stripped[0]
            buf = []
            while idx < total_n:
                nxt = lines[idx]
                nxt_s = nxt.strip()
                nxt_depth = len(nxt) - len(nxt.lstrip(' '))
                if nxt_s and nxt_depth <= depth:
                    break
                idx += 1
                buf.append(nxt)
            while buf and not buf[-1].strip():
                buf.pop()
            if indicator == '|':
                nonempty = [len(b) - len(b.lstrip(' ')) for b in buf if b.strip()]
                pad = min(nonempty) if nonempty else 0
                resolved = '\n'.join(b[pad:] if len(b) >= pad else '' for b in buf).strip()
            else:
                resolved = ' '.join(b.strip() for b in buf if b.strip()).strip()
            fields[keypath] = resolved or None
            continue
        if stripped and not stripped.startswith('#'):
            unclosed, _ = _quote_state_before_comment(raw)
            if unclosed:
                buf = [stripped]
                while idx < total_n:
                    nxt = lines[idx]
                    nxt_s = nxt.strip()
                    nxt_depth = len(nxt) - len(nxt.lstrip(' '))
                    if nxt_s and nxt_depth <= depth and re.match(r'^([A-Za-z_][\w-]*)\s*:', nxt_s):
                        break
                    idx += 1
                    buf.append(nxt_s)
                    still_open, _ = _quote_state_before_comment(' '.join(buf))
                    if not still_open:
                        break
                fields[keypath] = scalar(' '.join(buf))
            else:
                _, clean_head = _quote_state_before_comment(raw)
                if clean_head and clean_head[0] not in ('"', "'", '[', '{'):
                    buf = [clean_head]
                    while idx < total_n:
                        nxt = lines[idx]
                        nxt_s = nxt.strip()
                        nxt_depth = len(nxt) - len(nxt.lstrip(' '))
                        if not nxt_s or nxt_depth <= depth:
                            break
                        idx += 1
                        if nxt_s.startswith('#'):
                            continue
                        _, cont = _quote_state_before_comment(nxt_s)
                        if cont:
                            buf.append(cont)
                    fields[keypath] = scalar(' '.join(buf))
                else:
                    fields[keypath] = scalar(raw)
        else:
            stack.append((depth, key))
    return fields


def first(fields, keys, default=None):
    for key in keys:
        if fields.get(key) is not None:
            return fields[key]
    return default


def policy():
    p = dict(DEFAULT_POLICY)
    env_ttl = os.environ.get('LEMVO_CACHE_TTL_SEC')
    if env_ttl is not None and env_ttl.strip():
        try:
            v = float(env_ttl.strip())
            if math.isfinite(v) and v >= 0:
                p['cache_ttl_sec'] = int(v) if v.is_integer() else v
        except ValueError:
            pass
    candidate = load(POLICY)
    if isinstance(candidate, dict):
        for key in p:
            value = candidate.get(key)
            if key == 'mode':
                if value in ('auto', 'resume', 'fresh'):
                    p[key] = value
            elif key == 'cache_ttl_sec':
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                    p[key] = value
            elif isinstance(value, int) and not isinstance(value, bool) and value > 0:
                p[key] = value
    return p


def excerpt(raw, limit):
    if len(raw) <= limit:
        return raw, False
    n = max(1, (limit - 100) // 2)
    return raw[:n] + '\n[EXCERPT: middle omitted; original file remains authoritative]\n' + raw[-n:], True


def file_record(path, max_chars=5000):
    p = Path(path)
    try:
        st = p.stat()
        if not p.is_file():
            return None
        if st.st_size <= 2 * 1024 * 1024:
            raw = p.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            sample = raw.decode('utf-8', errors='replace')
            basis = 'full-file'
            if p.name == 'research-state.yaml':
                mod = _load_idle_module()
                if mod is not None:
                    scientific = mod.scientific_state_text(sample)
                    digest = hashlib.sha256(scientific.encode('utf-8')).hexdigest()
                    basis = 'scientific-state-content'
        else:
            with p.open('rb') as f:
                head = f.read(32768)
                f.seek(max(0, st.st_size - 32768))
                tail = f.read(32768)
            stat_stamp = '%s:%s:%s' % (st.st_size,
                getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000)),
                getattr(st, 'st_ctime_ns', int(st.st_ctime * 1000000000)))
            digest = hashlib.sha256(head + tail + stat_stamp.encode()).hexdigest()
            sample = (head.decode('utf-8', errors='replace') +
                      '\n[FILE SAMPLE: middle not read]\n' + tail.decode('utf-8', errors='replace'))
            basis = 'stat-size-head-tail-sample'
        body, truncated = excerpt(sample, max_chars)
        return {'path': p.as_posix() if not p.is_absolute() else str(p), 'bytes': st.st_size, 'fingerprint': digest,
                'fingerprint_basis': basis, 'excerpt': body,
                'excerpt_truncated': truncated or basis not in ('full-file', 'scientific-state-content')}
    except OSError:
        return None


def jobs_context():
    obj = load('.lemvo-jobs.json', [])
    if isinstance(obj, dict):
        obj = obj.get('jobs', [obj])
    rows = []
    for r in obj if isinstance(obj, list) else []:
        if not isinstance(r, dict):
            continue
        rows.append({k: r[k] for k in ('run_id', 'name', 'status', 'pid', 'pid_start',
                                      'host', 'done_file', 'result_file', 'result_path') if k in r})
    return rows


def _raw_jobs_list():
    obj = load('.lemvo-jobs.json', [])
    if isinstance(obj, dict):
        obj = obj.get('jobs', [obj])
    return [r for r in obj if isinstance(r, dict)] if isinstance(obj, list) else []


def _job_identity_key(row):
    if not isinstance(row, dict):
        return None
    key = str(row.get('run_id') or row.get('job_id') or row.get('name') or '').strip()
    pid = row.get('pid')
    pid_s = str(pid).strip() if pid is not None and str(pid).strip() != '' else ''
    pstart = str(row.get('pid_start') or row.get('start') or '').strip()
    return (key, pid_s, pstart)


def _job_identities_match(jobs, reconciled):
    if len(reconciled) != len(jobs):
        return False
    j_ids = [_job_identity_key(j) for j in jobs]
    r_ids = [_job_identity_key(r) for r in reconciled]
    if any(x is None for x in j_ids) or any(x is None for x in r_ids):
        return False
    j_ids_s = sorted(j_ids)
    r_ids_s = sorted(r_ids)
    for (jk, jp, js), (rk, rp, rs) in zip(j_ids_s, r_ids_s):
        if jk != rk:
            return False
        if jp and rp and jp != rp:
            return False
        if js and rs and js != rs:
            return False
    return True


def _load_fresh_jobstates(jobs):
    jobs_path = Path('.lemvo-jobs.json')
    for sname in ('.lemvo-jobstates.json', '.lemvo-job-states.json'):
        states_path = Path(sname)
        if not states_path.is_file():
            continue
        reconciled = load(states_path, None)
        if not isinstance(reconciled, list):
            continue
        if jobs_path.is_file():
            try:
                if jobs_path.stat().st_mtime > states_path.stat().st_mtime + 1e-6:
                    continue
            except OSError:
                continue
        if not _job_identities_match(jobs, reconciled):
            continue
        return reconciled
    return None


def _has_active_job(raw_jobs):
    """Return True when reconciled .lemvo-jobstates.json, job-events.classify, or raw status shows a live job."""
    reconciled = _load_fresh_jobstates(raw_jobs)
    if reconciled is not None:
        return any(
            isinstance(r, dict) and (
                str(r.get('status') or '').lower() == 'running'
                or bool(r.get('producer_alive'))
            )
            for r in reconciled
        )
    if not raw_jobs:
        return False
    jmod = _load_job_events_module()
    for j in raw_jobs:
        raw_st = str(j.get('status') or '').strip().lower()
        if raw_st in ('running', 'pending', 'queued', 'active'):
            return True
        if not raw_st and jmod is not None:
            try:
                row = jmod.classify(j)
                if str(row.get('status') or '').lower() == 'running' or bool(row.get('producer_alive')):
                    return True
            except Exception:
                pass
    return False


def pending_receipts_context(max_items=10):
    d = Path('.lemvo-receipts')
    if not d.is_dir():
        return []
    out = []
    keys = (
        'name', 'run_id', 'trigger', 'status', 'exit_code', 'event_key',
        'done_file', 'result_file', 'metrics', 'result',
        'milestones', 'milestone_count', 'has_retraction', 'unstarted_remaining',
        'advisory_kind', 'job_telemetry', 'alternatives',
    )
    for p in sorted(d.glob('*.json')):
        obj = load(p)
        if not isinstance(obj, dict) or obj.get('consumed', True):
            continue
        item = {k: obj.get(k) for k in keys if obj.get(k) is not None}
        out.append(item)
        if len(out) >= max_items:
            break
    return out


def skill_paths(kind):
    name = str(kind or '').lower()
    if any(x in name for x in ('idea', 'ideat', 'brainstorm', '构思')):
        return ['brainstorming-research-ideas/SKILL.md', 'creative-thinking-for-research/SKILL.md',
                'shared-references/grounded-ideation.md', 'shared-references/neighbor-to-method.md']
    if any(x in name for x in ('writ', 'paper', '写作')):
        return ['paper-writing/SKILL.md', 'paper-narrative/SKILL.md']
    if any(x in name for x in ('implement', 'experiment', 'develop', 'train', '实验', '实现')):
        return ['autoresearch/SKILL.md']
    if any(x in name for x in ('macro_review', 'macro', 'paradigm')):
        return ['research-orchestrator/references/macro-strategy.md',
                'brainstorming-research-ideas/SKILL.md',
                'idea-evaluator/references/paradigm-shift-probe.md',
                'shared-references/grounded-ideation.md',
                'shared-references/neighbor-to-method.md']
    if any(x in name for x in ('literature', 'research', '调研')):
        return ['research-orchestrator/SKILL.md']
    return []


def bounded_handoff(last):
    selection = {k: last[k] for k in ('turn_id', 'status', 'summary', 'artifact_refs', 'metrics',
                 'limitations', 'next_task', 'source', 'evidence_scope') if k in last}
    raw = json.dumps(selection, ensure_ascii=False)
    if len(raw) <= 10000:
        return raw
    small = {k: selection[k] for k in ('turn_id', 'status', 'next_task', 'source') if k in selection}
    small['summary_excerpt'], _ = excerpt(str(selection.get('summary', '')), 3000)
    small['evidence_scope_excerpt'], _ = excerpt(str(selection.get('evidence_scope', '')), 1000)
    small['artifact_refs'] = selection.get('artifact_refs', [])[:20]
    small['projection_notice'] = 'Large handoff projected; full scoped metrics and limitations remain in .lemvo-last-work-result.json and its turn work-result.json. Read relevant originals before interpreting them.'
    return json.dumps(small, ensure_ascii=False)


def guidance_first_line(raw):
    """Index real guidance, never the queue's HTML metadata or receipt header."""
    markers = list(re.finditer(r'<!--\s*message_id\s*:', raw, re.I))
    if markers:
        raw = raw[markers[-1].start():]
    raw = re.sub(r'<!--.*?-->', '', raw, flags=re.S)
    raw = re.sub(r'<!--[^\n]*', '', raw)
    for line in raw.splitlines():
        line = line.strip()
        if not line or re.match(r'^[-=_*]{3,}\s*$', line):
            continue
        if line.startswith('#'):
            line = re.sub(r'^#{1,6}\s*', '', line).strip()
            if not line or re.match(r'^(?:steer|guidance|user guidance|instructions?|message|task|指令|指导|用户指导|当前指导|任务)\s*[:：]?$', line, re.I):
                continue
        if (line.startswith('以下后台作业已出结果') or
                line.lower().startswith(('background job receipts', 'runtime receipt'))):
            continue
        if re.match(r'^[-*]\s+.*\b(?:status|run_id|exit_code|done_file|result_file)\s*=', line):
            continue
        if re.match(r'^(?:Current (?:user )?guidance|User (?:message|guidance)|用户指导|当前指导)\s*[:：]?$', line, re.I):
            continue
        line = re.sub(r'^[-*]\s+', '', line)
        return line[:1000]
    return ''


def request_context_tokens(context):
    observation = context.get('last_request_context')
    if isinstance(observation, dict) and observation.get('scope') == 'per_request':
        n = observation.get('input_tokens')
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            return n
    return None


def observe_request_context(path):
    """Last actual request input; never CLI/session aggregate usage."""
    last = None
    zero_msg_starts = 0
    zero_assistants = 0
    try:
        with Path(path).open(encoding='utf-8', errors='replace') as stream:
            for index, line in enumerate(stream):
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get('type') in ('event_msg', 'event') and isinstance(ev.get('payload'), dict):
                    ev = ev['payload']
                if ev.get('type') == 'stream_event' and isinstance(ev.get('event'), dict):
                    ev = ev['event']
                ev_type = ev.get('type')
                if ev_type == 'token_count':
                    info = ev.get('info', {})
                    usage = info.get('last_token_usage') if isinstance(info, dict) else None
                    n = usage.get('input_tokens') if isinstance(usage, dict) else None
                    if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                        last = {'scope': 'per_request', 'input_tokens': n,
                                'basis': 'codex-last-token-usage', 'source': str(path),
                                'event_line': index + 1}
                elif ev_type in ('assistant', 'message_start'):
                    message = ev.get('message', {})
                    usage = message.get('usage') if isinstance(message, dict) else None
                    if not isinstance(usage, dict):
                        continue
                    keys = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
                    values = [usage.get(k) for k in keys]
                    if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values) and sum(values) > 0:
                        last = {'scope': 'per_request', 'input_tokens': sum(values),
                                'basis': 'claude-message-ordinary-plus-cache', 'source': str(path),
                                'event_line': index + 1}
                    else:
                        in_tok = usage.get('input_tokens')
                        present_ints = [v for v in values if isinstance(v, int) and not isinstance(v, bool)]
                        if (isinstance(in_tok, int) and not isinstance(in_tok, bool) and in_tok == 0
                                and present_ints and sum(present_ints) == 0):
                            if ev_type == 'message_start':
                                zero_msg_starts += 1
                            else:
                                zero_assistants += 1
                elif ev_type == 'result' and last is None and (zero_msg_starts > 0 or zero_assistants > 0):
                    usage = ev.get('usage')
                    if not isinstance(usage, dict):
                        continue
                    keys = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
                    values = [usage.get(k) for k in keys]
                    if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values) and sum(values) > 0:
                        nt = ev.get('num_turns')
                        calls = (nt if (isinstance(nt, int) and not isinstance(nt, bool) and nt > 0)
                                 else (zero_msg_starts if zero_msg_starts > 0 else max(1, zero_assistants)))
                        last = {'scope': 'per_request', 'input_tokens': max(1, int(sum(values) // calls)),
                                'basis': 'claude-result-zero-stream-fallback', 'source': str(path),
                                'event_line': index + 1}
    except OSError:
        pass
    return last


def choose_session(previous, current_sid, engine, phase, branch, p):
    if not current_sid:
        return 'fresh', 'no-session'
    if p['mode'] == 'fresh':
        return 'fresh', 'configured-fresh'
    if p['mode'] == 'resume':
        return 'resume', 'configured-resume'
    if not previous or previous.get('sid') != current_sid:
        return 'resume', 'adopt-existing-session'
    if previous.get('engine') and previous['engine'] != engine:
        return 'fresh', 'engine-changed'
    if phase and previous.get('phase') and phase != previous['phase']:
        return 'fresh', 'phase-changed'
    if branch and previous.get('branch') and branch != previous['branch']:
        return 'fresh', 'method-branch-changed'
    if previous.get('successful_turns', 0) >= p['max_session_turns']:
        return 'fresh', 'session-working-set-window'
    n = request_context_tokens(previous)
    if n is not None and n >= p['max_context_tokens']:
        return 'fresh', 'observed-request-context-size'
    ttl = p.get('cache_ttl_sec', 1500)
    ended = numeric_epoch(previous.get('ended_epoch'))
    if ttl and ttl > 0 and ended is not None and (time.time() - ended) > ttl:
        if (n is not None and n >= 25000) or (n is None and int(previous.get('successful_turns', 0) or 0) >= 3):
            return 'fresh', 'cache-ttl-expired'
    return 'resume', 'same-working-unit'


_PLACEHOLDER_VALUES = frozenset((
    '', 'wait', 'waiting', 'idle', 'none', 'null', 'nil', 'n/a', 'na',
    'unknown', 'unspecified', '-', '(none)',
))


def _first_meaningful(fields, keys):
    for key in keys:
        val = fields.get(key)
        if val is None:
            continue
        s = str(val).strip()
        if s and s.lower() not in _PLACEHOLDER_VALUES:
            return s
    return None


def _planned_next_task(fields, last):
    requested = last.get('next_task') if isinstance(last, dict) else None
    if isinstance(requested, dict) and requested.get('objective'):
        obj = str(requested['objective']).strip()
        if obj and obj.lower() not in _PLACEHOLDER_VALUES:
            return obj, 'previous-work-result.next_task', requested.get('kind')
    objective = _first_meaningful(fields, (
        'prep.next_min_probe', 'next_min_probe',
        'research_plan.next_action', 'research_plan.next_task',
        'research_plan.next_constructive_experiment',
        'next_constructive_experiment', 'next_action',
    ))
    if objective:
        return objective, 'research-state.yaml', None
    return None, None, None


def next_task(fields, source, last):
    if os.environ.get('LEMVO_MESSAGE_KIND') == 'user':
        original = os.environ.get('LEMVO_CURRENT_MESSAGE_PATH')
        raw = text(original).strip() if original else ''
        if raw:
            line = guidance_first_line(raw)
            if line:
                return line, 'current-user-message: ' + original, None
    was_waiting = isinstance(last, dict) and last.get('status') == 'waiting'
    planned_obj, planned_src, planned_kind = _planned_next_task(fields, last)
    if was_waiting and ((source and text(source).strip()) or os.environ.get('LEMVO_RESOURCE_WAKE')):
        if planned_obj:
            wake_tag = os.environ.get('LEMVO_RESOURCE_WAKE') or 'runtime-event'
            chosen_kind = planned_kind or ('experiment' if planned_src == 'research-state.yaml' else 'research')
            return (
                'Incorporate %s results/event updates and execute or adapt planned task: %s' % (wake_tag, planned_obj),
                'runtime-event+' + planned_src,
                chosen_kind,
            )
        return ('Process the newly delivered runtime event or changed scientific sources; '
                'read the actual new result once, preserve completed work, and select '
                'the next concrete authorized research action or register its real dependency.',
                'new-runtime-event-after-wait', 'analysis')
    if planned_obj:
        return planned_obj, planned_src, planned_kind
    objective = first(fields, ['project.objective', 'project.question', 'objective', 'question'])
    if objective:
        return str(objective), 'research-state.yaml project objective', None
    for name in ('prompt.txt', 'CHARTER.md', 'STATE.md'):
        if Path(name).is_file():
            raw = text(name).strip()
            if raw:
                head = next((line.strip('# \t') for line in raw.splitlines()
                             if line.strip('# \t')), '')
                return head[:1000], name + ' (read source to resolve task)', 'bootstrap'
    return 'Resolve the concrete research task from the preserved input below, then perform its next useful work.', 'input', 'bootstrap'


def _dag_handoff_override(last, raw_jobs, pending_receipts):
    """Allow partial-receipt re-planning when unstarted queue items, milestones, or DAG signals exist."""
    if not pending_receipts:
        return False
    if isinstance(last, dict):
        nxt = last.get('next_task')
        if isinstance(nxt, dict) and (nxt.get('dag_independent') or nxt.get('depends_on')):
            return True
    if any(str(j.get('status') or '').strip().lower() in ('pending', 'queued', 'unstarted') for j in raw_jobs):
        return True
    if any(
        str(r.get('status') or '').strip().lower() in ('failed', 'timeout', 'ended', 'milestone', 'advisory')
        or str(r.get('trigger') or '').strip().lower() in ('job-milestone', 'runtime-advisory')
        or bool(r.get('unstarted_remaining'))
        for r in pending_receipts
    ):
        return True
    return False


def _decision_evidence_summary(strategy):
    if not isinstance(strategy, dict) or not strategy:
        return []
    lines = []
    vpass = strategy.get('verified_pass_runs') or []
    if vpass:
        pass_costs = []
        for fid, fdata in (strategy.get('families') or {}).items():
            if isinstance(fdata, dict) and fdata.get('charter_target_met'):
                cnotes = fdata.get('cost_notes') or []
                bbs = fdata.get('best_by_scope') or {}
                test_vals = [sv.get('value') for sv in bbs.values() if sv.get('split') == 'test']
                best_s = ('%.4g' % test_vals[0]) if test_vals else str(fdata.get('best_metric'))
                pass_costs.append('%s(family=%s, best=%s%s)' % (
                    ','.join(fdata.get('verified_pass_runs') or vpass),
                    fid, best_s,
                    (', ' + cnotes[-1]) if cnotes else '',
                ))
        if pass_costs:
            lines.append('- CHARTER_TARGET_MET (preserve passed comparator): ' + '; '.join(pass_costs[:4]))
    prom = strategy.get('promising_bounded_groups') or []
    pgs = strategy.get('prediction_groups') or {}
    if prom:
        p_strs = []
        for pid in prom[:4]:
            pg = pgs.get(pid) or {}
            det = (pg.get('efficiency_gains') or pg.get('positive_ci_splits') or ['target_met'])[:2]
            p_strs.append('%s(%s)' % (pid, '; '.join(det)))
        lines.append('- PROMISING_BOUNDED_SIGNALS (do not discard; distinguish/isolate factors): ' + ' | '.join(p_strs))
    rev = strategy.get('review_required_groups') or []
    dorm = strategy.get('dormant_groups') or []
    if rev or dorm:
        r_strs = []
        for pid in (dorm + rev)[:4]:
            pg = pgs.get(pid) or {}
            r_strs.append('%s[%s attempts=%d families=%s failures=%d]' % (
                pid, pg.get('status'), pg.get('logical_attempts', 0),
                ','.join((pg.get('families') or [])[:4]),
                pg.get('quality_or_zero_switch_failures', 0),
            ))
        lines.append('- STAGNANT/DORMANT_SHARED_PREDICTIONS (cross-name rollup): ' + ' | '.join(r_strs))
    eng_smokes = int(strategy.get('engineering_smoke_runs') or 0)
    pend_eval = int(strategy.get('pending_eval_runs') or 0)
    if eng_smokes or pend_eval:
        lines.append('- LEDGER_SEPARATION: engineering_smokes=%d (excluded from scientific bests) | training_pending_eval=%d (excluded from unreadable warnings)' % (eng_smokes, pend_eval))
    return lines


def _extract_json_object(raw_text):
    txt = str(raw_text or '').strip()
    if not txt:
        return None
    fenced = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', txt, re.S)
    if fenced:
        try:
            obj = json.loads(fenced.group(1))
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    start = txt.find('{')
    end = txt.rfind('}')
    if start >= 0 and end > start:
        try:
            obj = json.loads(txt[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            return None
    return None


def _parse_cli_json_output(engine, stdout_text):
    usage = {'input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0}
    last_msg = ''
    for line in str(stdout_text or '').splitlines():
        s = line.strip()
        if not s or not s.startswith('{'):
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get('type') == 'item.completed' and isinstance(ev.get('item'), dict):
            it = ev['item']
            if it.get('type') == 'agent_message' and isinstance(it.get('text'), str):
                last_msg = it['text']
        elif ev.get('type') == 'turn.completed' and isinstance(ev.get('usage'), dict):
            u = ev['usage']
            for k in ('input_tokens', 'cached_input_tokens', 'output_tokens'):
                if isinstance(u.get(k), int):
                    usage[k] += u[k]
        elif ev.get('type') == 'result':
            if isinstance(ev.get('result'), str):
                last_msg = ev['result']
            if isinstance(ev.get('usage'), dict):
                u = ev['usage']
                usage['input_tokens'] += int(u.get('input_tokens') or 0)
                usage['cached_input_tokens'] += int(u.get('cache_read_input_tokens') or 0)
                usage['output_tokens'] += int(u.get('output_tokens') or 0)
    if not last_msg:
        last_msg = stdout_text
    return _extract_json_object(last_msg), usage


def _update_hypothesis_ledger(smod, verdict, packet, proposal_digest):
    ledger = load(HYPOTHESIS_LEDGER, {})
    if not isinstance(ledger, dict):
        ledger = {}
    preds = ledger.setdefault('predictions', {})
    pgs = packet.get('prediction_groups') or {}
    decision = verdict.get('decision')
    preserve_ids = set(verdict.get('preserve_prediction_ids') or []) | set(packet.get('promising_bounded_groups') or [])
    dormant_ids = [pid for pid in (verdict.get('dormant_prediction_ids') or []) if pid and pid not in preserve_ids]
    if decision == 'DORMANT_AND_PIVOT' and not dormant_ids and verdict.get('target_prediction_id'):
        tpid = verdict['target_prediction_id']
        if tpid not in preserve_ids:
            dormant_ids.append(tpid)
    for dpid in dormant_ids:
        pg = pgs.get(dpid) or {}
        preds[dpid] = {
            'status': 'DORMANT',
            'claim': pg.get('claim') or dpid,
            'evidence_digest': pg.get('evidence_digest') or '',
            'proposal_digest': proposal_digest,
            'rationale': str(verdict.get('rationale') or '')[:500],
            'updated_utc': now(),
        }
    for ppid in (verdict.get('preserve_prediction_ids') or []):
        pg = pgs.get(ppid) or {}
        if ppid not in dormant_ids:
            preds[ppid] = {
                'status': 'PROMISING_BOUNDED' if ppid in (packet.get('promising_bounded_groups') or []) else 'ACTIVE',
                'claim': pg.get('claim') or ppid,
                'evidence_digest': pg.get('evidence_digest') or '',
                'updated_utc': now(),
            }
    ledger['updated_utc'] = now()
    atomic(HYPOTHESIS_LEDGER, ledger)


def _pi_verdict_already_delivered(verdict, td):
    """Return True if an executed prior turn already received this same PI verdict."""
    if not isinstance(verdict, dict):
        return False
    turns_root = Path('turns')
    if not turns_root.is_dir():
        return False
    p_dig = verdict.get('proposal_digest')
    ev_dig = verdict.get('evidence_digests')
    dec = verdict.get('decision')
    td_name = Path(td).name if td is not None else ''
    for child in sorted(turns_root.iterdir(), key=lambda x: x.name, reverse=True)[:40]:
        if not child.is_dir() or child.name == td_name:
            continue
        pv = load(child / 'pi-verdict.json', None)
        if not isinstance(pv, dict):
            continue
        same_verdict = bool(
            (p_dig and pv.get('proposal_digest') == p_dig)
            or (dec == 'DORMANT_AND_PIVOT' and ev_dig and pv.get('evidence_digests') == ev_dig and pv.get('decision') == dec)
        )
        if not same_verdict:
            continue
        res = load(child / 'result.json', None)
        if isinstance(res, dict) and (res.get('engine_rc') == 0 or res.get('status') in ('completed', 'succeeded', 'waiting')):
            return True
        if (child / 'work-result.json').is_file():
            return True
    return False


def _active_jobs_signature(jobs):
    terminal_st = frozenset((
        'succeeded', 'success', 'ok', 'complete', 'completed',
        'failed', 'error', 'oom', 'crashed', 'timed_out', 'ended', 'stale', 'cancelled',
    ))
    sig = []
    reconciled = _load_fresh_jobstates(jobs)
    if reconciled is not None:
        for r in reconciled:
            if not isinstance(r, dict):
                continue
            rst = str(r.get('status') or '').strip().lower()
            if rst == 'running' or r.get('producer_alive'):
                sig.append((str(r.get('run_id') or r.get('job_id') or r.get('name') or ''), rst, str(r.get('pid') or ''), str(r.get('pid_start') or '')))
        sig.sort()
        return sig
    if jobs:
        for j in jobs:
            if not isinstance(j, dict):
                continue
            jst = str(j.get('status') or '').strip().lower()
            if jst in terminal_st:
                continue
            if jst in ('running', 'pending', 'queued', 'active', 'unstarted') or not jst:
                sig.append((str(j.get('run_id') or j.get('job_id') or j.get('name') or ''), jst or 'unknown', str(j.get('pid') or ''), str(j.get('pid_start') or '')))
    sig.sort()
    return sig


def _pending_receipts_signature(pending_receipts):
    out = []
    for r in pending_receipts or ():
        if not isinstance(r, dict):
            continue
        ms_fps = [str(m.get('milestone_id') or '') + ':' + str(m.get('fingerprint') or '') for m in (r.get('milestones') or ()) if isinstance(m, dict)]
        out.append((
            str(r.get('event_key') or r.get('run_id') or r.get('name') or ''),
            str(r.get('trigger') or ''),
            str(r.get('status') or ''),
            ms_fps,
        ))
    out.sort()
    return out


def _load_mock_json(raw_spec):
    ms = str(raw_spec or '').strip()
    if not ms:
        return None
    if ms.startswith('{'):
        try:
            obj = json.loads(ms)
            return obj if isinstance(obj, dict) else None
        except ValueError:
            return None
    mp = Path(ms)
    try:
        is_f = len(ms) < 240 and mp.is_file()
    except OSError:
        is_f = False
    if is_f:
        obj = load(mp, None)
        return obj if isinstance(obj, dict) else None
    try:
        obj = json.loads(ms)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def _invoke_readonly_cli(engine, prompt_txt, timeout_sec, err_log_path):
    usage = {'input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0}
    if engine == 'claude':
        cmd = ['claude', '-p', prompt_txt, '--output-format', 'json']
    else:
        cmd = ['codex', 'exec', '--skip-git-repo-check', '--json', '-s', 'read-only', prompt_txt]
    proc = None
    try:
        devnull_f = open(os.devnull, 'r')
        try:
            proc = subprocess.Popen(
                cmd, stdin=devnull_f, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True,
            )
        finally:
            devnull_f.close()
        out_s, err_s = proc.communicate(timeout=timeout_sec)
        if proc.returncode == 0 and out_s:
            return _parse_cli_json_output(engine, out_s)
        atomic(err_log_path, 'rc=%s\nstderr:\n%s\nstdout:\n%s\n' % (proc.returncode, err_s[:2000], out_s[:2000]))
    except Exception as exc:
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        atomic(err_log_path, 'exception=%s\n' % exc)
    return None, usage


def _run_hard_pivot_tournament(td, engine, fields, strategy, cards, smod, run_pi_arbiter=False, prefetched_lit=None):
    """Run de-anchored dual-Explorer (G02 vs G03/G05 T3) -> anti-conservative PI Selector tournament."""
    mock_spec = os.environ.get('LEMVO_IDEATION_MOCK_TOURNAMENT_JSON')
    if os.environ.get('LEMVO_MESSAGE_KIND') == 'user':
        return None
    if not run_pi_arbiter and not mock_spec:
        return None
    charter_raw = text('CHARTER.md', '')
    charter_excerpt, _ = excerpt(charter_raw, 3500) if charter_raw else ('(no CHARTER.md)', False)
    blueprint = load(ACTIVE_BLUEPRINT, None)
    clean_packet = {
        'turn_id': td.name,
        'project_objective': first(fields, ['project.objective', 'project.question', 'objective', 'question']),
        'charter_excerpt': charter_excerpt,
        'empirical_cards': cards[:24] if isinstance(cards, list) else [],
        'active_blueprint': blueprint if isinstance(blueprint, dict) else None,
        'prefetched_literature': prefetched_lit if isinstance(prefetched_lit, dict) else {},
        'tension_anomalies': strategy.get('tension_anomalies') or [],
        'dose_mismatch_warnings': strategy.get('dose_mismatch_warnings') or [],
        'dormant_groups': strategy.get('dormant_groups') or [],
        'verified_pass_runs': strategy.get('verified_pass_runs') or [],
        't1_window_count': int(strategy.get('t1_window_count') or 0),
        't1_window_size': int(strategy.get('t1_window_size') or 4),
    }
    atomic(td / 'ideation-clean-packet.json', clean_packet)
    packet_str = json.dumps(clean_packet, ensure_ascii=False, indent=2)
    t0 = time.time()
    result_doc = None

    if mock_spec:
        mocked = _load_mock_json(mock_spec)
        if isinstance(mocked, dict):
            result_doc = dict(mocked)
            result_doc['mocked'] = True
    else:
        timeout_sec = max(15, int(os.environ.get('LEMVO_IDEATION_TIMEOUT_SEC') or 120))
        prompt_a = (
            'You are Isolated Explorer A (Mechanism Transfer & Literature Synthesis). You have ZERO tuning-log baggage.\n'
            'Inspect `prefetched_literature` (real InsightPro paper cards with mechanism/works_when/fails_when/prior_attempts and local literature notes) BEFORE proposing routes.\n'
            'Propose 2 STRUCTURAL T2/T3 candidates (cross-domain OR justified strong same-domain neighbor refinement; NO blind LR/weight/prompt-wrapper sweeps) that target the root bottleneck and make a prediction distinguishable from prior attempts.\n'
            'Optionally include follow-up `insightpro_collide_queries` if gaps remain.\n'
            'Reply STRICT JSON ONLY:\n'
            '{"explorer":"G02_MECHANISM_SYNTHESIS","bottleneck_layer":"...","candidates":['
            '{"family_id":"...","intervention_tier":"T2|T3","intervention_layer":"...",'
            '"borrowed_mechanism":"...","challenged_assumption":"...","operator_diff":"...","minimum_viable_dose":{"is_training":true,"train_examples_min":400,"eval_units_min":50,"rationale":"..."}}],'
            '"insightpro_collide_queries":[{"anomaly":"...","exclude_domain":"..."}]}\n\nCLEAN_PACKET:\n' + packet_str
        )
        prompt_b = (
            'You are Isolated Explorer B (G03/G05 Paradigm Shift). You have ZERO conversation history or Explorer A context.\n'
            'Inspect `empirical_cards` and `prefetched_literature` (`fails_when` and `prior_attempts` of closest prior work). Propose 2 MANDATORY T3 paradigm-shifting candidates '
            'that challenge an implicit pipeline/architecture/representation/objective assumption on a DIFFERENT layer from stalled sweeps, with testable discriminating predictions.\n'
            'Reply STRICT JSON ONLY:\n'
            '{"explorer":"G03_G05_PARADIGM","candidates":['
            '{"family_id":"...","intervention_tier":"T3","intervention_layer":"...",'
            '"challenged_assumption":"...","operator_diff":"...","minimum_viable_dose":{"is_training":false,"eval_units_min":50,"rationale":"..."}}],'
            '"insightpro_collide_queries":[{"anomaly":"...","exclude_domain":"..."}]}\n\nCLEAN_PACKET:\n' + packet_str
        )
        atomic(td / 'ideation-explorer-a-prompt.md', prompt_a)
        atomic(td / 'ideation-explorer-b-prompt.md', prompt_b)
        out_a, use_a = _invoke_readonly_cli(engine, prompt_a, timeout_sec, td / 'ideation-tournament-error.log')
        out_b, use_b = _invoke_readonly_cli(engine, prompt_b, timeout_sec, td / 'ideation-tournament-error.log')
        if not isinstance(out_a, dict) and not isinstance(out_b, dict):
            return None
        selector_prompt = (
            'You are the Anti-Conservative Research PI Selector.\n'
            'Inspect `prefetched_literature` (`works_when`, `fails_when`, `prior_attempts`) plus Explorer A and Explorer B candidates.\n'
            'Rank candidates by bottleneck leverage, non-trivial structural change (reject reskinned T1 scalar/prompt-only tweaks), discriminating power against closest prior work, and feasible dose. Retains strong simple mechanisms if they make a sharper prediction than inflated T3 renames.\n'
            'Select the top 2 concrete candidates (>=1 MUST be T3) and list any follow-up queries.\n'
            'Reply STRICT JSON ONLY:\n'
            '{"recommended_candidates":[...],"recommended_insightpro_queries":[...],'
            '"rejected_conservative_traps":["..."],"rationale":"..."}\n\n'
            'CLEAN_PACKET:\n' + packet_str + '\n\nEXPLORER_A:\n' + json.dumps(out_a, ensure_ascii=False) +
            '\n\nEXPLORER_B:\n' + json.dumps(out_b, ensure_ascii=False)
        )
        atomic(td / 'ideation-selector-prompt.md', selector_prompt)
        sel_out, use_s = _invoke_readonly_cli(engine, selector_prompt, timeout_sec, td / 'ideation-tournament-error.log')
        if not isinstance(sel_out, dict):
            return None
        result_doc = dict(sel_out)
        result_doc['explorer_a'] = out_a
        result_doc['explorer_b'] = out_b
        result_doc['mocked'] = False
        result_doc['usage'] = {'explorer_a': use_a, 'explorer_b': use_b, 'selector': use_s}

    if not isinstance(result_doc, dict):
        return None
    result_doc['turn_id'] = td.name
    result_doc['engine'] = engine
    result_doc['elapsed_sec'] = round(time.time() - t0, 2)
    result_doc['recorded_utc'] = now()
    atomic(td / 'ideation-tournament.json', result_doc)
    summary_row = {
        'turn_id': td.name,
        'recorded_utc': result_doc['recorded_utc'],
        'mocked': bool(result_doc.get('mocked')),
        'recommended_candidates': [
            (c.get('family_id') if isinstance(c, dict) else str(c))
            for c in (result_doc.get('recommended_candidates') or [])[:4]
        ],
        'rejected_conservative_traps': (result_doc.get('rejected_conservative_traps') or [])[:4],
    }
    if smod is not None and hasattr(smod, 'locked_append_jsonl'):
        smod.locked_append_jsonl(IDEATION_TOURNAMENTS, summary_row)
    else:
        with IDEATION_TOURNAMENTS.open('a', encoding='utf-8') as fh:
            fh.write(json.dumps(summary_row, ensure_ascii=False) + '\n')
    return result_doc


def _load_insightpro_module():
    try:
        return _lc.load_sibling(__file__, 'insightpro-client.py', _MOD_CACHE)
    except OSError:
        return None


def _prefetch_ideation_literature(fields, strategy, cards, root=Path('.')):
    """Retrieve local literature notes + InsightPro mechanism/paper cards BEFORE candidate ranking."""
    out = {'local_notes': [], 'queries': [], 'entries': [], 'paper_cards': [], 'errors': []}
    lit_dir = Path(root) / 'literature'
    if lit_dir.is_dir():
        notes = sorted(
            [lp for lp in lit_dir.glob('*.md') if lp.is_file()],
            key=lambda lp: (-lp.stat().st_mtime, lp.as_posix()),
        )[:3]
        for lp in notes:
            raw = text(lp, '').strip()
            if len(raw) >= 40:
                out['local_notes'].append({'path': lp.as_posix(), 'excerpt': excerpt(raw, 1200)[0]})

    if os.environ.get('LEMVO_DISABLE_PREFETCH_INSIGHTPRO') == '1':
        return out
    ip_mod = _load_insightpro_module()
    if ip_mod is None or not hasattr(ip_mod, 'InsightProClient'):
        return out

    queries = []
    for c in (cards or []):
        if not isinstance(c, dict):
            continue
        if c.get('kind') == 'ANOMALY_PROBLEM' and c.get('statement'):
            q = str(c['statement']).strip()[:180]
            if q and q not in queries:
                queries.append(q)
            if len(queries) >= 2:
                break
    if not queries:
        pobj = first(fields, ['project.objective', 'project.question', 'objective', 'question'])
        if pobj:
            queries.append(str(pobj).strip()[:180])
    if not queries:
        return out
    out['queries'] = queries

    try:
        timeout_s = max(2, int(os.environ.get('LEMVO_INSIGHTPRO_PREFETCH_TIMEOUT_SEC') or 6))
        client = ip_mod.InsightProClient(root=root, timeout=timeout_s, retries=0)
    except Exception as exc:
        out['errors'].append(str(exc))
        return out

    seen_eids = set()
    cand_pids = []
    for q in queries[:2]:
        try:
            col = client.collide(q, limit=6)
            for row in (col.get('data') or [])[:4]:
                eid = str(row.get('id') or '').strip()
                if eid and eid not in seen_eids:
                    seen_eids.add(eid)
                    out['entries'].append({
                        'id': eid,
                        'kind': row.get('kind'),
                        'unit': row.get('unit'),
                        'statement': str(row.get('statement') or '')[:320],
                        'mechanism': str(row.get('mechanism') or '')[:260],
                        'scope': str(row.get('scope') or '')[:180],
                        'supporting_papers': (row.get('supporting_papers') or [])[:4],
                    })
                    if len(out['entries']) <= 2:
                        try:
                            client.entry(eid)
                        except Exception:
                            pass
                    for sp in (row.get('supporting_papers') or [])[:2]:
                        sps = str(sp).strip()
                        if sps.isdigit() and sps not in cand_pids:
                            cand_pids.append(sps)
        except Exception as exc:
            out['errors'].append('%s: %s' % (q[:40], exc))
            break

    if cand_pids:
        try:
            resp = client.papers_batch(cand_pids[:4])
            data = resp.get('data') if isinstance(resp, dict) else None
            plist = data.get('papers') if isinstance(data, dict) else data
            for p in (plist or [])[:4]:
                if not isinstance(p, dict):
                    continue
                prob = p.get('problem') if isinstance(p.get('problem'), dict) else {}
                ins = p.get('insight') if isinstance(p.get('insight'), dict) else {}
                out['paper_cards'].append({
                    'paper_id': str(p.get('paper_id') or p.get('id') or ''),
                    'arxiv': p.get('arxiv'),
                    'title': str(p.get('title') or '')[:180],
                    'mechanism': str(ins.get('mechanism') or '')[:260],
                    'works_when': ins.get('works_when'),
                    'fails_when': ins.get('fails_when'),
                    'novelty_relative': ins.get('novelty_relative'),
                    'prior_attempts': (prob.get('prior_attempts') or [])[:3],
                })
        except Exception as exc:
            out['errors'].append('papers_batch: %s' % exc)
    return out


def _derive_blueprint_task(decision, norm):
    """Build concrete executable experiment/diagnostic specification directly from a verified decision."""
    if not isinstance(norm, dict):
        return '', 'experiment'
    if decision in ('INCUBATE_T2_T3', 'PIVOT_ARCHITECTURE'):
        sel = norm.get('selected_candidate') if isinstance(norm.get('selected_candidate'), dict) else {}
        fid = str(sel.get('family_id') or 'blueprint_candidate').strip()
        tier = str(sel.get('intervention_tier') or 'T2').strip()
        layer = str(sel.get('intervention_layer') or '').strip()
        op_diff = str(sel.get('operator_diff') or norm.get('summary') or '').strip()[:260]
        pred = str(sel.get('falsifiable_prediction') or '').strip()[:200]
        fail_c = str(sel.get('failure_conditions') or '').strip()[:180]
        delta = sel.get('delta_vs_neighbor') if isinstance(sel.get('delta_vs_neighbor'), dict) else {}
        comp = str(delta.get('closest_prior_work') or 'current anchor').strip()[:120]
        task_txt = 'Execute blueprint %s (%s, %s): %s | Direct comparator: %s | Prediction: %s | Failure criteria: %s' % (
            fid, tier, layer or 'structural', op_diff, comp, pred or 'see .lemvo-active-blueprint.json',
            fail_c or 'see .lemvo-active-blueprint.json',
        )
        return task_txt[:700], 'experiment'
    if decision == 'CAUSAL_DIAGNOSE':
        dpred = str(norm.get('discriminating_prediction') or norm.get('falsifiable_prediction') or norm.get('summary') or '').strip()[:360]
        return ('Execute discriminating causal diagnostic: %s (report which hypothesis this separates before choosing next mechanism)' % dpred)[:700], 'analysis'
    if decision == 'ENTER_PAPER_MATRIX':
        pm = norm.get('paper_matrix') if isinstance(norm.get('paper_matrix'), dict) else {}
        wins = ', '.join(str(x) for x in (pm.get('winning_comparator_runs') or [])[:4]) or 'verified winner'
        dp = pm.get('direct_parent_comparator')
        dp_s = json.dumps(dp, ensure_ascii=False)[:140] if isinstance(dp, dict) else str(dp or '')[:140]
        mc = str(pm.get('missing_critical_comparison') or pm.get('second_backbone_plan') or '').strip()[:240]
        if isinstance(pm.get('ablation_plan'), list) and not mc:
            mc = ', '.join(str(x) for x in pm['ablation_plan'][:3])[:240]
        task_txt = 'Execute paper-matrix missing critical comparison (%s) on winning=[%s]%s and update paper/EVIDENCE_MATRIX.md' % (
            mc or 'claim-scoped comparator', wins,
            (' vs direct_parent=%s' % dp_s) if dp_s else '',
        )
        return task_txt[:700], 'paper_matrix'
    return '', 'experiment'


def _blueprint_payload(td_name, decision, norm):
    task_txt, derived_kind = _derive_blueprint_task(decision, norm)
    if not task_txt:
        return None
    sel = norm.get('selected_candidate') if isinstance(norm.get('selected_candidate'), dict) else {}
    return {
        'schema': 'lemvo-active-blueprint',
        'schema_version': VERSION,
        'status': 'pending_execution',
        'turn_id': td_name,
        'decision': decision,
        'family_id': str(sel.get('family_id') or ''),
        'derived_kind': derived_kind,
        'derived_next_task': task_txt,
        'summary': norm.get('summary'),
        'bottleneck_diagnosis': norm.get('bottleneck_diagnosis'),
        'selected_candidate': norm.get('selected_candidate'),
        'discriminating_prediction': norm.get('discriminating_prediction') or norm.get('falsifiable_prediction'),
        'paper_matrix': norm.get('paper_matrix'),
        'evidence_refs': norm.get('evidence_refs'),
        'updated_utc': now(),
    }


def _active_blueprint_for_dispatch(last, origin, objective):
    """Return pending blueprint when no explicit post-blueprint override or matching handoff already covers it."""
    if os.environ.get('LEMVO_MESSAGE_KIND') == 'user':
        return None, False
    bp = load(ACTIVE_BLUEPRINT, None)
    if not isinstance(bp, dict) or bp.get('status') != 'pending_execution' or not bp.get('derived_next_task'):
        return None, False
    last_tid = str(last.get('turn_id') or '') if isinstance(last, dict) else ''
    bp_tid = str(bp.get('turn_id') or '')
    worker_explicit = bool(
        origin and (
            origin == 'previous-work-result.next_task'
            or origin.startswith('runtime-event+previous-work-result.next_task')
        )
    )
    if worker_explicit:
        obj_low = str(objective or '').lower()
        fam_low = str(bp.get('family_id') or '').strip().lower()
        dec = str(bp.get('decision') or '')
        matches_bp = bool(
            (fam_low and fam_low in obj_low)
            or (dec == 'ENTER_PAPER_MATRIX' and ('matrix' in obj_low or 'evidence_matrix' in obj_low or 'parent' in obj_low))
            or (dec == 'CAUSAL_DIAGNOSE' and ('diagnos' in obj_low or 'causal' in obj_low or 'discriminat' in obj_low))
        )
        if matches_bp or (last_tid and bp_tid and last_tid != bp_tid):
            return bp, False
    return bp, True


def _active_job_blocks_ideation(raw_jobs, objective, branch, last):
    """Only block ideation when a running job belongs to this branch or has no distinct sibling scope."""
    if not _has_active_job(raw_jobs):
        return False
    reconciled = _load_fresh_jobstates(raw_jobs)
    rows = reconciled if reconciled is not None else raw_jobs
    running_rows = []
    for r in rows or ():
        if not isinstance(r, dict):
            continue
        st = str(r.get('status') or '').strip().lower()
        if st in ('running', 'pending', 'queued', 'active') or r.get('producer_alive'):
            running_rows.append(r)
    if not running_rows:
        running_rows = list(raw_jobs or ())
    if not running_rows:
        return False

    cur_tokens = set()
    for s in (branch, (last.get('family_id') if isinstance(last, dict) else ''), objective):
        for tok in re.findall(r'[a-z0-9]{3,}', str(s or '').lower()):
            if tok not in ('the', 'and', 'for', 'with', 'run', 'next', 'task', 'research', 'experiment', 'tweak', 'alpha'):
                cur_tokens.add(tok)

    for j in running_rows:
        jid = str(j.get('run_id') or j.get('job_id') or '').strip()
        jb = str(j.get('branch') or j.get('method_branch') or j.get('family_id') or '').strip().lower()
        is_explicit_parallel = bool(j.get('parallel_branch'))
        if not jb and not is_explicit_parallel:
            # Look up raw job metadata in case reconciled jobstates omitted family_id/branch
            for rj in raw_jobs or ():
                if isinstance(rj, dict) and str(rj.get('run_id') or rj.get('job_id') or '').strip() == jid:
                    jb = str(rj.get('branch') or rj.get('method_branch') or rj.get('family_id') or '').strip().lower()
                    is_explicit_parallel = bool(rj.get('parallel_branch'))
                    break
        if not jb and not is_explicit_parallel:
            return True
        if not cur_tokens:
            return True
        j_tokens = set(re.findall(r'[a-z0-9]{3,}', (jb + ' ' + str(j.get('name') or '') + ' ' + jid).lower()))
        if cur_tokens & j_tokens:
            return True
    return False


def _select_ideation_mode(strategy, base_gate_eligible, has_pending_receipts, graduation_suppressed, macro_review_active):
    """Determine v3.1 ideation checkpoint mode and individual signal flags."""
    out = {
        'ideation_mode': None,
        'ideation_checkpoint_triggered': False,
        'ideation_harvest_gate': False,
        'idea_gate_rejection_triggered': False,
        'paper_matrix_triggered': False,
        't1_locked': False,
        'smoke_churn_triggered': False,
        'tension_anomaly_triggered': False,
        'idea_cadence_triggered': False,
    }
    if not isinstance(strategy, dict) or not base_gate_eligible:
        return out
    ic_mode = str(strategy.get('effective_idea_checkpoint_mode') or 'auto').lower()
    t1_armed = bool(strategy.get('t1_quota_gate_armed') is True)
    smoke_armed = bool(strategy.get('smoke_churn_armed') is True)
    cadence_armed = bool(strategy.get('idea_cadence_armed') is True)
    pm_armed = bool(strategy.get('paper_matrix_armed') is True)
    tension_armed = bool(strategy.get('tension_anomaly_armed') is True and ic_mode == 'gate')
    rej_armed = bool(strategy.get('idea_gate_rejection_armed') is True)
    if graduation_suppressed:
        return out
    if has_pending_receipts:
        out['ideation_harvest_gate'] = bool(t1_armed or smoke_armed or cadence_armed or pm_armed or tension_armed)
        return out
    out['idea_gate_rejection_triggered'] = rej_armed
    out['paper_matrix_triggered'] = pm_armed
    out['t1_locked'] = bool(t1_armed or smoke_armed)
    out['smoke_churn_triggered'] = smoke_armed
    out['tension_anomaly_triggered'] = tension_armed
    out['idea_cadence_triggered'] = cadence_armed
    mode = None
    if rej_armed:
        rej = strategy.get('pending_idea_gate_rejection') or {}
        prev_plan = load(Path('turns') / str(rej.get('turn_id') or '') / 'context-plan.json', {}) if rej.get('turn_id') else {}
        prev_mode = prev_plan.get('ideation_mode') if isinstance(prev_plan, dict) else None
        if prev_mode in ('paper_matrix', 'hard_pivot', 'idea_checkpoint'):
            mode = prev_mode
        elif pm_armed:
            mode = 'paper_matrix'
        elif t1_armed or smoke_armed or macro_review_active:
            mode = 'hard_pivot'
        else:
            mode = 'idea_checkpoint'
    elif pm_armed:
        mode = 'paper_matrix'
    elif t1_armed or smoke_armed:
        mode = 'hard_pivot'
    elif tension_armed or cadence_armed:
        mode = 'idea_checkpoint'
    out['ideation_mode'] = mode
    out['ideation_checkpoint_triggered'] = bool(mode is not None)
    return out


def _build_ideation_checkpoint_prompt(td, ideation_mode, strategy, cards, tournament, idea_rej, t1_locked, deferred_objective, prefetched_lit=None):
    """Build actionable de-anchored prompt block for v3.1 ideation / paper-matrix checkpoints."""
    base_dir = Path(__file__).resolve().parent
    ip_tool = base_dir / 'insightpro-client.py'
    ps_tool = base_dir / 'paper-search.py'
    ig_tool = base_dir / 'idea-gate.py'
    ip_cmd = 'python3 %s' % str(ip_tool) if ip_tool.is_file() else 'python3 insightpro-client.py'
    ps_cmd = 'python3 %s' % str(ps_tool) if ps_tool.is_file() else 'python3 paper-search.py'
    ig_cmd = 'python3 %s' % str(ig_tool) if ig_tool.is_file() else 'python3 idea-gate.py'
    dec_path = str(td / 'idea-decision.json')
    t1_flag = ' --t1-locked' if t1_locked else ''

    blocks = []
    if idea_rej and isinstance(strategy.get('pending_idea_gate_rejection'), dict):
        rej = strategy['pending_idea_gate_rejection']
        errs = '\n'.join('  - %s' % e for e in (rej.get('errors') or []))
        blocks.append(
            'IDEA_GATE_REJECTION (retry %d/2 from prior turn %s):\n'
            'Previous idea-decision.json failed deterministic gate verification and did NOT reset ideation cooldown:\n%s\n'
            'Repair EVERY listed defect before exiting this turn.' % (
                int(rej.get('retry_count') or 1), rej.get('turn_id', '?'), errs,
            )
        )

    if ideation_mode == 'paper_matrix':
        vpass = ', '.join((strategy.get('verified_pass_runs') or [])[:6]) or 'see ledger'
        blocks.append(
            'PAPER_MATRIX_CHECKPOINT (verified_pass_runs=[%s]; deferred=%s):\n'
            '- Build `paper/EVIDENCE_MATRIX.md` connecting the core claim -> real winning runs -> direct parent comparator -> missing critical comparison.\n'
            '- Explicitly separate FULL-METHOD gain vs baseline from INCREMENTAL DELTA vs direct parent (do NOT conflate them; e.g., if incremental gain over direct parent is within noise, identify whether latency/efficiency/held-out confirmation is the missing critical experiment).\n'
            '- Provide either claim-focused (`direct_parent_comparator` + `missing_critical_comparison`, plus any unique `cross_benchmarks_plan` / `ablation_plan`) OR full multi-backbone plan in `%s` with `"decision":"ENTER_PAPER_MATRIX"`.'
            % (vpass, str(deferred_objective or '')[:240], dec_path)
        )
    elif ideation_mode == 'hard_pivot':
        smoke_extra = ''
        if strategy.get('smoke_churn_armed'):
            smoke_fams = len(strategy.get('consecutive_smoke_fail_families') or [])
            recent_sm = ', '.join((strategy.get('smoke_fail_reasons_recent') or [])[-4:]) or 'see ledger'
            smoke_extra = (
                '\n- SMOKE_CHURN_BREAK (%d consecutive non-control smoke failures across %d families [%s] with 0 dev/test progression): '
                'Audit whether the LOCKED BASELINE itself fails or caps on that smoke screen! Never apply an absolute zero-cap / zero-defect smoke veto unless paired delta vs baseline degrades. '
                'First diagnose real-scale saved traces/trajectories to locate the failure mechanism, then implement ONE structural T3 intervention and evaluate it on full dev/dev500 (not another 5-image abort).'
                % (int(strategy.get('consecutive_smoke_failures') or 0), smoke_fams, recent_sm)
            )
        blocks.append(
            'HARD_PIVOT_IDEATION_CHECKPOINT (mode=hard_pivot, t1_locked=%s, non_t0=%d/%d, t1_window=%d/%d, smoke_churn=%s; deferred=%s):\n'
            '- ZERO GPU TRAINING/EVAL LAUNCHES IN THIS TURN until a non-conservative T2/T3 blueprint passes `idea-gate.py`.\n'
            '- History logs (`research-state.yaml`, `logs/experiments.jsonl`) were intentionally withheld from inline context to break anchoring.\n'
            '- EXPLOIT_BOUNDED is LOCKED/FORBIDDEN. You MUST compare >=2 structurally distinct candidates (at least ONE MUST be T3) and select a genuine T2 or T3 intervention addressing the physical/representation/objective bottleneck (NO reskinned T1 scalar/LR/weight/prompt wrappers).%s'
            % (
                str(t1_locked).lower(),
                int(strategy.get('non_t0_logical_since_checkpoint') or 0),
                int(strategy.get('idea_cadence_threshold') or 4),
                int(strategy.get('t1_window_count') or 0),
                int(strategy.get('t1_window_size') or 4),
                str(bool(strategy.get('smoke_churn_armed'))).lower(),
                str(deferred_objective or '')[:240],
                smoke_extra,
            )
        )
    else:
        blocks.append(
            'PROACTIVE_IDEATION_CHECKPOINT (mode=idea_checkpoint, cadence=%d/%d, tension_anomalies=%d; deferred=%s):\n'
            '- ZERO GPU TRAINING/EVAL LAUNCHES IN THIS TURN. Use only clean Charter + `.lemvo-cards.jsonl` empirical cards below.\n'
            '- Diagnose why recent mechanisms plateaued or why primary vs guard/cost metrics regressed (G04 anomaly attribution),\n'
            '  inspect the prefetched InsightPro/local literature below, compare >=2 structural candidates, and verify `idea-decision.json`.'
            % (
                int(strategy.get('non_t0_logical_since_checkpoint') or 0),
                int(strategy.get('idea_cadence_threshold') or 4),
                len(strategy.get('tension_anomalies') or []),
                str(deferred_objective or '')[:240],
            )
        )

    if isinstance(cards, list) and cards:
        card_lines = ['- [%s] (%s) %s' % (c.get('kind'), c.get('card_id'), str(c.get('statement') or '')[:220]) for c in cards[:10]]
        blocks.append('DISTILLED EMPIRICAL & ANOMALY CARDS (.lemvo-cards.jsonl):\n' + '\n'.join(card_lines))

    if isinstance(prefetched_lit, dict) and (prefetched_lit.get('paper_cards') or prefetched_lit.get('entries') or prefetched_lit.get('local_notes')):
        blocks.append(
            'PREFETCHED LITERATURE & INSIGHTPRO PAPER CARDS (fetched BEFORE candidate ranking):\n'
            + json.dumps({
                'queries': prefetched_lit.get('queries') or [],
                'paper_cards': (prefetched_lit.get('paper_cards') or [])[:3],
                'entries': (prefetched_lit.get('entries') or [])[:3],
                'local_notes': [n.get('path') for n in (prefetched_lit.get('local_notes') or [])],
            }, ensure_ascii=False, indent=2)[:3500]
        )

    if isinstance(tournament, dict):
        blocks.append(
            'DUAL-EXPLORER (G02 vs G03/G05 T3) & ANTI-CONSERVATIVE PI TOURNAMENT RESULT:\n'
            + json.dumps({
                'recommended_candidates': (tournament.get('recommended_candidates') or [])[:3],
                'recommended_insightpro_queries': (tournament.get('recommended_insightpro_queries') or [])[:4],
                'rejected_conservative_traps': (tournament.get('rejected_conservative_traps') or [])[:4],
                'rationale': tournament.get('rationale', ''),
            }, ensure_ascii=False, indent=2)[:3500]
        )

    blocks.append(
        'TWO-HOP INSIGHTPRO + LOCAL LITERATURE WORKFLOW:\n'
        '1. Note: citing a paper_id in evidence_refs requires opening the real paper card via `papers` / `paper`, not merely an entry.\n'
        '2. Cross-domain or targeted lookup: `%s domains --q "<keywords>" --limit 8` | `%s collide --anomaly "<anomaly>" --exclude-domain "<same_domain>" --limit 10`\n'
        '3. Fetch real paper cards (records verified SHA-256 evidence in `.lemvo-evidence/ledger.jsonl`):\n'
        '   `%s entry <entry_id>` and `%s papers <paper_id_1> <paper_id_2>` (or cite verified non-empty local `literature/*.md`).\n'
        '4. Read full method/loss sections before coding: `%s read <arxiv_id> --mode full --section "Method|Loss|Algorithm" --save literature/<slug>.md`'
        % (ip_cmd, ip_cmd, ip_cmd, ip_cmd, ps_cmd)
    )

    if ideation_mode == 'paper_matrix':
        schema_txt = (
            '{"decision":"ENTER_PAPER_MATRIX","summary":"...",'
            '"evidence_refs":{"insightpro_entry_ids":["..."],"insightpro_paper_ids":["..."],"literature_files":["literature/..."]},'
            '"paper_matrix":{"winning_comparator_runs":["..."],'
            '"direct_parent_comparator":"<direct parent name + exact delta separation>",'
            '"missing_critical_comparison":"<single most informative next comparison/measurement>",'
            '"cross_benchmarks_plan":["bench1"],"ablation_plan":["..."]}}'
        )
    else:
        schema_txt = (
            '{"decision":"INCUBATE_T2_T3|PIVOT_ARCHITECTURE|CAUSAL_DIAGNOSE|EXPLOIT_BOUNDED",'
            '"summary":"...",'
            '"bottleneck_diagnosis":{"bottleneck_layer":"<VALID_LAYER>","evidence":"...","stalled_unaligned_layers":["..."]},'
            '"candidates_evaluated":[{"family_id":"...","intervention_tier":"T2|T3","intervention_layer":"..."}],'
            '"selected_candidate":{"family_id":"...","intervention_tier":"T2|T3","challenged_assumption":"...",'
            '"operator_diff":"<concrete structural/layer/data/objective diff; NOT LR/weight/prompt>","intervention_layer":"...",'
            '"falsifiable_prediction":"...","failure_conditions":"...",'
            '"delta_vs_neighbor":{"closest_prior_work":"...","borrowed_mechanism":"...","concrete_delta":"...","prior_pitfall_avoided":"..."},'
            '"minimum_viable_dose":{"is_training":true,"train_examples_min":400,"benchmark_eval_size":2000,"eval_units_min":50,"rationale":"..."}},'
            '"evidence_refs":{"insightpro_entry_ids":["..."],"insightpro_paper_ids":["..."],"literature_files":["literature/..."]}}'
        )

    blocks.append(
        'DETERMINISTIC IDEA-GATE SELF-VERIFICATION (MANDATORY BEFORE EXIT):\n'
        '- Valid layers: `input_view_or_crop`, `internal_representation_or_attention`, `training_data_scale_or_objective`, '
        '`multi_stage_architecture`, `decoding_distribution_calibration`, `evaluation_or_benchmark_matrix`.\n'
        '- Write `%s` matching:\n  %s\n'
        '- Run deterministic gate verifier until exit 0:\n'
        '  `%s verify %s --root . --mode %s%s`'
        % (dec_path, schema_txt, ig_cmd, dec_path, ideation_mode, t1_flag)
    )
    return '\n\n'.join(blocks)


def _run_pi_arbiter_if_needed(td, engine, objective, branch, branch_kind, fields, strategy, jobs, pending_receipts, smod, run_pi_arbiter=False):
    if not isinstance(strategy, dict):
        return None
    pi_mode = str(strategy.get('pi_arbiter_mode') or os.environ.get('LEMVO_PI_ARBITER_MODE') or 'on_demand').lower()
    if pi_mode == 'off':
        return None
    mock_spec = os.environ.get('LEMVO_PI_MOCK_VERDICT_JSON')
    if not run_pi_arbiter and not mock_spec:
        return None
    if os.environ.get('LEMVO_MESSAGE_KIND') == 'user':
        return None

    rev = list(strategy.get('review_required_groups') or [])
    dorm = list(strategy.get('dormant_groups') or [])
    pgs = strategy.get('prediction_groups') or {}
    matched_obj_pid = None
    if smod is not None and hasattr(smod, 'match_text_to_prediction_group'):
        matched_obj_pid = smod.match_text_to_prediction_group(objective, strategy)
        if not matched_obj_pid and branch:
            matched_obj_pid = smod.match_text_to_prediction_group(str(branch), strategy)

    triggered = []
    trigger_reasons = []
    if rev:
        triggered.extend(rev)
        trigger_reasons.append('review_required:' + ','.join(rev))
    if matched_obj_pid and matched_obj_pid in dorm:
        if matched_obj_pid not in triggered:
            triggered.append(matched_obj_pid)
        trigger_reasons.append('proposed_hits_dormant:' + matched_obj_pid)
    if len(dorm) >= 2 and int(strategy.get('incremental_streak') or 0) >= 10:
        for dp in dorm:
            if dp not in triggered:
                triggered.append(dp)
        trigger_reasons.append('multi_dormant_plateau')
    if pi_mode == 'always' and not triggered and pgs:
        triggered = sorted(pgs.keys())[:3]
        trigger_reasons.append('always_mode')
    if not triggered:
        return None

    ev_digests = {pid: (pgs.get(pid) or {}).get('evidence_digest', '') for pid in sorted(triggered)}
    active_jobs_sig = _active_jobs_signature(jobs)
    receipts_sig = _pending_receipts_signature(pending_receipts)
    unstarted_sig = sorted(str(u.get('id') or '') for u in (strategy.get('unstarted_queue_items') or [])[:12] if isinstance(u, dict))
    ctx_src = {
        'active_jobs': active_jobs_sig,
        'pending_receipts': receipts_sig,
        'unstarted_queue': unstarted_sig,
    }
    context_digest = hashlib.sha256(
        json.dumps(ctx_src, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:16]
    prop_src = {
        'triggered': sorted(triggered),
        'evidence_digests': ev_digests,
        'proposed_objective': ' '.join(str(objective or '').split()),
        'context_digest': context_digest,
    }
    proposal_digest = hashlib.sha256(
        json.dumps(prop_src, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:16]

    existing_verdicts = smod.load_pi_verdicts(Path('.')) if (smod is not None and hasattr(smod, 'load_pi_verdicts')) else []
    for old_v in reversed(existing_verdicts):
        old_dec = old_v.get('decision')
        if old_dec not in VALID_PI_DECISIONS:
            continue
        exact_match = (old_v.get('proposal_digest') == proposal_digest)
        if exact_match and old_dec == 'WAIT_INFLIGHT':
            if pending_receipts or not active_jobs_sig or old_v.get('context_digest') != context_digest:
                exact_match = False
        fallback_dormant_match = (
            not exact_match
            and old_v.get('evidence_digests') == ev_digests
            and old_dec in ('DORMANT_AND_PIVOT', 'REQUEST_USER_DECISION')
            and not pending_receipts
            and (
                old_v.get('context_digest') is None
                or old_v.get('context_digest') == context_digest
            )
            and (
                trigger_reasons == ['multi_dormant_plateau']
                or (matched_obj_pid and matched_obj_pid in (old_v.get('dormant_prediction_ids') or []))
            )
        )
        if exact_match or fallback_dormant_match:
            cached = dict(old_v)
            cached['reused_cached'] = True
            cached['current_trigger_reasons'] = trigger_reasons
            cached['matched_obj_pid'] = matched_obj_pid
            if trigger_reasons == ['multi_dormant_plateau'] and _pi_verdict_already_delivered(cached, td):
                return None
            atomic(td / 'pi-verdict.json', cached)
            return cached

    mv_ctx = None
    if smod is not None and hasattr(smod, 'assess_proposal_marginal_value'):
        try:
            mv_ctx = smod.assess_proposal_marginal_value(objective, strategy, root=Path('.'), branch=branch, kind=branch_kind)
        except Exception:
            mv_ctx = None

    charter_raw = text('CHARTER.md', '')
    charter_excerpt, _ = excerpt(charter_raw, 3500) if charter_raw else ('(no CHARTER.md)', False)
    scoped_fams = {}
    for fid, fdata in (strategy.get('families') or {}).items():
        if not isinstance(fdata, dict):
            continue
        scoped_fams[fid] = {
            'status': fdata.get('status'),
            'completed_runs': fdata.get('completed_runs'),
            'best_metric': fdata.get('best_metric'),
            'best_by_scope': fdata.get('best_by_scope'),
            'charter_target_met': fdata.get('charter_target_met'),
            'verified_pass_runs': fdata.get('verified_pass_runs'),
            'cost_notes': fdata.get('cost_notes'),
            'efficiency_gains': fdata.get('efficiency_gains'),
        }
    packet = {
        'turn_id': td.name,
        'proposal_digest': proposal_digest,
        'context_digest': context_digest,
        'trigger_reasons': trigger_reasons,
        'project_objective': first(fields, ['project.objective', 'project.question', 'objective', 'question']),
        'charter_excerpt': charter_excerpt,
        'proposed_next_task': {'kind': branch_kind, 'objective': objective, 'matched_prediction': matched_obj_pid},
        'marginal_value': mv_ctx,
        'verified_pass_runs': strategy.get('verified_pass_runs') or [],
        'promising_bounded_groups': strategy.get('promising_bounded_groups') or [],
        'review_required_groups': rev,
        'dormant_groups': dorm,
        'prediction_groups': {
            pid: {
                'status': g.get('status'),
                'claim': g.get('claim'),
                'logical_attempts': g.get('logical_attempts'),
                'effective_budget': g.get('effective_budget'),
                'logical_exp_ids': g.get('logical_exp_ids'),
                'positive_ci_splits': g.get('positive_ci_splits'),
                'efficiency_gains': g.get('efficiency_gains'),
                'cost_notes': g.get('cost_notes'),
                'quality_or_zero_switch_failures': g.get('quality_or_zero_switch_failures'),
                'evidence_digest': g.get('evidence_digest'),
            }
            for pid, g in pgs.items()
        },
        'scoped_families': scoped_fams,
        'active_jobs': jobs,
        'active_job_telemetry': strategy.get('active_job_telemetry') or [],
        'unstarted_queue_items': strategy.get('unstarted_queue_items') or [],
        'executable_options': strategy.get('executable_options') or [],
        'unharvested_eval_files': strategy.get('unharvested_eval_files') or [],
        'unvalidated_candidate_scripts': strategy.get('unvalidated_candidate_scripts') or [],
        'pending_receipts': pending_receipts,
    }
    atomic(td / 'pi-arbiter-packet.json', packet)
    prompt_txt = (
        'You are the Independent Research PI Second-Opinion Arbiter. You have NO prior conversation baggage.\n'
        'Inspect ONLY the verified scoped evidence packet below and make an unbiased marginal-value allocation judgment.\n\n'
        'Rules:\n'
        '1. Never discard or dormant a sibling prediction that already has verified charter passes, positive paired CI splits, or >=15% measured latency/cost gains (e.g. promising_bounded_groups).\n'
        '2. Weigh sunk cost vs remaining cost using `marginal_value` and `active_job_telemetry`: distinguish a cheap matched evaluation of already-trained checkpoints from launching a fresh multi-seed training batch, and avoid selecting a lucky single-seed dev winner to validate on the same dev.\n'
        '3. Prioritize updating or cancelling 0-sunk-cost `unstarted_queue_items` over killing healthy authorized in-flight jobs; never kill authorized long jobs solely for wall-clock duration, slow-kernel logs, or a single dev negative.\n'
        '4. When `executable_options` / `unvalidated_candidate_scripts` show an already-coded method waiting behind long baselines, consider allocating an idle authorized GPU to a bounded matched first-validation run while keeping running baselines undisturbed.\n'
        '5. Mark `dormant_prediction_ids` as DORMANT_AND_PIVOT when multiple cross-name attempts (>=4 logical variants/diagnostics) repeated the same underlying prediction with zero quality breakthroughs, zero efficiency gains, or zero-switch / quality failures.\n'
        '6. If choosing ALLOW_BOUNDED_PROBE, specify a concrete falsifiable end-condition; if fixed CHARTER constraints appear exhausted across multiple independent predictions, choose REQUEST_USER_DECISION with concrete relaxation options.\n'
        '7. Reply with STRICT JSON ONLY (no markdown prose outside JSON) matching:\n'
        '{"decision":"ALLOW_BOUNDED_PROBE|DORMANT_AND_PIVOT|WAIT_INFLIGHT|REQUEST_USER_DECISION",'
        '"target_prediction_id":"<id>","dormant_prediction_ids":["..."],"preserve_prediction_ids":["..."],'
        '"bounded_extra_attempts":2,"approved_next_action":"<concrete single action>","rationale":"<concise justification>",'
        '"user_escalation_options":["..."]}\n\n'
        'PACKET_JSON:\n' + json.dumps(packet, ensure_ascii=False, indent=2)
    )
    atomic(td / 'pi-arbiter-prompt.md', prompt_txt)

    verdict = None
    usage = {'input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0}
    t0 = time.time()
    if mock_spec:
        verdict = _load_mock_json(mock_spec)
    else:
        timeout_sec = max(15, int(os.environ.get('LEMVO_PI_TIMEOUT_SEC') or 180))
        verdict, usage = _invoke_readonly_cli(engine, prompt_txt, timeout_sec, td / 'pi-error.log')

    if not isinstance(verdict, dict) or verdict.get('decision') not in VALID_PI_DECISIONS:
        return None
    verdict = dict(verdict)
    verdict['proposal_digest'] = proposal_digest
    verdict['context_digest'] = context_digest
    verdict['evidence_digests'] = ev_digests
    verdict['trigger_reasons'] = trigger_reasons
    target_pid = verdict.get('target_prediction_id') or (triggered[0] if triggered else '')
    verdict['target_prediction_id'] = target_pid
    verdict['at_attempts'] = int((pgs.get(target_pid) or {}).get('logical_attempts') or 0)
    verdict['recorded_utc'] = now()
    verdict['elapsed_sec'] = round(time.time() - t0, 2)
    verdict['reused_cached'] = False
    usage['elapsed_sec'] = verdict['elapsed_sec']
    usage['engine'] = engine
    usage['called_model'] = not bool(mock_spec)
    atomic(td / 'pi-usage.json', usage)
    atomic(td / 'pi-verdict.json', verdict)
    if smod is not None and hasattr(smod, 'locked_append_jsonl'):
        smod.locked_append_jsonl(PI_VERDICTS, verdict)
    else:
        with PI_VERDICTS.open('a', encoding='utf-8') as fh:
            fh.write(json.dumps(verdict, ensure_ascii=False) + '\n')
    _update_hypothesis_ledger(smod, verdict, packet, proposal_digest)
    return verdict


def prepare(td, source, target, engine='codex', session_file='.autoloop-session-id', run_pi_arbiter=False):
    td = Path(td)
    td.mkdir(parents=True, exist_ok=True)
    current_sid = text(session_file).strip()
    previous = load(CONTEXT, {})
    previous = previous if isinstance(previous, dict) else {}
    fields, p = state_fields(), policy()
    phase = first(fields, ['research_plan.stage', 'campaign.phase', 'project.phase',
                           'current_phase', 'phase', 'stage'], '')
    branch = first(fields, ['research_plan.method_branch', 'research_plan.branch',
                            'project.method_branch', 'method_branch'], '')
    last = load(LAST_RESULT, {})
    objective, origin, kind = next_task(fields, source, last)
    phase = str(phase or '')
    branch = str(branch or '')
    kind = kind or ('research' if not phase else phase)
    initial_kind_low = str(kind or '').lower()
    fixed_protocol_task = bool(
        phase.lower() == 'confirmation'
        or initial_kind_low in ('confirmation', 'replication', 'reproduction')
    )
    action, reason = choose_session(previous, current_sid, engine, phase, branch, p)
    smod = _load_strategy_module()
    strategy = None
    if smod is not None:
        try:
            strategy = smod.analyze(Path('.'))
        except Exception:
            strategy = None
    has_strategy_data = bool(strategy and (
        strategy.get('total_experiments', 0) > 0
        or strategy.get('job_history_runs', 0) >= 3
        or strategy.get('engineering_smoke_runs', 0) > 0
        or bool(strategy.get('prediction_groups'))
        or (strategy.get('portfolio') or {}).get('slots')
        or strategy.get('latest_failure_taxonomy')
    ))
    jobs = jobs_context()
    pending_receipts = pending_receipts_context()
    has_pending_receipts = bool(pending_receipts)
    raw_jobs = _raw_jobs_list()
    active_job_running = _has_active_job(raw_jobs)
    branch_blocked_by_job = _active_job_blocks_ideation(raw_jobs, objective, branch, last)
    dag_handoff_override = bool(active_job_running and _dag_handoff_override(last, raw_jobs, pending_receipts))

    active_bp = None
    bp_override = False
    if os.environ.get('LEMVO_MESSAGE_KIND') != 'user':
        active_bp, bp_override = _active_blueprint_for_dispatch(last, origin, objective)
        if active_bp is not None and bp_override and not fixed_protocol_task:
            objective = active_bp['derived_next_task']
            origin = 'active-blueprint:' + str(active_bp.get('turn_id') or '')
            kind = active_bp.get('derived_kind') or 'experiment'

    pi_verdict = None
    if has_strategy_data:
        pi_verdict = _run_pi_arbiter_if_needed(
            td, engine, objective, branch, kind, fields, strategy, jobs,
            pending_receipts, smod, run_pi_arbiter=run_pi_arbiter,
        )
        if pi_verdict and not pi_verdict.get('reused_cached') and smod is not None:
            try:
                strategy = smod.analyze(Path('.'))
            except Exception:
                pass
    strategy_mode = str((strategy or {}).get('macro_review_mode') or 'advisory').lower()
    plateau_ready = bool(
        strategy
        and strategy.get('macro_review_armed') is True
        and os.environ.get('LEMVO_MESSAGE_KIND') != 'user'
        and not active_job_running
        and not fixed_protocol_task
    )
    thr_val = max(1, int((strategy or {}).get('macro_review_threshold') or 5))
    streak_rev = int((strategy or {}).get('streak_since_last_review') or 0)
    total_streak = int((strategy or {}).get('incremental_streak') or 0)
    has_sat_non_t0 = any(
        isinstance(fd, dict) and fd.get('status') == 'SATURATED'
        and any(t in ('T1', 'T2', 'T3') for t in (fd.get('tiers') or ()))
        for fd in ((strategy or {}).get('families') or {}).values()
    )
    has_non_t0_runs = any(
        int(((strategy or {}).get('tier_counts') or {}).get(t) or 0) > 0
        for t in ('T1', 'T2', 'T3')
    )
    base_gate_eligible = bool(
        strategy
        and os.environ.get('LEMVO_MESSAGE_KIND') != 'user'
        and not branch_blocked_by_job
        and not fixed_protocol_task
    )
    sandbox_grad_ready = bool(base_gate_eligible and strategy.get('sandbox_graduation_armed') is True)
    model_scale_grad_ready = bool(base_gate_eligible and strategy.get('model_scale_graduation_armed') is True)
    diag_churn_ready = bool(base_gate_eligible and strategy.get('diagnostic_churn_armed') is True)
    plateau_auto_escalated = bool(
        plateau_ready and strategy_mode != 'gate' and (
            (has_sat_non_t0 and (streak_rev >= max(8, 2 * thr_val) or total_streak >= max(8, 2 * thr_val)))
            or (has_non_t0_runs and total_streak >= max(12, 3 * thr_val))
        )
    )
    auto_escalated = bool(plateau_auto_escalated or sandbox_grad_ready or model_scale_grad_ready or diag_churn_ready)
    effective_strategy_mode = 'gate' if (strategy_mode == 'gate' or auto_escalated) else strategy_mode
    gate_ready = bool(plateau_ready or sandbox_grad_ready or model_scale_grad_ready or diag_churn_ready)
    macro_review_active = bool(gate_ready and effective_strategy_mode == 'gate' and not has_pending_receipts)
    macro_review_harvest_gate = bool(gate_ready and effective_strategy_mode == 'gate' and has_pending_receipts)
    macro_review_advisory = bool(plateau_ready and effective_strategy_mode != 'gate')
    sandbox_graduation_triggered = bool(sandbox_grad_ready and not has_pending_receipts)
    model_scale_graduation_triggered = bool(
        not sandbox_graduation_triggered and model_scale_grad_ready and not has_pending_receipts
    )
    diagnostic_churn_triggered = bool(
        not sandbox_graduation_triggered and not model_scale_graduation_triggered
        and diag_churn_ready and not has_pending_receipts
    )
    grad_suppressed = bool(sandbox_graduation_triggered or model_scale_graduation_triggered or diagnostic_churn_triggered)
    ic_info = _select_ideation_mode(strategy, base_gate_eligible, has_pending_receipts, grad_suppressed, macro_review_active)
    ideation_mode = ic_info['ideation_mode']
    ideation_checkpoint_triggered = ic_info['ideation_checkpoint_triggered']
    ideation_harvest_gate = ic_info['ideation_harvest_gate']
    idea_gate_rejection_triggered = ic_info['idea_gate_rejection_triggered']
    paper_matrix_triggered = ic_info['paper_matrix_triggered']
    t1_locked = ic_info['t1_locked']
    smoke_churn_triggered = bool(ic_info.get('smoke_churn_triggered'))
    tension_anomaly_triggered = ic_info['tension_anomaly_triggered']
    idea_cadence_triggered = ic_info['idea_cadence_triggered']
    cards = None
    prefetched_lit = None
    tournament = None
    deferred_objective = None
    pi_already_delivered = bool(
        isinstance(pi_verdict, dict)
        and pi_verdict.get('reused_cached')
        and _pi_verdict_already_delivered(pi_verdict, td)
    )
    if ideation_checkpoint_triggered:
        if smod is not None and hasattr(smod, 'distill_empirical_cards'):
            try:
                cards = smod.distill_empirical_cards(Path('.'), snapshot=strategy)
            except Exception:
                cards = []
        if ideation_mode in ('hard_pivot', 'idea_checkpoint'):
            prefetched_lit = _prefetch_ideation_literature(fields, strategy, cards or [], root=Path('.'))
            atomic(td / 'prefetched-literature.json', prefetched_lit)
        if ideation_mode == 'hard_pivot':
            tournament = _run_hard_pivot_tournament(
                td, engine, fields, strategy, cards or [], smod,
                run_pi_arbiter=run_pi_arbiter, prefetched_lit=prefetched_lit,
            )
        deferred_objective = objective
        kind = 'paper_matrix' if ideation_mode == 'paper_matrix' else 'ideation_checkpoint'
        if idea_gate_rejection_triggered:
            origin = 'runtime-idea-gate-retry'
            objective = 'IDEA_GATE_REJECTION_RETRY (%s): fix validation errors and write passing idea-decision.json' % ideation_mode
        elif ideation_mode == 'paper_matrix':
            origin = 'runtime-paper-matrix-checkpoint'
            objective = 'PAPER_MATRIX_CHECKPOINT: transition verified comparator wins into cross-backbone, multi-benchmark, SOTA baseline, and ablation evidence matrix'
        elif ideation_mode == 'hard_pivot':
            if smoke_churn_triggered:
                origin = 'runtime-smoke-churn-checkpoint'
                objective = 'HARD_PIVOT_SMOKE_CHURN_CHECKPOINT: break multi-family smoke-abortion loop; audit baseline on smoke screen, diagnose dev traces, and select T3 structural intervention'
            else:
                origin = 'runtime-hard-pivot-checkpoint'
                objective = 'HARD_PIVOT_IDEATION_CHECKPOINT: exit T1 sweep churn via cross-domain InsightPro collision and T2/T3 structural intervention (at least 1 T3)'
        else:
            origin = 'runtime-idea-checkpoint'
            objective = 'PROACTIVE_IDEATION_CHECKPOINT: distill anomaly/plateau evidence, retrieve cross-domain mechanisms, and select T2/T3 intervention'
        if p['mode'] != 'resume':
            action, reason = 'fresh', 'ideation-' + str(ideation_mode)
    elif macro_review_active:
        deferred_objective = objective
        kind = 'macro_review'
        if sandbox_graduation_triggered:
            origin = 'runtime-sandbox-graduation-gate'
            objective = (
                'SANDBOX_GRADUATION_GATE (toy/synthetic/micro-scale retention break): '
                'Identify what the repeated small checks leave unresolved about the project claim. '
                'Test it under the conditions the claim covers, using the agreed comparison. '
                'If a synthetic task is itself the target, retain it and test an informative case within it.'
            )
            if p['mode'] != 'resume':
                action, reason = 'fresh', 'sandbox-graduation-gate'
        elif model_scale_graduation_triggered:
            origin = 'runtime-model-scale-graduation-gate'
            objective = (
                'MODEL_SCALE_GRADUATION_GATE (sub-2B proxy retention break): '
                'Stop launching further sub-2B proxy runs when larger feasible charter target models exist. '
                'Promote the leading intervention to the charter target-scale model (>=2B/4B/7B+ fitting VRAM) '
                'under the locked benchmark contract, OR record allow_small_model_campaign=true in '
                '.lemvo-strategy-policy.json if sub-2B is genuinely the final target.'
            )
            if p['mode'] != 'resume':
                action, reason = 'fresh', 'model-scale-graduation-gate'
        elif diagnostic_churn_triggered:
            origin = 'runtime-diagnostic-churn-gate'
            objective = (
                'DIAGNOSTIC_CHURN_GATE (diagnostic/factorial/probe loop break): '
                'Stop launching standalone diagnostic, factorial, sensitivity, retention, or smoke probes. '
                'Synthesize existing evidence into a single falsifiable substantive T2/T3 intervention or '
                'controlled full-benchmark run on the locked primary metric, or enter WAITING_USER if blocked.'
            )
            if p['mode'] != 'resume':
                action, reason = 'fresh', 'diagnostic-churn-gate'
        else:
            origin = 'runtime-macro-review-gate'
            if (
                isinstance(pi_verdict, dict)
                and not pi_already_delivered
                and pi_verdict.get('decision') in ('DORMANT_AND_PIVOT', 'REQUEST_USER_DECISION')
                and pi_verdict.get('approved_next_action')
            ):
                origin = 'independent-pi-arbiter'
                objective = 'INDEPENDENT_PI_DIRECTIVE (%s): %s' % (
                    pi_verdict.get('decision'),
                    str(pi_verdict.get('approved_next_action'))[:600],
                )
            else:
                objective = (
                    'OUTER_MACRO_REVIEW (incremental streak plateau gate): '
                    'Assess what new capability the sequence of recent changes actually added toward the project objective. '
                    'Preserve verified target-passing or efficiency-improving branches; stop repeating minor variations '
                    'on stagnant predictions; and execute one decisive target-condition intervention, an orthogonal mechanism, '
                    'or WAITING_USER if blocked by charter constraints.'
                )
            if p['mode'] != 'resume':
                action, reason = 'fresh', 'macro-review-plateau'
    elif (
        isinstance(pi_verdict, dict)
        and not fixed_protocol_task
        and pi_verdict.get('decision') in ('DORMANT_AND_PIVOT', 'REQUEST_USER_DECISION')
        and pi_verdict.get('approved_next_action')
    ):
        if not pi_already_delivered:
            deferred_objective = objective
            origin = 'independent-pi-arbiter'
            objective = 'INDEPENDENT_PI_DIRECTIVE (%s): %s' % (
                pi_verdict.get('decision'),
                str(pi_verdict.get('approved_next_action'))[:600],
            )
            if p['mode'] != 'resume' and pi_verdict.get('decision') == 'DORMANT_AND_PIVOT':
                action, reason = 'fresh', 'pi-arbiter-pivot'
        else:
            matched_dorm = pi_verdict.get('matched_obj_pid')
            if matched_dorm and matched_dorm in (strategy.get('dormant_groups') or []):
                deferred_objective = objective
                origin = 'independent-pi-arbiter-hold'
                if not str(objective).startswith('PI_DORMANT_HOLD ('):
                    objective = 'PI_DORMANT_HOLD (%s is DORMANT per prior PI verdict; hold unstarted variants and pivot to an unblocked direction): %s' % (
                        matched_dorm,
                        str(objective)[:450],
                    )
    if ideation_checkpoint_triggered:
        candidate_files = ['CHARTER.md', '.lemvo-cards.jsonl', '.lemvo-active-blueprint.json']
        if ideation_mode == 'paper_matrix' and Path('paper/EVIDENCE_MATRIX.md').is_file():
            candidate_files.append('paper/EVIDENCE_MATRIX.md')
    else:
        candidate_files = ['CHARTER.md', 'research-state.yaml', 'STATE.md', 'findings.md',
                           'research-log.md', 'prompt.txt']
        for extra_name in ('current_protocol.md', '.lemvo-portfolio.json', '.lemvo-active-blueprint.json', 'logs/experiments.jsonl', 'results.tsv'):
            if extra_name not in candidate_files and Path(extra_name).is_file():
                candidate_files.append(extra_name)
    lit_dir = Path('literature')
    if lit_dir.is_dir():
        lit_notes = sorted(
            [lp for lp in lit_dir.glob('*.md') if lp.is_file()],
            key=lambda lp: (-lp.stat().st_mtime, lp.as_posix()),
        )[:2]
        for lp in lit_notes:
            rel_lp = lp.as_posix()
            if rel_lp not in candidate_files:
                candidate_files.append(rel_lp)
    files = []
    for name in candidate_files:
        f = file_record(name, p['file_excerpt_chars'])
        if f:
            files.append(f)
    refs = [{'path': f['path'], 'fingerprint': f['fingerprint'],
             'fingerprint_basis': f['fingerprint_basis'], 'bytes': f['bytes']} for f in files]
    rel_skills = list(skill_paths(kind))
    if (macro_review_advisory or macro_review_harvest_gate or ideation_checkpoint_triggered or ideation_harvest_gate) and 'research-orchestrator/references/macro-strategy.md' not in rel_skills:
        rel_skills.append('research-orchestrator/references/macro-strategy.md')
    kind_low = str(kind or '').lower()
    literature_trigger = bool(
        macro_review_active
        or macro_review_harvest_gate
        or macro_review_advisory
        or ideation_checkpoint_triggered
        or ideation_harvest_gate
        or any(x in kind_low for x in ('macro', 'paradigm', 'idea', 'ideat', 'brainstorm', 'literature', '构思', '调研'))
    )
    if literature_trigger:
        for extra_sk in ('shared-references/grounded-ideation.md', 'shared-references/neighbor-to-method.md'):
            if extra_sk not in rel_skills:
                rel_skills.append(extra_sk)
    if ideation_checkpoint_triggered:
        for extra_ic in ('brainstorming-research-ideas/SKILL.md',):
            if extra_ic not in rel_skills:
                rel_skills.append(extra_ic)
        if ideation_mode == 'paper_matrix' and 'paper-writing/SKILL.md' not in rel_skills:
            rel_skills.append('paper-writing/SKILL.md')
    task = {'schema': 'lemvo-work-unit', 'schema_version': VERSION,
            'turn_id': td.name, 'kind': str(kind), 'objective': objective,
            'objective_source': origin, 'phase': phase, 'method_branch': branch,
            'project_objective': first(fields, ['project.objective', 'project.question', 'objective', 'question']),
            'mode': text('.lemvo-mode').strip() or 'unspecified', 'engine': engine,
            'current_input_kind': os.environ.get('LEMVO_MESSAGE_KIND', 'runtime'),
            'jobs': jobs, 'source_refs': refs,
            'relevant_skill_paths': rel_skills,
            'previous_result': '.lemvo-last-work-result.json' if last else None,
            'result_path': str(td / 'work-result.json')}
    if pending_receipts:
        task['delivered_receipts'] = pending_receipts
    mv_work = None
    if isinstance(strategy, dict) and smod is not None and hasattr(smod, 'assess_proposal_marginal_value'):
        try:
            mv_work = smod.assess_proposal_marginal_value(objective, strategy, root=Path('.'), branch=branch, kind=kind)
        except Exception:
            mv_work = None
    if has_strategy_data:
        atomic(td/'strategy-snapshot.json', strategy)
        incubating = [
            fid for fid, fdata in (strategy.get('families') or {}).items()
            if isinstance(fdata, dict) and fdata.get('status') == 'INCUBATING'
        ]
        strategy_summary = {
            'completed_experiments': strategy.get('completed_experiments', 0),
            'retracted_experiments': strategy.get('retracted_experiments', 0),
            'incremental_streak': strategy.get('incremental_streak', 0),
            'streak_since_last_review': strategy.get('streak_since_last_review', 0),
            'macro_review_threshold': strategy.get('macro_review_threshold', 0),
            'macro_review_mode': strategy_mode,
            'effective_macro_review_mode': effective_strategy_mode,
            'macro_review_triggered': macro_review_active,
            'macro_review_harvest_gate': macro_review_harvest_gate,
            'macro_review_auto_escalated': auto_escalated,
            'macro_review_advisory': macro_review_advisory,
            'sandbox_graduation_triggered': sandbox_graduation_triggered,
            'sandbox_retention_detected': bool(strategy.get('sandbox_retention_detected')),
            'consecutive_toy_runs': int(strategy.get('consecutive_toy_runs') or 0),
            'effective_toy_streak': int(strategy.get('effective_toy_streak') or strategy.get('consecutive_toy_runs') or 0),
            'job_history_runs': int(strategy.get('job_history_runs') or 0),
            'unlogged_job_runs': int(strategy.get('unlogged_job_runs') or 0),
            'model_scale_graduation_triggered': model_scale_graduation_triggered,
            'small_model_retention_detected': bool(strategy.get('small_model_retention_detected')),
            'consecutive_small_model_runs': int(strategy.get('consecutive_small_model_runs') or 0),
            'observed_models_b': strategy.get('observed_models_b') or [],
            'charter_feasible_models_b': strategy.get('charter_feasible_models_b') or [],
            'diagnostic_churn_triggered': diagnostic_churn_triggered,
            'diagnostic_churn_detected': bool(strategy.get('diagnostic_churn_detected')),
            'consecutive_diagnostic_runs': int(strategy.get('consecutive_diagnostic_runs') or 0),
            'distinct_metric_scopes_count': int(strategy.get('distinct_metric_scopes_count') or 0),
            'review_required_groups': strategy.get('review_required_groups') or [],
            'dormant_groups': strategy.get('dormant_groups') or [],
            'promising_bounded_groups': strategy.get('promising_bounded_groups') or [],
            'verified_pass_runs': strategy.get('verified_pass_runs') or [],
            'pi_arbiter_decision': pi_verdict.get('decision') if isinstance(pi_verdict, dict) else None,
            'tier_counts': strategy.get('tier_counts', {}),
            'duplicate_warnings_count': len(strategy.get('duplicate_warnings') or []),
            'unreadable_result_warnings_count': len(strategy.get('unreadable_result_warnings') or []),
            'incubating_families': incubating,
            'unstarted_queue_items_count': len(strategy.get('unstarted_queue_items') or []),
            'unvalidated_candidate_scripts': strategy.get('unvalidated_candidate_scripts') or [],
            'unharvested_eval_files': strategy.get('unharvested_eval_files') or [],
            'ideation_checkpoint_triggered': ideation_checkpoint_triggered,
            'ideation_mode': ideation_mode,
            't1_locked': t1_locked,
            'smoke_churn_triggered': smoke_churn_triggered,
            'consecutive_smoke_failures': int(strategy.get('consecutive_smoke_failures') or 0),
            'idea_gate_retry': idea_gate_rejection_triggered,
            'tension_anomaly_triggered': tension_anomaly_triggered,
            'paper_matrix_triggered': paper_matrix_triggered,
            'ideation_harvest_gate': ideation_harvest_gate,
            'idea_decision_path': str(td / 'idea-decision.json'),
        }
        if isinstance(mv_work, dict):
            strategy_summary['marginal_value'] = mv_work
        if deferred_objective:
            strategy_summary['deferred_tactical_next_task'] = deferred_objective
        task['strategy'] = strategy_summary
    plan = {'schema': 'lemvo-context-plan', 'schema_version': VERSION,
            'turn_id': td.name, 'session_action': action, 'reason': reason,
            'previous_sid': current_sid or None, 'engine': engine,
            'phase': phase, 'branch': branch, 'policy': p,
            'adopted_session': reason == 'adopt-existing-session',
            'macro_review_triggered': bool(macro_review_active and (not ideation_checkpoint_triggered or ideation_mode == 'hard_pivot')),
            'macro_review_harvest_gate': macro_review_harvest_gate,
            'macro_review_auto_escalated': auto_escalated,
            'macro_review_advisory': macro_review_advisory,
            'ideation_checkpoint_triggered': ideation_checkpoint_triggered,
            'ideation_mode': ideation_mode,
            'ideation_harvest_gate': ideation_harvest_gate,
            't1_locked': t1_locked,
            'smoke_churn_triggered': smoke_churn_triggered,
            'consecutive_smoke_failures': int((strategy or {}).get('consecutive_smoke_failures') or 0),
            'idea_gate_retry': idea_gate_rejection_triggered,
            'tension_anomaly_triggered': tension_anomaly_triggered,
            'tension_anomaly_digest': (strategy or {}).get('tension_anomaly_digest') or '',
            'paper_matrix_triggered': paper_matrix_triggered,
            'paper_matrix_pass_digest': (strategy or {}).get('paper_matrix_pass_digest') or '',
            'ideation_tournament_invoked': bool(isinstance(tournament, dict)),
            'prefetched_literature_count': len((prefetched_lit or {}).get('paper_cards') or []) + len((prefetched_lit or {}).get('entries') or []),
            'blueprint_in_context': Path(ACTIVE_BLUEPRINT).is_file(),
            'blueprint_dispatched_turn_id': (active_bp.get('turn_id') if (isinstance(active_bp, dict) and not ideation_checkpoint_triggered) else None),
            'idea_decision_path': str(td / 'idea-decision.json'),
            'sandbox_graduation_triggered': sandbox_graduation_triggered,
            'sandbox_gate_toy_count': max(
                int((strategy or {}).get('consecutive_toy_runs') or 0),
                int((strategy or {}).get('effective_toy_streak') or 0),
            ),
            'model_scale_graduation_triggered': model_scale_graduation_triggered,
            'small_model_gate_count': int((strategy or {}).get('consecutive_small_model_runs') or 0),
            'diagnostic_churn_triggered': diagnostic_churn_triggered,
            'diagnostic_gate_count': int((strategy or {}).get('consecutive_diagnostic_runs') or 0),
            'pi_arbiter_invoked': bool(isinstance(pi_verdict, dict)),
            'pi_arbiter_reused_cached': bool(isinstance(pi_verdict, dict) and pi_verdict.get('reused_cached')),
            'pi_arbiter_decision': pi_verdict.get('decision') if isinstance(pi_verdict, dict) else None,
            'literature_inspiration_surfaced': literature_trigger,
            'macro_review_mode': strategy_mode,
            'macro_review_exp_count': strategy.get('completed_experiments', 0) if strategy else 0,
            'files': refs, 'created_utc': now(), 'created_epoch': time.time()}
    revisable_origin = (
        origin in ('previous-work-result.next_task', 'research-state.yaml')
        or origin.startswith('runtime-event+previous-work-result.next_task')
        or origin.startswith('runtime-event+research-state.yaml')
        or (origin.startswith('active-blueprint:') and has_pending_receipts)
    )
    open_handoff = (task['current_input_kind'] != 'user' and task['mode'] != 'guided'
                    and (not active_job_running or dag_handoff_override)
                    and phase.lower() != 'confirmation'
                    and kind_low not in ('confirmation', 'replication', 'reproduction'))
    open_choice = (open_handoff and not has_pending_receipts
                   and not (isinstance(last, dict) and last.get('status') == 'waiting'))
    packet = task
    assignment = 'Use the dispatch and current evidence to carry out the assigned work, then hand back useful changes/results.'
    if (open_choice or (open_handoff and has_pending_receipts)) and revisable_origin:
        packet = {}
        if task['project_objective']:
            packet['project_objective'] = task['project_objective']
        packet['previously_suggested_next_task'] = {'kind': kind, 'suggestion': objective, 'source': origin}
        packet.update((k, v) for k, v in task.items()
                      if k not in ('project_objective', 'objective', 'objective_source', 'kind'))
        if has_pending_receipts:
            assignment = ('First harvest the delivered results with their conditions. Then follow current user instructions '
                          'and agreed scope, choosing or rewriting the next action that best answers the project question '
                          'in light of the new evidence. Honor assigned replications and fixed protocols.')
        else:
            assignment = ('Follow the current user instructions and agreed scope. For open decisions, choose the action '
                          'that best answers the project question in light of the evidence. Honor assigned replications and fixed protocols.')
    parts = [
        'WORK UNIT (runtime dispatch, not a scientific admission gate):\n' + json.dumps(packet, ensure_ascii=False),
        assignment + ' Do not turn missing metadata into preparation or approval work. '
        'A new metric is not required for coding, implementation repair or useful analysis to count. '
        'Select and improve methods; a scoped negative result or missing confirmation does not reject a whole direction. '
        'Current user guidance overrides a suggested next task. Relevant skill paths are optional focused entrypoints, '
        'not a demand to read every listed skill or a restriction on other necessary skills.',
        'Context policy: %s (%s). The project, permissions, instruction revision, jobs and accumulated resource records continue unchanged. '
        'A fresh model session is NOT a fresh research campaign. Never restart an existing run_id. '
        'Read original files when needed; fingerprints identify unchanged sources, not a prohibition on reading. '
        'No excerpt or summary grants permission absent from its source.' % (action, reason),
    ]
    if isinstance(active_bp, dict) and not ideation_checkpoint_triggered and os.environ.get('LEMVO_MESSAGE_KIND') != 'user':
        parts.append(
            'ACTIVE VERIFIED BLUEPRINT HANDOFF (from accepted ideation turn %s; execute instead of reverting to stale sweeps unless new user guidance/receipts supersede it):\n%s' % (
                active_bp.get('turn_id', '?'),
                json.dumps({
                    'decision': active_bp.get('decision'),
                    'family_id': active_bp.get('family_id'),
                    'derived_next_task': active_bp.get('derived_next_task'),
                    'selected_candidate': active_bp.get('selected_candidate'),
                    'paper_matrix': active_bp.get('paper_matrix'),
                }, ensure_ascii=False, indent=2)[:2400],
            )
        )
    if has_pending_receipts:
        parts.append('DELIVERED JOB RECEIPTS: First harvest the measured outcomes with their conditions. '
                     'Then keep or rewrite your proposed next_task according to what the results changed for the project objective. '
                     'Follow current user guidance and assigned replications. In guided mode, return the proposed next move to the user.\n' +
                     json.dumps(pending_receipts, ensure_ascii=False)[:6000])
        if any(
            str(r.get('trigger') or '').lower() == 'job-milestone' or str(r.get('status') or '').lower() == 'milestone'
            for r in pending_receipts
        ):
            parts.append(
                'DECISION-POINT MILESTONE RULE: A still-running wrapper/batch job emitted completed logical arm receipt(s). '
                'Harvest the finished arm metric(s) right now, keep healthy running work undisturbed unless authorized to stop, '
                'and update or cancel any unstarted downstream arms/waiters BEFORE they launch if this evidence settles or pivots the branch.'
            )
    if active_job_running and has_pending_receipts:
        parts.append(
            'PARALLEL DAG HANDOFF RULE: Sibling job(s) remain running in the background. Keep healthy running siblings '
            'undisturbed; immediately update or cancel any unstarted queued downstream runs whose prerequisite or viability '
            'was resolved by the delivered receipt above, and wait (status="waiting") only if the decision strictly requires '
            'pairing with a still-running sibling.'
        )
    if isinstance(strategy, dict):
        mv_lines = []
        if isinstance(mv_work, dict):
            if mv_work.get('is_existing_artifact_eval'):
                mv_lines.append('- ACTION COST (sunk vs remaining): existing trained checkpoint/adapter detected (%s) — cheap matched evaluation has high marginal decision value; distinct from launching fresh multi-seed training.' % (', '.join(mv_work.get('sunk_artifacts_detected') or []) or 'pending_eval'))
            elif mv_work.get('expansion_advisory'):
                mv_lines.append('- ' + str(mv_work['expansion_advisory']))
        for opt in (strategy.get('executable_options') or [])[:4]:
            mv_lines.append('- EXECUTABLE OPTION [%s]: %s targets=%s' % (opt.get('option_id'), opt.get('description'), ','.join((opt.get('targets') or [])[:4])))
        tlm = strategy.get('active_job_telemetry') or []
        if tlm and (strategy.get('executable_options') or strategy.get('unstarted_queue_items')):
            tlm_s = ', '.join('%s(elapsed=%ss,done=%s/%s,eta=%ss)' % (
                t.get('run_id'), t.get('elapsed_sec'), t.get('completed_units'), t.get('total_units'), t.get('eta_remaining_sec')
            ) for t in tlm[:3])
            mv_lines.append('- ACTIVE JOB TELEMETRY (info only; no auto-kill on runtime): ' + tlm_s)
        if mv_lines:
            parts.append('MARGINAL VALUE & EXECUTABLE OPTIONS:\n' + '\n'.join(mv_lines))
    if has_strategy_data:
        delta_lines = _decision_evidence_summary(strategy)
        if delta_lines:
            parts.append('SCOPED DECISION EVIDENCE SUMMARY:\n' + '\n'.join(delta_lines))
        if isinstance(pi_verdict, dict):
            dorm_ids = pi_verdict.get('dormant_prediction_ids') or []
            pres_ids = pi_verdict.get('preserve_prediction_ids') or []
            pi_lines = [
                'INDEPENDENT PI ARBITER VERDICT (clean-context second opinion; digest=%s): decision=%s' % (
                    pi_verdict.get('proposal_digest', '?'), pi_verdict.get('decision', '?'),
                ),
            ]
            if dorm_ids:
                pi_lines.append('- DORMANT / HOLD UNSTARTED RUNS ON: %s (do NOT launch minor variants, scoring/threshold tweaks, or micro-repairs on these branches).' % ', '.join(dorm_ids))
            if pres_ids:
                pi_lines.append('- PRESERVE / CONTINUE ELIGIBLE BRANCHES: %s (measured quality/CI/efficiency signal must be retained).' % ', '.join(pres_ids))
            if pi_verdict.get('approved_next_action'):
                pi_lines.append('- APPROVED NEXT ACTION: ' + str(pi_verdict['approved_next_action']))
            if pi_verdict.get('rationale'):
                pi_lines.append('- RATIONALE: ' + str(pi_verdict['rationale']))
            if pi_verdict.get('user_escalation_options'):
                pi_lines.append('- USER ESCALATION OPTIONS: ' + json.dumps(pi_verdict['user_escalation_options'], ensure_ascii=False))
            parts.append('\n'.join(pi_lines))
        else:
            rev_g = strategy.get('review_required_groups') or []
            dorm_g = strategy.get('dormant_groups') or []
            matched_p = None
            if smod and hasattr(smod, 'match_text_to_prediction_group'):
                matched_p = smod.match_text_to_prediction_group(objective, strategy)
                if not matched_p and branch:
                    matched_p = smod.match_text_to_prediction_group(str(branch), strategy)
            if (rev_g or dorm_g) and (matched_p in (rev_g + dorm_g) or rev_g):
                pgs = strategy.get('prediction_groups') or {}
                hold_lines = [
                    'SHARED HYPOTHESIS BUDGET HOLD (branch-scoped non-prosecution rule; do NOT self-renew via renaming):',
                ]
                for pid in (dorm_g + rev_g)[:3]:
                    pg = pgs.get(pid) or {}
                    hold_lines.append('- %s [%s attempts=%d/%d | prior_ids=%s | qfail/noswitch=%d]: hold unstarted variants/minor patches on this prediction unless preconditions fundamentally change; preserve healthy promising siblings (%s).' % (
                        pid, pg.get('status'), pg.get('logical_attempts', 0), pg.get('effective_budget', 4),
                        ','.join((pg.get('logical_exp_ids') or [])[:6]),
                        pg.get('quality_or_zero_switch_failures', 0),
                        ','.join(strategy.get('promising_bounded_groups') or []) or 'none',
                    ))
                parts.append('\n'.join(hold_lines))
    if action == 'fresh':
        for f in files:
            parts.append('PROJECT SOURCE %s [fingerprint %s; %s; %s]\n%s' %
                         (f['path'], f['fingerprint'], f['fingerprint_basis'],
                          'EXCERPT ONLY; omitted text remains authoritative, consult source for relevant permissions/evidence' if f['excerpt_truncated'] else 'complete',
                          f['excerpt']))
    else:
        changed = [f['path'] for f in refs if not any(old.get('path') == f['path'] and
                   old.get('fingerprint') == f['fingerprint'] for old in previous.get('files', []))]
        parts.append('Project source files changed since the last successful work: %s. '
                     'Use current relevant sections; avoid rereading unchanged whole papers, logs and role guides merely to resume.' %
                     (', '.join(changed) or '(none among tracked memory files)'))
    if isinstance(last, dict) and last:
        parts.append('Previous work handoff (retain conditions; not a scientific verdict):\n' + bounded_handoff(last))
    if open_choice:
        observation = first(fields, ['prep.last_informative_observation', 'last_informative_observation'])
        obs_text = str(observation).strip() if observation is not None else ''
        obs_valid = bool(obs_text and obs_text.lower() not in _PLACEHOLDER_VALUES)
        if revisable_origin:
            decision = ('When the next research choice is yours, treat the inherited next_task as a proposal. '
                        'Use the project objective and the latest scoped evidence to decide which uncertainty matters, '
                        'what result would change your view, and which action to take now. '
                        'Carry out assigned replications and fixed protocols as specified.')
            if obs_valid:
                decision += '\nRecorded observation (research-state.yaml): ' + excerpt(obs_text, 480)[0]
            parts.append(decision)
        elif obs_valid:
            parts.append('Recorded observation (research-state.yaml): ' + excerpt(obs_text, 480)[0])
    parts.append('At completion, optionally write %s as JSON with status, summary, artifact_refs, '
                 'metrics (only actually observed values with their conditions), and next_task {kind, objective}. '
                 'Partial/waiting work is valid. Missing JSON is compatible and does not stop the campaign. '
                 'Do not copy raw training logs into chat; keep full logs on disk and return changed metrics or a necessary error excerpt plus paths.' % (td/'work-result.json'))
    if has_strategy_data and smod is not None:
        unreadable = strategy.get('unreadable_result_warnings') or []
        if unreadable:
            parts.append('STRATEGY EXTRACTION WARNING: %d completed experiment row(s) had unreadable metrics: %s' % (
                len(unreadable),
                ', '.join('%s(result_keys=%s)' % (u['exp_id'], u.get('result_keys') or []) for u in unreadable[:4]),
            ))
        retracted = strategy.get('retracted_ids') or []
        if retracted:
            parts.append('RETRACTION SYNC NOTICE: The following runs are marked retracted/invalidated in the ledger and must NOT be cited as settled mechanism negatives: %s' % ', '.join(retracted))
        if int(strategy.get('unlogged_job_runs') or 0) >= 3 or (
            strategy.get('completed_experiments', 0) == 0 and int(strategy.get('job_history_runs') or 0) >= 3
        ):
            parts.append(
                'UNLOGGED JOB TELEMETRY WARNING (unlogged_jobs=%d, succeeded_jobs=%d, formal_completed=%d): '
                'Recent completed GPU runs were NOT logged to logs/experiments.jsonl. '
                'Log structured results (exp_id, family_id, intervention_tier, model, eval_contract, metrics) '
                'to logs/experiments.jsonl before launching the next job.' % (
                    int(strategy.get('unlogged_job_runs') or 0),
                    int(strategy.get('job_history_runs') or 0),
                    int(strategy.get('completed_experiments') or 0),
                )
            )
        if sandbox_graduation_triggered:
            recent_toy = ', '.join((strategy.get('toy_reasons_recent') or [])[-4:]) or 'see strategy ledger'
            parts.append(
                'SANDBOX GRADUATION & REAL-BENCHMARK GATE TRIGGERED (consecutive_toy_runs=%d/%d, real_scale=%d, recent_toy=%s): '
                'Tactical next_task deferred (%s). '
                'Move from setup checks to evidence for the stated claim. Choose an appropriate target condition '
                'from the charter, such as a benchmark population, a representative workload or a conjecture’s boundary case.' % (
                    strategy.get('consecutive_toy_runs', 0),
                    strategy.get('max_consecutive_toy_runs', 6),
                    (strategy.get('fidelity_counts') or {}).get('real_or_standard', 0),
                    recent_toy,
                    str(deferred_objective or '')[:300],
                )
            )
        elif model_scale_graduation_triggered:
            recent_sm = ', '.join((strategy.get('small_model_reasons_recent') or [])[-4:]) or 'see strategy ledger'
            parts.append(
                'MODEL SCALE GRADUATION GATE TRIGGERED (consecutive_small_model_runs=%d/%d, observed_B=%s, charter_feasible_B=%s, recent=%s): '
                'Tactical next_task deferred (%s). '
                'Larger charter target models fit available VRAM; stop launching sub-%.4gB proxy runs and promote '
                'to the charter target-scale model (>=%.4gB/4B/7B+) under the agreed benchmark contract.' % (
                    strategy.get('consecutive_small_model_runs', 0),
                    strategy.get('max_small_model_runs', 5),
                    strategy.get('observed_models_b') or [],
                    strategy.get('charter_feasible_models_b') or [],
                    recent_sm,
                    str(deferred_objective or '')[:300],
                    float(strategy.get('min_target_model_b') or 2.0),
                    float(strategy.get('min_target_model_b') or 2.0),
                )
            )
        elif diagnostic_churn_triggered:
            recent_dg = ', '.join((strategy.get('diagnostic_reasons_recent') or [])[-4:]) or 'see strategy ledger'
            parts.append(
                'DIAGNOSTIC CHURN GATE TRIGGERED (consecutive_diagnostic_runs=%d/%d, metric_scopes=%d, recent=%s): '
                'Tactical next_task deferred (%s). '
                'Stop running standalone diagnostic, factorial, probe, sensitivity, or smoke jobs; '
                'promote to one falsifiable substantive T2/T3 intervention or controlled full-benchmark run on the locked primary metric.' % (
                    strategy.get('consecutive_diagnostic_runs', 0),
                    strategy.get('max_consecutive_diagnostic_runs', 8),
                    int(strategy.get('distinct_metric_scopes_count') or 0),
                    recent_dg,
                    str(deferred_objective or '')[:300],
                )
            )
        elif ideation_checkpoint_triggered:
            parts.append(_build_ideation_checkpoint_prompt(
                td, ideation_mode, strategy, cards or [], tournament, idea_gate_rejection_triggered,
                t1_locked, deferred_objective, prefetched_lit=prefetched_lit,
            ))
        elif ideation_harvest_gate:
            parts.append(
                'IDEATION HARVEST GATE: First harvest and log the delivered job receipts into logs/experiments.jsonl. '
                'If none produced a breakthrough, do NOT queue more T1 hyperparameter sweeps; next turn enters the clean ideation checkpoint.'
            )
        elif macro_review_active:
            parts.append(
                'MACRO REVIEW GATE TRIGGERED (streak_since_last_review=%d/%d, total_streak=%d): '
                'Tactical next_task deferred (%s). Assess capability gained toward the objective; retire stagnant predictions and execute an orthogonal intervention or WAITING_USER.' % (
                    strategy.get('streak_since_last_review', 0),
                    strategy.get('macro_review_threshold', 0),
                    strategy.get('incremental_streak', 0),
                    str(deferred_objective or '')[:300],
                )
            )
        elif macro_review_harvest_gate:
            extra_sbx = ''
            if strategy.get('sandbox_graduation_armed'):
                extra_sbx += ' Use those results to select a test under the target conditions in the charter.'
            if strategy.get('model_scale_graduation_armed'):
                extra_sbx += ' Promote next runs to charter target-scale models instead of sub-2B proxies.'
            if strategy.get('diagnostic_churn_armed'):
                extra_sbx += ' Stop launching further diagnostic probes and lock the primary benchmark intervention.'
            parts.append(
                'MACRO REVIEW HARVEST GATE (streak_since_last_review=%d/%d, total_streak=%d): '
                'First harvest and log the delivered job receipts into the experiment ledger. '
                'If none achieves a verified breakthrough over the anchor, do NOT launch new '
                'T0/T1 parameter, LR, weight, or checkpoint-soup runs on SATURATED families; '
                'inspect why the method stalled and select a discriminating test, close saturated families, '
                'or enter WAITING_USER when user input is required.%s' % (
                    strategy.get('streak_since_last_review', 0),
                    strategy.get('macro_review_threshold', 0),
                    strategy.get('incremental_streak', 0),
                    extra_sbx,
                )
            )
        elif macro_review_advisory:
            parts.append(
                'PLATEAU ADVISORY (streak_since_last_review=%d/%d, total_streak=%d): '
                'Multiple recent T0/T1 runs did not exceed calibrated breakthrough criteria. '
                'If your current task is a planned replication, confirmation draw, or justified step, proceed directly. '
                'If the direction is open, inspect the evidence for the plateau and choose whether to improve, '
                'test or retire the current method.' % (
                    strategy.get('streak_since_last_review', 0),
                    strategy.get('macro_review_threshold', 0),
                    strategy.get('incremental_streak', 0),
                )
            )
        if strategy.get('sandbox_retention_detected') and not sandbox_graduation_triggered:
            parts.append(
                'SANDBOX GRADUATION IN PROGRESS (consecutive_toy_runs=%d/%d): '
                'Select a test that addresses the project claim under its target conditions. '
                'Logging >=2 more toy/synthetic/micro-scale runs will re-trigger the hard gate.' % (
                    strategy.get('consecutive_toy_runs', 0),
                    strategy.get('max_consecutive_toy_runs', 6),
                )
            )
        if strategy.get('small_model_retention_detected') and not model_scale_graduation_triggered:
            parts.append(
                'MODEL SCALE GRADUATION IN PROGRESS (consecutive_small_model_runs=%d/%d, charter_feasible_B=%s): '
                'Move directly to >=%.4gB charter target models. Logging >=2 more sub-threshold runs will re-trigger the hard gate.' % (
                    strategy.get('consecutive_small_model_runs', 0),
                    strategy.get('max_small_model_runs', 5),
                    strategy.get('charter_feasible_models_b') or [],
                    float(strategy.get('min_target_model_b') or 2.0),
                )
            )
        if strategy.get('diagnostic_churn_detected') and not diagnostic_churn_triggered:
            parts.append(
                'DIAGNOSTIC CHURN MITIGATION IN PROGRESS (consecutive_diagnostic_runs=%d/%d): '
                'Synthesize findings into a substantive T2/T3 intervention on the locked primary benchmark. '
                'Logging >=2 more diagnostic runs will re-trigger the hard gate.' % (
                    strategy.get('consecutive_diagnostic_runs', 0),
                    strategy.get('max_consecutive_diagnostic_runs', 8),
                )
            )
        sat_explore = strategy.get('saturated_explore_families') or []
        if sat_explore:
            parts.append(
                'PORTFOLIO SLOT WARNING: explore slot family (%s) is SATURATED with 0 breakthroughs past saturation. '
                'Continue if evidence supports a specific remaining test. Otherwise revise or close the family. '
                'If revising, identify what changes how the method works; renaming it changes only its label.' % (
                    ', '.join(sat_explore)
                )
            )
        parts.append(smod.render_ledger_text(strategy))
    if literature_trigger:
        paper_tool = Path(__file__).resolve().with_name('paper-search.py')
        tool_cmd = 'python3 %s' % str(paper_tool) if paper_tool.is_file() else 'python3 paper-search.py'
        ip_tool = Path(__file__).resolve().with_name('insightpro-client.py')
        ip_cmd = 'python3 %s' % str(ip_tool) if ip_tool.is_file() else 'python3 insightpro-client.py'
        parts.append(
            'CONSTRUCTIVE LITERATURE INSPIRATION (mechanism borrowing ONLY — NO post-breakthrough check, NO novelty-veto):\n'
            '- When diagnosing a bottleneck, designing a T2/T3 explore candidate, or needing external mechanism ideas, retrieve 2-4 relevant papers per bottleneck.\n'
            '- Use InsightPro cross-domain knowledge cards OR alphaxiv/arxiv CLI (zero API key):\n'
            '  * InsightPro domains/collide: `%s domains --q "<keywords>" --limit 8` | `%s collide --anomaly "<bottleneck>" --exclude-domain "<same_domain>" --limit 10` | `%s entry <entry_id>`\n'
            '  * ArXiv Search: `%s search "<bottleneck keywords>" --limit 5`\n'
            '  * Read overview or method section: `%s read <arxiv_id_or_url> --mode overview` or `--mode full --section "Method|Loss|Algorithm" --query "<keywords>" --save literature/<slug>.md`\n'
            '  * Similar mechanism neighbors: `%s similar <arxiv_id_or_url> --limit 5`\n'
            '- Extract reusable operators (`source_refs`, `transfer_map`, `concrete_change`) per grounded-ideation.md & neighbor-to-method.md.\n'
            '- Never run a post-breakthrough novelty check or discard an effective/improving mechanism merely because partial overlap exists in the literature.'
            % (ip_cmd, ip_cmd, ip_cmd, tool_cmd, tool_cmd, tool_cmd)
        )
    if os.environ.get('LEMVO_MESSAGE_KIND') == 'user':
        parts.append('NEW CURRENT GUIDANCE: the preserved input below takes priority over the suggested objective/previous next_task. '
                     'Apply it to current work without reviving superseded tasks or inventing extra resource permission.')
    parts.append('PRESERVED CURRENT INPUT AND RUNTIME INSTRUCTIONS (verbatim; do not discard or replace with the packet):\n' + text(source))
    atomic(td/'work-unit.json', task)
    atomic(td/'context-plan.json', plan)
    atomic(target, '\n\n'.join(parts))
    return plan


def last_answer(path, limit=6000):
    """Only terminal assistant prose, never tool output or model reasoning."""
    answer = ''
    try:
        with Path(path).open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                if e.get('type') == 'result' and isinstance(e.get('result'), str):
                    answer = e['result']
                item = e.get('item', {})
                if e.get('type') == 'item.completed' and isinstance(item, dict) and item.get('type') == 'agent_message':
                    if isinstance(item.get('text'), str):
                        answer = item['text']
    except OSError:
        pass
    return excerpt(answer, limit)[0] if answer else ''


def clean_result(obj, td, rc):
    status = obj.get('status')
    if status not in VALID_STATUS:
        status = 'unknown'
    refs = obj.get('artifact_refs', [])
    refs = refs if isinstance(refs, list) else [refs]
    metrics = obj.get('metrics', [])
    if not isinstance(metrics, (list, dict)):
        metrics = []
    r = {'schema': 'lemvo-work-result', 'schema_version': VERSION,
         'turn_id': td.name, 'status': status, 'summary': str(obj.get('summary') or ''),
         'artifact_refs': refs, 'metrics': metrics,
         'engine_rc': int(rc), 'recorded_utc': now(),
         'source': 'explicit-work-result', 'evidence_scope': obj.get('evidence_scope',
              'Reported values and conclusions apply only to their recorded implementation and conditions.'),
         'limitations': obj.get('limitations', [])}
    nxt = obj.get('next_task')
    if isinstance(nxt, dict) and nxt.get('objective'):
        r['next_task'] = {k: nxt[k] for k in ('kind', 'objective', 'method_branch') if k in nxt}
    for opt_k in ('intervention_tier', 'family_id'):
        if obj.get(opt_k):
            r[opt_k] = obj[opt_k]
    return r


def numeric_epoch(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def parse_utc(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.endswith('Z'):
        value = value[:-1] + '+0000'
    value = re.sub(r'([+-]\d\d):(\d\d)$', r'\1\2', value)
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z',
                '%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S'):
        try:
            dt = datetime.datetime.strptime(value, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def dispatch_order(td, plan=None, manifest=None):
    """Order dispatches, not recovery time. Legacy sources have clear basis."""
    td = Path(td)
    plan = plan if isinstance(plan, dict) else (load(td/'context-plan.json', {}) or {})
    manifest = manifest if isinstance(manifest, dict) else (load(td/'manifest.json', {}) or {})
    stamp, basis = parse_utc(manifest.get('started_utc')), 'manifest.started_utc'
    tie = numeric_epoch(plan.get('created_epoch'))
    if stamp is None:
        stamp = tie
        basis = 'context-plan.created_epoch'
    if stamp is None:
        stamp = parse_utc(plan.get('created_utc'))
        basis = 'context-plan.created_utc'
    if stamp is None:
        m = re.search(r'(\d{8}T\d{6}Z)', td.name)
        if m:
            try:
                stamp = datetime.datetime.strptime(m.group(1), '%Y%m%dT%H%M%SZ').replace(
                    tzinfo=datetime.timezone.utc).timestamp()
                basis = 'timestamp-in-turn-id'
            except ValueError:
                pass
    if stamp is None:
        for name in ('.turn-start', 'manifest.json', 'context-plan.json', 'engine-stdout.jsonl',
                     'result.json', 'work-result.json'):
            try:
                stamp = (td/name).stat().st_mtime
                basis = 'legacy-file-mtime:' + name
                break
            except OSError:
                pass
    return {'started_epoch': stamp, 'basis': basis if stamp is not None else 'unsequenced-legacy',
            'tie_break_epoch': tie, 'turn_id': td.name}


def order_key(order):
    if not isinstance(order, dict):
        return None
    stamp = numeric_epoch(order.get('started_epoch'))
    if stamp is None:
        return None
    tie = numeric_epoch(order.get('tie_break_epoch'))
    return (stamp, tie if tie is not None else stamp, str(order.get('turn_id') or ''))


def existing_order(record, context=False):
    if not isinstance(record, dict) or not record:
        return None
    recorded = record.get('dispatch_order')
    if isinstance(recorded, dict) and numeric_epoch(recorded.get('started_epoch')) is not None:
        return recorded
    tid = record.get('last_settled_turn' if context else 'turn_id')
    if tid and Path('turns', str(tid)).is_dir():
        return dispatch_order(Path('turns', str(tid)))
    stamp = parse_utc(record.get('recorded_utc'))
    return {'started_epoch': stamp, 'basis': 'legacy-result.recorded_utc', 'turn_id': tid or ''} if stamp else None


def settle(td, rc=0, session_file='.autoloop-session-id'):
    td = Path(td)
    runtime = load(td/'result.json', {}) or {}
    manifest = load(td/'manifest.json', {}) or {}
    epoch = text('.lemvo-session-epoch').strip() or 'legacy'
    wrong_epoch = manifest.get('session_epoch', epoch) != epoch
    runtime_status = runtime.get('status')
    runtime_bad = runtime_status is not None and runtime_status not in (
        'succeeded', 'success', 'ok', 'completed', 'recovered-orphan')
    if (runtime_bad or wrong_epoch) and not rc:
        rc = runtime.get('engine_rc') or 1
    marker = load(td/'work-settlement.json', {}) or {}
    if marker.get('successful'):
        return load(td/'work-result.json', {}) or {}
    plan = load(td/'context-plan.json', {}) or {}
    context = load(CONTEXT, {}) or {}
    order = dispatch_order(td, plan, manifest)
    previous_orders = [existing_order(load(LAST_RESULT, {})), existing_order(context, context=True)]
    latest_key = max((order_key(o) for o in previous_orders if order_key(o) is not None), default=None)
    current_key = order_key(order)
    stale = (latest_key is not None and current_key is not None and current_key < latest_key)
    old = load(td/'work-result.json')
    result = clean_result(old, td, rc) if isinstance(old, dict) else None
    if result is None:
        progress = load(td/'progress.json', {}) or {}
        summary = last_answer(td/'engine-stdout.jsonl')
        changed = [c.get('path') for c in progress.get('changes', [])
                   if isinstance(c, dict) and c.get('path')]
        status = 'failed' if rc else ('waiting' if runtime.get('next_action') in
                                     ('waiting_jobs', 'needs_user', 'waiting_resource') else 'partial')
        result = clean_result({'status': status, 'summary': summary or
                              ('Runtime completed; inspect referenced artifacts for research conclusions.' if not rc else
                               'Execution did not complete; this is not evidence against a scientific hypothesis.'),
                              'artifact_refs': changed + [str(td/'result.json'), str(td/'progress.json')],
                              'metrics': [], 'limitations': ['No explicit structured research result; metrics remain unknown.']}, td, rc)
        result['source'] = 'runtime-compatible-fallback'
        result['summary_source'] = str(td/'engine-stdout.jsonl') if summary else 'runtime-facts'
    if rc:
        result['status'] = 'failed'
        result['scientific_interpretation'] = 'Execution failure does not establish a scientific negative.'
    if wrong_epoch:
        result['runtime_notice'] = 'Archived session epoch; retained per-turn only, not adopted into current research context.'
    result['dispatch_order'] = order
    if stale:
        result['runtime_notice'] = 'Older dispatched work recovered after a newer handoff; retained per-turn, not promoted over current work.'
    atomic(td/'work-result.json', result)
    if rc == 0 and stale:
        atomic(td/'work-settlement.json', {'successful': True, 'turn_id': td.name,
                                        'promoted': False, 'reason': 'older-dispatch',
                                        'dispatch_order': order, 'recorded_utc': now()})
        return result
    if rc == 0:
        atomic(LAST_RESULT, result)
        if context.get('last_settled_turn') != td.name:
            sid = text(session_file).strip()
            confirmed = bool(sid) and (plan.get('session_action') != 'fresh' or sid != plan.get('previous_sid'))
            if confirmed:
                same = sid == context.get('sid') and plan.get('session_action') != 'fresh'
                new = {'schema': 'lemvo-context-runtime', 'schema_version': VERSION,
                       'sid': sid, 'engine': plan.get('engine'),
                       'phase': plan.get('phase'), 'branch': plan.get('branch'),
                       'successful_turns': (int(context.get('successful_turns', 0)) + 1) if same else 1,
                       'last_settled_turn': td.name, 'files': plan.get('files', []),
                       'dispatch_order': order,
                       'ended_epoch': time.time(),
                       'updated_utc': now()}
                observation = observe_request_context(td/'engine-stdout.jsonl')
                if observation:
                    atomic(td/'request-context.json', observation)
                else:
                    observation = load(td/'request-context.json', {}) or {}
                if observation.get('scope') == 'per_request' and isinstance(observation.get('input_tokens'), int):
                    new['last_request_context'] = observation
                atomic(CONTEXT, new)
            else:
                result['session_notice'] = 'Useful work retained; no new confirmed session identity, context counters unchanged.'
                atomic(td/'work-result.json', result)
                atomic(LAST_RESULT, result)
        atomic(td/'work-settlement.json', {'successful': True, 'turn_id': td.name,
                                        'promoted': True, 'recorded_utc': now()})
        smod = _load_strategy_module()
        if plan.get('ideation_checkpoint_triggered'):
            gmod = _load_idea_gate_module()
            gate_res = {'ok': False, 'decision': None, 'errors': ['idea-gate.py unavailable'], 'warnings': [], 'normalized': None}
            if gmod is not None and hasattr(gmod, 'verify_idea_decision'):
                try:
                    gate_res = gmod.verify_idea_decision(
                        td / 'idea-decision.json',
                        root=Path('.'),
                        mode=plan.get('ideation_mode') or 'idea_checkpoint',
                        t1_locked=bool(plan.get('t1_locked')),
                        allow_offline_fallback=False,
                    )
                except Exception as exc:
                    gate_res = {'ok': False, 'decision': None, 'errors': ['idea-gate exception: %s' % exc], 'warnings': [], 'normalized': None}
            atomic(td / 'idea-gate-result.json', gate_res)
            result['idea_gate'] = {
                'ok': bool(gate_res.get('ok')),
                'decision': gate_res.get('decision'),
                'errors': gate_res.get('errors') or [],
                'warnings': gate_res.get('warnings') or [],
            }
            atomic(td / 'work-result.json', result)
            atomic(LAST_RESULT, result)
            if smod is not None:
                try:
                    if gate_res.get('ok'):
                        smod.mark_idea_checkpoint(
                            Path('.'),
                            td.name,
                            plan.get('macro_review_exp_count'),
                            tension_digest=(plan.get('tension_anomaly_digest') if plan.get('tension_anomaly_triggered') else None),
                            paper_matrix_digest=(plan.get('paper_matrix_pass_digest') if plan.get('paper_matrix_triggered') else None),
                        )
                        norm = gate_res.get('normalized')
                        bp_doc = _blueprint_payload(td.name, gate_res.get('decision'), norm)
                        if bp_doc is not None:
                            atomic(ACTIVE_BLUEPRINT, bp_doc)
                    else:
                        smod.record_idea_gate_rejection(
                            Path('.'),
                            td.name,
                            gate_res.get('errors') or ['idea-decision.json failed deterministic gate verification'],
                            mode=plan.get('ideation_mode'),
                            paper_matrix_digest=(plan.get('paper_matrix_pass_digest') if plan.get('paper_matrix_triggered') else None),
                            tension_digest=(plan.get('tension_anomaly_digest') if plan.get('tension_anomaly_triggered') else None),
                        )
                except Exception:
                    pass
        else:
            bp_tid = plan.get('blueprint_dispatched_turn_id')
            if bp_tid:
                bp_cur = load(ACTIVE_BLUEPRINT, None)
                if isinstance(bp_cur, dict) and bp_cur.get('turn_id') == bp_tid and bp_cur.get('status') == 'pending_execution':
                    bp_cur = dict(bp_cur)
                    bp_cur['status'] = 'executed'
                    bp_cur['executed_by_turn'] = td.name
                    bp_cur['executed_utc'] = now()
                    atomic(ACTIVE_BLUEPRINT, bp_cur)
            if plan.get('macro_review_triggered') or plan.get('macro_review_advisory'):
                if smod is not None:
                    try:
                        smod.mark_macro_review(
                            Path('.'),
                            td.name,
                            plan.get('macro_review_exp_count'),
                            sandbox_gate_fired=bool(plan.get('sandbox_graduation_triggered')),
                            toy_count=plan.get('sandbox_gate_toy_count'),
                            model_scale_gate_fired=bool(plan.get('model_scale_graduation_triggered')),
                            small_model_count=plan.get('small_model_gate_count'),
                            diagnostic_gate_fired=bool(plan.get('diagnostic_churn_triggered')),
                            diagnostic_count=plan.get('diagnostic_gate_count'),
                            advisory_only=bool(plan.get('macro_review_advisory') and not plan.get('macro_review_triggered')),
                        )
                    except Exception:
                        pass
    return result


def report(td, status, summary, next_objective=None, next_kind=None, artifacts=None,
           metrics_file=None, evidence_scope=None, tier=None, family=None):
    td = Path(td)
    obj = {'status': status, 'summary': summary, 'artifact_refs': artifacts or [],
           'metrics': load(metrics_file, []) if metrics_file else []}
    if evidence_scope:
        obj['evidence_scope'] = evidence_scope
    if tier:
        obj['intervention_tier'] = tier
    if family:
        obj['family_id'] = family
    if next_objective:
        obj['next_task'] = {'kind': next_kind or 'research', 'objective': next_objective}
    result = clean_result(obj, td, 0)
    atomic(td/'work-result.json', result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')
    p = sub.add_parser('prepare')
    p.add_argument('turn_dir'); p.add_argument('input'); p.add_argument('output')
    p.add_argument('--engine', default='codex', choices=('codex', 'claude'))
    p.add_argument('--session-file', default='.autoloop-session-id')
    p.add_argument('--run-pi-arbiter', action='store_true')
    p = sub.add_parser('settle')
    p.add_argument('turn_dir'); p.add_argument('--rc', type=int, default=0)
    p.add_argument('--session-file', default='.autoloop-session-id')
    p = sub.add_parser('report')
    p.add_argument('turn_dir'); p.add_argument('--status', choices=VALID_STATUS, default='partial')
    p.add_argument('--summary', required=True); p.add_argument('--next', dest='next_objective')
    p.add_argument('--next-kind'); p.add_argument('--artifact', action='append', default=[])
    p.add_argument('--metrics-file'); p.add_argument('--evidence-scope')
    p.add_argument('--tier', choices=('T0', 'T1', 'T2', 'T3'))
    p.add_argument('--family')
    a = parser.parse_args(argv)
    if a.command == 'prepare':
        prepare(a.turn_dir, a.input, a.output, a.engine, a.session_file, run_pi_arbiter=bool(a.run_pi_arbiter))
        print('WORK_UNIT_PLAN=' + str(Path(a.turn_dir)/'context-plan.json'))
    elif a.command == 'settle':
        result = settle(a.turn_dir, a.rc, a.session_file)
        print('WORK_RESULT=%s status=%s' % (Path(a.turn_dir)/'work-result.json', result['status']))
    elif a.command == 'report':
        report(a.turn_dir, a.status, a.summary, a.next_objective, a.next_kind, a.artifact,
               a.metrics_file, a.evidence_scope, tier=a.tier, family=a.family)
        print('WORK_RESULT=' + str(Path(a.turn_dir)/'work-result.json'))
    else:
        parser.print_help()
        return 64
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
