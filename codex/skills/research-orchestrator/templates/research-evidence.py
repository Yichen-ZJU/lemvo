#!/usr/bin/env python3
"""Lemvo 3.5. Evidence shared by execution, strategy, handoff and reporting.

No experiment is launched here. Absent metadata is unknown. A measured config
conflict invalidates the comparison only, never the surrounding hypothesis.
Python 3.6+, standard library only.
"""
import argparse
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile


def obj(x):
    return x if isinstance(x, dict) else {}


def field(row, *keys):
    for source in (row, obj(row.get('result')), obj(row.get('measurement'))):
        for key in keys:
            val = source.get(key)
            if val is not None and val != '':
                return val
    return None


def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def digest(x):
    return hashlib.sha256(canonical(x).encode('utf-8')).hexdigest()


def finite(x):
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _different(a, b):
    if isinstance(a, (float, int)) and type(a) is not bool and type(b) in (float, int):
        return a != b
    return canonical(a) != canonical(b)


def config_check(row):
    """Compare only parameters recorded on both sides of an actual measurement."""
    requested = obj(field(row, 'requested_config', 'planned_config'))
    effective = obj(field(row, 'effective_config', 'observed_config', 'resolved_config'))
    if not requested or not effective:
        return {'status': 'unknown'}
    checked, missing, conflicts = [], [], []

    def visit(expected, observed, prefix=''):
        for k, v in expected.items():
            name = prefix + str(k)
            if k not in observed:
                missing.append(name)
            elif isinstance(v, dict) and isinstance(observed[k], dict):
                visit(v, observed[k], name + '.')
            else:
                checked.append(name)
                if _different(v, observed[k]):
                    conflicts.append(name)
    visit(requested, effective)
    return {
        'status': ('mismatch' if conflicts else 'unknown' if not checked else
                   'partial' if missing else 'matched'),
        'conflicts': sorted(conflicts)[:12], 'checked': len(checked), 'missing': len(missing),
    }


def disputed(row):
    return (obj(row.get('config_check')).get('status') == 'mismatch'
            or obj(obj(row.get('result')).get('config_check')).get('status') == 'mismatch'
            or config_check(row)['status'] == 'mismatch')


def measurement(exp_id, metrics, effective_config, requested_config=None, **details):
    """Call inside the measurement process, after argument/default resolution."""
    if not exp_id or not obj(metrics) or not obj(effective_config):
        raise ValueError('exp_id, measured metrics and effective configuration are required')
    row = dict(details, exp_id=exp_id, metrics=metrics, effective_config=effective_config)
    if requested_config is not None:
        row['requested_config'] = requested_config
    row['config_check'] = config_check(row)
    row['config_sha256'] = digest(effective_config)
    row['status'] = 'implementation_invalid' if disputed(row) else 'completed'
    json.dumps(row, allow_nan=False)
    return row


