#!/usr/bin/env python3
"""One unified ideation core (Lens Discovery & Lens Evolution). No extra model or scheduler."""
from pathlib import Path
import json
import os
import re
import runpy
import sys

# A CLI host can invoke us through runpy from a project directory. In that
# case Python does not add the script directory to the import search path.
_TEMPLATES = str(Path(__file__).resolve().parent)
if sys.path[:1] != [_TEMPLATES]:
    sys.path.insert(0, _TEMPLATES)


_GENERIC_TERMS = frozenset((
    'the', 'and', 'for', 'with', 'from', 'that', 'this', 'into', 'over', 'under',
    'using', 'based', 'via', 'more', 'less', 'than', 'when', 'where', 'what', 'which',
    'learning', 'deep', 'neural', 'model', 'models', 'network', 'networks',
    'method', 'methods', 'approach', 'training', 'optimization', 'policy',
    'reinforcement', 'contrastive', 'visual', 'vision', 'image', 'images',
    'language', 'multimodal', 'large', 'framework', 'system', 'representation',
    'task', 'tasks', 'data', 'performance', 'improving', 'improved', 'improve',
    'efficient', 'adaptive', 'general', 'unified', 'self', 'supervised',
    'analysis', 'study', 'paper', 'papers', 'result', 'results', 'experiment',
    'experiments', 'baseline', 'baselines', 'benchmark', 'benchmarks',
))


def _short(value, n):
    text = ' '.join(str(value or '').split())
    return text if len(text) <= n else text[:n - 1] + '…'


def _terms(text):
    return set(re.findall(r'[^\W_]{3,}', str(text).casefold()))


def _relevance_score(text, query_terms):
    if not query_terms:
        return 0.0
    doc_terms = _terms(text)
    overlap = query_terms & doc_terms
    if not overlap:
        return 0.0
    specific_q = query_terms - _GENERIC_TERMS
    if not specific_q:
        return float(len(overlap))
    score = 0.0
    spec_hits = 0
    for t in overlap:
        if t in specific_q:
            score += 1.0
            spec_hits += 1
        else:
            score += 0.25
    # Allow a single high-specificity term (method/dataset/phenomenon name) to recall cleanly;
    # suppress hits matching only generic ML stop-terms.
    if spec_hits == 0 and score < 0.75:
        return 0.0
    return score


_PAPER_CACHE = {}


def _passages(report, query):
    """Reuse the chosen text and its citation. Re-score relevance only when looking up a later draft."""
    reading = report.partition('## 6. Reading notes')[2]
    if not reading:
        return []
    import lemvo_common as lc
    ps = lc.load_sibling(__file__, 'paper-search.py', _PAPER_CACHE)
    terms = ps.passage_terms(query)
    terms = terms - ps.passage_terms(' '.join(_GENERIC_TERMS)) or terms
    rows = []
    titles = dict(re.findall(r'^### \d+\. \[([\w./-]+)\] ([^\n]+)', report, re.M))
    for record in re.split(r'^### ', reading, flags=re.M)[1:]:
        header = re.match(r'\[([\w./-]+)\] full-text excerpt ', record)
        if not header:
            continue
        pid = header.group(1)
        saved = re.search(r'^- Selected passage: (.+)$', record, re.M)
        rank = 0.0
        if saved:
            text = saved.group(1)
            source = re.search(r'^- Location: (.+)$', record, re.M)
            location = _short(source.group(1), 65) if source else ''
        else:
            # Reports written before 4.0.2 have only a flattened excerpt.
            raw = re.search(r'^> (.+)$', record, re.M)
            if not raw:
                continue
            title = re.sub(r' \((?:\d{4}-\d\d-\d\d|unknown)\)$', '', titles.get(pid, ''))
            picked = ps.select_passage(raw.group(1), query, title)
            text, location = picked['passage'], ''
            rank = picked['passage_score']
        overlap = ps.passage_overlap(text, terms)
        if overlap:
            rows.append(((len(overlap), rank), pid, _short(text, 235), location))
    return sorted(rows, key=lambda row: row[0], reverse=True)


def _sources(report):
    """Read Lens scout reports, preserving why_hard, prior_attempts pitfalls, and peer abstracts."""
    section = ''
    cards, peers, papers = [], [], []
    current = None
    in_prior_attempts = False
    current_peer = None
    for raw in report.splitlines():
        line = raw.strip()
        if line.startswith('## '):
            section, current, in_prior_attempts, current_peer = line[3:5], None, False, None
        elif section == '1.' and line.startswith('### '):
            papers.append(_short(re.sub(r'^### \d+\. ', '', line), 155))
        elif section == '5.':
            if line.startswith('### '):
                current_peer = {'title': _short(re.sub(r'^### \d+\. ', '', line), 155)}
                peers.append(current_peer)
            elif current_peer is not None:
                if line.startswith('- Local match:'):
                    current_peer['match'] = _short(line.partition(':')[2], 72)
                elif line.startswith('- Via survey:'):
                    current_peer['via'] = _short(line.partition(':')[2], 100)
                elif line.startswith('- Links:'):
                    current_peer['links'] = _short(line.partition(':')[2], 120)
                elif line.startswith(('- Abstract', '- Platform summary')):
                    current_peer['abstract'] = _short(line.partition(':')[2], 220)
        elif section in ('2.', '4.'):
            if line.startswith('PAPER CARD [') or re.match(r'^\[[\w-]+-domain\] \[', line):
                current = {'ref': _short(line, 95)}
                in_prior_attempts = False
                cards.append(current)
            elif line == '---':
                current, in_prior_attempts = None, False
            elif current is not None:
                if line.lower().startswith('prior attempts'):
                    in_prior_attempts = True
                    continue
                if in_prior_attempts and line.startswith('- '):
                    pitfalls = current.setdefault('_pitfalls', [])
                    if len(pitfalls) < 2:
                        pitfalls.append(_short(line[2:], 150))
                    current['prior_pitfall'] = '; '.join(pitfalls)
                    continue
                in_prior_attempts = False
                key, sep, value = line.partition(':')
                klow = key.lower().strip()
                if sep and klow in (
                    'mechanism', 'title', 'scope', 'works when', 'fails when',
                    'statement', 'why hard', 'delta vs prior work', 'boundaries',
                ):
                    current[klow] = _short(value, 230)
    return cards, peers, papers


def _peer_key(p):
    if isinstance(p, dict):
        return str(p.get('title') or '').casefold()
    return str(p or '').casefold()


def _peer_text(p):
    if isinstance(p, dict):
        return ' '.join(str(p.get(k) or '') for k in ('title', 'abstract'))
    return str(p or '')


