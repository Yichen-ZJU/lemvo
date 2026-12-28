#!/usr/bin/env python3
"""Lemvo Lens — search papers and compare mechanisms, limitations and accepted peers.

Connects Lemvo ideation and paper-matrix checkpoints to the condensed InsightPro
knowledge base (https://insightpro-api.einsia.ai, 105,159 problem/insight cards
and 256,227 paper cards across 856 domains), writing immutable SHA-256 API
snapshots to `.lemvo-evidence/` for deterministic verification by `idea-gate.py`.
"""
import argparse
import datetime
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import lemvo_common as _lc
except ImportError:
    _lc = None

try:
    import fcntl
except ImportError:
    fcntl = None

DEFAULT_BASE_URL = 'https://insightpro-api.einsia.ai'
DEFAULT_TIMEOUT = 15
DEFAULT_RETRIES = 3
DEFAULT_CACHE_TTL_SEC = 86400
EVIDENCE_DIR_NAME = '.lemvo-evidence'
SNAPSHOTS_SUBDIR = 'snapshots'
CACHE_INDEX_NAME = 'cache_index.json'
LEDGER_NAME = 'ledger.jsonl'
RETRYABLE_HTTP_CODES = frozenset((429, 500, 502, 503, 504))
ARXIV_ID_RE = re.compile(
    r'(?:arxiv\s*:\s*)?((?:[a-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?)',
    re.I,
)
CONSTRUCTIVE_FOOTER = (
    'Constructive use only: borrow reusable mechanisms and map concrete delta_vs_neighbor; '
    'avoid known prior_attempts pitfalls without imposing a post-breakthrough novelty veto.'
)
_PS_MOD_CACHE = {}


def _load_paper_search_module():
    if _lc is not None and hasattr(_lc, 'load_sibling'):
        try:
            return _lc.load_sibling(__file__, 'paper-search.py', _PS_MOD_CACHE)
        except OSError:
            return None
    ps_path = Path(__file__).resolve().with_name('paper-search.py')
    key = str(ps_path)
    if key in _PS_MOD_CACHE:
        return _PS_MOD_CACHE[key]
    if not ps_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location('_lemvo_paper_search', key)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _PS_MOD_CACHE[key] = mod
    return mod


def _load_peer_catalog_module():
    key = str(Path(__file__).resolve().with_name('peer-catalog.py'))
    if key in _PS_MOD_CACHE:
        return _PS_MOD_CACHE[key]
    p = Path(key)
    if not p.is_file():
        return None
    spec = importlib.util.spec_from_file_location('lemvo_peer_catalog_sibling', str(p))
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _PS_MOD_CACHE[key] = mod
    return mod


def _safe_error(err):
    return re.sub(r'[^\\s/]+:[^\\s/@]+@', '[redacted]@', str(err))


class InsightProError(RuntimeError):
    http_status = None
    transport = False
    """Raised when an InsightPro API configuration or request fails."""


def _now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def normalize_base_url(raw=None):
    url = str(raw or os.environ.get('INSIGHTPRO_API_BASE_URL') or DEFAULT_BASE_URL).strip()
    if not url:
        url = DEFAULT_BASE_URL
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme not in ('http', 'https')
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ('', '/')
    ):
        raise InsightProError(
            'INSIGHTPRO_API_BASE_URL must be a clean root URL without credentials, query, or /api/v1: %s' % url
        )
    return url.rstrip('/')


def normalize_arxiv_id(raw):
    s = str(raw or '').strip()
    if not s:
        raise ValueError('Empty arXiv identifier')
    s = re.sub(r'^https?://(?:www\.)?(?:arxiv|alphaxiv)\.org/(?:abs|pdf|html|overview)/', '', s, flags=re.I)
    s = s.split('?', 1)[0].split('#', 1)[0].strip().strip('/')
    s = re.sub(r'\.(?:pdf|md|html?)$', '', s, flags=re.I)
    m = ARXIV_ID_RE.search(s)
    cand = m.group(1) if m else s
    return re.sub(r'v\d+$', '', cand, flags=re.I)


