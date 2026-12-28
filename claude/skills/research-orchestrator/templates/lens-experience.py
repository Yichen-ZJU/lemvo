"""Optional local operation or comparison. No research routing or metric updates."""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

import lemvo_common as lc

_HISTORY = '.lemvo-lens-history.json'
_CACHE = {}
# Retrieval vocabulary only. None of these features decides what science to pursue.
_COMMON = frozenset(('a an to the by in out of for when and are with or from into over through '
                     'test use using on only one more than without under other new improve improved '
                     'method model vs experiment training result data metric score accuracy baseline '
                     'comparison compared compare increase decrease higher lower measured control '
                     'change across after before like different same matched both against per task '
                     'effect sample output input checkpoint paired true false loss at that or this '
                     'rate per how will can only if then it near was is be has have may could what').split())


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _terms(value, common=_COMMON):
    out = set()
    for word in re.findall(r'[a-z][a-z0-9]+|[\u3400-\u9fff]+', str(value or '').casefold()):
        if word in common:
            continue
        if word[0] >= '\u3400':
            out.update(word[i:i+2] for i in range(len(word)-1))
        else:
            out.add(word[:-1] if len(word) > 4 and word.endswith('s') and not word.endswith('ss') else word)
    return out


def _operations(values):
    # Keep each declared step separate. Two unrelated steps (even in the same
    # row) must not combine to satisfy a multi-word tag.
    fields = [_terms(v, common=()) for value in values
              for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]
    return dict(operations=set().union(*fields) - _COMMON, operation_fields=fields)


def _role(card, query):
    if _bridge(card, query):
        return 'contrast'
    fields = query.get('operation_fields', [query['operations']])
    for tag in card.get('operations', ()):
        # Keep qualifiers such as "training" or "loss" for the full match,
        # even though these words carry no weight in topic retrieval.
        words = _terms(tag, common=())
        if words & query['operations'] and any(words <= field for field in fields):
            return 'operation'
    return 'comparison'


def _axis_direction(metric, *rows):
    """Never guess that a metric is a benefit or a cost from its spelling."""
    ev = lc.load_sibling(__file__, 'research-evidence.py', _CACHE)
    directions = set()
    for row in rows:
        mapping = ev.field(row, 'metric_directions')
        if isinstance(mapping, dict) and metric in mapping:
            directions.add(str(mapping[metric]).strip().lower())
        if ev.field(row, 'metric_name') == metric and ev.field(row, 'direction'):
            directions.add(str(ev.field(row, 'direction')).strip().lower())
    return {'maximize': 1, 'minimize': -1}.get(next(iter(directions)), 0) if len(directions) == 1 else 0


def _edges(primary, left, right):
    """Numerical movements for a pair already resolved by comparison_view."""
    for other in sorted((left.keys() & right.keys()) - {primary}):
        points = (left.get(primary), right.get(primary), left[other], right[other])
        if all(type(v) in (float, int) for v in points):
            x, y, a, b = points
            if x != y and a != b:
                yield other, (1 if y > x else -1) * (1 if b > a else -1)


def _values(group, item, source):
    # Read secondary values from this exact observation, not the five
    # display columns. Keep the projection's adjudicated primary value.
    ev = lc.load_sibling(__file__, 'research-evidence.py', _CACHE)
    full = ev.obj(ev.field(source, 'metrics'))
    values = {k: ev.finite(v) for k, v in full.items() if isinstance(k, str)}
    primary = group['metric_name']
    values[primary] = item['metrics'][primary]
    return values


def opposed(group, left, right, a, b):
    """Offline retrieval feature. Never export secondary metric names or values."""
    primary = group['metric_name']
    direction = _axis_direction(primary, a, b, group)
    return any(sign * direction * _axis_direction(key, a, b) < 0
               for key, sign in _edges(primary, _values(group, left, a), _values(group, right, b)))


def _steps(row):
    """Try measured operations first. A legacy config is a search hint only."""
    ev = lc.load_sibling(__file__, 'research-evidence.py', _CACHE)
    return [ev.field(row, k) or '' for k in ('mechanism', 'operation', 'operations', 'method', 'intervention')]


