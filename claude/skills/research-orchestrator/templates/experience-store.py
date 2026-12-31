#!/usr/bin/env python3
"""Local, rebuildable method index. Per-source settlement refresh is opt-in.

The space descriptor, annotation files and DB belong to the authorized local
operator. They are never read from a project instruction or uploaded by Lens.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from contextlib import closing

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as lc

_CACHE = {}


def _hash(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf8')).hexdigest()


def _utc(value):
    if value is None:
        return time.time()
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
            return datetime.datetime.strptime(text, '%Y-%m-%d').replace(
                tzinfo=datetime.timezone.utc).timestamp()
        # Python 3.6 accepts offsets in +HHMM form only.
        text = re.sub(r'Z$', '+0000', text)
        text = re.sub(r'([+-]\d{2}):(\d{2})$', r'\1\2', text)
        fmt = '%Y-%m-%dT%H:%M:%S' + ('.%f' if '.' in text else '') + '%z'
        return datetime.datetime.strptime(text, fmt).timestamp()
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError('non-finite cutoff')
    return float(value)


def _external(name):
    path = Path(name)
    if not path.is_absolute() or path.as_posix().startswith('//') or path.is_symlink():
        raise ValueError('absolute, local, non-symlink path required')
    return path.resolve()


def _read(path):
    return json.loads(path.read_text(encoding='utf8'))


def _space(space=None):
    config = _external(space or os.environ.get('LEMVO_EXPERIENCE_SPACE', ''))
    obj = _read(config)
    db = config.with_suffix('.sqlite3')
    if db == config or db.is_symlink():
        raise ValueError('invalid database path')
    if obj.get('mode') not in ('on', 'shadow'):
        return db, 'off', 0, {}
    ttl = float(obj.get('ttl_seconds', 30 * 86400))
    if not math.isfinite(ttl) or ttl <= 0:
        raise ValueError('invalid freshness interval')
    projects = {}
    for project in obj['projects']:
        if project.get('read') is not True and project.get('write') is not True:
            continue
        root = _external(project['root'])
        if config == root or root in config.parents:
            raise ValueError('space must be outside all projects')
        identity = root / '.lemvo-project-id.json'
        if identity.is_symlink():
            raise ValueError('project identity may not be a symlink')
        ids = _read(identity) if identity.is_file() else {}
        family = str(project.get('family') or '').strip()
        providers = project.get('providers')
        if not family or not isinstance(providers, list) or root in projects:
            raise ValueError('each project needs a unique root, family and providers')
        uid = ids.get('project_uid')
        opaque = _hash(['project', uid or project.get('id') or os.path.normcase(str(root))])[:24]
        if any(other['key'] == opaque for other in projects.values()):
            raise ValueError('project identity is not unique')
        lineage = {_hash(x) for x in (uid, ids.get('parent_project_uid'), project.get('id')) if x}
        projects[root] = dict(project, root=root, key=opaque, family=family,
                              uid=uid, lineage=lineage)
    return db, obj.get('mode'), ttl, projects


def _stamp(project):
    root = project['root']
    legacy = root / 'logs/experiments.jsonl'
    files = [legacy] if legacy.exists() or legacy.is_symlink() else []
    batches = ()
    if (root / 'logs/batches').is_dir():
        batches = lc.load_sibling(__file__, 'job-delivery.py', _CACHE).batch_stamp(root)
    if not files and not batches:
        raise ValueError('source file unavailable')
    if project.get('annotations'):
        files.append(_external(project['annotations']))
    stamps = []
    for path in files:
        if path.resolve() != path or not path.is_file():
            raise ValueError('source file unavailable')
        stat = path.stat()
        stamps.append((str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino))
    if batches:
        stamps.append(batches)
    return _hash([stamps, project['family'], project.get('allow_embedded') is True])


def _text(s, size):
    # Only reviewed plain fields can leave the source. Never project raw notes,
    # commands, arbitrary JSON, paths or run identifiers into a shared entry.
    if not isinstance(s, str) or not s.strip() or len(s) > size:
        raise ValueError('unsafe or missing approved text')
    # Syntax commonly found in metric names is plain data. Keep the original
    # text, and check everything outside those spans for sensitive material.
    check = re.sub(r'(?<=\w)@(?:k|\d+)(?![\w.-])', '', s, flags=re.I)
    check = re.sub(r'(?<![\w./-])precision/recall(?![\w/-])', 'ratio', check, flags=re.I)
    check = re.sub(r'(?<=\w)\s*[<>]=?\s*(?=[+-]?(?:\d|\.\d))', ' ', check)
    if re.search(r'[\x00-\x1f\x7f/\\<>$\x60@]|(?:\|\||&&|\$\()'
                 r'|\b(?:ghp_|sk-|Bearer\s)[\w.-]{10,}|(?:\d{1,3}\.){3}\d{1,3}\b', check, re.I):
        raise ValueError('unsafe or missing approved text')
    return ' '.join(s.split())


def _annotations(project, ledger, ev):
    if project.get('annotations'):
        items = _read(_external(project['annotations']))
        if not isinstance(items, list):
            raise ValueError('expected an annotation list')
        for item in items:
            yield item
    if project.get('allow_embedded') is True:
        for row in ledger:
            item = row.get('approved_transfer')
            if not isinstance(item, dict):
                continue
            candidate = row.get('observation_uid') or row.get('exp_id')
            yield dict(item, id=item.get('id') or candidate, pairs=[dict(
                candidate=candidate, baseline=ev.reference_id(row), metric=ev.field(row, 'metric_name'))])


def _available_rows(rows, ev, now):
    """Apply one time cut after consolidation, before seed grouping or alias resolution."""
    available, due = [], None
    for row in rows:
        try:
            when = max((_utc(row[k]) for k in ('recorded_utc', 'timestamp', 'completed_at')
                        if row.get(k) is not None), default=now)
        except (TypeError, ValueError, OverflowError, OSError):
            when = None
        if when is not None and when <= now:
            available.append(row)
        elif ev.invalid(row) or ev.pending(row):
            # The evidence view still needs lifecycle markers to suppress old revisions.
            available.append(row)
        else:
            # Explicit withdrawals also occur on rows without a retracted status.
            # Preserve their effect without passing the unavailable measurement.
            targets = {k: row[k] for k in ('retracts', 'retracted_exp_id', 'retracted_exp_ids',
                                           'invalidates') if row.get(k)}
            if targets:
                available.append(dict(targets, project_uid=ev.field(row, 'project_uid')))
            if when is not None and (due is None or when < due):
                due = when
    return available, due


def _observations(rows, ev):
    # Bind original IDs via the surviving measurement keys, not a row number.
    by_key = {}
    for rec in rows:
        by_key.setdefault(ev.row_key(rec), []).append(rec)
    observations = {}
    for group in ev.comparison_view(rows)['groups']:
        for item in group['rows']:
            key = item['measurement_key']
            matches = by_key[key]
            if len(matches) != 1:
                continue
            rec = matches[0]
            for alias in ev.run_ids(rec):
                observations.setdefault(alias, []).append((rec, group, item))
    return observations


def _resolve(index, pair, arm):
    rows = [(row, group, item) for row, group, item in index.get(pair[arm], ())
            if group['metric_name'] == pair['metric']
            and all(group.get(k) == pair[k] for k in ('dataset', 'split') if pair.get(k))]
    if len(rows) != 1:
        raise ValueError('unresolved, withdrawn or ambiguous observation')
    return rows[0]


def _pair_recipe(ev, group, a, ai, b, bi):
    """Require a measured link and stable treatment identity on both arms."""
    if (group.get('repeated_axis') != 'seed' or ai.get('seed') is None or ai['seed'] != bi['seed']
            or ai.get('reference_measurement_key') != bi['measurement_key']):
        return None

    def recipe(row, item):
        # The evidence view can fall back to a run label for presentation.
        # Never use such a label to infer that two treatments were the same.
        if not ev.field(row, 'family_id', 'method_signature', 'intervention_id', 'method',
                        'branch', 'arm_id', 'arm'):
            return None
        sig = ev._variant_signature(row, {}, item['seed'])
        if not sig['config_recorded'] or not sig['cfg_sig']:
            return None
        return sig['key']

    target = recipe(a, ai), recipe(b, bi)
    if None in target or target[0] == target[1]:
        return None
    return target


def _replication_pattern(index, ev, target, group, metric):
    """Descriptive only. Never extend a comparison beyond its verified recipe."""
    rows = {item['measurement_key']: (row, item) for matches in index.values()
            for row, g, item in matches if g['group_key'] == group['group_key']}
    votes = set()
    seeds = set()
    for row, item in rows.values():
        linked = rows.get(item.get('reference_measurement_key'))
        if not linked or item.get('seed') is None:
            continue
        ref, ri = linked
        if (_pair_recipe(ev, group, row, item, ref, ri) != target
                or metric not in item['metrics'] or metric not in ri['metrics']):
            continue
        d = item['metrics'][metric] - ri['metrics'][metric]
        votes.add((d > 0) - (d < 0))
        seeds.add(item['seed'])
    if len(seeds) < 2:
        return None
    if {-1, 1} <= votes:
        return 'both signs across paired seeds'
    if len(votes) > 1:
        return 'some paired differences were zero'
    return 'same sign across paired seeds' if votes != {0} else 'all paired differences were zero'


def _entry(project, note, index, ev):
    xp = lc.load_sibling(__file__, 'lens-experience.py', _CACHE)
    reversals, unpaired = [], False
    pairs = note['pairs']
    metric = _text(pairs[0]['metric'], 80)
    deltas, keys, scopes, labels, recipes = [], [], set(), set(), set()
    for pair in pairs:
        c, cg, ci = _resolve(index, pair, 'candidate')
        b, bg, bi = _resolve(index, pair, 'baseline')
        # Explicit offline annotation may bind an older unlinked pair, but can
        # never overwrite a conflicting, stale or ambiguous recorded reference.
        declared = ev.reference_id(c)
        linked = c if declared else dict(c, baseline_exp_id=pair['baseline'])
        single = bool(ci.get('unpaired_reference') and declared)
        if (pair['metric'] != metric or cg['group_key'] != bg['group_key']
                or (ci['seed'] != bi['seed'] and not single) or ci['measurement_key'] == bi['measurement_key']
                or not ev.reference_matches(linked, b)
                or (declared and ci.get('reference_measurement_key') != bi['measurement_key'])):
            raise ValueError('incompatible comparison')
        labels.add(cg.get('direction') or 'unknown')
        unpaired = unpaired or single
        reversals.append(xp.opposed(cg, bi, ci, b, c))
        scopes.add(cg['group_key'])
        if note.get('follow_replications') is True:
            recipes.add(_pair_recipe(ev, cg, c, ci, b, bi))
        keys.append((ci['measurement_key'], bi['measurement_key']))
        deltas.append(ci['metrics'][metric] - bi['metrics'][metric])
    candidates, baselines = (set(x) for x in zip(*keys))
    if len(scopes) != 1 or len(candidates) != len(keys) or candidates & baselines:
        raise ValueError('mixed scopes or reused candidate')
    operations = note.get('operations', [])
    if not isinstance(operations, list) or len(operations) > 12:
        raise ValueError('invalid operation tags')
    body = dict(condition=_text(note['condition'], 200), action=_text(note['action'], 300),
                limit=_text(note['limit'], 180),
                operations=sorted(set(_text(token, 64) for token in operations)))
    # Optional reviewed readings share the card's permissions and version. Do
    # not add empty keys to legacy cards, which would invalidate their history.
    for field in ('principle', 'comparison'):
        if field in note:
            body[field] = _text(note[field], 300)
    review = _hash([body, note.get('approval_version')])
    # Freeze the approved anchor proof above. Additional seeds can change the
    # caveat, never re-approve an edited anchor or transfer new free text.
    tracking = len(recipes) == 1 and None not in recipes
    if tracking:
        pattern = _replication_pattern(index, ev, next(iter(recipes)), cg, metric)
        if pattern:
            body['paired_repeats'] = pattern
    sign = ('mixed' if min(deltas) < 0 < max(deltas) else
            'up' if max(deltas) > 0 else 'down' if min(deltas) < 0 else 'equal')
    diff = '%+.4g' % min(deltas)
    if len(deltas) > 1:
        diff += '..%+.4g' % max(deltas)
    support = '%d vs %d ref%s' % (len(deltas), len(baselines), 's' if len(baselines) != 1 else '')
    if unpaired:
        support += ', descriptive only, reference seed unknown'
        body['unpaired'] = True
    body.update(metric=metric, direction=labels.pop(), n=len(deltas), sign=sign,
                evidence='%s Δ%s (%s)' % (metric, diff, support))
    proof = _hash(sorted(keys))
    body['id'] = _hash([project['key'], note['id']])[:20]
    body['version'] = _hash([body, proof])[:20]
    # A retrieval feature is not a change of evidence or approval. Rebuilding
    # the index must not retract or redeliver a previously approved card.
    if all(reversals):
        body['opposed'] = True
    return body, proof, review, bool(recipes) and not tracking


def _compile(project, strategy):
    before = _stamp(project)
    rows = []
    source = project['root'] / 'logs/experiments.jsonl'
    if source.exists():
        if source.resolve() != source or not source.is_file():
            raise ValueError('source file unavailable')
        with source.open('r', encoding='utf8') as fh:
            rows.extend(json.loads(line) for line in fh if line.strip())
    if any(not isinstance(r, dict) for r in rows):
        raise ValueError('invalid source ledger')
    # Use the same lifecycle, revision and withdrawal resolution as the
    # research view, but never import TSV, nested runs or Arbor as approvals.
    rows = [dict(row, _source='experiments.jsonl') for row in rows if strategy.legacy_observation(row)]
    rows.extend(strategy.committed_observations(project['root']))
    project_ids = {r.get('project_uid') for r in rows if r.get('project_uid')}
    if len(project_ids | ({project['uid']} if project['uid'] else set())) > 1:
        raise ValueError('mixed source identities')
    rows = strategy._consolidate_records(rows)
    rows, due = _available_rows(rows, strategy._ev, time.time())
    index = _observations(rows, strategy._ev)
    rejected, result, seen = 0, {}, set()
    for note in _annotations(project, rows, strategy._ev):
        if not isinstance(note, dict) or not note.get('id'):
            continue
        try:
            permission = _hash([project['key'], note['id']])[:20]
            if permission in seen:
                result.pop(permission, None)
                raise ValueError('conflicting approvals')
            seen.add(permission)
            if note.get('approved') is not True:
                continue
            result[permission] = _entry(project, note, index, strategy._ev)
        except (IndexError, KeyError, TypeError, ValueError):
            rejected += 1
    if before != _stamp(project):
        raise ValueError('source changed during build')
    identity = _hash(next(iter(project_ids))) if project_ids else None
    return before, result, rejected, identity, due


def build(space=None):
    """Explicit maintenance batch. Never called by lookup or the controller."""
    path, mode, _, projects = _space(space)
    if mode not in ('on', 'shadow'):
        raise ValueError('space is off')
    strategy = lc.load_sibling(__file__, 'research-strategy.py')
    rejected, unavailable = 0, 0
    sources = {}
    for project in projects.values():
        if project.get('write') is not True:
            continue
        try:
            key = project['key']
            stamp, entries, count, ledger_identity, due = _compile(project, strategy)
            rejected += count
            sources[key] = (stamp, entries, ledger_identity, due)
        except (OSError, ValueError, KeyError, TypeError):
            unavailable += 1
    return _publish(path, sources, rejected, unavailable)


def _publish(path, sources, rejected=0, unavailable=0, only=None):
    # A controller may update its own source only. Full replacement is
    # reserved for the operator's explicit offline build.
    accepted, untracked = [], []
    if not path.exists():
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    with closing(sqlite3.connect(str(path), timeout=0.1 if only else 5.0)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS methods (id TEXT PRIMARY KEY, source TEXT, '
                   'stamp TEXT, available REAL, verified REAL, active INTEGER, '
                   'proof TEXT, review TEXT, body TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS revoked (id TEXT PRIMARY KEY)')
        db.execute('CREATE TABLE IF NOT EXISTS lineage (source TEXT PRIMARY KEY, identity TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS refreshed (source TEXT PRIMARY KEY, stamp TEXT)')
        db.execute('BEGIN IMMEDIATE')
        now = time.time()
        if only:
            if set(sources) != {only['key']} or _stamp(only) != sources[only['key']][0]:
                raise ValueError('source changed during refresh')
            where, args = ' WHERE source=?', (only['key'],)
        else:
            where, args = '', ()
        previously_active = {r[0] for r in db.execute('SELECT id FROM methods' + where +
                             (' AND' if where else ' WHERE') + ' active=1', args)}
        db.execute('UPDATE methods SET active=0' + where, args)
        db.execute('DELETE FROM refreshed' + where, args)
        for source, (stamp, entries, ledger_identity, due) in sources.items():
            db.execute('INSERT OR REPLACE INTO lineage VALUES (?,?)', (source, ledger_identity))
            # Keep the old two-column cache usable by earlier writers. A legacy
            # bare stamp causes a single rescan to discover any deferred rows.
            db.execute('INSERT OR REPLACE INTO refreshed VALUES (?,?)', (source, json.dumps([stamp, due])))
            for card, proof, review, skipped in entries.values():
                key = card['id']
                prior = db.execute('SELECT available, proof, review, body FROM methods WHERE id=?', (key,)).fetchone()
                revoked = db.execute('SELECT 1 FROM revoked WHERE id=?', (key,)).fetchone()
                if revoked or (prior and prior[1] != proof and prior[2] == review):
                    # An old explanation does not approve a corrected measurement.
                    rejected += 1
                    continue
                text = json.dumps(card, sort_keys=True, ensure_ascii=False)
                available = prior[0] if key in previously_active and text == prior[3] else now
                db.execute('INSERT OR REPLACE INTO methods VALUES (?,?,?,?,?,?,?,?,?)',
                           (key, source, stamp, available, now, 1, proof, review, text))
                accepted.append(key)
                if skipped:
                    untracked.append(key)
    return dict(active=len(accepted), ids=sorted(accepted), rejected=rejected, unavailable=unavailable,
                replication_untracked=sorted(untracked))


def refresh_source(root, engine, space=None):
    """Refresh only approved entries at an authorized source, never on read."""
    path, mode, _, projects = _space(space)
    project = projects.get(Path(root).resolve())
    if (mode not in ('shadow', 'on') or not project or project.get('write') is not True
            or project.get('sync_on_settle') is not True or engine not in ('codex', 'claude')
            or engine not in project['providers']):
        return None
    key = project['key']
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='refreshed'").fetchone():
                old = db.execute('SELECT stamp FROM refreshed WHERE source=?', (key,)).fetchone()
                if old and old[0].startswith('['):
                    stamp, due = json.loads(old[0])
                    if stamp == _stamp(project) and (due is None or time.time() < due):
                        return None
    strategy = lc.load_sibling(__file__, 'research-strategy.py', _CACHE)
    stamp, entries, count, identity, due = _compile(project, strategy)
    # Recheck the external authorization after reading a potentially large ledger.
    latest, new_mode, _, authorized = _space(space)
    if latest != path or new_mode != mode or project != authorized.get(project['root']):
        return None
    return _publish(path, {key: (stamp, entries, identity, due)}, count, only=project)


def revoke(key, space=None):
    path, _, _, _ = _space(space)
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as db, db:
        db.execute('INSERT OR IGNORE INTO revoked VALUES (?)', (key,))
        db.execute('UPDATE methods SET active=0 WHERE id=?', (key,))
    return dict(revoked=key)


def lookup(root, engine, as_of=None):
    """Fail closed for optional research material. No creation, network or model."""
    try:
        path, mode, ttl, projects = _space()
        target = projects.get(Path(root).resolve())
        if (mode not in ('on', 'shadow') or not target or target.get('read') is not True
                or not engine or engine not in target['providers']):
            return None
        cutoff = _utc(as_of) if as_of is not None else None
        now = time.time()
        # An archive may retain its original project UID only in the ledger.
        # Read the opaque identity from the same SQLite snapshot as the cards.
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
            db.execute('BEGIN')
            identities = dict(db.execute('SELECT source,identity FROM lineage'))
            for p in projects.values():
                if identities.get(p['key']):
                    p['lineage'].add(identities[p['key']])
            return _lookup(db, projects, target, engine, mode, ttl, now, cutoff)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
        return None


def _lookup(db, projects, target, engine, mode, ttl, now, cutoff):
    group = {target['key']}
    families, lineage = {target['family']}, set(target['lineage'])
    # Include transitive parent/child relationships recorded in this space.
    while True:
        before = len(group)
        for p in projects.values():
            if p['family'] in families or p['lineage'] & lineage or p['key'] in group:
                group.add(p['key'])
                families.add(p['family'])
                lineage.update(p['lineage'])
        if len(group) == before:
            break
    stamps = {}
    for p in projects.values():
        if p['key'] not in group and p.get('write') is True and engine in p['providers']:
            try:
                stamps[p['key']] = _stamp(p)
            except (OSError, ValueError):
                pass
    cards, invalidated, delivered = [], [], None
    for key, source, stamp, available, verified, active, body in db.execute(
            'SELECT id,source,stamp,available,verified,active,body FROM methods ORDER BY id'):
        # Invisible sources must never trigger a retraction notice for
        # another engine or silently consume the authorized correction.
        if cutoff is not None and available >= cutoff:
            continue
        if source not in stamps:
            # A withdrawn or missing source cannot authorize new data. The
            # receiver may only correct an opaque ID it actually saw before.
            if mode == 'on' and cutoff is None:
                if delivered is None:
                    hist = target['root'] / '.lemvo-lens-history.json'
                    history = lc.load_json(hist, {}) if not hist.is_symlink() else {}
                    delivered = (history or {}).get(target['key'], {})
                owner = delivered.get('engine', {}).get(key)
                if key in delivered.get('latest', {}) and (not owner or owner == engine):
                    invalidated.append(key)
            continue
        if (not active or stamps.get(source) != stamp or
                now - verified >= ttl or verified > now):
            invalidated.append(key)
            continue
        cards.append(json.loads(body))
    return dict(mode=mode, project=target['key'], cards=cards, invalidated=invalidated)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('command', choices=('build', 'revoke'))
    cli.add_argument('id', nargs='?')
    cli.add_argument('--space', help='absolute operator JSON path, defaults to LEMVO_EXPERIENCE_SPACE')
    args = cli.parse_args()
    if args.command == 'revoke' and not args.id:
        cli.error('revoke requires an ID')
    try:
        result = build(args.space) if args.command == 'build' else revoke(args.id, args.space)
        print(json.dumps(result, sort_keys=True))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == '__main__':
    main()
