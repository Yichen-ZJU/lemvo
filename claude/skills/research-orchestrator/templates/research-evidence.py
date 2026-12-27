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
    No repository scan, checkpoint copying, Git side effects or model calls here.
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


def evaluation_sources(row):
    """Dataset names and provenance are independent. Prefer the observed setting for each."""
    cfg = obj(field(row, 'effective_config'))
    for axis in (AXES[0], ('provenance',)):
        source = cfg if field(cfg, *axis) is not None else row
        for key in axis:
            value = field(source, key)
            if isinstance(value, dict):
                value = list(value.values())
            for label in (value if isinstance(value, (list, tuple)) else (value,)):
                if isinstance(label, str) and label.strip():
                    yield label.strip().lower()


_CONTROLLED_SOURCE = re.compile(
    r'(?<![a-z0-9])(?:synthetic|toy|simulated|simulation)(?![a-z0-9])|合成|模拟|仿真', re.I)


def controlled_source(row):
    return any(_CONTROLLED_SOURCE.search(label) for label in evaluation_sources(row))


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
    if (any(len(v) > 1 for v in values.values())
            or any(not _same_observed_treatment(a, b) for i, a in enumerate(rows) for b in rows[i + 1:])):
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
    notable_contrasts = []
    for key in ordered[:4]:
        original = groups[key]['rows']
        regular = [e for e in original if not e.get('diagnostic')]
        diagnostics = [e for e in original if e.get('diagnostic')]
        series = regular or original
        best = (min if key[-1] == 'minimize' else max)(series, key=lambda ev: ev['metric'])
        first = next((e for e in series if e['is_baseline']), None)
        recent = series[-6:]
        entry = dict(scope=[str(v)[:180] for v in key], n=len(series), observation_count=len(series),
                     reference=[str(first['exp_id'])[:100], first['metric']] if first else None,
                     diagnostic_only=not regular, separate_diagnostics=len(original)-len(series),
                     best_observed=[str(best['exp_id'])[:100], best['metric']],
                     recent=[ev['metric'] for ev in recent], latest=short(series[-1]),
                     observed_advances=sum(bool(ev.get('observed_advance')) for ev in series),
                     noise_band=series[-1].get('noise_band'),
                     breakthroughs=sum(bool(ev.get('bt')) for ev in series))
        if regular and diagnostics:
            anchor_val = first['metric'] if first else best['metric']
            by_contrast = sorted(
                diagnostics,
                key=lambda d: abs(float(d['metric']) - float(anchor_val)),
                reverse=True,
            )
            picked = []
            seen_d = set()
            for cand in by_contrast[:2] + [diagnostics[-1]]:
                cid = str(cand.get('display_id') or cand.get('exp_id') or id(cand))
                if cid in seen_d:
                    continue
                seen_d.add(cid)
                item = short(cand)
                delta_ref = round(float(cand['metric']) - float(anchor_val), 6)
                item['delta_vs_reference'] = delta_ref
                picked.append(item)
                is_real_contrast = bool(
                    abs(delta_ref) > 1e-9
                    or explicit_negative(item.get('outcome'))
                    or re.search(
                        r'\b(?:revers\w*|contradict\w*|discrepanc\w*|drop\w*|collaps\w*|diverg\w*)\b',
                        str(item.get('outcome') or ''), re.I,
                    )
                )
                if is_real_contrast and len(notable_contrasts) < 4:
                    notable_contrasts.append({
                        'id': item.get('id'),
                        'scope': entry['scope'],
                        'value': item.get('value'),
                        'delta_vs_reference': delta_ref,
                        'reference': entry['reference'],
                        'measurement_key': cand.get('measurement_key'),
                        'purpose': item.get('purpose') or 'diagnostic',
                        'outcome': item.get('outcome') or '',
                    })
            if picked:
                entry['diagnostic_highlights'] = picked
        rows.append(entry)
    if notable_contrasts or len(groups) > 0:
        seen_nc = {str(c.get('id') or '') for c in notable_contrasts}
        # Also retain high-signal diagnostic-only or explicitly negative-outcome observations
        # from scopes outside the top-4 formal series (bounded to 4 total).
        for key in ordered:
            if len(notable_contrasts) >= 4:
                break
            grows = groups[key]['rows']
            if not grows:
                continue
            cand = None
            if all(e.get('diagnostic') for e in grows):
                cand = grows[-1]
            else:
                negs = [e for e in grows if e.get('outcome') and explicit_negative(e.get('outcome'))]
                if negs:
                    cand = negs[-1]
            if cand is None:
                continue
            cid = str(cand.get('display_id') or cand.get('exp_id') or '')[:100]
            if not cid or cid in seen_nc:
                continue
            seen_nc.add(cid)
            notable_contrasts.append({
                'id': cid,
                'scope': [str(v)[:100] for v in key],
                'measurement_key': cand.get('measurement_key'),
                'value': cand.get('metric'),
                'purpose': str(cand.get('purpose') or ('diagnostic' if cand.get('diagnostic') else 'observation'))[:40],
                'outcome': str(cand.get('outcome') or '')[:120],
            })
    local = list(unassigned[-4:])
    out = {'series': rows, 'other_scopes': max(0, len(groups) - len(rows)),
           'unassigned_reports': local,
           'latest_qualitative': [short(e) for e in events if e.get('qualitative')][-2:],
           'implementation_issues': list(issues)[-3:],
           'evidence_id': digest([events, issues, local] if local else [events, issues]),
           'decision_evidence_id': digest([events])}
    if events:
        last = events[-1]
        out['last_observation'] = dict(id=short(last).get('id'), purpose=last.get('purpose'),
                                       diagnostic=bool(last.get('diagnostic')),
                                       qualitative=bool(last.get('qualitative')))
    if notable_contrasts:
        out['notable_contrasts'] = notable_contrasts[:4]
    return out


def legacy_row_key(row):
    """Read v3.7.0 snapshots without replaying old observations as new work."""
    ids = {str(row[k]).strip() for k in ('exp_id', 'run_id', 'experiment_id', 'job_id')
           if row.get(k) is not None and str(row[k]).strip()}
    return digest([sorted(ids), scope_contract(row, legacy=True), field(row, 'split'),
                   field(row, 'metric_name'), field(row, 'metric'), field(row, 'metrics'),
                   field(row, 'seed'), field(row, 'baseline_metric'), field(row, 'paired_ci'),
                   field(row, 'effective_config')])[:24]


ROW_KEY_VERSION = 3