def _clues(row):
    # Avoid serializing a config or feeding paths, instructions or arbitrary
    # values back to the worker. Terms are used only inside local retrieval.
    ev = lc.load_sibling(__file__, 'research-evidence.py', _CACHE)
    config = ev.obj(ev.field(row, 'effective_config', 'observed_config', 'resolved_config', 'config'))
    result = _terms(ev.field(row, 'family_id'))
    for key, val in config.items():
        result.update(_terms(key))
        if isinstance(val, str) and re.fullmatch(r'[\w-]{1,64}', val):
            result.update(_terms(val))
    return result


def _common_steps(rows):
    """Intersect verbatim method descriptions, not themes or proposed steps."""
    shared = None
    for row in rows:
        parts = []
        for value in _steps(row):
            for text in (value if isinstance(value, list) else (value,)):
                if isinstance(text, str):
                    parts.extend(x.strip() for x in re.split(
                        r'(?<=[.!?])\s+|(?<=[。！？])|\n', text[:4096]) if x.strip() and len(x) <= 220)
        shared = parts if shared is None else [x for x in shared if x in parts]
        if not shared:
            break
    return shared or []


def _repeat_gap(group, current_keys, raw):
    """Two witnesses from the same comparison. A changed rank alone has no causal interpretation."""
    rows = {r['id']: r for r in group['rows']}
    if len(rows) != len(group['rows']):
        return None
    for pair in group.get('paired_comparisons', ()):
        if pair.get('strength') != 'explicit_paired' or pair.get('n_pairs', 0) < 2:
            continue
        available, current = {}, None
        for p in pair['per_seed']:
            cand, base = rows.get(p['cand_id']), rows.get(p['ref_id'])
            if not cand or not base or cand.get('reference_measurement_key') != base['measurement_key']:
                continue
            if p['cand_value'] == p['ref_value']:
                continue
            side = p['cand_value'] > p['ref_value']
            available.setdefault(side, p)
            if cand['measurement_key'] in current_keys or base['measurement_key'] in current_keys:
                current = side, p
        if not current or len(available) != 2:
            continue
        side, latest = current
        source = raw.get(rows[latest['cand_id']]['measurement_key'])
        if not source:
            continue
        fields = _steps(source)
        examples = [[p['seed'], p['cand_value'], p['ref_value']] for p in (latest, available[not side])]
        return dict(axis=pair.get('repeated_axis') or 'seed', target=group['metric_name'],
                    arms=[pair['candidate'], pair['reference']], values=examples,
                    method=' '.join(str(s)[:180] for s in fields).strip()[:300],
                    inputs=fields, clues=_clues(source),
                    ref='contrast:' + _digest([group.get('group_key'), pair])[:16])


