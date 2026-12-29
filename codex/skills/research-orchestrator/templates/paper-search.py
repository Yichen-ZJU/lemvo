#!/usr/bin/env python3
"""Constructive academic paper search and bounded section reader (stdlib-only, zero-key).

Backends (automatic fallback, proxy-resilient):
  1. alphaXiv public JSON/Markdown API (search v1 rich -> search v2 fast; overview/abs Markdown; similar papers)
  2. arXiv public Atom API + arXiv HTML fallback (parsed with stdlib XML/HTML parsers)

Designed for Lemvo mechanism borrowing (grounded-ideation / neighbor-to-method) in both
interactive and isolated/headless Bash environments. Strictly constructive: never used
as a novelty-veto or post-breakthrough rejection gate. Python 3.6+ compatible.
"""
import argparse
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


ATOM_NS = '{http://www.w3.org/2005/Atom}'
ARXIV_ID_RE = re.compile(
    r'(?:arxiv\s*:\s*)?((?:[a-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?)',
    re.I,
)
URL_ID_RE = re.compile(
    r'(?:alphaxiv\.org|arxiv\.org)/(?:abs|overview|pdf|html|src)/([^?#]+)',
    re.I,
)
CONSTRUCTIVE_FOOTER = (
    'Constructive use only: extract reusable mechanisms (inputs, operators, '
    'conditions) into literature/ and transfer_map; never use partial overlap '
    'to veto a research direction or gate validated breakthroughs.'
)


def normalize_paper_id(raw):
    """Normalize an arXiv/alphaXiv ID or URL into canonical paper_id (preserving optional vN)."""
    s = str(raw or '').strip()
    if not s:
        raise ValueError('Empty paper identifier')
    m_url = URL_ID_RE.search(s)
    if m_url:
        cand = m_url.group(1).strip('/')
    else:
        cand = s.split('?', 1)[0].split('#', 1)[0].strip().strip('/')
    cand = re.sub(r'\.(?:pdf|md|html?)$', '', cand, flags=re.I)
    m_id = ARXIV_ID_RE.search(cand)
    if m_id:
        return m_id.group(1)
    cleaned = cand.strip('/')
    if not cleaned:
        raise ValueError('Could not extract paper identifier from: %s' % raw)
    return cleaned


def bare_paper_id(paper_id):
    return re.sub(r'v\d+$', '', str(paper_id or '').strip(), flags=re.I)


def arxiv_identity(ref):
    """Exact paper identity for local citations, ignoring versions but not ID digits."""
    token = str(ref or '').strip()
    url = URL_ID_RE.search(token)
    if url:
        token = re.sub(r'\.pdf$', '', url.group(1).rstrip('/'), flags=re.I)
    match = ARXIV_ID_RE.fullmatch(token)
    return bare_paper_id(match.group(1)).casefold() if match else ''