def write_measurement(path, **kwargs):
    """Atomically publish a measurement. Never patch parameter labels after execution."""
    row = measurement(**kwargs)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + p.name + '.', dir=str(p.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(row, f, ensure_ascii=False, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return row


def implementation_record(td, result):
    """Retain bounded, explicitly referenced local source as seen at settlement.

    This is a recovery aid, not proof of which code produced a measurement.
    No repository scan, checkpoint copying, Git side effects or model input.
    """
    if (os.environ.get('LEMVO_KEEP_TURN_SOURCE') == '0' or
            result.get('source') != 'explicit-work-result' or
            result.get('status') in ('failed', 'blocked')):
        return None
    root = Path.cwd().resolve()
    dst = Path(td).resolve()
    if dst.parent != root/'turns' or not dst.is_dir():
        return None
    target = dst/'implementation.json'
    if target.exists() or target.is_symlink():
        return None
    patterns = []
    exclude = root/'.lemvo-snapshot-exclude'
    if exclude.is_file():
        if exclude.is_symlink() or exclude.stat().st_size > 65536:
            return None
        patterns = [s.strip().rstrip('/') for s in exclude.read_text(encoding='utf8').splitlines()
                    if s.strip() and not s.lstrip().startswith('#')]
    files, total = {}, 0
    for ref in (result.get('artifact_refs') or [])[:64]:
        if not isinstance(ref, str) or len(ref) > 1024 or '\0' in ref or len(files) >= 12:
            continue
        try:
            p = root / ref
            relative = p.relative_to(root)
            if relative.suffix.lower() not in ('.py', '.r', '.jl', '.rs', '.cpp', '.c', '.h',
                                                '.cu', '.java', '.js', '.ts', '.go', '.m', '.scala'):
                continue
            rel = relative.as_posix()
            if (any(s.startswith('.') or s in ('data', 'datasets', 'models', 'checkpoints',
                    'node_modules', 'venv', 'turns') for s in relative.parts)
                    or re.search('secret|credential|private_key|password', rel, re.I)
                    or rel in files or any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat+'/*')
                                           for pat in patterns)):
                continue
            if p.resolve() != p or not p.is_file():
                continue
            fd = os.open(str(p), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
                         getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
            with os.fdopen(fd, 'rb') as src:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1 or
                        not 0 < info.st_size <= 256*1024 or total+info.st_size > 512*1024):
                    continue
                raw = src.read(info.st_size+1)
                if len(raw) != info.st_size or b'\0' in raw or os.fstat(fd).st_mtime_ns != info.st_mtime_ns:
                    continue
            code = raw.decode('utf8')
            if re.search(r'(?i)(?:BEGIN [\w ]*PRIVATE KEY|(?:api[_-]?key|password|secret|access_token)\s*[:=]\s*["\x27][^"\x27]{6,})', code):
                continue
            files[rel] = {'sha256': hashlib.sha256(raw).hexdigest(), 'source': code}
            total += len(raw)
        except (ValueError, OSError, RuntimeError):
            continue
    if not files:
        return None
    return target, {'turn_id': dst.name, 'basis': 'source_at_settlement', 'files': files}


def explicit_negative(text):
    """Terminal verdicts, not incidental words such as 'rejected the null'."""
    t = str(text or '').strip().lower()
    return bool(re.match(
        r'^(?:(?:primary|main)(?:\s+(?:metric|endpoint|outcome|result))?\s*[:=-]?\s*)?'
        r'(?:discard(?:ed)?|fail(?:ed|ure)?|rejected(?!\s+(?:the\s+)?null\b)|loss|losing|'
        r'null(?!\s+hypothesis\b)|regressed|worse|no improvement|negative_or_inconclusive)'
        r'(?:\b|[_:])', t))


def invalid(row):
    if not isinstance(row, dict):
        return True
    for src in (row, obj(row.get('result'))):
        if any(str(src.get(k, '')).lower().strip() in ('true', '1', 'yes') for k in
               ('retracted', 'withdrawn', 'superseded', 'implementation_invalid', 'invalidated')):
            return True
        for k in ('status', 'verdict', 'outcome'):
            if re.match(r'^(?:retracted|withdrawn|superseded|invalid(?:ated)?|implementation_invalid|eng_failure|'
                        r'cancelled|canceled|failed|error|crashed|aborted)(?:$|[\s:;_-])',
                        str(src.get(k) or '').strip().lower()):
                return True
    return disputed(row)


# Orthogonal axes. A test split never supplies a dev score, even where both
# values appear on the same report. No assumptions about importance of datasets.
AXES = (('dataset', 'benchmark', 'dataset_id', 'eval_dataset'),
        ('eval_size', 'n_eval', 'eval_samples', 'eval_n', 'num_eval_examples'),
        ('model', 'model_id', 'model_name'), ('protocol_id', 'eval_version'),
        ('metric_unit', 'unit'))


def scope_contract(row):
    ref = field(row, 'eval_contract')
    name = canonical(ref) if isinstance(ref, (list, dict)) else str(ref or 'default')
    extra = [(axis[0], field(row, *axis)) for axis in AXES]
    extra = [(k, v) for k, v in extra if v is not None]
    return name + ('@' + canonical(extra) if extra else '')


def compatible(a, b):
    """Unknown axes do not contradict. Explicitly conflicting ones never pair."""
    for axis in AXES + (('eval_contract',), ('split',), ('metric_name',),
                        ('direction',), ('seed',), ('eval_seed',)):
        l, r = field(a, *axis), field(b, *axis)
        if l is not None and r is not None and _different(l, r):
            if not (isinstance(l, str) and isinstance(r, str)
                    and l.strip().lower() == r.strip().lower()):
                return False
    return True


