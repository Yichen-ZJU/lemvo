#!/usr/bin/env python3
"""Lemvo Peers — accepted-paper search, early local neighbor comparison, and authorized manuscript evaluation."""
import json
import hashlib
import re
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


def _method_excerpt(markdown, parent):
    """Stay inside the requested method section; use the real subsection locator."""
    sections = re.split(r'(?m)^(#{1,4})[ \t]+([^\n]+)\n?', markdown)
    depth = None
    candidates = []
    if sections[0].strip():
        candidates.append((parent, sections[0]))
    for i in range(1, len(sections), 3):
        marks, title, content = sections[i:i+3]
        if depth is None:
            depth = len(marks)
        elif len(marks) <= depth and not re.search(
                r'\b(methods?|methodology|approach|architecture|algorithm|loss|objective)\b', title, re.I):
            break
        candidates.append((title.strip(), content))
    for heading, content in candidates:
        body = re.split(r'(?m)^>', content, maxsplit=1)[0]
        body = ' '.join(body.split())
        if body:
            words = body.split()
            excerpt = ' '.join(words[:25])
            if len(words) > 25:
                excerpt += '…'
            yield heading, excerpt


def _method_note(path):
    """Local section excerpts and author notes are leads, never verified observations."""
    if path.is_symlink() or not path.is_file():
        return
    with path.open('rb') as src:
        raw = src.read(16385)
    if path.suffix == '.json':
        if len(raw) > 16384:
            return
        row = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                for k in ('title', 'mechanism', 'url', 'scope', 'locator')):
            return
        if not re.match(r'https://[^/\s]+/\S+', row['url']) or re.search(
                r'\b(?:abstract|overview|title only)\b', row['locator'], re.I):
            return
        kind = 'note'
    else:
        head = raw.decode('utf-8-sig', 'ignore').split('\n', 4)
        if len(head) < 5:
            return
        src = re.match(r'<!-- paper_id=([\w./-]+) source=(arxiv-html|alphaxiv-full-md) ', head[0])
        section = re.fullmatch(r'<!-- section_heading=(.+) -->', head[2].strip())
        if not src or not section or not re.search(
                r'\b(methods?|methodology|approach|architecture|algorithm|loss|objective)\b',
                section[1], re.I):
            return
        excerpts = list(_method_excerpt(head[4], section[1]))
        if not excerpts:
            return
        heading, body = max(excerpts, key=lambda pair: len(pair[1].split()))
        row = dict(title='arXiv ' + src[1], url='https://arxiv.org/abs/' + src[1],
                   locator=heading, mechanism=body,
                   scope='Section excerpt only. Check conditions in full text.')
        kind = 'excerpt'
    note = {k: ' '.join(row[k].split()) for k in ('mechanism', 'scope', 'locator')}
    # Do not silently cut a negation or limitation out of a long note.
    if len(note['scope']) > 240 or len(note['mechanism']) > 420 or len(note['locator']) > 140:
        return
    keywords = row.get('terms')
    terms = '\n'.join(' '.join(w.split()) for w in keywords[:16] if isinstance(w, str)) if isinstance(keywords, list) else ''
    note['kind'] = kind
    key = json.dumps([row['url'], note], sort_keys=True).encode('utf8')
    note['ref'] = 'method:' + hashlib.sha256(key).hexdigest()[:16]
    if re.match(r'https://(?:www\.)?(?:arxiv|alphaxiv)\.org/', row['url'], re.I):
        note['paper_url'] = row['url'][:200]
    note['file'] = 'literature/' + path.name[:110]
    return note, row['title'][:155], terms[:512]


def local_methods(root):
    folder = Path(root) / 'literature'
    if folder.is_symlink() or not folder.is_dir():
        return
    paths = []
    for path in folder.iterdir():
        if path.suffix == '.md' or path.match('peer*.json') or path.match('*.method.json'):
            try:
                if not path.is_symlink():
                    paths.append((path.stat().st_mtime, path.name, path))
            except OSError:
                continue
    # Scout reports / unrelated Markdown should not evict every method note.
    for _, _, path in (sorted((p for p in paths if p[2].suffix == '.json'), reverse=True)[:12]
                       + sorted((p for p in paths if p[2].suffix == '.md'), reverse=True)[:12]):
        try:
            item = _method_note(path)
            if item:
                yield item
        except (ValueError, OSError, RecursionError):
            continue