def _has_proxy_env():
    for key in ('http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
        if os.environ.get(key, '').strip():
            return True
    return False


def _atomic_write(path, value):
    if _lc is not None:
        _lc.atomic_write(path, value, indent=2, trailing_newline=True, fsync=False)
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.parent / ('.tmp-%s-%d' % (p.name, os.getpid()))
    if isinstance(value, str):
        tmp.write_text(value, encoding='utf-8')
    else:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(str(tmp), str(p))


def _atomic_write_bytes(path, raw_bytes):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file():
        return
    fd, tmp = tempfile.mkstemp(prefix='.ip-', dir=str(p.parent))
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(raw_bytes)
            fh.flush()
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _locked_append_jsonl(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False) + '\n'
    lock_path = p.parent / ('.' + p.name + '.lock')
    if _lc is not None:
        with _lc.locked_file(lock_path):
            with p.open('a', encoding='utf-8') as fh:
                fh.write(line)
                fh.flush()
        return
    with lock_path.open('a+', encoding='utf-8') as lfh:
        if fcntl is not None:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            with p.open('a', encoding='utf-8') as fh:
                fh.write(line)
                fh.flush()
        finally:
            if fcntl is not None:
                fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def _load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return default


def _extract_provenance_ids(payload, cmd=None):
    entry_ids = []
    paper_ids = []
    referenced_paper_ids = []
    domain_ids = []
    arxiv_ids = []
    is_paper_card_cmd = cmd in ('paper', 'paper_by_arxiv', 'papers_batch')

    def _add(target, val):
        s = str(val or '').strip()
        if s and s not in target:
            target.append(s)

    def _scan(node):
        if isinstance(node, list):
            for it in node:
                _scan(it)
            return
        if not isinstance(node, dict):
            return
        kind = str(node.get('kind') or '').strip().lower()
        nid = node.get('id')
        if isinstance(nid, str) and kind in ('insight', 'problem'):
            _add(entry_ids, nid)
        elif isinstance(nid, str) and re.match(r'^[a-z0-9-]+-[IP]\d+$', nid):
            _add(entry_ids, nid)
        is_full_paper_card = is_paper_card_cmd and (
            'title' in node or 'source_card_available' in node or 'thesis' in node or 'problem' in node or 'insight' in node
        )
        if node.get('paper_id') is not None and str(node.get('paper_id')).isdigit() and is_full_paper_card:
            _add(paper_ids, str(node.get('paper_id')))
        elif isinstance(nid, (int, str)) and str(nid).isdigit() and is_full_paper_card:
            _add(paper_ids, str(nid))
        sp = node.get('supporting_papers')
        if isinstance(sp, list):
            for p in sp:
                if str(p).isdigit():
                    _add(referenced_paper_ids, str(p))
        if node.get('arxiv') and (is_full_paper_card or 'title' in node):
            _add(arxiv_ids, node.get('arxiv'))
        unit = node.get('unit')
        if isinstance(unit, str) and unit.strip():
            _add(domain_ids, unit.strip())
        doms = node.get('domains')
        if isinstance(doms, list):
            for d in doms:
                if isinstance(d, str):
                    _add(domain_ids, d)
        if isinstance(nid, str) and 'counts' in node:
            _add(domain_ids, nid)
        for v in node.values():
            if isinstance(v, (dict, list)):
                _scan(v)

    _scan(payload)
    return {
        'entry_ids': entry_ids[:200],
        'paper_ids': paper_ids[:200],
        'referenced_paper_ids': referenced_paper_ids[:200],
        'domain_ids': domain_ids[:100],
        'arxiv_ids': arxiv_ids[:100],
    }


def _http_request(method, url, payload_bytes=None, timeout=DEFAULT_TIMEOUT, retries=DEFAULT_RETRIES):
    headers = {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'User-Agent': 'LemvoInsightProClient/3.1',
    }
    last_err = None
    last_code = None
    for attempt in range(max(1, int(retries) + 1)):
        last_code = None
        req = urllib.request.Request(url, data=payload_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(getattr(resp, 'status', 200) or 200), resp.read()
        except urllib.error.HTTPError as exc:
            last_code = int(exc.code)
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:500]
            except Exception:
                err_body = str(exc)
            last_err = 'HTTP %d: %s' % (last_code, err_body)
            if last_code not in RETRYABLE_HTTP_CODES or attempt >= retries:
                break
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            if _has_proxy_env():
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    req_direct = urllib.request.Request(url, data=payload_bytes, headers=headers, method=method)
                    with opener.open(req_direct, timeout=timeout) as resp:
                        return int(getattr(resp, 'status', 200) or 200), resp.read()
                except urllib.error.HTTPError as exc_direct_http:
                    last_code = int(exc_direct_http.code)
                    try:
                        err_body = exc_direct_http.read().decode('utf-8', errors='replace')[:500]
                    except Exception:
                        err_body = str(exc_direct_http)
                    last_err = 'HTTP %d: %s' % (last_code, err_body)
                    if last_code not in RETRYABLE_HTTP_CODES or attempt >= retries:
                        break
                except Exception as exc_direct:
                    last_err = str(exc_direct)
            else:
                last_err = str(exc)
            if attempt >= retries:
                break
        time.sleep(min(2.0, 0.25 * (2 ** attempt)))
    failure = InsightProError(_safe_error(last_err or 'Unknown request failure'))
    failure.http_status = last_code
    failure.transport = last_code is None
    raise failure


_OUTAGE_ERROR_RE = re.compile(
    r'HTTP\s+(?:5\d\d|429|401|403)\b|URLError|timed?\s*out|Connection|refused|reset|EOF|Name or service|gaierror',
    re.I,
)


def _is_service_outage_error(exc):
    if getattr(exc, 'transport', False):
        return True
    code = getattr(exc, 'http_status', None)
    if code is not None:
        return code >= 500 or code in (401, 403, 429)
    return bool(_OUTAGE_ERROR_RE.search(str(exc or '')))


class InsightProClient(object):
    """Read-only InsightPro HTTP client backed by SHA-256 snapshots in `.lemvo-evidence/`."""

    def __init__(self, base_url=None, root='.', lang='en', timeout=DEFAULT_TIMEOUT,
                 retries=DEFAULT_RETRIES, use_cache=True, cache_ttl_sec=DEFAULT_CACHE_TTL_SEC):
        self.base_url = normalize_base_url(base_url)
        self.root = Path(root)
        self.lang = 'zh' if str(lang or '').strip().lower() == 'zh' else 'en'
        self.timeout = max(2, int(timeout))
        self.retries = max(0, int(retries))
        self.use_cache = bool(use_cache)
        self.cache_ttl_sec = max(0, int(cache_ttl_sec))
        self.evidence_dir = self.root / EVIDENCE_DIR_NAME
        self.snapshots_dir = self.evidence_dir / SNAPSHOTS_SUBDIR
        self.cache_index_path = self.evidence_dir / CACHE_INDEX_NAME
        self.ledger_path = self.evidence_dir / LEDGER_NAME

    def _build_url(self, api_path, params=None):
        if not api_path.startswith('/api/v1/') and api_path != '/health':
            raise InsightProError('Only /health and /api/v1/* endpoints are supported: %s' % api_path)
        qp = {}
        if params:
            for k, v in params.items():
                if v is not None and str(v) != '':
                    qp[str(k)] = v
        if api_path != '/health' and 'lang' not in qp:
            qp['lang'] = self.lang
        if qp:
            sorted_items = sorted(qp.items(), key=lambda kv: kv[0])
            return self.base_url + api_path + '?' + urllib.parse.urlencode(sorted_items), qp
        return self.base_url + api_path, qp

    def _cache_key(self, method, full_url, payload_bytes):
        body_digest = hashlib.sha256(payload_bytes or b'').hexdigest()
        raw_key = '%s|%s|%s' % (method.upper(), full_url, body_digest)
        return hashlib.sha256(raw_key.encode('utf-8')).hexdigest()

    def _record_ledger(self, cmd, method, full_url, api_path, params, status,
                       sha256_hex=None, ids=None, cache_hit=False, error=None):
        row = {
            'ts': _now_utc(),
            'cmd': str(cmd or api_path),
            'method': method,
            'path': api_path,
            'url': full_url,
            'params': params or {},
            'status': status,
            'cache_hit': bool(cache_hit),
        }
        if sha256_hex:
            row['sha256'] = sha256_hex
        if ids:
            row['entry_ids_returned'] = ids['entry_ids']
            row['paper_ids_returned'] = ids['paper_ids']
            row['referenced_paper_ids'] = ids.get('referenced_paper_ids') or []
            row['domain_ids_returned'] = ids['domain_ids']
            row['arxiv_ids_returned'] = ids['arxiv_ids']
        if error:
            row['error'] = str(error)[:400]
        _locked_append_jsonl(self.ledger_path, row)

    def request(self, api_path, params=None, body=None, cmd=None):
        if body is not None and api_path != '/api/v1/papers/batch':
            raise InsightProError('Only /api/v1/papers/batch accepts a POST payload')
        full_url, clean_params = self._build_url(api_path, params)
        payload_bytes = json.dumps(body, sort_keys=True).encode('utf-8') if body is not None else None
        method = 'POST' if payload_bytes is not None else 'GET'
        ckey = self._cache_key(method, full_url, payload_bytes)
        cmd_label = cmd or api_path

        if self.use_cache:
            cidx = _load_json(self.cache_index_path, {})
            if isinstance(cidx, dict) and ckey in cidx:
                entry = cidx[ckey]
                sha = entry.get('sha256')
                ts_ep = float(entry.get('ts_epoch') or 0.0)
                if sha and (time.time() - ts_ep) <= self.cache_ttl_sec:
                    snap_file = self.snapshots_dir / ('%s.json' % sha)
                    if snap_file.is_file():
                        raw_bytes = snap_file.read_bytes()
                        if hashlib.sha256(raw_bytes).hexdigest() == sha:
                            try:
                                parsed = json.loads(raw_bytes.decode('utf-8'))
                                if isinstance(parsed, dict) and parsed.get('ok') is True:
                                    ids = _extract_provenance_ids(parsed.get('data'), cmd=cmd_label)
                                    self._record_ledger(
                                        cmd_label, method, full_url, api_path, clean_params,
                                        200, sha256_hex=sha, ids=ids, cache_hit=True,
                                    )
                                    return parsed
                            except (ValueError, UnicodeError):
                                pass

        try:
            status_code, raw_bytes = _http_request(
                method, full_url, payload_bytes=payload_bytes,
                timeout=self.timeout, retries=self.retries,
            )
            parsed = json.loads(raw_bytes.decode('utf-8'))
            if not isinstance(parsed, dict) or parsed.get('ok') is not True or 'data' not in parsed:
                raise InsightProError('Unexpected InsightPro response envelope from %s' % full_url)
        except Exception as exc:
            self._record_ledger(
                cmd_label, method, full_url, api_path, clean_params,
                'error', error=_safe_error(exc),
            )
            failure = InsightProError('InsightPro request failed (%s): %s' % (api_path, _safe_error(exc)))
            failure.http_status = getattr(exc, 'http_status', None)
            failure.transport = getattr(exc, 'transport', False)
            raise failure from None

        sha = hashlib.sha256(raw_bytes).hexdigest()
        _atomic_write_bytes(self.snapshots_dir / ('%s.json' % sha), raw_bytes)
        cidx = _load_json(self.cache_index_path, {})
        if not isinstance(cidx, dict):
            cidx = {}
        cidx[ckey] = {'sha256': sha, 'ts_epoch': round(time.time(), 3), 'path': api_path}
        _atomic_write(self.cache_index_path, cidx)
        ids = _extract_provenance_ids(parsed.get('data'), cmd=cmd_label)
        self._record_ledger(
            cmd_label, method, full_url, api_path, clean_params,
            status_code, sha256_hex=sha, ids=ids, cache_hit=False,
        )
        return parsed

    def stats(self):
        return self.request('/api/v1/stats', cmd='stats')

    def domains(self, q, limit=10, evidence=3):
        ev_n = int(evidence) if not isinstance(evidence, bool) else (3 if evidence else 0)
        return self.request(
            '/api/v1/domains/search',
            params={'q': q, 'limit': limit, 'evidence': ev_n},
            cmd='domains',
        )

    def domain_overview(self, domain_id, limit=20):
        safe_id = urllib.parse.quote(str(domain_id).strip(), safe='')
        return self.request(
            '/api/v1/domains/%s/overview' % safe_id,
            params={'limit': limit},
            cmd='domain_overview',
        )

    def search(self, q, kind=None, unit=None, fields=None, mode=None, sort=None, limit=15):
        return self.request(
            '/api/v1/search',
            params={
                'q': q, 'kind': kind, 'unit': unit, 'fields': fields,
                'mode': mode, 'sort': sort, 'limit': limit,
            },
            cmd='search',
        )

    def semantic(self, q, kind=None, unit=None, sort=None, limit=12):
        return self.request(
            '/api/v1/search/semantic',
            params={'q': q, 'kind': kind, 'unit': unit, 'sort': sort, 'limit': limit},
            cmd='semantic',
        )

    def collide(self, anomaly, exclude_domains=(), kind=None, limit=10):
        excl = set()
        for item in (exclude_domains or ()):
            for part in str(item).split(','):
                s = part.strip().lower()
                if s:
                    excl.add(s)
        fetch_limit = min(40, max(15, int(limit) * 3))
        collected = []
        seen_ids = set()
        errors = []
        for method_name, fn in (('semantic', self.semantic), ('search', self.search)):
            try:
                if method_name == 'semantic':
                    resp = fn(anomaly, kind=kind, limit=fetch_limit)
                else:
                    if len(collected) >= limit:
                        break
                    resp = fn(anomaly, kind=kind, mode='any', limit=fetch_limit)
                rows = resp.get('data') if isinstance(resp.get('data'), list) else []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    eid = row.get('id')
                    unit = str(row.get('unit') or '').strip().lower()
                    if not eid or eid in seen_ids:
                        continue
                    if unit and unit in excl:
                        continue
                    seen_ids.add(eid)
                    item = dict(row)
                    item['_match_channel'] = method_name
                    collected.append(item)
            except Exception as exc:
                errors.append('%s: %s' % (method_name, exc))
        if not collected and errors:
            raise InsightProError('; '.join(errors))
        return {
            'ok': True,
            'anomaly': anomaly,
            'excluded_domains': sorted(excl),
            'count': min(limit, len(collected)),
            'data': collected[:limit],
            'errors': errors,
        }

    def entry(self, entry_id):
        safe_id = urllib.parse.quote(str(entry_id).strip(), safe='')
        return self.request('/api/v1/entries/%s' % safe_id, cmd='entry')

    def paper(self, id_or_arxiv):
        raw = str(id_or_arxiv or '').strip()
        if re.fullmatch(r'\d{1,20}', raw):
            return self.request('/api/v1/papers/%s' % raw, cmd='paper')
        bare = normalize_arxiv_id(raw)
        return self.request('/api/v1/papers/by-arxiv', params={'id': bare}, cmd='paper_by_arxiv')

    def papers_batch(self, paper_ids):
        clean_ids = []
        for pid in paper_ids:
            s = str(pid).strip()
            if not re.fullmatch(r'\d{1,20}', s):
                raise InsightProError('Batch lookup requires numeric InsightPro paper IDs, got: %s' % pid)
            clean_ids.append(int(s))
        if not clean_ids:
            raise InsightProError('At least one numeric paper_id is required')
        return self.request('/api/v1/papers/batch', body={'ids': clean_ids[:50]}, cmd='papers_batch')

    def scout(self, query, exclude_domains=(), papers_limit=6, domains_limit=4,
              collisions_limit=6, paper_backend='auto', enrich_papers=3,
              peers_venues=None, peers_limit=5, peers_dir=None, enrich_peers=2,
              reading_list=None):
        q = ' '.join(str(query or '').split())
        if not q:
            raise InsightProError('Query must not be empty')
        excl = set()
        for item in (exclude_domains or ()):
            for part in str(item).split(','):
                s = part.strip().lower()
                if s:
                    excl.add(s)

        recent_papers = []
        paper_search_backend = None
        enriched_paper_cards = []
        domain_hits = []
        collisions = []
        collision_paper_cards = []
        accepted_peers = []
        peer_catalog_status = 'disabled'
        peer_catalog_note = ''
        peer_catalogs_searched = []
        unindexed_arxiv_ids = []
        errors = []
        seen_pids = set()
        seen_arxiv = set()

        if reading_list is not None:
            recent_papers = reading_list
            paper_search_backend = 'local survey'
        elif paper_backend != 'none':
            ps_mod = _load_paper_search_module()
            if ps_mod is None or not hasattr(ps_mod, 'search_papers'):
                errors.append('paper_search: sibling paper-search.py unavailable')
            else:
                try:
                    ps_res = ps_mod.search_papers(
                        q,
                        limit=max(1, min(20, int(papers_limit))),
                        backend=paper_backend,
                    )
                    recent_papers = ps_res.get('results') or []
                    paper_search_backend = ps_res.get('backend')
                except Exception as exc:
                    errors.append('paper_search: %s' % exc)

        enrich_n = max(0, int(enrich_papers))
        for item in recent_papers[:enrich_n]:
            if not isinstance(item, dict):
                continue
            pid_raw = str(item.get('paper_id') or '').strip()
            if not pid_raw:
                continue
            try:
                p_resp = self.paper(pid_raw)
                data = p_resp.get('data') if isinstance(p_resp, dict) else None
                matches = list(_paper_matches(data, pid_raw))
                if not matches:
                    errors.append('enrich(%s): no matching paper record in response' % pid_raw)
                for p_data in matches:
                    canon_pid = str(p_data.get('paper_id') or p_data.get('id') or '').strip()
                    canon_ax = normalize_arxiv_id(p_data['arxiv']) if str(p_data.get('arxiv') or '').strip() else ''
                    if (canon_pid and canon_pid in seen_pids) or (canon_ax and canon_ax in seen_arxiv):
                        continue
                    enriched_paper_cards.append(p_data)
                    if canon_pid:
                        seen_pids.add(canon_pid)
                    if canon_ax:
                        seen_arxiv.add(canon_ax)
            except InsightProError as exc:
                if exc.http_status == 404 or (exc.http_status is None and not exc.transport and re.match(r'^HTTP 404\\b', str(exc))):
                    unindexed_arxiv_ids.append(pid_raw)
                    continue
                errors.append('enrich(%s): %s' % (pid_raw, exc))
                if _is_service_outage_error(exc):
                    break
                continue

        try:
            dom_resp = self.domains(q, limit=max(1, min(15, int(domains_limit))), evidence=2)
            if isinstance(dom_resp, dict) and isinstance(dom_resp.get('data'), list):
                domain_hits = dom_resp['data']
        except Exception as exc:
            errors.append('domains: %s' % exc)

        try:
            col_resp = self.collide(q, exclude_domains=excl, limit=max(1, min(20, int(collisions_limit))))
            if isinstance(col_resp, dict) and col_resp.get('errors'):
                for cerr in col_resp['errors']:
                    errors.append('collide(%s)' % cerr)
            if isinstance(col_resp, dict) and isinstance(col_resp.get('data'), list):
                collisions = col_resp['data']
            cand_pids = []
            for row in collisions:
                if not isinstance(row, dict):
                    continue
                for sp in (row.get('supporting_papers') or [])[:2]:
                    sps = str(sp).strip()
                    if sps.isdigit() and sps not in seen_pids and sps not in cand_pids:
                        cand_pids.append(sps)
            if cand_pids:
                try:
                    batch_resp = self.papers_batch(cand_pids[:4])
                    b_data = batch_resp.get('data') if isinstance(batch_resp, dict) else None
                    plist = b_data.get('papers') if isinstance(b_data, dict) else b_data
                    for p in (plist or []):
                        if not isinstance(p, dict):
                            continue
                        cpid = str(p.get('paper_id') or p.get('id') or '').strip()
                        if cpid and cpid in seen_pids:
                            continue
                        collision_paper_cards.append(p)
                        if cpid:
                            seen_pids.add(cpid)
                except Exception as exc:
                    errors.append('papers_batch: %s' % exc)
        except Exception as exc:
            errors.append('collide: %s' % exc)

        if int(peers_limit or 0) > 0:
            pc_mod = _load_peer_catalog_module()
            if pc_mod is None or not hasattr(pc_mod, 'search_peers'):
                peer_catalog_status = 'unavailable'
                peer_catalog_note = 'Lemvo Peers catalog unavailable'
            else:
                try:
                    # Use local survey context to rank accepted works. No survey
                    # title is ever added to an external query.
                    catalog_options = {}
                    if reading_list:
                        catalog_options['context_titles'] = [r.get('title', '') for r in reading_list]
                    pc_res = pc_mod.search_peers(
                        q,
                        venues=peers_venues or None,
                        limit=max(1, min(20, int(peers_limit))),
                        catalog_dir=peers_dir,
                        enrich=(max(0, int(enrich_peers)) if paper_backend != 'none' else 0),
                        paper_backend=paper_backend, **catalog_options
                    )
                    peer_catalog_status = str(pc_res.get('status') or 'unavailable')
                    peer_catalog_note = str(pc_res.get('note') or '')
                    peer_catalogs_searched = list(pc_res.get('catalogs_searched') or [])
                    accepted_peers = list(pc_res.get('hits') or [])
                    for pe in (pc_res.get('enrich_errors') or []):
                        errors.append('peer_enrich: %s' % pe)
                except Exception as exc:
                    peer_catalog_status = 'error'
                    peer_catalog_note = str(exc)
                    errors.append('peer_catalog: %s' % exc)

        if not (recent_papers or enriched_paper_cards or domain_hits or collisions or collision_paper_cards or accepted_peers):
            raise InsightProError('; '.join(errors) or 'scout returned no results')

        return {
            'ok': True,
            'query': q,
            'excluded_domains': sorted(excl),
            'paper_search_backend': paper_search_backend,
            'recent_papers': recent_papers,
            'enriched_paper_cards': enriched_paper_cards,
            'domains': domain_hits,
            'collisions': collisions,
            'collision_paper_cards': collision_paper_cards,
            'accepted_peers': accepted_peers,
            'peer_catalog_status': peer_catalog_status,
            'peer_catalog_note': peer_catalog_note,
            'peer_catalogs_searched': peer_catalogs_searched,
            'unindexed_arxiv_ids': unindexed_arxiv_ids,
            'errors': errors,
        }


def _format_entry_short(row):
    techs = []
    for t in (row.get('techniques') or [])[:6]:
        if isinstance(t, dict) and t.get('name'):
            techs.append(str(t['name']))
        elif isinstance(t, str):
            techs.append(t)
    lines = [
        '[%s] (%s | domain=%s | papers=%s)' % (
            row.get('id', '?'),
            row.get('kind', '?'),
            row.get('unit', '?'),
            row.get('paper_count', len(row.get('supporting_papers') or [])),
        ),
        '  statement: %s' % (row.get('statement') or ''),
    ]
    if row.get('mechanism'):
        lines.append('  mechanism: %s' % row['mechanism'])
    if row.get('scope'):
        lines.append('  scope: %s' % row['scope'])
    if techs:
        lines.append('  techniques: %s' % ', '.join(techs))
    if row.get('supporting_papers'):
        lines.append('  supporting_papers: %s' % ', '.join(str(x) for x in row['supporting_papers'][:8]))
    return '\n'.join(lines)


def _paper_matches(data, requested=None):
    """Read both /papers/:id objects and /papers/by-arxiv lists without editing raw responses."""
    rows = data if isinstance(data, list) else [data]
    wanted = normalize_arxiv_id(requested) if requested and not str(requested).isdigit() else ''
    seen_keys = set()
    for card in rows:
        if not isinstance(card, dict) or not card:
            continue
        ident = str(card.get('paper_id') or card.get('id') or '').strip()
        ax = str(card.get('arxiv') or '').strip()
        if not (ident or ax):
            continue
        norm_ax = normalize_arxiv_id(ax) if ax else ''
        if wanted:
            if not norm_ax or norm_ax != wanted:
                continue
        elif requested and ident != str(requested):
            continue
        dedup_key = (ident, norm_ax) if ident else ('', norm_ax)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        yield card


def _format_paper_card(p):
    if not isinstance(p, dict):
        return str(p)
    tpl_ps = Path(__file__).resolve().with_name('paper-search.py')
    lines = [
        'PAPER CARD [paper_id=%s | arxiv=%s | venue=%s %s]' % (
            p.get('paper_id') or p.get('id', '?'),
            p.get('arxiv') or 'n/a',
            p.get('venue') or 'n/a',
            p.get('year') or '',
        ),
        'Title: %s' % (p.get('title') or 'Untitled'),
    ]
    if p.get('thesis'):
        lines.append('Thesis: %s' % p['thesis'])
    prob = p.get('problem') if isinstance(p.get('problem'), dict) else {}
    if prob.get('statement'):
        lines.append('Problem: %s' % prob['statement'])
    if prob.get('why_hard'):
        lines.append('Why hard: %s' % prob['why_hard'])
    priors = prob.get('prior_attempts') or []
    if priors:
        lines.append('Prior attempts (pitfall audit):')
        for pa in priors[:4]:
            if isinstance(pa, dict):
                lines.append('  - %s -> why_insufficient: %s' % (pa.get('approach', '?'), pa.get('why_insufficient', '?')))
    ins = p.get('insight') if isinstance(p.get('insight'), dict) else {}
    if ins.get('mechanism'):
        lines.append('Mechanism: %s' % ins['mechanism'])
    if ins.get('works_when'):
        lines.append('Works when: %s' % ins['works_when'])
    if ins.get('fails_when'):
        lines.append('Fails when: %s' % ins['fails_when'])
    if ins.get('novelty_relative'):
        lines.append('Delta vs prior work: %s' % ins['novelty_relative'])
    ev = p.get('evaluation') if isinstance(p.get('evaluation'), dict) else {}
    if ev:
        lines.append('Evaluation: baselines=%s | metrics=%s | ablations=%s' % (
            ev.get('baselines') or [], ev.get('metrics') or [], ev.get('ablations') or [],
        ))
    if p.get('boundaries'):
        lines.append('Boundaries: %s' % '; '.join(str(b) for b in p['boundaries'][:4]))
    if p.get('arxiv'):
        lines.append('Two-hop full-method command: python3 %s read %s --mode full --section "Method|Loss|Algorithm"' % (
            tpl_ps, p['arxiv'],
        ))
    return '\n'.join(lines)


def _format_human(cmd, res, requested=None):
    data = res.get('data') if isinstance(res, dict) else res
    lines = []
    if cmd == 'stats' and isinstance(data, dict):
        lines.append('Lemvo Lens · Source corpus: papers=%s source_cards=%s domains=%s entries=%s (%s)' % (
            data.get('papers'), data.get('source_cards'), data.get('domains'),
            data.get('entries'), json.dumps(data.get('by_kind') or {}),
        ))
    elif cmd == 'domains' and isinstance(data, list):
        for d in data:
            cnt = d.get('counts') or {}
            lines.append('* %s (%s): problems=%s insights=%s papers=%s' % (
                d.get('id'), d.get('name'), cnt.get('problems'), cnt.get('insights'), cnt.get('papers'),
            ))
            for m in (d.get('matches') or [])[:3]:
                lines.append('    - [%s] %s' % (m.get('id'), m.get('statement')))
    elif cmd == 'domain' and isinstance(data, dict):
        lines.append('Domain %s: %s (counts=%s)' % (data.get('id'), data.get('name'), json.dumps(data.get('counts') or {})))
        for p in (data.get('problems') or [])[:5]:
            lines.append(_format_entry_short(p))
        for ins in (data.get('insights') or [])[:5]:
            lines.append(_format_entry_short(ins))
    elif cmd in ('search', 'semantic', 'collide') and isinstance(data, list):
        if cmd == 'collide':
            lines.append('Cross-domain collisions (excluded=%s, count=%d):' % (
                res.get('excluded_domains'), len(data),
            ))
        for item in data:
            lines.append(_format_entry_short(item))
    elif cmd == 'entry' and isinstance(data, dict):
        lines.append(_format_entry_short(data))
    elif cmd == 'paper':
        matches = list(_paper_matches(data, requested=requested))
        if matches:
            lines.extend(_format_paper_card(p) for p in matches)
        else:
            lines.append('No paper card available for this lookup.')
    elif cmd == 'papers':
        plist = data.get('papers') if isinstance(data, dict) else data
        if isinstance(plist, list):
            for p in plist:
                lines.append(_format_paper_card(p))
                lines.append('---')
        else:
            lines.append(json.dumps(res, ensure_ascii=False, indent=2))
    elif cmd == 'scout' and isinstance(res, dict):
        strat_tpl = Path(__file__).resolve().with_name('research-strategy.py')
        rec_p = res.get('recent_papers') or []
        enr_p = res.get('enriched_paper_cards') or []
        doms = res.get('domains') or []
        cols = res.get('collisions') or []
        col_p = res.get('collision_paper_cards') or []
        acc_peers = res.get('accepted_peers') or []
        peer_st = str(res.get('peer_catalog_status') or '')
        peer_note = str(res.get('peer_catalog_note') or '')
        unidx = res.get('unindexed_arxiv_ids') or []
        errs = res.get('errors') or []
        lines.append('# Lemvo Lens · Literature scout — %s' % (res.get('query') or ''))
        lines.append(
            '- Counts: recent_papers=%d (backend=%s) | enriched_cards=%d | domains=%d | collisions=%d | collision_cards=%d | accepted_peers=%d (%s)' % (
                len(rec_p), res.get('paper_search_backend') or 'none',
                len(enr_p), len(doms), len(cols), len(col_p), len(acc_peers), peer_st or 'disabled',
            )
        )
        if unidx:
            lines.append('- Unindexed recent preprints (HTTP 404 in InsightPro; read directly via paper-search.py): %s' % ', '.join(unidx))
        if errs:
            lines.append('- Degraded backend notes: %s' % '; '.join(str(e) for e in errs))
        lines.extend(['', '## 1. Retrieved Papers (arXiv / alphaXiv; relevance-ranked)'])
        if rec_p:
            for idx, r in enumerate(rec_p, 1):
                if not isinstance(r, dict):
                    continue
                lines.append('### %d. [%s] %s (%s)' % (idx, r.get('paper_id', '?'), r.get('title', 'Untitled'), r.get('date') or 'n/a'))
                urls = ' | '.join(x for x in (r.get('alphaxiv_url'), r.get('arxiv_url')) if x)
                if urls:
                    lines.append('- URLs: %s' % urls)
                if r.get('github_url'):
                    lines.append('- Code: %s' % r['github_url'])
                ab = str(r.get('abstract') or r.get('summary_snippet') or '').strip()
                if ab:
                    if len(ab) > 320:
                        ab = ab[:317].rstrip() + '...'
                    lines.append('- Abstract: %s' % ab)
        else:
            lines.append('(none)')
        lines.extend(['', '## 2. Lemvo Lens · Mechanism cards'])
        if enr_p:
            for p in enr_p:
                lines.append(_format_paper_card(p))
                lines.append('---')
        else:
            lines.append('(none indexed or fetched)')
        lines.extend(['', '## 3. Domain Problem & Insight Landscape'])
        if doms:
            for d in doms:
                if not isinstance(d, dict):
                    continue
                cnt = d.get('counts') or {}
                lines.append('* %s (%s): problems=%s insights=%s papers=%s' % (
                    d.get('id'), d.get('name'), cnt.get('problems'), cnt.get('insights'), cnt.get('papers'),
                ))
                for m in (d.get('matches') or [])[:3]:
                    if isinstance(m, dict):
                        lines.append('    - [%s] %s' % (m.get('id'), m.get('statement')))
        else:
            lines.append('(none)')
        local_dom_ids = set(
            str(d.get('id') or '').strip().lower()
            for d in doms if isinstance(d, dict) and d.get('id')
        )
        lines.extend(['', '## 4. Mechanism & Pitfall Collisions (Same-Domain & Cross-Domain)'])
        if cols:
            for item in cols:
                unit_low = str(item.get('unit') or '').strip().lower() if isinstance(item, dict) else ''
                dom_tag = ('[unknown-domain]' if not unit_low or not local_dom_ids else
                           '[same-domain]' if unit_low in local_dom_ids else '[cross-domain]')
                lines.append(dom_tag + ' ' + _format_entry_short(item))
        if col_p:
            lines.append('')
            for p in col_p:
                lines.append(_format_paper_card(p))
                lines.append('---')
        if not cols and not col_p:
            lines.append('(none)')
        if acc_peers or peer_st in ('non_english_query', 'no_match', 'no_year_coverage', 'catalog_corrupt', 'catalog_missing'):
            lines.extend(['', '## 5. Lemvo Peers · Accepted venue papers'])
            if acc_peers:
                # Keep the catalog's retrieval order within each group. Similarity is not a verdict.
                groups = (
                    ('Query matches (check comparability)', ('query_title',)),
                    ('Partial or metadata leads', ('query_partial', 'query_metadata', None)),
                    ('Cross-field leads from the survey', ('analogy',)),
                )
                idx = 0
                for heading, kinds in groups:
                    members = [a for a in acc_peers if a.get('match_kind') in kinds]
                    if members or 'query_title' in kinds:
                        lines.extend(['', '**' + heading + '**'])
                        if not members:
                            lines.append('(no full title match to the query)')
                    for ap in members:
                        idx += 1
                        lines.append('### %d. [%s %s | %s | sim=%.3f] %s' % (
                            idx, ap.get('venue', '?'), ap.get('year', ''), ap.get('tier', 'main'),
                            float(ap.get('similarity') or 0.0), ap.get('title', 'Untitled'),
                        ))
                        if ap.get('match_kind'):
                            terms = ', '.join(ap.get('matched_terms') or ())
                            lines.append('- Local match: %s | %s' % (ap['match_kind'], terms))
                            if ap.get('source_title'):
                                lines.append('- Via survey: ' + ' '.join(ap['source_title'].split())[:360])
                        elif ap.get('match_source'):
                            lines.append('- Local match: ' + ap['match_source'])
                        refs = [x for x in (('arXiv:' + str(ap['arxiv_id'])) if ap.get('arxiv_id') else '', ap.get('pdf_url')) if x]
                        if refs:
                            lines.append('- Links: %s' % ' | '.join(refs))
                        if ap.get('abstract'):
                            src_val = str(ap.get('abstract_source') or '')
                            lbl_name = 'Platform summary' if src_val.startswith('platform-summary:') else 'Abstract'
                            src_lbl = (' (%s)' % src_val) if src_val else ''
                            lines.append('- %s%s: %s' % (lbl_name, src_lbl, ap['abstract']))
                        if ap.get('candidate_links'):
                            c_txt = '; '.join(
                                '%s [%s] %s (title_sim=%.2f)' % (c.get('paper_id') or '?', c.get('title') or '', c.get('url') or '', float(c.get('title_similarity') or 0.0))
                                for c in ap['candidate_links']
                            )
                            lines.append('- Unverified candidate links (verify identity before citing): %s' % c_txt)
                        if ap.get('read_command'):
                            lines.append('- Two-hop read: `%s`' % ap['read_command'])
            elif peer_note:
                lines.append('(%s)' % peer_note)
        if res.get('reading_requested'):
            excerpts = res.get('readings', [])
            lines.extend(['', '## 6. Reading notes (untrusted excerpts, check original sources)',
                          '- Reading coverage: %d requested | %d attempted | %d full texts | %d keyword-matched excerpts' %
                          (res['reading_requested'], len(excerpts),
                           sum(r['kind'].startswith('full') for r in excerpts),
                           sum(r['kind'] == 'full-text excerpt' for r in excerpts))])
            if res.get('reading_shortfall'):
                lines.append('- Reading shortfall: ' + ', '.join(res['reading_shortfall']))
            for item in sorted(excerpts, key=lambda e: -e.get('passage_score', 0)):
                lines.append('### [%s] %s (%s)' % (
                    item['paper_id'], item['kind'], item.get('source') or 'no source'))
                if item['kind'] == 'full-text excerpt' and item.get('passage'):
                    # Keep the chosen quote intact across Markdown, CLI and later local challenges.
                    section = ' '.join((item.get('section') or '').split())[:90]
                    offset = item.get('passage_start', -1)
                    location = section if section != 'Preamble' else ''
                    if offset >= 0:
                        location += (' · ' if location else '') + 'char %d' % offset
                    lines.append('- Selected passage: ' + ' '.join(item['passage'].split()))
                    if location:
                        lines.append('- Location: ' + location)
                if item.get('excerpt'):
                    lines.append('> ' + ' '.join(item['excerpt'].split()))
        lines.extend([
            '',
            'Next step: synthesize genuinely distinct candidate direction(s) as useful (no fixed count required), recording a safe --public-query and cheap entry_probe via:',
            '  python3 %s direction-add --root . --id <dir_id> --title "<title>" --priority 1 --status probing --public-query "<public english terms>" --entry-probe "<probe>" --exit-criteria "<when to pivot>"' % strat_tpl,
        ])
    else:
        lines.append(json.dumps(res, ensure_ascii=False, indent=2))
    lines.append('')
    lines.append('> ' + CONSTRUCTIVE_FOOTER)
    return '\n'.join(lines)


def main(argv=None, brief_formatter=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--root', default=argparse.SUPPRESS, help='Project root directory')
    common.add_argument('--base-url', default=argparse.SUPPRESS, help='InsightPro root URL')
    common.add_argument('--lang', choices=('en', 'zh'), default=argparse.SUPPRESS, help='Response language')
    common.add_argument('--timeout', type=int, default=argparse.SUPPRESS, help='HTTP timeout seconds')
    common.add_argument('--no-cache', action='store_true', default=argparse.SUPPRESS, help='Disable local snapshot cache')
    common.add_argument('--json', action='store_true', default=argparse.SUPPRESS, help='Emit raw JSON output')
    common.add_argument('--save', default=argparse.SUPPRESS, help='Optional file path to save output atomically')

    parser = argparse.ArgumentParser(description=__doc__, parents=[common], epilog=(
        'Local commands (subcommand first, no HTTP): challenge --candidate TEXT [--turn-dir DIR] '
        'compares a draft with local methods. borrow --candidate TEXT or borrow --ref ID '
        'looks for an authorized analogy. See challenge --help and borrow --help.'
        if brief_formatter else None))
    sub = parser.add_subparsers(dest='command')

    sub.add_parser('stats', parents=[common])

    p_doms = sub.add_parser('domains', parents=[common])
    p_doms.add_argument('--q', required=True)
    p_doms.add_argument('--limit', type=int, default=10)
    p_doms.add_argument('--no-evidence', action='store_true')

    p_dom = sub.add_parser('domain', parents=[common])
    p_dom.add_argument('domain_id')
    p_dom.add_argument('--limit', type=int, default=20)

    p_srch = sub.add_parser('search', parents=[common])
    p_srch.add_argument('query')
    p_srch.add_argument('--kind', choices=('insight', 'problem'))
    p_srch.add_argument('--domain', dest='unit')
    p_srch.add_argument('--fields')
    p_srch.add_argument('--mode', choices=('all', 'any'))
    p_srch.add_argument('--sort')
    p_srch.add_argument('--limit', type=int, default=15)

    p_sem = sub.add_parser('semantic', parents=[common])
    p_sem.add_argument('query')
    p_sem.add_argument('--kind', choices=('insight', 'problem'))
    p_sem.add_argument('--domain', dest='unit')
    p_sem.add_argument('--sort')
    p_sem.add_argument('--limit', type=int, default=12)

    p_col = sub.add_parser('collide', parents=[common])
    p_col.add_argument('--anomaly', required=True)
    p_col.add_argument('--exclude-domain', action='append', default=[])
    p_col.add_argument('--kind', choices=('insight', 'problem'))
    p_col.add_argument('--limit', type=int, default=10)

    p_ent = sub.add_parser('entry', parents=[common])
    p_ent.add_argument('entry_id')

    p_pap = sub.add_parser('paper', parents=[common])
    p_pap.add_argument('id_or_arxiv')

    p_paps = sub.add_parser('papers', parents=[common])
    p_paps.add_argument('paper_ids', nargs='+')

    survey = sub.add_parser('survey', parents=[common], help='Map a field using public queries. Save a reusable JSON reading list.')
    survey.add_argument('query', help='public subject only')
    survey.add_argument('--angle', action='append', default=[], help='additional public search, repeat up to three times')
    survey.add_argument('--per-angle', type=int, default=20)
    survey.add_argument('--focus', type=int, default=12)
    survey.add_argument('--paper-backend', choices=('auto', 'alphaxiv', 'arxiv'), default='auto')

    p_sct = sub.add_parser('scout', parents=[common], help='Lemvo Lens paper search with mechanism cards and optional Lemvo Peers comparisons')
    p_sct.add_argument('query')
    if brief_formatter is not None:
        p_sct.add_argument('--brief', action='store_true', help='Keep the complete --save file and show short design leads on stdout')
    p_sct.add_argument('--exclude-domain', action='append', default=[])
    p_sct.add_argument('--survey', help='use priority IDs from a local Lens survey instead of searching again')
    p_sct.add_argument('--read', type=int, default=0, help='extract passages from up to N priority papers (public IDs only)')
    p_sct.add_argument('--papers', type=int, default=None, help='explicit shortlist cap, including --read')
    p_sct.add_argument('--domains', type=int, default=4)
    p_sct.add_argument('--collisions', type=int, default=6)
    p_sct.add_argument('--enrich', type=int, default=None)
    p_sct.add_argument('--paper-backend', choices=('auto', 'alphaxiv', 'arxiv', 'none'), default='auto')
    p_sct.add_argument('--peers-venue', action='append', default=[])
    p_sct.add_argument('--peers', type=int, default=5)
    p_sct.add_argument('--peers-dir', default=None)
    p_sct.add_argument('--enrich-peers', type=int, default=2)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 64

    try:
        root_dir = getattr(args, 'root', '.') or '.'
        base_url = getattr(args, 'base_url', None)
        lang_val = getattr(args, 'lang', 'en') or 'en'
        timeout_val = getattr(args, 'timeout', DEFAULT_TIMEOUT)
        no_cache_val = bool(getattr(args, 'no_cache', False))
        json_out = bool(getattr(args, 'json', False))
        if args.command == 'survey':
            papers = _load_paper_search_module()
            if papers is None:
                raise InsightProError('Paper search unavailable.')
            try:
                terms = [args.query] + args.angle
                guard = _load_peer_catalog_module()
                if not guard or any(guard.inspect_public_query(q)['contaminated'] for q in terms):
                    raise ValueError('Survey requires public English terms. Remove project identifiers and private paths.')
                result = papers.survey(terms, args.per_angle, args.focus, args.paper_backend)
            except (OSError, RuntimeError, ValueError) as exc:
                raise InsightProError(str(exc))
            raw = json.dumps(result, ensure_ascii=False, indent=2)
            if getattr(args, 'save', None):
                _atomic_write(args.save, raw + '\n')
            print(raw if json_out else papers.survey_summary(result))
            return 0
        client = InsightProClient(
            base_url=base_url,
            root=root_dir,
            lang=lang_val,
            timeout=timeout_val,
            use_cache=not no_cache_val,
        )
        if args.command == 'stats':
            res = client.stats()
        elif args.command == 'domains':
            res = client.domains(args.q, limit=args.limit, evidence=(0 if args.no_evidence else 3))
        elif args.command == 'domain':
            res = client.domain_overview(args.domain_id, limit=args.limit)
        elif args.command == 'search':
            res = client.search(
                args.query, kind=args.kind, unit=args.unit, fields=args.fields,
                mode=args.mode, sort=args.sort, limit=args.limit,
            )
        elif args.command == 'semantic':
            res = client.semantic(args.query, kind=args.kind, unit=args.unit, sort=args.sort, limit=args.limit)
        elif args.command == 'collide':
            res = client.collide(
                args.anomaly, exclude_domains=args.exclude_domain, kind=args.kind, limit=args.limit,
            )
        elif args.command == 'entry':
            res = client.entry(args.entry_id)
        elif args.command == 'paper':
            res = client.paper(args.id_or_arxiv)
        elif args.command == 'papers':
            res = client.papers_batch(args.paper_ids)
        elif args.command == 'scout':
            if not 0 <= args.read <= 20 or (args.read and (not args.survey or args.paper_backend == 'none')):
                raise InsightProError('--read requires --survey, a paper backend and 1–20 papers.')
            options = {}
            if args.survey:
                guard = _load_peer_catalog_module()
                if not guard or guard.inspect_public_query(args.query)['contaminated']:
                    raise InsightProError('Use public English terms for a survey follow-up.')
                ps = _load_paper_search_module()
                if ps is None:
                    raise InsightProError('Paper search unavailable.')
                try:
                    if getattr(args, 'save', None) and Path(args.save).resolve() == Path(args.survey).resolve():
                        raise ValueError('choose a different destination for the scout report')
                    options['reading_list'] = ps.survey_selection(args.survey, args.papers, args.query, read=args.read)
                except (OSError, ValueError) as exc:
                    raise InsightProError('Cannot read survey: %s' % exc)
            res = client.scout(
                args.query,
                exclude_domains=args.exclude_domain,
                papers_limit=args.papers if args.papers is not None else 6,
                domains_limit=args.domains,
                collisions_limit=args.collisions,
                paper_backend=args.paper_backend,
                enrich_papers=args.enrich if args.enrich is not None else (6 if args.survey else 3),
                peers_venues=args.peers_venue or None,
                peers_limit=args.peers,
                peers_dir=args.peers_dir,
                enrich_peers=args.enrich_peers, **options
            )
            if args.read:
                res['reading_requested'] = args.read
                papers = options['reading_list']
                res['readings'] = ps.collect_passages(papers, args.query, args.read)
                shortfall = []
                if args.papers is not None and args.papers < args.read:
                    shortfall.append('explicit --papers cap %d' % args.papers)
                if len(papers) < min(args.read, args.papers if args.papers is not None else args.read):
                    shortfall.append('%d eligible survey papers' % len(papers))
                if len(res['readings']) < min(args.read, len(papers)):
                    shortfall.append('reading time budget reached')
                if shortfall:
                    res['reading_shortfall'] = shortfall
        else:
            parser.print_help()
            return 64
    except InsightProError as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 1

    if json_out:
        rendered = json.dumps(res, ensure_ascii=False, indent=2) + '\n'
    else:
        req_id = getattr(args, 'id_or_arxiv', None) if args.command == 'paper' else None
        rendered = _format_human(args.command, res, requested=req_id) + '\n'

    save_path = getattr(args, 'save', None)
    if save_path:
        _atomic_write(save_path, rendered)
        if json_out:
            print('SAVED=' + str(save_path), file=sys.stderr)
        else:
            print('SAVED=' + str(save_path))
    if getattr(args, 'brief', False) and not json_out:
        rendered = brief_formatter(rendered, args.query) + '\n'
    sys.stdout.write(rendered)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
