#!/usr/bin/env python3
"""One unified ideation core (Lens Discovery & Lens Evolution). No extra model or scheduler."""
from pathlib import Path
import json
import re
import runpy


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
                if line.startswith('- Links:'):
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
        scored_peers.append((sc, -idx, p))
    scored_peers.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    picked_peers = []
    for _, _, p in scored_peers[:count]:
        if isinstance(p, dict):
            entry = {'title': _short(p.get('title'), 145)}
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
        if line.startswith(('- Counts:', '- Degraded backend notes:', '- Unindexed recent')):
            lines.append(_short(line, 180))
    for name, data in [('Papers', papers[:4]), ('Lens', rows), ('Peers', picked_peers)]:
        if data:
            lines.append(name + ' ' + json.dumps(data, ensure_ascii=False))
    lines.append('Compare the closest work with a distinct mechanism. Verify key claims before reuse.')
    return '\n'.join(lines)


# Unified Lens Discovery & Lens Evolution moves.
# Grounded in InsightPro G01-G06 + non-redundant reframing moves + paper-to-method/neighbor-to-method.
_DISCOVERY_OPEN = (
    'LENS DISCOVERY (opening): Map the closest real methods and why prior attempts fall short before locking a route. '
    'Choose freely across mechanism combination, cross-domain transfer, rethinking hidden constraints/premises, '
    'reattribution, representational/granularity shift, or simplicity (never a checklist). '
    'Ground the candidate via paper-to-method / neighbor-to-method: name what input, supervision, representation, '
    'operator or decision changes in code, and the first discriminating comparison.'
)
_DISCOVERY_REOPEN = (
    'LENS DISCOVERY (clean-slate re-opening with verified facts preserved; prior next_task/tuning inertia withheld, files stay on disk): '
    'Treat this as a fresh takeover informed by all measured positives, failure conditions, and open anomalies. '
    'Use active public-term Lens/Peers/full-text lookups only where knowledge is missing, re-examine hidden premises or '
    'representations, and ground a concrete mechanism change via paper-to-method / neighbor-to-method. '
    'Retaining and deepening the strongest existing route remains valid if it still wins fresh scrutiny.'
)
_BUILD_SHORT = (
    'Make any method change concrete (producer -> consumer, code path, fair parent comparison). '
    'Overlap is reusable material, never a veto; keep scope honest.'
)
_EVOLUTION_EXIT = (
    'If a core premise broke or a deeper anomaly emerged, re-scout now with lemvo-lens.py (public terms) '
    'or request a clean-slate Discovery next turn via next_task={"kind":"discovery","objective":"..."} '
    '(optional public_query).'
)
_FRESH_EYES = (
    'FRESH-EYES REFLECTION (one-shot on current branch evidence; advisory, never a forced pivot): '
    'If you took over this project today knowing all verified facts above—with zero sunk cost in prior code—'
    'would you still pursue this route, change its premise/mechanism, or re-open Discovery?'
)


