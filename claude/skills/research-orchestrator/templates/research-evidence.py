#!/usr/bin/env python3
"""Lemvo 3.7.1. Evidence shared by execution, strategy, handoff and reporting.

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
import uuid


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


_PROJECT_ID = '.lemvo-project-id.json'


def project_uid(root):
    """Read only. Older projects do not need an in-place migration."""
    path = Path(root) / _PROJECT_ID
    try:
        return str(obj(json.loads(path.read_text(encoding='utf-8'))).get('project_uid') or '')
    except (OSError, ValueError):
        return ''


def ensure_project_uid(root, parent_root=None):
    """Publish once, independently of the project path or a controller lifetime."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / _PROJECT_ID
    if parent_root is not None and root.resolve() == Path(parent_root).resolve():
        raise ValueError('a branch needs its own working directory')
    parent = ensure_project_uid(parent_root) if parent_root is not None else ''
    prior = project_uid(root)
    if prior and prior != parent:
        return prior
    if path.is_symlink():
        raise ValueError('cannot replace malformed project identity: %s' % path)
    identity = {'project_uid': uuid.uuid4().hex}
    if parent:
        identity['parent_project_uid'] = parent
    if _publish_identity(path, identity, replace=bool(prior)):
        return identity['project_uid']
    winner = project_uid(root)
    if not winner:
        raise ValueError('invalid project identity at %s' % path)
    return winner


def _publish_identity(path, identity, replace=False):
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(identity, fh)
            fh.flush()
            os.fsync(fh.fileno())
        if replace:  # explicit fork of a copy that inherited the parent's file
            os.replace(tmp, str(path))
        else:
            try:
                # Windows rename fails on an existing target. Unix rename
                # would overwrite a racing writer, so use link there.
                if os.name == 'nt':
                    os.rename(tmp, str(path))
                else:
                    os.link(tmp, str(path))
            except FileExistsError:
                return False
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def reserve_launch(root, launch_id, attempt=1):
    """Stable reservation per user/queue launch key, never per model turn.

    A repeated reservation proves that the intent already exists. It does not
    by itself prove that an external scheduler actually accepted the command.
    """
    if not isinstance(launch_id, str) or not launch_id.strip() or attempt < 1:
        raise ValueError('launch_id must be nonempty and attempt must be positive')
    project = ensure_project_uid(root)
    run = uuid.uuid5(uuid.NAMESPACE_URL, 'lemvo:%s:%s' % (project, launch_id))
    actual = uuid.uuid5(run, str(attempt)).hex
    folder = Path(root) / '.lemvo-launches'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (actual + '.json')
    entry = {'project_uid': project, 'run_uid': run.hex, 'attempt_uid': actual,
             'launch_id': launch_id, 'attempt': attempt}
    created = _publish_identity(path, entry)
    if not created and json.loads(path.read_text(encoding='utf-8')) != entry:
        raise ValueError('reservation does not match the original launch')
    return dict(entry, already_reserved=not created)


def inherit_identity(row):
    """Carry launcher IDs if available. Never replace a producer's own IDs."""
    for key in ('project_uid', 'run_uid', 'attempt_uid', 'observation_uid'):
        value = os.environ.get('LEMVO_' + key.upper(), '').strip()
        if value and not row.get(key):
            row[key] = value
    return row


def measurement(exp_id, metrics, effective_config, requested_config=None, **details):
    """Call inside the measurement process, after argument/default resolution."""
    if not exp_id or not obj(metrics) or not obj(effective_config):
        raise ValueError('exp_id, measured metrics and effective configuration are required')
    row = inherit_identity(dict(details, exp_id=exp_id, metrics=metrics, effective_config=effective_config))
    if requested_config is not None:
        row['requested_config'] = requested_config
    row['config_check'] = config_check(row)
    row['config_sha256'] = digest(effective_config)
    row['status'] = 'implementation_invalid' if disputed(row) else 'completed'
    json.dumps(row, allow_nan=False)
    return row


def write_measurement(path, root=None, **kwargs):
    """Atomically publish a measurement. Never patch parameter labels after execution."""
    row = measurement(**kwargs)
    if root is not None and not row.get('project_uid'):
        row['project_uid'] = ensure_project_uid(root)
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