def _contrast(group, current_keys, raw):
    """Find an observed exception to a ranking, not a verdict about its cause.

    Compare only explicit links within a common scope. Without declared utility
    directions two contrasts sharing the same reference can still disagree
    about the ordering. No scale-dependent thresholds or learned decisions.
    """
    target = group.get('metric_name')
    rows = {r['measurement_key']: r for r in group['rows']}
    values = {}
    witnesses, options = {}, []
    for row in group['rows']:
        ref = row.get('reference_measurement_key')
        if ref not in rows or ref == row['measurement_key']:
            continue
        base = rows[ref]
        if base.get('seed') != row.get('seed') and not row.get('unpaired_reference'):
            continue
        a, b = (raw.get(r['measurement_key']) for r in (base, row))
        if not a or not b:
            continue
        for item, source in ((base, a), (row, b)):
            k = item['measurement_key']
            if k not in values:
                values[k] = _values(group, item, source)
        for name, sign in _edges(target, values[ref], values[row['measurement_key']]):
            order = _axis_direction(name, a, b) * _axis_direction(target, a, b, group)
            key = (ref, name)
            witnesses.setdefault(key, {})[sign] = row
            if row['measurement_key'] in current_keys or ref in current_keys:
                options.append((key, sign, order, row, base, b))
    matches = []
    for key, sign, order, row, base, original in options:
        peer = witnesses[key].get(-sign)
        if order * sign >= 0 and (order or not peer):
            continue
        name = key[1]
        sample = ([peer] if peer else []) + [base, row]
        if len({r['id'] for r in sample}) != len(sample):
            continue  # Avoid ambiguous table labels.
        local = [[r['id'], values[r['measurement_key']][name], r['metrics'][target]] for r in sample]
        # Prefer the measure closest to the actual method. Do not select by
        # delta magnitude or mix incomparable units.
        fields = _steps(original)
        method = ' '.join(str(x)[:180] for x in fields + [original.get('purpose') or ''])
        value = (bool(peer), bool(order), len(_terms(name) & _terms(method)))
        chosen = {}
        if order:
            for metric in (name, target):
                direction = _axis_direction(metric, raw[base['measurement_key']], original, group)
                winner = max((base, row), key=lambda r: direction * values[r['measurement_key']][metric])
                chosen[metric] = winner['id']
        matches.append((value, dict(axis=name, target=target, values=local, preferred=chosen,
                                   directed=bool(order), method=method.strip()[:300], inputs=fields,
                                   unpaired=any(r.get('unpaired_reference') for r in sample),
                                   clues=_clues(original),
                                   ref='contrast:' + _digest([group.get('group_key'), name, target, sorted(local)])[:16])))
    if not matches:
        return _repeat_gap(group, current_keys, raw)
    gap = max(matches, key=lambda m: m[0])[1]
    names = {v[0] for v in gap['values']}
    gap['shared_steps'] = _common_steps([raw[r['measurement_key']] for r in rows.values()
                                         if r['id'] in names and r['measurement_key'] in raw])
    return gap


def _bridge(card, query):
    """Retrieve a distinct explanation, anchored to the measured link or its neighbor."""
    gap = query.get('contrast')
    if not gap or not card.get('opposed') or not card.get('principle'):
        return set()
    axes = _terms(gap['axis']) | _terms(gap['target'])
    material = _terms(' '.join([card['condition'], card['principle']] + card['operations']))
    local = query.get('common_step') or query['operations']
    return material & (axes | local | query.get('candidate', set())
                       | query.get('neighbor', set())) - _LINK_WORDS


_LINK_WORDS = frozenset('each every first second across number both these those percent case total increase reduce'.split())


def _effect(sign, direction):
    # Direction is a retrieval hint only. A smaller loss and a larger
    # accuracy have the same orientation. Never infer a missing objective.
    if sign not in ('up', 'down') or direction not in ('minimize', 'maximize'):
        return None
    return 'better' if (sign == 'up') == (direction == 'maximize') else 'worse'


