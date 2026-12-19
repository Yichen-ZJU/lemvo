#!/usr/bin/env python3
"""CPU-only idle handoff for Lemvo; no model, job or scientific decisions.

Public API: scientific_state_text(text), scientific_snapshot(root, context_files=None),
settle(root, turn_dir), check(root, wake=None). From a project cwd:
  runtime-idle.py capture-worker turns/TURN
  runtime-idle.py settle turns/TURN
  runtime-idle.py check-shell [--wake REAL_CONTROLLER_EVENT]
  runtime-idle.py check-json [--wake REAL_CONTROLLER_EVENT]

Checks are read-only. Only successful settlement changes the durable baseline.
Existing controller locks, event delivery and failure backoff retain ownership.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import sys
import time


STATE_FILE = '.lemvo-idle-state.json'
WORKER_SNAPSHOT = 'idle-worker-snapshot.json'
MAX_SOURCE_BYTES = 16 * 1024 * 1024
DEFAULT_SOURCES = ('CHARTER.md', 'research-state.yaml', 'STATE.md', 'findings.md',
                   'task-profile.md', 'task/TASK.md', 'champion/champion.md')
# Exact controller-owned paths, not an exclusion of whole budget/prep sections.
ACCOUNTING_PATHS = frozenset((section, key) for section, keys in (
    ('budget', ('used', 'remaining', 'last_budget_turn')),
    ('prep', ('prep_turns', 'prep_wall_time_min', 'prep_cost', 'session_id',
              'last_seen_observation', 'last_artifact_sha', 'last_settled_turn')),
    ('total', ('total_turns', 'total_wall_time_min', 'total_tokens', 'total_tokens_in',
               'total_tokens_out', 'total_cost', 'cost_usd_total',
               'last_accounted_turn', 'last_budget_turn')),
    ('gpu_usage', ('used_hours', 'basis', 'source', 'migrated')),
) for key in keys)
# These exact neutral values are inserted by the accounting helper when
# a worker rewrites a short research-state document. Non-default values remain.
NEUTRAL_PREP_PATHS = frozenset(('prep', key) for key in (
    'last_informative_observation', 'last_informative_artifact',
    'ready_blocker', 'next_min_probe'))
ACCOUNTING_SECTIONS = ('prep', 'total', 'gpu_usage')
IGNORED_DIRECTORIES = frozenset(('turns', 'logs', 'log', 'ledger', 'ledgers',
    '__pycache__', 'node_modules', 'checkpoints', 'models', 'datasets', 'data',
    'backups', 'poisoned-archive'))
IGNORED_NAMES = frozenset(('work-result.json', 'work-settlement.json', 'work-unit.json',
    'context-plan.json', 'context-prompt.md', 'context-handoff.md', 'usage.json',
    'usage.jsonl', 'cost_summary.json', 'ledger.json', 'ledger.jsonl', 'heartbeat.json',
    'owner_heartbeat.json', 'runtime-heartbeat.json', 'engine-stdout.jsonl',
    'engine-stderr.log', 'campaign_log.txt', 'research-log.md', 'CHANGELOG.md'))
BINARY_SUFFIXES = frozenset(('.bin', '.pt', '.pth', '.ckpt', '.safetensors', '.onnx',
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tiff', '.avif', '.mp4', '.wav',
    '.mp3', '.npy', '.npz', '.parquet', '.sqlite', '.sqlite3', '.db', '.zip', '.gz'))
KEY_LINE = re.compile(r"^( *)([A-Za-z_][\w-]*|'(?:[^']|'')+'|\"(?:[^\"\\]|\\.)+\")\s*:\s*(.*)$")

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc


_load = _lc.load_json


def _atomic(path, value):
    _lc.atomic_write(path, value, indent=2, sort_keys=True, trailing_newline=True, fsync=True)


def _settlement_lock(root):
    return _lc.locked_file(Path(root) / (STATE_FILE + '.lock'))


def _strip_json_accounting(value, path=()):
    if isinstance(value, dict):
        return {k: _strip_json_accounting(v, path + (str(k),)) for k, v in value.items()
                if path + (str(k),) not in ACCOUNTING_PATHS}
    if isinstance(value, list):
        return [_strip_json_accounting(v, path + ('[]',)) for v in value]
    return value


def scientific_state_text(raw_text, normalize_defaults=False):
    """Remove exact controller accounting keys from the supported YAML mapping.

    This is not a general YAML parser. Other fields and block scalar contents are
    preserved; in particular objectives and authorization/budget caps stay visible.
    JSON (valid YAML) is handled using the stdlib JSON parser.
    """
    raw_text = str(raw_text).replace('\r\n', '\n').lstrip('\ufeff')
    try:
        parsed = json.loads(raw_text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        fields = _strip_json_accounting(parsed)
        if normalize_defaults and isinstance(fields.get('prep'), dict):
            for _, key in NEUTRAL_PREP_PATHS:
                if fields['prep'].get(key) == 'none':
                    fields['prep'].pop(key)
        if normalize_defaults:
            for key in ACCOUNTING_SECTIONS:
                if fields.get(key) == {}:
                    fields.pop(key)
        return json.dumps(fields, ensure_ascii=False, sort_keys=True)
    stack, lines = [], []
    skipped_indent = None
    scalar_indent = None
    for line in raw_text.splitlines():
        indent = len(line) - len(line.lstrip(' '))
        if skipped_indent is not None:
            if not line.strip() or indent > skipped_indent:
                continue
            skipped_indent = None
        if scalar_indent is not None:
            if not line.strip() or indent > scalar_indent:
                lines.append(line.rstrip())
                continue
            scalar_indent = None
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = KEY_LINE.match(line)
        if not match:
            lines.append(line.rstrip())
            continue
        spaces, key, value = match.groups()
        indent = len(spaces)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if key.startswith('"'):
            try:
                key = json.loads(key)
            except ValueError:
                key = key[1:-1]
        elif key.startswith("'"):
            key = key[1:-1].replace("''", "'")
        path = tuple(item[1] for item in stack) + (key,)
        if path in ACCOUNTING_PATHS:
            skipped_indent = indent
            continue
        if normalize_defaults and path in NEUTRAL_PREP_PATHS and value.strip() == 'none':
            continue
        lines.append(line.rstrip())
        if not value.strip() or value.lstrip().startswith('#'):
            stack.append((indent, key))
        elif re.match(r'^[>|][+\-0-9]*(?:\s|$)', value):
            scalar_indent = indent
    if normalize_defaults:
        empty_sections = {section + ':' for section in ACCOUNTING_SECTIONS}
        lines = [line for i, line in enumerate(lines)
                 if line not in empty_sections or (i + 1 < len(lines) and lines[i + 1].startswith(' '))]
    return '\n'.join(lines) + ('\n' if lines else '')


def _names(value):
    if isinstance(value, (str, Path)):
        return [str(value)]
    if isinstance(value, dict):
        if isinstance(value.get('path'), str):
            return [value['path']]
        return _names(value.get('files', []))
    if isinstance(value, (list, tuple)):
        return [name for item in value for name in _names(item)]
    return []


def _source_path(root, name):
    path = Path(name)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path
    parts = relative.parts
    if any(part.startswith('.') or part.lower() in IGNORED_DIRECTORIES for part in parts):
        return None
    if path.name in IGNORED_NAMES or path.suffix.lower() in BINARY_SUFFIXES or path.suffix.lower() == '.log':
        return None
    return path


COMPLETION_DIR_NAMES = ('experiments', 'outputs', 'results', 'runs')
COMPLETION_EXACT_NAMES = frozenset((
    'ARM_DONE.json', 'DONE', 'FAILED', 'charter_metrics.json', 'summary.json', 'eval_results.json',
))
COMPLETION_SUFFIXES = ('_DONE.json', '_FAILED.json', '.done', '.failed')
_LEMVO_INFRA_TOKENS = frozenset((
    'lemvo-run.sh', 'autoloop-reference.sh', 'autoloop-helper.py', 'runtime-idle.py',
    'runtime-support.py', 'runtime-contract.py', 'job-events.py', 'event-wait.py',
    'native-event-owner.py', 'work-unit.py', 'research-strategy.py', 'research-evidence.py', 'research-brief.py', 'paper-search.py',
    'experience-store.py', 'lens-experience.py',
    'runtime-heartbeat.py', 'run_tests.sh',
))
_EXCLUDED_BINS = frozenset((
    'claude', 'codex', 'sleep', 'sshd', 'tmux', 'screen', 'ps', 'grep', 'pgrep', 'rg', 'tail', 'cat',
    'tensorboard', 'uvicorn', 'gunicorn', 'streamlit', 'gradio', 'jupyter', 'jupyter-lab',
    'jupyter-notebook', 'ipython', 'nvim', 'vim', 'nano', 'less', 'more', 'watch',
    'gpustat', 'nvtop', 'htop', 'top', 'node', 'npm', 'npx', 'code-server', 'pytest',
))
_NON_PRODUCER_CMD_TOKENS = (
    'unittest', 'pytest', 'ipykernel', 'tensorboard', 'http.server',
    'uvicorn', 'streamlit', 'gradio', 'stdin.read', 'mcp-server', 'mcp_server',
)
_IGNORED_PY_MODULES = (
    'pip', 'venv', 'ensurepip', 'pdb', 'idlelib', 'http', 'unittest', 'pytest',
    'ipykernel', 'jupyter', 'tensorboard', 'uvicorn', 'streamlit', 'gradio',
    'mypy', 'ruff', 'flake8', 'black',
)
_BATCH_DIST_LAUNCHERS = frozenset(('torchrun', 'deepspeed', 'accelerate', 'mpirun', 'mpiexec', 'srun'))
_OBSERVER_SCRIPT_WORDS = frozenset((
    'monitor', 'watcher', 'watch', 'daemon', 'server', 'dashboard', 'viewer',
    'poller', 'heartbeat', 'guard', 'keepalive',
))


def _is_observer_script_name(script_arg):
    stem = Path(script_arg).stem.lower()
    if not stem:
        return False
    tokens = [t for t in re.split(r'[_\-.]+', stem) if t]
    if not tokens:
        return False
    return stem in _OBSERVER_SCRIPT_WORDS or tokens[0] in _OBSERVER_SCRIPT_WORDS or tokens[-1] in _OBSERVER_SCRIPT_WORDS


def _scan_completion_markers(root, max_depth=3, max_full_hash=512, max_dirs=4096, max_scan=65536):
    """Symmetric bounded discovery & size inventory of experiment completion markers."""
    all_markers = []
    seen_dirs = 0
    scanned_entries = 0
    for base_name in COMPLETION_DIR_NAMES:
        base = root / base_name
        if not base.is_dir() or base.is_symlink():
            continue
        stack = [(base, 1)]
        while stack and seen_dirs < max_dirs and scanned_entries < max_scan:
            cur, depth = stack.pop(0)
            seen_dirs += 1
            try:
                with os.scandir(str(cur)) as sc:
                    entries = sorted(sc, key=lambda e: e.name)
            except OSError:
                continue
            for entry in entries:
                if scanned_entries >= max_scan:
                    break
                scanned_entries += 1
                name = entry.name
                if name.startswith('.'):
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < max_depth and name.lower() not in IGNORED_DIRECTORIES:
                            stack.append((Path(entry.path), depth + 1))
                    elif entry.is_file(follow_symlinks=False):
                        if name in COMPLETION_EXACT_NAMES or name.endswith(COMPLETION_SUFFIXES):
                            p = Path(entry.path).resolve()
                            try:
                                rel_key = p.relative_to(root).as_posix()
                            except ValueError:
                                rel_key = str(p).replace('\\', '/')
                            st = entry.stat(follow_symlinks=False)
                            mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000))
                            all_markers.append((rel_key, st.st_size, mtime_ns, p))
                except OSError:
                    continue
    if not all_markers:
        return None, []
    inv_items = sorted((rk, sz) for rk, sz, _, _ in all_markers)
    inv_digest = hashlib.sha256(
        json.dumps(inv_items, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ).hexdigest()
    if len(all_markers) > max_full_hash:
        all_markers.sort(key=lambda item: (item[2], item[0]), reverse=True)
        selected = [item[3] for item in all_markers[:max_full_hash]]
    else:
        selected = [item[3] for item in all_markers]
    return {'count': len(all_markers), 'sha256': inv_digest}, selected


_ancestor_pids = _lc.ancestor_pids


def _resolves_inside_root(arg_str, proc_cwd, root):
    if not arg_str or arg_str.startswith('-'):
        return False
    try:
        p = Path(arg_str)
        if not p.is_absolute():
            if proc_cwd is None:
                return False
            p = proc_cwd / p
        resolved = p.resolve()
        return resolved.is_file() and (resolved == root or root in resolved.parents)
    except OSError:
        return False


def _is_plausible_batch_producer(pdir, args, cmd_text, root, in_cmd, in_cwd, proc_cwd):
    """Allow only genuine project-owned batch/script runners; reject REPLs/stdin waiters/monitors."""
    try:
        fd0 = os.readlink(str(pdir / 'fd' / '0'))
        if fd0.startswith(('/dev/pts/', '/dev/tty')):
            return False
    except OSError:
        pass
    try:
        wchan = (pdir / 'wchan').read_text(encoding='utf-8', errors='replace')
        if 'pipe_read' in wchan or 'tty_read' in wchan:
            return False
    except OSError:
        pass
    if any(tok in cmd_text for tok in _NON_PRODUCER_CMD_TOKENS):
        return False
    argv0_base = os.path.basename(args[0]).lower()
    if argv0_base == 'python' or argv0_base.startswith('python3') or argv0_base.startswith('python2'):
        i = 1
        mode = None
        mod_name = ''
        script_arg = None
        while i < len(args):
            a = args[i]
            if a == '--':
                if i + 1 < len(args):
                    script_arg = args[i + 1]
                    mode = 'script'
                break
            if not a.startswith('-') or a == '-':
                script_arg = a
                mode = 'script'
                break
            if a == '-c' or (not a.startswith('--') and 'c' in a[1:]):
                mode = 'c'
                break
            if a == '-i' or (not a.startswith('--') and 'i' in a[1:]):
                mode = 'i'
                break
            if a == '-m':
                mode = 'm'
                if i + 1 < len(args):
                    mod_name = args[i + 1]
                break
            if a.startswith('-m') and len(a) > 2:
                mode = 'm'
                mod_name = a[2:]
                break
            if a in ('-W', '-X', '--check-hash-based-pycs'):
                i += 2
                continue
            i += 1
        if mode == 'script':
            return bool(script_arg and script_arg.endswith('.py')
                        and not _is_observer_script_name(script_arg)
                        and _resolves_inside_root(script_arg, proc_cwd, root))
        if mode == 'm':
            if not mod_name or mod_name.startswith(_IGNORED_PY_MODULES):
                return False
            return bool(in_cmd or (in_cwd and len(args) > 3))
        return False
    if argv0_base in ('bash', 'sh', 'zsh', 'dash'):
        i = 1
        mode = None
        script_arg = None
        while i < len(args):
            a = args[i]
            if a == '--':
                if i + 1 < len(args):
                    script_arg = args[i + 1]
                    mode = 'script'
                break
            if not a.startswith('-') or a == '-':
                script_arg = a
                mode = 'script'
                break
            if a == '-c' or (not a.startswith('--') and 'c' in a[1:]):
                mode = 'c'
                break
            if a == '-i' or (not a.startswith('--') and 'i' in a[1:]):
                mode = 'i'
                break
            if a in ('-o', '+o'):
                i += 2
                continue
            i += 1
        return bool(mode == 'script' and script_arg and script_arg.endswith('.sh')
                    and not _is_observer_script_name(script_arg)
                    and _resolves_inside_root(script_arg, proc_cwd, root))
    if argv0_base in _BATCH_DIST_LAUNCHERS:
        if in_cmd:
            return True
        return any(a.endswith(('.py', '.sh', '.yaml', '.yml', '.json'))
                   and _resolves_inside_root(a, proc_cwd, root) for a in args[1:])
    return False


def _ensure_waiting_jobs_indexed(root):
    """Sync .runtime-events and auto-adopt live project-bound producers on waiting settlement."""
    try:
        je = _load_sibling('job-events.py')
        je.sync_runtime_event_jobs(root / '.lemvo-jobs.json', root / '.lemvo-receipts')
    except Exception:
        je = None
    if (root / '.lemvo-wait.json').exists():
        return
    jobs_file = root / '.lemvo-jobs.json'
    if je is not None and jobs_file.exists():
        cur_jobs = je.load(jobs_file, None)
        if isinstance(cur_jobs, list) and any(isinstance(j, dict) and je.alive(j) for j in cur_jobs):
            return
        if cur_jobs is None or not isinstance(cur_jobs, list):
            return
    proc_root = Path('/proc')
    if not proc_root.is_dir() or je is None:
        return
    uid = os.getuid() if hasattr(os, 'getuid') else None
    ancestors = _ancestor_pids()
    root_str = str(root)
    try:
        adopt_timeout = float(os.environ.get('LEMVO_AUTO_ADOPT_TIMEOUT_MIN', '120'))
    except ValueError:
        adopt_timeout = 120.0
    adopted = []
    try:
        proc_entries = os.listdir(str(proc_root))
    except OSError:
        return
    for name in proc_entries:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid <= 1 or pid in ancestors:
            continue
        pdir = proc_root / name
        try:
            if uid is not None and pdir.stat().st_uid != uid:
                continue
            fields = (pdir / 'stat').read_text().rsplit(')', 1)[1].split()
            state, pstart = fields[0], fields[19]
            if state in ('Z', 'X'):
                continue
            cmd_bytes = (pdir / 'cmdline').read_bytes()
        except (OSError, ValueError, IndexError):
            continue
        args = [a.decode('utf-8', 'replace') for a in cmd_bytes.split(b'\0') if a]
        if not args:
            continue
        cmd_text = ' '.join(args)
        argv0_base = os.path.basename(args[0]).lower()
        if argv0_base in _EXCLUDED_BINS:
            continue
        if any(tok in cmd_text for tok in _LEMVO_INFRA_TOKENS):
            continue
        in_cmd = bool(re.search(re.escape(root_str) + r'(?=[/\\]|\s|$)', cmd_text))
        try:
            proc_cwd = (pdir / 'cwd').resolve(strict=True)
        except OSError:
            proc_cwd = None
        in_cwd = bool(proc_cwd is not None and (proc_cwd == root or root in proc_cwd.parents))
        if not (in_cmd or in_cwd):
            continue
        if not _is_plausible_batch_producer(pdir, args, cmd_text, root, in_cmd, in_cwd, proc_cwd):
            continue
        started_ep = je._proc_start_epoch(pstart) or time.time()
        item = {
            'name': 'auto-adopted-%d' % pid,
            'run_id': 'auto-adopted-%d-%s' % (pid, pstart),
            'job_id': 'auto-adopted-%d-%s' % (pid, pstart),
            'pid': pid,
            'pid_start': pstart,
            'started_epoch': started_ep,
            'auto_adopted': True,
            'source': 'proc-auto-adopt',
        }
        if adopt_timeout > 0:
            item['timeout_min'] = adopt_timeout
        adopted.append(item)
    if not adopted:
        return
    with je.locked(root / '.jobs.lock'):
        existing = je.load(jobs_file, []) if jobs_file.exists() else []
        if not isinstance(existing, list):
            return
        known_pids = set((str(e.get('pid')), str(e.get('pid_start') or e.get('start') or ''))
                         for e in existing if isinstance(e, dict))
        added = False
        for item in adopted:
            if (str(item['pid']), str(item['pid_start'])) not in known_pids:
                existing.append(item)
                added = True
        if added:
            je.atomic(jobs_file, existing)


def scientific_snapshot(root, context_files=None, normalize_defaults=False):
    """Hash only known source/explicit artifact content, never mtimes or ledgers."""
    root = Path(root).resolve()
    names = list(DEFAULT_SOURCES)
    if context_files is None:
        names += _names((_load(root / '.lemvo-context.json', {}) or {}).get('files', []))
    else:
        names += _names(context_files)
    names += _names(_load(root / '.lemvo-progress-paths.json', []))
    explicit_paths = set()
    for name in names:
        path = _source_path(root, name)
        if path is not None:
            explicit_paths.add(path)
    explicit_paths = sorted(explicit_paths, key=str)

    def _hash_path(path, record_included):
        try:
            key = str(path.relative_to(root))
        except ValueError:
            key = str(path)
        key = key.replace('\\', '/')
        if not path.exists():
            files[key] = {'state': 'absent'}
            if record_included:
                included.append(str(path))
            return
        try:
            if not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
                return
            content = path.read_bytes()
            if b'\0' in content:
                return
            if path.name in ('research-state.yaml', 'research-state.yml'):
                yaml_text = content.decode('utf-8-sig', errors='replace')
                content = scientific_state_text(yaml_text, normalize_defaults).encode('utf-8')
            files[key] = {'state': 'present', 'sha256': hashlib.sha256(content).hexdigest()}
            if record_included:
                included.append(str(path))
        except OSError as exc:
            files[key] = {'state': 'unreadable', 'error': type(exc).__name__}
            if record_included:
                included.append(str(path))

    files, included = {}, []
    for path in explicit_paths:
        _hash_path(path, True)

    marker_inv, marker_paths = _scan_completion_markers(root)
    if marker_inv is not None:
        files['.completion_markers_index'] = {
            'state': 'present',
            'count': marker_inv['count'],
            'sha256': marker_inv['sha256'],
        }
    for mp in sorted(set(marker_paths), key=str):
        sp = _source_path(root, mp)
        if sp is not None:
            try:
                mkey = str(sp.relative_to(root)).replace('\\', '/')
            except ValueError:
                mkey = str(sp).replace('\\', '/')
            if mkey not in files:
                _hash_path(sp, False)
    return _snapshot_record(files, included, schema=2 if normalize_defaults else 1)


def _snapshot_record(files, paths, schema=1):
    canonical = json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return {'schema': schema, 'files': files, 'fingerprint': hashlib.sha256(canonical.encode()).hexdigest(),
            'context_files': paths}


_MOD_CACHE = {}


def _load_sibling(name):
    return _lc.load_sibling(__file__, name, _MOD_CACHE)


def _declared_condition(root):
    """Observe only the installed pure declarative wait_condition; no wait_check."""
    if not (root / '.lemvo-wait.json').exists():
        return {'reason': '', 'identity': 'unspecified'}
    previous = Path.cwd()
    try:
        support = _load_sibling('runtime-support.py')
        os.chdir(root)
        reason, identity = support.wait_condition(time.time())
        return {'reason': str(reason), 'identity': str(identity)}
    except (OSError, KeyError, TypeError, ValueError) as exc:
        digest = hashlib.sha256((root / '.lemvo-wait.json').read_bytes()).hexdigest()
        return {'reason': 'wait-observer-unavailable', 'identity': digest,
                'error': type(exc).__name__}
    finally:
        os.chdir(previous)


def capture_worker(root, td):
    """Save the completed worker's view before controller acknowledgement."""
    root = Path(root).resolve()
    td = root / td
    plan = _load(td / 'context-plan.json', {}) or {}
    work = _load(td / 'work-result.json', {}) or {}
    names = _names(plan.get('files', [])) + _names(work.get('artifact_refs', []))
    try:
        delivered_condition = json.loads(os.environ.get('LEMVO_IDLE_DELIVERED_CONDITION') or 'null')
    except (ValueError, TypeError):
        delivered_condition = None
    _atomic(td / WORKER_SNAPSHOT, {
        'turn_id': td.name,
        'scientific_snapshot': scientific_snapshot(root, names, normalize_defaults=True),
        'delivered_condition': delivered_condition,
    })