def verdict_code(text):
    """Read a label, not the first word of an arbitrary sentence.

    In a result narrative, 'loss', 'error', and 'rejected' may introduce
    measurements or a statistical test. A standalone code or a delimited
    decision is different from that prose.
    """
    t = re.sub(r'^(?:primary|main)(?:\s+(?:metric|endpoint|outcome|result|verdict))?'
               r'\s*[:=-]\s*', '', str(text or '').strip(), flags=re.I)
    head = re.split(r'\s*(?:[:;|,]|\s[-–—]\s)\s*', t, 1)[0].strip().rstrip('.!')
    if head.lower() in ('loss', 'error') and re.match(r'^(?:loss|error)\s*:\s*[-+.\d]', t, re.I):
        return ''
    if re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]*', head):
        return head.lower()
    # Legacy shorthand, e.g. "DISCARD below the matched baseline".
    match = re.match(r'^(discard|fail|abort|oom|keep)\s+', t, re.I)
    return match.group(1).lower() if match else ''


def rejected_variant(text):
    return verdict_code(text) in ('discard', 'discarded', 'reject', 'rejected',
                                  'reject_variant', 'discard_variant')


def explicit_negative(text):
    code = verdict_code(text)
    if rejected_variant(text) or code in (
            'fail', 'failed', 'failure', 'loss', 'losing', 'lost', 'null',
            'regressed', 'worse', 'negative_or_inconclusive', 'no_gain',
            'negative', 'no_improvement', 'inconclusive', 'not_significant'):
        return True
    return bool(re.match(
        r'^(?:(?:primary|main)(?:\s+(?:metric|endpoint|outcome|result))?\s*[:=-]?\s*)?'
        r'(?:no improvement|no gain|failed to reject|did not improve|lost to|worse than|'
        r'null (?:on primary|hypothesis_\d+ eliminated)|'
        r'reject(?:ed)? (?:this |the )?(?:run|variant|method)|'
        r'(?:rejected|discarded) (?:the )?(?:variant|candidate|method|proposal))\b',
        str(text or '').strip(), re.I))


def primary_negative(row):
    """A verdict has a subject. Do not transfer a side result to the primary."""
    for k in ('primary_verdict', 'verdict', 'outcome'):
        for clause in re.split(r'[;|]|\.\s+', str(field(row, k) or '')):
            if k != 'primary_verdict' and re.search(
                    r'\b(?:secondary|auxiliary|sub-?metric|guard metric|unchanged subset|invariant subset)\b',
                    clause, re.I):
                continue
            if explicit_negative(clause):
                return True
    return False


PENDING_STATES = frozenset(('running', 'pending', 'dispatched', 'queued', 'active', 'in_progress',
                            'loading', 'training', 'evaluating', 'evaluation_pending',
                            'planned', 'unstarted', 'draft', 'trained_unevaluated'))


def pending(row):
    """A partial scalar in a progress message is never a finished measurement."""
    for src in (row, obj(row.get('result')), obj(row.get('measurement'))):
        st = str(src.get('status') or src.get('state') or src.get('outcome') or '').strip().lower()
        if (st in PENDING_STATES or st.partition(':')[0] in PENDING_STATES or
                str(src.get('evaluation_pending') or '').lower().strip() in ('true', '1', 'yes') or
                str(src.get('evaluation_status') or '').lower().strip() in PENDING_STATES):
            return True
    return False


def invalid(row):
    if not isinstance(row, dict):
        return True
    for src in (row, obj(row.get('result')), obj(row.get('measurement'))):
        if finite(src.get('exit_code')) not in (None, 0):
            return True
        if any(str(src.get(k, '')).lower().strip() in ('true', '1', 'yes') for k in
               ('retracted', '_retracted', 'withdrawn', 'superseded', 'implementation_invalid', 'invalidated')):
            return True
        for k in ('status', 'state', 'verdict', 'outcome'):
            text = str(src.get(k) or '').strip().lower()
            if k in ('status', 'state'):
                text = re.split(r'[\s:;]', text, 1)[0]
            else:
                text = verdict_code(src.get(k))
            if (text in ('retracted', 'withdrawn', 'superseded', 'invalid', 'invalidated',
                        'implementation_invalid', 'eng_failure', 'cancelled', 'canceled',
                        'failed', 'error', 'crash', 'crashed', 'oom', 'aborted', 'abort',
                        'metric_error', 'metric-error', 'timeout', 'timed_out')
                    or re.match(r'^(?:retracted|withdrawn|superseded|invalidated|implementation_invalid|'
                                r'eng_failure|cancelled|canceled|crashed|aborted)[_-]', text)
                    or (k in ('status', 'state') and re.match(r'^(?:failed|error|invalid)[_-]', text))):
                return True
    return disputed(row) or metric_conflict(row)


