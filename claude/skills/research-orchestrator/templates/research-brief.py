#!/usr/bin/env python3
"""Read-only, bounded summaries of local Lemvo work. No controller, model or network."""
import argparse
import ast
import calendar
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import time

if __name__ == '__main__':
    sys.dont_write_bytecode = True
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as lc
strategy = lc.load_sibling(__file__, 'research-strategy.py')
ev = strategy._ev
je = lc.load_sibling(__file__, 'job-events.py')


def local(name):
    """Project files only, including when a parent is a symlink."""
    p = Path(name).resolve()
    p.relative_to(Path.cwd())
    return p


def pick(row, fields):
    out = {}
    for k in fields.split():
        val = ev.field(row, k)
        if val is not None and not isinstance(val, (list, dict)):
            out[k] = val if not isinstance(val, str) or len(val) <= 180 else val[:177] + '...'
    return out


def observation(row):
    view = ev.evaluation_view(row)
    item = pick(view, 'exp_id run_id run_uid attempt_uid observation_uid arm_id checkpoint '
                'checkpoint_id question_id status split metric_name direction seed eval_seed timestamp '
                'eval_contract eval_protocol dataset benchmark notes n unit units')
    source = str(row.get('_source') or '')
    item['source'] = (strategy.EXPERIMENTS_LOG if source == 'experiments.jsonl'
                      else source.split(':', 1)[-1])
    for axis in ev.AXES:
        item.update(pick(view, ' '.join(axis)))
    if row.get('artifact_refs') and isinstance(row['artifact_refs'], list):
        item['artifact_refs'] = [str(p)[:240] for p in row['artifact_refs'][:2]]
    if ev.reference_id(row):
        item['reference'] = ev.reference_id(row)
    if ev.metric_conflict(row):
        item['issue'] = 'conflicting_metric'
    elif ev.invalid(row) or row.get('_retracted'):
        item['issue'] = 'invalid_or_retracted'
    elif not strategy.is_completed(row):
        item['issue'] = 'incomplete'
    else:
        obs = ev.measurement_view(row) or {}
        if obs.get('name'):
            item['metric_name'] = obs['name']
        item['value'] = obs.get('value')
        if item['value'] is None:
            item['issue'] = 'no_unique_primary'
    item['observation_key'] = ev.row_key(row)
    endpoints = ev.obj(ev.field(row, 'metrics'))
    aux = [(k, ev.finite(v)) for k, v in endpoints.items()
           if k != item.get('metric_name') and ev.finite(v) is not None]
    if aux:
        item['secondary'] = dict(aux[:6])
        if len(aux) > 6:
            item['other_fields'] = len(aux) - 6
    return item


def compare(rows, aliases):
    index = ev.index_records(rows)
    cand, error = ev.resolve_record(index, aliases[0])
    if error:
        return {'issue': error, 'reference': aliases[0]}
    ref, error = ev.resolve_record(index, aliases[1], cand)
    if error:
        return {'issue': error, 'reference': aliases[1]}
    a, b = observation(cand), observation(ref)
    if cand is ref:
        return {'issue': 'same_observation'}
    if a.get('issue') or b.get('issue'):
        return {'issue': 'unresolved_measurement', 'candidate': a, 'baseline': b}
    if not (a.get('metric_name') and b.get('metric_name')):
        return {'issue': 'missing_metric_name'}
    # Pure descriptive subtraction, not a verdict or a statistical test.
    return {'candidate': a, 'baseline': b, 'candidate_minus_baseline': a['value'] - b['value']}


def job_summary(runs, limit):
    registry = local('.lemvo-jobs.json')
    jobs = lc.load_json(registry) if registry.is_file() else []
    if not isinstance(jobs, list):
        return {'jobs': [], 'jobs_issue': 'unreadable_registry'}
    state = local('.lemvo-jobstates.json')
    recent = lc.load_json(state, []) if state.is_file() else []
    recent = recent if isinstance(recent, list) else []
    summaries, terminal_rows = [], []
    for job in jobs:
        if not isinstance(job, dict) or (runs and not runs.intersection(
                ev.run_ids(job) | {str(job.get('resume_attempt_uid') or '')})):
            continue
        try:
            paths = je._collect_paths(job, 'done_files', je.SENTINEL_KEYS + je.RESULT_KEYS)
            paths += je._collect_paths(job, 'failed_files', je.FAILED_KEYS)
            for name in paths:
                local(name)
            row = je.classify(job, root=Path.cwd())
        except (OSError, ValueError, TypeError, RuntimeError):
            summaries.append(dict(pick(job, 'name run_id job_id'), status='unresolved'))
            continue
        item = pick(row, 'run_id job_id attempt_id pid pid_start name status producer_alive '
                    'result_file done_file failed_file exit_code already_harvested')
        item.update(pick(row, 'run_uid arm_id attempt_uid'))
        item.update(pick(job, 'log_file progress_file progress_path'))
        if je.confirmable(row):
            terminal_rows.append((row, item))
            metrics = ev.obj(row.get('metrics'))
            item['metrics'] = dict([(k, ev.finite(v)) for k, v in metrics.items()
                                    if ev.finite(v) is not None][:8])
        # The saved progress is a snapshot. Never infer liveness from stored state.
        keys = ('run_id', 'job_id', 'name', 'attempt_id', 'pid', 'pid_start')
        if row.get('attempt_id') or (row.get('pid') and row.get('pid_start')):
            hits = [s for s in recent if isinstance(s, dict)
                    and all(row.get(k) == s.get(k) for k in keys)]
            if len(hits) == 1 and hits[0].get('progress'):
                item['progress_snapshot'] = pick(ev.obj(hits[0]['progress']),
                    'stage completed_units total_units unit_name total_units_inferred '
                    'elapsed_sec recent_sec_per_unit eta_remaining_sec')
        summaries.append(item)
    # The same content can reappear after a correction. Confirm only this revision.
    if terminal_rows:
        keys = je.terminal_keys([r for r, _ in terminal_rows], local('.lemvo-receipts'))
        for (_, item), key in zip(terminal_rows, keys):
            if key:
                item['event_key'] = key
    # Active work and new events before entries already harvested by a prior turn.
    summaries.sort(key=lambda j: bool(j.get('already_harvested')))
    return {'jobs': summaries[:limit], 'job_count': len(summaries),
            'job_states': Counter(str(j.get('status', 'unknown')) for j in summaries)}


