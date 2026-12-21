#!/usr/bin/env python3
"""Lemvo Peers — find accepted papers in a local venue catalog.

Reads P-Accept preset catalogs (manifest.json + *.json.gz) with Python 3.6+
standard library only (zero sklearn/numpy/pymupdf dependencies).

Constructive use only: surface recent accepted papers from top conferences as
mechanism/baseline/counterexample anchors. Never rejects zero-match queries with
arbitrary catalog-order filler, never uses acceptance probability as a gate,
and optionally enriches top hits via sibling paper-search.py so models read
abstracts/methods instead of guessing from titles alone.
"""
import argparse
from collections import Counter, namedtuple
import gzip
import importlib.util
from itertools import chain, zip_longest
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import zlib


CONSTRUCTIVE_FOOTER = (
    'Constructive peer reference only: read abstracts/methods before comparing; '
    'use accepted peers to sharpen baselines, rival explanations and contribution '
    'boundaries, never as an automated novelty or acceptance-probability veto.'
)

DEFAULT_AI_VENUES = ('NeurIPS', 'ICLR', 'ICML', 'CVPR', 'ACL')

_VENUE_ALIASES = {
    'neurips': 'NeurIPS',
    'nips': 'NeurIPS',
    'iclr': 'ICLR',
    'icml': 'ICML',
    'cvpr': 'CVPR',
    'iccv': 'ICCV',
    'eccv': 'ECCV',
    'acl': 'ACL',
    'emnlp': 'EMNLP',
    'aaai': 'AAAI',
    'colm': 'COLM',
    'kdd': 'KDD',
    'isca': 'ISCA',
    'asplos': 'ASPLOS',
    'micro': 'MICRO',
    'hpca': 'HPCA',
    'dac': 'DAC',
    'osdi': 'OSDI',
    'sosp': 'SOSP',
    'sigmod': 'SIGMOD',
    'chi': 'CHI',
    'ccs': 'CCS',
}

_STOPWORDS = frozenset((
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'been', 'between', 'by',
    'can', 'do', 'does', 'for', 'from', 'has', 'have', 'how', 'in', 'into',
    'is', 'it', 'its', 'may', 'more', 'not', 'of', 'on', 'or', 'our', 'over',
    'paper', 'propose', 'proposed', 'results', 'show', 'study', 'such',
    'than', 'that', 'the', 'their', 'them', 'then', 'there', 'these', 'they',
    'this', 'those', 'through', 'to', 'toward', 'towards', 'under', 'use',
    'used', 'using', 'via', 'was', 'we', 'were', 'what', 'when', 'where',
    'which', 'while', 'why', 'will', 'with', 'within', 'without', 'work',
))

_EN_TOKEN_RE = re.compile(r'[a-z][a-z0-9]{1,}')
_NON_ASCII_RE = re.compile(r'[^\x00-\x7f]')
_PRIVATE_NOISE_RE = re.compile(
    r'(?:https?://\S+'
    r'|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b'
    r'|[A-Za-z]:[/\\][^\s,;|]+'
    r'|(?:^|(?<=[\s,;|(\'"]))(?:~|\.{1,2})?[/\\][^\s,;|]+'
    r'|\b[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/[^\s,;|]+'
    r'|\bt20\d{6}T\d{6}Z[-_a-zA-Z0-9]*\b'
    r'|\b(?:exp|run|turn|seed|arm|job|ckpt|step)[-_]?\d+[a-zA-Z0-9_-]*\b'
    r'|\b(?:exp|run|turn|seed|arm|job|ckpt|step|fam|dir|pred)[-_][a-zA-Z0-9_-]+\b'
    r'|\b[\w.-]+\.(?:py|json|jsonl|tsv|csv|yaml|yml|log|pt|pth|ckpt|bin|sh|md|txt|pdf|safetensors|gguf|onnx|parquet|npz|npy|pkl|pickle|tar|gz|zip|env|key|pem)\b'
    r'|\b(?:dev|val|test)\d{2,4}\b'
    r'|\b\d+(?:\.\d+)?%)',
    re.I,
)
_SNAKE_ID_RE = re.compile(r'\b[A-Za-z0-9]+_[A-Za-z0-9_]+\b')
_ARXIV_BARE_RE = re.compile(
    r'(?:arxiv\s*:\s*)?((?:[a-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?)',
    re.I,
)


def _bare_arxiv_id(raw):
    s = str(raw or '').strip()
    if not s:
        return ''
    s = re.sub(r'^https?://(?:www\.)?(?:arxiv|alphaxiv)\.org/(?:abs|pdf|html|overview)/', '', s, flags=re.I)
    s = s.split('?', 1)[0].split('#', 1)[0].strip().strip('/')
    s = re.sub(r'\.(?:pdf|md|html?)$', '', s, flags=re.I)
    m = _ARXIV_BARE_RE.search(s)
    if not m:
        return ''
    return re.sub(r'v\d+$', '', m.group(1), flags=re.I).lower()