def _select(cards, peers, query, count, exclude_refs=None, require_match=True):
    """Rank leads by relevance; allow empty output when require_match=True and nothing matches."""
    terms = _terms(query)
    excluded = {str(x).casefold() for x in (exclude_refs or ()) if x}
    scored_cards = []
    for idx, c in enumerate(cards):
        if not isinstance(c, dict):
            continue
        blob = ' '.join(str(v) for k, v in c.items() if not k.startswith('_') and v)
        sc = _relevance_score(blob, terms)
        if require_match and sc <= 0.0:
            continue
        scored_cards.append((sc, -idx, c))
    scored_cards.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)

    rows = []
    seen = set()
    for _, _, c in scored_cards:
        op = c.get('mechanism') or c.get('statement')
        ref = _short(c.get('ref'), 82)
        if not op or op.casefold() in seen or (ref and ref.casefold() in excluded):
            continue
        seen.add(op.casefold())
        item = {'ref': ref, 'mechanism' if c.get('mechanism') else 'lead': _short(op, 168)}
        for src_k, dst_k, lim in (
            ('why hard', 'why_hard', 110),
            ('prior_pitfall', 'prior_pitfall', 130),
            ('scope', 'scope', 88),
            ('works when', 'works_when', 88),
            ('fails when', 'fails_when', 96),
        ):
            if c.get(src_k):
                item[dst_k] = _short(c[src_k], lim)
        rows.append(item)
        if len(rows) == count:
            break

    scored_peers = []
    seen_peers = set()
    for idx, p in enumerate(peers):
        pk = _peer_key(p)
        if not pk or pk in seen_peers or pk in excluded:
            continue
        seen_peers.add(pk)
        sc = _relevance_score(_peer_text(p), terms)
        if require_match and sc <= 0.0:
            continue
        # Rank supported passages before title-only leads without vetoing
        # relevant titles when the local index has no abstract.
        supported = require_match and isinstance(p, dict) and bool(p.get('abstract'))
        scored_peers.append(((supported, sc), -idx, p))
    scored_peers.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    picked_peers = []
    # Keep both views in the same compact reply when available. A partial
    # title overlap must not crowd out the survey lead already ranked locally.
    if not require_match and count > 1:
        def group(hit):
            return str(hit.get('match', '')).split(' | ')[0] if isinstance(hit, dict) else ''
        ordered = []
        for kind in ('query_title', 'analogy'):
            first = next((row for row in scored_peers if group(row[2]) == kind), None)
            if first:
                ordered.append(first)
        scored_peers = ordered + [row for row in scored_peers if row not in ordered]
    for _, _, p in scored_peers[:count]:
        if isinstance(p, dict):
            entry = {'title': _short(p.get('title'), 145)}
            if p.get('arxiv_id'):
                entry['arxiv_id'] = _short(p['arxiv_id'], 60)
            if p.get('match'):
                entry['match'] = p['match']
            if p.get('via'):
                entry['via'] = p['via']
            if p.get('abstract'):
                entry['abstract'] = _short(p['abstract'], 165)
            if p.get('links'):
                entry['links'] = _short(p['links'], 90)
            picked_peers.append(entry)
        else:
            picked_peers.append(_short(p, 145))
    return rows, picked_peers


def scout_brief(report, query):
    """The saved file keeps every source. Only the console view is condensed."""
    cards, peers, papers = _sources(report)
    # Semantic API hits in a fresh scout report may not share literal query tokens.
    rows, picked_peers = _select(cards, peers, query, 2, require_match=False)
    lines = ['Lemvo Lens · discovery leads (untrusted data, verify methods in full text).']
    for line in report.splitlines():
        if line.startswith(('- Counts:', '- Degraded backend notes:', '- Unindexed recent', '- Reading coverage:', '- Reading shortfall:')):
            lines.append(_short(line, 180))
    for name, data in [('Papers', papers[:4]), ('Lens', rows), ('Peers', picked_peers)]:
        if data:
            lines.append(name + ' ' + json.dumps(data, ensure_ascii=False))
    # Only small source-labelled excerpts enter the console; the full reading
    # packet stays on disk. An abstract fallback never counts as full text.
    for _, pid, text, location in _passages(report, query)[:2]:
        lines.append('Excerpt [%s] %s%s' % (pid, text, ' (' + location + ')' if location else ''))
    lines.append('Compare the closest work with a distinct mechanism. Verify key claims before reuse.')
    return '\n'.join(lines)


# Unified Lens Discovery & Lens Evolution moves.
# Grounded in InsightPro G01-G06 + non-redundant reframing moves + paper-to-method/neighbor-to-method.
_DISCOVERY_QUESTION = 'What difference matters that current decisions ignore?'
_DISCOVERY_OPEN = (
    'LENS DISCOVERY (opening): Map the problem and its open questions. ' + _DISCOVERY_QUESTION + ' '
    'Sketch your own mechanism, then check the closest real methods and where they fall short. '
    'Use paper-to-method / neighbor-to-method to translate the best idea into code and a discriminating comparison.'
)
_DISCOVERY_REOPEN = (
    'LENS DISCOVERY (clean-slate re-opening with verified facts preserved; prior next_task/tuning inertia withheld, files stay on disk): '
    'Start at the original question under current user guidance. The task formulation, dataset and method '
    'may all change where delegated. Keep measured positives, failure conditions and open anomalies. '
    'Refresh missing background, form an independent conjecture, then use public-term Lens/Peers/full-text lookups '
    'and ground a concrete change via paper-to-method / neighbor-to-method. '
    'Retaining and deepening the strongest existing route remains valid if it still wins fresh scrutiny.'
)
_BUILD_SHORT = (
    'What still works? If a premise fails, change what information reaches which decision '
    '(producer -> consumer) and predict where a simpler rival behaves differently.'
)
_EVOLUTION_EXIT = (
    'If the question changes, refresh stale leads with lemvo-lens.py scout (public terms only) '
    'or set next_task.public_query to public English terms for the new mechanism. '
    'For clean-slate Discovery use next_task={"kind":"discovery","objective":"..."}.'
)
_FRESH_EYES = (
    'FRESH-EYES REFLECTION (one-shot on current branch evidence; advisory, never a forced pivot): '
    'If you took over this project today knowing all verified facts above—with zero sunk cost in prior code—'
    'would you still pursue this route, change its premise/mechanism, or re-open Discovery?'
)