def gpu_snapshot():
    exe = shutil.which('nvidia-smi')
    if not exe:
        return {'issue': 'nvidia-smi unavailable'}
    try:
        local(exe)
    except ValueError:
        pass
    else:
        return {'issue': 'untrusted project executable'}
    try:
        data = subprocess.check_output([exe, '--query-gpu=index,memory.free,utilization.gpu',
                                        '--format=csv,noheader,nounits'],
                                       stderr=subprocess.DEVNULL, timeout=4)
        return {'columns': ['index', 'free_MiB', 'utilization_pct'],
                'snapshot': data.decode('ascii', errors='replace').splitlines()[:32]}
    except (OSError, subprocess.SubprocessError):
        return {'issue': 'GPU telemetry unavailable'}


def dispatch_snapshot(registered, reconciled, previous, receipts, evidence_id, limit=6):
    """Project the controller's one reconciliation, without probing jobs a second time.

    Compare against the last successful handoff. A vanished job is not a result;
    only a receipt or a recorded observation can supply that result.
    """
    known = isinstance(reconciled, list)
    rows = reconciled if known else registered
    old = (previous or {}).get('dispatch_jobs') or {}
    old = old if isinstance(old, dict) else {}
    jobs, stamps = [], {}
    counts = Counter()
    for row in rows:
        if not isinstance(row, dict):
            continue
        ident = {k: row[k] for k in ('job_id', 'run_id', 'run_uid', 'name', 'attempt_uid',
                 'attempt_id', 'pid', 'pid_start') if row.get(k) is not None}
        key = hashlib.sha256(ev.canonical(ident).encode()).hexdigest()[:24]
        state = str(row.get('status') or 'unknown')[:42] if known else 'registered (unverified)'
        counts[state] += 1
        item = pick(row, 'job_id run_uid run_id name attempt_uid attempt_id pid pid_start delivery_batch_id delivery_batch_size')
        item['state'] = state
        if known:
            progress = pick(ev.obj(row.get('progress')), 'stage completed_units total_units unit_name')
            if progress:
                item['progress'] = progress
        stamp = hashlib.sha256(ev.canonical(item).encode()).hexdigest()[:20]
        stamps[key] = stamp
        changed = old.get(key) != stamp
        jobs.append((changed, bool(row.get('already_harvested')), item))
    # Long histories can otherwise fill the whole brief with old, finished work.
    jobs.sort(key=lambda j: (j[1], j[2]['state'] not in ('running', 'exit_pending'), not j[0]))
    # A fresh session still needs a picture of live siblings, even if unchanged.
    brief = {'registered': len(jobs), 'state_counts': dict(counts),
             'changed_or_new': sum(1 for j in jobs if j[0]),
             'shown': [j[2] for j in jobs[:limit]],
             'delivered': len(receipts),
             'evidence_changed': bool(evidence_id and evidence_id != (previous or {}).get('evidence_id'))}
    if len(jobs) > limit:
        brief['additional'] = len(jobs) - limit
    return brief, stamps


ERROR = re.compile(r'Traceback \(most recent call last\)|out of memory|\b\w*(?:error|exception)\b'
                   r'|\bfatal\b|\bfailed\b|segmentation fault|killed process', re.I)
LOG_WINDOW = 512 * 1024


def log_excerpt(name, cursor, limit):
    path = local(name)
    if not path.is_file() or path.suffix.lower() not in ('.log', '.out', '.err', '.txt', '.jsonl'):
        raise ValueError('expected a project log (.log/.out/.err/.txt/.jsonl)')
    result = {'path': name}
    with path.open('rb') as stream:
        st = os.fstat(stream.fileno())

        def token(offset):
            # Detect truncation/regrowth or replacement without writing a cursor file.
            stream.seek(max(0, offset - 128))
            tail = stream.read(min(offset, 128))
            ident = ('%s:%s:%s:' % (path, st.st_dev, st.st_ino)).encode()
            return '%d:%s' % (offset, hashlib.sha256(ident + tail).hexdigest()[:20])

        start = 0
        if cursor:
            start = int(cursor.partition(':')[0])
            if start < 0 or start > st.st_size or token(start) != cursor:
                start = 0
                result['reset'] = True
        stream.seek(start)
        data = stream.read(min(LOG_WINDOW, st.st_size - start))
        if start + len(data) < st.st_size and b'\n' in data:
            data = data[:data.rfind(b'\n') + 1]
        end = start + len(data)
        result.update(scanned_bytes=[start, end], more=end < st.st_size, next_cursor=token(end))
        lines = data.decode('utf-8', errors='replace').splitlines()
        error = next(((n, s) for n, s in enumerate(lines, 1) if ERROR.search(s)), None)
        result['first_error_in_window'] = error[1][:320] if error else None
        if error:
            result['error_line_in_window'] = error[0]
        if path.suffix.lower() == '.jsonl':
            points = []
            for n, s in enumerate(lines, 1):
                try:
                    row = ev.obj(json.loads(s))
                except ValueError:
                    continue
                step = ev.field(row, 'step', 'global_step', 'epoch', 'iteration')
                if ev.finite(step) is None:
                    continue
                metrics = ev.obj(row.get('metrics')) or row
                point = {str(k)[:80]: ev.finite(v) for k, v in metrics.items()
                         if k not in ('step', 'global_step', 'epoch', 'iteration') and ev.finite(v) is not None}
                if point:
                    points.append(dict(line=n, step=step, metrics=dict(list(point.items())[:8])))
            if points:
                result['curve'] = points[-limit:]
                result['curve_count'] = len(points)
        if 'curve' not in result:
            result['last_in_window'] = [s[:240] for s in lines[-limit:]]
        if result['more']:
            stream.seek(max(end, st.st_size - 8192))
            result['tail_preview'] = [s[:240] for s in stream.read(8192).decode(
                'utf-8', errors='replace').splitlines()[-2:]]
    return result


def symbol_excerpt(path, symbol, limit):
    """Read syntax only. Never import or run project code."""
    file = local(path)
    if file.suffix.lower() != '.py' or not symbol.isidentifier() or file.stat().st_size > 4194304:
        raise ValueError('expected a local Python file <=4 MiB and a simple symbol name')
    text = file.read_text(encoding='utf-8-sig')
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {'path': path, 'issue': 'parse_error', 'line': exc.lineno}
    defs, calls = [], []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == symbol:
            end = getattr(n, 'end_lineno', None) or max(getattr(node, 'lineno', 0) for node in ast.walk(n))
            defs.append(dict(line=n.lineno, end=end,
                             snippet='\n'.join(lines[n.lineno-1:min(n.lineno+29, end)])[:1800]))
        if isinstance(n, ast.Call) and (getattr(n.func, 'id', '') or getattr(n.func, 'attr', '')) == symbol:
            calls.append(dict(line=n.lineno, snippet=lines[n.lineno-1].strip()[:180]))
    return dict(path=path, symbol=symbol, definitions=defs[:min(limit, 3)], definition_count=len(defs),
                call_sites=calls[:limit], call_count=len(calls))