def _has_proxy_env():
    for key in ('http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
        if os.environ.get(key, '').strip():
            return True
    return False


def _http_get(url, accept='*/*', timeout=15):
    headers = {'User-Agent': 'LemvoPaperSearch/1.0', 'Accept': accept}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        if not _has_proxy_env():
            raise
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req_direct = urllib.request.Request(url, headers=headers)
        with opener.open(req_direct, timeout=timeout) as resp:
            return resp.read().decode('utf-8', errors='replace')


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


def _extract_authors(item):
    raw = item.get('full_authors') or item.get('authors') or item.get('author_info') or []
    names = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and entry.strip():
                names.append(entry.strip())
            elif isinstance(entry, dict):
                n = (
                    entry.get('full_name')
                    or entry.get('display_name')
                    or entry.get('name')
                    or entry.get('username')
                )
                if isinstance(n, str) and n.strip():
                    names.append(n.strip())
    return names


def _parse_alphaxiv_rich_item(item):
    if not isinstance(item, dict):
        return None
    pid = (
        item.get('canonical_id')
        or item.get('universal_paper_id')
        or item.get('source_id')
        or item.get('paperId')
    )
    if not pid and isinstance(item.get('link'), str):
        try:
            pid = normalize_paper_id(item['link'])
        except ValueError:
            pid = None
    if not pid:
        return None
    pid = str(pid).strip()
    title = ' '.join(str(item.get('title') or '').split()) or 'Untitled'
    abstract = ' '.join(str(item.get('abstract') or item.get('snippet') or '').split())
    date = str(item.get('publication_date') or item.get('first_publication_date') or '')[:10]
    authors = _extract_authors(item)
    github_url = item.get('github_url') if isinstance(item.get('github_url'), str) else ''
    topics = [str(t) for t in (item.get('topics') or []) if str(t).strip()]
    cites = item.get('citations_count')
    summary_obj = item.get('paper_summary') if isinstance(item.get('paper_summary'), dict) else {}
    return {
        'paper_id': pid,
        'title': title,
        'abstract': abstract,
        'authors': authors,
        'date': date,
        'citations': cites if isinstance(cites, int) else None,
        'github_url': github_url.strip(),
        'topics': topics[:6],
        'summary_snippet': ' '.join(str(summary_obj.get('summary') or '').split()),
        'alphaxiv_url': 'https://www.alphaxiv.org/abs/' + pid,
        'arxiv_url': 'https://arxiv.org/abs/' + bare_paper_id(pid),
    }


def _parse_arxiv_atom(xml_content):
    root = ET.fromstring(xml_content)
    items = []
    for entry in root.findall(ATOM_NS + 'entry'):
        id_raw = (entry.findtext(ATOM_NS + 'id') or '').strip()
        try:
            pid = normalize_paper_id(id_raw)
        except ValueError:
            continue
        title = ' '.join((entry.findtext(ATOM_NS + 'title') or '').split()) or 'Untitled'
        abstract = ' '.join((entry.findtext(ATOM_NS + 'summary') or '').split())
        date = (entry.findtext(ATOM_NS + 'published') or '')[:10]
        authors = []
        for au in entry.findall(ATOM_NS + 'author'):
            name = (au.findtext(ATOM_NS + 'name') or '').strip()
            if name:
                authors.append(name)
        items.append({
            'paper_id': pid,
            'title': title,
            'abstract': abstract,
            'authors': authors,
            'date': date,
            'citations': None,
            'github_url': '',
            'topics': [],
            'summary_snippet': '',
            'alphaxiv_url': 'https://www.alphaxiv.org/abs/' + bare_paper_id(pid),
            'arxiv_url': 'https://arxiv.org/abs/' + pid,
        })
    return items


def search_papers(query, limit=5, backend='auto'):
    q = ' '.join(str(query or '').split())
    if not q:
        raise ValueError('Query must not be empty')
    limit = max(1, min(20, int(limit)))
    errors = []

    if backend in ('auto', 'alphaxiv'):
        url_v1 = 'https://api.alphaxiv.org/v1/search/paper?q=' + urllib.parse.quote_plus(q)
        try:
            payload = json.loads(_http_get(url_v1, accept='application/json'))
            if isinstance(payload, list):
                parsed = [x for x in (_parse_alphaxiv_rich_item(it) for it in payload) if x]
                if parsed:
                    return {'backend': 'alphaxiv-v1', 'query': q, 'results': parsed[:limit], 'errors': errors}
        except Exception as exc:
            errors.append('alphaxiv-v1: %s' % exc)

        url_v2 = (
            'https://api.alphaxiv.org/search/v2/paper/fast?q='
            + urllib.parse.quote_plus(q)
            + '&includePrivate=false'
        )
        try:
            payload = json.loads(_http_get(url_v2, accept='application/json'))
            if isinstance(payload, list):
                parsed = [x for x in (_parse_alphaxiv_rich_item(it) for it in payload) if x]
                if parsed:
                    return {'backend': 'alphaxiv-v2', 'query': q, 'results': parsed[:limit], 'errors': errors}
        except Exception as exc:
            errors.append('alphaxiv-v2: %s' % exc)

    if backend in ('auto', 'arxiv'):
        arxiv_q = urllib.parse.quote('all:%s' % q, safe='')
        url_ax = (
            'https://export.arxiv.org/api/query?search_query=%s&start=0&max_results=%d&sortBy=relevance'
            % (arxiv_q, limit)
        )
        try:
            xml_raw = _http_get(url_ax, accept='application/atom+xml,application/xml,text/xml')
            parsed = _parse_arxiv_atom(xml_raw)
            if parsed:
                return {'backend': 'arxiv-atom', 'query': q, 'results': parsed[:limit], 'errors': errors}
            errors.append('arxiv-atom: empty results')
        except Exception as exc:
            errors.append('arxiv-atom: %s' % exc)

    raise RuntimeError('All search backends failed or returned empty: ' + '; '.join(errors))


def similar_papers(paper_id_or_url, limit=5):
    pid = bare_paper_id(normalize_paper_id(paper_id_or_url))
    limit = max(1, min(20, int(limit)))
    url = 'https://api.alphaxiv.org/papers/v3/%s/similar-papers' % urllib.parse.quote(pid, safe='')
    payload = json.loads(_http_get(url, accept='application/json'))
    if not isinstance(payload, list) or not payload:
        raise RuntimeError('alphaXiv similar-papers returned no results for %s' % pid)
    parsed = [x for x in (_parse_alphaxiv_rich_item(it) for it in payload) if x]
    return {'backend': 'alphaxiv-similar', 'paper_id': pid, 'results': parsed[:limit], 'errors': []}


class _ArxivHtmlToMarkdown(HTMLParser):
    """Lightweight stdlib converter from arXiv HTML paper pages to clean Markdown."""

    def __init__(self):
        HTMLParser.__init__(self)
        self._skip_depth = 0
        self._parts = []
        self._heading_level = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ('script', 'style', 'nav', 'header', 'footer', 'svg', 'noscript'):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t in ('h1', 'h2', 'h3', 'h4'):
            self._heading_level = int(t[1])
            self._parts.append('\n\n' + ('#' * self._heading_level) + ' ')
        elif t in ('p', 'section', 'article', 'div'):
            self._parts.append('\n\n')
        elif t == 'li':
            self._parts.append('\n- ')
        elif t == 'br':
            self._parts.append('\n')

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ('script', 'style', 'nav', 'header', 'footer', 'svg', 'noscript'):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if t in ('h1', 'h2', 'h3', 'h4'):
            self._heading_level = 0
            self._parts.append('\n\n')
        elif t in ('p', 'section'):
            self._parts.append('\n')

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._heading_level:
            self._parts.append(' '.join(data.split()) + ' ')
        else:
            self._parts.append(data)

    def render(self):
        joined = ''.join(self._parts)
        lines = [ln.rstrip() for ln in joined.splitlines()]
        compact = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines))
        return compact.strip()