# Orthogonal axes. A test split never supplies a dev score, even where both
# values appear on the same report. No assumptions about importance of datasets.
AXES = (('dataset', 'benchmark', 'dataset_id', 'eval_dataset'),
        ('eval_size', 'n_eval', 'eval_samples', 'eval_n', 'num_eval_examples', 'n_examples'),
        ('model', 'model_id', 'model_name'), ('protocol_id', 'eval_version'),
        ('metric_unit', 'unit'), ('regime', 'eval_condition'),
        ('sample_fingerprint', 'eval_set_hash'))


def evaluation_view(row, legacy=False):
    cfg = obj(field(row, 'effective_config'))
    view = dict(row)
    for axis in AXES:
        val = field(cfg, *axis)
        if val is not None:
            view[axis[0]] = val
    # Accept the short counts used in legacy evaluation receipts only
    # after the explicit evaluation keys. Never use training-set size.
    if not legacy and field(view, *AXES[1]) is None:
        n = field(view, 'sample_count', 'n_samples', 'n')
        if n is None:
            n = field(cfg, 'sample_count')
        if n is not None and finite(n) is not None:
            view['eval_size'] = n
    return view


def baseline(row):
    role = str(field(row, 'role', 'arm_role') or '').lower()
    if role:
        return role in ('baseline', 'reference', 'control')
    cfg = obj(field(row, 'effective_config'))
    if cfg.get('adapter') or field(row, 'intervention_id', 'method_signature'):
        return False
    ident = str(field(row, 'exp_id') or '').lower()
    return bool(re.search(r'(?:^|[-_|])baseline(?:$|[-_|])', ident)
                or ('adapter' in cfg and cfg['adapter'] is None
                    and re.search(r'(?:^|[-_|])(?:base|vanilla|raw)(?:$|[-_|])', ident)))


def attempt_key(row):
    cfg = obj(field(row, 'effective_config'))
    method = field(row, 'method_signature', 'intervention_id', 'prediction_id')
    arm = field(row, 'arm_id') or cfg.get('arm')
    ref = field(row, 'run_uid', 'run_id', 'job_id', 'attempt_uid') or method
    if not ref:
        return None
    return digest([field(row, 'project_uid'), ref, arm, cfg.get('intervention_config'),
                   cfg.get('adapter'), field(row, 'attempt_uid', 'attempt_id'), field(row, 'seed')])


def scope_contract(row, legacy=False):
    row = evaluation_view(row, legacy=legacy)
    ref = field(row, 'eval_contract')
    name = canonical(ref) if isinstance(ref, (list, dict)) else str(ref or 'default')
    extra = [(axis[0], field(row, *axis)) for axis in AXES]
    extra = [(k, v) for k, v in extra if v is not None]
    return name + ('@' + canonical(extra) if extra else '')


COMPARISON_AXES = AXES + (('eval_contract',), ('split',), ('metric_name',),
                          ('direction',), ('seed',), ('eval_seed',), ('higher_is_better',),
                          ('eval_protocol',), ('sample_range',), ('eval_budget',),
                          ('label_access',), ('training_budget',), ('project_uid',))


def compatible(a, b):
    """Unknown axes do not contradict. Explicitly conflicting ones never pair."""
    a, b = evaluation_view(a), evaluation_view(b)
    for axis in COMPARISON_AXES:
        l, r = field(a, *axis), field(b, *axis)
        if axis[0] == 'project_uid' and l and r and l != r:
            return False
        if l is not None and r is not None and _different(l, r):
            if not (isinstance(l, str) and isinstance(r, str)
                    and l.strip().lower() == r.strip().lower()):
                return False
    return True