def _legacy_snapshot(root, plan, previous):
    """Recover old turns using recorded inputs and the last known baseline."""
    if previous.get('schema') != 1:
        previous = {}
    files = dict(previous.get('files', {}))
    paths = set(previous.get('context_files', []))
    for name in DEFAULT_SOURCES:
        path = _source_path(root, name)
        if path is not None:
            paths.add(str(path))
    for entry in plan.get('files', []):
        if not isinstance(entry, dict) or not entry.get('path'):
            continue
        path = _source_path(root, entry['path'])
        basis = ('scientific-state-content' if path and path.name in
                 ('research-state.yaml', 'research-state.yml') else 'full-file')
        if path is None or entry.get('fingerprint_basis') != basis or not entry.get('fingerprint'):
            continue
        key = os.path.relpath(str(path), str(root)) if root in path.parents else str(path)
        files[key.replace(os.sep, '/')] = {'state': 'present', 'sha256': entry['fingerprint']}
        paths.add(str(path))
    return _snapshot_record(files, sorted(paths))


def settle(root, td):
    """Arm after successful waiting; success consumes a new snapshot, failure doesn't."""
    root = Path(root).resolve()
    td = Path(td)
    if not td.is_absolute():
        td = root / td
    result = _load(td / 'work-result.json', {}) or {}
    runtime = _load(td / 'result.json', {}) or {}
    status = result.get('status')
    engine_rc = result.get('engine_rc')
    if runtime.get('status') not in (None, 'succeeded', 'success', 'ok', 'completed', 'recovered-orphan') or runtime.get('engine_rc') not in (None, 0, '0'):
        return {'action': 'unchanged', 'reason': 'runtime-not-successful', 'turn_id': td.name}
    if status in ('failed', 'unknown') or engine_rc not in (None, 0, '0'):
        return {'action': 'unchanged', 'reason': 'work-not-successful', 'turn_id': td.name}
    if status not in ('waiting', 'completed', 'continue', 'partial', 'succeeded', 'success'):
        return {'action': 'unchanged', 'reason': 'no-structured-success', 'turn_id': td.name}
    settlement = _load(td / 'work-settlement.json', {}) or {}
    if settlement.get('promoted') is False:
        return {'action': 'unchanged', 'reason': 'older-dispatch-not-promoted', 'turn_id': td.name}
    plan = _load(td / 'context-plan.json', {}) or {}
    capture = _load(td / WORKER_SNAPSHOT, {}) or {}
    with _settlement_lock(root):
        old = _load(root / STATE_FILE, {}) or {}
        if old.get('turn_id') == td.name and old.get('settled') is True:
            return {'action': 'unchanged', 'reason': 'already-settled', 'turn_id': td.name}
        if capture.get('turn_id') == td.name:
            snapshot = capture['scientific_snapshot']
            delivered_condition = capture.get('delivered_condition')
        else:
            snapshot = _legacy_snapshot(root, plan, old.get('scientific_snapshot', {}))
            delivered_condition = None
        # Never sample readiness during confirmation. A ready condition becomes
        # acknowledged only when this successful turn received that exact event.
        condition = delivered_condition or (old.get('declared_wait_condition') if old.get('armed') else None)
        removed = []
        if status == 'waiting':
            if plan.get('dispatch_bindings'):
                removed = _load_sibling('job-events.py').returned_jobs(plan, root)
            _ensure_waiting_jobs_indexed(root)
        record = {'schema': 'lemvo-runtime-idle-v1', 'armed': status == 'waiting',
                  'removed_while_waiting': removed,
                  'turn_id': td.name, 'settled': True, 'work_status': status,
                  'reason': 'structured-waiting' if status == 'waiting' else 'successful-work',
                  'has_declared_wait': (root / '.lemvo-wait.json').exists(),
                  'has_jobs_file': (root / '.lemvo-jobs.json').exists(),
                  'scientific_snapshot': snapshot, 'context_files': snapshot['context_files'],
                  'declared_wait_condition': condition}
        _atomic(root / STATE_FILE, record)
    return {'action': 'armed' if record['armed'] else 'cleared',
            'reason': record['reason'], 'turn_id': td.name}