def _html_to_markdown(html_raw):
    parser = _ArxivHtmlToMarkdown()
    parser.feed(html_raw)
    parser.close()
    return parser.render()


def _render_alphaxiv_paper_json(payload, pid):
    if not isinstance(payload, dict):
        return ''
    title = ' '.join(str(payload.get('title') or '').split())
    abstract = str(payload.get('abstract') or '').strip()
    summary = payload.get('summary') if isinstance(payload.get('summary'), dict) else {}
    sections = ['# %s (%s)' % (title or pid, pid)]
    if abstract:
        sections.append('## Abstract\n' + abstract)
    for label, key in (
        ('Overview', 'summary'),
        ('Original Problem', 'original_problem'),
        ('Solution', 'solution'),
        ('Key Insights', 'key_insights'),
        ('Results', 'results'),
    ):
        val = summary.get(key)
        if isinstance(val, list):
            val = '\n'.join('- ' + str(x) for x in val if str(x).strip())
        if isinstance(val, str) and val.strip():
            sections.append('## %s\n%s' % (label, val.strip()))
    return '\n\n'.join(sections).strip()


def _fetch_overview(pid):
    errors = []
    bid = bare_paper_id(pid)
    for url in (
        'https://www.alphaxiv.org/overview/%s.md' % urllib.parse.quote(pid, safe=''),
        'https://www.alphaxiv.org/overview/%s.md' % urllib.parse.quote(bid, safe=''),
    ):
        try:
            body = _http_get(url, accept='text/markdown,text/plain,*/*').strip()
            if len(body) >= 40 and not body.lstrip().startswith('<!DOCTYPE'):
                return body, 'alphaxiv-overview-md', errors
        except Exception as exc:
            errors.append('overview-md(%s): %s' % (url, exc))
    return None, None, errors


def _fetch_full(pid):
    errors = []
    bid = bare_paper_id(pid)
    for url in (
        'https://www.alphaxiv.org/abs/%s.md' % urllib.parse.quote(pid, safe=''),
        'https://www.alphaxiv.org/abs/%s.md' % urllib.parse.quote(bid, safe=''),
    ):
        try:
            body = _http_get(url, accept='text/markdown,text/plain,*/*').strip()
            if len(body) >= 80 and not body.lstrip().startswith('<!DOCTYPE'):
                return body, 'alphaxiv-full-md', errors
        except Exception as exc:
            errors.append('abs-md(%s): %s' % (url, exc))

    for url in (
        'https://arxiv.org/html/%s' % urllib.parse.quote(pid, safe=''),
        'https://arxiv.org/html/%s' % urllib.parse.quote(bid, safe=''),
    ):
        try:
            html_raw = _http_get(url, accept='text/html,*/*')
            md = _html_to_markdown(html_raw)
            if len(md) >= 40 and '404 not found' not in md.lower()[:200]:
                return md, 'arxiv-html', errors
            errors.append('arxiv-html(%s): response too short or 404 (%d chars)' % (url, len(md)))
        except Exception as exc:
            errors.append('arxiv-html(%s): %s' % (url, exc))
    return None, None, errors


def _fetch_abstract(pid):
    errors = []
    bid = bare_paper_id(pid)
    try:
        url = 'https://api.alphaxiv.org/papers/v3/%s' % urllib.parse.quote(bid, safe='')
        payload = json.loads(_http_get(url, accept='application/json'))
        rendered = _render_alphaxiv_paper_json(payload, pid)
        if rendered:
            return rendered, 'alphaxiv-v3-meta', errors
    except Exception as exc:
        errors.append('alphaxiv-v3: %s' % exc)

    try:
        url = 'https://export.arxiv.org/api/query?id_list=' + urllib.parse.quote(bid, safe='')
        items = _parse_arxiv_atom(_http_get(url, accept='application/atom+xml,text/xml'))
        if items:
            it = items[0]
            md = '# %s (%s)\n\nAuthors: %s\n\n## Abstract\n%s' % (
                it['title'],
                it['paper_id'],
                ', '.join(it['authors'][:8]) or 'unknown',
                it['abstract'],
            )
            return md, 'arxiv-atom-abs', errors
    except Exception as exc:
        errors.append('arxiv-atom-abs: %s' % exc)
    return None, None, errors