def reference_id(row):
    return str(field(row, 'baseline_exp_id', 'comparator_exp_id', 'baseline_run_id',
                     'reference_exp_id', 'comparator_run_id') or '').strip()


def run_ids(row):
    return {str(row[k]).strip() for k in ('exp_id', 'run_id', 'experiment_id', 'job_id')
            if row.get(k) is not None and str(row[k]).strip()}


def seen_at_boundary(root, records):
    """Capture dispatched identities including in-flight jobs, not a mutable row count."""
    seen = set()
    for rec in records:
        seen.update(run_ids(rec))
    for filename in ('.lemvo-jobs.json', '.lemvo-jobs-history.jsonl'):
        try:
            data = (Path(root) / filename).read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        for raw in (data if filename.endswith('.jsonl') else ['\n'.join(data)]):
            try:
                jobs = json.loads(raw)
            except ValueError:
                continue
            if isinstance(jobs, dict):
                jobs = jobs.get('jobs', [jobs])
            if isinstance(jobs, list):
                for job in jobs:
                    if isinstance(job, dict):
                        seen.update(run_ids(job))
    return sorted(seen)


def mini(row, contract, split, metric_name, direction, noise, ci, endpoints, cost, diagnostic):
    """Extract only observations needed for the next scientific choice."""
    extra = {}
    for source in (obj(field(row, 'metrics')), obj(endpoints), row):
        for k, v in source.items():
            if k in (metric_name, 'metric', 'value', 'primary_metric', 'val_score', 'score'):
                continue
            if source is row and not re.search(r'cost|latency|time_|^throughput|guard|memory|accuracy|_rate|_loss', k):
                continue
            if len(extra) < 6 and finite(v) is not None:
                extra[str(k)[:64]] = finite(v)
    return {'scope': [contract, split, metric_name, direction],
            'noise_band': noise, 'ci': ci, 'extra_metrics': extra,
            'purpose': str(field(row, 'purpose', 'experiment_role', 'role') or
                           ('diagnostic' if diagnostic else ''))[:80],
            'comparison': reference_id(row)[:100], 'baseline': finite(field(row, 'baseline_metric')),
            'config_check': config_check(row)['status'],
            'efficiency': cost.get('efficiency_desc'), 'extra_forwards': cost.get('extra_forwards'),
            'run_ids': sorted(run_ids(row)), 'diagnostic': bool(diagnostic)}


def brief(events, primary=None, active=None, issues=()):
    """Bound model context, retain a full semantic fingerprint for replay invalidation."""
    groups = {}
    for pos, event in enumerate(events):
        if event.get('metric') is None or not event.get('scope'):
            continue
        key = tuple(event['scope'])
        group = groups.setdefault(key, {'rows': [], 'active': False})
        group['rows'].append(event)
        group['last'] = pos
        if active and event.get('direction_id') == active:
            group['active'] = True
    ordered = sorted(groups, key=lambda key: (
        key == primary, groups[key]['active'], groups[key]['last']), reverse=True)

    def short(ev):
        data = {'id': str(ev['exp_id'])[:100], 'value': ev.get('metric'),
                'direction_id': ev.get('direction_id'), 'purpose': ev.get('purpose'),
                'outcome': str(ev.get('outcome') or '')[:120], 'ci': ev.get('ci'),
                'paired_with': ev.get('comparison'), 'baseline': ev.get('baseline'),
                'other': ev.get('extra_metrics'), 'cost': ev.get('efficiency'),
                'extra_forwards': ev.get('extra_forwards')}
        return {k: v for k, v in data.items() if v not in (None, '', {}, [])}

    rows = []
    for key in ordered[:4]:
        original = groups[key]['rows']
        regular = [e for e in original if not e.get('diagnostic')]
        series = regular or original
        best = (min if key[-1] == 'minimize' else max)(series, key=lambda ev: ev['metric'])
        first = next((e for e in series if e['is_baseline']), None)
        recent = series[-6:]
        rows.append(dict(scope=[str(v)[:180] for v in key], n=len(series),
                         reference=[str(first['exp_id'])[:100], first['metric']] if first else None,
                         diagnostic_only=not regular, separate_diagnostics=len(original)-len(series),
                         best_observed=[str(best['exp_id'])[:100], best['metric']],
                         recent=[ev['metric'] for ev in recent], latest=short(series[-1]),
                         observed_advances=sum(bool(ev.get('observed_advance')) for ev in series),
                         noise_band=series[-1].get('noise_band'),
                         breakthroughs=sum(bool(ev.get('bt')) for ev in series)))
    return {'series': rows, 'other_scopes': max(0, len(groups) - len(rows)),
            'latest_qualitative': [short(e) for e in events if e.get('qualitative')][-2:],
            'implementation_issues': list(issues)[-3:],
            'evidence_id': digest([events, issues])}