def _arxiv_year(bare_id):
    m = re.match(r'^(\d{2})(\d{2})\.\d{4,5}$', str(bare_id or '').strip())
    if not m:
        return None
    yy = int(m.group(1))
    mm = int(m.group(2))
    if 1 <= mm <= 12:
        return 2000 + yy
    return None


def _norm_title_exact(title):
    return ' '.join(re.findall(r'[a-z0-9]+', unicodedata.normalize('NFKC', str(title or '')).lower()))


def normalize_venue(name):
    raw = str(name or '').strip()
    if not raw:
        return ''
    return _VENUE_ALIASES.get(raw.lower(), raw)


def _load_sibling_module(filename):
    path = Path(__file__).resolve().with_name(filename)
    if not path.is_file():
        return None
    mod_name = 'lemvo_peer_sibling_' + re.sub(r'[^a-zA-Z0-9_]', '_', path.stem)
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    try:
        spec = importlib.util.spec_from_file_location(mod_name, str(path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[mod_name] = mod
        return mod
    except Exception:
        return None


def _atomic_write_text(path, content):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + p.name + '-', dir=str(p.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def find_catalog_dir(explicit=None):
    """Locate an installed local peer preset catalog (manifest.json + *.json.gz)."""
    candidates = []
    if explicit:
        candidates.append(Path(str(explicit)).expanduser())
    for env_key in ('LEMVO_PEER_CATALOG_DIR', 'P_ACCEPT_PRESETS_DIR'):
        val = str(os.environ.get(env_key) or '').strip()
        if val:
            candidates.append(Path(val).expanduser())
    home = Path.home()
    candidates.extend([
        home / '.lemvo' / 'peer-catalog',
        home / '.cache' / 'p-accept' / 'presets',
        home / '.local' / 'share' / 'lemvo' / 'peer-catalog',
    ])
    for cand in candidates:
        try:
            if cand.is_dir() and (cand / 'manifest.json').is_file():
                return cand.resolve()
        except OSError:
            continue
    return None


def list_catalogs(catalog_dir=None):
    cdir = find_catalog_dir(catalog_dir)
    if cdir is None:
        return {'available': False, 'catalog_dir': None, 'presets': []}
    try:
        raw = json.loads((cdir / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return {'available': False, 'catalog_dir': str(cdir), 'presets': [], 'error': str(exc)}
    presets = raw.get('presets') if isinstance(raw, dict) else []
    if not isinstance(presets, list):
        presets = []
    return {'available': True, 'catalog_dir': str(cdir), 'presets': presets}


def _tokenize_english(text):
    norm = unicodedata.normalize('NFKC', str(text or '')).lower()
    raw_tokens = _EN_TOKEN_RE.findall(norm)
    return [t for t in raw_tokens if t not in _STOPWORDS]


def _build_terms(tokens):
    terms = list(tokens)
    for i in range(len(tokens) - 1):
        terms.append(tokens[i] + ' ' + tokens[i + 1])
    return terms


def _title_tokens(title):
    norm = unicodedata.normalize('NFKC', str(title or '')).lower()
    return set(re.findall(r'[a-z0-9]+', norm))


def _title_jaccard(a, b):
    if not a or not b:
        return 0.0
    union = a | b
    return float(len(a & b)) / float(len(union)) if union else 0.0


def inspect_public_query(raw, max_terms=14):
    """Inspect a candidate query for strict outbound privacy and local English searchability.

    Returns dict:
      - clean_query: sanitized English keywords safe for strictly local offline search
      - outbound_query: clean public English query safe to send to external APIs,
        or '' when contaminated (non-ASCII, paths, filenames, run/seed IDs, snake_case IDs)
        or lacking >= 2 English academic terms
      - status: 'ok' | 'contaminated' | 'non_english' | 'empty'
      - contaminated: bool
      - reasons: list of contamination reasons
    """
    raw_txt = ' '.join(str(raw or '').split())
    if not raw_txt:
        return {'clean_query': '', 'outbound_query': '', 'status': 'empty', 'contaminated': False, 'reasons': []}
    reasons = []
    non_ascii_cnt = len(_NON_ASCII_RE.findall(raw_txt))
    if non_ascii_cnt > 0:
        reasons.append('non_ascii')
    if _PRIVATE_NOISE_RE.search(raw_txt):
        reasons.append('private_noise')
    if _SNAKE_ID_RE.search(raw_txt):
        reasons.append('snake_case_id')

    stripped = _SNAKE_ID_RE.sub(' ', _PRIVATE_NOISE_RE.sub(' ', raw_txt))
    tokens = _tokenize_english(stripped)
    seen = set()
    dedup = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            dedup.append(tok)
        if len(dedup) >= max_terms:
            break

    clean_local = ''
    if dedup and not (non_ascii_cnt >= 6 and len(dedup) < 2):
        clean_local = ' '.join(dedup)

    if reasons:
        st = 'non_english' if ('non_ascii' in reasons and not clean_local) else 'contaminated'
        return {
            'clean_query': clean_local,
            'outbound_query': '',
            'status': st,
            'contaminated': True,
            'reasons': reasons,
        }
    if len(dedup) < 2:
        return {
            'clean_query': clean_local,
            'outbound_query': '',
            'status': 'empty' if not dedup else 'too_short',
            'contaminated': False,
            'reasons': [],
        }
    return {
        'clean_query': clean_local,
        'outbound_query': raw_txt[:180],
        'status': 'ok',
        'contaminated': False,
        'reasons': [],
    }


def extract_public_english_query(raw, max_terms=12):
    """Sanitize a raw string into safe public English academic keywords.

    Returns (cleaned_query, status_reason) where status_reason is:
      - 'ok' when enough English academic tokens remain
      - 'non_english' when input is predominantly non-ASCII / lacks English terms
      - 'empty' when empty after removing paths, run IDs, and numbers
    """
    info = inspect_public_query(raw, max_terms=max_terms)
    if info['clean_query']:
        return info['clean_query'], 'ok'
    if info['status'] == 'non_english' or 'non_ascii' in info['reasons']:
        return '', 'non_english'
    return '', 'empty'


def _select_presets_with_meta(presets, venues=None, year=None, all_venues=False):
    by_venue = {}
    for entry in presets:
        if not isinstance(entry, dict) or not entry.get('filename'):
            continue
        vnorm = normalize_venue(entry.get('venue') or '')
        if not vnorm:
            continue
        by_venue.setdefault(vnorm.lower(), []).append(entry)
    for vlist in by_venue.values():
        vlist.sort(key=lambda e: int(e.get('year') or 0))

    if venues:
        raw_items = [venues] if isinstance(venues, str) else list(venues)
        req = []
        seen_v = set()
        for item in raw_items:
            for part in re.split(r'[,;]+', str(item or '')):
                norm = normalize_venue(part).lower()
                if norm and norm not in seen_v:
                    seen_v.add(norm)
                    req.append(norm)
    elif all_venues:
        req = sorted(by_venue.keys())
    else:
        req = [v.lower() for v in DEFAULT_AI_VENUES if v.lower() in by_venue]
        if not req:
            req = sorted(by_venue.keys())[:8]

    chosen = []
    skipped_by_year = []
    for vk in req:
        entries = by_venue.get(vk)
        if not entries:
            continue
        if year is not None:
            y = int(year)
            match = None
            for e in reversed(entries):
                if int(e.get('year') or 0) <= y:
                    match = e
                    break
            if match is not None:
                chosen.append(match)
            else:
                avail_years = sorted(set(int(e.get('year') or 0) for e in entries if e.get('year')))
                skipped_by_year.append({
                    'venue': normalize_venue(entries[0].get('venue') or vk),
                    'available_years': avail_years,
                })
        else:
            chosen.append(entries[-1])
    return chosen, skipped_by_year


def _select_presets(presets, venues=None, year=None, all_venues=False):
    chosen, _ = _select_presets_with_meta(presets, venues=venues, year=year, all_venues=all_venues)
    return chosen


def _load_preset_rows_checked(cdir, preset):
    fname = str(preset.get('filename') or '')
    fp = Path(cdir) / fname
    if not fp.is_file():
        return [], 'missing', 'missing catalog file: %s' % fname
    try:
        with gzip.open(str(fp), 'rt', encoding='utf-8') as fh:
            data = json.load(fh)
    except (EOFError, OSError, zlib.error, ValueError, UnicodeError) as exc:
        return [], 'corrupt', 'corrupt catalog file %s: %s' % (fname, exc)
    if not isinstance(data, list):
        return [], 'corrupt', 'invalid catalog payload in %s (expected list)' % fname
    return data, 'ok', ''


def _load_preset_rows(cdir, preset):
    rows, _, _ = _load_preset_rows_checked(cdir, preset)
    return rows


def _enrich_hits_with_paper_search(hits, enrich_n, paper_backend='auto'):
    if enrich_n <= 0 or not hits or paper_backend == 'none':
        return []
    ps_mod = _load_sibling_module('paper-search.py')
    if ps_mod is None or not hasattr(ps_mod, 'search_papers'):
        return ['paper_search unavailable for peer enrichment']
    tpl_ps = Path(__file__).resolve().with_name('paper-search.py')
    errors = []
    for hit in hits[:enrich_n]:
        title = str(hit.get('title') or '').strip()
        if not title:
            continue
        want_tokens = _title_tokens(title)
        want_exact = _norm_title_exact(title)
        known_bare = _bare_arxiv_id(hit.get('arxiv_id'))
        hit_year = int(hit.get('year') or 0) or None
        try:
            q_str = known_bare or title
            res = ps_mod.search_papers(q_str, limit=5, backend=paper_backend)
            candidates = [c for c in (res.get('results') or []) if isinstance(c, dict)]

            # Case A: catalog already specifies an arXiv ID -> STRICT exact ID match only.
            # Never splice a different paper's ID/abstract/read_command via title similarity.
            if known_bare:
                matched = None
                for cand in candidates:
                    cand_bare = _bare_arxiv_id(cand.get('paper_id'))
                    if cand_bare and cand_bare == known_bare:
                        matched = cand
                        break
                if matched is None:
                    hit['enrichment_status'] = 'id_mismatch_skipped' if candidates else 'not_found'
                    errors.append(
                        'enrich(%s): skipped enrichment (no exact upstream match for arXiv:%s)' % (title[:40], known_bare)
                    )
                    continue
                pid = str(matched.get('paper_id') or hit.get('arxiv_id') or '').strip()
                hit['read_command'] = 'python3 %s read %s --mode full --section "Method|Experiments|Limitations"' % (
                    tpl_ps, pid or known_bare,
                )
                raw_abs = str(matched.get('abstract') or '').strip()
                raw_snip = str(matched.get('summary_snippet') or '').strip()
                ab = raw_abs or raw_snip
                if ab:
                    hit['abstract'] = (ab[:357].rstrip() + '...') if len(ab) > 360 else ab
                    src_pfx = 'paper-search' if raw_abs else 'platform-summary'
                    hit['abstract_source'] = '%s:arXiv:%s (exact_id)' % (src_pfx, pid or known_bare)
                if matched.get('alphaxiv_url'):
                    hit['alphaxiv_url'] = matched['alphaxiv_url']
                if matched.get('github_url'):
                    hit['github_url'] = matched['github_url']
                hit['enrichment_status'] = 'enriched'
                continue

            # Case B: catalog entry has no arXiv ID -> ONLY unique exact normalized title
            # with zero conflicting paper IDs may auto-enrich. Near-title matches (even >= 0.88)
            # or same-title multiple distinct IDs are surfaced only as unverified candidate_links.
            scored_cands = []
            exact_cands = []
            exact_ids = set()
            for cand in candidates:
                ctitle = str(cand.get('title') or '').strip()
                if not ctitle:
                    continue
                exact_ok = bool(want_exact and _norm_title_exact(ctitle) == want_exact)
                jac = 1.0 if exact_ok else _title_jaccard(want_tokens, _title_tokens(ctitle))
                cand_bare = _bare_arxiv_id(cand.get('paper_id'))
                cand_year = _arxiv_year(cand_bare) if cand_bare else None
                if hit_year is not None and cand_year is not None and cand_year > hit_year + 1:
                    continue
                scored_cands.append((1 if exact_ok else 0, jac, cand))
                if exact_ok:
                    exact_cands.append(cand)
                    exact_ids.add(cand_bare or str(cand.get('paper_id') or '').strip().lower() or ctitle.lower())
            scored_cands.sort(key=lambda x: (-x[0], -x[1]))

            if not scored_cands:
                hit['enrichment_status'] = 'not_found'
                continue

            if exact_cands and len(exact_ids) == 1:
                top_cand = exact_cands[0]
                pid = str(top_cand.get('paper_id') or '').strip()
                if pid:
                    hit['arxiv_id'] = pid
                    hit['read_command'] = 'python3 %s read %s --mode full --section "Method|Experiments|Limitations"' % (
                        tpl_ps, pid,
                    )
                raw_abs = str(top_cand.get('abstract') or '').strip()
                raw_snip = str(top_cand.get('summary_snippet') or '').strip()
                ab = raw_abs or raw_snip
                if ab:
                    hit['abstract'] = (ab[:357].rstrip() + '...') if len(ab) > 360 else ab
                    src_pfx = 'paper-search' if raw_abs else 'platform-summary'
                    hit['abstract_source'] = '%s:%s (unique_exact_title)' % (src_pfx, pid or 'candidate')
                if top_cand.get('alphaxiv_url'):
                    hit['alphaxiv_url'] = top_cand['alphaxiv_url']
                if top_cand.get('github_url'):
                    hit['github_url'] = top_cand['github_url']
                hit['enrichment_status'] = 'enriched'
            else:
                c_links = []
                for _, cj, cc in scored_cands[:3]:
                    if cj < 0.55:
                        continue
                    c_links.append({
                        'paper_id': str(cc.get('paper_id') or ''),
                        'title': str(cc.get('title') or ''),
                        'url': str(cc.get('arxiv_url') or cc.get('alphaxiv_url') or ''),
                        'title_similarity': round(float(cj), 3),
                    })
                if c_links:
                    hit['candidate_links'] = c_links
                    hit['enrichment_status'] = 'multiple_exact_ids_skipped' if len(exact_ids) > 1 else 'ambiguous_candidates_only'
                else:
                    hit['enrichment_status'] = 'not_found'
        except Exception as exc:
            errors.append('enrich(%s): %s' % (title[:40], exc))
    return errors


_GENERIC_ML_TERMS = frozenset((
    'learning', 'deep', 'neural', 'model', 'models', 'network', 'networks',
    'method', 'methods', 'approach', 'approaches', 'training', 'train',
    'optimization', 'optimize', 'policy', 'reinforcement', 'contrastive',
    'visual', 'vision', 'image', 'images', 'language', 'multimodal', 'large',
    'framework', 'system', 'systems', 'representation', 'representations',
    'task', 'tasks', 'data', 'performance', 'improving', 'improved', 'improve',
    'efficient', 'efficiency', 'adaptive', 'general', 'unified', 'self',
    'supervised', 'unsupervised', 'analysis', 'study', 'towards', 'toward',
    'via', 'using', 'based', 'effective', 'better', 'robust', 'fast', 'scale',
    'scaling', 'generation', 'reasoning', 'understanding', 'alignment',
))


_Paper = namedtuple('_Paper', 'year venue catalog row')


def _rank_terms(query_tf, candidates, total_docs, floor):
    """Compute TF-IDF within one vocabulary. Scores do not cross searches."""
    df = Counter()
    for matched_tf, _, _, _ in candidates:
        df.update(matched_tf.keys())
    specific = {t for t in query_tf if any(p not in _GENERIC_ML_TERMS for p in t.split())}
    idf = {}
    for term, count in df.items():
        weight = math.log((1.0 + total_docs) / (1.0 + count)) + 1.0
        # Preserve the standalone query's generic-word damping and bigram boost.
        if specific and term not in specific:
            weight *= 0.35
        idf[term] = weight * (1.35 if ' ' in term else 1.0)

    weights = {t: (1.0 + math.log(query_tf[t])) * w for t, w in idf.items()}
    q_norm = math.sqrt(sum(w * w for w in weights.values()))
    avg_idf = sum(idf.values()) / float(len(idf)) if idf else 1.0
    scored = []
    for matched_tf, doc_len, paper, terms in candidates:
        if specific and specific.isdisjoint(matched_tf):
            continue
        dot = matched_norm_sq = 0.0
        for term, cnt in matched_tf.items():
            dw = (1.0 + math.log(cnt)) * idf[term]
            dot += weights[term] * dw
            matched_norm_sq += dw * dw
        # Estimate unmatched terms' contribution as in the original local search.
        unmatched = doc_len - sum(matched_tf.values())
        doc_norm = math.sqrt(matched_norm_sq + unmatched * (0.45 * avg_idf) ** 2)
        sim = dot / (q_norm * doc_norm)
        if sim > floor:
            scored.append((sim, paper, terms))
    scored.sort(key=lambda x: (-x[0], -x[1].year, x[1].venue, str(x[1].row.get('id') or '')))
    return scored


def search_peers(query, venues=None, year=None, limit=8, min_sim=0.05,
                 catalog_dir=None, exclude_title='', all_venues=False,
                 enrich=0, paper_backend='auto', context_titles=()):
    """Search local accepted-paper presets using pure-stdlib unigram+bigram TF-IDF.

    Original title and metadata matches keep their own scores. Survey titles
    supply a separate search for possible analogies. Neither establishes that
    a paper addresses the same problem or is a direct competitor.

    Guarantees:
      - Zero third-party dependencies (Python 3.6+ stdlib only).
      - Rejects non-English / empty queries cleanly instead of returning arbitrary
        similarity=0.0 catalog-order filler papers.
      - Strictly drops candidates with similarity <= max(0.0, min_sim).
    """
    raw_query = str(query or '').strip()
    cdir = find_catalog_dir(catalog_dir)
    if cdir is None:
        return {
            'ok': True,
            'status': 'unavailable',
            'query': raw_query,
            'catalog_dir': None,
            'catalogs_searched': [],
            'hits': [],
            'note': 'Local peer catalog not found (set LEMVO_PEER_CATALOG_DIR or P_ACCEPT_PRESETS_DIR).',
            'enrich_errors': [],
        }

    q_tokens = _tokenize_english(raw_query)
    if not q_tokens:
        has_non_ascii = bool(_NON_ASCII_RE.search(raw_query))
        return {
            'ok': True,
            'status': 'non_english_query' if has_non_ascii else 'empty_query',
            'query': raw_query,
            'catalog_dir': str(cdir),
            'catalogs_searched': [],
            'hits': [],
            'note': (
                'Peer catalog titles/keywords are English-only; provide English academic keywords.'
                if has_non_ascii else 'Query contained no searchable English terms.'
            ),
            'enrich_errors': [],
        }

    cat_info = list_catalogs(cdir)
    if not cat_info.get('available'):
        return {
            'ok': False,
            'status': 'error',
            'query': raw_query,
            'catalog_dir': str(cdir),
            'catalogs_searched': [],
            'hits': [],
            'note': cat_info.get('error') or 'Failed to read manifest.json',
            'enrich_errors': [],
        }

    selected, skipped_by_year = _select_presets_with_meta(
        cat_info['presets'], venues=venues, year=year, all_venues=all_venues,
    )
    if not selected:
        if year is not None and skipped_by_year:
            avail_txt = '; '.join(
                '%s (%s)' % (s['venue'], ','.join(str(y) for y in s['available_years']))
                for s in skipped_by_year
            )
            return {
                'ok': True,
                'status': 'no_year_coverage',
                'query': raw_query,
                'catalog_dir': str(cdir),
                'catalogs_searched': [],
                'skipped_by_year': skipped_by_year,
                'hits': [],
                'note': 'No catalog coverage for year <= %d. Available: %s' % (int(year), avail_txt),
                'enrich_errors': [],
            }
        return {
            'ok': True,
            'status': 'no_catalogs',
            'query': raw_query,
            'catalog_dir': str(cdir),
            'catalogs_searched': [],
            'hits': [],
            'note': 'No matching venue catalogs found in manifest.json.',
            'enrich_errors': [],
        }

    q_unigrams = set(q_tokens)
    q_tf = Counter(_build_terms(q_tokens))
    anchors = q_unigrams - _GENERIC_ML_TERMS or q_unigrams
    # A term can come from several survey titles. Keep each source once.
    sources = {}
    linked = set()
    for raw in context_titles or ():
        title = ' '.join(str(raw or '').split())
        tokens = set(_tokenize_english(title))
        extra = tokens - _GENERIC_ML_TERMS - q_unigrams
        if anchors & tokens:
            linked.update(extra)
        for term in extra:
            sources.setdefault(term, set()).add(title)
    survey_tf = {term: len(titles) for term, titles in sources.items()}
    excl_tokens = _title_tokens(exclude_title) if exclude_title else set()

    # Share the corpus scan, never the search vocabulary or normalization.
    total_docs = 0
    candidates = []
    analogies = []
    searched_keys = []
    missing_catalogs = []
    corrupt_catalogs = []
    catalog_warnings = []
    for preset in selected:
        pkey = str(preset.get('key') or preset.get('filename'))
        pvenue = normalize_venue(preset.get('venue') or '')
        pyear = int(preset.get('year') or 0)
        rows, r_status, r_err = _load_preset_rows_checked(cdir, preset)
        if r_status != 'ok':
            if r_status == 'missing':
                missing_catalogs.append(pkey)
            else:
                corrupt_catalogs.append(pkey)
            if r_err:
                catalog_warnings.append(r_err)
            continue
        searched_keys.append(pkey)
        for row in rows:
            if not isinstance(row, dict):
                continue
            total_docs += 1
            title = str(row.get('title') or '').strip()
            if not title:
                continue
            area = str(row.get('area') or '').replace('_', ' ')
            kw = row.get('keywords') or ''
            if isinstance(kw, list):
                kw = ' '.join(str(x) for x in kw if x)
            t_toks = _tokenize_english(title)
            meta_toks = _tokenize_english(area + ' ' + str(kw))
            title_terms = set(t_toks)
            query_match = q_unigrams & (title_terms | set(meta_toks))
            survey_match = title_terms.intersection(sources)
            if not (query_match or survey_match):
                continue
            if excl_tokens and _title_jaccard(excl_tokens, _title_tokens(title)) >= 0.80:
                continue
            paper = _Paper(pyear, pvenue, pkey, row)
            if query_match:
                # Weight title tokens 2x (matching P-Accept presets.py weighting).
                doc_terms = _build_terms(t_toks) * 2 + _build_terms(meta_toks)
                matched = Counter(t for t in doc_terms if t in q_tf)
                candidates.append((matched, len(doc_terms), paper, query_match))
            if survey_match:
                # Require a visible title-to-title link for analogies.
                matched = Counter(t for t in t_toks if t in sources)
                analogies.append((matched, len(t_toks), paper, survey_match))

    if not searched_keys:
        st_bad = 'catalog_corrupt' if corrupt_catalogs else 'catalog_missing'
        return {
            'ok': False,
            'status': st_bad,
            'query': raw_query,
            'catalog_dir': str(cdir),
            'catalogs_searched': [],
            'missing_catalogs': missing_catalogs,
            'corrupt_catalogs': corrupt_catalogs,
            'catalog_warnings': catalog_warnings,
            'hits': [],
            'note': '; '.join(catalog_warnings) or 'Selected catalog archive(s) could not be read.',
            'enrich_errors': [],
        }

    if not candidates and not analogies:
        res_empty = {
            'ok': True,
            'status': 'no_match',
            'query': raw_query,
            'catalog_dir': str(cdir),
            'catalogs_searched': searched_keys,
            'hits': [],
            'note': 'No accepted peers matched the query terms in searched catalogs.',
            'enrich_errors': [],
        }
        if catalog_warnings:
            res_empty['catalog_warnings'] = catalog_warnings
            res_empty['missing_catalogs'] = missing_catalogs
            res_empty['corrupt_catalogs'] = corrupt_catalogs
        if skipped_by_year:
            res_empty['skipped_by_year'] = skipped_by_year
        return res_empty

    floor = max(0.0, float(min_sim))
    full, partial, metadata = [], [], []
    query_titles = set()
    for sim, paper, terms in _rank_terms(q_tf, candidates, total_docs, floor):
        title = paper.row['title']
        in_title = terms.intersection(_tokenize_english(title))
        query_titles.add(_norm_title_exact(title))
        if q_unigrams == in_title:
            full.append((sim, paper, 'query_title', in_title))
        elif in_title & anchors:
            partial.append((sim, paper, 'query_partial', in_title))
        else:
            metadata.append((sim, paper, 'query_metadata', terms - in_title))

    # Prefer a traceable query -> survey -> catalog connection. Retain
    # synonyms even when no survey title repeats the original wording.
    related, other = [], []
    for sim, paper, terms in _rank_terms(survey_tf, analogies, total_docs, floor):
        if _norm_title_exact(paper.row['title']) in query_titles:
            continue
        group = related if terms & linked else other
        group.append((sim, paper, 'analogy', terms))
    # Alternate leads instead of comparing scores computed in different spaces.
    pairs = zip_longest(chain(related, other), partial) if related else zip_longest(partial, other)
    leads = (item for pair in pairs for item in pair if item)

    cap = max(1, min(50, int(limit)))
    hits = []
    seen_titles = set()
    for sim, (pyear, pvenue, pkey, row), kind, terms in chain(full, leads, metadata):
        title = str(row.get('title') or '').strip()
        tnorm = _norm_title_exact(title)
        if tnorm in seen_titles:
            continue
        seen_titles.add(tnorm)
        hit = {
            'id': str(row.get('id') or ''),
            'venue': pvenue,
            'year': pyear,
            'catalog': pkey,
            'tier': str(row.get('tier') or 'main'),
            'title': title,
            'similarity': round(float(sim), 4),
            'match_kind': kind,
            'matched_terms': sorted(terms),
            'verified_direct': False,
        }
        if kind == 'analogy':
            # Pair each term with its actual source, including when several
            # papers contributed to the score. Show a single link in briefs.
            by_source = {}
            for term in sorted(terms):
                for source in sorted(sources[term]):
                    by_source.setdefault(source, []).append(term)
            primary = min(by_source, key=lambda t: (
                anchors.isdisjoint(_tokenize_english(t)), -len(by_source[t]), t))
            hit['source_title'] = primary
            hit['matched_terms'] = by_source[primary]
            hit['source_matches'] = by_source
        if row.get('area'):
            hit['area'] = str(row['area'])
        if row.get('keywords'):
            hit['keywords'] = row['keywords']
        if row.get('pdf_url'):
            hit['pdf_url'] = str(row['pdf_url'])
        if row.get('arxiv_id'):
            hit['arxiv_id'] = str(row['arxiv_id'])
        if row.get('openreview_id'):
            hit['openreview_id'] = str(row['openreview_id'])
        if sources:
            hit['match_source'] = ('query' if kind in ('query_title', 'query_partial')
                                   else 'survey or metadata')
        hits.append(hit)
        if len(hits) >= cap:
            break

    enrich_errors = _enrich_hits_with_paper_search(hits, max(0, int(enrich)), paper_backend=paper_backend)
    res_ok = {
        'ok': True,
        'status': 'ok' if hits else 'no_match',
        'query': raw_query,
        'catalog_dir': str(cdir),
        'catalogs_searched': searched_keys,
        'total_docs_scanned': total_docs,
        'hits': hits,
        'note': '' if hits else 'No accepted peers exceeded minimum similarity threshold.',
        'enrich_errors': enrich_errors,
    }
    if catalog_warnings:
        res_ok['catalog_warnings'] = catalog_warnings
        res_ok['missing_catalogs'] = missing_catalogs
        res_ok['corrupt_catalogs'] = corrupt_catalogs
    if skipped_by_year:
        res_ok['skipped_by_year'] = skipped_by_year
    return res_ok


def _format_human(cmd, res):
    lines = []
    if cmd == 'list':
        if not res.get('available'):
            lines.append('Lemvo Peers catalog unavailable: %s' % (res.get('error') or 'directory not found'))
        else:
            lines.append('Lemvo Peers catalog: %s (%d presets)' % (res.get('catalog_dir'), len(res.get('presets') or [])))
            for p in (res.get('presets') or []):
                lines.append('  - %s: %s %s (%s papers, tiers=%s)' % (
                    p.get('key'), p.get('venue'), p.get('year'), p.get('count'), p.get('tiers'),
                ))
        return '\n'.join(lines)

    lines.append('# Lemvo Peers · Accepted papers — %s' % (res.get('query') or ''))
    lines.append('- Status: %s | Catalogs: %s | Hits: %d' % (
        res.get('status'),
        ', '.join(res.get('catalogs_searched') or []) or 'none',
        len(res.get('hits') or []),
    ))
    if res.get('note'):
        lines.append('- Note: %s' % res['note'])
    if res.get('catalog_warnings'):
        lines.append('- Catalog warnings: %s' % '; '.join(res['catalog_warnings']))
    if res.get('enrich_errors'):
        lines.append('- Enrichment notes: %s' % '; '.join(res['enrich_errors']))
    labels = {
        'query_title': 'All query terms in title',
        'query_partial': 'Partial title match',
        'query_metadata': 'Metadata lead',
        'analogy': 'Possible analogy',
    }
    if res.get('hits'):
        lines.append('- These lexical leads do not establish a direct competitor.')
    for idx, h in enumerate(res.get('hits') or [], 1):
        lines.append('')
        lines.append('%d. [%s %s | %s | sim=%.3f] %s' % (
            idx, h.get('venue'), h.get('year'), h.get('tier'), float(h.get('similarity') or 0.0), h.get('title'),
        ))
        if h.get('match_kind') in labels:
            source = ' via ' + h['source_title'] if h.get('source_title') else ''
            lines.append('   %s · %s%s' % (labels[h['match_kind']], ', '.join(h['matched_terms']), source))
        refs = []
        if h.get('arxiv_id'):
            refs.append('arXiv:' + str(h['arxiv_id']))
        if h.get('pdf_url'):
            refs.append(str(h['pdf_url']))
        if refs:
            lines.append('   Links: ' + ' | '.join(refs))
        if h.get('abstract'):
            src_val = str(h.get('abstract_source') or '')
            lbl_name = 'Platform summary' if src_val.startswith('platform-summary:') else 'Abstract'
            src_lbl = (' (%s)' % src_val) if src_val else ''
            lines.append('   %s%s: %s' % (lbl_name, src_lbl, str(h['abstract'])))
        if h.get('candidate_links'):
            c_txt = '; '.join(
                '%s [%s] %s (title_sim=%.2f)' % (c.get('paper_id') or '?', c.get('title') or '', c.get('url') or '', float(c.get('title_similarity') or 0.0))
                for c in h['candidate_links']
            )
            lines.append('   Candidate links (unverified; verify identity before citing): ' + c_txt)
        if h.get('read_command'):
            lines.append('   Read: ' + str(h['read_command']))
    lines.append('')
    lines.append('> ' + CONSTRUCTIVE_FOOTER)
    return '\n'.join(lines)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='For an authorized manuscript, lemvo-peers.py evaluate delegates to '
               'the optional external p-accept CLI. Local search never invokes it.',
    )
    sub = parser.add_subparsers(dest='command')

    p_ls = sub.add_parser('list', help='List available local peer catalogs')
    p_ls.add_argument('--catalog-dir', default=None)
    p_ls.add_argument('--json', action='store_true')

    p_srch = sub.add_parser('search', help='Search accepted venue peers by English keywords')
    p_srch.add_argument('query')
    p_srch.add_argument('--venue', action='append', default=[])
    p_srch.add_argument('--year', type=int, default=None)
    p_srch.add_argument('--limit', type=int, default=8)
    p_srch.add_argument('--min-sim', type=float, default=0.05)
    p_srch.add_argument('--all-venues', action='store_true')
    p_srch.add_argument('--exclude-title', default='')
    p_srch.add_argument('--enrich', type=int, default=0, help='Resolve top-N hits via paper-search.py')
    p_srch.add_argument('--paper-backend', choices=('auto', 'alphaxiv', 'arxiv', 'none'), default='auto')
    p_srch.add_argument('--catalog-dir', default=None)
    p_srch.add_argument('--json', action='store_true')
    p_srch.add_argument('--save', default=None)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 64

    if args.command == 'list':
        res = list_catalogs(args.catalog_dir)
    else:
        res = search_peers(
            args.query,
            venues=args.venue or None,
            year=args.year,
            limit=args.limit,
            min_sim=args.min_sim,
            catalog_dir=args.catalog_dir,
            exclude_title=args.exclude_title,
            all_venues=bool(args.all_venues),
            enrich=args.enrich,
            paper_backend=args.paper_backend,
        )

    rendered = (json.dumps(res, ensure_ascii=False, indent=2) + '\n') if args.json else (_format_human(args.command, res) + '\n')
    if getattr(args, 'save', None):
        _atomic_write_text(args.save, rendered)
        if args.json:
            print('SAVED=' + str(args.save), file=sys.stderr)
        else:
            print('SAVED=' + str(args.save))
    sys.stdout.write(rendered)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