def activity(turn):
    """Optional per-turn trace statistics. Never add stream usage to the ledger."""
    path = local(Path('turns') / turn / 'engine-stdout.jsonl')
    if not path.is_file():
        return {'issue': 'missing_trace'}
    counts, reads = Counter(), Counter()
    observer = lc.RequestContextObserver()
    with path.open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            try:
                x = ev.obj(json.loads(line))
            except ValueError:
                continue
            observer.feed(x)
            kind = x.get('type')
            if kind == 'result':
                counts['cli_num_turns'] = x.get('num_turns')
            elif kind in ('assistant', 'user'):
                message = ev.obj(x.get('message'))
                content = message.get('content')
                for e in content if isinstance(content, list) else []:
                    if ev.obj(e).get('type') == 'tool_use':
                        counts['tool_calls'] += 1
                        source = ev.obj(e.get('input')).get('file_path')
                        if e.get('name') == 'Read' and source:
                            reads[str(source)] += 1
                    elif ev.obj(e).get('type') == 'tool_result':
                        counts['tool_result_chars'] += len(str(e.get('content', '')))
            elif kind == 'item.completed':
                item = ev.obj(x.get('item'))
                if item.get('type') in ('command_execution', 'mcp_tool_call', 'file_change'):
                    counts['tool_calls'] += 1
                    counts['tool_result_chars'] += len(str(item.get('aggregated_output') or item.get('result') or ''))
    usage = observer.snapshot(path) or {}
    out = dict(counts, assistant_ids=len(observer.order) or None,
               observed_peak_input=usage.get('peak_input_tokens'),
               repeated_read_calls=sum(n-1 for n in reads.values()) if reads else None)
    if 'main_session' in usage:
        for field, key in (('main_session_usage', 'main_session'), ('subagent_usage', 'subagents')):
            summary = usage[key]
            out[field] = {k: summary[k] for k in ('requests', 'uncached_input', 'cache_read', 'cache_write')}
            out[field]['total_input'] = summary['input_tokens']
        out['total_observed_input'] = usage['observed_total_input_tokens']
        out['subagent_input_share'] = usage['subagent_input_share']
        out['has_partial_inputs'] = usage.get('has_partial_inputs', False)
    return out


def utc(ts):
    try:
        return calendar.timegm(time.strptime(ts, '%Y-%m-%dT%H:%M:%SZ'))
    except (TypeError, ValueError, OverflowError):
        return None