def reference_id(row):
    return str(field(row, 'baseline_observation_uid', 'comparator_observation_uid',
                     'baseline_attempt_uid', 'comparator_attempt_uid',
                     'baseline_run_uid', 'comparator_run_uid', 'baseline_run_id',
                     'comparator_run_id', 'baseline_exp_id', 'comparator_exp_id',
                     'reference_exp_id') or '').strip()


def _primary_scalars(row):
    name = str(field(row, 'metric_name') or 'primary')
    values = set()
    for src in (row, obj(row.get('result')), obj(row.get('measurement'))):
        for raw in (src.get('metric'), src.get('value'), obj(src.get('metrics')).get(name),
                    src.get(name) if field(row, 'metric_name') else None):
            value = finite(raw)
            if value is not None:
                values.add(value)
    return values


def metric_conflict(row):
    return len(_primary_scalars(row)) > 1


def primary_value(row):
    """Use the same finite scalar for a candidate and its named reference."""
    values = _primary_scalars(row)
    return values.pop() if len(values) == 1 else None


def reference_matches(row, other):
    """Exact aliases only. Never borrow the CI of e.g. ref_10 for ref_1."""
    if (not other or row.get('_ambiguous_reference') or pending(other) or invalid(other)
            or other.get('_retracted') or not compatible(row, other)):
        return False
    rid = reference_id(row)
    aliases = run_ids(other)
    if other.get('_display_id'):
        aliases.add(other['_display_id'])
    revision = field(row, 'baseline_revision', 'comparator_revision')
    if revision is not None and finite(revision) != finite(other.get('revision', 0)):
        return False
    for key in ('baseline_exp_id', 'comparator_exp_id', 'baseline_run_id', 'comparator_run_id',
                'baseline_run_uid', 'comparator_run_uid', 'baseline_attempt_uid', 'comparator_attempt_uid',
                'baseline_observation_uid', 'comparator_observation_uid'):
        if field(row, key) and str(field(row, key)).strip() not in aliases:
            return False
    distinct = any(field(row, k) and field(other, k) and field(row, k) != field(other, k)
                   for k in ('run_uid', 'run_id', 'arm_id', 'attempt_uid'))
    same_run_pair = (field(row, 'baseline_arm_id', 'comparator_arm_id') == field(other, 'arm_id')
                     and field(other, 'arm_id') is not None
                     and field(row, 'arm_id') is not None and field(other, 'arm_id') != field(row, 'arm_id'))
    if (not aliases or rid not in aliases or (rid in run_ids(row) and not same_run_pair)
            or (run_ids(row) & aliases and not distinct)):
        return False
    name = field(row, 'comparator')
    if isinstance(name, str) and re.fullmatch(r'[\w.-]+', name.strip()):
        labels = aliases | {str(field(other, 'family_id') or ''), str(other.get('name') or '')}
        if name.strip().lower() not in ('anchor', 'best', 'champion', 'matched_comparator', 'baseline') and name.strip() not in labels:
            return False
    return primary_value(other) is not None


def run_ids(row):
    return {str(row[k]).strip() for k in ('exp_id', 'run_id', 'experiment_id', 'job_id',
                                         'run_uid', 'attempt_uid', 'observation_uid')
            if row.get(k) is not None and str(row[k]).strip()}


def index_records(rows):
    """One alias may name many measurements. Invalid rows still own their aliases."""
    index = {}
    for row in rows:
        keys = run_ids(row) or {str(row.get('name') or '').strip()}
        if row.get('_display_id'):
            keys.add(row['_display_id'])
        for key in {k.lower() for k in keys if k}:
            index.setdefault(key, []).append(row)
    return index


