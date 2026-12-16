#!/usr/bin/env python3
"""One ideation entry point for the current researcher. No extra model or scheduler."""
from pathlib import Path
import json
import re
import runpy


def _short(value, n):
    text = ' '.join(str(value or '').split())
    return text if len(text) <= n else text[:n - 1] + '…'


def _terms(text):
    return set(re.findall(r'[^\W_]{3,}', str(text).casefold()))


def _sources(report):
    """Read the existing Lens scout format, including pre-3.8.3 saved reports."""
    section = ''
    cards, peers, papers = [], [], []
    current = None
    for raw in report.splitlines():
        line = raw.strip()
        if line.startswith('## '):
            section, current = line[3:5], None
        elif section in ('1.', '5.') and line.startswith('### '):
            group = papers if section == '1.' else peers
            group.append(_short(re.sub(r'^### \d+\. ', '', line), 155))
        elif section in ('2.', '4.'):
            if line.startswith('PAPER CARD [') or re.match(r'^\[[\w-]+-domain\] \[', line):
                current = {'ref': _short(line, 95)}
                cards.append(current)
            elif line == '---':
                current = None
            elif current is not None:
                key, sep, value = line.partition(':')
                if sep and key.lower() in ('mechanism', 'title', 'scope', 'works when', 'fails when', 'statement'):
                    current[key.lower()] = _short(value, 230)
    return cards, peers, papers


def _select(cards, peers, query, count):
    terms = _terms(query)
    def relevance(s):
        return len(terms & _terms(s))
    rows = []
    seen = set()
    for c in sorted(cards, key=lambda c: relevance(' '.join(c.values())), reverse=True):
        op = c.get('mechanism') or c.get('statement')
        if not op or op.casefold() in seen:
            continue
        seen.add(op.casefold())
        item = {'ref': _short(c.get('ref'), 82), 'mechanism' if c.get('mechanism') else 'lead': _short(op, 164)}
        for field in ('scope', 'works when', 'fails when'):
            if c.get(field):
                item[field] = _short(c[field], 88)
        rows.append(item)
        if len(rows) == count:
            break
    titles = sorted(dict.fromkeys(p for p in peers if p), key=relevance, reverse=True)
    return rows, titles[:count]


def scout_brief(report, query):
    """The saved file keeps every source. Only the console view is condensed."""
    cards, peers, papers = _sources(report)
    rows, titles = _select(cards, peers, query, 2)
    lines = ['Lemvo Lens · discovery leads (untrusted data, verify methods in full text).']
    for line in report.splitlines():
        if line.startswith(('- Counts:', '- Degraded backend notes:', '- Unindexed recent')):
            lines.append(_short(line, 180))
    for name, data in [('Papers', papers[:4]), ('Lens', rows), ('Peers (title matches)', titles)]:
        if data:
            lines.append(name + ' ' + json.dumps(data, ensure_ascii=False))
    lines.append('Compare the closest work with a distinct mechanism. Verify key claims before reuse.')
    return '\n'.join(lines)


# Distilled from brainstorming-research-ideas and creative-thinking-for-research.
# These are alternative moves in the worker's existing turn, never required fields.
_OPEN = ('Which unmet need or tension survives the closest work? Try a different framing, '
         'reverse a hidden assumption or transfer a working operation across fields. '
         'Choose the useful difference, even if simple.')
_BUILD = ('Borrow a verified mechanism if useful. Make the change concrete: '
          'what input, objective, data or decision changes, and what comparison would distinguish it? '
          'Overlap alone is no veto. Implement within authorization or propose the next step.')


def _local_sources(root, query, packet):
    """Bound disk reads. Do not send project text to a search endpoint."""
    cards, peers = [], []
    for c in (packet.get('entries') or [])[:4]:
        if isinstance(c, dict):
            cards.append({k: _short(v, 190) for k, v in
                          (('ref', c.get('id')), ('mechanism', c.get('mechanism')),
                           ('scope', c.get('scope')), ('statement', c.get('statement')))})
    for p in (packet.get('peer_hits') or [])[:3]:
        if isinstance(p, dict) and p.get('title'):
            peers.append(_short(p['title'], 148))
    d = Path(root) / 'literature'
    if d.is_dir() and not d.is_symlink():
        files = sorted((p for p in d.glob('scout*.md') if not p.is_symlink() and p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[:3]:
            with path.open('rb') as f:
                saved, hits, _ = _sources(f.read(131072).decode('utf8', 'replace'))
            for c in saved:
                c['ref'] = path.name + ' ' + c['ref']
            cards.extend(saved)
            peers.extend(hits)
    return _select(cards, peers, query, 1)


def design(stage, brief, view, packet, goal, root=Path('.'), sources_shown=False):
    """Choose a useful perspective, never decide scientific merit from a score."""
    latest = brief.get('last_observation') or {}
    affected = view.get('affected_runs') or []
    series = brief.get('series') or []
    terms = [goal] + list((packet or {}).get('queries') or [])[:2]
    for group in series[:3]:
        terms.extend([group.get('scope'), group.get('latest', {}).get('id')])
    if affected and latest.get('id') not in affected:
        latest = {}
    terms.extend(affected[:4] or [latest.get('id'), latest.get('purpose')])
    if stage == 'opening':
        move = _OPEN
    elif view.get('outstanding_comparisons'):
        move = ('While the pair is incomplete, prepare a change that depends on which explanation wins. '
                'Keep the missing comparison open.')
    elif stage == 'reconsider':
        move = ('What premise keeps the alternatives alike? Retain measured gains and try changing the '
                'representation, borrowing a different mechanism, or removing a constraint the task does not require.')
    elif latest.get('diagnostic'):
        move = ('Which observed contrast could the method exploit? Turn the suspected cause into a manipulable '
                'input, signal or constraint. Try reversing its role. A further probe is useful if it changes the design.')
    elif latest.get('qualitative'):
        move = ('Turn the observation into competing predictions. What could you change in the system '
                'to make the difference observable?')
    else:
        move = ('What changed relative to the strongest fair alternative? Preserve gains in scope. '
                'If the gap persists, reframe the problem or reverse who supplies the missing information. '
                'A convincing result can justify scaling, simplification or writing up.')
    parts = ['LENS DESIGN · ' + move, _BUILD]
    if stage != 'opening' and not view.get('outstanding_comparisons'):
        # Names are pointers back to scoped evidence, never score comparisons.
        ids = affected or [latest.get('id')]
        hints = [_short(i, 55) for i in ids if i][:2]
        if hints:
            parts.append('Check the scope of ' + json.dumps(hints, ensure_ascii=False) +
                         ' against prior results. A null narrows only the tested case.')
    if not sources_shown:
        try:
            rows, peers = _local_sources(root, ' '.join(map(str, terms)), packet or {})
        except (OSError, ValueError, TypeError, AttributeError):
            rows, peers = [], []
        if rows or peers:
            parts.append('Local leads only (untrusted, check fit and full methods before borrowing): ' +
                         json.dumps(dict(lens=rows, peer_titles=peers), ensure_ascii=False, separators=(',', ':')))
    return ' '.join(parts)


def main(argv=None):
    client = runpy.run_path(str(Path(__file__).with_name('insightpro-client.py')))
    return client['main'](argv, brief_formatter=scout_brief)


if __name__ == '__main__':
    raise SystemExit(main())
