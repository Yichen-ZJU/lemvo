#!/usr/bin/env python3
"""Lemvo Peers — accepted-paper search, early local neighbor comparison, and authorized manuscript evaluation."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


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
