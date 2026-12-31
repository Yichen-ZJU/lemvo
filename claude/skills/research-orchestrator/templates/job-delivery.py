"""Local execution facts and owner-only delivery of verified observations.

No project code, CLI for staging, model calls or new grants. A producer's
files alone never authorize a commit. The original owner retains its seals.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import socket
import stat
import tempfile

import sys
if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc

_PYTHON = re.compile(r'python(?:[23](?:\.\d+)?)?(?:\.exe)?', re.I)
_PATH = re.compile(r'/[\w ./+@-]{1,380}')
_SCRIPT = re.compile(r'[\w.-]{1,90}\.py')


def producer_context(proc_root, before, stage, identity):
    """Snapshot the producer, never the controller, wrapper children or environment."""
    pid = before.get('pid')
    if not pid or not before.get('start'):
        return None  # Legacy identity providers may only supply start ticks.
    base = Path(proc_root) / str(pid)
    info = dict(host=socket.gethostname(), stage=stage or 'producer', source='proc',
                pid=pid, pid_start=before['start'])
    try:
        exe = os.readlink(str(base / 'exe'))
        cwd = os.readlink(str(base / 'cwd'))
        info.update(executable=exe)
        if _PATH.fullmatch(cwd):
            info['cwd'] = cwd
        if _PYTHON.fullmatch(os.path.basename(exe)):
            # sys.executable may be a venv symlink. Preserve argv[0] only if
            # the complete, absolute invocation still names the observed binary.
            with (base / 'cmdline').open('rb') as stream:
                first, sep, _ = stream.read(4096).partition(b'\0')
            entry = os.fsdecode(first)
            if (sep and _PATH.fullmatch(entry) and _PYTHON.fullmatch(os.path.basename(entry))
                    and os.path.samefile(entry, str(base / 'exe'))):
                info['interpreter'] = entry
        if os.readlink(str(base / 'exe')) != exe:
            return None
    except (OSError, ValueError):
        # A missing cmdline or a restricted /proc is normal on some hosts.
        if not info.get('executable'):
            return None
    after = identity(pid)
    if (not after or after.get('state') in ('Z', 'X')
            or any(after.get(k) != before.get(k) for k in ('pid', 'start', 'uid'))):
        return None
    return info


def _tokens(command):
    if not isinstance(command, str) or len(command) > 8192:
        return []
    try:
        args = shlex.split(command)
        if (len(args) == 3 and os.path.basename(args[0]) in ('bash', 'sh', 'zsh')
                and args[1] in ('-c', '-lc')):
            command = args[2]
            args = shlex.split(command)
        if any(c in command for c in "\n\r;|&<>$" + chr(96)):
            return []
        return args
    except ValueError:
        return []


def _shape(item):
    """Only names, never CLI flags with values or fragments from inline code."""
    tool = str(item.get('tool_name') or 'tool')
    if tool != 'Bash':
        return tool if re.fullmatch(r'[\w.-]{1,40}', tool) else 'tool'
    args = _tokens(_obj(item.get('tool_input')).get('command'))
    if not args or not re.fullmatch(r'[\w.+-]{1,48}', os.path.basename(args[0])):
        return tool
    tool += ' ' + os.path.basename(args[0])
    if (len(args) > 1 and not args[1].startswith('-')
            and re.fullmatch(r'[\w.-]+\.(?:py|sh)', os.path.basename(args[1]))):
        tool += ' ' + os.path.basename(args[1])
    return tool[:100]


def _outcome(args, text, rc):
    if not args or not _PYTHON.fullmatch(os.path.basename(args[0])):
        return None
    entry = args[0]
    name = next((a for a in args[1:] if a not in ('-u', '-B', '-I', '-O')), '')
    script = os.path.basename(name)
    if not _SCRIPT.fullmatch(script):
        return None
    # Relative calls can reconcile each other within one trace. Keep directories
    # distinct and never promote that match to a cross-turn environment hint.
    identity = hashlib.sha256(str(PurePosixPath(name)).encode('utf8')).hexdigest()
    if type(rc) is not int:
        return None
    if rc == 0:
        return dict(script=script, script_id=identity,
                    interpreter=entry if name.startswith('/') and _PATH.fullmatch(entry) else None,
                    outcome='previous_success')
    # Identify errors from a tool result paired with its call, never from
    # previous text or a model's explanation. A denial is handled separately.
    if re.search(r'(?m)(?:^|: )' + re.escape(entry) + r': (?:command )?not found\s*$', text):
        reason = 'command_not_found'
    elif re.search(r'(?m)(?:^|: )' + re.escape(entry) + r': No such file or directory\s*$', text):
        reason = 'interpreter_unavailable'
    elif "can't open file" in text and 'No such file' in text:
        reason = 'script_missing'
    elif 'ModuleNotFoundError:' in text:
        reason = 'dependency_missing'
    elif 'Traceback (most recent call last):' in text:
        reason = 'script_failed'
    elif re.search(r'(?i)permission denied|access is denied', text):
        reason = 'access_error'
    else:
        reason = 'unknown_failure'
    return dict(script=script, script_id=identity, outcome=reason)


def _obj(value):
    return value if isinstance(value, dict) else {}


def _rows(log):
    if log.is_file() and not log.is_symlink():
        with log.open('rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 524288))
            for line in f:
                try:
                    yield _obj(json.loads(line))
                except (ValueError, RecursionError):
                    continue


def tool_facts(log):
    """Bounded Claude and Codex trace projection. No raw text survives."""
    pending, denied, results = {}, [], {}
    for row in _rows(log):
        kind = row.get('type')
        if kind == 'result':
            for item in row['permission_denials'] if isinstance(row.get('permission_denials'), list) else ():
                denied.append(_shape(_obj(item)))
                key = _obj(item).get('tool_use_id')
                if isinstance(key, str):
                    results.pop(key, None)
        if kind == 'item.completed':
            item = _obj(row.get('item'))
            if item.get('type') == 'command_execution':
                results[len(results)] = _outcome(
                    _tokens(item.get('command')), str(item.get('aggregated_output') or ''), item.get('exit_code'))
        content = _obj(row.get('message')).get('content')
        if not isinstance(content, list):
            continue
        for block in content:
            block = _obj(block)
            if kind == 'assistant' and block.get('type') == 'tool_use' and block.get('name') == 'Bash':
                if isinstance(block.get('id'), str):
                    pending[block['id']] = _tokens(_obj(block.get('input')).get('command'))
            if kind != 'user' or block.get('type') != 'tool_result':
                continue
            key = block.get('tool_use_id')
            if isinstance(key, str) and key in pending:
                # Claude omits the flag on success. Malformed flags are unknown.
                flag = block.get('is_error', False)
                rc = int(flag) if type(flag) is bool else None
                body = block.get('content')
                if isinstance(body, list):
                    body = '\n'.join(str(_obj(t).get('text') or '') for t in body)
                results[key] = _outcome(pending.pop(key), str(body or ''), rc)
    facts = dict(reported_denials=len(denied), denied_tool_shapes=sorted(set(denied))[:12])
    latest = {}
    for item in results.values():
        if item:
            key = item['script_id']
            if item['outcome'] == 'previous_success':
                latest = {k: v for k, v in latest.items() if k[0] != key}
            if item.get('interpreter') or item['outcome'] != 'previous_success':
                latest[key, item['outcome']] = item
    if latest:
        facts.update(host=socket.gethostname(), calls=list(latest.values())[-12:])
    return facts


def problems(facts):
    """Names and failure classes only, including for Supervisor packets."""
    return [dict(script=r['script'], outcome=r['outcome']) for r in facts.get('calls', ())
            if r['outcome'] != 'previous_success'][-5:]


def _previous(last, load):
    key = _obj(last).get('turn_id')
    if not isinstance(key, str) or not re.fullmatch(r'[\w.-]+', key) or key in ('.', '..'):
        return {}
    td = Path('turns') / key
    path = td / 'execution-observations.json'
    if (td.parent.is_symlink() or td.is_symlink() or path.is_symlink()
            or not path.is_file() or path.stat().st_size > 65536):
        return {}
    facts = _obj(load(path, {}))
    if facts.get('turn_id') == key and facts.get('host') == socket.gethostname():
        return facts
    return {}


def record_turn(td, last, load, atomic):
    """One local file per relevant accepted turn. History cannot grant permission."""
    facts = tool_facts(td / 'engine-stdout.jsonl')
    prior = _previous(last, load)
    history = {}
    for item in list(prior.get('history') or []) + list(facts.get('calls') or []):
        row = _obj(item)
        if row.get('outcome') == 'previous_success' and isinstance(row.get('script_id'), str):
            key = row['script_id']
            history.pop(key, None)
            history[key] = {k: row[k] for k in ('script_id', 'interpreter', 'outcome')}
    if history or facts.get('calls') or facts['reported_denials']:
        facts.update(turn_id=td.name, host=socket.gethostname(), history=list(history.values())[-12:])
        atomic(td / 'execution-observations.json', facts)


def handoff(contexts, last, load):
    facts = _previous(last, load)
    notes = []
    for job, c in contexts:
        if c.get('source') != 'proc' or c.get('host') != socket.gethostname():
            continue
        if (str(job.get('pid')) != str(c.get('pid')) or not job.get('pid_start')
                or str(job['pid_start']) != str(c.get('pid_start'))):
            continue
        field = 'interpreter' if c.get('interpreter') else 'observed_binary_only'
        entry = c.get('interpreter') or c.get('executable') or ''
        stage = c.get('stage') or 'producer'
        if (not _PATH.fullmatch(entry) or not _PYTHON.fullmatch(os.path.basename(entry))
                or not re.fullmatch(r'[\w.-]{1,48}', stage)):
            continue
        note = dict(stage=stage, pid=c['pid'], pid_start=c['pid_start'])
        note[field] = entry
        for key in ('job_id', 'run_id', 'attempt_uid'):
            if job.get(key):
                note[key] = str(job[key])[:96]
        if isinstance(c.get('cwd'), str) and _PATH.fullmatch(c['cwd']):
            note['cwd'] = c['cwd']
        if note not in notes:
            notes.append(note)
    previous = {r['script_id']: r for r in facts.get('history') or []}
    issues = problems(facts)
    # Only a direct command for this exact absolute script can match. A
    # successful old invocation is a clue, never an instruction to retry.
    for row in facts.get('calls') or []:
        hit = previous.get(row.get('script_id'))
        if hit and row['outcome'] in ('command_not_found', 'interpreter_unavailable', 'dependency_missing'):
            entry = hit.get('interpreter') or ''
            if _PATH.fullmatch(entry) and _PYTHON.fullmatch(os.path.basename(entry)):
                issues.append(dict(script=row['script'], historical_interpreter=entry))
    data = {}
    if issues:
        data['previous_tool_results'] = issues
    if facts.get('reported_denials'):
        data['previous_tool_denials'] = facts['reported_denials']
    if notes:
        data['observed_producers'] = notes
    return data


# Verified snapshots only. No CLI accepts a producer-provided command or grant.
_ID = ('project_uid', 'run_uid', 'attempt_uid', 'run_id', 'job_id')
_POINT = ('project_uid', 'attempt_uid', 'exp_id', 'arm_id', 'checkpoint',
          'metric_name', 'eval_contract', 'split', 'seed')
_UID = re.compile(r'[0-9a-f]{64}')
_LIMIT = 16 * 1024 * 1024


def candidate_only(row):
    if isinstance(row, list):
        return any(map(candidate_only, row))
    if not isinstance(row, dict):
        return False
    if (row.get('ledger_committed') is False or row.get('status') == 'pending_commit'
            or row.get('state') == 'pending_commit' or 'delivery_candidate' in row):
        return True
    return any(candidate_only(row[k]) for k in (
        'result', 'metrics', 'measurement', 'milestone', 'payload',
        'observations', 'summary', 'batch', 'delivery') if k in row)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      allow_nan=False, separators=(',', ':')).encode('utf-8')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _check(path, directory=False):
    s = path.lstat()
    if (getattr(s, 'st_file_attributes', 0) & 0x400 or
            not (stat.S_ISDIR if directory else stat.S_ISREG)(s.st_mode)):
        raise ValueError('unsafe delivery path')
    return s


def _folder(base, *parts, create=False):
    for name in parts:
        base = base / name
        if create:
            base.mkdir(mode=0o700, exist_ok=True)
        _check(base, True)
    return base


def _read(path):
    before = _check(path)
    fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as f:
        if not os.path.samestat(before, os.fstat(fd)) or before.st_size > _LIMIT:
            raise ValueError('invalid delivery input')
        data = f.read(_LIMIT + 1)
    after = _check(path)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or len(data) != before.st_size or len(data) != after.st_size):
        raise ValueError('delivery input changed')
    return data


def _sync(directory):
    if os.name == 'posix':
        fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _install(path, data, ready=None):
    """Exclusive, same-volume publish. Never overwrite the first writer."""
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.delivery-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if ready:
            ready()
        try:
            if os.name == 'nt':
                os.rename(tmp, str(path))  # Windows rename never replaces an existing file.
                tmp = None
            else:
                os.link(tmp, str(path))
        except FileExistsError:
            if _read(path) != data:
                raise ValueError('conflicting delivery content')
        _sync(path.parent)
    finally:
        if tmp is not None:
            os.unlink(tmp)


def _vault(root, create=False):
    # A copied project cannot self-certify by shipping its own checksums.
    home = Path.home().resolve()
    if root == home or root in home.parents:
        raise ValueError('delivery trust store must be outside the project')
    project = json.loads(_read(root/'.lemvo-project-id.json')).get('project_uid')
    if not project:
        raise ValueError('missing project identity')
    key = _sha(_encode([str(root), project, socket.gethostname()]))[:32]
    return _folder(home, '.lemvo', 'b', key, create=create), project


def _scope(root):
    return _lc.authorization_semantic_sha(root, delivery=True)


def _manifest(root, uid):
    if not isinstance(uid, str) or not _UID.fullmatch(uid):
        raise ValueError('invalid delivery uid')
    vault, project = _vault(root)
    doc = json.loads(_read(vault/(uid+'.json')))
    if doc['job']['project_uid'] != project or _sha(_encode(doc['binding'])) != uid:
        raise ValueError('incorrect delivery identity')
    return vault, doc


def _batch(root, uid, vault, doc):
    path = _folder(root, 'logs', 'batches')/(uid+'.jsonl')
    seal = _read(vault/(uid+'.committed'))
    data = _read(path)
    if seal != _encode(doc) or _sha(data) != _published_digest(vault, uid, doc):
        raise ValueError('unverified batch')
    return path, data


def _sources(root):
    root = Path(root).resolve()
    try:
        paths = sorted(_folder(root, 'logs', 'batches').glob('*.jsonl'))
    except (ValueError, OSError):
        return
    for path in paths:
        try:
            vault, doc = _manifest(root, path.stem)
            path, data = _batch(root, path.stem, vault, doc)
            st = _check(path)
            yield path, data, (path.name, st.st_mtime_ns, st.st_size, _sha(data))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue


def committed_batches(root):
    return [p for p, _, _ in _sources(root)]


def batch_stamp(root):
    return tuple(stamp for _, _, stamp in _sources(root))


def committed_rows(root):
    return [dict(json.loads(line), _source='logs/batches/'+p.name)
            for p, data, _ in _sources(root) for line in data.splitlines()]


def process_binding_complete(row):
    """Post-exit callbacks can omit process coordinates. A partial pair is invalid."""
    return ((row.get('pid') is None and row.get('pid_start') is None)
            or bool(row.get('pid') and row.get('pid_start')))


def _binding(root, job, verifier, input_version):
    vault, project = _vault(root, create=True)
    if (not verifier or not process_binding_complete(job) or not all(job.get(k) for k in _ID)
            or job['project_uid'] != project or job.get('producer_alive')
            or job.get('exit_code', 0) != 0):
        raise ValueError('incomplete delivery binding')
    fields = _ID + _lc.JOB_ROUTING_KEYS + ('attempt_id', 'arm_id', 'name', 'pid', 'pid_start')
    source = {k: job[k] for k in fields if job.get(k) is not None}
    spec = dict(source=[job[k] for k in _ID], verifier=verifier, kind='measurements',
                input_version=input_version or job.get('input_version') or job['attempt_uid'])
    return vault, source, spec


def _observations(source, uid, rows, expected):
    items = {}
    for raw in rows:
        if (not isinstance(raw, dict) or not raw.get('exp_id') or candidate_only(raw)
                or raw.get('status') not in ('complete', 'completed', 'succeeded', 'retracted')
                or any(k in raw for k in ('batch_uid', 'delivery_uid', '_source', 'ledger_committed'))):
            raise ValueError('unverified observation')
        row = dict(raw, delivery_uid=uid, batch_uid=uid, ledger_committed=True)
        for k in _ID + ('arm_id', 'attempt_id'):
            if k in source and row.setdefault(k, source[k]) != source[k]:
                raise ValueError('attempt mismatch')
        oid = row.setdefault('observation_uid', _sha(_encode([row.get(k) for k in _POINT]))[:32])
        rev = row.setdefault('revision', 0)
        if (not isinstance(oid, str) or not oid or oid in items or type(rev) is not int or rev < 0):
            raise ValueError('ambiguous observation identity')
        items[oid] = row
    if expected is not None and sorted(expected) != sorted(r['exp_id'] for r in items.values()):
        raise ValueError('incomplete batch coverage')
    data = b''.join(_encode(items[k])+b'\n' for k in sorted(items))
    candidate = b''.join(_encode(dict(items[k], ledger_committed=False))+b'\n' for k in sorted(items))
    if not data or len(candidate) > _LIMIT:
        raise ValueError('empty or oversize delivery')
    return data, candidate


def stage(root, job, rows, verifier, input_version=None, expected=None):
    """Trusted adapter API. Bind a checked snapshot from a finished attempt."""
    root = Path(root).resolve()
    if not rows:
        raise ValueError('incomplete delivery binding')
    vault, source, spec = _binding(root, job, verifier, input_version)
    uid = _sha(_encode(spec))
    data, candidate = _observations(source, uid, rows, expected)
    doc = dict(job=source, binding=spec, sha=_sha(data), candidate_sha=_sha(candidate), scope=_scope(root))
    return _enqueue(root, vault, uid, doc, candidate)


def _enqueue(root, vault, uid, doc, candidate):
    pending = _folder(root, '.lemvo-delivery', create=True)
    _install(vault/(uid+'.json'), _encode(doc))
    _install(pending/(uid+'.pending'), candidate)
    return uid


def _result_path(root, name):
    """Only explicit project output files. Never discover files or load project code."""
    if (not isinstance(name, str) or len(name) > 512 or not name.startswith('results/')
            or not name.endswith('.json') or any(
                not re.fullmatch(r'[\w-][\w.-]*', part) or part.endswith('.')
                or os.name == 'nt' and (os.path.isreserved(part) if hasattr(os.path, 'isreserved')
                                        else Path(part).is_reserved())
                for part in name.split('/'))):
        raise ValueError('invalid shard path')
    return root / name


def queue_paired(root, job, shards, *, scope, allow, expected_ids, exp_id,
                 eval_contract, split, metric_name, direction='maximize', verification=None):
    """Trusted post-exit adapter, not a CLI or a reader of self-authorizing files.

    The authorized launcher supplies its original scope, independently planned
    sample IDs, finished attempt identity, and exact output path -> SHA256 map.
    Optional verification comes from the same approved execution, never an
    owner-spawned command. Add the returned delivery_uid to that registration.
    No GPU, model or owner acknowledgement is needed at this handoff.
    """
    root = Path(root).resolve()
    if not allow() or not scope or _scope(root) != scope:
        raise PermissionError('paired delivery outside launch scope')
    if (job.get('producer_alive') is not False or type(job.get('exit_code')) is not int
            or job['exit_code'] or job.get('resume_attempt_uid')
            or job.get('pid') and _lc.pid_alive(job['pid'], job.get('pid_start'))):
        raise ValueError('paired producer not successfully finished')
    if (not isinstance(shards, dict) or not 0 < len(shards) <= 128
            or not all(isinstance(d, str) and _UID.fullmatch(d) for d in shards.values())
            or len(set(shards.values())) != len(shards)):
        raise ValueError('invalid shard bindings')
    for name in shards:
        _result_path(root, name)
    if (not isinstance(expected_ids, (list, tuple)) or not 0 < len(expected_ids) <= 10000
            or not all(isinstance(s, str) and 0 < len(s) <= 256 and s.strip() == s
                       for s in expected_ids) or len(set(expected_ids)) != len(expected_ids)):
        raise ValueError('invalid expected coverage')
    measurement = dict(exp_id=exp_id, eval_contract=eval_contract, split=split,
                       metric_name=metric_name, direction=direction)
    if (not all(isinstance(s, str) and s.strip() and len(s) <= 256
                for s in list(measurement.values()) + [job.get('input_version')])
            or direction not in ('maximize', 'minimize')):
        raise ValueError('missing paired measurement scope')
    if verification is not None:
        # Acceptance requires a receipt supplied by the trusted launch adapter.
        # Do not copy any other project output, script, arguments or credentials.
        if (not isinstance(verification, dict) or verification.get('status') != 'verified'
                or candidate_only(verification) or verification.get('retracted')
                or not isinstance(verification.get('verifier'), str)
                or not verification['verifier'].strip() or len(verification['verifier']) > 256
                or any(verification.get(k) != job.get(k) for k in _ID + ('input_version',))
                or verification.get('shards') != shards
                or type(verification.get('n_paired')) is not int
                or not all(type(verification.get(k)) in (int, float)
                           for k in ('cand_mean', 'base_mean', 'delta'))):
            raise ValueError('unbound project verification')
        verification = {k: verification[k] for k in ('verifier', 'n_paired', 'cand_mean', 'base_mean', 'delta')}
    vault, source, spec = _binding(root, job, 'paired-v1', job['input_version'])
    # The expected IDs themselves need not be persisted.
    spec.update(kind='paired', measurement=measurement, shards=shards, verification=verification,
                coverage=_sha(_encode(sorted(expected_ids))), count=len(expected_ids))
    uid = _sha(_encode(spec))
    if job.get('delivery_uid', uid) != uid:
        raise ValueError('different delivery already bound')
    # A rotated registry cannot re-bind an existing attempt to different files.
    attempt = _sha(_encode([job['project_uid'], job['run_uid'], job['attempt_uid'], job.get('arm_id')]))
    _install(vault/(attempt+'.paired-attempt'), uid.encode('ascii'))
    marker = _encode(dict(delivery_candidate=uid, ledger_committed=False))
    doc = dict(job=source, binding=spec, scope=scope, candidate_sha=_sha(marker))
    return _enqueue(root, vault, uid, doc, marker)


def _unique_fields(entries):
    obj = dict(entries)
    if len(obj) != len(entries):
        raise ValueError('duplicate JSON fields')
    return obj


def _paired_observation(root, doc):
    spec = doc['binding']
    if spec['verifier'] != 'paired-v1':
        raise ValueError('unknown paired adapter')
    pairs = {}
    remaining = _LIMIT
    for name, digest in sorted(spec['shards'].items()):
        path = _result_path(root, name)
        _folder(root, *path.relative_to(root).parts[:-1])
        st = _check(path)
        remaining -= st.st_size
        if remaining < 0 or st.st_nlink != 1 or path.resolve() != path:
            raise ValueError('unsafe paired input')
        raw = _read(path)
        if len(raw) != st.st_size or _sha(raw) != digest:
            raise ValueError('paired input changed')
        shard = json.loads(raw, object_pairs_hook=_unique_fields)
        if (not isinstance(shard, dict) or shard.get('status') != 'completed'
                or _lc.classify_marker_json(shard) != 'succeeded'
                or shard.get('state', 'completed') != 'completed'
                or candidate_only(shard) or shard.get('retracted')
                or any(shard.get(k) != doc['job'][k] for k in _ID)
                or shard.get('input_version') != spec['input_version']
                or not isinstance(shard.get('pairs'), list) or not shard['pairs']):
            raise ValueError('wrong or unfinished paired input')
        for item in shard['pairs']:
            if (not isinstance(item, dict) or set(item) != {'id', 'candidate', 'baseline'}
                    or not isinstance(item['id'], str) or item['id'] in pairs
                    or len(pairs) >= spec['count']
                    or not all(type(item[k]) in (int, float) and -1e15 < item[k] < 1e15
                               for k in ('candidate', 'baseline'))):
                raise ValueError('invalid paired observation')
            pairs[item['id']] = item
    ids = sorted(pairs)
    if len(ids) != spec['count'] or _sha(_encode(ids)) != spec['coverage']:
        raise ValueError('incorrect paired coverage')
    brief = _lc.load_sibling(__file__, 'research-brief.py')
    def arm(side):
        return [{'id': k, 'score': pairs[k][side]} for k in ids]
    stats = brief._paired_rows(arm('candidate'), arm('baseline'), 'score', 'id')
    if stats.get('n_paired') != len(ids):
        raise ValueError('incomplete paired comparison')
    check = spec['verification']
    if check is not None and any(stats[k] != check[k] for k in ('n_paired', 'cand_mean', 'base_mean', 'delta')):
        raise ValueError('project verification disagrees with paired results')
    # No raw samples or per-sample IDs on the scientific ledger.
    summary = {k: stats[k] for k in ('n_paired', 'paired_std', 'paired_se', 'bootstrap_ci95',
                                      'bootstrap_resamples')}
    if 'mcnemar' in stats:
        summary['mcnemar'] = {k: v for k, v in stats['mcnemar'].items() if not k.endswith('_ids')}
    if check:
        summary['project_verifier'] = check['verifier']
    return dict(spec['measurement'], status='completed', metric=stats['cand_mean'],
                baseline_metric=stats['base_mean'], delta=stats['delta'], n=len(ids),
                input_version=spec['input_version'], paired_statistics=summary)


def _published_digest(vault, uid, doc):
    if doc['binding']['kind'] == 'paired':
        return _sha(_read(vault/(uid+'.verified')))
    return doc['sha']


def _matches(job, source):
    return (all(job.get(k) == source[k] for k in _ID)
            and all(job.get(k) == source.get(k) for k in ('pid', 'pid_start', 'attempt_id', 'arm_id')))


def registration_conflicts(entry, source):
    """Mutable labels cannot reassign a launch. Explicit sibling arms can coexist."""
    if entry.get('job_id') == source['job_id']:
        return True
    return (entry.get('attempt_uid') == source['attempt_uid']
            and not (entry.get('arm_id') and source.get('arm_id')
                     and entry['arm_id'] != source['arm_id']))


def _current(root, doc, uid, allow):
    if not allow() or _scope(root) != doc['scope']:
        raise PermissionError('delivery on hold')
    # Rotation is normal. A newer attempt of the same job is not the parent.
    registry = root/'.lemvo-jobs.json'
    if not os.path.lexists(str(registry)):
        return
    jobs = json.loads(_read(registry))
    source = doc['job']
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        raise PermissionError('unreadable job registry')
    for j in jobs:
        if j.get('delivery_uid') == uid or registration_conflicts(j, source):
            if (not _matches(j, source) or j.get('delivery_uid') != uid or j.get('resume_attempt_uid')
                    or j.get('input_version', doc['binding']['input_version']) != doc['binding']['input_version']):
                raise PermissionError('delivery parent changed')


def _check_revisions(root, data):
    rows = [json.loads(line) for line in data.splitlines()]
    points = {r['observation_uid']: r for r in rows}
    def check(old):
        if not isinstance(old, dict) or candidate_only(old):
            return
        new = points.get(old.get('observation_uid'))
        if new and (any(old.get(k) != new.get(k) for k in _POINT)
                    or int(old.get('revision') or 0) >= new['revision']):
            raise ValueError('conflicting observation')
    for row in committed_rows(root):
        check(row)
    log = root/'logs'/'experiments.jsonl'
    if os.path.lexists(str(log)):
        _check(log)
        with log.open(encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    check(json.loads(line))


def publish_batch(root, uid, allow):
    """Stage and final content must agree. Lock with legacy record() writers."""
    root = Path(root).resolve()
    vault, doc = _manifest(root, uid)
    logs = _folder(root, 'logs', create=True)
    lock = logs/'.experiments.jsonl.lock'
    if os.path.lexists(str(lock)):
        _check(lock)
    with _lc.locked_file(lock):
        if (vault/(uid+'.failed')).exists():
            raise ValueError('previously rejected batch')
        if (vault/(uid+'.committed')).exists():
            return _batch(root, uid, vault, doc)[0]
        _current(root, doc, uid, allow)
        path = _folder(logs, 'batches', create=True)/(uid+'.jsonl')
        candidate = _read(_folder(root, '.lemvo-delivery')/(uid+'.pending'))
        if _sha(candidate) != doc['candidate_sha']:
            raise ValueError('candidate changed')
        if doc['binding']['kind'] == 'paired':
            data = _read(vault/(uid+'.verified'))
        else:
            data = b''.join(_encode(dict(json.loads(line), ledger_committed=True))+b'\n'
                            for line in candidate.splitlines())
        if _sha(data) != _published_digest(vault, uid, doc):
            raise ValueError('candidate digest mismatch')
        _check_revisions(root, data)
        _install(path, data, lambda: _current(root, doc, uid, allow))
        # After a crash between link and seal, an identical link is reusable.
        # No reader can see an unsealed measurement or a different payload.
        if _sha(_read(path)) != _published_digest(vault, uid, doc):
            raise ValueError('published content changed')
        _install(vault/(uid+'.committed'), _encode(doc))
        return path


def published_terminal(root, job):
    """Read-only. Reconstruct a terminal even if the queue rotated or was ACKed."""
    try:
        root = Path(root).resolve()
        uid = job['delivery_uid']
        vault, doc = _manifest(root, uid)
        if not _matches(job, doc['job']):
            return None
        row = dict(doc['job'], delivery_uid=uid, expected_delivery='measurements')
        if (vault/(uid+'.failed')).exists():
            if _read(vault/(uid+'.failed')) == _encode(doc):
                return dict(row, status='failed', delivery_error='invalid_delivery')
            return None
        _batch(root, uid, vault, doc)
        return dict(row, status='succeeded', batch_uid=uid, exit_code=0, ledger_committed=True)
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        return None


def verified_terminal(root, row):
    actual = published_terminal(root, row)
    return bool(actual and not candidate_only(row) and not any(
                row.get(k) is not None for k in ('result', 'metrics', 'milestones', 'result_file'))
                and all(row.get(k) == actual.get(k)
                for k in ('status', 'batch_uid', 'delivery_error', 'exit_code')))


def _ready(root, native):
    mode = root/'.lemvo-mode'
    if mode.exists():
        if _read(mode).strip() != b'unattended':
            return False
    elif not native:
        return False
    if any((root/n).exists() for n in ('.lemvo-paused', '.autoloop-turn-active',
                                       '.lemvo-advance-request', '.runtime-events/STOP')):
        return False
    wait = _lc.load_json(root/'.lemvo-wait-state.json', {})
    return (isinstance(wait, dict) and wait.get('kind') not in ('human', 'hard')
            and _lc.contract_gate_state(root, check_pause_files=True)[0] == 'ready'
            and not _lc.has_pending_steer(root) and not _lc.budget_exhausted(root))


def awaiting_delivery(root):
    """Only a bound unfinished delivery can keep a rotated registration waiting."""
    root = Path(root).resolve()
    if not (root/'.lemvo-delivery').is_dir():
        return False
    try:
        pending = _folder(root, '.lemvo-delivery')
        for path in pending.glob('*.pending'):
            try:
                # A seal records a verdict, not the delivery of its receipt.
                # Only the owner clears this marker after idempotent publication.
                _manifest(root, path.stem)
                return True
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                continue
    except (OSError, ValueError):
        pass
    return False


def drain(root, allow, native=False):
    """Called under the execution owner lock, never by an observer or producer."""
    root = Path(root).resolve()
    if not (root/'.lemvo-delivery').is_dir():
        return 0
    def permitted():
        return allow() and _ready(root, native)
    try:
        candidates = sorted(_folder(root, '.lemvo-delivery').glob('*.pending'))
    except (OSError, ValueError):
        return 0
    count = 0
    for item in candidates:
        uid = item.stem
        try:
            vault, doc = _manifest(root, uid)
            if not permitted():
                break
            job = dict(doc['job'], delivery_uid=uid)
            with _lc.locked_file(vault/'delivery.lock'):
                row = published_terminal(root, job)
                if not row:
                    _current(root, doc, uid, permitted)
                    try:
                        if doc['binding']['kind'] == 'paired' and not (vault/(uid+'.verified')).exists():
                            try:
                                obs = _paired_observation(root, doc)
                            except (FileNotFoundError, NotADirectoryError, RecursionError) as exc:
                                raise ValueError('incomplete or invalid paired inputs') from exc
                            data, _ = _observations(doc['job'], uid, [obs], [obs['exp_id']])
                            _install(vault/(uid+'.verified'), data, lambda: _current(root, doc, uid, permitted))
                        publish_batch(root, uid, permitted)
                    except ValueError:
                        # Conflicts or invalid bytes are technical failures. Lost
                        # authority or I/O interruption instead leaves work pending.
                        if (vault/(uid+'.committed')).exists():
                            continue
                        _current(root, doc, uid, permitted)
                        _install(vault/(uid+'.failed'), _encode(doc))
                    row = published_terminal(root, job)
                if not row or not permitted():
                    continue
                events = _lc.load_sibling(__file__, 'job-events.py')
                receipts = _folder(root, '.lemvo-receipts', create=True)
                if events.publish([row], receipts):
                    item.unlink()
                    _sync(item.parent)
                    count += 1
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return count


def _shell_owner(root):
    try:
        lock = _folder(root, '.lemvo-owner.lock')
        pid = int(_read(lock/'pid'))
        start = _read(lock/'starttime').decode().strip()
        return (pid == os.getppid() and bool(start) and str(_lc.process_start_ticks(pid)) == start
                and _read(lock/'host').decode().strip() == socket.gethostname())
    except (ValueError, OSError):
        return False


if __name__ == '__main__':
    if sys.argv[1:] != ['drain']:
        sys.exit(2)
    cwd = Path.cwd()
    drain(cwd, allow=lambda: _shell_owner(cwd))