def current_observation(index, delivered):
    """Match one delivered measurement against the consolidated project ledger.

    Revisions are authoritative only for an explicit observation UID. An older
    receipt can identify that observation but cannot supply any of its values.
    Mirrors of the same run are counted once when resolving a baseline.
    """
    uid = delivered.get('observation_uid')
    aliases = run_ids(delivered)
    matches = {}
    for alias in aliases:
        for row in index.get(alias.lower(), ()):
            project = delivered.get('project_uid')
            if project and row.get('project_uid') and project != row['project_uid']:
                continue
            if uid and row.get('observation_uid') == uid:
                matches[id(row)] = row
                continue
            if not any(row.get(k) and row[k] == delivered.get(k) for k in
                       ('run_uid', 'attempt_uid', 'run_id', 'job_id', 'exp_id', 'experiment_id')):
                continue
            if any(row.get(k) and delivered.get(k) and row[k] != delivered[k] for k in
                   ('observation_uid', 'run_uid', 'attempt_uid', 'run_id', 'job_id', 'attempt_id',
                    'arm_id', 'exp_id', 'checkpoint', 'checkpoint_id', 'milestone_id')):
                continue
            if compatible(row, delivered) and not pending(row):
                matches[id(row)] = row
    if not matches:
        return (None if uid else delivered), []
    rows = list(matches.values())
    if any(invalid(r) or pending(r) for r in rows):
        return None, []
    if uid:
        versions = [finite(r.get('revision')) or 0 for r in rows if r.get('observation_uid') == uid]
        if not versions:
            return None, []
        revision = max(versions)
        rows = [r for r in rows if (finite(r.get('revision')) or 0) == revision]
    # A file-order tie never authorizes choosing one of two conflicting scores.
    if len(rows) == 1:
        return rows[0], rows
    values = {}
    for row in rows:
        for key, val in obj(field(row, 'metrics')).items():
            if finite(val) is not None:
                values.setdefault(key, set()).add(finite(val))
        if primary_value(row) is not None:
            values.setdefault(field(row, 'metric_name') or 'primary', set()).add(primary_value(row))
    if any(len(v) > 1 for v in values.values()) or any(not compatible(a, b) for a in rows for b in rows):
        return None, []
    # Prefer a full record, keeping complementary metadata from a mirror.
    merged = {}
    for r in sorted(rows, key=lambda x: (len(x), canonical(x))):
        merged.update({k: v for k, v in r.items() if v is not None})
    if values and field(merged, 'metrics'):
        merged['metrics'] = dict(obj(field(merged, 'metrics')))
        merged['metrics'].update({k: next(iter(v)) for k, v in values.items()})
    return merged, rows


def resolve_record(index, alias, candidate=None):
    """Do not break a tie by file order, score, success, or withdrawal status."""
    rows = index.get(str(alias).strip().lower(), [])
    if isinstance(rows, dict):  # legacy, single-record registry
        rows = [rows]
    if not rows:
        return None, 'unknown_reference'
    if candidate is not None:
        rows = [r for r in rows if compatible(candidate, r)]
        arm = field(candidate, 'baseline_arm_id', 'comparator_arm_id')
        if arm is not None:
            rows = [r for r in rows if field(r, 'arm_id') == arm]
        if not rows:
            return None, 'incompatible_reference'
    if len(rows) != 1:
        return None, 'ambiguous_reference'
    return rows[0], ''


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
            'measurement_key': row_key(row),
            'sample_count': field(evaluation_view(row), *AXES[1]),
            'config_recorded': bool(obj(field(row, 'effective_config'))),
            'display_id': row.get('_display_id'),
            'comparison_status': row.get('_reference_error'),
            'noise_band': noise, 'ci': ci, 'extra_metrics': extra,
            'purpose': str(field(row, 'purpose', 'experiment_role', 'role') or
                           ('diagnostic' if diagnostic else ''))[:80],
            'comparison': reference_id(row)[:100], 'baseline': finite(field(row, 'baseline_metric')),
            'config_check': config_check(row)['status'],
            'efficiency': cost.get('efficiency_desc'), 'extra_forwards': cost.get('extra_forwards'),
            'run_ids': sorted(run_ids(row)), 'diagnostic': bool(diagnostic)}


def unassigned_values(row):
    """Retain multi-arm values from older/local logs without choosing a winner.

    The metric name inside 'conditions' describes the experiment. It does not
    identify which of several numbers is the primary result or its direction.
    """
    scope = obj(row.get('conditions'))
    label = scope.get('metric_name') or scope.get('metric')
    if (not isinstance(label, str) or not label.strip() or pending(row) or invalid(row)
            or pending(scope) or obj(scope.get('config_check')).get('status') == 'mismatch'):
        return None
    fields = {}
    for key, val in row.items():
        if (key.startswith('_') or key in ('seed', 'id', 'step', 'iteration', 'fold', 'n', 'round',
                                             'index', 'epoch', 'time', 'timestamp', 'run_id', 'exp_id')
                or len(key) > 64 or not isinstance(val, (int, float)) or finite(val) is None):
            continue
        fields[key] = val
        if len(fields) == 6:
            break
    if fields:
        return {'id': str(row.get('run_id') or row.get('exp_id') or '')[:100],
                'split': str(scope.get('split') or row.get('split') or '')[:60],
                'measure': label[:96], 'reported_values': fields}