def row_key(row):
    """Reordering, note edits and retractions must not make old results look new."""
    return digest([sorted(run_ids(row)), scope_contract(row), field(row, 'split'),
                   field(row, 'metric_name'), field(row, 'metric'), field(row, 'metrics'),
                   field(row, 'seed'), field(row, 'baseline_metric'), field(row, 'paired_ci'),
                   field(row, 'effective_config')])[:24]


def metric_values(metrics):
    """Disregard cosmetic changes to labels, notes and shard identifiers."""
    values = []
    for item in metrics if isinstance(metrics, list) else [metrics]:
        if not isinstance(item, dict):
            continue
        if item.get('name'):
            pairs = [(item['name'], item.get('value'))]
        else:
            pairs = item.items()
        for name, value in pairs:
            if name in ('seed', 'fold', 'index', 'n', 'shard', 'round', 'step'):
                continue
            if finite(value) is not None:
                values.append((str(name).lower(), finite(value)))
    return sorted(values)


def project_progress(prev, goal, metric_name, rows, metrics, work, launched,
                     local_change, implementation, current_turn):
    """A rolling view of the parent question, independent of worker subtask names.

    The classification is a contextual hint to a researcher, never an execution
    prerequisite. Genuine implementation and negative findings remain visible.
    """
    prior = obj(prev.get('project_progress'))
    primary = str(metric_name or prior.get('metric_name') or '').strip().lower()
    values = metric_values(metrics)
    token = digest(values)[:16] if values else ''
    goal_words = re.sub(r'[_\W]+', ' ', goal.lower()).strip()

    def relevant(name):
        text = str(name or '').lower()
        words = re.sub(r'[_\W]+', ' ', text).strip()
        named = bool(words and (' ' + words + ' ') in (' ' + goal_words + ' '))
        if primary and primary not in ('metric', 'score', 'value'):
            return text == primary or words == re.sub(r'[_\W]+', ' ', primary).strip() or named
        return named

    new_values = bool(token and token not in (prior.get('value_keys') or []))
    named_hit = new_values and any(relevant(name) for name, val in values)
    def addresses_target(r):
        if invalid(r):
            return False
        if any(relevant(k) for k, v in metric_values(field(r, 'metrics'))):
            return True
        name = field(r, 'metric_name')
        # A fair comparison or a real CI on an unrelated side metric is still
        # a side result. Preserve the observation without resetting the goal.
        if name and primary and primary not in ('metric', 'score', 'value') and not relevant(name):
            return False
        return (finite(field(r, 'metric')) is not None or bool(field(r, 'paired_ci'))
                or field(r, 'probe_validated') is True)

    direct = any(addresses_target(r) for r in rows)
    changed = bool(direct or named_hit)
    idle_work = bool(work and not launched)
    streak = int(prior.get('work_since_target') or 0)
    side = int(prior.get('ancillary_turns') or 0)
    if changed:
        streak, side = 0, 0
    elif idle_work:
        streak += 1
        if values or rows or local_change or not implementation:
            side += 1
    return {'goal': str(goal)[:240], 'metric_name': primary,
            'work_since_target': streak, 'ancillary_turns': side,
            'last_target_turn': current_turn if changed else prior.get('last_target_turn'),
            'target_changed': changed, 'last_local_values': values[:4] or prior.get('last_local_values', []),
            'value_keys': ((prior.get('value_keys') or []) + ([token] if new_values else []))[-24:]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Publish metrics with the actual resolved parameters')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--exp-id', required=True)
    parser.add_argument('--metrics', required=True, type=json.loads)
    parser.add_argument('--effective-config', required=True, type=json.loads)
    parser.add_argument('--requested-config', type=json.loads)
    args = parser.parse_args()
    result = write_measurement(args.out, exp_id=args.exp_id, metrics=args.metrics,
                               effective_config=args.effective_config, requested_config=args.requested_config)
    print(json.dumps(result['config_check']))