def context(view, ledger, goal, current=None):
    """Use only current, projected observations. Never take notes from unrelated tail rows."""
    groups = view.get('groups') or []
    ev = lc.load_sibling(__file__, 'research-evidence.py', _CACHE)
    if current is None:
        # No terminal delivery: only the latest visible row on the active branch.
        group = next((g for g in groups if g.get('is_active_direction')), None)
        keys = {r['measurement_key'] for r in (group or (groups or [{}])[0]).get('rows', ())}
        current = next(([r] for r in reversed(ledger) if ev.row_key(r) in keys), [])
    current_keys = {ev.row_key(r) for r in current}
    keys, signals, operations = set(), [], []
    focus = None
    original = None
    signs = set()
    for group in groups:
        selected = [r for r in group.get('rows', ()) if r['measurement_key'] in current_keys]
        if not selected:
            continue
        labels = {r['id'] for r in selected}
        # An unmatched comparator invalidates its edge, not the observation
        # or the independent comparisons delivered in the same batch.
        if focus is None and any(r.get('reference_measurement_key') for r in group['rows']):
            if original is None:
                original = {ev.row_key(r): r for r in ledger}
            focus = _contrast(group, current_keys, original)
        signals.append(group.get('metric_name'))
        keys.update(r['measurement_key'] for r in selected)
        for pair in group.get('paired_comparisons', ()):
            for point in pair.get('per_seed', ()):
                if point['cand_id'] in labels:
                    delta = point['delta']
                    effect = _effect('up' if delta > 0 else 'down' if delta < 0 else 'equal',
                                     group.get('direction'))
                    if effect:
                        signs.add(effect)
    if not keys:
        return None
    clues = set()
    for row in current:
        if ev.row_key(row) not in keys:
            continue
        # Columns shown by the compact view may omit one side. Use the same
        # surviving measurement, never a neighboring run with a similar name.
        metrics = ev.obj(ev.field(row, 'metrics'))
        names = ' '.join(k for k, v in metrics.items() if ev.finite(v) is not None)
        signals.append(names)
        axes = _terms(names)
        if any(a in axes and b in axes for a, b in (
                ('masked','unmasked'), ('sighted','blind'), ('full','ablated'),
                ('conditional','unconditional'), ('present','absent'))):
            # A contrast between channels is an observation, not a declared step.
            signals.append('evidence availability')
        operations.extend(_steps(row))
        clues.update(_clues(row))
        signals.append(row.get('purpose'))
        signals.append(str(row.get('outcome') or row.get('note') or '')[:220])
    if focus:
        # A batched delivery can include unrelated studies. Retrieve against
        # this pair alone, including when only the reference arrived today.
        signals = [focus['axis'], focus['target']]
        operations = focus.pop('inputs')
        clues = focus.pop('clues')
    return dict(goal=_terms(goal), signals=_terms(' '.join(str(x) for x in signals if x)),
                signs=signs, contrast=focus, clues=clues, **_operations(operations))


def rank(cards, query):
    """Separate lexical and operation retrieval for shadow comparisons.

    A shared topic or direction of change alone cannot supply an analogy.
    Require an operation in context or a condition tied to a local observation.
    """
    goal, obs, ops = query['goal'], query['signals'], query['operations']
    clues, candidate = query.get('clues', set()), query.get('candidate', set())
    terms = goal | obs | ops
    prepared, freq = [], Counter()
    for c in cards:
        cond = _terms(c['condition'])
        tags = [t for t in map(_terms, c.get('operations', ())) if t]
        body = cond | _terms(c['action'])
        freq.update(body.union(*tags))
        prepared.append((c, cond, tags, body))

    def weight(words):
        return sum(1 + math.log((len(cards)+1.0)/(freq[w]+1)) for w in sorted(words))

    scores = []
    for c, cond, tags, body in prepared:
        words = body & terms
        # A config key can distinguish otherwise equal matches. It can never
        # make a card eligible, much less prove an intervention took place.
        lexical = weight(words) + weight((body & clues) - terms)
        matched = set().union(*(t for t in tags if t <= terms))
        # Goal alone can be broad. Candidate operations, or a link from a current
        # observation to the source condition, supply independent context.
        observed = (matched | cond) & obs
        support = (matched & ops) | observed
        bridge = _bridge(c, query)
        direct = not bridge and _role(c, query) == 'operation'
        relevant = (direct or (matched and observed and len(words | matched) > 1)
                    or (len(cond & obs) > 1 and (words & goal or cond <= obs)))
        shape = _effect(c.get('sign'), c.get('direction')) in query.get('signs', ())
        operation = weight(matched) + weight(cond & (obs | ops)) + (0.5 if support and shape else 0)
        # A stronger topic overlap cannot displace an applicable operation.
        combined = (direct, operation + lexical) if relevant else None
        if bridge:
            gap = query['contrast']
            grounded = bridge & (_terms(gap['axis']) | _terms(gap['target']) | query['operations'])
            combined = (True, weight(grounded), weight(bridge) + lexical)
        elif query.get('contrast'):
            # An already implemented recipe adds no alternative explanation.
            combined = (False, 0, operation + lexical) if relevant and c.get('comparison') else None
        if combined and candidate:
            # Compare the proposal to the donor's *operation*, not to an
            # incidental word in its caveats. Partial matches can rank an
            # eligible explanation, never turn one into an applicable recipe.
            # Retrieve against two independent views. A side remark in
            # the proposed test should not outweigh both the intervention
            # and the local assumption it changes.
            local = query.get('anchor', set()) | query.get('common_step', set()) | obs
            coverage = max(((len(tag & (candidate | local)) / len(tag),
                             len(tag & candidate & local) / len(tag),
                             len(tag & candidate) / len(tag)) for tag in tags),
                           default=(0, 0, 0))
            overlap = candidate & (cond | matched | _terms(c.get('principle')))
            combined = (bool(bridge or direct), coverage, weight(overlap), combined)
        scores.append((lexical, operation, combined, c))

    def best(idx):
        choices = sorted((s for s in scores if s[idx]), key=lambda s: s[idx], reverse=True)
        if not choices or (len(choices) > 1 and choices[0][idx] == choices[1][idx]):
            return None
        return choices[0][3]
    return {name: best(i) for i, name in enumerate(('lexical', 'operation', 'combined'))}