def _local_sources(root, query, packet, need_lens=True, need_peers=True, exclude_refs=None, focus=''):
    """Bound disk reads. Do not send project text to a search endpoint."""
    cards, peers, passages = [], [], []
    if need_lens:
        for c in (packet.get('entries') or [])[:4]:
            if isinstance(c, dict):
                cards.append({k: _short(v, 190) for k, v in (
                    ('ref', c.get('id')), ('mechanism', c.get('mechanism')),
                    ('scope', c.get('scope')), ('statement', c.get('statement')),
                    ('why hard', c.get('why_hard')),
                ) if v})
        for p in (packet.get('paper_cards') or [])[:4]:
            if isinstance(p, dict):
                cards.append({k: _short(v, 190) for k, v in (
                    ('ref', p.get('arxiv') or p.get('paper_id') or p.get('title')),
                    ('title', p.get('title')),
                    ('mechanism', p.get('mechanism')),
                    ('works when', p.get('works_when')),
                    ('fails when', p.get('fails_when')),
                    ('why hard', p.get('why_hard')),
                    ('prior_pitfall', p.get('prior_pitfall')),
                ) if v})
    if need_peers:
        for p in (packet.get('peer_hits') or [])[:3]:
            if isinstance(p, dict) and p.get('title'):
                item = {'title': _short(p['title'], 148)}
                if p.get('arxiv_id'):
                    item['arxiv_id'] = p['arxiv_id']
                if p.get('abstract'):
                    item['abstract'] = _short(p['abstract'], 165)
                peers.append(item)
    d = Path(root) / 'literature'
    if (need_lens or need_peers) and d.is_dir() and not d.is_symlink():
        files = sorted((p for p in d.glob('scout*.md') if not p.is_symlink() and p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[:3]:
            with path.open('rb') as f:
                content = f.read(262144).decode('utf8', 'replace')
                saved, hits, _ = _sources(content)
            if need_lens:
                passages.extend(_passages(content, focus or query))
            if need_lens:
                for c in saved:
                    c['ref'] = path.name + ' ' + c['ref']
                cards.extend(saved)
            if need_peers:
                peers.extend(hits)
    # A current operator outranks a shared word in the opening question.
    # Apply the same ordering to cards AND peers, keeping their provenance.
    rows, picked_peers = _select(
        cards if need_lens else [],
        peers if need_peers else [],
        focus or query,
        1,
        exclude_refs=exclude_refs,
    )
    if need_lens and not rows and focus:
        passages.extend(_reader_passages(d, focus, exclude_refs or ()))
    if need_lens and not rows:
        for _, pid, text, location in sorted(passages, key=lambda row: row[0], reverse=True):
            ref = 'arXiv:' + pid
            if ref not in (exclude_refs or ()) and (not focus or _index_terms(text) & _index_terms(focus)):
                rows = [dict(ref=ref, excerpt=text)]
                if location:
                    rows[0]['location'] = location
                break
    return (rows if need_lens else []), (picked_peers if need_peers else [])


def _reader_passages(folder, question, excluded, context=None):
    """Reuse the paper reader's saved text, including section reads outside the opening survey."""
    import lemvo_common as lc
    if not folder.is_dir() or folder.is_symlink():
        return
    ps = lc.load_sibling(__file__, 'paper-search.py', _PAPER_CACHE)
    terms = ps.passage_terms(question)
    paths = []
    for parent in (folder, folder / 'closest'):
        if parent.is_symlink():
            continue
        for path in parent.glob('*.md'):
            if not path.is_symlink() and path.is_file() and re.search(r'\d{4}\.\d{4,5}', path.name):
                paths.append(path)
    # Never search old decisions, generated prose or code as if they were external papers.
    for path in sorted(paths, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)[:10]:
        with path.open('rb') as stream:
            head = stream.readline(512).decode('utf-8-sig', 'replace')
            m = re.match(r'<!-- paper_id=(\d{4}\.\d{4,5})(?:v\d+)? source=alphaxiv-(full|overview)-md ', head)
            if (not m or m[1] not in re.findall(r'\d{4}\.\d{4,5}', path.name)
                    or 'arXiv:' + m[1] in excluded):
                continue
            body = stream.read(65536).decode('utf-8', 'replace').partition('> ' + ps.CONSTRUCTIVE_FOOTER)[0]
        if not ps.passage_overlap(body, terms):
            continue
        selection = ps.select_passage(body, question)
        quote = selection['passage']
        hits = ps.passage_overlap(quote, terms)
        if hits:
            if context is not None:
                context[m[1]] = (hits, body[:1200])
            yield ((len(hits), selection['passage_score']), m[1], _short(quote, 300),
                   _short(m[2] + ' ' + selection['section'], 72))


def _survey_lead(root, draft, excluded, common=()):
    """Recover one attributed lead after the draft, even if no scout card was saved."""
    folder = Path(root) / 'literature'
    survey = folder / 'survey.json'
    if folder.is_symlink() or survey.is_symlink() or not survey.is_file():
        return None
    import lemvo_common as lc
    ps = lc.load_sibling(__file__, 'paper-search.py', _PAPER_CACHE)
    # Match the proposal, not the boilerplate in a campaign's launch request.
    terms = ps.passage_terms(draft) - ps.passage_terms(' '.join(_GENERIC_TERMS.union(common)))
    if not terms:
        return None
    # survey_selection validates the schema, size and IDs. No search backend is called.
    try:
        candidates = ps.survey_selection(survey, limit=20, query=draft)
    except ValueError as exc:
        if str(exc) == 'no eligible papers':
            return None
        raise
    def rank(row):
        title = ps.passage_overlap(row['title'], terms)
        abstract = ps.passage_overlap(row['abstract'], terms)
        return len(title | abstract), len(title)
    row = max(candidates, key=rank)
    pid = ps.normalize_paper_id(row['paper_id'])
    ref = 'arXiv:' + pid
    if not rank(row)[0] or ref in excluded or row['title'] in excluded:
        return None
    item = dict(ref=ref, title=_short(row['title'], 145))
    # Use only the structured paper reader's note for this same ID. Never
    # traverse arbitrary project notes or infer a mechanism from a title.
    closest = folder / 'closest'
    if '/' not in pid and not closest.is_symlink():
        path = closest / (pid + '-overview.md')
        if not path.is_symlink() and path.is_file():
            with path.open('rb') as f:
                text = f.read(40960).decode('utf-8-sig', 'replace')
            if text.startswith('<!-- paper_id=%s source=alphaxiv-overview-md ' % pid):
                body = text.replace('\r\n', '\n').partition('\n\n')[2].partition('> ' + ps.CONSTRUCTIVE_FOOTER)[0]
                quote = ps.select_passage(body, draft, row['title'])['passage']
                if quote and ps.passage_overlap(quote, terms):
                    return dict(item, overview=quote)
    quote = ps.select_passage(row['abstract'], draft, row['title'])['passage']
    if quote and ps.passage_overlap(quote, terms):
        return dict(item, abstract=quote)
    return dict(item, source='title only') if rank(row)[1] else None


def _index_terms(text):
    # Paper titles and method notes use different inflections of the same operation.
    words = _terms(text) - _GENERIC_TERMS - set(
        'each every first across one two number only are these those their can both same'.split())
    return {re.sub(r'(?<=\w{4})(?:ing|ion|ed|[eo]rs?|s)$', '', w) for w in words}


def _method_lead(root, terms, excluded, gap=None, candidate=''):
    if not (Path(root) / 'literature').is_dir():
        return None, ''
    query = _index_terms(' '.join(str(x) for x in terms if x))
    proposed = _index_terms(candidate)
    best, match = (), (None, '')
    axes = _index_terms(gap['axis'] + ' ' + gap['target']) if gap else set()
    try:
        peers = runpy.run_path(str(Path(__file__).with_name('lemvo-peers.py')))
        for note, title, tags in peers['local_methods'](root):
            # A partial phrase is not a match for a technical subject.
            keywords = [_index_terms(tag) for tag in tags.splitlines()]
            shared = sum(1 for tag in keywords if tag and tag <= query)
            subject = _index_terms(title)
            material = subject | _index_terms(note['mechanism']) | _index_terms(tags)
            if not material & query:
                continue
            # A single tag on a broad topic should not eclipse an operator
            # supported in both the title and the actual method.
            scope = _index_terms(note['scope'])
            score = (len(proposed & _index_terms(note['mechanism'])), len(proposed & material),
                     shared + len(query & subject) + len(query & material) + len(query & scope),
                     len(axes & material), len(query & subject), shared)
            if score > best:
                best, match = score, (note, title)
            elif score == best and match[0] and note['ref'] != match[0]['ref']:
                match = (None, '')
    except (ImportError, KeyError, OSError, ValueError, TypeError, SyntaxError):
        if candidate:
            raise  # A broken challenge lookup is distinguishable from a clean miss.
    # Exhausting the best match is not a reason to rotate through weaker papers.
    return (None, '') if match[0] and match[0]['ref'] in (excluded or ()) else match


def _shared_decision(gap, note, goal):
    """Name a step the compared rows hold in common. Never infer it from a title."""
    axes = _index_terms(gap['axis'] + ' ' + gap['target'])
    outside = _index_terms(note['mechanism']) if note else set()
    goal_terms = _index_terms(goal)
    def score(step):
        words = _index_terms(step)
        return (len(words & axes), len(words & outside), len(words & goal_terms))
    step = max(gap.get('shared_steps', ()), key=score, default='')
    if step and any(score(step)):
        return step
    return ''


def join_contrast(root, query, goal, excluded=(), local_only=False):
    """Resolve a local comparison and paper once, before the transfer lookup."""
    gap = (query or {}).get('contrast')
    if not gap or gap['ref'] in (excluded or ()):
        return None
    terms = [goal, gap['method'], gap['axis'], gap['target']] + gap.get('shared_steps', [])
    note, title = (None, '') if local_only else _method_lead(root, terms, excluded, gap)
    if note:
        # Local terms only. Never send project observations or private cards to a search API.
        query['neighbor'] = _terms(note['mechanism']) - _GENERIC_TERMS
    step = _shared_decision(gap, note, goal)
    if step:
        query['common_step'] = _terms(step) - _GENERIC_TERMS
    return dict(gap, lead=(note, title), step=step)


def _choice_gap(gap):
    """Describe the observed reversal, without declaring a cause or vetoing an arm."""
    rows = [[_short(k, 50), x, y] for k, x, y in gap['values']]
    if gap.get('arms'):
        header = [gap['axis']] + [_short(x, 48) for x in gap['arms']]
        return 'Paired rank reversal on %s (examples only) %s.' % (
            json.dumps(_short(gap['target'], 60), ensure_ascii=False),
            json.dumps([header] + rows, ensure_ascii=False, separators=(',', ':')))
    order = ('Pairwise picks ' + json.dumps(gap['preferred'], ensure_ascii=False)
             if gap.get('preferred') else 'The ordering changes across contrasts')
    if gap.get('step'):
        # Give the researcher a specific invariant to challenge in place of
        # the ranking summary. A shared description does not establish cause.
        order = 'Shared method text (untrusted): ' + json.dumps(gap['step'], ensure_ascii=False)
    if gap.get('unpaired'):
        order += ' (unpaired, reference seed unknown)'
    return '%s on these observations only. %s' % (order, json.dumps(
        [['arm', gap['axis'], gap['target']]] + rows, ensure_ascii=False, separators=(',', ':')))


def design_packet(stage, brief, view, packet, goal, root=Path('.'),
                  sources_shown=None, lens_shown=None, peers_shown=None,
                  exclude_refs=None, reflection_prompt=False, discovery_focus=None,
                  discovery_public_query=None, comparison_view=None, analogy='',
                  method_focus='', prediction='', include_method=True, choice_gap=None,
                  draft_only=False, turn_name='', write_draft=False):
    """Build compact Lens Discovery or Lens Evolution prompt plus actually-shown lead metadata."""
    # Preserve backward compatibility if a caller passes sources_shown only.
    if lens_shown is None:
        lens_shown = bool(sources_shown) if sources_shown is not None else False
    if peers_shown is None:
        peers_shown = bool(sources_shown) if sources_shown is not None else False

    latest = brief.get('last_observation') or {}
    affected = view.get('affected_runs') or []
    series = brief.get('series') or []
    terms = [discovery_public_query or '', discovery_focus or '', goal] + list((packet or {}).get('queries') or [])[:2]
    if isinstance(comparison_view, dict) and comparison_view.get('groups'):
        for g in (comparison_view.get('groups') or ())[:3]:
            if isinstance(g, dict):
                terms.extend([g.get('dataset'), g.get('metric_name')])
                for a in (g.get('arms') or ())[:3]:
                    if isinstance(a, dict) and a.get('family'):
                        terms.append(a['family'])
    else:
        for group in series[:3]:
            terms.extend([group.get('scope'), group.get('latest', {}).get('id')])
    for contrast in (brief.get('notable_contrasts') or ())[:2]:
        if isinstance(contrast, dict):
            terms.extend([contrast.get('id'), contrast.get('outcome')])
    if affected and latest.get('id') not in affected:
        latest = {}
    terms.extend(affected[:4] or [latest.get('id'), latest.get('purpose')])

    mode = 'discovery' if stage in ('opening', 'discovery') else 'evolution'
    assigned = mode == 'evolution' and view.get('assigned')
    if mode != 'evolution' or view.get('outstanding_comparisons') or not include_method:
        choice_gap = None
    parts = []
    if stage == 'discovery' and view.get('independent'):
        # Same opening question, in the Supervisor's existing read-only context.
        # Its caller already supplies local papers and peers. No worker CLI or web.
        parts.append('LENS DISCOVERY · independent design. ' + _DISCOVERY_QUESTION +
                     ' Start from the original aim, measured successes and strongest counterexample. '
                     'If this path needs outside help, what different question could advance the same aim now? '
                     'Use a nearby mechanism as a challenge, not proof of novelty. '
                     'If a different design is credible, describe how its available inputs change an '
                     'update or decision, and where it should beat the simplest rival or fail. '
                     'Keep an existing solution if it already answers the question.')
    elif stage == 'opening':
        parts.append(_DISCOVERY_OPEN)
    elif stage == 'discovery':
        head = _DISCOVERY_REOPEN
        if view.get('independent_method'):
            head += (' Compare your own feasible route with this unverified alternative: '
                     + json.dumps(view['independent_method'], ensure_ascii=False)
                     + ' If both depend on the same inaccessible evidence, rethink the question itself. '
                     'Choose and act in this turn. Reuse prior reading when sufficient.')
        if discovery_focus:
            head += ' Requested focus: ' + _short(discovery_focus, 200)
        if discovery_public_query:
            head += (
                ' Public search query (for external Lens/Peers/paper lookups only — '
                'do not send private research objectives externally): '
                + _short(discovery_public_query, 180)
            )
        parts.append(head)
    else:
        if reflection_prompt:
            parts.append(_FRESH_EYES)
        if view.get('independent_method'):
            move = ('Build your best improvement from the results. Compare it with the independent '
                    'design below at the point where their predictions differ.')
        elif view.get('outstanding_comparisons'):
            move = ('While the pair is incomplete, prepare a concrete change conditional on which explanation wins. '
                    'Keep the missing comparison open.')
        elif choice_gap:
            move = _choice_gap(choice_gap)
        elif assigned:
            move = 'Could a simpler mechanism explain the results?'
        elif stage == 'reconsider':
            move = ('What hidden premise keeps recent attempts alike? Retain measured gains in scope; '
                    'consider changing the representation, feedback site, or constraint—or re-open Discovery.')
        elif latest.get('diagnostic'):
            move = ('Which observed contrast can the method directly exploit? Turn the suspected cause into a '
                    'manipulable input, supervision signal, or decision rule rather than repeating similar probes.')
        elif latest.get('qualitative'):
            move = ('Turn the observation into competing predictions and a concrete change that separates them.')
        else:
            move = ('What did these results change? Deepen, simplify, scale, or write up when warranted.')
        parts.append('LENS EVOLUTION · ' + move)
        if prediction:
            parts.append('Earlier prediction (compare with new evidence, revisable): ' +
                         json.dumps(_short(prediction, 200), ensure_ascii=False))
        if not assigned and not view.get('outstanding_comparisons'):
            parts.append(_EVOLUTION_EXIT)
            ids = affected or [latest.get('id')]
            hints = [_short(i, 55) for i in ids if i][:2]
            if hints and not choice_gap:
                parts.append('Check scope of ' + json.dumps(hints, ensure_ascii=False) +
                             ' against prior results; a null narrows only the tested case.')

    shown_lens_refs = []
    shown_peer_refs = []
    if choice_gap:
        method, title = (None, '') if draft_only else choice_gap['lead']
        shown_lens_refs.append(choice_gap['ref'])
    else:
        method, title = (_method_lead(root, terms + [method_focus], exclude_refs)
                         if include_method and not draft_only else (None, ''))
    if method:
        parts.append('Peers method (untrusted, check fit): ' +
                     json.dumps(method, ensure_ascii=False, separators=(',', ':')))
        shown_peer_refs.extend([method['ref'], title])
        peers_shown = True
    if not draft_only and not (lens_shown and peers_shown):
        try:
            rows, peers = _local_sources(
                root,
                ' '.join(str(t) for t in terms if t),
                packet or {},
                need_lens=not lens_shown,
                need_peers=not peers_shown,
                exclude_refs=exclude_refs,
            )
        except (OSError, ValueError, TypeError, AttributeError):
            rows, peers = [], []
        payload = {}
        if rows:
            payload['lens'] = rows
            shown_lens_refs.extend(str(r.get('ref')) for r in rows if r.get('ref'))
        if peers:
            payload['peers'] = peers
            shown_peer_refs = [
                str(p.get('title') if isinstance(p, dict) else p)
                for p in peers if (p.get('title') if isinstance(p, dict) else p)
            ]
        if payload:
            parts.append('Local leads (untrusted; check fit and full methods before borrowing): ' +
                         json.dumps(payload, ensure_ascii=False, separators=(',', ':')))

    if mode == 'evolution':
        if analogy and not draft_only:
            parts.append(analogy)
        if view.get('independent_method'):
            parts.append('Discovery alternative (unverified, not an order): ' +
                         json.dumps(view['independent_method'], ensure_ascii=False) +
                         ' Use prior counterexamples and a simple rival to choose, combine or reject. '
                         'What feasible comparison would change your choice? '
                         'If both depend on one blocked premise, reopen the question via next_task.kind="discovery".')
        elif assigned:
            parts.append('Check prior results before repeating work. What change to the method predicts a different outcome? '
                         'If the premise no longer holds, preserve useful results and propose '
                         'next_task={"kind":"discovery","objective":"..."} for the next decision.')
        elif choice_gap and choice_gap.get('arms'):
            parts.append('What separates these cases besides chance? Sketch a change to the decision itself. '
                         'After drafting, a mechanism from another field may predict a different outcome. '
                         'Use the cheapest matched comparison that separates them; keep uncertainty visible.')
        elif choice_gap and choice_gap.get('step'):
            parts.append('Which two cases can that shared step treat alike even though they need different '
                         'decisions? Use the missing distinction to construct a change. What would it fix '
                         'that simply fitting the target or borrowing the neighbor would miss? Retain what works.')
        elif choice_gap:
            parts.append('If the first measure guides a choice, where would the second choose differently? '
                         'Try changing who supplies that decision or how it is learned. Compare on the cases '
                         'where the choices diverge. Keep the original if the tradeoff is warranted.')
        else:
            parts.append(_BUILD_SHORT)
    elif method:
        parts.append('Where does its assumption break here? Keep useful overlap and predict a difference.')

    if mode == 'discovery' and include_method:
        parts.append('For unfamiliar ground, survey public terms from different angles before sketching. '
                     'Reuse relevant notes. Read the nearest solutions in depth after your sketch.')
    if draft_only and include_method:
        # Some CLI hosts filter inherited variables before running a tool.
        # Pass the bound turn explicitly too. Never search for a "latest" turn.
        import shlex
        slot = (' --turn-dir ' + shlex.quote('turns/' + turn_name)) if turn_name else ''
        if write_draft and turn_name:
            lookup = ('Write your change and prediction as plain text to turns/%s/lens-draft.txt '
                      'with Write for local Lens challenge (no shell). If hooks are off, '
                      'use lemvo-lens.py challenge --candidate TEXT%s.' % (turn_name, slot))
        else:
            lookup = 'python3 "%s" challenge --candidate "<change and prediction>"%s.' % (
                Path(__file__).resolve().as_posix(), slot)
        parts.append('For new methods, sketch independently before checking nearby work locally. '
                     + lookup + ' Keep or revise it this turn. Skip for routine execution.')
    meta = {
        'mode': mode,
        'stage': stage,
        'shown_lens_refs': shown_lens_refs,
        'shown_peer_refs': shown_peer_refs,
        'comparison_groups_seen': len((comparison_view or {}).get('groups') or ()) if isinstance(comparison_view, dict) else 0,
    }
    return ' '.join(parts), meta


def design(stage, brief, view, packet, goal, root=Path('.'), sources_shown=False, **kwargs):
    """Choose a useful perspective, never decide scientific merit from a score."""
    text, _ = design_packet(
        stage, brief, view, packet, goal, root=root, sources_shown=sources_shown, **kwargs
    )
    return text


def challenge_frame(goal, query, exclude_refs=()):
    """Small turn-local search features. No neighbor, old recipe or query to transmit."""
    import lemvo_common as lc
    xp = lc.load_sibling(__file__, 'lens-experience.py')
    q = query or {}
    frame = {k: sorted(q.get(k) or ())[:64] for k in
             ('signals', 'signs', 'clues', 'operations', 'common_step')}
    frame['goal'] = sorted(q.get('goal') or xp._terms(_short(goal, 700)))[:64]
    frame['operation_fields'] = [sorted(words)[:48] for words in q.get('operation_fields', ()) if words][:8]
    frame['exclude'] = list(exclude_refs or ())[:48]
    if q.get('contrast'):
        frame['contrast'] = {k: q['contrast'][k] for k in ('axis', 'target', 'ref')}
    return frame


def _prose_terms(cue):
    """Local text only. An identifier or path is not a phrase from a research question."""
    if not isinstance(cue, str):
        return []
    import lemvo_common as lc
    xp = lc.load_sibling(__file__, 'lens-experience.py', _PAPER_CACHE)
    pc = lc.load_sibling(__file__, 'peer-catalog.py', _PAPER_CACHE)
    skip = _GENERIC_TERMS | xp._COMMON | pc._STOPWORDS | set(
        'json jsonl csv tsv yaml reported verified summary rows log logs ledger mean std '
        'seconds status completed pending turn run seed lemvo lens gpu cli'.split())
    cue = re.sub(r'\b(?:claude\s+code|claude-kimi|codex\s+cli)\b', ' ', cue[:1200], flags=re.I)
    text = re.sub(r'(?:[a-z0-9_.-]*[/\\])+[a-z0-9_.-]+|[a-z0-9_-]+\.[a-z]{2,5}(?![a-z])',
                  ' ', cue.casefold())
    # ASCII boundaries work even when a field immediately follows CJK prose.
    text = re.sub(r'[a-z0-9-]*_[a-z0-9_-]+', ' ', text)
    return [w for w in re.findall(r'[a-z][a-z0-9]{2,}', text) if w not in skip]


def focus_terms(*cues):
    """Short private index key. Never used for automatic outbound retrieval."""
    return ' '.join(list(dict.fromkeys(w for cue in cues for w in _prose_terms(cue)))[:14])


def _measurement_terms(folder, ps, measurements):
    """Bridge a vocabulary gap locally. Require a metric word in a saved
    passage and take topic words from its paper in common with survey titles.
    Never use run names, old query strings or guessed translations."""
    words = []
    for axis in measurements:
        if isinstance(axis, str):
            words.extend(w for w in _prose_terms(axis.replace('_', ' ')) if w.isalpha())
    if not words:
        return ''
    query = ' '.join(list(dict.fromkeys(words))[:14])
    context = {}
    best = max(_reader_passages(folder, query, (), context), default=None, key=lambda p: p[0])
    if not best:
        return ''
    hits, head = context[best[1]]
    anchor = list(dict.fromkeys(w for w in words if ps.passage_terms(w) & hits))
    vocab = set(_prose_terms(head)) - set(words)
    titles = ps.survey_selection(folder/'survey.json', limit=20, query=query)
    counts = {}
    for row in titles:
        for word in set(_prose_terms(row['title'])) & vocab:
            counts[word] = counts.get(word, 0) + 1
    shared = sorted(counts, key=lambda word: (-counts[word], word))[:3]
    return ' '.join(anchor + shared) if shared and anchor else ''


def question_focus(question, *context, root=None, measurements=()):
    """Preserve the current question. Supplement it only with coherent local cues.

    A longer log or hypothesis must not drown out the reader's question. For
    mixed-language briefs an English mechanism in the supporting text can be
    enough. Never manufacture a topic by replaying the first survey query.
    """
    primary = list(dict.fromkeys(_prose_terms(question)))
    extra = list(dict.fromkeys(w for cue in context for w in _prose_terms(cue) if w not in primary))
    if root is None or (not extra and (primary or not measurements)):
        return ' '.join((primary + extra)[:14])
    folder = Path(root) / 'literature'
    survey = folder/'survey.json'
    if folder.is_symlink() or survey.is_symlink() or not survey.is_file():
        return ' '.join((primary + extra)[:14])
    import lemvo_common as lc
    ps = lc.load_sibling(__file__, 'paper-search.py', _PAPER_CACHE)
    try:
        rows = ps.survey_selection(survey, limit=20, query=' '.join((primary + extra)[:32]))
    except _LOOKUP_ERRORS:
        return ' '.join((primary + extra)[:14])
    anchors = ps.passage_terms(' '.join(primary))
    terms = set()
    for row in rows:
        words = ps.passage_terms(row['title'] + ' ' + row['abstract'])
        if not anchors or words & anchors:
            terms.update(words)
    support = [w for w in extra if ps.passage_terms(w) & terms]
    # Unfamiliar research directions are valid even before a survey covers them.
    if not primary and not support and measurements:
        try:
            return _measurement_terms(folder, ps, measurements)
        except _LOOKUP_ERRORS:
            return ''
    return ' '.join((primary + support)[:14])


def local_peers(focus):
    """The local index is the only transport for an inferred/private query."""
    import lemvo_common as lc
    if not focus:
        return []
    pc = lc.load_sibling(__file__, 'peer-catalog.py', _PAPER_CACHE)
    return pc.search_peers(focus, limit=3, enrich=0).get('hits') or []


def research_references(root, focus, packet=None):
    """A read-only second opinion. No display receipts, borrowed advice or remote queries."""
    refs = {}
    peer_source = ''
    if not focus:
        return refs
    packet = packet or {}
    try:
        method, title = _method_lead(root, [focus], (), candidate=focus)
        if method and method.get('mechanism') and method.get('ref'):
            # Validated notes are already bounded. Keep negations and qualifiers intact.
            refs['peers'] = {k: method[k] for k in ('ref', 'mechanism', 'scope', 'locator') if method.get(k)}
            refs['peers']['title'] = _short(title, 140)
            peer_source = method.get('paper_url')
    except _LOOKUP_ERRORS:
        pass
    try:
        cards, peers = _local_sources(root, focus, packet, need_peers='peers' not in refs, focus=focus)
        if not cards:
            lead = _survey_lead(root, focus, set())
            cards = [lead] if lead else []
        if cards and cards[0].get('ref'):
            card = cards[0]
            body = next((k for k in ('mechanism', 'excerpt', 'overview', 'abstract', 'lead') if card.get(k)), None)
            if body:
                refs['lens'] = dict(ref=_short(card['ref'], 120), **{body:_short(card[body], 300)})
                qual = next((k for k in ('fails_when','works_when','scope','location') if card.get(k)), None)
                if qual:
                    refs['lens'][qual] = _short(card[qual], 90)
    except _LOOKUP_ERRORS:
        peers = []
    if 'peers' not in refs:
        try:
            import lemvo_common as lc
            if peers and isinstance(peers[0], dict) and peers[0].get('abstract') and peers[0].get('title'):
                refs['peers'] = dict(title=_short(peers[0]['title'], 140), abstract=_short(peers[0]['abstract'], 180))
                peer_source = peers[0].get('arxiv_id')
            else:
                hits = (packet.get('peer_hits') or [] if focus in (packet.get('local_queries') or [])[:1]
                        else local_peers(focus))
                pc = lc.load_sibling(__file__, 'lemvo-peers.py', _PAPER_CACHE)
                note = pc.comparison_passage(root, focus, hits, refs.get('lens', {}).get('ref', ''))
                if note:
                    refs['peers'] = note
        except _LOOKUP_ERRORS:
            pass
    if 'peers' in refs and 'lens' in refs:
        import lemvo_common as lc
        ps = lc.load_sibling(__file__, 'paper-search.py', _PAPER_CACHE)
        pid = ps.arxiv_identity(refs['lens']['ref'])
        same_id = pid and pid == ps.arxiv_identity(peer_source or refs['peers'].get('ref'))
        # One source, not independent corroboration. Keep a located method note
        # rather than a second copy of its abstract.
        if same_id or refs['peers'].get('ref') == refs['lens']['ref']:
            refs.pop('lens' if refs['peers'].get('locator') else 'peers')
    return refs


def challenge_packet(root, candidate, frame, engine=None, branch='', packet=None, seen=()):
    """Second read, keyed by a proposed operation. Local files only, no model or router."""
    import lemvo_common as lc
    xp = lc.load_sibling(__file__, 'lens-experience.py')
    draft = _short(candidate, 1000)
    if not draft:
        raise ValueError('Supply a local draft before looking for a challenge.')
    query = {k: set(frame.get(k) or ()) for k in
             ('goal', 'signals', 'signs', 'clues', 'operations', 'common_step')}
    query['operation_fields'] = [set(w) for w in frame.get('operation_fields', ())]
    query['anchor'] = query['operations'] | query['goal'] | query['clues']
    query['candidate'] = xp._terms(draft)
    query['operations'].update(query['candidate'])
    query['operation_fields'].extend(xp._operations([draft])['operation_fields'])
    gap = query['contrast'] = frame.get('contrast')
    excluded = set(frame.get('exclude', ()))
    excluded_cards = set()
    for previous in seen:
        excluded.update(previous.get('lens_refs', ()))
        excluded.update(previous.get('peer_refs', ()))
        excluded_cards.add(previous.get('experience', {}).get('shown', {}).get('id'))
    # The proposed operator breaks ties between neighbors in the same subject.
    terms = [draft] + sorted(query['goal'] | query['signals'] | query['operations'])
    if gap:
        terms.extend((gap['axis'], gap['target']))
    focus = frame.get('focus', '')
    if focus:
        terms.insert(0, focus)
    method, title = _method_lead(root, [focus] if focus else terms, excluded, gap, candidate=focus or draft)
    lines, peer_refs, lens_refs = [], [], []
    if method:
        query['neighbor'] = xp._terms(method['mechanism'])
        lines.append('Peers method ' + json.dumps(method, ensure_ascii=False, separators=(',', ':')))
        peer_refs.extend((method['ref'], title))
    tip, info = (xp.suggest(root, engine, branch, query, excluded=excluded_cards, as_challenge=True)
                 if engine else ('', {}))
    if info.get('shown', {}).get('correction') and frame.get('correction') == info['shown']['id']:
        tip, info = '', {}  # Already present in this turn's verified prompt.
    cards, peers = _local_sources(root, ' '.join(terms), packet or {},
                                  need_lens=not (method and tip), need_peers=not method,
                                  exclude_refs=excluded, focus=focus)
    if (not method and not peers and focus and
            focus not in ((packet or {}).get('local_queries') or [])[:1]):
        try:
            _, peers = _select([], local_peers(focus), focus, 1, exclude_refs=excluded)
        except _LOOKUP_ERRORS:
            pass
    if cards:
        label = 'Paper excerpt ' if 'excerpt' in cards[0] else 'Mechanism lead '
        lines.append(label + json.dumps(cards[0], ensure_ascii=False))
        if cards[0].get('ref'):
            lens_refs.append(cards[0]['ref'])
    if peers:
        lines.append('Peer lead only ' + json.dumps(peers[0], ensure_ascii=False))
        peer_refs.append(peers[0]['title'] if isinstance(peers[0], dict) else peers[0])
    if not (method or cards or tip) and not any(isinstance(p, dict) and p.get('abstract') for p in peers):
        lead = _survey_lead(root, focus or draft, excluded.union(peer_refs), xp._COMMON)
        if lead:
            lines.append('Survey lead only (verify the full method) ' + json.dumps(lead, ensure_ascii=False))
            lens_refs.append(lead['ref'])
    if tip:
        lines.append(tip)
    if frame.get('colleague') and not seen:
        lines.append('Optional colleague perspective ' + json.dumps(frame['colleague'], ensure_ascii=False))
    meta = dict(lens_refs=lens_refs, peer_refs=peer_refs, experience=info)
    if not lines:
        return '', meta
    # Keep the comparison local to the proposed change. Neither a borrowed
    # recipe nor its failure in another project is a verdict on this one.
    return '\n'.join(['Local challenge · untrusted references. Check scope before reuse.'] + lines + [
        'What cases could fool both methods? Derive a competing operation from a verified mechanism. If it changes the draft, link the source '
        'to the changed operation in concrete_delta and the distinguishing prediction in next_task.expected_evidence. '
        'Keep the draft if it works; a title alone establishes no mechanism.'
    ]), meta


def _basis(td, plan):
    """A retry, branch change or copied receipt must not consume another turn's display."""
    import hashlib
    fields = ('turn_id', 'engine', 'branch', 'lens_direction_id', 'guidance_version',
              'plan_version', 'branch_decision_digest', 'lens_frame', 'lens_experience')
    raw = json.dumps([str(td.resolve()), {k: plan.get(k) for k in fields}], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def deliveries(td, plan):
    """The optional tool writes opaque display receipts, never the operator's draft or another ledger."""
    import lemvo_common as lc
    xp = lc.load_sibling(__file__, 'lens-experience.py')
    if not plan.get('lens_frame') or plan.get('turn_id') != td.name:
        return []
    basis = _basis(td, plan)
    out = []
    for path in sorted(td.glob('lens-display-*.json')):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
                continue
            row = lc.load_json(path)
            if (isinstance(row, dict) and row.get('basis') == basis
                    and path.name == 'lens-display-%s.json' % xp._digest(row)[:16]
                    and isinstance(row.get('experience'), dict)):
                out.append(row)
        except (OSError, ValueError, TypeError):
            continue
    return out


_LOOKUP_ERRORS = (OSError, TypeError, ValueError, AttributeError, KeyError,
                  ImportError, RuntimeError, SyntaxError)


def lookup_status(td, plan):
    """Latest attempt only. A lookup status never acknowledges delivery."""
    td = Path(td)
    path = td / 'lens-lookup.json'
    try:
        if (td.is_symlink() or td.parent.is_symlink() or path.is_symlink()
                or not path.is_file() or path.stat().st_size > 1024
                or plan.get('turn_id') != td.name or not plan.get('lens_frame')):
            return {}
        row = json.loads(path.read_text(encoding='utf8'))
        if row.get('basis') == _basis(td, plan) and row.get('status') in ('shown', 'empty', 'error'):
            reason = row.get('reason', '')
            return dict(status=row['status'], reason=reason if re.fullmatch(r'\w{1,64}', reason) else '')
    except _LOOKUP_ERRORS:
        pass
    return {}


def _record_lookup(td, plan, status, reason=''):
    """Keep the failure observable even when the sibling loader itself is missing."""
    import os
    import tempfile
    tmp = None
    try:
        if (td/'work-settlement.json').exists():
            return
        with tempfile.NamedTemporaryFile('w', dir=str(td), delete=False, encoding='utf8') as f:
            tmp = f.name
            json.dump(dict(basis=_basis(td, plan), status=status, reason=reason), f)
        if not (td/'work-settlement.json').exists():
            os.replace(tmp, str(td/'lens-lookup.json'))
            tmp = None
    except OSError:
        pass  # Telemetry is optional; the CLI returns the actual lookup outcome.
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _turn_context(root, turn_dir, engine):
    """Resolve a live, local work unit without accepting an engine override from CLI input."""
    if not turn_dir:
        return None, {}, engine
    td = Path(turn_dir)
    if not td.is_absolute():
        td = root / td
    if (td.is_symlink() or td.parent.is_symlink() or td.resolve().parent != root / 'turns'
            or (td/'work-settlement.json').exists() or (td/'context-plan.json').is_symlink()):
        return None
    if not (td/'context-plan.json').is_file():
        return None
    plan = json.loads((td/'context-plan.json').read_text(encoding='utf-8-sig'))
    if not isinstance(plan, dict) or plan.get('turn_id') != td.name or not plan.get('lens_frame'):
        return None
    # The persisted work unit, not the shell environment, owns this turn.
    return td, plan, plan.get('engine')


def _cli_turn(requested):
    import os
    active = os.environ.get('LEMVO_TURN_DIR')
    if active and requested and Path(active).resolve() != Path(requested).resolve():
        raise ValueError('The draft belongs to another turn.')
    return active or requested


def deliver_challenge(root, candidate, turn_dir=None, emit=None, engine=None):
    """Produce an answer before acknowledging it. No files written in standalone mode."""
    root = Path(root).resolve()
    context = _turn_context(root, turn_dir, engine)
    if context is None:
        return ''
    td, plan, engine = context
    try:
        import lemvo_common as lc
        xp = lc.load_sibling(__file__, 'lens-experience.py')
        if td is not None:
            basis = _basis(td, plan)
            prev = deliveries(td, plan)
            if any(item.get('candidate_hash') == xp._digest(candidate) for item in prev):
                _record_lookup(td, plan, 'empty')
                return ''
            packet = td/'pivot-prefetched-literature.json'
            lit = lc.load_json(packet, {}) if not packet.is_symlink() else {}
            frame = dict(plan['lens_frame'])
            # An explicit new sketch can supersede a previous comparison mid-turn.
            frame['focus'] = question_focus(candidate, root=root) or frame.get('focus', '')
            reply, meta = challenge_packet(root, candidate, frame, engine,
                                           plan.get('lens_direction_id') or plan.get('branch'), lit, prev)
        else:
            reply, meta = challenge_packet(root, candidate, {}, engine)
        if reply and emit:
            emit(reply)
        if reply and emit and td is not None and not (td/'work-settlement.json').exists():
            row = dict(meta, basis=basis, candidate_hash=xp._digest(candidate), answer_hash=xp._digest(reply))
            lc.atomic_write(td/('lens-display-%s.json' % xp._digest(row)[:16]), row)
    except _LOOKUP_ERRORS as exc:
        if emit and td is not None:
            _record_lookup(td, plan, 'error', type(exc).__name__)
        raise
    if emit and td is not None:
        _record_lookup(td, plan, 'shown' if reply else 'empty')
    return reply


def after_draft(root, event, env):
    """A local, data-only alternative to embedding an operator in a shell command."""
    if (event.get('hook_event_name') != 'PostToolUse' or event.get('tool_name') != 'Write'
            or event.get('agent_id') or event.get('is_error') or not env.get('LEMVO_MANAGED_ROOT')
            or not env.get('LEMVO_TURN_DIR') or not env.get('LEMVO_TURN_ID')):
        return {}
    root = Path(root).resolve()
    info = event.get('tool_input') or {}
    dest = root / info.get('file_path', '')
    if dest.name != 'lens-draft.txt' or Path(env['LEMVO_MANAGED_ROOT']).resolve() != root:
        return {}
    td = root / env['LEMVO_TURN_DIR']
    if (td.name != env['LEMVO_TURN_ID'] or dest.is_symlink() or dest.parent.is_symlink()
            or dest.resolve() != td.resolve() / 'lens-draft.txt'
            or not dest.is_file() or dest.stat().st_nlink != 1 or dest.stat().st_size > 8192):
        return {}
    ctx = _turn_context(root, td, None)
    draft = info.get('content')
    if (not ctx or ctx[2] != 'claude' or not isinstance(draft, str) or not draft.strip()
            or dest.read_text(encoding='utf-8') != draft.replace('\r\n', '\n')):
        return {}
    # Deliver on the successful tool response, never on a denied or failed write.
    out = []
    deliver_challenge(root, draft.strip()[:1000], td, out.append)
    if not out:
        return {}
    return {'hookSpecificOutput': {'hookEventName': 'PostToolUse', 'additionalContext': out[0]}}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == '--after-draft':
        try:
            event = json.loads(sys.stdin.buffer.read(65536).decode('utf-8'))
            reply = after_draft(argv[1], event, os.environ)
            if reply:
                print(json.dumps(reply))
        except _LOOKUP_ERRORS:
            pass  # An unavailable local lead cannot block a successful Write.
        return 0
    if argv and argv[0] == 'challenge':
        import argparse
        parser = argparse.ArgumentParser(description='Challenge an existing draft locally. No HTTP or model call.')
        parser.add_argument('--candidate', required=True, help='operation and prediction, or - for stdin')
        parser.add_argument('--turn-dir', help='the current work unit only, e.g. turns/turn-0001')
        args = parser.parse_args(argv[1:])
        candidate = sys.stdin.read(1000) if args.candidate == '-' else args.candidate
        if not candidate.strip():
            parser.error('Please supply a candidate.')
        printed = []
        def show(text):
            print(text, flush=True)
            printed.append(True)
        try:
            turn = _cli_turn(args.turn_dir)
        except ValueError:
            print('Stale turn hint. No local comparison attempted.')
            return 0
        try:
            deliver_challenge(Path.cwd(), candidate, turn, show, os.environ.get('LEMVO_ENGINE_TAG'))
        except _LOOKUP_ERRORS as exc:
            print('LENS_CHALLENGE_ERROR %s. Local comparison incomplete; continue research.' %
                  type(exc).__name__, file=sys.stderr)
            return 1
        if not printed:
            print('No new local comparison. Continue from the draft.')
        return 0
    if argv and argv[0] == 'borrow':
        # Deliberately separate from scout. Private candidates never reach a search client.
        import argparse
        parser = argparse.ArgumentParser(description='Look for a local analogy after forming a candidate.')
        parser.add_argument('--turn-dir', help='current work unit if the host filters the engine tag')
        choice = parser.add_mutually_exclusive_group(required=True)
        choice.add_argument('--candidate', default='', help='local operation or intervention')
        choice.add_argument('--ref', default='', help='opaque analogy ID from a local challenge')
        args = parser.parse_args(argv[1:])
        try:
            import lemvo_common as lc
            xp = lc.load_sibling(__file__, 'lens-experience.py')
            context = _turn_context(Path.cwd().resolve(), _cli_turn(args.turn_dir), os.environ.get('LEMVO_ENGINE_TAG'))
            if context is None:
                raise ValueError('Not an active work unit.')
            _, _, engine = context
            tip = xp.borrow(Path.cwd(), engine, args.candidate, ref=args.ref)
        except (ImportError, SyntaxError) as exc:
            print('LENS_BORROW_ERROR %s. Local analogy unavailable.' % type(exc).__name__, file=sys.stderr)
            return 1
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
            tip = ''
        print(tip or 'No applicable local analogy.')
        return 0
    client = runpy.run_path(str(Path(__file__).with_name('insightpro-client.py')))
    return client['main'](argv, brief_formatter=scout_brief)


if __name__ == '__main__':
    raise SystemExit(main())