def _has_unconsumed_receipt(root):
    receipts_dir = Path(root) / '.lemvo-receipts'
    if receipts_dir.is_dir():
        for fn in sorted(os.listdir(str(receipts_dir))):
            if not fn.endswith('.json'):
                continue
            rec = _load(receipts_dir / fn, None)
            if isinstance(rec, dict) and not rec.get('consumed', True):
                return True
    return False


def check(root, wake=None, observe_edges=False):
    """Observers are read-only. Only the owning loop re-arms a lost ready edge."""
    root = Path(root).resolve()
    state = _load(root / STATE_FILE, {}) or {}
    if wake:
        return {'action': 'ready', 'reason': str(wake), 'armed': bool(state.get('armed'))}
    if state.get('armed') is not True:
        return {'action': 'ready', 'reason': 'not-armed', 'armed': False}
    if _has_unconsumed_receipt(root):
        return {'action': 'ready', 'reason': 'job-receipt', 'armed': True}
    baseline = state.get('scientific_snapshot', {}) or {}
    snapshot = scientific_snapshot(root, state.get('context_files', []),
                                   normalize_defaults=(baseline.get('schema') == 2))
    if snapshot.get('fingerprint') != baseline.get('fingerprint'):
        return {'action': 'ready', 'reason': 'scientific-source-changed', 'armed': True}
    return _check_condition(root, state, observe_edges)