def _split_markdown_sections(content):
    heading_re = re.compile(r'^(#{1,4})\s+(.+?)\s*$')
    sections = []
    cur_heading = 'Preamble'
    cur_lines = []
    for line in content.splitlines():
        m = heading_re.match(line)
        if m:
            if cur_lines or sections:
                sections.append((cur_heading, '\n'.join(cur_lines).strip()))
            cur_heading = m.group(2).strip()
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_lines or not sections:
        sections.append((cur_heading, '\n'.join(cur_lines).strip()))
    return sections


def _filter_by_section(content, pattern, max_chars, matched_headings=None):
    sections = _split_markdown_sections(content)
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)
    # Keep the descendants of selected sections, even if the parent has
    # no prose of its own. Do not duplicate nested matches or take siblings.
    found, selected_depth = [], None
    for heading, body in sections:
        match = re.match(r'^(#{1,4})\s+', body)
        depth = len(match[1]) if match else 0
        if selected_depth is not None and depth <= selected_depth:
            selected_depth = None
        if body and (selected_depth is not None or rx.search(heading)):
            found.append((heading, body))
            if selected_depth is None and depth:
                selected_depth = depth
    matched = [body for _, body in found]
    if matched_headings is not None:
        matched_headings.extend(h for h, _ in found)
    if not matched:
        headings = ['- ' + h for h, _ in sections if h and h != 'Preamble']
        outline = '\n'.join(headings[:40]) if headings else '(no markdown headings found)'
        msg = (
            "No sections matched pattern '%s'. Available headings:\n%s\n\n"
            'Re-run with `--section "<heading>"` or `--query "<keywords>"`.'
            % (pattern, outline)
        )
        return msg[:max_chars], False, len(content)
    joined = '\n\n'.join(matched)
    truncated = len(joined) > max_chars
    return joined[:max_chars], truncated, len(joined)


# Query filters are local. Keep short acronyms and split punctuation/underscores
# as word boundaries. Only unsegmented scripts need containment matching.
_CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]+')
_STOP = frozenset('a an and are as at be by for from in into is it of on or the to was were with'.split())


def _term(word):
    # Conservative English inflections, never arbitrary substring matches.
    if len(word) >= 5 and re.fullmatch('[a-z]+', word):
        if word.endswith('ies'):
            return word[:-3] + 'y'
        if word.endswith(('sses', 'ches', 'shes', 'xes', 'biases')):
            return word[:-2]
        if word.endswith('s') and not word.endswith(('ss', 'us', 'is', 'as')):
            word = word[:-1]
        if len(word) >= 7 and word.endswith('ing'):
            word = word[:-3]
        elif len(word) >= 6 and word.endswith('ed'):
            word = word[:-2]
    return word


def passage_terms(text):
    folded = str(text or '').casefold()
    terms = {_term(w) for w in re.findall(r'[^\W_]{2,}', _CJK.sub(' ', folded))}
    return (terms - _STOP) | set(_CJK.findall(folded))


def passage_overlap(text, terms):
    return (passage_terms(text) & terms) | {t for t in terms if _CJK.fullmatch(t) and t in text}


_REFERENCE = r'(?:references(?: cited)?|bibliography|works cited|literature cited|参考文献)'
_APPENDIX = r'(?:appendix|appendices|supplementary material|附录)'
_NUMBER = r'(?:\d+(?:\.\d+)*|[IVXLCDM]+)[.:]?[ \t]+'
# Keep raw offsets. Older one-line scout reports have explicit section markers.
_BOUNDARY = re.compile(
    r'(?im)(?:^| --- )\[Section: ([^]\n]+)\][ \t]*'
    r'|^[ \t]*(#{1,6})[ \t]+([^\n]+)'
    r'|^[ \t]*[*_]*((?:' + _NUMBER + r')?(?:' + _REFERENCE + r'|' + _APPENDIX +
    r'(?:[ \t:：][^\n]{0,90})?|abstract|摘要)|' + _NUMBER +
    r'[^\W\d_][\w \t&:/()\-–]{1,80})[*_:： \t\r]*$'
    r'|^[ \t]*\r?\n')
_BIB_ENTRY = re.compile(r'(?:^|(?<=[.?!])\s+|\n)[ \t]*(?:[-*] )?\[\d+\]\s+[A-Z]')
_CITATION = re.compile(r'\[\d+(?:[\s,–-]+\d+)*\]|\bet al\.|\(\d{4}[a-z]?\)')
_END = re.compile(r'(?:[.!?]["”’)]?(?=\s|$)|[。！？]["”’]?|$)')
_ABBREV = re.compile(r'(?:\b[A-Z]|\b(?:et al|[Ff]ig|[Ee]q|[Tt]ab|e\.g|i\.e))\.$')
_ABSTRACT = re.compile(r'\bAbstract(?:\s*[.:—–-]\s*|\s+(?=[A-Z]))|摘要[：:]')