def row_key(row, version=ROW_KEY_VERSION):
    """Reordering, note edits and retractions must not make old results look new."""
    if version not in (2, ROW_KEY_VERSION):
        return legacy_row_key(row)
    scalar = primary_value(row)
    label = field(row, 'metric_name')
    if version == ROW_KEY_VERSION and scalar is None:
        # A score nested in an older result can change independently of its run ID.
        val, key, _ = extract_observations(row)
        if val is not None:
            scalar, label = val, key
    return digest([sorted(run_ids(row)), scope_contract(row), field(row, 'split'),
                   label, scalar, field(row, 'metrics'),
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


_DIAGNOSTIC_PURPOSES = frozenset((
    'diagnostic', 'probe', 'probe_only', 'sanity', 'smoke', 'debug',
    'engineering_smoke', 'instrumentation', 'audit',
))

_GOAL_DATASET_STOPWORDS = frozenset((
    'a', 'an', 'the', 'real', 'world', 'held', 'out', 'heldout', 'dev', 'val',
    'validation', 'test', 'train', 'training', 'set', 'split', 'splits', 'score',
    'scores', 'metric', 'metrics', 'data', 'datasets', 'benchmarks', 'task', 'tasks',
    'evaluation', 'eval', 'model', 'models', 'method', 'methods', 'for', 'on', 'in',
    'of', 'and', 'or', 'to', 'with', 'without', 'using', 'under', 'across', 'all',
))


_NON_DATASET_TECH_TERMS = frozenset((
    'gpu', 'gpus', 'cpu', 'cpus', 'tpu', 'vram', 'ram', 'cuda', 'triton', 'nccl',
    'llm', 'llms', 'mllm', 'mllms', 'vlm', 'vlms', 'vla', 'vit', 'clip', 'blip',
    'sft', 'rl', 'rlhf', 'rlvr', 'grpo', 'dpo', 'ppo', 'kto', 'orpo', 'opd', 'kd',
    'kl', 'rkl', 'fkl', 'js', 'jsd', 'ce', 'mse', 'mae', 'rmse', 'nll', 'ppl',
    'lora', 'qlora', 'dora', 'peft', 'moe', 'mla', 'gqa', 'mqa', 'mha', 'rope', 'alibi',
    'cot', 'tot', 'rag', 'kv', 'ema', 'cfg', 'bpe', 'fp32', 'fp16', 'bf16', 'fp8', 'int8', 'int4', 'tf32',
    'adam', 'adamw', 'sgd', 'rmsprop', 'rmsnorm', 'layernorm', 'swiglu', 'gelu', 'relu', 'silu',
    'flashattention', 'deepspeed', 'fsdp', 'ddp', 'vllm', 'sglang', 'pytorch', 'torch', 'jax', 'onnx',
    'qwen', 'qwen2', 'qwen2.5', 'llama', 'llama3', 'mistral', 'gemma', 'deepseek', 'internvl', 'llava',
    'gpt', 'claude', 'gemini', 'kimi', 'glm', 'resnet', 'bert', 'roberta', 'whisper',
    'sota', 'auc', 'auroc', 'auprc', 'ece', 'f1', 'em', 'iou', 'map', 'bleu', 'rouge', 'meteor', 'cider',
    'wer', 'cer', 'fid', 'psnr', 'ssim', 'ci', 'p50', 'p95', 'p99', 'ood', 'iid',
    'vqa', 'ocr', 'asr', 'tts', 'nlp', 'cv', 'ml', 'ai', 'sl', 'ul',
    'api', 'cli', 'json', 'jsonl', 'csv', 'yaml', 'tex', 'pdf', 'latex', 'html', 'http', 'https', 'url',
    'utc', 'aoe', 't0', 't1', 't2', 't3', 'icml', 'iclr', 'neurips', 'cvpr', 'iccv', 'eccv', 'acl', 'emnlp', 'aaai',
))
_KNOWN_BENCHMARKS = frozenset((
    'mathvista', 'mathverse', 'mathvision', 'mmlu', 'mmlu-pro', 'mmlu_pro',
    'gsm8k', 'pope', 'hallusionbench', 'mmmu', 'mmmu-pro', 'mmmu_pro',
    'mmbench', 'mmstar', 'mmvet', 'mm-vet', 'seedbench', 'scienceqa',
    'chartqa', 'docvqa', 'textvqa', 'infovqa', 'ai2d', 'okvqa', 'vqav2',
    'amber', 'ocrbench', 'realworldqa', 'blink', 'olympiadbench',
    'humaneval', 'mbpp', 'swe-bench', 'swebench', 'livecodebench', 'gpqa',
    'aime', 'arc', 'hellaswag', 'winogrande', 'truthfulqa', 'bbh', 'drop',
    'squad', 'imagenet', 'cifar', 'cifar10', 'cifar100', 'coco', 'ade20k',
    'longbench', 'ruler', 'niah', 'bfcl', 'tau-bench', 'mt-bench',
    'alpaca-eval', 'arena-hard', 'wildbench', 'gaia', 'math500', 'math-500',
))
_DS_QUALIFIER_RE = re.compile(
    r'-(?:dev|val|validation|test|testmini|mini|full|all|ood|id|clean|random|popular|adversarial|\d+(?:shot|k|samples?)?)$'
)


def _norm_dataset_name(name):
    s = re.sub(r'[_\s/]+', '-', str(name or '').strip().lower())
    return re.sub(r'-+', '-', s).strip('-')


def _strip_dataset_qualifiers(norm_name):
    cur = norm_name
    for _ in range(3):
        nxt = _DS_QUALIFIER_RE.sub('', cur).strip('-')
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


def _dataset_matches_goal(row_ds, goal_ds):
    """Allow an explicit dataset plus a split/sample qualifier, never two different variants."""
    r, g = _norm_dataset_name(row_ds), _norm_dataset_name(goal_ds)
    if not (r and g):
        return False
    if r == g:
        return True
    # Preserve numeric identities (e.g. CIFAR-10 vs CIFAR-100). A sample
    # suffix may refine a named dataset, it cannot equate two distinct ones.
    return (r == _strip_dataset_qualifiers(g) or g == _strip_dataset_qualifiers(r))


_BENCHMARK_MENTION = re.compile(
    r'(?<![a-z0-9_-])(?:' + '|'.join(re.escape(s) for s in sorted(_KNOWN_BENCHMARKS, key=len, reverse=True))
    + r')(?![a-z0-9_-])', re.I)


def _goal_named_datasets(goal):
    """Extract explicitly named target datasets/benchmarks from a project goal."""
    text = str(goal or '')
    # Longest whole name wins even for lower-case or mixed-language goals.
    found = {m.group(0).lower() for m in _BENCHMARK_MENTION.finditer(text)
             if m.group(0).isupper() or len(m.group(0)) > 4}
    for m in re.finditer(
        r'(?:(?<![A-Za-z0-9_])(?:benchmark|dataset|suite|corpus)(?![A-Za-z0-9_])|基准(?:测试)?|数据集|评测集)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9_./-]{0,40})',
        text, re.I,
    ):
        tok = m.group(1).strip('.,;:()[]').lower()
        if tok and tok not in _GOAL_DATASET_STOPWORDS and tok not in _NON_DATASET_TECH_TERMS:
            found.add(tok)
    for m in re.finditer(
        r'(?<![A-Za-z0-9_])([A-Z][a-z]+[A-Z][A-Za-z0-9_-]*|[A-Z]{2,}[A-Za-z0-9_-]{1,})(?![A-Za-z0-9_])',
        text,
    ):
        tok = m.group(1).strip('.,;:()[]').lower()
        if not tok or tok in _GOAL_DATASET_STOPWORDS or tok in _NON_DATASET_TECH_TERMS:
            continue
        if re.fullmatch(r'\d+(?:\.\d+)?b', tok) or re.match(
            r'^(?:qwen|llama|mistral|gemma|deepseek|internvl|llava|gpt|claude|gemini|glm|kimi)\d', tok
        ):
            continue
        before = text[max(0, m.start() - 28):m.start()]
        after = text[m.end():min(len(text), m.end() + 28)]
        in_eval_ctx = bool(
            tok in _KNOWN_BENCHMARKS
            or re.search(
                r'(?:(?<![A-Za-z0-9_])(?:on|across|for|evaluating|evaluate|eval|benchmark|dataset|suite)\s+$|(?:在|对|针对)\s*$)',
                before, re.I,
            )
            or re.search(
                r'^(?:\s+(?:dev|val|validation|test|split|benchmark|dataset|suite|leaderboard)(?![A-Za-z0-9_])|\s*(?:上|中|的|评测|测试|基准|数据集))',
                after, re.I,
            )
        )
        if in_eval_ctx:
            found.add(tok)
    return found


def _is_diagnostic_observation(row):
    if not isinstance(row, dict):
        return False
    if field(row, 'diagnostic') is True or field(row, 'probe_validated') is True:
        return True
    role = str(field(row, 'purpose', 'experiment_role', 'role') or '').strip().lower()
    if role in _DIAGNOSTIC_PURPOSES or any(role.startswith(p + '_') or role.startswith(p + '-') for p in ('diagnostic', 'probe', 'smoke')):
        return True
    return False


# The strategy reader and goal attribution share the same legacy metrics.
PRIORITY_METRIC_KEYS = (
    'metric', 'primary_metric', 'four_grid', 'val_score', 'accuracy',
    'balanced_accuracy', 'image_accuracy', 'accuracy_all', 'both_correct',
    'change_pair_accuracy', 'all_four_accuracy', 'invariant_pair_accuracy',
    'f1', 'auroc', 'composite', 'val_bpb', 'loss', 'score', 'value',
)


_DIAGNOSTIC_KEYS = frozenset((
    'elapsed_seconds', 'wall_sec', 'train_loss', 'logged_train_loss',
    'peak_allocated_gib', 'families', 'rows_judged', 'optimizer_steps',
    'optimizer_steps_expected', 'lora_r', 'lora_alpha', 'grad_accum', 'lr',
    'seed', 'max_steps', 'limit', 'train_steps', 'train_rows', 'infer_rows',
    'exposure_rows', 'exposure_sequences', 'adapter_witness_delta_norm',
    'conclusion_unchanged', 'cycle', 'iteration',
))
_METRIC_SUFFIXES = (
    '_accuracy', '_score', '_f1', '_auc', '_auroc', '_bpb',
    '_rmse', '_mae', '_rate', '_pass_rate', '_acc',
)
_METRIC_KEY_RE = re.compile(
    r'(?:^|[._-])(?:accuracy(?:_[a-z0-9_]+)?|balanced_accuracy|image_accuracy|'
    r'both_correct|composite|f1(?:_[a-z0-9_]+)?|auroc|auc|val_bpb|bpb|rmse|mae|pass_rate|exact_match)$',
    re.I,
)
_NON_METRIC_TAIL_RE = re.compile(
    r'(?:_delta|_ci|_lo|_hi|_std|_err|_count|_n|_tokens|_seconds|_ms|_latency|_time|'
    r'_changes|_corrections|_regressions|_parsed|_terminated|_mapped)$',
    re.I,
)
_CONTROL_ARM_RE = re.compile(
    r'(?:^|[._-])(black|wrong|empty|blank|shuffled|teacher|baseline|greedy|zero|position|all)(?:$|[._-])',
    re.I,
)
_SKIP_NESTED_METRIC_KEYS = frozenset((
    'paired_vs_base', 'paired_vs_sft', 'bootstrap', 'paired_ci', 'ci_95', 'ci',
    'metadata', 'exclusions', 'provenance', 'skipped', 'config', 'params',
))
_PREFERRED_NESTED_KEYS = (
    'overall', 'summary', 'metrics', 'result', 'primary', 'opd', 'crossworld',
    'verified_endpoints', 'student', 'vcd', 'candidate', 'filtered', 'consensus',
    'modes', 'conditions', 'splits', 'categories',
)


def metric_float(val):
    """Legacy rate strings are accepted for measured endpoints only."""
    if isinstance(val, str):
        ratio = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)', val.strip())
        if ratio:
            a, b = finite(ratio.group(1)), finite(ratio.group(2))
            return finite(a / b) if a is not None and b and b > 0 else None
    return finite(val)


def _is_control_metric_key(k):
    return bool(_CONTROL_ARM_RE.search(str(k or '')))


def _flatten_numeric_entries(d, prefix='', depth=0, max_depth=4):
    """Yield (dotted_key, float_val) for scalar values in flat-dotted or nested dicts."""
    if not isinstance(d, dict) or depth > max_depth:
        return []
    out = []
    for k, v in d.items():
        ks = str(k)
        kl = ks.lower()
        if kl in _SKIP_NESTED_METRIC_KEYS or kl in _DIAGNOSTIC_KEYS:
            continue
        fk = (prefix + '.' + ks) if prefix else ks
        f = metric_float(v)
        if f is not None:
            out.append((fk, f))
        elif isinstance(v, dict):
            if 'value' in v:
                fv = metric_float(v.get('value'))
                if fv is not None:
                    out.append((fk, fv))
            out.extend(_flatten_numeric_entries(v, prefix=fk, depth=depth + 1, max_depth=max_depth))
    return out


def _extract_derived_ratio_metrics(d, collected=None):
    """Derive accuracy ratios from verified count/confusion-matrix blocks without inventing denominators."""
    flat = _flatten_numeric_entries(d)
    if not flat:
        return None, None
    flat_map = {}
    for fk, fv in flat:
        flat_map[fk.lower()] = (fk, fv)

    derived = []
    # Case A: <prefix>.correct paired with <prefix>.n
    for fk_low, (fk_orig, corr_v) in flat_map.items():
        if fk_low.endswith('.correct'):
            pref = fk_low[:-8]
            n_pair = flat_map.get(pref + '.n')
            if n_pair is not None and n_pair[1] > 0 and 0.0 <= corr_v <= n_pair[1]:
                ratio = float(corr_v) / float(n_pair[1])
                mname = fk_orig[:-8] + '.accuracy'
                derived.append((mname, ratio))

    # Case B: top-level denominator n/total/common_n paired with *_correct
    denom = None
    for dk in ('n', 'total', 'common_n'):
        if dk in flat_map and flat_map[dk][1] > 0:
            denom = flat_map[dk][1]
            break
    if denom is not None:
        for fk_low, (fk_orig, corr_v) in flat_map.items():
            if fk_low.endswith('_correct') and 0.0 <= corr_v <= denom:
                ratio = float(corr_v) / float(denom)
                mname = fk_orig[:-8] + '_accuracy'
                derived.append((mname, ratio))

    # Case C: confusion matrix <prefix>.{tp,fp,fn,tn} or flat {tp,fp,fn,tn}
    conf_prefixes = set()
    for fk_low in flat_map:
        for cf in ('.tp', '.fp', '.fn', '.tn'):
            if fk_low.endswith(cf):
                conf_prefixes.add(fk_low[:-len(cf)])
    if all(k in flat_map for k in ('tp', 'fp', 'fn', 'tn')):
        conf_prefixes.add('')
    for pref in sorted(conf_prefixes):
        sep = (pref + '.') if pref else ''
        if all((sep + c) in flat_map for c in ('tp', 'fp', 'fn', 'tn')):
            tp = flat_map[sep + 'tp'][1]
            fp = flat_map[sep + 'fp'][1]
            fn = flat_map[sep + 'fn'][1]
            tn = flat_map[sep + 'tn'][1]
            tot = tp + fp + fn + tn
            if tot > 0:
                acc = float(tp + tn) / float(tot)
                mname = (flat_map[sep + 'tp'][0][:-3] + '.accuracy') if pref else 'accuracy'
                derived.append((mname, acc))

    if derived:
        for mname, val in derived:
            if collected is not None and mname not in collected:
                collected[mname] = val
        # Prefer non-control derived ratio first
        for mname, val in derived:
            if not _is_control_metric_key(mname):
                return val, mname
        return derived[0][1], derived[0][0]

    # Case D: standalone *_correct counts when no denominator exists anywhere
    correct_counts = [
        (fk_orig, corr_v)
        for fk_low, (fk_orig, corr_v) in flat_map.items()
        if fk_low.endswith('_correct') and corr_v >= 0.0
    ]
    if correct_counts:
        for fk_orig, corr_v in correct_counts:
            if collected is not None and fk_orig not in collected:
                collected[fk_orig] = corr_v
        for fk_orig, corr_v in correct_counts:
            if not _is_control_metric_key(fk_orig):
                return corr_v, fk_orig
        return correct_counts[0][1], correct_counts[0][0]

    return None, None


def _extract_from_mapping(d, declared_metrics=(), collected=None, _prefix='', _depth=0):
    if not isinstance(d, dict):
        return None, None
    ordered_keys = []
    for k in tuple(declared_metrics) + PRIORITY_METRIC_KEYS:
        if k not in ordered_keys:
            ordered_keys.append(k)

    primary_val = None
    primary_name = None

    def _full_key(k):
        return (_prefix + '.' + str(k)) if _prefix else str(k)

    def _read_scalar_or_nested_val(v):
        f = metric_float(v)
        if f is not None:
            return f
        if isinstance(v, dict) and 'value' in v:
            return metric_float(v.get('value'))
        return None

    def _set_primary(val, fk, allow_control=False):
        nonlocal primary_val, primary_name
        if primary_val is None and val is not None:
            if allow_control or not _is_control_metric_key(fk):
                primary_val = val
                primary_name = fk

    control_fallback = None
    for k in ordered_keys:
        if k in d and k.lower() not in _DIAGNOSTIC_KEYS:
            val = _read_scalar_or_nested_val(d.get(k))
            if val is not None:
                fk = _full_key(k)
                if collected is not None and fk not in collected:
                    collected[fk] = val
                if not _is_control_metric_key(fk):
                    _set_primary(val, fk)
                elif control_fallback is None:
                    control_fallback = (val, fk)

    for k, v in d.items():
        ks = str(k)
        kl = ks.lower()
        if kl in _DIAGNOSTIC_KEYS or kl in _SKIP_NESTED_METRIC_KEYS:
            continue
        val = _read_scalar_or_nested_val(v)
        if val is not None:
            fk = _full_key(ks)
            is_metric_key = bool(
                k in ordered_keys
                or (
                    not _NON_METRIC_TAIL_RE.search(kl)
                    and (kl.endswith(_METRIC_SUFFIXES) or _METRIC_KEY_RE.search(kl))
                )
            )
            if is_metric_key:
                if collected is not None and fk not in collected:
                    collected[fk] = val
                if not _is_control_metric_key(fk):
                    _set_primary(val, fk)
                elif control_fallback is None:
                    control_fallback = (val, fk)

    if _depth < 3:
        pref_idx = {pk: i for i, pk in enumerate(_PREFERRED_NESTED_KEYS)}
        dict_items = []
        for k, v in d.items():
            if not isinstance(v, dict):
                continue
            kl = str(k).lower()
            if kl in _SKIP_NESTED_METRIC_KEYS or kl in _DIAGNOSTIC_KEYS:
                continue
            p_rank = pref_idx.get(kl, len(_PREFERRED_NESTED_KEYS))
            ctrl_rank = 1 if _is_control_metric_key(_full_key(k)) else 0
            dict_items.append((ctrl_rank, p_rank, str(k), v))
        dict_items.sort(key=lambda item: (item[0], item[1], item[2]))
        for ctrl_rank, _, ks, sub_d in dict_items:
            sub_val, sub_name = _extract_from_mapping(
                sub_d, declared_metrics=declared_metrics, collected=collected,
                _prefix=_full_key(ks), _depth=_depth + 1,
            )
            if sub_val is not None:
                if ctrl_rank == 0 and not _is_control_metric_key(sub_name):
                    _set_primary(sub_val, sub_name)
                elif control_fallback is None:
                    control_fallback = (sub_val, sub_name)

    if primary_val is None and control_fallback is not None:
        primary_val, primary_name = control_fallback

    if _depth == 0 and primary_val is None:
        d_val, d_name = _extract_derived_ratio_metrics(d, collected=collected)
        if d_val is not None:
            primary_val, primary_name = d_val, d_name

    return primary_val, primary_name


def extract_observations(record, declared_metrics=()):
    """Extract primary metric (value, name) plus all readable evaluation endpoints."""
    if not isinstance(record, dict):
        return None, None, {}
    collected = {}
    hint_name = str(field(record, 'metric_name') or '').strip()
    top_declared = ((hint_name,) if hint_name else ()) + tuple(declared_metrics)
    top_priority = []
    for k in ('metric', 'primary_metric', 'four_grid', 'val_score', 'score', 'value') + top_declared + PRIORITY_METRIC_KEYS:
        if k not in top_priority:
            top_priority.append(k)
    top_priority = tuple(top_priority)

    primary_val = None
    primary_name = None

    for k in top_priority:
        if k in record and k.lower() not in _DIAGNOSTIC_KEYS:
            v = metric_float(record.get(k))
            if v is not None:
                name = hint_name if (k in ('metric', 'val_score', 'score', 'value') and hint_name) else k
                collected[name] = v
                if primary_val is None:
                    primary_val = v
                    primary_name = name

    for container_key in ('result', 'metrics'):
        c = record.get(container_key)
        if isinstance(c, dict):
            c_val, c_name = _extract_from_mapping(c, top_declared, collected)
            if primary_val is None and c_val is not None:
                primary_val = c_val
                primary_name = c_name

    if metric_conflict(record):
        return None, hint_name or None, collected
    explicit = primary_value(record)
    if explicit is not None:
        primary_val = explicit
        primary_name = hint_name or ('value' if 'value' in record and 'metric' not in record else 'metric')
        collected[primary_name] = primary_val
    elif hint_name and primary_val is not None:
        # A requested endpoint is not a label for the first available number.
        # Keep other observations visible without passing them off as the target.
        requested = hint_name.casefold()
        named = {v for k, v in collected.items() if k.casefold() == requested
                 or k.casefold().endswith('.' + requested)}
        if named:
            primary_val = named.pop() if len(named) == 1 else None
        elif primary_name not in ('metric', 'value', 'primary_metric', 'score', 'val_score', hint_name):
            primary_val = None
        primary_name = hint_name
    if primary_name is None and primary_val is not None:
        primary_name = hint_name or 'metric'
    return primary_val, primary_name, collected


def canonical_seed(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return str(int(val)) if float(int(val)) == val else str(val)
    s = str(val).strip()
    if not s:
        return None
    if re.fullmatch(r'[+-]?\d+', s):
        return str(int(s))
    return s


def summarize_seed_values(values):
    """Deterministic multi-seed descriptive statistics shared by reporting and brief views."""
    vals = [finite(v) for v in (values or ())]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    n = len(vals)
    mean_v = sum(vals) / float(n)
    std_v = math.sqrt(sum((v - mean_v) ** 2 for v in vals) / float(n - 1)) if n > 1 else 0.0
    svals = sorted(vals)
    med = svals[n // 2] if n % 2 == 1 else 0.5 * (svals[n // 2 - 1] + svals[n // 2])
    return {
        'n': n,
        'mean': round(mean_v, 6),
        'std': round(std_v, 6),
        'min': round(svals[0], 6),
        'median': round(med, 6),
        'max': round(svals[-1], 6),
    }


_PRESENTATION_EVAL_AXES = AXES + (
    ('eval_contract',), ('split',), ('metric_name',), ('direction',),
    ('higher_is_better',), ('eval_protocol',), ('sample_range',),
    ('eval_budget',), ('label_access',), ('training_budget',),
    ('project_uid',), ('comparison_group',),
)

_SEED_STRIP_CFG_KEYS = frozenset((
    'seed', 'eval_seed', 'run_id', 'exp_id', 'run_uid', 'attempt_uid', 'attempt_id',
    'out', 'output_dir', 'log_dir', 'checkpoint_dir', 'result_file',
    'started', 'timestamp', 'student_device', 'device', 'gpu', 'cuda_device',
))


def _seed_sort_key(canon):
    if canon is None:
        return (2, 0, '')
    if re.fullmatch(r'[+-]?\d+', str(canon)):
        return (0, int(canon), str(canon))
    return (1, 0, str(canon))


def _seed_display(canon):
    if canon is None:
        return None
    if re.fullmatch(r'[+-]?\d+', str(canon)):
        return int(canon)
    return canon


def _clean_metric_name(row, view=None):
    raw = field(view if view is not None else row, 'metric_name')
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return ''


def _norm_direction(view):
    raw = field(view, 'direction')
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ('maximize', 'minimize'):
            return low
    hib = field(view, 'higher_is_better')
    if isinstance(hib, bool):
        return 'maximize' if hib else 'minimize'
    return ''


def _projection_view(row):
    """Use recorded random axes without changing identity or global compatibility."""
    view = evaluation_view(row)
    cfg = obj(field(row, 'effective_config', 'observed_config', 'resolved_config'))
    for key in ('seed', 'eval_seed', 'training_budget', 'eval_budget', 'comparison_group'):
        if cfg.get(key) is not None:
            view[key] = cfg[key]
    return view


def _same_observed_treatment(a, b):
    """A partial receipt may add metadata, but cannot override an observed arm."""
    if not compatible(a, b) or not compatible(_projection_view(a), _projection_view(b)):
        return False
    for key in ('family_id', 'method_signature', 'intervention_id', 'method', 'arm_id', 'arm',
                'comparison_group', 'baseline_arm_id', 'comparator_arm_id'):
        left, right = field(a, key), field(b, key)
        if left is not None and right is not None and _different(left, right):
            return False
    if reference_id(a) and reference_id(b) and reference_id(a) != reference_id(b):
        return False
    left = _normalize_cfg_for_variant(obj(field(a, 'effective_config', 'observed_config', 'resolved_config')))
    right = _normalize_cfg_for_variant(obj(field(b, 'effective_config', 'observed_config', 'resolved_config')))
    return all(not _different(left[k], right[k]) for k in left.keys() & right.keys())


def _normalize_cfg_for_variant(cfg, canon_seed=None, top_level=True):
    """Strip seed/device/output path fields so identical multi-seed recipes group cleanly
    while distinct hyperparameter/implementation configs stay strictly separated."""
    if not isinstance(cfg, dict):
        return {}
    out = {}
    seed_pat = None
    if canon_seed is not None and str(canon_seed):
        seed_pat = re.compile(r'(?i)(seed[_-]?)' + re.escape(str(canon_seed)) + r'(?=$|[^0-9A-Za-z])')
    for k, v in cfg.items():
        # Only these top-level axes have been accounted for by _projection_view.
        # A nested data.seed or data.source is a recipe choice in its own right.
        if top_level and str(k) in _SEED_STRIP_CFG_KEYS:
            continue
        if isinstance(v, dict):
            nested = _normalize_cfg_for_variant(v, canon_seed=canon_seed, top_level=False)
            if nested:
                out[str(k)] = nested
        elif isinstance(v, str) and seed_pat is not None and str(k) in ('adapter', 'checkpoint', 'checkpoint_id', 'ckpt', 'model_path'):
            out[str(k)] = seed_pat.sub(r'\1<seed>', v)
        else:
            out[str(k)] = v
    return out


def _variant_signature(row, view, canon_seed=None):
    """Compute presentation variant identity: family/method + role + config signature.
    Never collapses distinct configs under the same family_id."""
    fam = field(row, 'family_id', 'method_signature', 'intervention_id', 'method', 'branch')
    if fam is None:
        fam = field(row, 'arm_id', 'arm')
    identity = str(fam or row.get('exp_id') or row.get('run_id') or row.get('name') or 'obs').strip()
    lbl = identity[:80]
    role_raw = str(field(row, 'role', 'arm_role') or '').strip().lower()
    is_ref = bool(baseline(row))
    role_tag = role_raw or ('baseline' if is_ref else '')
    eff = obj(field(row, 'effective_config', 'observed_config', 'resolved_config'))
    norm_cfg = _normalize_cfg_for_variant(eff, canon_seed=canon_seed)
    if not eff and canon_seed is None and field(row, 'config_sha256'):
        norm_cfg['config_sha256'] = field(row, 'config_sha256')
    # family_id alone does not identify a treatment. Use all independently
    # recorded method/arm identifiers, including when no config was captured.
    for name in ('method_signature', 'intervention_id', 'method', 'arm_id', 'arm'):
        value = field(row, name)
        if value is not None:
            norm_cfg['@' + name] = value
    cfg_sig = digest(norm_cfg)[:16] if norm_cfg else ''
    return {
        'base_label': lbl,
        'role': role_tag,
        'is_reference': is_ref,
        'cfg_sig': cfg_sig,
        'norm_cfg': norm_cfg,
        'config_recorded': bool(eff),
        'key': (identity, role_tag, cfg_sig),
    }


def _row_label(row):
    return str(row.get('exp_id') or row.get('run_id') or row.get('arm_id') or row.get('name') or 'obs').strip()[:80]


def _diff_config_tag(cfg_a, others):
    """Return a concise distinguishing config snippet when same family_id has multiple configs."""
    diffs = []
    for k in sorted(cfg_a.keys()):
        v = cfg_a[k]
        if any(o.get(k) != v for o in others):
            vs = str(v) if not isinstance(v, (dict, list)) else canonical(v)
            diffs.append('%s=%s' % (k.lstrip('@'), vs[:24]))
            if len(diffs) >= 2:
                break
    return ','.join(diffs)


def _norm_axis_val(val):
    if isinstance(val, str):
        return val.strip().lower()
    return val


def _fmt_num(v):
    return '%.5g' % float(v)


def _fmt_signed(v):
    fv = float(v)
    if abs(fv) < 1e-12:
        fv = 0.0
    return '%+.5g' % fv


def _projection_uid(row):
    uid = field(row, 'observation_uid')
    return (str(field(row, 'project_uid') or ''), str(uid)) if uid else None


def _fold_projection_rows(entries):
    """Fold equivalent mirrors only. A disputed version cannot cast a vote."""
    versions = {}
    accepted = []
    conflicts = []
    legacy = set()
    for entry in entries:
        r, vw, name, value = entry
        uid = _projection_uid(r)
        if uid is None:
            # Keep row_key unchanged. It intentionally omits some treatment
            # descriptors, which must still distinguish arms in this view.
            key = (row_key(r), canonical([field(r, k) for k in (
                'family_id', 'method_signature', 'intervention_id', 'method',
                'arm', 'comparison_group', 'role', 'arm_role')]))
            if key not in legacy:
                accepted.append(entry)
                legacy.add(key)
            continue
        versions.setdefault(uid, []).append(entry)
    for (project, uid), group in sorted(versions.items()):
        if len(group) == 1:
            accepted.append(group[0])
            continue
        facts = {}
        for entry in sorted(group, key=lambda e: canonical(e[0])):
            r, vw, name, value = entry
            seed = canonical_seed(field(vw, 'seed'))
            eval_seed = canonical_seed(field(vw, 'eval_seed'))
            secondary = {k: finite(v) for k, v in obj(field(r, 'metrics')).items()
                         if k != name and finite(v) is not None}
            sig = canonical([value, secondary, seed, eval_seed,
                             [field(vw, *axis) for axis in _PRESENTATION_EVAL_AXES],
                             _variant_signature(r, vw, seed)['key'], reference_id(r),
                             field(r, 'baseline_revision', 'comparator_revision'),
                             field(r, 'baseline_arm_id', 'comparator_arm_id')])
            facts.setdefault(sig, entry)
        if len(facts) == 1:
            accepted.append(next(iter(facts.values())))
            continue
        conflicts.append({
            'observation_uid': uid, 'project_uid': project,
            'revision': finite(group[0][0].get('revision')) or 0,
            'ids': sorted({alias for r, _, _, _ in group for alias in run_ids(r)}),
            'measurement_keys': sorted({row_key(r) for r, _, _, _ in group}),
            'observations': [dict(id=_row_label(r), metric_name=name, value=val,
                                  seed=field(vw, 'seed'), eval_seed=field(vw, 'eval_seed'))
                             for r, vw, name, val in facts.values()],
        })
    return accepted, conflicts


def comparison_view(records, index=None, invalid_ids=None, focus_ids=None,
                    active_direction=None, primary_scope=None,
                    require_eval_contract=False, focus_only=False):
    """Build one complete, order-invariant, read-only cross-seed & multi-arm comparison view.

    - Preserves global COMPARISON_AXES, compatible(), reference_matches(), and evidence_id untouched.
    - Groups across the repeated random factor (seed vs eval_seed) ONLY in the presentation layer,
      keeping the non-repeated random factor stratified and never averaging distinct configs.
    - Separates three comparison strengths: explicit_paired, candidate_reference, single_arm.
    - Computes ALL valid groups before any prompt truncation.
    """
    all_rows = [r for r in (records or ()) if isinstance(r, dict)]
    caller_invalid = {str(x).strip() for x in (invalid_ids or ()) if str(x).strip()}
    focus_set = {str(x).strip() for x in (focus_ids or ()) if str(x).strip()}
    explicit_retracts = set()
    max_rev_by_uid = {}
    retracted_uids = set()
    invalid_or_retracted_count = 0

    for r in all_rows:
        uid = _projection_uid(r)
        rev = finite(r.get('revision'))
        rev_num = rev if rev is not None else 0.0
        if uid:
            prev_rev = max_rev_by_uid.get(uid)
            if prev_rev is None or rev_num > prev_rev:
                max_rev_by_uid[uid] = rev_num
        is_ret = bool(r.get('_retracted') or r.get('retracted') is True
                      or str(r.get('status') or '').strip().lower() in ('retracted', 'withdrawn', 'superseded'))
        if is_ret or invalid(r):
            invalid_or_retracted_count += 1
        for key in ('retracts', 'retracted_exp_id', 'retracted_exp_ids', 'invalidates'):
            value = r.get(key)
            for rid in value if isinstance(value, (tuple, list)) else [value]:
                if isinstance(rid, str) and rid.strip():
                    explicit_retracts.add((str(field(r, 'project_uid') or ''), rid.strip()))

    # Check if latest revision of any observation_uid is invalid/retracted.
    for r in all_rows:
        uid = _projection_uid(r)
        if not uid:
            continue
        rev = finite(r.get('revision'))
        rev_num = rev if rev is not None else 0.0
        if rev_num == max_rev_by_uid.get(uid) and (invalid(r) or r.get('_retracted')):
            retracted_uids.add(uid)

    valid_entries = []
    qualitative_obs = []
    for r in all_rows:
        if pending(r) or invalid(r) or r.get('_retracted'):
            continue
        uid = _projection_uid(r)
        rev = finite(r.get('revision'))
        rev_num = rev if rev is not None else 0.0
        if uid:
            if uid in retracted_uids:
                continue
            if rev_num < max_rev_by_uid.get(uid, 0.0):
                continue
        rids = run_ids(r)
        project = str(field(r, 'project_uid') or '')
        if any((project, rid) in explicit_retracts for rid in rids):
            continue
        # Caller invalid_ids may include superseded revision IDs; keep an explicit newer valid revision.
        is_newer_valid_rev = bool(uid and rev_num > 0.0 and rev_num == max_rev_by_uid.get(uid, 0.0))
        if rids and not is_newer_valid_rev and rids.issubset(caller_invalid):
            continue
        vw = _projection_view(r)
        m_name = _clean_metric_name(r, vw)
        val = primary_value(r)
        if val is None and m_name:
            m_dict = obj(field(r, 'metrics'))
            val = finite(m_dict.get(m_name))
        if val is None or not m_name:
            note = str(field(r, 'observation', 'conclusion', 'outcome', 'summary') or '').strip()
            if note and (r.get('qualitative') or str(field(r, 'purpose', 'role') or '').lower() in ('qualitative', 'theory', 'system', 'analysis')):
                if focus_only and not rids.intersection(focus_set):
                    continue
                qualitative_obs.append({
                    'id': _row_label(r),
                    'scope': str(field(vw, 'eval_contract') or field(vw, *AXES[0]) or field(vw, 'split') or 'general')[:80],
                    'note': note[:200],
                })
            continue
        contract = str(field(vw, 'eval_contract') or '').strip()
        split = str(field(vw, 'split') or '').strip()
        dataset = str(field(vw, *AXES[0]) or '').strip()
        if require_eval_contract:
            if not (contract and split and m_name):
                continue
        else:
            if not (contract or split or dataset):
                continue
        valid_entries.append((r, vw, m_name, val))

    valid_entries, conflicts = _fold_projection_rows(valid_entries)
    # Keep the legacy index parameter for callers, but no unfiltered alias
    # index may reintroduce withdrawn, conflicted or out-of-scope scores.
    ref_index = index_records(r for r, _, _, _ in valid_entries)

    # Step 1: Bucket by non-seed evaluation axes (including budget & comparison_group).
    base_buckets = {}
    for r, vw, m_name, val in valid_entries:
        contract = str(field(vw, 'eval_contract') or '').strip()
        split = str(field(vw, 'split') or '').strip()
        dataset = str(field(vw, *AXES[0]) or '').strip()
        direction = _norm_direction(vw)
        eval_axes_vals = []
        for axis in _PRESENTATION_EVAL_AXES:
            if axis[0] in ('eval_contract', 'split', 'metric_name', 'direction', 'higher_is_better'):
                continue
            eval_axes_vals.append((axis[0], _norm_axis_val(field(vw, *axis))))
        base_key = (
            contract.lower(),
            split.lower(),
            m_name.lower(),
            direction,
            canonical(eval_axes_vals),
        )
        base_buckets.setdefault(base_key, []).append((r, vw, m_name, val))

    active_dir_str = str(active_direction or '').strip()
    primary_scope_tuple = tuple(str(x or '').strip().lower() for x in (primary_scope or ()))

    groups_out = []
    # Step 2: Inside each base bucket, choose repeated random axis and stratify the other random axis.
    for base_key in sorted(base_buckets.keys()):
        items = base_buckets[base_key]
        seed_vals = {canonical_seed(field(vw, 'seed')) for _, vw, _, _ in items} - {None}
        eval_seed_vals = {canonical_seed(field(vw, 'eval_seed')) for _, vw, _, _ in items} - {None}
        if seed_vals and (len(seed_vals) >= len(eval_seed_vals) or len(eval_seed_vals) <= 1):
            repeated_axis, stratify_axis = 'seed', 'eval_seed'
        elif eval_seed_vals:
            repeated_axis, stratify_axis = 'eval_seed', 'seed'
        else:
            repeated_axis, stratify_axis = 'seed', 'eval_seed'

        strata = {}
        for item in items:
            _, vw, _, _ = item
            strat_val = canonical_seed(field(vw, stratify_axis))
            strata.setdefault(strat_val, []).append(item)

        for strat_val in sorted(strata.keys(), key=_seed_sort_key):
            sg = strata[strat_val]
            # Representative scope metadata (deterministic across row order).
            sg_sorted = sorted(sg, key=lambda x: (_row_label(x[0]), _seed_sort_key(canonical_seed(field(x[1], repeated_axis))), canonical(x[0])))
            rep_row, rep_vw, metric_name, _ = sg_sorted[0]
            contract = str(field(rep_vw, 'eval_contract') or '').strip()
            split = str(field(rep_vw, 'split') or '').strip()
            dataset = str(field(rep_vw, *AXES[0]) or '').strip()
            direction = _norm_direction(rep_vw)
            eval_size_raw = field(rep_vw, *AXES[1])
            eval_size_num = finite(eval_size_raw)
            model_name = str(field(rep_vw, *AXES[2]) or '').strip()
            protocol = str(field(rep_vw, *AXES[3]) or field(rep_vw, 'eval_protocol') or '').strip()
            regime = str(field(rep_vw, *AXES[5]) or '').strip()
            train_budget = field(rep_vw, 'training_budget')
            eval_budget = field(rep_vw, 'eval_budget')
            comp_group = field(rep_vw, 'comparison_group')
            proj_uid = str(field(rep_vw, 'project_uid') or '').strip()

            # Consistent ordered columns: primary metric ALWAYS first, then sorted finite secondary metrics.
            extra_keys = set()
            for r, _, _, _ in sg_sorted:
                for k, v in obj(field(r, 'metrics')).items():
                    if k != metric_name and finite(v) is not None:
                        extra_keys.add(str(k))
            cols = [metric_name] + sorted(extra_keys)[:5]

            def _row_metrics_map(r, primary_v=None):
                m = obj(field(r, 'metrics'))
                vals = {}
                for c in cols:
                    if c == metric_name:
                        v = primary_v if primary_v is not None else primary_value(r)
                        if v is None and c in m:
                            v = finite(m.get(c))
                    else:
                        v = finite(m.get(c))
                    vals[c] = v
                return vals

            # Explicit reference targets inside this group (for deterministic ordering).
            explicit_targets = set()
            for r, _, _, _ in sg_sorted:
                rid = reference_id(r)
                if rid:
                    ref_row, err = resolve_record(ref_index, rid, r)
                    if not err and ref_row is not None and reference_matches(r, ref_row):
                        explicit_targets.add(_row_label(ref_row))

            ordered_sg = sorted(
                sg_sorted,
                key=lambda x: (
                    0 if _row_label(x[0]) in explicit_targets else 1,
                    _row_label(x[0]),
                    _seed_sort_key(canonical_seed(field(x[1], repeated_axis))),
                    canonical(x[0]),
                ),
            )

            # Build condition tags (backward-compatible with 3.8.4 for single-seed/unseeded groups).
            conds = []
            if eval_size_raw is not None:
                conds.append('n=%s' % eval_size_raw)
            group_rep_seeds = [canonical_seed(field(vw, repeated_axis)) for _, vw, _, _ in ordered_sg]
            non_null_rep_seeds = [s for s in group_rep_seeds if s is not None]
            if non_null_rep_seeds and len(set(non_null_rep_seeds)) == 1 and len(non_null_rep_seeds) == len(ordered_sg):
                conds.append('%s=%s' % (repeated_axis, non_null_rep_seeds[0]))
            if strat_val is not None:
                conds.append('%s=%s' % (stratify_axis, strat_val))
            if contract and dataset and dataset.casefold() != contract.casefold():
                conds.append('dataset=%s' % dataset[:48])
            if regime:
                conds.append('regime=%s' % regime[:40])
            if train_budget is not None:
                conds.append('train_budget=%s' % str(train_budget)[:32])
            if eval_budget is not None:
                conds.append('eval_budget=%s' % str(eval_budget)[:32])
            if comp_group is not None:
                conds.append('group=%s' % str(comp_group)[:32])

            unknown_conditions = []
            if train_budget is None:
                unknown_conditions.append('training_budget')
            if eval_budget is None:
                unknown_conditions.append('eval_budget')
            if eval_size_raw is None:
                unknown_conditions.append('eval_size')

            # Build variant arms (NEVER averaging distinct configs under the same family_id).
            arm_buckets = {}
            row_to_variant = {}
            for r, vw, _, val in ordered_sg:
                c_seed = canonical_seed(field(vw, repeated_axis))
                vsig = _variant_signature(r, vw, canon_seed=c_seed)
                vkey = vsig['key']
                entry = arm_buckets.setdefault(vkey, {
                    'vsig': vsig,
                    'rows': [],
                })
                entry['rows'].append((r, vw, val, c_seed))
                row_to_variant[id(r)] = vkey

            # Disambiguate arms sharing base_label with different configs.
            by_base_lbl = {}
            for vkey, ab in arm_buckets.items():
                by_base_lbl.setdefault(ab['vsig']['base_label'].casefold(), []).append(vkey)

            variant_display_name = {}
            for _, vkeys in by_base_lbl.items():
                if len(vkeys) == 1:
                    vk = vkeys[0]
                    variant_display_name[vk] = arm_buckets[vk]['vsig']['base_label']
                else:
                    sorted_vks = sorted(vkeys)
                    for idx_vk, vk in enumerate(sorted_vks):
                        ab = arm_buckets[vk]
                        others = [arm_buckets[ok]['vsig']['norm_cfg'] for ok in sorted_vks if ok != vk]
                        tag = _diff_config_tag(ab['vsig']['norm_cfg'], others)
                        if not tag:
                            tag = ('role=' + ab['vsig']['role']) if ab['vsig']['role'] else ('cfg:' + (ab['vsig']['cfg_sig'][:6] or str(idx_vk + 1)))
                        variant_display_name[vk] = '%s[%s]' % (ab['vsig']['base_label'], tag)
                    # Truncating long distinguishing values must not make two arms
                    # share a label or collide in the unlinked-reference lookup.
                    labels = [variant_display_name[vk] for vk in sorted_vks]
                    if len(set(labels)) < len(labels):
                        for n, vk in enumerate(sorted_vks, 1):
                            variant_display_name[vk] += '#%d' % n

            has_any_seeded = bool(non_null_rep_seeds)
            arms_out = []
            arms_by_vkey = {}
            for vkey in sorted(arm_buckets.keys(), key=lambda k: (0 if arm_buckets[k]['vsig']['is_reference'] else 1, variant_display_name[k].casefold(), k)):
                ab = arm_buckets[vkey]
                vname = variant_display_name[vkey]
                obs_list = []
                seed_counts = {}
                for r, vw, val, c_seed in sorted(ab['rows'], key=lambda x: (_seed_sort_key(x[3]), _row_label(x[0]), canonical(x[0]))):
                    mvals = _row_metrics_map(r, primary_v=val)
                    obs_item = {
                        'id': _row_label(r),
                        'seed': _seed_display(c_seed),
                        'canon_seed': c_seed,
                        'value': val,
                        'metrics': mvals,
                    }
                    out_txt = str(field(r, 'outcome', 'verdict') or '').strip()
                    if out_txt:
                        obs_item['outcome'] = out_txt[:100]
                    obs_list.append(obs_item)
                    if c_seed is not None:
                        seed_counts[c_seed] = seed_counts.get(c_seed, 0) + 1

                dup_seeds = sorted((s for s, cnt in seed_counts.items() if cnt > 1), key=_seed_sort_key)
                all_seeded = all(o['canon_seed'] is not None for o in obs_list)
                single_run_ref = bool(
                    (ab['vsig']['is_reference'] or obs_list[0]['id'] in explicit_targets)
                    and len(obs_list) == 1
                    and obs_list[0]['canon_seed'] is None and has_any_seeded
                )
                arm_doc = {
                    'variant': vname,
                    'family': ab['vsig']['base_label'],
                    'role': ab['vsig']['role'] or None,
                    'is_reference': ab['vsig']['is_reference'],
                    'single_run_reference': single_run_ref,
                    'config_recorded': ab['vsig']['config_recorded'],
                    'config_sig': ab['vsig']['cfg_sig'] or None,
                    'n_obs': len(obs_list),
                    'observations': [{k: v for k, v in o.items() if k != 'canon_seed'} for o in obs_list],
                }
                if dup_seeds:
                    arm_doc['issue'] = 'duplicate_seed'
                    arm_doc['duplicate_seeds'] = [_seed_display(s) for s in dup_seeds]
                    arm_doc['summary'] = None
                elif len(obs_list) >= 2 and all_seeded:
                    arm_doc['summary'] = summarize_seed_values([o['value'] for o in obs_list])
                    arm_doc['_exact_mean'] = sum(o['value'] for o in obs_list) / float(len(obs_list))
                    sec_means = {}
                    for c in cols[1:]:
                        c_vals = [o['metrics'].get(c) for o in obs_list if o['metrics'].get(c) is not None]
                        if len(c_vals) == len(obs_list):
                            sec_means[c] = round(sum(c_vals) / float(len(c_vals)), 6)
                    if sec_means:
                        arm_doc['secondary_means'] = sec_means
                elif len(obs_list) >= 2 and not all_seeded:
                    arm_doc['issue'] = 'missing_seed_identity'
                    arm_doc['summary'] = None
                else:
                    arm_doc['value'] = obs_list[0]['value']
                arm_doc['_obs_internal'] = obs_list
                arms_out.append(arm_doc)
                arms_by_vkey[vkey] = arm_doc

            # Tier 1: Formal explicit paired comparisons (strictly via resolve_record + reference_matches).
            row_docs = []
            explicit_diffs = []
            unpaired_references = []
            reference_issues = []
            pair_buckets = {}
            for r, vw, _, val in ordered_sg:
                lbl = _row_label(r)
                mvals = _row_metrics_map(r, primary_v=val)
                c_seed = canonical_seed(field(vw, repeated_axis))
                row_docs.append({'id': lbl, 'seed': _seed_display(c_seed), 'metrics': mvals,
                                 'measurement_key': row_key(r)})
                ref_id = reference_id(r)
                if not ref_id:
                    continue
                ref_row, err = resolve_record(ref_index, ref_id, r)
                if err == 'ambiguous_reference':
                    explicit_diffs.append('%s vs %s: ambiguous_reference' % (lbl, ref_id))
                    reference_issues.append({'id': lbl, 'ref': ref_id, 'issue': 'ambiguous_reference'})
                    continue
                if err or ref_row is None or not reference_matches(r, ref_row) or _clean_metric_name(ref_row) == '':
                    reference_issues.append({
                        'id': lbl,
                        'ref': ref_id,
                        'issue': err or 'incompatible_or_invalid_reference',
                    })
                    continue
                # An explicit link identifies the intended comparator. Only
                # observations in this exact scope can support a formal pair.
                if id(ref_row) not in row_to_variant:
                    reference_issues.append({'id': lbl, 'ref': ref_id, 'issue': 'different_comparison_scope'})
                    continue
                r_seed = canonical_seed(field(_projection_view(ref_row), repeated_axis))
                # An explicitly linked single baseline can inform design.
                # It cannot serve as one independent paired run per seed.
                single = (c_seed is not None and r_seed is None and repeated_axis == 'seed')
                if c_seed != r_seed and not single:
                    reference_issues.append({'id': lbl, 'ref': ref_id, 'issue': 'unmatched_seed'})
                    continue
                cand_vk = row_to_variant[id(r)]
                ref_vk = row_to_variant[id(ref_row)]
                if any(_seed_display(c_seed) in arms_by_vkey[k].get('duplicate_seeds', ())
                       for k in (cand_vk, ref_vk)):
                    reference_issues.append({'id': lbl, 'ref': ref_id, 'issue': 'duplicate_seed_pair'})
                    continue
                ref_vals = _row_metrics_map(ref_row)
                ref_lbl = _row_label(ref_row)
                if single:
                    if mvals.get(metric_name) is not None and ref_vals.get(metric_name) is not None:
                        row_docs[-1].update(unpaired_reference=ref_id,
                                            reference_measurement_key=row_key(ref_row))
                        unpaired_references.append(dict(
                            candidate=lbl, reference=ref_lbl, seed=_seed_display(c_seed),
                            descriptive_delta=mvals[metric_name] - ref_vals[metric_name]))
                    continue
                deltas = []
                sec_deltas = {}
                for c in cols:
                    if mvals.get(c) is not None and ref_vals.get(c) is not None:
                        d_c = mvals[c] - ref_vals[c]
                        deltas.append('%s %+.5g' % (c, d_c))
                        if c != metric_name:
                            sec_deltas[c] = round(d_c, 6)
                if deltas:
                    row_docs[-1]['resolved_reference'] = ref_id
                    # Consumers must not resolve an alias again via a display label.
                    row_docs[-1]['reference_measurement_key'] = row_key(ref_row)
                    explicit_diffs.append('%s minus %s: %s' % (lbl, ref_lbl, ', '.join(deltas)))
                # Explicit single-run contrasts without a seed stay visible as
                # raw differences. They do not create seed replication.
                if c_seed is not None and mvals.get(metric_name) is not None and ref_vals.get(metric_name) is not None:
                    ref_vname = variant_display_name[ref_vk]
                    pair_key = (cand_vk, ref_vk)
                    pair_buckets.setdefault(pair_key, {'cand_name': variant_display_name[cand_vk], 'ref_name': ref_vname, 'pairs': []})
                    pair_buckets[pair_key]['pairs'].append({
                        'seed': _seed_display(c_seed),
                        'canon_seed': c_seed,
                        'ref_seed': _seed_display(r_seed),
                        'cand_id': lbl,
                        'ref_id': ref_lbl,
                        'cand_value': mvals[metric_name],
                        'ref_value': ref_vals[metric_name],
                        'delta': round(mvals[metric_name] - ref_vals[metric_name], 6),
                        'raw_delta': mvals[metric_name] - ref_vals[metric_name],
                        'secondary_deltas': sec_deltas,
                    })

            paired_comparisons = []
            linked_variant_pairs = set()
            for pair_key in sorted(pair_buckets.keys(), key=lambda pk: (pair_buckets[pk]['cand_name'].casefold(), pair_buckets[pk]['ref_name'].casefold())):
                pb = pair_buckets[pair_key]
                cand_vk, ref_vk = pair_key
                pairs = sorted(pb['pairs'], key=lambda x: (_seed_sort_key(x['canon_seed']), x['cand_id'], x['ref_id']))
                linked_variant_pairs.add((cand_vk, ref_vk))

                raw_deltas = [p['raw_delta'] for p in pairs]
                n_p = len(pairs)
                total_d = sum(raw_deltas)
                mean_d = total_d / float(n_p)
                better = worse = equal = 0
                for d_val in raw_deltas:
                    if abs(d_val) < 1e-12:
                        equal += 1
                    elif direction == 'minimize':
                        if d_val < 0:
                            better += 1
                        else:
                            worse += 1
                    elif direction == 'maximize':
                        if d_val > 0:
                            better += 1
                        else:
                            worse += 1
                pc = {
                    'strength': 'explicit_paired',
                    'candidate': pb['cand_name'],
                    'reference': pb['ref_name'],
                    'repeated_axis': repeated_axis,
                    'n_pairs': n_p,
                    'mean_delta': round(mean_d, 6),
                    'per_seed': [
                        {k: v for k, v in p.items() if k not in ('canon_seed', 'raw_delta') and (k != 'secondary_deltas' or v)}
                        for p in pairs
                    ],
                }
                if direction:
                    pc['direction_counts'] = {'better': better, 'worse': worse, 'equal': equal}
                    if better > 0 and worse > 0:
                        pc['has_sign_reversal'] = True
                # Secondary metric mean deltas across matched pairs.
                sec_mean_deltas = {}
                for c in cols[1:]:
                    c_ds = [p['secondary_deltas'][c] for p in pairs if c in p['secondary_deltas']]
                    if len(c_ds) == n_p:
                        sec_mean_deltas[c] = round(sum(c_ds) / float(n_p), 6)
                if sec_mean_deltas:
                    pc['secondary_mean_deltas'] = sec_mean_deltas
                # Unmatched seeds on either arm within this group.
                cand_arm = arms_by_vkey.get(cand_vk)
                ref_arm = arms_by_vkey.get(ref_vk)
                matched_seeds = {p['canon_seed'] for p in pairs if p['canon_seed'] is not None}
                if cand_arm and ref_arm and matched_seeds:
                    c_all = {o['canon_seed'] for o in cand_arm['_obs_internal'] if o['canon_seed'] is not None}
                    r_all = {o['canon_seed'] for o in ref_arm['_obs_internal'] if o['canon_seed'] is not None}
                    c_only = sorted(c_all - matched_seeds, key=_seed_sort_key)
                    r_only = sorted(r_all - matched_seeds, key=_seed_sort_key)
                    if c_only:
                        pc['unmatched_candidate_seeds'] = [_seed_display(s) for s in c_only]
                    if r_only:
                        pc['unmatched_reference_seeds'] = [_seed_display(s) for s in r_only]
                # Leave-one-seed-out & seed contribution sensitivity when >= 2 paired seeds.
                if n_p >= 2 and all(p['canon_seed'] is not None for p in pairs):
                    loo = {}
                    for p in pairs:
                        loo[str(p['seed'])] = round((total_d - p['raw_delta']) / float(n_p - 1), 6)
                    pc['leave_one_seed_out'] = loo
                    # Max-influence seed (largest absolute shift in leave-one-seed-out mean).
                    top_p = max(pairs, key=lambda p: (abs(p['raw_delta'] - mean_d), abs(p['raw_delta']), str(p['seed'])))
                    influence = {
                        'seed': top_p['seed'],
                        'delta': top_p['delta'],
                        'mean_without_seed': loo[str(top_p['seed'])],
                    }
                    if abs(total_d) > 1e-12:
                        influence['share_of_net_delta'] = round(top_p['raw_delta'] / total_d, 6)
                    # AUC, F1 and other bounded scores need not count examples.
                    # Reconstruct counts only from exact, unweighted accuracies.
                    if (metric_name.casefold() in ('acc', 'accuracy', 'exact_match')
                            and eval_size_num is not None and eval_size_num > 0
                            and eval_size_num.is_integer()):
                        n_items = int(round(eval_size_num))
                        if all(0.0 <= score <= 1.0 and abs(score * n_items - round(score * n_items)) < 1e-8
                               for p in pairs for score in (p['cand_value'], p['ref_value'])):
                            influence['item_delta'] = int(round(top_p['raw_delta'] * n_items))
                            influence['total_item_delta'] = int(round(total_d * n_items))
                    pc['max_influence_seed'] = influence
                paired_comparisons.append(pc)

            # Tier 2: Unlinked candidate references (factual side-by-side, NEVER formal paired verdict).
            candidate_references = []
            ref_arms = [a for a in arms_out if a['is_reference'] or a['single_run_reference']]
            cand_arms = [a for a in arms_out if not a['single_run_reference']]
            vkey_by_vname = {variant_display_name[vk]: vk for vk in arms_by_vkey}
            for r_arm in ref_arms:
                r_vk = vkey_by_vname[r_arm['variant']]
                r_val = r_arm.get('_exact_mean') if r_arm.get('_exact_mean') is not None else ((r_arm.get('summary') or {}).get('mean') if r_arm.get('summary') else r_arm.get('value'))
                if r_val is None:
                    continue
                for c_arm in cand_arms:
                    if c_arm['variant'] == r_arm['variant']:
                        continue
                    c_vk = vkey_by_vname[c_arm['variant']]
                    if (c_vk, r_vk) in linked_variant_pairs:
                        continue
                    c_val = c_arm.get('_exact_mean') if c_arm.get('_exact_mean') is not None else ((c_arm.get('summary') or {}).get('mean') if c_arm.get('summary') else c_arm.get('value'))
                    if c_val is None:
                        continue
                    candidate_references.append({
                        'strength': 'candidate_reference',
                        'linked': False,
                        'candidate': c_arm['variant'],
                        'reference': r_arm['variant'],
                        'single_run_reference': bool(r_arm.get('single_run_reference')),
                        'candidate_value': round(float(c_val), 6),
                        'reference_value': round(float(r_val), 6),
                        'unlinked_diff': round(float(c_val) - float(r_val), 6),
                    })

            # Priority signals for rendering order (never alters computation).
            group_run_ids = set()
            group_dirs = set()
            for r, _, _, _ in ordered_sg:
                group_run_ids.update(run_ids(r))
                d_id = str(r.get('direction_id') or '').strip()
                if d_id:
                    group_dirs.add(d_id)
            has_focus = bool(focus_set and (group_run_ids & focus_set))
            is_active_dir = bool(active_dir_str and active_dir_str in group_dirs)
            scope_list = [contract or dataset or 'default', split, metric_name]
            # Strategy scopes carry the full evaluation signature. Direct callers
            # can supply the short display name. A shared metric alone is ambiguous.
            is_primary = bool(
                len(primary_scope_tuple) >= 3
                and primary_scope_tuple[1:3] == (split.lower(), metric_name.lower())
                and primary_scope_tuple[0] in (scope_list[0].lower(), scope_contract(rep_row).lower())
                and (len(primary_scope_tuple) < 4 or not primary_scope_tuple[3]
                     or not direction or direction == primary_scope_tuple[3])
            )
            is_multi_seed = bool(
                any(a['n_obs'] >= 2 for a in arms_out)
                or any(pc.get('n_pairs', 0) >= 2 for pc in paired_comparisons)
                or any(a.get('single_run_reference') for a in arms_out)
            )
            group_key = digest([base_key, strat_val])[:16]

            # Clean internal keys from arm docs.
            clean_arms = [{k: v for k, v in a.items() if not k.startswith('_')} for a in arms_out]

            # Non-budget eval signature for external unbudgeted single-run reference discovery.
            non_budget_axes = []
            for axis in _PRESENTATION_EVAL_AXES:
                if axis[0] in ('training_budget', 'comparison_group'):
                    continue
                non_budget_axes.append((axis[0], _norm_axis_val(field(rep_vw, *axis))))
            non_budget_sig = canonical(non_budget_axes)

            groups_out.append({
                'group_key': group_key,
                'scope': scope_list,
                'eval_contract': contract or None,
                'dataset': dataset or None,
                'split': split or None,
                'metric_name': metric_name,
                'direction': direction or None,
                'repeated_axis': repeated_axis,
                'stratify_axis': stratify_axis,
                'stratify_value': _seed_display(strat_val),
                'conditions': conds,
                'unknown_conditions': unknown_conditions,
                'columns': cols,
                'n_observations': len(ordered_sg),
                'is_multi_seed': is_multi_seed,
                'rows': row_docs,
                'arms': clean_arms,
                'explicit_comparisons': explicit_diffs,
                'unpaired_references': unpaired_references,
                'paired_comparisons': paired_comparisons,
                'candidate_references': candidate_references,
                'reference_issues': reference_issues,
                'has_focus': has_focus,
                'is_active_direction': is_active_dir,
                'is_primary_scope': is_primary,
                '_non_budget_sig': non_budget_sig,
                '_train_budget': train_budget,
                '_comp_group': comp_group,
                '_run_ids': sorted(group_run_ids),
            })

    # Attach read-only external single-run untrained reference pointers across training_budget boundary
    # WITHOUT merging the unbudgeted row into the budgeted group's arms or formal comparisons.
    unbudgeted_single_refs = {}
    for g in groups_out:
        if g['_train_budget'] is not None or g.get('stratify_value') is not None:
            continue
        for a in g['arms']:
            if a['is_reference'] and a['n_obs'] == 1 and a['observations'][0].get('seed') is None:
                unbudgeted_single_refs.setdefault(g['_non_budget_sig'], []).append((g['_comp_group'], a))

    for g in groups_out:
        if g['_train_budget'] is None or g.get('stratify_value') is not None:
            continue
        ext_refs = unbudgeted_single_refs.get(g['_non_budget_sig']) or ()
        for ref_cg, r_arm in ext_refs:
            if ref_cg is not None and g['_comp_group'] is not None and ref_cg != g['_comp_group']:
                continue
            r_val = r_arm.get('value')
            if r_val is None:
                continue
            for c_arm in g['arms']:
                c_val = (c_arm.get('summary') or {}).get('mean') if c_arm.get('summary') else c_arm.get('value')
                if c_val is None:
                    continue
                g['candidate_references'].append({
                    'strength': 'candidate_reference',
                    'linked': False,
                    'external_single_run_reference': True,
                    'ref_training_budget': 'unspecified',
                    'single_run_reference': True,
                    'candidate': c_arm['variant'],
                    'reference': r_arm['variant'],
                    'candidate_value': round(float(c_val), 6),
                    'reference_value': round(float(r_val), 6),
                    'unlinked_diff': round(float(c_val) - float(r_val), 6),
                })

    # Deterministic priority sorting (never depends on input order).
    groups_out.sort(key=lambda g: (
        0 if g['has_focus'] else 1,
        0 if g['is_primary_scope'] else 1,
        0 if g['is_active_direction'] else 1,
        0 if g['paired_comparisons'] else 1,
        0 if g['is_multi_seed'] else 1,
        tuple(str(x or '').lower() for x in g['scope']),
        g['group_key'],
    ))

    # Select whole groups *after* resolving references, conflicts and withdrawals.
    # Filtering ledger rows first would silently turn a contrast into a single arm.
    if focus_only:
        groups_out = [g for g in groups_out if g['has_focus']]
        conflicts = [c for c in conflicts if focus_set.intersection(c['ids'])]
    clean_groups = [{k: v for k, v in g.items() if not k.startswith('_')} for g in groups_out]
    covered_run_ids = sorted({rid for g in groups_out for rid in g['_run_ids']})
    return {
        'total_groups': len(clean_groups),
        'total_valid_observations': sum(g['n_observations'] for g in groups_out),
        'invalid_or_retracted_count': invalid_or_retracted_count,
        'groups': clean_groups,
        'qualitative_observations': sorted(qualitative_obs, key=canonical)[:6],
        'conflicts': conflicts,
        'covered_run_ids': covered_run_ids,
    }


def _render_single_group_block(g, compat_single_seed=True, focus_ids=None,
                               max_rows_per_group=6, max_diffs_per_group=4, max_cols_display=4):
    """Render one presentation group concisely without losing seed/arm identity or caveats."""
    scope_head = [x for x in (g.get('eval_contract') or g.get('dataset') or 'default', g.get('split')) if x]
    conds = list(g.get('conditions') or ())
    all_cols = list(g.get('columns') or ())
    disp_cols = all_cols[:max_cols_display]
    omitted_cols = max(0, len(all_cols) - len(disp_cols))
    focus_set = {str(x).strip() for x in (focus_ids or ()) if str(x).strip()}

    # Backward-compatible 1-line rendering for single-seed / unseeded groups, bounded for wide groups.
    if compat_single_seed and not g.get('is_multi_seed'):
        header = ' | '.join(scope_head + conds)
        all_rows_g = list(g.get('rows') or ())
        ref_targets = {a['variant'] for a in (g.get('arms') or ()) if a.get('is_reference')}
        if len(all_rows_g) > max_rows_per_group:
            m_name = g.get('metric_name') or (disp_cols[0] if disp_cols else '')
            direction = g.get('direction') or 'maximize'
            scored_idx = []
            for idx_r, rd in enumerate(all_rows_g):
                v = (rd.get('metrics') or {}).get(m_name)
                if v is not None:
                    scored_idx.append((v, idx_r))
            best_idx = None
            if scored_idx:
                best_idx = (min if direction == 'minimize' else max)(scored_idx, key=lambda pair: pair[0])[1]
            picked_idx = []
            for idx_r, rd in enumerate(all_rows_g):
                if rd['id'] in focus_set or rd['id'] in ref_targets or idx_r == best_idx:
                    picked_idx.append(idx_r)
            for idx_r in range(len(all_rows_g)):
                if len(picked_idx) >= max_rows_per_group:
                    break
                if idx_r not in picked_idx:
                    picked_idx.append(idx_r)
            picked_set = set(picked_idx[:max_rows_per_group])
            shown_rows = [rd for idx_r, rd in enumerate(all_rows_g) if idx_r in picked_set]
            omitted_rows = len(all_rows_g) - len(shown_rows)
        else:
            shown_rows = all_rows_g
            omitted_rows = 0
        row_strs = []
        for rd in shown_rows:
            vals = rd.get('metrics') or {}
            val_str = ', '.join(
                '%s=%s' % (c, _fmt_num(vals[c])) if vals.get(c) is not None else '%s=?' % c
                for c in disp_cols
            )
            row_strs.append('%s (%s)' % (rd['id'], val_str))
        if omitted_rows > 0:
            row_strs.append('(+%d more rows)' % omitted_rows)
        col_label = ', '.join(disp_cols) + ((' +%d' % omitted_cols) if omitted_cols > 0 else '')
        line = '[%s] cols=(%s): %s' % (header[:120], col_label, ' ; '.join(row_strs))
        exp_diffs = list(g.get('explicit_comparisons') or ())
        if exp_diffs:
            if len(exp_diffs) > max_diffs_per_group:
                exp_diffs_sorted = sorted(
                    exp_diffs,
                    key=lambda s: (0 if any(fid and fid in s for fid in focus_set) else 1, s),
                )
                shown_diffs = exp_diffs_sorted[:max_diffs_per_group]
                line += ' | explicit comparisons: ' + ' ; '.join(shown_diffs) + ' ; (+%d more)' % (len(exp_diffs) - len(shown_diffs))
            else:
                line += ' | explicit comparisons: ' + ' ; '.join(exp_diffs)
        ref_issues = [ri for ri in (g.get('reference_issues') or ()) if ri.get('issue') != 'ambiguous_reference']
        if ref_issues:
            line += ' | ref issues: ' + ' ; '.join('%s->%s (%s)' % (ri['id'], ri['ref'], ri['issue']) for ri in ref_issues[:3])
        return line

    # Rich multi-seed / multi-reference compact block.
    head_parts = list(scope_head)
    m_tag = g.get('metric_name') or ''
    if g.get('direction'):
        m_tag = '%s (%s)' % (m_tag, g['direction'])
    if m_tag:
        head_parts.append(m_tag)
    head_parts.extend(conds)
    if g.get('repeated_axis') and g.get('repeated_axis') != 'seed':
        head_parts.append('axis=%s' % g['repeated_axis'])
    unk = [u for u in (g.get('unknown_conditions') or ()) if u in ('training_budget', 'eval_size')]
    if unk:
        head_parts.append('unknown:' + ','.join(unk))
    col_label = ', '.join(disp_cols) + ((' +%d' % omitted_cols) if omitted_cols > 0 else '')
    lines = ['[%s] cols=(%s)' % (' | '.join(head_parts)[:140], col_label)]
    single = g.get('unpaired_references') or []
    if single:
        lines.append('  unpaired vs single reference (reference seed unknown): ' +
                     ', '.join('%s vs %s %s' % (r['candidate'], r['reference'],
                                                _fmt_signed(r['descriptive_delta']))
                               for r in single[:max_diffs_per_group]))

    # Tier 1: Formal explicit paired summaries.
    all_pcs = list(g.get('paired_comparisons') or ())
    for pc in all_pcs[:max_diffs_per_group]:
        if pc.get('issue'):
            lines.append('  paired %s vs %s: %s (seeds=%s)' % (
                pc['candidate'], pc['reference'], pc['issue'], pc.get('duplicate_seeds')))
            continue
        ps = pc.get('per_seed') or []
        seed_tags = ','.join(str(p['seed']) for p in ps if p.get('seed') is not None)
        per_str = ', '.join('%s@%s' % (_fmt_signed(p['delta']), p['seed']) for p in ps[:6])
        if len(ps) > 6:
            per_str += ', +%d more' % (len(ps) - 6)
        seg = '  paired %s vs %s (%d %s%s): %s mean %s (%s' % (
            pc['candidate'], pc['reference'], pc['n_pairs'],
            (pc.get('repeated_axis') or 'seed') + ('s' if pc['n_pairs'] != 1 else ''),
            (': ' + seed_tags) if seed_tags and len(ps) <= 6 else '',
            g.get('metric_name') or 'metric',
            _fmt_signed(pc['mean_delta']),
            per_str,
        )
        inf = pc.get('max_influence_seed')
        if inf and pc['n_pairs'] >= 2:
            loo_s = 'LOO drop %s->%s' % (inf['seed'], _fmt_signed(inf['mean_without_seed']))
            if 'item_delta' in inf and inf.get('total_item_delta'):
                pct = 100.0 * float(inf['item_delta']) / float(inf['total_item_delta'])
                loo_s += ', seed %s=%d/%d [%.1f%%]' % (inf['seed'], inf['item_delta'], inf['total_item_delta'], pct)
            elif 'share_of_net_delta' in inf:
                loo_s += ', seed %s=%.1f%% of net' % (inf['seed'], 100.0 * inf['share_of_net_delta'])
            seg += '; ' + loo_s
        if pc.get('has_sign_reversal'):
            dc = pc.get('direction_counts') or {}
            seg += '; SIGN REVERSAL (%d better/%d worse)' % (dc.get('better', 0), dc.get('worse', 0))
        if pc.get('secondary_mean_deltas'):
            s_parts = ', '.join('%s %s' % (k, _fmt_signed(v)) for k, v in sorted(pc['secondary_mean_deltas'].items())[:3])
            seg += '; other mean: ' + s_parts
        unm = []
        if pc.get('unmatched_candidate_seeds'):
            unm.append('cand=%s' % pc['unmatched_candidate_seeds'])
        if pc.get('unmatched_reference_seeds'):
            unm.append('ref=%s' % pc['unmatched_reference_seeds'])
        if unm:
            seg += '; unmatched: ' + ', '.join(unm)
        seg += ')'
        lines.append(seg)
    if len(all_pcs) > max_diffs_per_group:
        lines.append('  (+%d more paired comparisons)' % (len(all_pcs) - max_diffs_per_group))

    # Tier 3: Factual arm summaries (all arms bounded cleanly, config-separated, duplicate seeds flagged).
    non_sref_arms = [a for a in (g.get('arms') or ()) if not a.get('single_run_reference')]
    paired_names = {pc['candidate'] for pc in all_pcs} | {pc['reference'] for pc in all_pcs}
    if len(non_sref_arms) > max_rows_per_group:
        non_sref_sorted = sorted(
            non_sref_arms,
            key=lambda a: (
                0 if any(o.get('id') in focus_set for o in (a.get('observations') or ())) else 1,
                0 if a['variant'] in paired_names or a.get('is_reference') else 1,
                -int(a.get('n_obs') or 0),
                a['variant'].casefold(),
            ),
        )
        shown_arms = non_sref_sorted[:max_rows_per_group]
        omitted_arms = len(non_sref_arms) - len(shown_arms)
    else:
        shown_arms = non_sref_arms
        omitted_arms = 0
    arm_strs = []
    for a in shown_arms:
        obs = a.get('observations') or []
        if a.get('issue') == 'duplicate_seed':
            raw_s = ', '.join('%s=%s@%s' % (o['id'], _fmt_num(o['value']), o.get('seed')) for o in obs[:5])
            arm_strs.append('%s [DUPLICATE seed=%s; unaveraged: %s]' % (a['variant'], a.get('duplicate_seeds'), raw_s))
        elif a.get('summary'):
            sm = a['summary']
            per_o = ', '.join('%s:%s' % (o.get('seed'), _fmt_num(o['value'])) for o in obs[:6])
            if len(obs) > 6:
                per_o += ', +%d' % (len(obs) - 6)
            extra = ''
            if a.get('secondary_means'):
                extra = '; ' + ', '.join('%s=%s' % (k, _fmt_num(v)) for k, v in sorted(a['secondary_means'].items())[:3])
            arm_strs.append('%s mean=%s [n=%d: %s%s]' % (a['variant'], _fmt_num(sm['mean']), sm['n'], per_o, extra))
        elif len(obs) == 1:
            o = obs[0]
            vals = o.get('metrics') or {}
            v_str = ', '.join('%s=%s' % (c, _fmt_num(vals[c])) for c in disp_cols if vals.get(c) is not None)
            s_tag = ('@%s' % o['seed']) if o.get('seed') is not None else ''
            arm_strs.append('%s%s (%s)' % (a['variant'], s_tag, v_str))
        else:
            raw_s = ', '.join('%s=%s' % (o['id'], _fmt_num(o['value'])) for o in obs[:4])
            if len(obs) > 4:
                raw_s += ', +%d' % (len(obs) - 4)
            arm_strs.append('%s [%s: %s]' % (a['variant'], a.get('issue') or 'unseeded', raw_s))
    if omitted_arms > 0:
        arm_strs.append('(+%d more arms)' % omitted_arms)
    if arm_strs:
        lines.append('  arms: ' + ' ; '.join(arm_strs))

    # Tier 2: Unlinked candidate / single-run references (explicitly unlinked, NEVER uses ' minus ').
    cref_strs = []
    seen_sref = set()
    for a in g.get('arms') or ():
        if a.get('single_run_reference'):
            seen_sref.add(a['variant'])
            c_diffs = [cr for cr in (g.get('candidate_references') or ()) if cr.get('reference') == a['variant'] and not cr.get('external_single_run_reference')]
            diff_s = ''
            if c_diffs:
                diff_s = ' (' + '; '.join('%s vs ref: %s' % (cr['candidate'], _fmt_signed(cr['unlinked_diff'])) for cr in c_diffs[:3]) + '; unlinked)'
            cref_strs.append('%s=%s [single-run]%s' % (a['variant'], _fmt_num(a['value']), diff_s))
    ext_by_ref = {}
    for cr in g.get('candidate_references') or ():
        if cr.get('external_single_run_reference'):
            ext_by_ref.setdefault((cr['reference'], cr['reference_value']), []).append(cr)
        elif cr['reference'] not in seen_sref:
            cref_strs.append('%s vs unlinked ref %s: %s vs %s (%s; not formally paired)' % (
                cr['candidate'], cr['reference'], _fmt_num(cr['candidate_value']),
                _fmt_num(cr['reference_value']), _fmt_signed(cr['unlinked_diff'])))
    for (rname, rval), crs in sorted(ext_by_ref.items()):
        diff_s = '; '.join('%s vs ref: %s' % (cr['candidate'], _fmt_signed(cr['unlinked_diff'])) for cr in crs[:3])
        cref_strs.append('%s=%s [single-run, train_budget=unspecified] (%s; unlinked)' % (rname, _fmt_num(rval), diff_s))
    if cref_strs:
        lines.append('  candidate ref: ' + ' ; '.join(cref_strs[:4]))

    if g.get('reference_issues'):
        lines.append('  ref issues: ' + ' ; '.join(
            '%s->%s (%s)' % (ri['id'], ri['ref'], ri['issue']) for ri in g['reference_issues'][:4]))
    return '\n'.join(lines)


def render_comparison_view(view, max_groups=4, max_chars=2000,
                           detail_path='work-unit.json#comparison_view',
                           exclude_group_keys=None, compat_single_seed=True,
                           focus_ids=None):
    """Render prioritized groups from comparison_view within budget; never omit silently."""
    if not isinstance(view, dict):
        return [], [], 0
    excluded = set(exclude_group_keys or ())
    groups = [g for g in (view.get('groups') or ()) if g.get('group_key') not in excluded]
    lines = []
    shown_keys = []
    total_chars = 0
    omitted = 0
    conflicts = view.get('conflicts') or ()
    if conflicts:
        examples = ', '.join('%s@%s' % (c['observation_uid'][:48], _fmt_num(c['revision']))
                             for c in conflicts[:3])
        lines.append('Conflicting observation versions excluded from comparisons (%d): %s. Details in %s.'
                     % (len(conflicts), examples, detail_path))
        total_chars = len(lines[0]) + 4
    for idx, g in enumerate(groups):
        if len(shown_keys) >= max_groups:
            omitted = len(groups) - idx
            break
        blk = _render_single_group_block(g, compat_single_seed=compat_single_seed, focus_ids=focus_ids)
        if lines and (total_chars + len(blk) + 4) > max_chars:
            omitted = len(groups) - idx
            break
        lines.append(blk)
        shown_keys.append(g['group_key'])
        total_chars += len(blk) + 4
    if omitted > 0:
        lines.append('(+%d omitted comparison group(s), %d total valid obs; full index in %s)' % (
            omitted, int(view.get('total_valid_observations') or 0), detail_path))
    return lines, shown_keys, omitted


SAMPLE_SCORE_KEYS = (
    'correct', 'is_correct', 'exact_match', 'em', 'acc', 'accuracy',
    'score', 'reward', 'match', 'f1', 'pass', 'passed', 'value',
)


def seed_metric(row, metric_key=None):
    """Read a single named endpoint consistently before compaction and during replay."""
    if not isinstance(row, dict):
        return None, None
    containers = [row] + [row[k] for k in ('metrics', 'summary', 'scores', 'result', 'results')
                          if isinstance(row.get(k), dict)]
    name = metric_key or str(field(row, 'metric_name') or '').strip()
    for key in ((name,) if name else PRIORITY_METRIC_KEYS + SAMPLE_SCORE_KEYS):
        for source in containers:
            if key in source:
                raw = source[key]
                value = float(raw) if isinstance(raw, bool) else metric_float(raw)
                if value is not None:
                    return key, value
    if name:
        return name, primary_value(row) if name == field(row, 'metric_name') else None
    # Reuse the ledger's metric vocabulary. Never treat an arbitrary top-level
    # number such as the sample count, PID or duration as a performance score.
    value, key, _ = extract_observations(row)
    if value is not None:
        return key, value
    for source in containers[1:]:
        for key, raw in source.items():
            if key in _DIAGNOSTIC_KEYS or key in ('n', 'count', 'num_samples', 'n_samples',
                                                 'sample_count', 'step', 'exit_code', 'elapsed_sec'):
                continue
            value = finite(raw)
            if value is not None:
                return str(key), value
    return None, None


def measurement_view(row, extractor=None):
    """Project a ledger observation once, independently of whether its variant was kept.

    A scalar in an arbitrary metrics dictionary is not an endpoint. Prefer the
    declared value, then the existing strategy reader for legacy named scores.
    """
    if not isinstance(row, dict) or pending(row) or invalid(row):
        return None
    view = evaluation_view(row)
    name = str(field(view, 'metric_name') or '').strip()
    value = primary_value(row)
    if value is None:
        v, k, _ = (extractor or extract_observations)(row)
        value = finite(v)
        name = name or str(k or '')
    return dict(name=name, value=value, diagnostic=_is_diagnostic_observation(row),
                dataset=str(field(view, *AXES[0]) or ''), split=str(field(view, 'split') or ''),
                endpoints=metric_values(field(row, 'metrics')))


def target_observations(goal, primary, rows, metrics=(), extractor=None):
    """Return the measured rows that bear on this target, independently of who uses them."""
    primary = str(primary or '').strip().lower()
    goal_words = re.sub(r'[_\W]+', ' ', goal.lower()).strip()
    goal_datasets = _goal_named_datasets(goal)

    def mentioned(name):
        words = re.sub(r'[_\W]+', ' ', name).strip()
        return bool(words and (' ' + words + ' ') in (' ' + goal_words + ' '))

    # With no configured primary, use an explicitly named goal when available.
    # Other measurements stay in the ledger, including useful auxiliary results.
    generic = ('', 'metric', 'score', 'value', 'primary_metric', 'val_score')
    has_target = primary not in generic or any(mentioned(k) for k in PRIORITY_METRIC_KEYS if k not in generic)

    def relevant(name):
        text = str(name or '').strip().lower()
        if primary not in generic and re.sub(r'[_\W]+', ' ', text) == re.sub(r'[_\W]+', ' ', primary):
            return True
        return mentioned(text) or (text == 'acc' and mentioned('accuracy'))

    def relevant_scope(row):
        view = evaluation_view(row)
        split = str(field(view, 'split') or '').lower()
        held = re.search(r'\b(?:held out|heldout|test|validation|dev)\b|留出集|测试集', goal_words)
        real = re.search(r'\breal(?: world)?\b|真实', goal_words)
        if held and split in ('train', 'training'):
            return False
        if real and not (_CONTROLLED_SOURCE.search(goal_words) or re.search(r'controlled|受控', goal_words)):
            if controlled_source(row):
                return False
        if goal_datasets:
            row_ds_raw = str(field(view, 'dataset', 'benchmark', 'dataset_id', 'eval_dataset') or '').strip()
            if row_ds_raw and row_ds_raw.lower() not in ('default', 'unknown', 'unspecified'):
                matched_ds = any(_dataset_matches_goal(row_ds_raw, gd) for gd in goal_datasets)
                if not matched_ds:
                    return False
        return True

    reports = metrics if isinstance(metrics, list) else [metrics]
    named_hit = any(isinstance(item, dict) and not _is_diagnostic_observation(item)
        and not invalid(item) and not pending(item) and relevant_scope(item)
        and any(relevant(k) for k, v in metric_values(item)) for item in reports)

    def addresses_target(r, obs):
        if not obs or obs['diagnostic'] or not relevant_scope(r):
            return False
        if any(relevant(k) for k, v in obs['endpoints']):
            return True
        if has_target and obs['name'].lower() not in generic and not relevant(obs['name']):
            return False
        # No untyped counters or time fields earn automatic credit. A named
        # measurement, including a negative one, can still answer the question.
        return obs['value'] is not None or bool(obs['name'] and field(r, 'paired_ci'))

    matched = []
    diagnostic = False
    for row in rows:
        obs = measurement_view(row, extractor)
        if addresses_target(row, obs):
            matched.append(row)
        if obs and obs['diagnostic']:
            diagnostic = True
    return matched, diagnostic, named_hit


def project_progress(prev, goal, metric_name, rows, metrics, work, launched,
                     local_change, implementation, current_turn, extractor=None):
    """Track answers to the parent question separately from work or diagnosis."""
    prior = obj(prev.get('project_progress'))
    # None means the strategy reader did not run. An explicit empty metric
    # means this project has several endpoints and no single primary.
    primary = str((prior.get('metric_name') if metric_name is None else metric_name) or '').strip().lower()
    values = metric_values(metrics)
    token = digest(values)[:16] if values else ''
    new_values = bool(token and token not in (prior.get('value_keys') or []))
    matched, diag_rows, named_hit = target_observations(goal, primary, rows, metrics, extractor)
    changed = bool(matched or (not rows and new_values and named_hit))
    idle_work = bool(work and (not launched or rows or values))
    streak = int(prior.get('work_since_target') or 0)
    side = int(prior.get('ancillary_turns') or 0)
    if changed:
        streak, side = 0, 0
    elif idle_work:
        streak += 1
        if values or rows or local_change or not implementation:
            side += 1
    if changed:
        progress_kind = 'target_measurement'
    elif diag_rows:
        progress_kind = 'diagnostic_observation'
    elif implementation or launched:
        progress_kind = 'implementation_or_launch'
    elif local_change:
        progress_kind = 'local_artifact'
    else:
        progress_kind = 'none'
    return {'goal': str(goal)[:240], 'metric_name': primary,
            'work_since_target': streak, 'ancillary_turns': side,
            'last_target_turn': current_turn if changed else prior.get('last_target_turn'),
            'last_diagnostic_turn': current_turn if diag_rows else prior.get('last_diagnostic_turn'),
            'progress_kind': progress_kind,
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