def brief(events, primary=None, active=None, issues=(), unassigned=()):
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
        data = {'baseline_observation': bool(ev.get('is_baseline')), 'id': str(ev.get('display_id') or ev['exp_id'])[:100], 'value': ev.get('metric'),
                'comparison_status': ev.get('comparison_status'),
                'direction_id': ev.get('direction_id'), 'purpose': ev.get('purpose'),
                'outcome': str(ev.get('outcome') or '')[:120], 'ci': ev.get('ci'),
                'paired_with': ev.get('comparison'), 'baseline': ev.get('baseline'),
                'other': ev.get('extra_metrics'), 'cost': ev.get('efficiency'),
                  'extra_forwards': ev.get('extra_forwards'),
                  'sample_count': ev.get('sample_count'),
                  'settings': 'see effective_config' if ev.get('config_recorded') else 'unspecified'}
        return {k: v for k, v in data.items() if v not in (None, '', {}, [])}

    rows = []
    for key in ordered[:4]:
        original = groups[key]['rows']
        regular = [e for e in original if not e.get('diagnostic')]
        series = regular or original
        best = (min if key[-1] == 'minimize' else max)(series, key=lambda ev: ev['metric'])
        first = next((e for e in series if e['is_baseline']), None)
        recent = series[-6:]
        rows.append(dict(scope=[str(v)[:180] for v in key], n=len(series), observation_count=len(series),
                         reference=[str(first['exp_id'])[:100], first['metric']] if first else None,
                         diagnostic_only=not regular, separate_diagnostics=len(original)-len(series),
                         best_observed=[str(best['exp_id'])[:100], best['metric']],
                         recent=[ev['metric'] for ev in recent], latest=short(series[-1]),
                         observed_advances=sum(bool(ev.get('observed_advance')) for ev in series),
                         noise_band=series[-1].get('noise_band'),
                         breakthroughs=sum(bool(ev.get('bt')) for ev in series)))
    local = list(unassigned[-4:])
    return {'series': rows, 'other_scopes': max(0, len(groups) - len(rows)),
            'unassigned_reports': local,
            'latest_qualitative': [short(e) for e in events if e.get('qualitative')][-2:],
            'implementation_issues': list(issues)[-3:],
            'evidence_id': digest([events, issues, local] if local else [events, issues])}


def legacy_row_key(row):
    """Read v3.7.0 snapshots without replaying old observations as new work."""
    ids = {str(row[k]).strip() for k in ('exp_id', 'run_id', 'experiment_id', 'job_id')
           if row.get(k) is not None and str(row[k]).strip()}
    return digest([sorted(ids), scope_contract(row, legacy=True), field(row, 'split'),
                   field(row, 'metric_name'), field(row, 'metric'), field(row, 'metrics'),
                   field(row, 'seed'), field(row, 'baseline_metric'), field(row, 'paired_ci'),
                   field(row, 'effective_config')])[:24]


def row_key(row):
    """Reordering, note edits and retractions must not make old results look new."""
    return digest([sorted(run_ids(row)), scope_contract(row), field(row, 'split'),
                   field(row, 'metric_name'), primary_value(row), field(row, 'metrics'),
                   field(row, 'seed'), field(row, 'baseline_metric'), field(row, 'paired_ci'),
                   field(row, 'effective_config'), field(row, 'attempt_id'), field(row, 'arm_id'),
                   field(row, 'checkpoint', 'checkpoint_id'), field(row, 'eval_seed'),
                   field(row, 'direction'), reference_id(row), field(row, 'revision'),
                   field(row, 'project_uid'), field(row, 'higher_is_better'),
                   field(row, 'eval_protocol'), field(row, 'sample_range'), field(row, 'eval_budget'),
                   field(row, 'label_access'), field(row, 'training_budget'), field(row, 'config_sha256'),
                   field(row, 'baseline_revision', 'comparator_revision'),
                   field(row, 'result_file', 'result_path', 'artifact_refs')])[:24]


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