def _check_condition(root, state, observe_edges):
    condition = _declared_condition(root)
    prior = state.get('declared_wait_condition')
    if (observe_edges and not condition.get('reason') and isinstance(prior, dict)
            and prior.get('reason') in ('wait-condition-ready', 'wait-source-stale')
            and condition.get('identity') == prior.get('identity')):
        # The worker missed a resource or the producer recovered. A later
        # rising edge of this same contract must be deliverable, even on restart.
        with _settlement_lock(root):
            current = _load(root / STATE_FILE, {}) or {}
            if (current.get('armed') and current.get('turn_id') == state.get('turn_id')
                    and current.get('declared_wait_condition') == prior):
                current['declared_wait_condition'] = None
                _atomic(root / STATE_FILE, current)
    if condition.get('reason') and condition != state.get('declared_wait_condition'):
        return {'action': 'ready', 'reason': condition['reason'], 'armed': True,
                'condition': condition}
    return {'action': 'wait', 'reason': 'unchanged-scientific-wait', 'armed': True,
            'turn_id': state.get('turn_id')}


def reconcile_wait(root):
    """Poll jobs and an explicit wait together in the controller's existing process."""
    root = Path(root).resolve()
    jobs = _load_sibling('job-events.py')
    status = jobs.reconcile(root / '.lemvo-jobs.json', root / '.lemvo-jobstates.json',
                            root / '.lemvo-receipts', stamp_started_flag=True)
    if not status.startswith('PENDING '):
        return status
    # A sibling can still be training when a declared deadline or heartbeat
    # expires. Observe only that edge, never ordinary file or log changes.
    try:
        state = _load(root / STATE_FILE, {})
        if isinstance(state, dict) and state.get('armed') is True:
            edge = _check_condition(root, state, observe_edges=True)
            if edge.get('condition') and not _has_unconsumed_receipt(root):
                return 'WAIT_EDGE ' + edge['reason'] + ' ' + json.dumps(edge['condition'])
    except (OSError, ValueError, TypeError):
        # A transient observer error does not invalidate the job registry.
        pass
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.')
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('reconcile-wait')
    for name in ('settle', 'capture-worker'):
        item = sub.add_parser(name)
        item.add_argument('--root', default=argparse.SUPPRESS)
        item.add_argument('turn_dir', type=Path)
    for name in ('check-shell', 'check-json'):
        item = sub.add_parser(name)
        item.add_argument('--root', default=argparse.SUPPRESS)
        item.add_argument('--wake')
        item.add_argument('--auto-wake', action='store_true')
    args = parser.parse_args(argv)
    if args.command is None:
        parser.error('a command is required')
    if args.command == 'reconcile-wait':
        os.chdir(args.root)
        print(reconcile_wait(Path.cwd()))
        return 0
    if args.command == 'capture-worker':
        capture_worker(args.root, args.turn_dir)
        return 0
    if args.command == 'settle':
        result = settle(args.root, args.turn_dir)
    else:
        wake = args.wake
        if not wake and args.auto_wake:
            root_path = Path(args.root).resolve()
            idle_state = _load(root_path / STATE_FILE, {}) or {}
            if idle_state.get('armed') is True:
                previous = Path.cwd()
                try:
                    contract = _load_sibling('runtime-contract.py')
                    os.chdir(root_path)
                    if contract.has_guidance():
                        wake = 'guidance'
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    print('Runtime contract error: ' + str(exc), file=sys.stderr)
                    return 3
                finally:
                    os.chdir(previous)
        result = check(args.root, wake, observe_edges=args.command == 'check-shell')
    if args.command == 'check-shell':
        print('IDLE_ACTION=' + shlex.quote(result['action']))
        print('IDLE_REASON=' + shlex.quote(result['reason']))
        print('IDLE_CONDITION=' + shlex.quote(json.dumps(result.get('condition'))))
    else:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
