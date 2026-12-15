"""Operational Claude hooks: wait on identified jobs using CPU, not model polls.

No research selection, quality gates, provider calls, process signals or restarts.
Unrecognized work fails open. Parent runtime owns CLI recovery and liveness lease.
"""
from pathlib import Path
from contextlib import contextmanager
import argparse
import hashlib
import json
import os
import re
import shlex
import sys
import time

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc

read = _lc.load_json
locked = _lc.locked_file
_EVENT_HELPERS = {}


def atomic(path, value):
    _lc.atomic_write(path, value, indent=2, fsync=False)


class Runtime:
    def __init__(self, root, proc_root="/proc", interval=2):
        self.root = Path(root).resolve()
        self.state = self.root / ".runtime-events"
        self.proc_root = Path(proc_root)
        self.interval = interval

    def emit(self, kind, **fields):
        self.state.mkdir(parents=True, exist_ok=True)
        with locked(self.state / "events.lock"):
            with (self.state / "events.jsonl").open("a") as out:
                out.write(json.dumps({"at": time.time(), "kind": kind, **fields}) + "\n")

    def identity(self, pid):
        return _lc.proc_identity(pid, proc_root=self.proc_root)

    def jobs(self):
        jobs = read(self.state / "jobs.json", [])
        if not isinstance(jobs, list):
            return []
        return [j for j in jobs if isinstance(j, dict) and j.get("job_id")
                and str(j.get("pid", "")).isdigit()
                and str(j.get("start", "")).isdigit()]

    def allowed_roots(self):
        values = read(self.state / "allowed-roots.json", [])
        if isinstance(values, dict):
            values = values.get("roots", [])
        if not isinstance(values, list):
            values = []
        return [self.root] + [Path(p).resolve() for p in values
                              if isinstance(p, str) and Path(p).is_absolute() and p != "/"]

    def ancestors(self):
        result, pid = set(), os.getpid()
        for _ in range(64):
            if pid in result or pid <= 1:
                break
            result.add(pid)
            item = self.identity(pid)
            if not item:
                break
            pid = item["ppid"]
        result.add(os.getppid())
        return result

    def marker_current(self, path, job):
        if job.get("accept_cached_markers"):
            return True
        try:
            boot = next(int(line.split()[1]) for line in (self.proc_root / "stat").read_text().splitlines() if line.startswith("btime "))
            started = boot + float(job["start"]) / os.sysconf("SC_CLK_TCK")
            return Path(path).stat().st_mtime >= started - 1
        except (OSError, ValueError, KeyError, StopIteration, AttributeError):
            return True

    def marker_outcome(self, path, job, is_failed_marker=False, require_json=False):
        p = Path(path)
        if not p.is_file() or not self.marker_current(p, job):
            return None
        expect_json = (require_json or job.get('done_format') == 'json'
                       or (job.get('done_format') != 'file' and p.suffix.lower() == '.json'))
        if expect_json:
            try:
                content = json.loads(p.read_text(encoding='utf-8'))
            except (OSError, ValueError, UnicodeError):
                return None
            st = _lc.classify_marker_json(
                content,
                expected_run_id=job.get('run_id') or job.get('job_id'),
                expected_pid=job.get('pid'),
                expected_start=job.get('start'),
                is_failed_marker=is_failed_marker,
                default_succeeded_without_status=True,
            )
            if st == 'failed':
                return 'failed'
            if st == 'succeeded':
                return 'succeeded'
            return None
        return 'failed' if is_failed_marker else 'succeeded'

    def marker_ready(self, path, job):
        return self.marker_outcome(path, job) is not None

    def _declared_result_files(self, job):
        done_set = {str(x) for x in (job.get('done_files') or []) if x}
        out = []
        def _add(val):
            if not isinstance(val, str) or not val.strip():
                return
            p = Path(val.strip())
            resolved = str(p.resolve() if p.is_absolute() else (self.root / p).resolve())
            if resolved not in done_set and resolved not in out:
                out.append(resolved)
        raw_rf = job.get('result_files')
        if isinstance(raw_rf, (list, tuple)):
            for x in raw_rf:
                _add(x)
        for k in ('result_file', 'result_path'):
            _add(job.get(k))
        jid = str(job.get('job_id') or '')
        if jid:
            lj = read(self.root / '.lemvo-jobs.json', [])
            if isinstance(lj, list):
                for entry in lj:
                    if not isinstance(entry, dict):
                        continue
                    e_ids = {str(entry.get(k)) for k in ('job_id', 'run_id', 'name') if entry.get(k)}
                    if jid in e_ids:
                        if (entry.get('pid') is not None and str(entry['pid']) != str(job.get('pid'))
                                or entry.get('pid_start') is not None and
                                str(entry['pid_start']) != str(job.get('start'))):
                            continue
                        if isinstance(entry.get('result_files'), (list, tuple)):
                            for x in entry.get('result_files'):
                                _add(x)
                        for k in ('result_file', 'result_path'):
                            _add(entry.get(k))
        return out

    def event(self, job):
        failed = [p for p in job.get("failed_files", [])
                  if self.marker_outcome(p, job, is_failed_marker=True) == 'failed']
        if failed:
            return {"job_id": job["job_id"], "state": "failed", "files": failed}
        done = list(job.get("done_files") or [])
        res_files = self._declared_result_files(job)
        done_evals = [(p, self.marker_outcome(p, job, is_failed_marker=False)) for p in done]
        res_evals = [(p, self.marker_outcome(p, job, is_failed_marker=False, require_json=True)) for p in res_files]
        failed_in_done = [p for p, out in (done_evals + res_evals) if out == 'failed']
        if failed_in_done:
            return {"job_id": job["job_id"], "state": "failed", "files": failed_in_done}
        required = done_evals + res_evals
        if required and all(out == 'succeeded' for _, out in required):
            return {"job_id": job["job_id"], "state": "completed", "files": done if done else res_files}
        current = self.identity(job["pid"])
        if not current or current["state"] in ("Z", "X") or current["start"] != str(job["start"]):
            return {"job_id": job["job_id"], "state": "producer_exited",
                    "note": "Producer exit/identity mismatch alone does not establish success."}
        return None

    @staticmethod
    def expand_vars(command):
        variables = {}
        for match in re.finditer(r"(?:^|[;\n])\s*([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^;\s]+)", command):
            value = match.group(2).strip("\"'")
            if value.startswith("/") and "$" not in value and "`" not in value:
                variables[match.group(1)] = value
        for key, value in variables.items():
            command = command.replace("${" + key + "}", value)
            command = re.sub(r"\$" + re.escape(key) + r"\b", lambda _: value, command)
        return command

    @staticmethod
    def status_poll(command):
        """Recognize only leading sleep + read-only status probes; never work."""
        match = re.match(r"\A\s*sleep\s+(?:\d+(?:\.\d+)?)\s*(?:;|&&)\s*(.+)\Z", command, re.S)
        if not match:
            return None
        rest = match.group(1)
        clean = re.sub(r"(?:2|1)?>\s*/dev/null", "", rest)
        if re.search(r"[<>`]", clean):
            return None
        if "$(" in clean:
            clean, count = re.subn(r"\$\(\s*cat\s+[^()]+\)", " PID_FROM_FILE ", clean)
            if "$(" in clean:
                return None
        allowed = {"tail", "head", "ls", "stat", "test", "[", "ps", "cat", "echo",
                   "printf", "wc", "du", "date", "grep", "sed", "tr", "cut",
                   "true", "false", "nvidia-smi", "fuser", "kill"}
        for segment in re.split(r"[;|&\n]+", clean):
            segment = segment.strip()
            if not segment:
                continue
            # Only literal assignments, not command substitutions/evaluation.
            if re.fullmatch(r"[A-Za-z_]\w*=(?:\"[^\"]*\"|'[^']*'|[^\s]+)", segment):
                continue
            try:
                words = shlex.split(segment)
            except ValueError:
                return None
            if not words or words[0] not in allowed:
                return None
            if words[0] == "kill" and (len(words) < 2 or words[1] != "-0"):
                return None
            if words[0] == "fuser" and any("k" in w[1:] for w in words[1:] if w.startswith("-")):
                return None
            if words[0] == "nvidia-smi":
                if any(w.startswith('-') and not (
                        w in ('-q', '-L', '-i', '--id') or
                        w.startswith(('--query-', '--format=', '--id='))) for w in words[1:]):
                    return None
            if words[0] == 'tail' and any(w in ('-f', '-F', '--follow') or w.startswith('--follow=') for w in words[1:]):
                return None
            if words[0] in {"sed", "awk"} and any(w == "-i" or w.startswith("--in-place") for w in words[1:]):
                return None
            if words[0] == "sed" and not (len(words) >= 3 and words[1] == "-n"
                                              and re.fullmatch(r"[0-9,$]+p", words[2])):
                return None
        return rest

    def command_paths(self, command):
        expanded = self.expand_vars(command)
        paths = []
        for match in re.finditer(r"(?:^|[\s=\"'])((?:/[^\s;|&\"')]+))", expanded):
            path = Path(match.group(1)).resolve()
            if str(path) != "/dev/null":
                paths.append(path)
        return list(dict.fromkeys(paths))

    @staticmethod
    def path_score(query, marker):
        if query == marker:
            return 100
        # Prefix of a producer/arm stem: armW_train/log <-> armW_STAGE_DONE.
        qparts, mparts = query.parts, marker.parts
        i = 0
        while i < min(len(qparts), len(mparts)) and qparts[i] == mparts[i]:
            i += 1
        if i < 4:
            return 0
        if i < min(len(qparts), len(mparts)):
            q, m = qparts[i], mparts[i]
            qs, ms = re.split(r"[_.]", q)[0], re.split(r"[_.]", m)[0]
            if len(qs) >= 4 and qs == ms:
                return 90
        if query.parent == marker.parent:
            return 65
        if marker.parent in query.parents or query in marker.parents:
            return 55
        return 0

    def explicit_pids(self, command):
        expanded = self.expand_vars(command)
        pids = set()
        for match in re.finditer(r"(?:\bps\s+(?:-\w+\s+)*-p\s+|\bkill\s+-0\s+)([0-9,]+)", expanded):
            pids.update(int(p) for p in match.group(1).split(",") if p.isdigit())
        for match in re.finditer(r"\$\(\s*cat\s+([\"']?)(/[^\s()]+?)\1\s*\)", expanded):
            path = Path(match.group(2).strip("\"'"))
            if not path.name.endswith((".pid", "_pid", ".pid.txt")):
                continue
            try:
                value = path.read_text().strip()
            except OSError:
                continue
            if value.isdigit():
                pids.add(int(value))
        return pids

    def _sync_to_lemvo_jobs(self, job):
        """Mirror event-wait registrations into .lemvo-jobs.json for controller reconcile."""
        lj_path = self.root / '.lemvo-jobs.json'
        with locked(self.root / '.jobs.lock'):
            if lj_path.exists():
                cur = read(lj_path, None)
                if cur is None:
                    try:
                        if not lj_path.read_text(encoding='utf-8').strip():
                            cur = []
                        else:
                            return
                    except OSError:
                        return
                elif not isinstance(cur, list) or any(not isinstance(x, dict) for x in cur):
                    return
            else:
                cur = []
            jid = str(job['job_id'])
            pid = int(job['pid'])
            pstart = str(job['start'])
            idx = None
            for i, entry in enumerate(cur):
                e_ids = {str(entry.get(k)) for k in ('job_id', 'run_id', 'name') if entry.get(k)}
                if jid in e_ids:
                    idx = i
                    break
            if idx is None:
                for i, entry in enumerate(cur):
                    e_pid = entry.get('pid')
                    e_start = str(entry.get('pid_start') or entry.get('start') or '')
                    e_id = str(entry.get('job_id') or entry.get('run_id') or entry.get('name') or '')
                    if str(e_pid) == str(pid) and e_start == pstart:
                        is_anon_entry = (not e_id or entry.get('auto_adopted')
                                         or e_id.startswith(('auto-adopted-', 'visible-pid-')))
                        if is_anon_entry or jid.startswith('visible-pid-'):
                            idx = i
                            break
            merged = _lc.apply_runtime_job_fields(dict(cur[idx]) if idx is not None else {}, job, 'event-wait')
            if idx is not None and cur[idx] == merged:
                return
            if idx is not None:
                cur[idx] = merged
            else:
                cur.append(merged)
            atomic(lj_path, cur)

    def adopt_visible_pid(self, pid):
        now = self.identity(pid)
        if not now or now["state"] in ("Z", "X") or pid in self.ancestors():
            return None
        if now["uid"] != getattr(os, "getuid", lambda: now["uid"])():
            return None
        proc = self.proc_root / str(pid)
        try:
            command = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            return None
        roots = self.allowed_roots()
        related = any(re.search(re.escape(str(root)) + r"(?=[/\\]|\s|$)", command) for root in roots)
        if not related:
            try:
                cwd = (proc / "cwd").resolve(strict=True)
            except OSError:
                return None
            related = any(cwd == root or root in cwd.parents for root in roots)
        if not related:
            return None  # Not demonstrably this project's producer.
        job = {"job_id": "visible-pid-%s-%s" % (pid, now["start"]),
               "pid": pid, "start": now["start"], "done_files": [], "failed_files": [],
               "label": "Exact project-owned producer referenced by status command"}
        with locked(self.state / "jobs.lock"):
            jobs = self.jobs()
            same = next((j for j in jobs if j["pid"] == pid and str(j["start"]) == now["start"]), None)
            if same:
                return same
            jobs.append(job)
            atomic(self.state / "jobs.json", jobs)
        self.emit("visible_producer_adopted", job_id=job["job_id"], pid=pid, start=now["start"])
        self._sync_to_lemvo_jobs(job)
        return job

    def resolve(self, event):
        inp = event.get("tool_input", {})
        jobs = self.jobs()
        if event.get("tool_name") == "TaskOutput":
            task_id = inp.get("task_id") or inp.get("taskId")
            return [j for j in jobs if task_id and (j["job_id"] == task_id or task_id in j.get("task_ids", []))]
        command = inp.get("command", "")
        pids = self.explicit_pids(command)
        selected = [j for j in jobs if int(j["pid"]) in pids]
        for pid in pids - {int(j["pid"]) for j in selected}:
            now = self.identity(pid)
            if not now or now["state"] in ("Z", "X"):
                # Nothing is waited on or killed: report the explicit status
                # query's dead producer immediately and remove its needless sleep.
                selected.append({"job_id": "observed-dead-pid-" + str(pid), "pid": pid,
                                 "start": now["start"] if now else "0",
                                 "done_files": [], "failed_files": []})
                continue
            job = self.adopt_visible_pid(pid)
            if job:
                selected.append(job)
        if selected:
            return selected
        if pids:
            return []  # Explicit unrelated live PID is not an excuse to wait on another job.
        scores = {}
        for job in jobs:
            score = max((self.path_score(q, Path(m).resolve())
                         for q in self.command_paths(command)
                         for m in job.get("done_files", []) + job.get("failed_files", [])), default=0)
            if score:
                scores[job["job_id"]] = score
        if not scores:
            return []
        best = max(scores.values())
        winners = [j for j in jobs if scores.get(j["job_id"]) == best]
        return winners if len(winners) == 1 else []  # No all-fleet/unrelated fallback.

    def _wait_event(self, job):
        """Map a raw signal to the same durable publication used by both owners."""
        raw = self.event(job)
        if raw is None:
            return None
        je = _lc.load_sibling(__file__, 'job-events.py', _EVENT_HELPERS)
        entry = _lc.apply_runtime_job_fields(dict(job), job, 'event-wait')
        entry['result_files'] = self._declared_result_files(job)
        registry = read(self.root / '.lemvo-jobs.json', [])
        for j in registry if isinstance(registry, list) else ():
            if (isinstance(j, dict) and job['job_id'] == j.get('job_id')
                    and str(job.get('pid')) == str(j.get('pid'))
                    and str(job.get('start')) == str(j.get('pid_start'))):
                entry.update({k: j[k] for k in ('run_id', 'attempt_id', 'project_uid', 'attempt_uid', 'run_uid',
                                               'arm_id', 'requested_config') if j.get(k) is not None})
                break
        row = je.classify(entry)
        pairs = je.publish([row], self.root / '.lemvo-receipts', [entry])
        pair = pairs.get(je.terminal_identity(row))
        if pair is None:
            return None
        path, rec = pair
        state = ('completed' if rec['status'] == 'succeeded' else
                 'failed' if rec['status'] == 'failed' and je.confirmable(rec) else 'producer_exited')
        raw.update(state=state, event_key=rec['event_key'], receipt_file=path.name,
                   consumed=bool(rec.get('consumed')))
        return raw

    def wait(self, hook_event, jobs, kind):
        token = str(hook_event.get("tool_use_id") or hook_event.get("toolUseID") or
                    hashlib.sha256(json.dumps({"session": hook_event.get("session_id"),
                                              "agent": hook_event.get("agent_id"),
                                              "kind": kind, "jobs": [[j["job_id"], j["pid"], j["start"]]
                                                                       for j in jobs]}, sort_keys=True).encode()).hexdigest()[:24])
        token = re.sub(r"[^A-Za-z0-9_.-]", "_", token)
        path = self.state / "waits" / (token + ".json")
        previous = read(path, {})
        has_tool_id = hook_event.get('tool_use_id') or hook_event.get('toolUseID')
        if has_tool_id and previous.get("state") == "terminal":
            return previous["terminal"]
        process = self.identity(os.getpid())
        # One snapshot. A producer finishing between two scans must not vanish
        # from both the ready set and the active set.
        snapshot = [(job, self._wait_event(job)) for job in jobs]
        initial_terminal = [value for _, value in snapshot if value]
        fresh_terminal = [value for value in initial_terminal
                          if not value.get('consumed') and not self.delivered_path(hook_event, jobs, value).exists()]
        active = [job for job, value in snapshot if value is None]
        spec = {"pid": os.getpid(), "start": process["start"] if process else None,
                "session_id": hook_event.get("session_id"), "agent_id": hook_event.get("agent_id"),
                "job_ids": [j["job_id"] for j in jobs], "created": time.time(),
                "state": "waiting", "hook": kind, "tool_use_id": token,
                "initial_terminal": initial_terminal}
        atomic(path, spec)
        self.emit("wait_started", **spec)
        while True:
            if any((self.root / name).exists() for name in ("PAUSE", "STOP", "CAMPAIGN-DONE")) or (self.state / "PAUSE").exists():
                terminal = {"state": "user_paused"}
                break
            # A fresh completed result must reach the model even while another
            # producer is running. Only a previously delivered result is old.
            if fresh_terminal:
                terminal = fresh_terminal[0]
                break
            terminal = next(filter(None, (self._wait_event(j) for j in active)), None)
            if terminal and terminal.get('consumed'):
                active = [j for j in active if j['job_id'] != terminal['job_id']]
                terminal = None
            if not active:
                terminal = {"state": "already_delivered" if initial_terminal else "no_jobs",
                            "job_ids": [job['job_id'] for job in jobs]}
            if terminal:
                break
            time.sleep(self.interval)
        spec.update(state="terminal", terminal=terminal, ended=time.time())
        atomic(path, spec)
        if terminal.get('job_id'):
            td = os.environ.get('LEMVO_TURN_DIR')
            if td and terminal.get('receipt_file'):
                turn = (self.root / td).resolve()
                rec = read(self.root / '.lemvo-receipts' / terminal['receipt_file'])
                je = _lc.load_sibling(__file__, 'job-events.py', _EVENT_HELPERS)
                if (turn.is_dir() and self.root in turn.parents and isinstance(rec, dict)
                        and je.confirmable(rec) and rec.get('event_key') == terminal['event_key']):
                    je.record_observed(turn, rec, terminal['event_key'])
            atomic(self.delivered_path(hook_event, jobs, terminal), terminal)
        self.emit("wait_terminal", wait_id=token, session_id=spec["session_id"],
                  agent_id=spec["agent_id"], **terminal)
        return terminal

    def delivered_path(self, hook_event, jobs, event):
        job = next((j for j in jobs if j['job_id'] == event.get('job_id')), {})
        scope = [hook_event.get('session_id'), hook_event.get('agent_id')]
        if event.get('event_key'):
            signature = hashlib.sha256(json.dumps([scope, event['event_key']]).encode()).hexdigest()
            return self.state / 'delivered' / (signature + '.json')
        markers = []
        for name in event.get('files', []):
            try:
                value = Path(name).stat()
                markers.append([name, value.st_mtime_ns, value.st_size])
            except OSError:
                markers.append([name, None, None])
        payload = [scope, job.get('job_id'), job.get('pid'), job.get('start'), event.get('state'), markers]
        signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return self.state / 'delivered' / (signature + '.json')

    def register(self, pid, start=None, job_id=None, done=None, failed=None,
                 task_ids=None, done_format='auto', run_uid=None, attempt_uid=None,
                 arm_id=None, project_uid=None):
        now = self.identity(pid)
        if not now or now['state'] in ('Z', 'X') or now['uid'] != os.getuid():
            raise ValueError('A live producer owned by the current user is required')
        if start is not None and str(start) != now['start']:
            raise ValueError('Producer identity changed')
        if int(pid) in self.ancestors():
            raise ValueError('Cannot register an ancestor as its own wait dependency')
        # Explicit registration binds an exact identity chosen by the caller.
        # It never sends signals or starts a producer. Markers stay inside this
        # project or an explicitly configured allowed root.
        def paths(values):
            result = []
            for value in values or []:
                p = Path(value)
                p = p.resolve() if p.is_absolute() else (self.root / p).resolve()
                if not any(p == root or root in p.parents for root in self.allowed_roots()):
                    raise ValueError('Marker outside the configured project roots')
                result.append(str(p))
            return result
        job = dict(job_id=job_id or 'registered-%s-%s' % (pid, now['start']),
                   auto_job_id=not bool(job_id),
                   pid=int(pid), start=now['start'], done_files=paths(done),
                   failed_files=paths(failed), task_ids=task_ids or [], done_format=done_format,
                   registered_at=time.time())
        with locked(self.state / 'jobs.lock'):
            jobs = self.jobs()
            old = next((j for j in jobs if j['job_id'] == job['job_id']), None)
            if old and (old['pid'] != job['pid'] or str(old['start']) != job['start']):
                raise ValueError('job_id already belongs to a different producer; use a new id')
            # Only a per-producer launcher may pass its binding implicitly. A
            # model turn can register unrelated jobs and must not label them all
            # with one inherited run/attempt.
            scoped = (os.environ.get('LEMVO_JOB_ID') == job['job_id'] or
                      os.environ.get('LEMVO_JOB_PID') == str(pid))
            supplied = dict(run_uid=run_uid, attempt_uid=attempt_uid,
                            arm_id=arm_id, project_uid=project_uid)
            mirrors = read(self.root / '.lemvo-jobs.json', [])
            bound = [old] if old else []
            if isinstance(mirrors, list):
                bound.extend(j for j in mirrors if isinstance(j, dict)
                             and job['job_id'] in (j.get('job_id'), j.get('run_id'))
                             and str(j.get('pid')) == str(pid)
                             and str(j.get('pid_start') or j.get('start')) == str(job['start']))
            for key in _lc.JOB_BINDING_KEYS:
                prior = next((j[key] for j in bound if j.get(key)), None)
                value = supplied[key] or (os.environ.get('LEMVO_' + key.upper()) if scoped else None)
                if prior and supplied[key] and str(prior) != str(supplied[key]):
                    raise ValueError('Cannot rebind ' + key + ' for the same producer')
                if prior or value:
                    job[key] = prior or value
            jobs = [j for j in jobs if j['job_id'] != job['job_id']] + [job]
            atomic(self.state / 'jobs.json', jobs)
        self.emit('producer_registered', job_id=job['job_id'], pid=job['pid'], start=job['start'])
        self._sync_to_lemvo_jobs(job)
        return job

    def hook(self, event):
        name = event.get("hook_event_name")
        if name == "PreToolUse":
            tool = event.get("tool_name")
            rest = None
            if tool == "Bash":
                rest = self.status_poll(event.get("tool_input", {}).get("command", ""))
                if rest is None:
                    return {}
            elif tool != "TaskOutput":
                return {}
            jobs = self.resolve(event)
            if not jobs:
                return {}
            terminal = self.wait(event, jobs, "pretool")
            if terminal["state"] == "user_paused":
                return {"continue": False, "stopReason": "Explicit user PAUSE ended the CPU event wait."}
            out = {"hookEventName": "PreToolUse",
                   "additionalContext": "CPU event wait ended: " + json.dumps(terminal) +
                   ". Inspect this real terminal event once; process exit is not success."}
            if rest is not None:
                updated = dict(event.get("tool_input", {}))
                updated["command"] = rest  # Original harmless inspection runs once, without another timer.
                out["updatedInput"] = updated
            return {"hookSpecificOutput": out}
        if name in ("Stop", "SubagentStop"):
            message = event.get("last_assistant_message", "")
            matches = re.findall(r"<runtime_wait>\s*(.*?)\s*</runtime_wait>", str(message), re.S)
            if len(matches) != 1:
                return {}
            spec = read_json_string(matches[0])
            if not isinstance(spec, dict) or spec.get("independent_work_pending") is not False:
                return {}
            ids = spec.get("job_ids")
            if not isinstance(ids, list) or not ids:
                return {}
            jobs = [j for j in self.jobs() if j["job_id"] in ids]
            if len(jobs) != len(set(ids)):
                return {}
            terminal = self.wait(event, jobs, "stop")
            if terminal['state'] in ('already_delivered', 'no_jobs'):
                return {}
            key = self.delivered_path(event, jobs, terminal).stem
            receipt = self.state / "stop_delivered" / (key + ".json")
            atomic(receipt, terminal)
            if terminal["state"] == "user_paused":
                return {}
            return {"decision": "block", "reason": "A real registered CPU-watched job became terminal: " +
                    json.dumps(terminal) + ". Continue the SAME original scientific session now; inspect once and preserve completed work."}
        return {}