def _reading_blocks(content):
    """Yield prose blocks, skipping bibliography subtrees until the next sibling or appendix."""
    heading, start, skip_depth = 'Preamble', 0, None
    for mark in _BOUNDARY.finditer(content):
        if skip_depth is None and start < mark.start():
            yield heading, start, content[start:mark.start()]
        start = mark.end()
        label = mark[1] or mark[3] or mark[4]
        if not label:
            continue
        heading = label.strip(' \t\r#*_')
        number = re.match(_NUMBER, heading, re.I)
        depth = len(mark[2]) if mark[2] else (1 + number[0].strip(' .:\t').count('.') if number else 6)
        name = re.sub('^' + _NUMBER, '', heading, flags=re.I).strip(' .:：*_')
        if skip_depth is not None and (depth <= skip_depth or re.match(_APPENDIX, name, re.I)):
            skip_depth = None
        if skip_depth is None and re.fullmatch(_REFERENCE + r'|authors?|affiliations?|keywords?', name, re.I):
            skip_depth = depth
    if skip_depth is None and start < len(content):
        yield heading, start, content[start:]


def _sentences(block):
    start = 0
    for end in _END.finditer(block):
        if _ABBREV.search(block[max(start, end.end() - 10):end.end()]) and end.end() < len(block):
            continue
        raw = block[start:end.end()]
        if raw.strip():
            yield start + len(raw) - len(raw.lstrip()), raw.strip()
        start = end.end()


def _short_window(raw, hits):
    # Keep a late match within the original sentence, even for unsegmented text.
    indices = [raw.find(t) for t in hits if _CJK.fullmatch(t)]
    for word in re.finditer(r'[^\W_]+', raw):
        if _term(word[0].casefold()) in hits:
            indices.append(word.start())
            break
    if not indices:
        return 0, ''
    anchor = min(indices)
    start = max(0, min(anchor - 80, len(raw) - 235))
    if start and ' ' in raw[start:anchor]:
        start = raw.index(' ', start, anchor) + 1
    stop = start + 235
    if stop < len(raw) and ' ' in raw[anchor:stop]:
        stop = raw.rindex(' ', anchor, stop)
    snippet = raw[start:stop]
    return start + len(snippet) - len(snippet.lstrip()), ' '.join(snippet.split())


def _ranked_passages(content, query, title):
    terms, title_terms = passage_terms(query), passage_terms(title)
    title_key = re.sub(r'\W+', '', title.casefold())
    title_length = len(re.findall(r'\w+', title))
    scored = []
    for heading, offset, block in _reading_blocks(content):
        # Flattened PDFs sometimes run the title and authors into the abstract.
        # Do not remove ordinary prose mentioning "Abstract" later in a paper.
        abstract = _ABSTRACT.search(block[:1800]) if heading == 'Preamble' else None
        if abstract:
            prefix = block[:abstract.start()].strip()
            front = re.sub(r'\W+', '', prefix.casefold())
            if not prefix or '@' in prefix or (title_key and front.startswith(title_key) and '. ' not in prefix):
                offset += abstract.end()
                block = block[abstract.end():]
        # Bibliographies can lose their heading. Keep preceding prose and its
        # inline citations, but omit clear runs of entries from both excerpts.
        entries = list(_BIB_ENTRY.finditer(block))
        if entries and (len(entries) >= 2 or re.search(r'\b(?:19|20)\d\d\b|arXiv:|doi:', block[entries[0].start():])):
            block = block[:entries[0].start()]
        best = None
        for pos, raw in _sentences(block):
            hits = passage_overlap(raw, terms)
            if not hits:
                continue
            sentence = ' '.join(raw.split())
            key = re.sub(r'\W+', '', sentence.casefold())
            names = re.findall(r'[^\W\d_]+', sentence)
            # A repeated title followed by an author or affiliation is front
            # matter. Keep sentences that begin with the same subject.
            if title_key and key.startswith(title_key):
                tail = re.findall(r'\w+', sentence)[title_length:]
                if not tail or tail[0][0].isupper() or tail[0].isdigit():
                    continue
            if (re.match(r'(?:authors?|affiliations?|keywords?|title)\s*:', sentence, re.I)
                    or (names and all(w[0].isupper() or w == 'and' for w in names))
                    or re.search(r'\S@\S', sentence)):
                continue
            words = passage_terms(sentence)
            if not _CJK.search(sentence) and len(words) < 2:
                continue
            # Prefer complete sentences adding detail beyond the title. Repeated
            # citations are a soft signal, not grounds to drop ordinary prose.
            novelty = len(words - title_terms) / max(1, len(words))
            score = len(hits) * (0.2 + 0.8 * novelty) / max(1, len(_CITATION.findall(sentence)))
            if not sentence.rstrip('"”’)').endswith(('.', '!', '?', '。', '！', '？')):
                score *= 0.6
            if len(sentence) > 235:
                # A partial sentence must still contain its own match. Prefer a
                # complete alternative over a window into a long run of text.
                delta, sentence = _short_window(raw, hits)
                pos += delta
                shown = passage_overlap(sentence, hits)
                if not shown:
                    continue
                score *= 0.25 * len(shown) / len(hits)
            if best is None or score > best[0]:
                best = score, pos, sentence
        if best:
            score, pos, sentence = best
            left = max(0, min(pos - 350, len(block) - 1100))
            scored.append((score, offset + pos, heading, sentence, block[left:left + 1100].strip()))
    return sorted(scored, key=lambda row: -row[0])