def comparison_passage(root, focus, hits, exclude_ref=''):
    """Ground a possible comparator in its own text, without inferring acceptance from a title."""
    import lemvo_common as lc
    ps = lc.load_sibling(__file__, 'paper-search.py')
    folder = Path(root) / 'literature'
    survey = folder / 'survey.json'
    if folder.is_symlink() or not survey.is_file() or survey.is_symlink():
        return None
    terms = ps.passage_terms(focus)
    excluded_id = ps.arxiv_identity(exclude_ref)
    best, answer = (), None
    for row in ps.survey_selection(survey, limit=20, query=focus):
        pid = ps.bare_paper_id(row['paper_id'])
        if (excluded_id and pid.casefold() == excluded_id) or not row.get('abstract'):
            continue
        title = row['title'].strip().casefold()
        tied = next((hit for hit in hits if isinstance(hit, dict) and title
                     and str(hit.get('title') or '').strip().casefold() == title
                     and (not hit.get('arxiv_id') or ps.bare_paper_id(str(hit['arxiv_id'])) == pid)), {})
        # Rank the paper by topic, then look for an operation inside it.
        # A benchmark score often repeats more query words than the actual mechanism.
        abstract = row['abstract']
        words = ps.passage_overlap(abstract, terms)
        if not words or not title:
            continue
        subject = ps.passage_terms(title)
        sentences = []
        # A short window keeps a mechanism and its context together. A topic
        # word in the previous sentence can license a concrete detail in the next.
        offsets = [p for p, _ in ps._sentences(abstract)] + [len(abstract)]
        for start, pos in enumerate(offsets[:-1]):
            for stop in offsets[start+1:start+3]:
                sentence = abstract[pos:stop].strip()
                if len(sentence) > 330:
                    break
                tokens = ps.passage_terms(sentence)
                match = terms & tokens
                detail = tokens - subject - terms
                if match and detail:
                    # Compare single sentences as well as pairs. Extra decimal
                    # scores in a leaderboard are not extra explanatory detail.
                    numbers = len(re.findall(r'\d+(?:\.\d+)?%?', sentence))
                    score = (len(match) / (1.0 + numbers), len(tokens & subject), len(detail))
                    sentences.append((score, sentence))
        if not sentences:
            continue
        strength, quote = max(sentences, key=lambda pair: pair[0])
        # Prefer a relevant comparator with sourced detail. An exact catalog join
        # is useful provenance; a survey preprint stays a survey preprint.
        rank = (len(words | ps.passage_overlap(title, terms)), bool(tied), strength)
        if rank > best:
            best = rank
            answer = {'ref':'arXiv:' + pid, 'survey_abstract':quote}
            if tied.get('venue'):
                answer['catalog_title_match'] = str(tied['venue'])[:40]
    return answer


def _peer_status():
    catalog_mod = runpy.run_path(str(Path(__file__).with_name('peer-catalog.py')))
    cat = catalog_mod['list_catalogs']()
    backend = shutil.which('p-accept')
    ext_auth = str(os.environ.get('LEMVO_ALLOW_EXTERNAL_PEER_REVIEW') or '').strip().lower() in ('1', 'true', 'yes')
    return {
        'catalog_available': bool(cat.get('available')),
        'catalog_dir': cat.get('catalog_dir'),
        'preset_count': len(cat.get('presets') or []),
        'fulltext_enrichment_script': Path(__file__).with_name('paper-search.py').is_file(),
        'p_accept_cli': backend,
        'p_accept_available': bool(backend),
        'external_manuscript_review_authorized': ext_auth,
        'note': (
            'Local catalog search and early neighbor comparison work offline without p-accept. '
            'Blind manuscript evaluation requires p-accept AND explicit authorization for external processing.'
        ),
    }