def read_json_string(value):
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["hook", "register", "status", "wait"], nargs="?", default="hook")
    parser.add_argument("--root", default=os.environ.get("RUNTIME_EVENTS_ROOT", str(Path(__file__).resolve().parents[1])))
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--start', help='Optional expected /proc start ticks')
    parser.add_argument('--job-id', action='append', default=[])
    parser.add_argument('--run-uid')
    parser.add_argument('--attempt-uid')
    parser.add_argument('--arm-id')
    parser.add_argument('--project-uid')
    parser.add_argument('--done', action='append', default=[])
    parser.add_argument('--failed', action='append', default=[])
    parser.add_argument('--task-id', action='append', default=[])
    parser.add_argument('--done-format', choices=['auto', 'json', 'file'], default='auto')
    args = parser.parse_args()
    runtime = Runtime(args.root, interval=args.interval)
    if args.mode != 'hook':
        try:
            if args.mode == 'register':
                if args.pid is None or len(args.job_id) > 1:
                    parser.error('register requires --pid and at most one --job-id')
                output = runtime.register(args.pid, args.start, args.job_id[0] if args.job_id else None,
                                          args.done, args.failed, args.task_id, args.done_format,
                                          args.run_uid, args.attempt_uid, args.arm_id, args.project_uid)
            else:
                jobs = runtime.jobs()
                if args.job_id:
                    jobs = [j for j in jobs if j['job_id'] in args.job_id]
                    if len(jobs) != len(set(args.job_id)):
                        raise ValueError('Unknown registered job_id')
                if args.mode == 'wait':
                    if not jobs:
                        raise ValueError('No identified jobs to wait on')
                    output = runtime.wait({}, jobs, 'explicit')
                else:
                    output = [dict(job=j, terminal=runtime.event(j)) for j in jobs]
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps(output, ensure_ascii=False), flush=True)
        return
    try:
        output = runtime.hook(json.load(sys.stdin))
    except Exception as error:
        runtime.emit("hook_error", error=type(error).__name__)
        output = {}  # No scientific admission/denial and no retry-forcing hook failure.
    print(json.dumps(output, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
