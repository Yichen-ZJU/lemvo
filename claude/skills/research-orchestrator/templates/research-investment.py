"""Bounded retrospective for a research decision. No scores, actions or stored state."""
from collections import Counter, deque
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import lemvo_common as lc

_TURN = re.compile(r't\d{8}T\d{6}Z-[\w-]+')
_SOURCE_N = re.compile(r'(?:n_(?:independent_)?sources|(?:independent_)?source_count|'
                       r'n_independent_units|n_source_[a-z]+_total)')
_LEDGER = re.compile(r'(?:experiments\.jsonl|ledger|台账)[` :：]*(\d{1,12})'
                     r'((?:\s*(?:→|->)\s*\d{1,12}){1,6})(?![.\d])', re.I)
_MENTION = re.compile(r'(?<![\d./])(\d{1,9})\s*(?:个?源[\u4e00-\u9fff]|source(?:s\b|\s+[a-z]+s\b))', re.I)
_CACHE = {}


def _count(x):
    return type(x) is int and 0 <= x < 10 ** 12


def _utc(value):
    if not isinstance(value, str) or not value.endswith(('Z', '+00:00')):
        return None
    try:
        return datetime.strptime(value[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, OSError, OverflowError):
        return None


def _settled(td, read, invalid):
    root = Path.cwd() / 'turns'
    if (td.parent != root or not _TURN.fullmatch(td.name) or not root.is_dir()
            or root.is_symlink() or td.is_symlink() or '..' in td.parts):
        return
    cut = datetime.strptime(td.name[:17], 't%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
    prior = sorted((p for p in root.iterdir() if p.name[:17] < td.name[:17]
                    and _TURN.fullmatch(p.name)), reverse=True)
    for path in prior[:24]:
        if path.is_symlink():
            continue
        marker = read(path/'work-settlement.json', 65536)
        if (marker.get('turn_id') != path.name or marker.get('successful') is not True
                or marker.get('promoted') is not True):
            continue
        when = _utc(marker.get('recorded_utc'))
        if marker.get('recorded_utc') and (when is None or when >= cut):
            continue
        row = read(path/'work-result.json', 512 * 1024)
        if (row.get('turn_id') != path.name or row.get('status') not in ('completed', 'partial', 'waiting')
                or row.get('engine_rc', 0) != 0 or row.get('invalid') or row.get('invalid_observation')
                or invalid(row) or (row.get('recorded_utc') and (_utc(row['recorded_utc']) or cut) >= cut)):
            continue
        yield path, row, when


def _ledger(d):
    # A producer's consistency check does not authenticate the ledger.
    for before, after, delta in [('ledger_rows_before', 'ledger_rows_after', 'ledger_n_added'),
                                 ('n_pre_existing_rows', 'ledger_total_rows', 'n_appended'),
                                 ('n_before', 'n_after', 'n_added')]:
        a, b = d.get(before), d.get(after)
        if _count(a) and _count(b) and (delta not in d or (_count(d[delta]) and b-a == d[delta])):
            return a, b


def _artifacts(row, when, read, budget):
    # A handoff file can later be overwritten. Skip newer files or undated settlements.
    refs = row.get('artifact_refs')
    if not when or not isinstance(refs, list):
        return
    seen = set()
    for ref in refs[:24]:
        if budget[0] <= 0 or budget[1] <= 0:
            break
        name = ref.get('path') if isinstance(ref, dict) else ref
        if not isinstance(name, str) or not name.endswith('.json') or len(name) > 512:
            continue
        p = Path(name)
        if (p in seen or p.anchor or '..' in p.parts or Path('.lemvo-delivery') in p.parents
                or Path('logs/batches') in p.parents or Path('turns') in p.parents):
            continue
        budget[1] -= 1
        try:
            path = Path.cwd()/p
            if path.resolve() != path or not path.is_file():
                continue
            st = path.stat()
            if (st.st_nlink != 1 or st.st_mtime >= when + 1
                    or st.st_size > min(4 * 1024 ** 2, budget[0])):
                continue
            budget[0] -= st.st_size
            seen.add(p)
            doc = read(path, st.st_size)
            if doc and path.stat().st_mtime_ns == st.st_mtime_ns:
                yield doc
        except (OSError, ValueError, RuntimeError):
            continue


def _sources(doc, counts, cohorts, usable):
    # Inspect only explicit provenance fields. Never use the row count, split
    # label, generic n, claims or code digest as a proxy for independent units.
    queue = deque([doc])
    for _ in range(16000):
        if not queue:
            break
        part = queue.popleft()
        if isinstance(part, list):
            queue.extend(v for v in part[:1024] if isinstance(v, (dict, list)))
        elif isinstance(part, dict):
            if not usable(part):
                continue
            name = part.get('metric_name', part.get('name'))
            if isinstance(name, str) and _SOURCE_N.fullmatch(name) and _count(part.get('value')):
                counts.append(part['value'])
            for k, v in part.items():
                if isinstance(v, (dict, list)):
                    queue.append(v)
                elif _count(v) and _SOURCE_N.fullmatch(k):
                    counts.append(v)
            dataset = part.get('dataset_id') or part.get('dataset')
            ids = part.get('independent_source_ids') or part.get('source_ids')
            if (isinstance(dataset, str) and dataset.strip() and isinstance(ids, list)
                    and 0 < len(ids) <= 10000 and all(
                        type(i) is int or (isinstance(i, str) and i.strip()) for i in ids)):
                scope = (dataset, part.get('source_unit'), part.get('split'))
                if all(x is None or isinstance(x, str) for x in scope):
                    cohorts.setdefault(scope, set()).update(ids)


def _measurement_turn(row):
    # An unreadable result is missing provenance, not a gap we can skip.
    if row.get('metrics') or row.get('measurement_sources') or row.get('observation_uids'):
        return True
    refs = row.get('artifact_refs')
    for ref in refs if isinstance(refs, list) else ():
        name = ref.get('path') if isinstance(ref, dict) else ref
        if isinstance(name, str) and name.lower().endswith(('.json', '.jsonl')):
            return True
    scope = row.get('evidence_scope')
    summary = row.get('summary')
    return (bool(scope) and not isinstance(scope, str)
            or isinstance(scope, str) and _MENTION.search(scope[:1600])
            or isinstance(summary, str) and _LEDGER.search(summary[:12000]))


def _project(td, read):
    ev = lc.load_sibling(lc.__file__, 'research-evidence.py', _CACHE)
    usable = lc.load_sibling(lc.__file__, 'research-material.py', _CACHE).reviewable
    status, actions = Counter(), Counter()
    budget = [8 * 1024 ** 2, 48]
    history, plans, ledgers, mentions, counts, samples = [], [], [], [], [], []
    for path, row, when in _settled(td, read, ev.invalid):
        status[row['status']] += 1
        plan = read(path/'context-plan.json', 512 * 1024)
        if (plan.get('turn_id') == path.name and plan.get('schema') == 'lemvo-context-plan'
                and not plan.get('strategy_issue') and _count(plan.get('macro_review_exp_count'))):
            plans.append(plan['macro_review_exp_count'])
            if plan.get('lens_mode') in ('discovery', 'evolution'):
                actions[plan['lens_mode'] + '_dispatches'] += 1
        if row.get('handled_events'):
            actions['reported_event_turns'] += 1
        if row.get('metrics'):
            actions['reported_metric_turns'] += 1
        if row.get('presented_colleague_key'):
            actions['review_relay_turns'] += 1
        if row.get('settled_source_id'):
            actions['code_snapshot_turns'] += 1
        cohorts = {}
        docs = [row.get('metrics'), row.get('evidence_scope')]
        docs.extend(_artifacts(row, when, read, budget))
        spans = set()
        current = set()
        for doc in docs:
            if not isinstance(doc, (dict, list)) or (isinstance(doc, dict) and not usable(doc)):
                continue
            _sources(doc, counts, cohorts, usable)
            if isinstance(doc, dict):
                fingerprint = doc.get('sample_fingerprint')
                unit = doc.get('source_unit')
                if (isinstance(fingerprint, str) and re.fullmatch('[0-9a-f]{16,128}',fingerprint)
                        and isinstance(unit,str) and unit):
                    current.add((unit,fingerprint))
                for item in [doc.get('ledger'), doc.get('ledger_verification')] + (
                        [doc] if 'ledger_rows_before' in doc or 'ledger_total_rows' in doc else []):
                    if usable(item):
                        span = _ledger(item)
                        if span:
                            spans.add(span)
        if len(spans) == 1:
            ledgers.append(('reported', spans.pop()))
        elif not spans and isinstance(row.get('summary'), str):
            match = _LEDGER.search(row['summary'][:12000])
            if match:
                ledgers.append(('mentioned', (int(match[1]), int(re.findall(r'\d+', match[2])[-1]))))
        scope = row.get('evidence_scope')
        if isinstance(scope, str):
            mentions.extend(set(map(int, _MENTION.findall(scope[:1600]))))
        samples.append(current)
        if len(history) < 2 and (cohorts or _measurement_turn(row)):
            history.append((len(samples), cohorts))
        if len(samples) == 12:
            break
    if not samples:
        return {}
    data = dict(settled_turns=dict(status), new_independent_sources='unknown')
    comparable = [next(iter(x)) for x in samples if len(x)==1]
    if len(comparable)>1 and len({x[0] for x in comparable})==1:
        data['reported_sample_fingerprints'] = dict(turns=len(comparable),distinct=len(set(comparable)))
    if ledgers:
        kind, (a, b) = ledgers[0]
        data[kind + '_ledger_rows'] = dict(before=a, after=b, change=b-a)
        if len(ledgers) > 1:
            data['earliest_mentioned_ledger_rows'] = ledgers[-1][1][0]
    if counts:
        data['reported_source_count_fields'] = dict(seen=len(counts), low=min(counts), high=max(counts))
    if mentions:
        data['unverified_scope_source_n'] = dict(mentions=len(mentions), low=min(mentions), high=max(mentions))
    if len(history) == 2:
        (new_age, new), (old_age, old) = history
        if len(new) == 1 and new.keys() == old.keys():
            key = next(iter(new))
            latest, prior = new[key], old[key]
            overlap = dict(before=len(prior), after=len(latest), reused=len(prior & latest),
                           new_to_prior=len(latest - prior))
            if old_age == 2:
                data['reported_source_ids_last_two_turns'] = overlap
            else:
                data['reported_source_ids_across_turns'] = dict(overlap, settled_turns_ago=[old_age, new_age])
    if len(plans) > 1:
        data['controller_completed_at_dispatch'] = dict(first=plans[-1], last=plans[0], change=plans[0]-plans[-1])
    if actions:
        data['activity'] = dict(actions)
    return data


def investment(td, limit=650, reader=None):
    """Read at most twelve promoted turns. Never emit paths, IDs or free text."""
    if type(limit) is not int or limit < 2:
        return {}
    try:
        read = reader or lc.load_sibling(lc.__file__, 'research-colleague.py', _CACHE)._read_local
        out = {}
        for key, value in _project(Path(td).absolute(), read).items():
            candidate = dict(out, **{key: value})
            if len(json.dumps(candidate, separators=(',', ':')).encode('utf8')) <= limit:
                out = candidate
        return out
    except (OSError, ValueError, RuntimeError, OverflowError, ImportError, AttributeError, TypeError):
        return {}
