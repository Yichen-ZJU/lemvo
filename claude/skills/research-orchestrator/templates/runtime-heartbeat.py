#!/usr/bin/env python3
"""Surface CPU hook waits and observe live request context without model calls."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import stat
import sys
import time


def identity(pid):
    try:
        fields = Path('/proc/%s/stat' % int(pid)).read_text().rsplit(')', 1)[1].split()
        return fields[19] if fields[0] not in ('Z', 'X') else None
    except (OSError, ValueError, IndexError, TypeError):
        return None


def active_waits(root):
    active = []
    for path in (Path(root) / '.runtime-events' / 'waits').glob('*.json'):
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(value, dict):
                continue
            pid = value.get('pid', value.get('hook_pid'))
            start = value.get('start', value.get('hook_start'))
            if value.get('state') == 'waiting' and pid and identity(pid) == str(start):
                active.append(path.stem)
        except (OSError, ValueError, UnicodeError):
            pass
    return active


def registry_adapter(root):
    """Adopt real native/.lemvo jobs for hooks even without a native owner."""
    source = Path(__file__).resolve().with_name('native-event-owner.py')
    if not source.exists():
        source = source.with_name('native_event_owner.py')
    try:
        spec = importlib.util.spec_from_file_location('runtime_cpu_job_registry', str(source))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        state_path = Path(root) / '.runtime-events/native_owner_state.json'
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        engine = state.get('engine', 'claude') if isinstance(state, dict) else 'claude'
        return module.Owner(root, engine=engine)
    except (OSError, ValueError, ImportError, AttributeError, TypeError):
        return None


class LiveContext:
    """Tail the active CLI trace. Settlement still owns the authoritative summary."""

    CHUNK = 512 * 1024
    MAX_LINE = 256 * 1024
    MAX_IDS = 4096

    def __init__(self, td, work):
        self.source = Path(td) / 'engine-stdout.jsonl'
        self.target = Path(td) / 'request-context-live.json'
        self.work = work
        plan = work.load(Path(td) / 'context-plan.json', {})
        policy = plan.get('policy') if isinstance(plan, dict) else None
        limit = policy.get('max_context_tokens') if isinstance(policy, dict) else None
        self.limit = limit if type(limit) is int and limit > 0 else work.DEFAULT_POLICY['max_context_tokens']
        self.last = None
        self.reset(None)

    def reset(self, key):
        self.key = key
        self.pos = self.line = 0
        self.partial = b''
        self.skipping = self.windowed = False
        self.observer = self.work.RequestContextObserver()

    def poll(self):
        st = self.source.stat()
        if not stat.S_ISREG(st.st_mode):
            return
        key = st.st_dev, st.st_ino
        if self.key != key or st.st_size < self.pos:
            self.reset(key)
        elif st.st_size == self.pos:
            return
        with self.source.open('rb') as stream:
            stream.seek(self.pos)
            block = stream.read(self.CHUNK)
            self.pos = stream.tell()
        lines = (self.partial + block).split(b'\n')
        self.partial = lines.pop()
        for raw in lines:
            self.line += 1
            if self.skipping or len(raw) > self.MAX_LINE:
                self.skipping = False
                continue
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            obs = self.observer
            if max(len(obs.order), len(obs.samples), len(obs.active)) >= self.MAX_IDS:
                # Only the live display has a bounded window. Never advertise
                # the tail as a full-turn cumulative value after eviction.
                self.windowed = True
                self.observer = self.work.RequestContextObserver()
                # Eviction can fall between message_start and message_delta.
                # Keep the active stream association, not the retired counts.
                if len(obs.active) < self.MAX_IDS:
                    self.observer.active = obs.active
                elif None in obs.active:
                    self.observer.active[None] = obs.active[None]
                for parent, mid in self.observer.active.items():
                    if mid:
                        self.observer.parents[mid] = parent
            self.observer.feed(event, self.line)
        if self.skipping or len(self.partial) > self.MAX_LINE:
            self.skipping = True
            self.partial = b''
        snapshot = self.observer.snapshot(self.source)
        if not snapshot and self.last is None:
            return
        snapshot = snapshot or {}
        if self.windowed:
            snapshot.update(live_windowed=True, observed_total_input_tokens=None,
                            observed_requests=None, peak_input_tokens=None)
        latest = snapshot.get('latest_input_tokens') or 0
        snapshot.update(handoff_suggested=latest >= self.limit, max_context_tokens=self.limit)
        if snapshot != self.last:
            self.work.atomic(self.target, snapshot)
            self.last = snapshot


def live_context(root):
    td = os.environ.get('LEMVO_TURN_DIR')
    if not td:
        return None
    try:
        source = Path(__file__).resolve().with_name('work-unit.py')
        spec = importlib.util.spec_from_file_location('runtime_context_observer', str(source))
        work = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(work)
        return LiveContext(Path(root) / td, work)
    except Exception:
        # Optional telemetry must never disable actual CPU-wait heartbeats.
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--parent', type=int, required=True)
    parser.add_argument('--interval', type=float, default=30)
    args = parser.parse_args()
    start = identity(args.parent)
    registry = registry_adapter(args.root)
    live = live_context(args.root)
    next_sample = 0
    while start and identity(args.parent) == start:
        if registry is not None:
            try:
                registry.jobs()  # Pure CPU registry reconciliation, never .run().
            except Exception:
                pass
        waits = active_waits(args.root)
        if waits:
            sys.stderr.write('[runtime-events] CPU terminal-event wait active; no model polling; waits=' + ','.join(waits[:4]) + '\n')
            sys.stderr.flush()
        until = time.monotonic() + max(.05, args.interval)
        while time.monotonic() < until:
            if identity(args.parent) != start:
                return
            if live is not None and time.monotonic() >= next_sample:
                try:
                    live.poll()
                except Exception:
                    pass  # No stderr activity, wakeups or watchdog signals from usage.
                next_sample = time.monotonic() + 1
            time.sleep(min(.2, max(.001, until - time.monotonic())))


if __name__ == '__main__':
    main()