def usage_summary(args):
    """Only settled accounting, with missing or overlapping fields kept explicit."""
    path = local('.autoloop-prep-ledger.jsonl')
    if not path.is_file():
        return {'issue': 'missing_ledger'}
    by_id = {}
    ignored = 0
    with path.open(encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                row = ev.obj(json.loads(line))
            except ValueError:
                ignored += 1
                continue
            key = row.get('turn_id')
            if row.get('type') not in ('work-turn', 'prep-turn', 'runtime-error', 'runtime-interrupted',
                                       'wait-assessment', 'service-error', 'recovered-turn'):
                continue
            if not isinstance(key, str) or not re.fullmatch(r'[\w.-]+', key) or key in ('.', '..'):
                ignored += 1
                continue
            by_id.setdefault(key, row)

    items = list(by_id.values())
    selected = [i for i, row in enumerate(items) if not args.turn or row['turn_id'] in args.turn]
    result = {'source': path.name, 'matching_turns': len(selected), 'ignored_lines': ignored, 'turns': []}
    fields = ('uncached_input', 'cache_read', 'cache_write', 'output')
    if args.prices:
        result['rates_usd_per_million'] = dict(zip(fields, args.prices))
    for i in selected[-args.limit:]:
        row = items[i]
        tid = row['turn_id']
        engine = str(row.get('cost_scope', '')).partition('engine=')[2].split(';')[0]
        if not engine:
            engine = ev.obj(lc.load_json(local(Path('turns') / tid / 'manifest.json'))).get('engine')
        counts = [ev.finite(row.get(k)) for k in ('tokens_in', 'cache_read', 'cache_write', 'tokens_out')]
        counts = [int(x) if x is not None and x >= 0 and x.is_integer() else None for x in counts]
        raw = counts[0]
        basis = args.input_basis
        if basis == 'auto':
            basis = 'exclusive' if engine == 'claude' else 'unknown'
        if basis == 'unknown':
            counts[0] = None
        elif basis.startswith('includes-'):
            subtract = counts[1:3] if basis == 'includes-cache' else counts[1:2]
            counts[0] = (raw - sum(subtract) if None not in subtract
                         and raw is not None and raw >= sum(subtract) else None)
        entry = dict(zip(fields, counts))
        entry.update(turn=tid, engine=engine, input_reported=raw, input_basis=basis,
                     event=row['type'], wall_sec=ev.finite(row.get('wall_sec')),
                     reported_delta_usd=ev.finite(row.get('cost_usd_delta')))
        if args.prices:
            entry['estimated_usd'] = (sum(v * p for v, p in zip(counts, args.prices)) / 1e6
                                      if None not in counts else None)
        if row['type'] == 'service-error':
            wr = ev.obj(lc.load_json(local(Path('turns') / tid / 'work-result.json')))
            entry['http_429'] = bool(re.search(r'\b429\b', str(wr.get('summary')))) if wr else None
            if i + 1 < len(items):
                after = local(Path('turns') / items[i+1]['turn_id'] / 'manifest.json')
                start = utc(ev.obj(lc.load_json(after)).get('started_utc'))
                end = utc(row.get('ts'))
                if start and end and start >= end:
                    entry['gap_to_next_dispatch_sec'] = start - end
        if args.activity:
            entry['trace'] = activity(tid)
        result['turns'].append(entry)
    result['shown_totals'] = {}
    for key in fields + (('estimated_usd',) if args.prices else ()):
        vals = [item[key] for item in result['turns']]
        result['shown_totals'][key] = sum(vals) if vals and None not in vals else None
    return result


def source_table(name):
    """Project explicit numeric measurements without inventing units, winners or runs."""
    if not isinstance(name, str) or not name.lower().endswith('.json'):
        return None
    path = local(name)
    parents = path.relative_to(Path.cwd()).parents
    if Path('.lemvo-delivery') in parents or Path('logs/batches') in parents:
        return None
    if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        return None
    with path.open('rb') as fp:
        raw = fp.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        return None
    obj = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(obj, dict) or not strategy.legacy_observation(obj) or ev.invalid(obj) or ev.pending(obj):
        return None
    rows = []
    def visit(part, loc):
        if not isinstance(part, dict) or len(loc) > 6 or len(rows) >= 128 or ev.invalid(part) or ev.pending(part):
            return
        values = {}
        for k, v in part.items():
            if len(k) > 90 or len(values) >= 24:
                continue
            if type(v) in (float, int) and ev.finite(v) is not None:
                values[k] = v
            elif isinstance(v, list) and len(v) == 2 and all(
                    type(x) in (float, int) and ev.finite(x) is not None for x in v):
                values[k] = v
        if values:
            rows.append({'path': loc, 'values': values})
        for k, v in part.items():
            if isinstance(v, dict) and len(k) <= 120:
                visit(v, loc + [k])
    for key in ('arms', 'pairs', 'metrics'):
        visit(obj.get(key), [key])
    if not rows and isinstance(obj.get('result'), dict):
        visit(obj['result'].get('metrics'), ['result', 'metrics'])
    if not rows:
        return None
    return {'file': path.relative_to(Path.cwd()).as_posix(), 'sha256': hashlib.sha256(raw).hexdigest(),
            'scope': pick(obj, 'run_id attempt_uid arm_id eval_contract split metric_name protocol preset'),
            'rows': rows}


def measurement_tables(refs):
    tables, seen = [], set()
    for ref in (refs if isinstance(refs, list) else []):
        name = ref.get('path') if isinstance(ref, dict) else ref
        if not isinstance(name, str) or name in seen or not name.lower().endswith('.json'):
            continue
        seen.add(name)
        try:
            tab = source_table(name)
        except (OSError, ValueError, OverflowError, RecursionError, RuntimeError):
            tab = None
        if tab and not any(t['file'] == tab['file'] for t in tables):
            tables.append(tab)
        if len(tables) >= 8 or len(seen) >= 24:
            break
    tables.sort(key=lambda t: t['rows'][0]['path'][0] != 'arms')
    return tables


def table_excerpt(tables, budget=1800):
    lines = []
    for table in tables:
        file = table['file']
        if len(file) > 240:
            continue
        header = file + '  sha256=' + table['sha256'][:12]
        lines.append(header)
        budget -= len(header)
        for row in sorted(table['rows'], key=lambda r: len(r['path'])):
            text = ev.canonical(row)
            if len(text) > budget:
                lines.append('More rows in source.')
                return '\n'.join(lines)
            budget -= len(text)
            lines.append(text)
        if budget < 100:
            break
    return '\n'.join(lines)


_PRED_CONTAINER_KEYS = (
    'predictions', 'vstar_preds', 'cvbench_preds', 'preds',
    'per_sample', 'samples', 'records', 'results', 'items', 'rows', 'outputs',
)
_SAMPLE_ID_KEYS = ('id', 'sample_id', 'question_id', 'qid', 'example_id', 'uid', 'idx', 'index')
_SCORE_KEYS = ev.SAMPLE_SCORE_KEYS
_PRED_KEYS = ('pred', 'prediction', 'predicted', 'answer', 'model_answer', 'output', 'choice')
_GT_KEYS = ('gt', 'ground_truth', 'label', 'gold', 'target', 'reference', 'expected', 'gt_answer')


def _load_sample_records(name, max_bytes=32 * 1024 * 1024):
    path = local(name)
    if not path.is_file():
        raise ValueError('missing file: %s' % name)
    if path.stat().st_size > max_bytes:
        raise ValueError('file exceeds %d bytes limit: %s' % (max_bytes, name))
    raw = path.read_text(encoding='utf-8-sig', errors='replace')
    if path.suffix.lower() == '.jsonl':
        rows = []
        for line in raw.splitlines():
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
        return rows
    data = json.loads(raw)
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for k in _PRED_CONTAINER_KEYS:
            val = data.get(k)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
        # Generic fallback for benchmark-named lists like blink_preds / mmstar_predictions.
        for k, val in data.items():
            kl = str(k).lower()
            if isinstance(val, list) and val and isinstance(val[0], dict) and (
                kl.endswith('_preds') or kl.endswith('_predictions') or kl.endswith('_samples')
            ):
                return [r for r in val if isinstance(r, dict)]
        dict_lists = [
            val for val in data.values()
            if isinstance(val, list) and val and all(isinstance(x, dict) for x in val[:5])
        ]
        if len(dict_lists) == 1:
            return [r for r in dict_lists[0] if isinstance(r, dict)]
    raise ValueError('no per-sample record list found in %s' % name)


def _to_score_float(val):
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    return ev.finite(val)


def _norm_label(val):
    if val is None:
        return None
    if isinstance(val, bool):
        return 'true' if val else 'false'
    if isinstance(val, (int, float)):
        fv = ev.finite(val)
        if fv is None:
            return None
        return str(int(fv)) if float(int(fv)) == fv else str(fv)
    return str(val).strip().casefold()


def _index_rows_by_id(rows, id_key, score_fn):
    """Index rows strictly 1-to-1 by sample ID, tracking duplicates and conflicting repeats."""
    seen = {}
    dup_rows = 0
    dup_ids = []
    dup_id_set = set()
    conflict_ids = []
    conflict_set = set()
    missing_id_rows = 0
    unscored_rows = 0
    for row in rows:
        rk = row.get(id_key)
        if rk is None or str(rk).strip() == '':
            missing_id_rows += 1
            continue
        sid = str(rk)
        sc, gt_norm = score_fn(row)
        if sc is None:
            unscored_rows += 1
            continue
        if sid in seen:
            dup_rows += 1
            if sid not in dup_id_set:
                dup_id_set.add(sid)
                dup_ids.append(sid)
            prev_sc, prev_gt = seen[sid]
            if prev_sc != sc or prev_gt != gt_norm:
                if sid not in conflict_set:
                    conflict_set.add(sid)
                    conflict_ids.append(sid)
            continue
        seen[sid] = (sc, gt_norm)
    for cid in conflict_set:
        seen.pop(cid, None)
    return seen, {
        'duplicate_rows': dup_rows,
        'duplicate_ids': dup_ids,
        'conflicting_ids': conflict_ids,
        'missing_id_rows': missing_id_rows,
        'unscored_rows': unscored_rows,
    }


def _mcnemar_exact_p(b, c):
    """Exact two-sided binomial p-value for McNemar discordant counts (b, c), pure stdlib."""
    n = int(b) + int(c)
    if n <= 0:
        return 1.0
    k = min(int(b), int(c))
    # P(X <= k) for Binomial(n, 0.5), doubled and capped at 1.0.
    log_half_n = -n * math.log(2.0)
    log_n_fact = math.lgamma(n + 1.0)
    tail = 0.0
    for i in range(k + 1):
        lp = log_n_fact - math.lgamma(i + 1.0) - math.lgamma(n - i + 1.0) + log_half_n
        tail += math.exp(lp)
    return min(1.0, round(2.0 * tail, 6))


def paired_stats(cand_file, base_file, score_key=None, id_key=None, n_boot=2000, seed=0,
                 pred_key=None, gt_key=None, dedupe_identical=False,
                 cand_id_key=None, base_id_key=None, allow_positional=False):
    """Deterministic 1-to-1 paired sample-level comparison (McNemar + bootstrap CI, zero LLM)."""
    cand_rows = _load_sample_records(cand_file)
    base_rows = _load_sample_records(base_file)
    return _paired_rows(cand_rows, base_rows, score_key, id_key, n_boot, seed,
                        pred_key, gt_key, dedupe_identical, cand_id_key, base_id_key,
                        allow_positional, cand_file, base_file)


def _paired_rows(cand_rows, base_rows, score_key, id_key, n_boot=2000, seed=0,
                 pred_key=None, gt_key=None, dedupe_identical=False,
                 cand_id_key=None, base_id_key=None, allow_positional=False,
                 cand_file=None, base_file=None):
    """Share the same estimator with an owner holding verified in-memory shards."""
    if not cand_rows or not base_rows:
        return {'issue': 'empty_records', 'n_cand': len(cand_rows), 'n_base': len(base_rows)}

    cand_detected_ids = [k for k in _SAMPLE_ID_KEYS if any(k in r for r in cand_rows[:10])]
    base_detected_ids = [k for k in _SAMPLE_ID_KEYS if any(k in r for r in base_rows[:10])]
    resolved_cand_id = cand_id_key or id_key
    resolved_base_id = base_id_key or id_key
    if not resolved_cand_id and not resolved_base_id:
        shared_ids = [k for k in cand_detected_ids if k in base_detected_ids]
        if shared_ids:
            resolved_cand_id = resolved_base_id = shared_ids[0]
        elif (cand_detected_ids or base_detected_ids) and not allow_positional:
            # Never silently fall back to positional pairing when either side carries sample IDs!
            cand_dup_check = {}
            base_dup_check = {}
            if cand_detected_ids:
                _, cand_dup_check = _index_rows_by_id(cand_rows, cand_detected_ids[0], lambda _r: (1.0, None))
            if base_detected_ids:
                _, base_dup_check = _index_rows_by_id(base_rows, base_detected_ids[0], lambda _r: (1.0, None))
            if cand_dup_check.get('duplicate_rows') or base_dup_check.get('duplicate_rows'):
                return {
                    'issue': 'duplicate_sample_ids',
                    'cand_id_keys': cand_detected_ids,
                    'base_id_keys': base_detected_ids,
                    'n_cand': len(cand_rows), 'n_base': len(base_rows),
                    'duplicate_cand_rows': int(cand_dup_check.get('duplicate_rows') or 0),
                    'duplicate_base_rows': int(base_dup_check.get('duplicate_rows') or 0),
                    'duplicate_cand_ids': (cand_dup_check.get('duplicate_ids') or [])[:10],
                    'duplicate_base_ids': (base_dup_check.get('duplicate_ids') or [])[:10],
                    'hint': 'files use different ID columns and contain duplicate IDs; clean IDs and pass --cand-id-key / --base-id-key explicitly',
                }
            return {
                'issue': 'id_key_mismatch',
                'cand_id_keys': cand_detected_ids,
                'base_id_keys': base_detected_ids,
                'n_cand': len(cand_rows), 'n_base': len(base_rows),
                'hint': 'candidate and baseline use different or asymmetric sample ID columns; pass --cand-id-key and --base-id-key (or --allow-positional if aligned by row order)',
            }
    elif bool(resolved_cand_id) != bool(resolved_base_id):
        return {
            'issue': 'id_key_mismatch',
            'cand_id_key': resolved_cand_id,
            'base_id_key': resolved_base_id,
            'hint': 'pass both --cand-id-key and --base-id-key (or shared --id-key)',
        }
    resolved_id = (
        resolved_cand_id if resolved_cand_id == resolved_base_id
        else ('%s->%s' % (resolved_cand_id, resolved_base_id) if resolved_cand_id else None)
    )

    scoring_mode = 'score_key'
    resolved_score = score_key
    resolved_pred = pred_key
    resolved_gt = gt_key

    if resolved_pred or resolved_gt:
        scoring_mode = 'pred_eq_gt'
        if not resolved_pred:
            for k in _PRED_KEYS:
                if any(k in r for r in cand_rows[:5]) and any(k in r for r in base_rows[:5]):
                    resolved_pred = k
                    break
        if not resolved_gt:
            for k in _GT_KEYS:
                if any(k in r for r in cand_rows[:5]) and any(k in r for r in base_rows[:5]):
                    resolved_gt = k
                    break
        if not resolved_pred or not resolved_gt:
            return {
                'issue': 'missing_pred_or_gt_key',
                'pred_key': resolved_pred, 'gt_key': resolved_gt,
                'hint': 'pass both --pred-key and --gt-key explicitly',
            }
    elif not resolved_score:
        for k in _SCORE_KEYS:
            if (any(k in r and _to_score_float(r.get(k)) is not None for r in cand_rows[:5])
                    and any(k in r and _to_score_float(r.get(k)) is not None for r in base_rows[:5])):
                resolved_score = k
                break
        if not resolved_score:
            for pk in _PRED_KEYS:
                if any(pk in r for r in cand_rows[:5]) and any(pk in r for r in base_rows[:5]):
                    resolved_pred = pk
                    break
            for gk in _GT_KEYS:
                if any(gk in r for r in cand_rows[:5]) and any(gk in r for r in base_rows[:5]):
                    resolved_gt = gk
                    break
            if resolved_pred and resolved_gt:
                scoring_mode = 'pred_eq_gt'
            else:
                return {
                    'issue': 'missing_score_key',
                    'hint': 'pass --score-key or --pred-key/--gt-key explicitly',
                }

    # Always resolve comparable ground-truth labels when present on both sides, even in score_key mode.
    if not resolved_gt:
        for gk in _GT_KEYS:
            if any(gk in r for r in cand_rows[:5]) and any(gk in r for r in base_rows[:5]):
                resolved_gt = gk
                break

    def _extract_score(row):
        gv = _norm_label(row.get(resolved_gt)) if resolved_gt else None
        if scoring_mode == 'pred_eq_gt':
            pv = _norm_label(row.get(resolved_pred))
            if pv is None or gv is None:
                return None, None
            return (1.0 if pv == gv else 0.0), gv
        return _to_score_float(row.get(resolved_score)), gv

    pairs = []
    gt_mismatch_ids = []
    dup_info = {}
    if resolved_cand_id and resolved_base_id:
        base_map, base_diag = _index_rows_by_id(base_rows, resolved_base_id, _extract_score)
        cand_map, cand_diag = _index_rows_by_id(cand_rows, resolved_cand_id, _extract_score)
        has_conflicts = bool(cand_diag['conflicting_ids'] or base_diag['conflicting_ids'])
        has_dups = bool(cand_diag['duplicate_rows'] or base_diag['duplicate_rows'])
        if has_conflicts:
            return {
                'issue': 'conflicting_duplicate_ids',
                'id_key': resolved_id,
                'n_cand': len(cand_rows), 'n_base': len(base_rows),
                'conflicting_cand_ids': cand_diag['conflicting_ids'][:10],
                'conflicting_base_ids': base_diag['conflicting_ids'][:10],
                'duplicate_cand_rows': cand_diag['duplicate_rows'],
                'duplicate_base_rows': base_diag['duplicate_rows'],
                'hint': 'same sample ID appears multiple times with different scores/labels; clean or pass a unique --id-key',
            }
        if has_dups and not dedupe_identical:
            return {
                'issue': 'duplicate_sample_ids',
                'id_key': resolved_id,
                'n_cand': len(cand_rows), 'n_base': len(base_rows),
                'duplicate_cand_rows': cand_diag['duplicate_rows'],
                'duplicate_base_rows': base_diag['duplicate_rows'],
                'duplicate_cand_ids': cand_diag['duplicate_ids'][:10],
                'duplicate_base_ids': base_diag['duplicate_ids'][:10],
                'hint': 'sample IDs must be unique for 1-to-1 paired stats; deduplicate, pass a unique --id-key, or pass --dedupe-identical for exact repeats',
            }
        if has_dups and dedupe_identical:
            dup_info = {
                'duplicate_cand_rows_collapsed': cand_diag['duplicate_rows'],
                'duplicate_base_rows_collapsed': base_diag['duplicate_rows'],
                'duplicate_cand_ids': cand_diag['duplicate_ids'][:10],
                'duplicate_base_ids': base_diag['duplicate_ids'][:10],
            }
        for sid, (cv, c_gt) in cand_map.items():
            b_ent = base_map.get(sid)
            if b_ent is None:
                continue
            bv, b_gt = b_ent
            if resolved_gt and c_gt is not None and b_gt is not None and c_gt != b_gt:
                gt_mismatch_ids.append(sid)
                continue
            pairs.append((sid, cv, bv))
        if gt_mismatch_ids:
            return {
                'issue': 'gt_mismatch',
                'id_key': resolved_id,
                'gt_key': resolved_gt,
                'gt_mismatch_count': len(gt_mismatch_ids),
                'gt_mismatch_ids': gt_mismatch_ids[:10],
                'hint': 'candidate and baseline disagree on ground-truth labels for the same sample ID',
            }
    else:
        if len(cand_rows) != len(base_rows):
            return {
                'issue': 'unaligned_positional_lengths',
                'n_cand': len(cand_rows), 'n_base': len(base_rows),
                'hint': 'add sample IDs or pass --id-key to pair files of different lengths',
            }
        for idx in range(len(cand_rows)):
            cv, c_gt = _extract_score(cand_rows[idx])
            bv, b_gt = _extract_score(base_rows[idx])
            if resolved_gt and c_gt is not None and b_gt is not None and c_gt != b_gt:
                gt_mismatch_ids.append(str(idx))
                continue
            if cv is not None and bv is not None:
                pairs.append((str(idx), cv, bv))
        if gt_mismatch_ids:
            return {
                'issue': 'gt_mismatch',
                'id_key': '(positional)',
                'gt_key': resolved_gt,
                'gt_mismatch_count': len(gt_mismatch_ids),
                'gt_mismatch_ids': gt_mismatch_ids[:10],
            }

    n = len(pairs)
    if n == 0:
        return {
            'issue': 'no_aligned_pairs',
            'id_key': resolved_id,
            'scoring_mode': scoring_mode,
            'score_key': resolved_score,
            'pred_key': resolved_pred,
            'gt_key': resolved_gt,
        }

    c_vals = [p[1] for p in pairs]
    b_vals = [p[2] for p in pairs]
    diffs = [c - b for c, b in zip(c_vals, b_vals)]
    c_mean = sum(c_vals) / float(n)
    b_mean = sum(b_vals) / float(n)
    delta = c_mean - b_mean
    if n > 1:
        var = sum((d - delta) ** 2 for d in diffs) / float(n - 1)
        std_d = math.sqrt(max(0.0, var))
        se_d = std_d / math.sqrt(float(n))
    else:
        std_d, se_d = 0.0, 0.0

    boots = max(100, min(10000, int(n_boot)))
    rng = random.Random(int(seed))
    boot_means = []
    for _ in range(boots):
        acc = 0.0
        for _j in range(n):
            acc += diffs[rng.randrange(n)]
        boot_means.append(acc / float(n))
    boot_means.sort()
    lo = boot_means[int(0.025 * boots)]
    hi = boot_means[min(boots - 1, int(0.975 * boots))]

    out = {
        'candidate_file': cand_file,
        'baseline_file': base_file,
        'id_key': resolved_id or '(positional)',
        'scoring_mode': scoring_mode,
        'score_key': resolved_score if scoring_mode == 'score_key' else ('%s==%s' % (resolved_pred, resolved_gt)),
        'n_cand': len(cand_rows),
        'n_base': len(base_rows),
        'n_paired': n,
        'cand_mean': round(c_mean, 6),
        'base_mean': round(b_mean, 6),
        'delta': round(delta, 6),
        'paired_std': round(std_d, 6),
        'paired_se': round(se_d, 6),
        'bootstrap_ci95': [round(lo, 6), round(hi, 6)],
        'bootstrap_resamples': boots,
    }
    if scoring_mode == 'pred_eq_gt':
        out['pred_key'] = resolved_pred
        out['gt_key'] = resolved_gt
    if dup_info:
        out.update(dup_info)
    if all(v in (0.0, 1.0) for v in c_vals) and all(v in (0.0, 1.0) for v in b_vals):
        both_r = sum(1 for _, c, b in pairs if c == 1.0 and b == 1.0)
        cand_only = [sid for sid, c, b in pairs if c == 1.0 and b == 0.0]
        base_only = [sid for sid, c, b in pairs if c == 0.0 and b == 1.0]
        both_w = sum(1 for _, c, b in pairs if c == 0.0 and b == 0.0)
        out['mcnemar'] = {
            'both_right': both_r,
            'cand_only': len(cand_only),
            'base_only': len(base_only),
            'both_wrong': both_w,
            'exact_p_two_sided': _mcnemar_exact_p(len(cand_only), len(base_only)),
            'cand_only_sample_ids': cand_only[:5],
            'base_only_sample_ids': base_only[:5],
        }
    return out


def seed_summary(files=None, metric_key=None, ledger_rows=None, seed_family=None):
    """Aggregate deterministic multi-seed summary from JSON files or experiments ledger."""
    items = []
    excluded = []
    chosen_metric = metric_key
    if files:
        for name in files:
            p = local(name)
            if not p.is_file():
                excluded.append({'file': name, 'issue': 'missing'})
                continue
            try:
                obj = json.loads(p.read_text(encoding='utf-8-sig', errors='replace'))
            except ValueError:
                excluded.append({'file': name, 'issue': 'corrupt_json'})
                continue
            seed_val = (obj.get('seed') if isinstance(obj, dict) else None)
            if seed_val is None and isinstance(obj, dict):
                seed_val = obj.get('eval_seed')
            if seed_val is None:
                m = re.search(r'seed[_-]?(\d+)', p.name, re.I)
                if m:
                    seed_val = int(m.group(1))
            canon_seed = ev.canonical_seed(seed_val)
            seed_disp = int(canon_seed) if (canon_seed is not None and re.fullmatch(r'[+-]?\d+', canon_seed)) else canon_seed
            rec_issue = je.seed_record_issue(obj)
            if rec_issue is not None:
                excluded.append({'file': name, 'seed': seed_disp, 'issue': rec_issue})
                continue
            m_name, val = ev.seed_metric(obj, metric_key=chosen_metric)
            if not chosen_metric and m_name:
                chosen_metric = m_name
            if val is None:
                excluded.append({'file': name, 'seed': seed_disp, 'issue': 'missing_or_non_finite_metric'})
                continue
            items.append({'file': name, 'seed': seed_disp, '_canon_seed': canon_seed, 'value': val})
    elif ledger_rows is not None and seed_family:
        # Select the comparison arm before filtering scores. A failed method
        # must never silently turn into a summary of its successful baseline.
        query = str(seed_family).strip().casefold()
        prefix = query.rstrip('*')
        rows = [(str(ev.field(r, 'family_id', 'method_branch', 'branch') or '').strip().casefold(),
                 str(ev.field(r, 'exp_id', 'run_id') or '').casefold(), r)
                for r in ledger_rows if isinstance(r, dict)]
        exact = any(fid == query for fid, _, _ in rows)
        for fid, rid, r in rows:
            match = fid == query if exact else (fid.startswith(prefix) or rid.startswith(prefix))
            if not prefix or not match or ev.invalid(r) or r.get('_retracted') or not strategy.is_completed(r):
                continue
            rec_issue = je.seed_record_issue(r)
            if rec_issue is not None:
                excluded.append({'run_id': str(ev.field(r, 'exp_id', 'run_id') or ''), 'issue': rec_issue})
                continue
            obs = ev.measurement_view(r) or {}
            val = None
            if chosen_metric:
                val = _to_score_float(ev.obj(ev.field(r, 'metrics')).get(chosen_metric))
                if val is None and obs.get('name') == chosen_metric:
                    val = obs.get('value')
            else:
                val = obs.get('value')
                if obs.get('name'):
                    chosen_metric = obs['name']
            if val is not None:
                raw_seed = ev.field(r, 'seed', 'eval_seed')
                canon_seed = ev.canonical_seed(raw_seed)
                seed_disp = int(canon_seed) if (canon_seed is not None and re.fullmatch(r'[+-]?\d+', canon_seed)) else canon_seed
                items.append({
                    'run_id': str(ev.field(r, 'exp_id', 'run_id') or ''),
                    'seed': seed_disp,
                    '_canon_seed': canon_seed,
                    'value': float(val),
                })

    # Detect ambiguous duplicate canonical seeds among valid included entries (never require seed on legacy files).
    seen_canon = {}
    dup_canon = []
    for entry in items:
        cs = entry.get('_canon_seed')
        if cs is None:
            continue
        if cs in seen_canon:
            if cs not in dup_canon:
                dup_canon.append(cs)
        else:
            seen_canon[cs] = entry
    public_items = [{k: v for k, v in x.items() if k != '_canon_seed'} for x in items]
    if dup_canon:
        out_dup = {
            'issue': 'duplicate_seed_entries',
            'metric': chosen_metric,
            'duplicate_seeds': [int(x) if re.fullmatch(r'[+-]?\d+', x) else x for x in dup_canon],
            'per_seed': public_items,
            'hint': 'multiple valid records share the same canonical seed; select one attempt per seed before aggregating',
        }
        if excluded:
            out_dup['excluded_entries'] = excluded
        return out_dup

    vals = [x['value'] for x in public_items if x.get('value') is not None]
    stats = ev.summarize_seed_values(vals) if hasattr(ev, 'summarize_seed_values') else None
    if not stats:
        out_empty = {'issue': 'no_numeric_values', 'metric': chosen_metric, 'entries': public_items}
        if excluded:
            out_empty['excluded_entries'] = excluded
        return out_empty
    out = {
        'metric': chosen_metric,
        'n_seeds': stats['n'],
        'mean': stats['mean'],
        'std': stats['std'],
        'min': stats['min'],
        'median': stats['median'],
        'max': stats['max'],
        'per_seed': public_items,
    }
    if excluded:
        out['excluded_entries'] = excluded
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', default='.')
    p.add_argument('--table', action='append', metavar='RESULT.json',
                   help='read a project-local measurement table, repeat for more sources')
    p.add_argument('--paired-stats', nargs=2, metavar=('CAND.json', 'BASE.json'),
                   help='deterministic paired sample stats (McNemar + bootstrap CI95)')
    p.add_argument('--score-key', help='score/correctness field for --paired-stats')
    p.add_argument('--pred-key', help='prediction field for pred==gt --paired-stats')
    p.add_argument('--gt-key', help='ground-truth field for pred==gt --paired-stats')
    p.add_argument('--dedupe-identical', action='store_true',
                   help='collapse exact duplicate sample IDs in --paired-stats instead of failing')
    p.add_argument('--id-key', help='shared sample id field for --paired-stats')
    p.add_argument('--cand-id-key', help='candidate sample id field when column names differ')
    p.add_argument('--base-id-key', help='baseline sample id field when column names differ')
    p.add_argument('--allow-positional', action='store_true',
                   help='explicitly authorize row-order pairing when sample IDs differ or are absent')
    p.add_argument('--bootstrap', type=int, default=2000, help='bootstrap resamples for --paired-stats')
    p.add_argument('--boot-seed', type=int, default=0, help='deterministic RNG seed for --paired-stats')
    p.add_argument('--seed-summary', nargs='+', metavar='SEED.json',
                   help='aggregate mean/std/min/median/max across seed result files')
    p.add_argument('--seed-family', help='exact family first, otherwise prefix (use NAME* for explicit prefix)')
    p.add_argument('--metric', help='metric name for --seed-summary / --seed-family')
    p.add_argument('--comparison-view', action='store_true',
                   help='compare active measurements including pending receipts. Add --run ID to read only its comparison groups')
    p.add_argument('--run', action='append', metavar='ID', help='exact run/observation alias, repeatable')
    p.add_argument('--compare', nargs=2, metavar=('CANDIDATE', 'BASELINE'))
    p.add_argument('--symbol', nargs=2, metavar=('FILE.py', 'NAME'), help='definition and same-file call sites')
    p.add_argument('--limit', type=int, default=6, help='items per section (1-40)')
    p.add_argument('--log', action='append', default=[], help='local project log; up to four')
    p.add_argument('--cursor', help='next_cursor from the previous call with a single --log')
    p.add_argument('--gpu', action='store_true', help='include nvidia-smi snapshot, not a resource reservation')
    p.add_argument('--costs', action='store_true', help='recent settled ledger rows, including failures')
    p.add_argument('--activity', action='store_true', help='also scan selected turn traces')
    p.add_argument('--turn', action='append', help='exact turn ID for accounting, repeatable')
    p.add_argument('--input-basis', choices=['auto', 'exclusive', 'includes-read', 'includes-cache'],
                   default='auto', help='auto assumes separate cache fields only for Claude')
    p.add_argument('--prices', nargs=4, type=float, metavar=('INPUT', 'READ', 'WRITE', 'OUTPUT'),
                   help='explicit USD/million for these turns; missing counts yield null, not zero')
    args = p.parse_args(argv)
    if not 1 <= args.limit <= 40 or len(args.log) > 4 or (args.cursor and len(args.log) != 1):
        p.error('use --limit 1..40, at most four logs, and --cursor only with one log')
    if args.prices and any(ev.finite(v) is None or v < 0 for v in args.prices):
        p.error('prices must be finite and nonnegative')
    cwd = os.getcwd()
    try:
        os.chdir(args.root)
        if args.table:
            print(json.dumps({'tables': measurement_tables(args.table)}, ensure_ascii=False))
            return 0
        if args.paired_stats:
            res_ps = paired_stats(
                args.paired_stats[0], args.paired_stats[1],
                score_key=args.score_key, id_key=args.id_key,
                n_boot=args.bootstrap, seed=args.boot_seed,
                pred_key=args.pred_key, gt_key=args.gt_key,
                dedupe_identical=bool(args.dedupe_identical),
                cand_id_key=args.cand_id_key, base_id_key=args.base_id_key,
                allow_positional=bool(args.allow_positional),
            )
            print(json.dumps({'paired_stats': res_ps}, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
            return 0
        if args.seed_summary:
            res_ss = seed_summary(files=args.seed_summary, metric_key=args.metric)
            print(json.dumps({'seed_summary': res_ss}, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
            return 0
        if args.seed_family:
            rows = strategy.load_experiments(Path.cwd())
            res_sf = seed_summary(metric_key=args.metric, ledger_rows=rows, seed_family=args.seed_family)
            print(json.dumps({'seed_summary': res_sf}, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
            return 0
        if args.comparison_view:
            rows = strategy.load_experiments(Path.cwd())
            wu = lc.load_sibling(__file__, 'work-unit.py')
            receipts = wu.pending_receipts_context()
            delivery = wu._delivery_evidence(Path.cwd(), receipts, ledger_rows=rows, include_ledger=True)
            cv = ev.comparison_view(delivery['ledger'], invalid_ids=delivery['invalid_ids'],
                                    focus_ids=args.run, focus_only=bool(args.run))
            print(json.dumps({'comparison_view': cv}, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
            return 0
        rows = strategy.load_experiments(Path.cwd())
        runs = set(args.run or [])
        if runs:
            rows_to_show = [a for a in rows if runs.intersection(ev.run_ids(a))]
        else:
            rows_to_show = rows
        result = {'observations': [observation(r) for r in rows_to_show[-args.limit:]],
                  'observation_count': len(rows_to_show)}
        result.update(job_summary(runs, args.limit))
        if args.compare:
            result['comparison'] = compare(rows, args.compare)
        if args.log:
            result['logs'] = [log_excerpt(name, args.cursor, args.limit) for name in args.log]
        if args.symbol:
            result['code'] = symbol_excerpt(args.symbol[0], args.symbol[1], args.limit)
        if args.gpu:
            result['gpu'] = gpu_snapshot()
        if args.costs or args.activity or args.prices or args.turn:
            result['costs'] = usage_summary(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    except (OSError, ValueError, RuntimeError) as exc:
        p.error(str(exc))
    finally:
        os.chdir(cwd)


if __name__ == '__main__':
    main()