def _passage_info(scored):
    if not scored:
        return dict(passage='', section='', passage_score=0.0, passage_start=-1)
    score, pos, heading, sentence, _ = scored[0]
    return dict(passage=sentence, section=heading, passage_score=score, passage_start=pos)


def select_passage(content, query, title=''):
    """Select one literal short passage, also usable on legacy flattened reading notes."""
    return _passage_info(_ranked_passages(content, query, title))


def _filter_by_query(content, query, max_chars, matches=None, selection=None, title=''):
    if not str(query or '').strip():
        return content[:max_chars], len(content) > max_chars, len(content)
    scored = _ranked_passages(content, query, title)
    if selection is not None:
        selection.update(_passage_info(scored))
    if not scored:
        headings = ['- ' + h for h, _ in _split_markdown_sections(content) if h and h != 'Preamble']
        outline = '\n'.join(headings[:25]) if headings else '(none)'
        head_budget = max(300, max_chars - len(outline) - 200)
        msg = (
            "No passages matched keywords '%s'.\nAvailable headings:\n%s\n\nHead excerpt:\n%s"
            % (query, outline, content[:head_budget])
        )
        return msg[:max_chars], len(content) > max_chars, len(content)

    chosen, used = [], 0
    for _, pos, heading, sentence, chunk in scored:
        prefix = '[Section: %s]\n' % heading[:120]
        if not chosen and len(prefix) + len(chunk) > max_chars:
            chunk = sentence
        block = prefix + chunk
        need = len(block) + (7 if chosen else 0)
        if used + need > max_chars:
            continue
        chosen.append((pos, block))
        if matches is not None:
            matches.append(pos)
        used += need
    rendered = '\n\n---\n\n'.join(block for _, block in sorted(chosen))
    return rendered, len(chosen) < len(scored) or len(rendered) < len(content), len(content)


def read_paper(paper_id_or_url, mode='auto', section=None, query=None, max_chars=8000, title=''):
    pid = normalize_paper_id(paper_id_or_url)
    max_chars = max(500, min(32000, int(max_chars)))
    resolved_mode = mode
    if mode == 'auto':
        resolved_mode = 'full' if (section or query) else 'overview'

    attempts = {
        'overview': (_fetch_overview, _fetch_full, _fetch_abstract),
        'full': (_fetch_full, _fetch_overview, _fetch_abstract),
        'abstract': (_fetch_abstract,),
    }[resolved_mode]

    content = None
    source = None
    errors = []
    for fetcher in attempts:
        body, src, errs = fetcher(pid)
        errors.extend(errs)
        if body:
            content = body
            source = src
            break
    if not content:
        raise RuntimeError('Failed to fetch paper %s: %s' % (pid, '; '.join(errors)))

    headings, matches, selection = [], [], {}
    if section:
        excerpt, truncated, full_chars = _filter_by_section(content, section, max_chars, headings)
    elif query:
        excerpt, truncated, full_chars = _filter_by_query(content, query, max_chars, matches, selection, title)
    else:
        full_chars = len(content)
        truncated = full_chars > max_chars
        excerpt = content[:max_chars]

    return {
        'paper_id': pid,
        'source': source,
        'mode_requested': mode,
        **selection,
        'query_match': bool(matches) if query and not section else None,
        'section_heading': headings[0] if headings and source in ('arxiv-html', 'alphaxiv-full-md') else '',
        'total_chars': full_chars,
        'truncated': truncated,
        'alphaxiv_url': 'https://www.alphaxiv.org/abs/' + bare_paper_id(pid),
        'arxiv_url': 'https://arxiv.org/abs/' + pid,
        'content': excerpt,
        'errors': errors,
    }


def format_search_markdown(data, heading_label='Paper Search Results'):
    header_ref = data.get('query') or data.get('paper_id') or ''
    lines = ['## %s (%s; backend=%s)' % (heading_label, header_ref, data.get('backend', 'unknown')), '']
    for idx, r in enumerate(data.get('results') or [], 1):
        authors = r.get('authors') or []
        author_str = ', '.join(authors[:4]) + (' et al.' if len(authors) > 4 else '')
        meta = [x for x in (r.get('date'), author_str or 'authors unknown',
                            ('cites=%d' % r['citations']) if isinstance(r.get('citations'), int) else '') if x]
        lines.append('### %d. [%s] %s' % (idx, r['paper_id'], r['title']))
        lines.append('- Meta: ' + ' | '.join(meta))
        lines.append('- URLs: %s | %s' % (r['alphaxiv_url'], r['arxiv_url']))
        if r.get('github_url'):
            lines.append('- Code: ' + r['github_url'])
        if r.get('topics'):
            lines.append('- Topics: ' + ', '.join(r['topics']))
        ab = r.get('abstract') or r.get('summary_snippet') or ''
        if ab:
            if len(ab) > 450:
                ab = ab[:447].rstrip() + '...'
            lines.append('- Abstract: ' + ab)
        lines.append('')
    lines.append('> ' + CONSTRUCTIVE_FOOTER)
    return '\n'.join(lines).strip() + '\n'