def analogy(c, role='operation'):
    # Only the approved reading leaves retrieval. Never include a metric or verdict.
    label = 'Local analogy [%s]' % c['id'][:8]
    if c.get('paired_repeats'):
        label += ' (' + c['paired_repeats'] + ')'
    if c.get('unpaired'):
        label += ' (unpaired reference)'
    if role == 'contrast':
        return '%s (possible explanation) — %s | Limit — %s' % (label, c['principle'], c['limit'])
    if role == 'comparison':
        if c.get('comparison'):
            return '%s (comparison only) — %s' % (label, c['comparison'])
        return '%s (source limitation only) — %s' % (label, c['limit'])
    return '%s (optional operation) — %s | %s | Limit — %s' % (
        label, c['condition'], c.get('principle') or c['action'], c['limit'])


def counterexample(c):
    """A problem in another setting, without its preferred answer or private measurements."""
    problem = {'condition': c['condition'], 'scope_limit': c['limit']}
    if c.get('comparison'):
        problem['distinguishing_test'] = c['comparison']
    if c.get('paired_repeats'):
        problem['source_checks'] = c['paired_repeats']
    if c.get('unpaired'):
        problem['support'] = 'unpaired reference'
    return 'Local analogy [%s] (test fit only) %s' % (
        c['id'][:8], json.dumps(problem, ensure_ascii=False, separators=(',', ':')))


def _space(root, engine):
    return lc.load_sibling(__file__, 'experience-store.py', _CACHE).lookup(root, engine)


def borrow(root, engine, candidate='', ref=''):
    """Explicit read-only lookup. Does not consume an automatic delivery."""
    space = _space(root, engine)
    if not space or space['mode'] != 'on':
        return ''
    if ref:
        # Re-check authorization, revocation and freshness on each explicit read.
        cards = [c for c in space['cards'] if c['id'][:8] == ref]
        return analogy(cards[0]) if len(cards) == 1 else ''
    query = dict(goal=set(), signals=set(), **_operations([candidate]))
    card = rank(space['cards'], query)['combined']
    return analogy(card, _role(card, query)) if card else ''