def _local_sources(root, query, packet, need_lens=True, need_peers=True, exclude_refs=None):
    """Bound disk reads. Do not send project text to a search endpoint."""
    cards, peers = [], []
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
                if p.get('abstract'):
                    item['abstract'] = _short(p['abstract'], 165)
                peers.append(item)
    d = Path(root) / 'literature'
    if (need_lens or need_peers) and d.is_dir() and not d.is_symlink():
        files = sorted((p for p in d.glob('scout*.md') if not p.is_symlink() and p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[:3]:
            with path.open('rb') as f:
                saved, hits, _ = _sources(f.read(131072).decode('utf8', 'replace'))
            if need_lens:
                for c in saved:
                    c['ref'] = path.name + ' ' + c['ref']
                cards.extend(saved)
            if need_peers:
                peers.extend(hits)
    rows, picked_peers = _select(
        cards if need_lens else [],
        peers if need_peers else [],
        query,
        1,
        exclude_refs=exclude_refs,
    )
    return (rows if need_lens else []), (picked_peers if need_peers else [])


def design_packet(stage, brief, view, packet, goal, root=Path('.'),
                  sources_shown=None, lens_shown=None, peers_shown=None,
                  exclude_refs=None, reflection_prompt=False, discovery_focus=None,
                  discovery_public_query=None):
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
    for group in series[:3]:
        terms.extend([group.get('scope'), group.get('latest', {}).get('id')])
    for contrast in (brief.get('notable_contrasts') or ())[:2]:
        if isinstance(contrast, dict):
            terms.extend([contrast.get('id'), contrast.get('outcome')])
    if affected and latest.get('id') not in affected:
        latest = {}
    terms.extend(affected[:4] or [latest.get('id'), latest.get('purpose')])

    mode = 'discovery' if stage in ('opening', 'discovery') else 'evolution'
    parts = []
    if stage == 'opening':
        parts.append(_DISCOVERY_OPEN)
    elif stage == 'discovery':
        head = _DISCOVERY_REOPEN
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
        if view.get('outstanding_comparisons'):
            move = ('While the pair is incomplete, prepare a concrete change conditional on which explanation wins. '
                    'Keep the missing comparison open.')
        elif stage == 'reconsider':
            move = ('What hidden premise keeps recent attempts alike? Retain measured gains in scope; '
                    'consider changing the representation, feedback site, or constraint—or re-open Discovery.')
        elif latest.get('diagnostic'):
            move = ('Which observed contrast can the method directly exploit? Turn the suspected cause into a '
                    'manipulable input, supervision signal, or decision rule rather than repeating similar probes.')
        elif latest.get('qualitative'):
            move = ('Turn the observation into competing predictions and a concrete change that separates them.')
        else:
            move = ('What changed relative to the strongest fair alternative? Deepen, simplify, scale, or write up '
                    'when evidence is strong; if a specific gap blocks progress, target it with a mechanism change or '
                    'focused `lemvo-lens.py collide --anomaly "<public terms>"`.')
        parts.append('LENS EVOLUTION · ' + move)
        parts.append(_BUILD_SHORT)
        if not view.get('outstanding_comparisons'):
            parts.append(_EVOLUTION_EXIT)
            ids = affected or [latest.get('id')]
            hints = [_short(i, 55) for i in ids if i][:2]
            if hints:
                parts.append('Check scope of ' + json.dumps(hints, ensure_ascii=False) +
                             ' against prior results; a null narrows only the tested case.')

    shown_lens_refs = []
    shown_peer_refs = []
    if not (lens_shown and peers_shown):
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
            shown_lens_refs = [str(r.get('ref') or '') for r in rows if r.get('ref')]
        if peers:
            payload['peers'] = peers
            shown_peer_refs = [
                str(p.get('title') if isinstance(p, dict) else p)
                for p in peers if (p.get('title') if isinstance(p, dict) else p)
            ]
        if payload:
            parts.append('Local leads (untrusted; check fit and full methods before borrowing): ' +
                         json.dumps(payload, ensure_ascii=False, separators=(',', ':')))

    meta = {
        'mode': mode,
        'stage': stage,
        'shown_lens_refs': shown_lens_refs,
        'shown_peer_refs': shown_peer_refs,
    }
    return ' '.join(parts), meta


def design(stage, brief, view, packet, goal, root=Path('.'), sources_shown=False, **kwargs):
    """Choose a useful perspective, never decide scientific merit from a score."""
    text, _ = design_packet(
        stage, brief, view, packet, goal, root=root, sources_shown=sources_shown, **kwargs
    )
    return text


def main(argv=None):
    client = runpy.run_path(str(Path(__file__).with_name('insightpro-client.py')))
    return client['main'](argv, brief_formatter=scout_brief)


if __name__ == '__main__':
    raise SystemExit(main())