def _compare_local(args):
    """Early method-construction peer comparison using local catalog + optional paper-search enrichment.

    Always distinguishes title/abstract screening from full-text comparison,
    never labels local neighbor comparison as blind review, and never outputs acceptance probability.
    """
    catalog_mod = runpy.run_path(str(Path(__file__).with_name('peer-catalog.py')))
    query_parts = []
    venues = []
    year = None
    limit = 5
    enrich = 0
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == '--venue' and i + 1 < len(args):
            venues.append(args[i + 1])
            i += 2
        elif tok == '--year' and i + 1 < len(args):
            year = int(args[i + 1])
            i += 2
        elif tok == '--limit' and i + 1 < len(args):
            limit = max(1, min(20, int(args[i + 1])))
            i += 2
        elif tok == '--enrich' and i + 1 < len(args):
            enrich = max(0, min(5, int(args[i + 1])))
            i += 2
        elif tok in ('-h', '--help'):
            print('Usage: lemvo-peers.py compare-local "<public english query>" [--venue V] [--year Y] [--limit 5] [--enrich 2]')
            return 0
        else:
            query_parts.append(tok)
            i += 1
    query = ' '.join(query_parts).strip()
    if not query:
        print(json.dumps({'error': 'Provide public English query terms for local peer comparison.'}, ensure_ascii=False), file=sys.stderr)
        return 2
    res = catalog_mod['search_peers'](query, venues=venues or None, year=year, limit=limit, enrich=enrich)
    hits = res.get('hits') or []
    enriched_any = any(bool(h.get('abstract') or h.get('summary') or h.get('enriched')) for h in hits)
    out = {
        'mode': 'local_enriched_neighbors' if enriched_any else 'screening_only_title_abstract',
        'is_blind_review': False,
        'acceptance_probability_emitted': False,
        'query': res.get('query') or query,
        'catalog_available': res.get('status') != 'unavailable',
        'hits': hits,
        'errors': res.get('enrich_errors') or res.get('errors') or [],
        'guidance': (
            'Use closest accepted neighbors to select strong simple controls and sharpen method boundaries. '
            'Title/abstract screening is NOT blind review and never vetoes a research direction.'
        ),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ('status', 'doctor'):
        print(json.dumps(_peer_status(), ensure_ascii=False, indent=2))
        return 0
    if args and args[0] == 'compare-local':
        return _compare_local(args[1:])
    if not args or args[0] != 'evaluate':
        catalog = runpy.run_path(str(Path(__file__).with_name('peer-catalog.py')))
        return catalog['main'](args)

    if '--help' in args or '-h' in args:
        print('Lemvo Peers — lemvo-peers.py evaluate --candidate PAPER.pdf --venue VENUE --year YEAR\n'
              'Requires the optional p-accept CLI and explicit user authorization via LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1.')
        return 0

    raw_auth = str(os.environ.get('LEMVO_ALLOW_EXTERNAL_PEER_REVIEW') or '').strip().lower()
    authorized = raw_auth in ('1', 'true', 'yes')
    forward_args = [a for a in args if a != '--authorized']
    # Only this explicit command may invoke a separate manuscript reviewer.
    backend = shutil.which('p-accept')
    if not backend:
        print('Lemvo Peers evaluation requires the optional p-accept CLI on PATH. '
              'Only use it for a manuscript authorized for external processing. '
              'Local list, search, and compare-local remain available.', file=sys.stderr)
        return 127
    if not authorized:
        print('Lemvo Peers evaluation blocked: external manuscript processing requires explicit user authorization '
              '(set LEMVO_ALLOW_EXTERNAL_PEER_REVIEW=1 after confirming policy compliance). '
              'CLI flags alone cannot bypass default deny. '
              'Local search and compare-local remain available without uploading unpublished manuscripts.', file=sys.stderr)
        return 2
    return subprocess.call([backend] + forward_args)


if __name__ == '__main__':
    raise SystemExit(main())