def suggest(root, engine, branch, query, previous=None, excluded=(), corrections_only=False,
            as_challenge=False):
    """Return ephemeral text separately from opaque turn metadata. Never write at prepare."""
    space = _space(root, engine)
    if not space:
        return '', {}
    project = space['project']
    scope = _digest([project, branch or ''])[:24]
    history = lc.load_json(Path(root)/_HISTORY, {}) or {}
    seen = history.get(project, {})
    cards = space['cards']
    current = {c['id']: c for c in cards}
    info = dict(mode=space['mode'], project=project, scope=scope, engine=engine)
    old = (previous or {}).get('shown')
    if previous is not None and (not old or previous.get('scope') != scope):
        return '', info
    # A correction applies across the target project and takes the slot of a suggestion.
    for uid, version in sorted(seen.get('latest', {}).items()):
        if info['mode'] != 'on' or (old and (not old.get('correction') or old['id'] != uid
                                            or old['version'] != version)):
            continue
        # A withdrawn replication may restore exactly the earlier content hash.
        # Tie each correction to the delivery it supersedes, including A -> B -> A.
        notice = dict(id=uid, version=version, correction=True,
                      generation=seen.get('generation', {}).get(uid, 0))
        if uid in space['invalidated']:
            info['shown'] = notice
            return ('Local analogy [%s] is no longer verified. Disregard the old reference. '
                    'Your own measurements stand.' % uid[:8]), info
        updated = current.get(uid)
        if not updated or updated['version'] == version:
            continue
        # A matching challenge can show the amended comparison directly.
        shown_here = seen.get('shown', {}).get(scope, {}).get(uid, [])
        if (as_challenge and query and uid not in excluded and not old
                and version in shown_here and updated['version'] not in shown_here
                and rank(cards, query)['combined'] == updated):
            continue
        info['shown'] = dict(notice, new_version=updated['version'])
        caveat = ' (%s)' % updated['paired_repeats'] if updated.get('paired_repeats') else ''
        return ('Local analogy [%s] was updated%s. Recheck the earlier comparison. '
                'Your own measurements stand.' % (uid[:8], caveat)), info
    if query is None or (corrections_only and info['mode'] != 'shadow'):
        return '', info
    # Rank before checking history. Seeing the best match never escalates a weaker alternative.
    if old:
        card = next((c for c in cards if not old.get('correction') and
                     (c['id'], c['version']) == (old['id'], old['version'])), None)
        if card and not rank([card], query)['combined']:
            return '', info
    else:
        ranked = rank(cards, query)
        info['retrieval'] = {k: v['id'] if v else None for k, v in ranked.items()}
        card = ranked['combined']
    if (not card or info['mode'] != 'on' or card['id'] in excluded or
            card['version'] in seen.get('shown', {}).get(scope, {}).get(card['id'], [])):
        return '', info
    role = _role(card, query)
    if query.get('contrast') and role == 'operation':
        role = 'comparison'
    if old and old.get('role', role) != role:
        return '', info
    info['shown'] = dict(id=card['id'], version=card['version'], role=role)
    if as_challenge:
        info['shown']['reading'] = 'condition-and-control'
        return counterexample(card), info
    return analogy(card, role), info


def confirm(root, td, info):
    """Idempotent after successful promotion. The exact rendered prompt must survive."""
    shown = info.get('shown')
    if not shown or info.get('mode') != 'on' or not info.get('prompt_hash'):
        return
    name = info.get('prompt')
    if not name or Path(name).name != name:
        return
    prompt = Path(td)/name
    if prompt.is_symlink() or _digest(prompt.read_bytes().decode('utf-8')) != info['prompt_hash']:
        return
    record_delivery(root, info)


def record_delivery(root, info):
    """Only after the prompt or a delivered challenge was verified at settlement."""
    shown = info.get('shown')
    if not shown or info.get('mode') != 'on':
        return
    history = Path(root)/_HISTORY
    if history.is_symlink() or history.with_suffix('.lock').is_symlink():
        return
    with lc.locked_file(history.with_suffix('.lock')):
        data = lc.load_json(history, {}) or {}
        entry = data.setdefault(info['project'], {})
        uid, version = shown['id'], shown['version']
        latest = entry.setdefault('latest', {})
        if shown.get('correction'):
            if (latest.get(uid) != version or
                    shown.get('generation', 0) != entry.get('generation', {}).get(uid, 0)):
                return
            if shown.get('new_version'):
                # A notice advances tracking without consuming a full display.
                latest[uid] = shown['new_version']
            else:
                del latest[uid]
                entry.get('engine', {}).pop(uid, None)
        else:
            seen = entry.setdefault('shown', {}).setdefault(info['scope'], {}).setdefault(uid, [])
            if version in seen:
                return
            seen.append(version)
            latest[uid] = version
            if info.get('engine'):
                entry.setdefault('engine', {})[uid] = info['engine']
        generations = entry.setdefault('generation', {})
        generations[uid] = generations.get(uid, 0) + 1
        lc.atomic_write(history, data)