def format_read_markdown(data):
    lines = [
        '<!-- paper_id=%s source=%s total_chars=%d truncated=%s -->' % (
            data['paper_id'], data['source'], data['total_chars'], str(data['truncated']).lower(),
        ),
        'Source: %s | %s (fetched via %s, %d/%d chars)' % (
            data['alphaxiv_url'], data['arxiv_url'], data['source'], len(data['content']), data['total_chars'],
        ),
        '',
        data['content'],
    ]
    if data.get('section_heading'):
        heading = ' '.join(data['section_heading'].split()).replace('--', ' ')[:120]
        lines.insert(2, '<!-- section_heading=%s -->' % heading)
    if data['truncated']:
        lines.extend([
            '',
            '> [Truncated from %d chars. To inspect specific mechanisms cleanly, re-run with '
            '`--section "Method|Loss|Algorithm"` or `--query "<keywords>"`.]' % data['total_chars'],
        ])
    lines.extend(['', '> ' + CONSTRUCTIVE_FOOTER])
    return '\n'.join(lines).strip() + '\n'


def survey(queries, per_angle=20, focus=12, backend='auto'):
    """Search only caller-supplied public angles. No project, model, or method-card lookup."""
    angles, problems, hits, buckets = [], [], {}, []
    for query in queries:
        plain = ' '.join(query.split())
        if plain and plain.casefold() not in {q.casefold() for q in angles}:
            angles.append(plain)
    if not 1 <= len(angles) <= 4 or not 1 <= per_angle <= 20 or not 1 <= focus <= 20:
        raise ValueError('Use 1–4 different public queries, 1–20 results per query and 1–20 focus papers.')
    for k, query in enumerate(angles):
        try:
            result = search_papers(query, limit=per_angle, backend=backend)
        except (ValueError, RuntimeError, OSError, http.client.HTTPException) as exc:
            problems.append({'angle': k, 'error': type(exc).__name__})
            continue
        bucket = []
        for raw in result.get('results', [])[:per_angle]:
            if not isinstance(raw, dict):
                continue
            match = ARXIV_ID_RE.fullmatch(str(raw.get('paper_id') or '').strip())
            if not match:
                continue
            pid = match.group(1)
            key = bare_paper_id(pid).casefold()
            row = hits.setdefault(key, {'paper_id': pid, 'angles': []})
            if k not in row['angles']:
                row['angles'].append(k)
                bucket.append(key)
            for name, cap in (('title', 360), ('date', 16), ('abstract', 4000)):
                v = raw.get(name) or (raw.get('summary_snippet') if name == 'abstract' else '')
                if v and not row.get(name):
                    row[name] = ' '.join(str(v).split())[:cap]
        buckets.append(bucket)
    if not hits:
        raise RuntimeError('No usable papers. Keep any previous survey and proceed with available material.')
    # Interleave independently ranked lists. Keep distinct IDs even when titles
    # coincide but prefer unseen titles on the short reading list.
    ranked, repeats, seen, titles = [], [], set(), set()
    for rank in range(per_angle):
        for bucket in buckets:
            if rank >= len(bucket) or bucket[rank] in seen:
                continue
            key = bucket[rank]
            seen.add(key)
            title = re.sub(r'\W+', '', hits[key].get('title', '').casefold())
            (repeats if title and title in titles else ranked).append(hits[key])
            titles.add(title)
    return dict(schema='lemvo-survey-v1', queries=angles, errors=problems,
                papers=ranked + repeats, focus=[r['paper_id'] for r in ranked[:focus]])


def survey_selection(path, limit=None, query='', read=0):
    """The survey file supplies IDs and bibliographic data only, never URLs or query strings."""
    file = Path(path)
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 2**21:
        raise ValueError('invalid survey file')
    doc = json.loads(file.read_text(encoding='utf8'))
    if not isinstance(doc, dict) or doc.get('schema') != 'lemvo-survey-v1':
        raise ValueError('expected a Lens survey JSON file')
    papers, focus = doc.get('papers'), doc.get('focus')
    if not isinstance(papers, list) or not isinstance(focus, list) or len(papers) > 80:
        raise ValueError('invalid paper list')
    wanted = limit if limit is not None else max(len(focus), read)
    if not 1 <= wanted <= 20 or not 0 <= read <= 20:
        raise ValueError('choose 1–20 papers from the survey')
    priority = {pid: i for i, pid in enumerate(focus) if isinstance(pid, str)}
    candidates = []
    for raw in papers:
        if not isinstance(raw, dict):
            continue
        pid = raw.get('paper_id')
        if not isinstance(pid, str) or not ARXIV_ID_RE.fullmatch(pid):
            continue
        if limit is None and read <= len(focus) and pid not in priority:
            continue
        row = {k: ' '.join(str(raw.get(k) or '').split())[:cap]
               for k, cap in (('title', 360), ('date', 16), ('abstract', 4000))}
        row.update(paper_id=pid, arxiv_url='https://arxiv.org/abs/' + pid)
        candidates.append(row)

    # Rank all eligible candidates before taking the cap. An implicit list
    # grows from the focus tier only if the requested read needs more papers.
    terms = passage_terms(query)
    def relevance(row):
        title = passage_overlap(row['title'], terms)
        abstract = passage_overlap(row['abstract'], terms)
        pid = row['paper_id']
        return (limit is None and pid in priority, len(title | abstract), len(title),
                -priority.get(pid, len(focus)) if limit is None else 0)

    chosen, seen = [], set()
    for row in sorted(candidates, key=relevance, reverse=True):
        key = bare_paper_id(row['paper_id']).casefold()
        if key in seen:
            continue
        seen.add(key)
        chosen.append(row)
        if len(chosen) == wanted:
            break
    if not chosen:
        raise ValueError('no eligible papers')
    return chosen