def reported_work(previous, result, metrics, new_rows, work):
    """Bounded recall of local observations not represented in the experiment table.

    A worker can evaluate in process and never submit a job. Keep those reports
    visible across handoffs, separate from the authoritative comparison ledger.
    This buffer cannot award credit, reset a stall, authorize or close a branch.
    """
    tid = str(result.get('turn_id') or '')
    earlier = previous.get('reported_work')
    trail = [v for v in earlier[-4:] if isinstance(v, dict) and v.get('turn') != tid
             and isinstance(v.get('observations'), list)] if isinstance(earlier, list) else []
    if not work or not tid:
        return trail
    # Only keep evidence from this recent run of local work. Do not let stale
    # summaries outlive a correction in the actual ledger.
    if new_rows or result.get('invalid_observation') or invalid(result):
        return []
    if result.get('status') == 'waiting' or result.get('source') != 'explicit-work-result':
        return trail
    def short(value, limit):
        return ' '.join(str(value or '').split())[:limit]
    items = []
    for m in (metrics if isinstance(metrics, list) else [metrics])[:64]:
        if not isinstance(m, dict) or invalid(m) or pending(m):
            continue
        pairs = [(m['name'], m.get('value'))] if m.get('name') else metric_values(m)
        for name, value in pairs:
            number = finite(value)
            if number is None:
                continue
            item = {'name': short(name, 64), 'value': number}
            cond = short(m.get('condition') or m.get('conditions') or m.get('split'), 128)
            if cond:
                item['condition'] = cond
            items.append(item)
        if len(items) >= 64:
            break
    if not items:
        return trail
    # Keep both ends of a multi-arm report. The complete source stays on disk.
    sample = items if len(items) <= 4 else items[:2] + items[-2:]
    rec = {'turn': tid[:100], 'work_status': result.get('status'),
           'observations': sample, 'reported': short(result.get('summary'), 220)}
    if result.get('limitations'):
        rec['caveat'] = short(result['limitations'], 140)
    if result.get('settled_source_id'):
        rec['source_id'] = result['settled_source_id']
    return trail[-3:] + [rec]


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
    def relevant_scope(row):
        view = evaluation_view(row)
        split = str(field(view, 'split') or '').lower()
        held = re.search(r'\b(?:held out|heldout|test|validation|dev)\b|留出集|测试集', goal_words)
        real = re.search(r'\breal(?: world)?\b|真实', goal_words)
        if held and split in ('train', 'training'):
            return False
        if real and not re.search(r'synthetic|controlled|合成|受控', goal_words):
            if re.search(r'synthetic|toy|合成', str(field(view, 'dataset', 'benchmark', 'provenance') or ''), re.I):
                return False
        return True

    reports = metrics if isinstance(metrics, list) else [metrics]
    named_hit = new_values and any(isinstance(item, dict) and relevant_scope(item)
        and any(relevant(k) for k, v in metric_values(item)) for item in reports)
    def addresses_target(r):
        if not relevant_scope(r):
            return False
        if invalid(r) or pending(r):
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
    changed = bool(direct or (not rows and named_hit))
    idle_work = bool(work and (not launched or rows or values))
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
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--run-uid')
    parser.add_argument('--attempt-uid')
    parser.add_argument('--observation-uid')
    parser.add_argument('--revision', type=int)
    parser.add_argument('--exp-id', required=True)
    parser.add_argument('--metrics', required=True, type=json.loads)
    parser.add_argument('--effective-config', required=True, type=json.loads)
    parser.add_argument('--requested-config', type=json.loads)
    args = parser.parse_args()
    ids = {k: v for k, v in vars(args).items()
           if k in ('run_uid', 'attempt_uid', 'observation_uid', 'revision') and v is not None}
    result = write_measurement(args.out, root=args.root, exp_id=args.exp_id, metrics=args.metrics,
                               effective_config=args.effective_config, requested_config=args.requested_config, **ids)
    print(json.dumps(result['config_check']))
