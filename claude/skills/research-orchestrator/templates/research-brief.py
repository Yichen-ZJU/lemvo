#!/usr/bin/env python3
"""Read-only, bounded summaries of local Lemvo work. No controller, model or network."""
import argparse
import ast
import calendar
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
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
                'question_id status split metric_name direction seed eval_seed timestamp '
                'eval_contract dataset benchmark notes n unit units')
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
        item['value'] = ev.primary_value(row)
        if item['value'] is None:
            item['issue'] = 'no_unique_primary'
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
            row = je.classify(job)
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
    counts, messages, peak, reads = Counter(), set(), None, Counter()
    with path.open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            try:
                x = ev.obj(json.loads(line))
            except ValueError:
                continue
            kind = x.get('type')
            if kind == 'result':
                counts['cli_num_turns'] = x.get('num_turns')
            elif kind in ('assistant', 'user'):
                message = ev.obj(x.get('message'))
                if kind == 'assistant' and message.get('id'):
                    messages.add(str(message['id']))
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
            if kind in ('event_msg', 'event'):
                x = ev.obj(x.get('payload'))
            elif kind == 'stream_event':
                x = ev.obj(x.get('event'))
            value = None
            if x.get('type') == 'token_count':
                value = ev.finite(ev.obj(ev.obj(x.get('info')).get('last_token_usage')).get('input_tokens'))
            if x.get('type') in ('message_start', 'assistant'):
                usage = ev.obj(ev.obj(x.get('message')).get('usage'))
                parts = [ev.finite(usage.get(k)) for k in (
                    'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')]
                if None not in parts:
                    value = sum(parts)
            if value and value > 0:
                peak = max(peak or 0, value)
    return dict(counts, assistant_ids=len(messages) or None, observed_peak_input=peak,
                repeated_read_calls=sum(n-1 for n in reads.values()) if reads else None)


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
    if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        return None
    with path.open('rb') as fp:
        raw = fp.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        return None
    obj = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(obj, dict) or ev.invalid(obj) or ev.pending(obj):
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


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', default='.')
    p.add_argument('--table', action='append', metavar='RESULT.json',
                   help='read a project-local measurement table, repeat for more sources')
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