def survey_summary(result):
    lines = ['Lemvo Lens · field map, untrusted bibliographic leads only. '
             '%d unique IDs, %d priority reads. No full text read yet.' %
             (len(result['papers']), len(result['focus']))]
    for i, q in enumerate(result['queries']):
        n = sum(i in row['angles'] for row in result['papers'])
        lines.append('%d. %s (%d)' % (i+1, q[:120], n))
    for row in result['papers']:
        if row['paper_id'] in result['focus']:
            lines.append('[%s] %s' % (row['paper_id'], row.get('title', '')[:110]))
    if result['errors']:
        lines.append('Some searches were unavailable. Missing leads carry no scientific verdict.')
    return '\n'.join(lines)


def collect_passages(papers, query, count):
    """Explicit, bounded second read. Local query filtering; send only the public paper ID."""
    import time
    start = time.monotonic()
    records = []
    for row in papers[:count]:
        if time.monotonic() - start > 90:
            break
        pid = row['paper_id']
        try:
            doc = read_paper(pid, mode='full', query=query, max_chars=2500, title=row.get('title') or '')
            source = doc.get('source')
            kind = ('full-text excerpt' if source in ('alphaxiv-full-md', 'arxiv-html')
                    else 'overview' if source == 'alphaxiv-overview-md' else 'abstract or metadata')
            if kind == 'full-text excerpt' and not doc.get('query_match'):
                kind = 'full text, no passage match'
            info = _passage_info([])
            if doc.get('query_match'):
                info.update({k: doc[k] for k in info if k in doc})
            records.append(dict(paper_id=pid, source=source, kind=kind,
                                excerpt=doc['content'][:2500] if doc.get('query_match') else '', **info))
        except (OSError, ValueError, RuntimeError, http.client.HTTPException):
            records.append(dict(paper_id=pid, kind='unavailable', excerpt='', **_passage_info([])))
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')

    p_search = sub.add_parser('search', help='Search arXiv/alphaXiv papers by query')
    p_search.add_argument('query', help='Search keywords or bottleneck description')
    p_search.add_argument('--limit', type=int, default=5)
    p_search.add_argument('--backend', choices=('auto', 'alphaxiv', 'arxiv'), default='auto')
    p_search.add_argument('--json', action='store_true')
    p_search.add_argument('--save', help='Optional file path to save output atomically (e.g. literature/search.md)')

    p_read = sub.add_parser('read', help='Read overview, full sections, or abstract of a paper')
    p_read.add_argument('paper', help='arXiv ID, alphaXiv URL, or arXiv URL')
    p_read.add_argument('--mode', choices=('auto', 'overview', 'full', 'abstract'), default='auto')
    p_read.add_argument('--section', help='Case-insensitive regex matching markdown section headings')
    p_read.add_argument('--query', help='Keywords to extract most relevant passages from full text')
    p_read.add_argument('--max-chars', type=int, default=8000)
    p_read.add_argument('--json', action='store_true')
    p_read.add_argument('--save', help='Optional file path to save output atomically (e.g. literature/2609.16567.md)')

    p_sim = sub.add_parser('similar', help='Find similar mechanism papers via alphaXiv')
    p_sim.add_argument('paper', help='arXiv ID or URL')
    p_sim.add_argument('--limit', type=int, default=5)
    p_sim.add_argument('--json', action='store_true')
    p_sim.add_argument('--save', help='Optional file path to save output atomically')

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 64

    try:
        if args.command == 'search':
            res = search_papers(args.query, limit=args.limit, backend=args.backend)
            rendered = json.dumps(res, ensure_ascii=False, indent=2) + '\n' if args.json else format_search_markdown(res)
        elif args.command == 'read':
            res = read_paper(args.paper, mode=args.mode, section=args.section,
                             query=args.query, max_chars=args.max_chars)
            rendered = json.dumps(res, ensure_ascii=False, indent=2) + '\n' if args.json else format_read_markdown(res)
        elif args.command == 'similar':
            res = similar_papers(args.paper, limit=args.limit)
            rendered = (json.dumps(res, ensure_ascii=False, indent=2) + '\n' if args.json
                        else format_search_markdown(res, heading_label='Similar Mechanism Papers'))
        else:
            parser.print_help()
            return 64
    except Exception as exc:
        print('paper-search error: %s' % exc, file=sys.stderr)
        return 1

    if getattr(args, 'save', None):
        _atomic_write_text(args.save, rendered)
        print('SAVED=' + str(args.save))
    sys.stdout.write(rendered)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
