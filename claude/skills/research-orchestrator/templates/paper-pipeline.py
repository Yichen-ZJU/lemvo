#!/usr/bin/env python3
"""Lemvo 3.8.2 Paper Pipeline — venues, official TeX templates, deterministic tables,
manuscript auditing, safe local compilation, and structured review ingestion.

Python 3.6+, standard library only. Never submits manuscripts automatically,
never executes shell-escape in LaTeX, never invents venue deadlines from prior
editions, and never treats acceptance probability as an optimization gate.
"""
import argparse
import calendar
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

if __name__ == '__main__':
    sys.dont_write_bytecode = True
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as lc


OFFICIAL_VENUES = (
    {
        'venue': 'ICML',
        'domains': ('ml', 'ai', 'vision', 'nlp', 'multimodal', 'theory', 'general'),
        'contribution_types': ('method', 'empirical_finding', 'dataset', 'benchmark', 'theory', 'system'),
        'dates_url': 'https://icml.cc/Conferences/{year}/Dates',
        'cfp_url': 'https://icml.cc/Conferences/{year}/CallForPapers',
        'style_url_hint': 'https://media.icml.cc/Conferences/ICML{year}/styles/icml{year}.zip',
        'allowed_hosts': ('icml.cc', 'media.icml.cc'),
    },
    {
        'venue': 'NeurIPS',
        'domains': ('ml', 'ai', 'vision', 'nlp', 'multimodal', 'theory', 'general'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding', 'theory', 'system'),
        'dates_url': 'https://neurips.cc/Conferences/{year}/Dates',
        'cfp_url': 'https://neurips.cc/Conferences/{year}/CallForPapers',
        'style_url_hint': 'https://media.neurips.cc/Conferences/NeurIPS{year}/Styles/neurips_{year}.zip',
        'allowed_hosts': ('neurips.cc', 'media.neurips.cc'),
    },
    {
        'venue': 'ICLR',
        'domains': ('ml', 'ai', 'vision', 'nlp', 'multimodal', 'theory', 'general'),
        'contribution_types': ('method', 'empirical_finding', 'dataset', 'benchmark', 'theory'),
        'dates_url': 'https://iclr.cc/Conferences/{year}/Dates',
        'cfp_url': 'https://iclr.cc/Conferences/{year}/CallForPapers',
        'style_url_hint': '',
        'allowed_hosts': ('iclr.cc', 'github.com'),
    },
    {
        'venue': 'CVPR',
        'domains': ('vision', 'multimodal', 'ai'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding', 'system'),
        'dates_url': 'https://cvpr.thecvf.com/Conferences/{year}/Dates',
        'cfp_url': 'https://cvpr.thecvf.com/Conferences/{year}/CallForPapers',
        'style_url_hint': '',
        'allowed_hosts': ('cvpr.thecvf.com', 'media.eventhosts.cc', 'github.com'),
    },
    {
        'venue': 'ICCV',
        'domains': ('vision', 'multimodal', 'ai'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding'),
        'dates_url': 'https://iccv.thecvf.com/Conferences/{year}/Dates',
        'cfp_url': 'https://iccv.thecvf.com/Conferences/{year}/CallForPapers',
        'style_url_hint': '',
        'allowed_hosts': ('iccv.thecvf.com', 'github.com'),
    },
    {
        'venue': 'ACL',
        'domains': ('nlp', 'ai', 'multimodal'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding', 'system'),
        'dates_url': 'https://{year}.aclweb.org/calls/main_conference_papers/',
        'cfp_url': 'https://{year}.aclweb.org/calls/main_conference_papers/',
        'style_url_hint': '',
        'allowed_hosts': ('aclweb.org', 'github.com'),
    },
    {
        'venue': 'EMNLP',
        'domains': ('nlp', 'ai', 'multimodal'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding', 'system'),
        'dates_url': 'https://{year}.emnlp.org/calls/main_conference_papers/',
        'cfp_url': 'https://{year}.emnlp.org/calls/main_conference_papers/',
        'style_url_hint': '',
        'allowed_hosts': ('emnlp.org', 'aclweb.org', 'github.com'),
    },
    {
        'venue': 'AAAI',
        'domains': ('ai', 'ml', 'nlp', 'vision', 'multimodal'),
        'contribution_types': ('method', 'dataset', 'benchmark', 'empirical_finding', 'system'),
        'dates_url': 'https://aaai.org/conference/aaai/aaai-{yy}/',
        'cfp_url': 'https://aaai.org/conference/aaai/aaai-{yy}/',
        'style_url_hint': '',
        'allowed_hosts': ('aaai.org',),
    },
    {
        'venue': 'COLM',
        'domains': ('ml', 'nlp', 'ai', 'multimodal'),
        'contribution_types': ('method', 'empirical_finding', 'dataset', 'benchmark', 'system'),
        'dates_url': 'https://colmweb.org/cfp.html',
        'cfp_url': 'https://colmweb.org/cfp.html',
        'style_url_hint': '',
        'allowed_hosts': ('colmweb.org', 'github.com'),
    },
    {
        'venue': 'OSDI',
        'domains': ('systems', 'ml-systems'),
        'contribution_types': ('system', 'empirical_finding', 'benchmark'),
        'dates_url': 'https://www.usenix.org/conference/osdi{yy}/call-for-papers',
        'cfp_url': 'https://www.usenix.org/conference/osdi{yy}/call-for-papers',
        'style_url_hint': '',
        'allowed_hosts': ('www.usenix.org', 'usenix.org'),
    },
    {
        'venue': 'ASPLOS',
        'domains': ('systems', 'architecture', 'ml-systems'),
        'contribution_types': ('system', 'method', 'benchmark', 'empirical_finding'),
        'dates_url': 'https://www.asplos-conference.org/asplos{year}/call-for-papers/',
        'cfp_url': 'https://www.asplos-conference.org/asplos{year}/call-for-papers/',
        'style_url_hint': '',
        'allowed_hosts': ('www.asplos-conference.org', 'asplos-conference.org'),
    },
)

VENUES_CACHE = '.lemvo-venues.json'
REVIEW_HISTORY = '.lemvo-review-history.json'
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_UNPACK_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_FILES = 400

_MONTHS = {
    'jan': 1, 'january': 1, 'feb': 2, 'february': 2, 'mar': 3, 'march': 3,
    'apr': 4, 'april': 4, 'may': 5, 'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
    'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
    'oct': 10, 'october': 10, 'nov': 11, 'november': 11, 'dec': 12, 'december': 12,
}


def _now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _safe_local(path_str, root=None):
    base = Path(root or '.').resolve()
    p = (base / str(path_str)).resolve()
    p.relative_to(base)
    return p


def _host_allowed(url, allowed_hosts=None):
    parsed = urllib.parse.urlparse(str(url or '').strip())
    if parsed.scheme not in ('https', 'http') or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if not allowed_hosts:
        all_h = set()
        for v in OFFICIAL_VENUES:
            for h in v.get('allowed_hosts') or ():
                all_h.add(h.lower())
        allowed_hosts = tuple(all_h)
    for h in allowed_hosts:
        h = h.lower()
        if host == h or host.endswith('.' + h):
            return True
    return False


def _strip_html(raw_html):
    txt = re.sub(r'<(?:script|style)[^>]*>.*?</(?:script|style)>', ' ', str(raw_html or ''), flags=re.S | re.I)
    txt = re.sub(r'<[^>]+>', ' ', txt)
    txt = re.sub(r'&nbsp;|&#160;', ' ', txt)
    txt = re.sub(r'\s+', ' ', txt)
    return txt.strip()


def _parse_deadline_dt(text, default_year=None, default_tz='AoE'):
    """Parse an explicit date with optional HH:MM[:SS] and timezone into (iso_date, utc_epoch, tz_label).

    Never invents dates. Respects explicit UTC/GMT/AoE/numeric offsets and explicit clock times.
    """
    s = str(text or '').strip()
    if not s:
        return None, None, None
    match_end = 0
    m_iso = re.search(r'\b(20\d{2})-(\d{2})-(\d{2})\b', s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        match_end = m_iso.end()
    else:
        m_mdy = re.search(
            r'\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|'
            r'Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
            r'\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d{2}))?\b',
            s, re.I,
        )
        m_dmy = None if m_mdy else re.search(
            r'\b(\d{1,2})(?:st|nd|rd|th)?\s+'
            r'(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|'
            r'Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
            r'\.?(?:,?\s*(20\d{2}))?\b',
            s, re.I,
        )
        if m_mdy:
            mo = _MONTHS[m_mdy.group(1).lower()]
            d = int(m_mdy.group(2))
            y = int(m_mdy.group(3)) if m_mdy.group(3) else None
            match_end = m_mdy.end()
        elif m_dmy:
            d = int(m_dmy.group(1))
            mo = _MONTHS[m_dmy.group(2).lower()]
            y = int(m_dmy.group(3)) if m_dmy.group(3) else None
            match_end = m_dmy.end()
        else:
            return None, None, None
    if not y:
        # Refuse to invent a year unless an explicit year was matched on the page/date.
        if default_year is None:
            return None, None, None
        y = int(default_year)
    tail = s[match_end:match_end + 48]
    hh, mm, ss = 23, 59, 59
    m_tm = re.search(r'(?:^|[\s,T@])(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*(AM|PM))?\b', tail, re.I)
    if m_tm:
        hh = int(m_tm.group(1))
        mm = int(m_tm.group(2))
        ss = int(m_tm.group(3) or 0)
        ampm = (m_tm.group(4) or '').upper()
        if ampm == 'PM' and 1 <= hh < 12:
            hh += 12
        elif ampm == 'AM' and hh == 12:
            hh = 0
    tz_label = None
    tz_info = None
    m_off = re.search(r'\b(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b', tail, re.I)
    if m_off:
        sign = 1 if m_off.group(1) == '+' else -1
        oh, om = int(m_off.group(2)), int(m_off.group(3) or 0)
        tz_info = datetime.timezone(datetime.timedelta(hours=sign * oh, minutes=sign * om))
        tz_label = 'AoE' if (sign == -1 and oh == 12 and om == 0) else ('UTC%s%02d:%02d' % (m_off.group(1), oh, om))
    elif re.search(r'\b(?:AoE|Anywhere\s+on\s+Earth)\b', tail, re.I):
        tz_info = datetime.timezone(datetime.timedelta(hours=-12))
        tz_label = 'AoE'
    elif re.search(r'\b(?:UTC|GMT)\b|(?:\d{2}:\d{2}(?::\d{2})?Z\b)', tail, re.I):
        tz_info = datetime.timezone.utc
        tz_label = 'UTC'
    else:
        if str(default_tz or '').upper() == 'UTC':
            tz_info = datetime.timezone.utc
            tz_label = 'UTC'
        else:
            tz_info = datetime.timezone(datetime.timedelta(hours=-12))
            tz_label = 'AoE'
    try:
        dt = datetime.datetime(y, mo, d, hh, mm, ss, tzinfo=tz_info)
        return '%04d-%02d-%02d' % (y, mo, d), int(dt.timestamp()), tz_label
    except ValueError:
        return None, None, None


def _parse_date_to_utc_epoch(text, default_year=None):
    """Parse an explicit month-day-year or ISO date into (iso_date_str, utc_epoch)."""
    iso_d, ep, _ = _parse_deadline_dt(text, default_year=default_year)
    return iso_d, ep


def _current_venue_status(confirmed, abstract, full, now):
    deadlines = [t for t in (abstract, full) if isinstance(t, (int, float)) and not isinstance(t, bool)]
    if not confirmed or not deadlines:
        return 'unknown'
    return 'closed' if min(deadlines) < now else 'open'


def parse_venue_page(venue, year, html_text, source_url='', now_epoch=None):
    """Extract deadlines, page limits, anonymity, AI policy, and official TeX archive URL."""
    now_ep = time.time() if now_epoch is None else float(now_epoch)
    plain = _strip_html(html_text)
    has_edition_year = bool(re.search(r'\b' + re.escape(str(year)) + r'\b', plain))
    page_tz = 'AoE' if re.search(r'\b(?:AoE|Anywhere on Earth|UTC-12)\b', plain, re.I) else (
        'UTC' if re.search(r'\bUTC\b', plain) else 'unknown'
    )
    default_tz = 'UTC' if page_tz == 'UTC' else 'AoE'

    def _find_deadline(patterns, exclude_prefix_re=None):
        if not has_edition_year:
            return 'unknown', None, None
        for pat in patterns:
            for m in re.finditer(pat, plain, re.I):
                if exclude_prefix_re:
                    pre = plain[max(0, m.start() - 28):m.start()]
                    if re.search(exclude_prefix_re, pre, re.I):
                        continue
                fwd = plain[m.end():min(len(plain), m.end() + 90)]
                iso_d, ep, tz_l = _parse_deadline_dt(fwd, default_year=None, default_tz=default_tz)
                if iso_d is None and has_edition_year:
                    iso_d, ep, tz_l = _parse_deadline_dt(fwd, default_year=year, default_tz=default_tz)
                if iso_d is None:
                    bwd = plain[max(0, m.start() - 40):m.start()]
                    iso_d, ep, tz_l = _parse_deadline_dt(bwd, default_year=None, default_tz=default_tz)
                    if iso_d is None and has_edition_year:
                        iso_d, ep, tz_l = _parse_deadline_dt(bwd, default_year=year, default_tz=default_tz)
                if iso_d:
                    return iso_d, ep, tz_l
        return 'unknown', None, None

    abs_date, abs_ep, abs_tz = _find_deadline((
        r'abstract\s+(?:submission|registration)\s*(?:deadline)?',
        r'mandatory\s+abstract\s+deadline',
    ))
    full_date, full_ep, full_tz = _find_deadline(
        (
            r'(?:full\s+)?paper\s+submission\s*(?:deadline)?',
            r'\bsubmission\s+deadline',
        ),
        exclude_prefix_re=r'\b(?:abstract|registration|supplementary|rebuttal|camera[- ]ready)\s+$',
    )
    supp_date, _, _ = _find_deadline((
        r'supplementary\s+material\s*(?:submission\s*)?(?:deadline)?',
    ))
    tz = full_tz or abs_tz or page_tz
    page_lim = 'unknown'
    m_pg = re.search(r'\b(\d{1,2})\s*(?:-|\s)?pages?\b(?:\s*(?:main|excluding|limit|maximum|body))?', plain, re.I)
    if m_pg:
        page_lim = int(m_pg.group(1))
    anonymous = bool(re.search(r'\b(?:double[- ]blind|anonymiz|anonymous\s+submission)\b', plain, re.I))
    ai_policy = bool(re.search(r'\b(?:AI|LLM|large language model)\b.{0,80}\b(?:disclos|policy|usage|use|declar)', plain, re.I))
    style_url = ''
    raw_html_str = str(html_text or '')
    archive_candidates = []
    for m_href in re.finditer(r'href\s*=\s*["\']([^"\']+\.(?:zip|tar\.gz|tgz))["\']', raw_html_str, re.I):
        href = m_href.group(1).strip()
        resolved = urllib.parse.urljoin(source_url, href) if source_url else href
        if resolved.startswith(('http://', 'https://')):
            archive_candidates.append(resolved)
    for m_zip in re.finditer(r'https?://[^\s"\'<>]+\.(?:zip|tar\.gz|tgz)', raw_html_str, re.I):
        archive_candidates.append(m_zip.group(0))
    for cand in archive_candidates:
        if re.search(r'style|template|latex|kit|author|' + re.escape(venue.lower()), cand, re.I):
            style_url = cand
            break

    status = _current_venue_status(has_edition_year, abs_ep, full_ep, now_ep)

    return {
        'venue': venue,
        'year': int(year),
        'edition_confirmed': has_edition_year,
        'status': status,
        'abstract_deadline': abs_date,
        'abstract_deadline_epoch': abs_ep,
        'full_paper_deadline': full_date,
        'full_paper_deadline_epoch': full_ep,
        'supplementary_deadline': supp_date,
        'timezone': tz,
        'page_limit': page_lim,
        'anonymous_required': anonymous,
        'ai_disclosure_mentioned': ai_policy,
        'style_archive_url': style_url or 'unknown',
        'source_url': source_url,
        'checked_utc': _now_utc(),
    }


def fetch_url_text(url, timeout=8):
    req = urllib.request.Request(url, headers={'User-Agent': 'LemvoPaperPipeline/3.8.2'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(2 * 1024 * 1024)
    return data.decode('utf-8', errors='replace')


def query_venues(root='.', domain='ml', contribution_type='', year=None, refresh=False,
                 include_closed=False, lock_venue=None, timeout=8, now_epoch=None):
    rpath = Path(root).resolve()
    cache_path = rpath / VENUES_CACHE
    cache = lc.load_json(cache_path, {})
    if not isinstance(cache, dict):
        cache = {}
    now_ep = time.time() if now_epoch is None else float(now_epoch)
    now_dt = datetime.datetime.fromtimestamp(now_ep, datetime.timezone.utc)
    target_years = [int(year)] if year else [now_dt.year, now_dt.year + 1]
    dom = str(domain or '').strip().lower()
    ctype = str(contribution_type or '').strip().lower()

    if lock_venue:
        cache['locked_venue'] = {'venue': str(lock_venue).strip(), 'year': int(year) if year else target_years[-1], 'locked_utc': _now_utc()}

    entries = dict(cache.get('entries') or {})
    errors = []
    candidates = []
    for meta in OFFICIAL_VENUES:
        if dom and dom != 'all' and dom not in meta['domains']:
            continue
        if ctype and ctype != 'open' and ctype not in meta['contribution_types']:
            continue
        for yr in target_years:
            key = '%s-%d' % (meta['venue'], yr)
            rec = entries.get(key)
            if refresh or not isinstance(rec, dict):
                if refresh:
                    url = meta['cfp_url'].format(year=yr, yy=str(yr)[-2:])
                    try:
                        html = fetch_url_text(url, timeout=timeout)
                        rec = parse_venue_page(meta['venue'], yr, html, source_url=url, now_epoch=now_ep)
                        if rec['abstract_deadline'] == 'unknown' and meta['dates_url'] != meta['cfp_url']:
                            durl = meta['dates_url'].format(year=yr, yy=str(yr)[-2:])
                            dhtml = fetch_url_text(durl, timeout=timeout)
                            drec = parse_venue_page(meta['venue'], yr, dhtml, source_url=durl, now_epoch=now_ep)
                            for k in ('abstract_deadline', 'abstract_deadline_epoch', 'full_paper_deadline',
                                      'full_paper_deadline_epoch', 'supplementary_deadline', 'timezone', 'status'):
                                if drec.get(k) not in (None, 'unknown'):
                                    rec[k] = drec[k]
                            rec['dates_url'] = durl
                        rec['domains'] = list(meta['domains'])
                        rec['contribution_types'] = list(meta['contribution_types'])
                        entries[key] = rec
                    except (urllib.error.URLError, OSError, ValueError) as exc:
                        errors.append('%s %d: %s' % (meta['venue'], yr, type(exc).__name__))
                        rec = entries.get(key) or {
                            'venue': meta['venue'], 'year': yr, 'edition_confirmed': False,
                            'status': 'unknown', 'abstract_deadline': 'unknown',
                            'full_paper_deadline': 'unknown', 'supplementary_deadline': 'unknown',
                            'timezone': 'unknown', 'page_limit': 'unknown',
                            'style_archive_url': 'unknown', 'source_url': url,
                            'domains': list(meta['domains']),
                            'contribution_types': list(meta['contribution_types']),
                            'offline_or_unfetched': True,
                        }
                else:
                    rec = {
                        'venue': meta['venue'], 'year': yr, 'edition_confirmed': False,
                        'status': 'unknown', 'abstract_deadline': 'unknown',
                        'full_paper_deadline': 'unknown', 'supplementary_deadline': 'unknown',
                        'timezone': 'unknown', 'page_limit': 'unknown',
                        'style_archive_url': 'unknown',
                        'source_url': meta['cfp_url'].format(year=yr, yy=str(yr)[-2:]),
                        'domains': list(meta['domains']),
                        'contribution_types': list(meta['contribution_types']),
                        'offline_or_unfetched': True,
                    }
            # Dates are cached facts. Availability is always derived at read time,
            # even after a failed refresh or a partial response from the dates page.
            rec = dict(rec)
            rec['status'] = _current_venue_status(rec.get('edition_confirmed'),
                                                rec.get('abstract_deadline_epoch'),
                                                rec.get('full_paper_deadline_epoch'), now_ep)
            if key in entries:
                entries[key] = rec
            if include_closed or rec.get('status') != 'closed':
                candidates.append(rec)

    cache['entries'] = entries
    cache['updated_utc'] = _now_utc()
    if refresh or lock_venue:
        lc.atomic_write(cache_path, cache)

    candidates.sort(key=lambda r: (
        0 if r.get('status') == 'open' else (1 if r.get('status') == 'unknown' else 2),
        r.get('abstract_deadline_epoch') or r.get('full_paper_deadline_epoch') or 9999999999,
        r.get('venue', ''),
    ))
    return {
        'checked_utc': _now_utc(),
        'domain': dom or 'all',
        'contribution_type': ctype or 'open',
        'locked_venue': cache.get('locked_venue'),
        'candidates': candidates,
        'errors': errors,
        'cache_file': VENUES_CACHE,
        'note': 'Passed deadlines excluded by default; unannounced dates stay unknown and never reuse prior-year dates.',
    }


def _safe_unpack_zip(zip_path, dest_dir):
    """Unpack a zip archive into dest_dir rejecting zip-slip, symlinks, and zip bombs."""
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    extracted = []
    total_bytes = 0
    with zipfile.ZipFile(str(zip_path), 'r') as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise ValueError('Archive exceeds file limit (%d)' % MAX_ARCHIVE_FILES)
        for info in infos:
            name = info.filename.replace('\\', '/')
            if not name or name.startswith('/') or re.match(r'^[A-Za-z]:', name):
                raise ValueError('Rejected absolute archive member: %s' % name)
            parts = [pt for pt in name.split('/') if pt not in ('', '.')]
            if any(pt == '..' for pt in parts):
                raise ValueError('Rejected path traversal archive member: %s' % name)
            if not parts or parts[0] == '__MACOSX' or parts[-1].startswith('._'):
                continue
            # Reject symlinks encoded in Unix zip external_attr (S_IFLNK = 0o120000)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError('Rejected symlink archive member: %s' % name)
            if info.is_dir():
                continue
            total_bytes += info.file_size
            if total_bytes > MAX_UNPACK_BYTES:
                raise ValueError('Archive uncompressed size exceeds safety limit')
            out_path = (dest / '/'.join(parts)).resolve()
            out_path.relative_to(dest)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, 'r') as src, out_path.open('wb') as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(out_path.relative_to(dest).as_posix())
    return sorted(extracted)


def fetch_template(root='.', venue='', year=None, out_dir='paper/template', url='', archive='', timeout=15):
    """Fetch or verify an official venue TeX template archive with strict provenance & isolation."""
    rpath = Path(root).resolve()
    dest = _safe_local(out_dir, rpath)
    if not url and not archive:
        raise ValueError('Provide either --url (official archive) or --archive (local zip)')
    tmp_zip = None
    try:
        if archive:
            src_zip = Path(archive).resolve()
            if not src_zip.is_file():
                raise ValueError('Archive not found: %s' % archive)
            raw = src_zip.read_bytes()
            source_desc = str(src_zip)
        else:
            meta = next((m for m in OFFICIAL_VENUES if m['venue'].lower() == str(venue or '').strip().lower()), None)
            allowed = meta['allowed_hosts'] if meta else None
            if not _host_allowed(url, allowed_hosts=allowed):
                raise ValueError('Refusing non-official template host: %s' % url)
            req = urllib.request.Request(url, headers={'User-Agent': 'LemvoPaperPipeline/3.8.2'})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(MAX_ARCHIVE_BYTES + 1)
            if len(raw) > MAX_ARCHIVE_BYTES:
                raise ValueError('Template archive exceeds size limit')
            fd, tmp_name = tempfile.mkstemp(prefix='lemvo-tpl-', suffix='.zip')
            os.close(fd)
            tmp_zip = Path(tmp_name)
            tmp_zip.write_bytes(raw)
            src_zip = tmp_zip
            source_desc = url
        digest = hashlib.sha256(raw).hexdigest()
        extracted = _safe_unpack_zip(src_zip, dest)
    finally:
        if tmp_zip is not None and tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass
    sty_files = [f for f in extracted if f.lower().endswith('.sty')]
    bst_files = [f for f in extracted if f.lower().endswith('.bst')]
    tex_files = [f for f in extracted if f.lower().endswith('.tex')]
    prov = {
        'schema': 'lemvo-template-provenance',
        'venue': venue or 'unspecified',
        'year': int(year) if year else None,
        'source': source_desc,
        'sha256': digest,
        'fetched_utc': _now_utc(),
        'out_dir': dest.relative_to(rpath).as_posix(),
        'sty_files': sty_files,
        'bst_files': bst_files,
        'tex_files': tex_files,
        'file_count': len(extracted),
    }
    lc.atomic_write(dest / '.lemvo-template-provenance.json', prov)
    return prov


_TEX_ESCAPES = {ch: '\\' + ch for ch in '_%&#${}'}
_TEX_ESCAPES.update({'\\': r'\textbackslash{}', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'})


def _cell(s):
    return ' '.join(str(s).splitlines()).strip()


def _latex_escape(s):
    return ''.join(_TEX_ESCAPES.get(c, c) for c in _cell(s))


def _ledger_observations(root):
    """Both writers and auditors resolve aliases against the same measured rows.
    A negative result remains citable. A failed run has no measurement.
    """
    smod = lc.load_sibling(__file__, 'research-strategy.py')
    ev = smod._ev
    for row in smod.load_experiments(root):
        if not isinstance(row, dict):
            continue
        aliases = ev.run_ids(row)
        exp_id = str(row.get('exp_id') or row.get('run_id') or row.get('experiment_id')
                     or next(iter(sorted(aliases)), '')).strip()
        key = ev.row_key(row)
        obs = ev.measurement_view(row) if smod.is_completed(row) else None
        if not obs or obs['value'] is None or not aliases:
            reason = 'missing_identity' if not aliases else ('no_numeric_metric' if obs else 'invalid_or_incomplete')
            yield aliases, {'exp_id': exp_id, 'observation_key': key, 'reason': reason}
            continue
        view = ev.evaluation_view(row)
        seed = ev.field(view, 'seed', 'eval_seed')
        outcome = str(ev.field(row, 'outcome', 'verdict') or '')
        yield aliases, {
            'exp_id': exp_id, 'observation_key': key,
            'dataset': obs['dataset'] or 'default', 'split': obs['split'] or 'default',
            'checkpoint': str(ev.field(view, 'checkpoint', 'checkpoint_id') or ''),
            'eval_protocol': str(ev.field(view, 'eval_protocol', 'eval_contract', 'protocol_id') or 'default'),
            'seed': '' if seed is None else str(seed).strip(),
            'metric_name': obs['name'] or 'metric', 'value': obs['value'],
            'ci': ev.field(row, 'paired_ci', 'ci'), 'outcome': outcome[:80],
            'is_negative_or_discard': bool(ev.explicit_negative(outcome)),
        }


def _table_row(r):
    fields = [r['exp_id'], r['dataset'], r['split'], r['eval_protocol'], r['metric_name'],
              '%.4f' % float(r['value']), r['seed'] or '-']
    md = [_cell(v).replace('|', r'\|') for v in fields] + ['`%s`' % r['observation_key']]
    return ('| ' + ' | '.join(md) + ' |',
            ' & '.join(_latex_escape(v) for v in fields) + r' \\ % lemvo-observation=' + r['observation_key'])


def _table_cells(line, latex):
    # Wrapping or aligning a column does not change its contents. Keep spaces
    # inside cells and escaped delimiters significant.
    sep = r'(?<!\\)&' if latex else r'(?<!\\)\|'
    return tuple(v.strip() for v in re.split(sep, line.strip()))


def build_tables(root='.', include_all=False, format_out='both'):
    """Build comparable rows while retaining their measurement identities."""
    records = []
    skipped = []
    for _, entry in _ledger_observations(Path(root).resolve()):
        (skipped if entry.get('reason') else records).append(entry)

    md_lines = [
        '| Exp ID | Dataset | Split | Protocol | Metric | Value | Seed | Obs Key |',
        '|---|---|---|---|---|---:|---|---|',
    ]
    tex_lines = [
        r'\begin{tabular}{lllllrr}',
        r'\toprule',
        r'Exp ID & Dataset & Split & Protocol & Metric & Value & Seed \\',
        r'\midrule',
    ]
    for r in records:
        markdown, latex = _table_row(r)
        md_lines.append(markdown)
        tex_lines.append(latex)
    tex_lines.extend([r'\bottomrule', r'\end{tabular}'])
    out = {
        'row_count': len(records),
        'skipped_count': len(skipped),
        'skipped_preview': skipped[:12],
        'rows': records,
    }
    if format_out in ('markdown', 'both'):
        out['markdown'] = '\n'.join(md_lines)
    if format_out in ('latex', 'both'):
        out['latex'] = '\n'.join(tex_lines)
    return out


_ANONYMITY_LEAK_RE = re.compile(
    r'(?:/data\d*/[A-Za-z0-9_.-]+|/home/[A-Za-z0-9_.-]+|C:\\Users\\[A-Za-z0-9_.-]+'
    r'|https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)',
    re.I,
)


def audit_manuscript(manuscript_path, root='.', bib_path=None):
    """Zero-LLM audit of a Markdown/LaTeX manuscript against local ledger & citations."""
    rpath = Path(root).resolve()
    mpath = _safe_local(manuscript_path, rpath)
    if not mpath.is_file():
        raise ValueError('Manuscript not found: %s' % manuscript_path)
    body = mpath.read_text(encoding='utf-8', errors='replace')
    # Keyed rows from build_tables identify a specific observation, even when a
    # single exp_id spans multiple datasets. Bare citations can be ambiguous.
    aliases, keyed = {}, {}
    for ids, row in _ledger_observations(rpath):
        for rid in ids:
            aliases.setdefault(rid, []).append(row)
        if not row.get('reason'):
            keyed[row['observation_key']] = row
    cited, invalid, negative, mismatches, ambiguous = set(), set(), set(), set(), set()
    prose = []
    for line in body.splitlines():
        marker = re.search(r'(?:% lemvo-observation=([0-9a-f]{24})\s*$|\|\s*`([0-9a-f]{24})`\s*\|\s*$)', line)
        if not marker:
            prose.append(line)
            continue
        key = marker.group(1) or marker.group(2)
        obs = keyed.get(key)
        latex = bool(marker.group(1))
        if not obs or _table_cells(line, latex) != _table_cells(_table_row(obs)[int(latex)], latex):
            mismatches.add(key)
            prose.append(line)
            continue
        cited.add(obs['exp_id'])
        if obs['is_negative_or_discard']:
            negative.add(obs['exp_id'])

    text = '\n'.join(prose)
    for ch, escape in _TEX_ESCAPES.items():
        text = text.replace(escape, ch)
    text = text.replace(r'\|', '|')
    explicit = {m.group(1).rstrip('.,;') for m in re.finditer(
        r"""(?i)\b(?:exp|run|experiment|job)[ _-]?id\s*[:=]\s*[`"'{]*([\w.:/+@-]+)""", text)}
    unknown = explicit - set(aliases)
    mentioned = explicit & set(aliases)
    for rid in aliases:
        if len(rid) >= 4 and re.search(r'(?<![\w-])' + re.escape(rid) + r'(?![\w-])', text):
            mentioned.add(rid)
    for rid in mentioned:
        candidates = aliases[rid]
        cited.add(rid)
        live = [r for r in candidates if not r.get('reason')]
        if not live:
            invalid.add(rid)
        elif len(live) != len(candidates) or len({r['observation_key'] for r in live}) > 1:
            ambiguous.add(rid)
        elif live[0]['is_negative_or_discard']:
            negative.add(rid)

    # Check LaTeX \cite{...} keys against .bib
    cite_keys = set()
    for m in re.finditer(r'\\cite[a-zA-Z*]*\{([^}]+)\}', body):
        for k in m.group(1).split(','):
            ks = k.strip()
            if ks:
                cite_keys.add(ks)
    bib_keys = set()
    bib_candidates = []
    if bib_path:
        bib_candidates.append(_safe_local(bib_path, rpath))
    else:
        bib_candidates.extend(sorted(mpath.parent.glob('*.bib')))
    for bp in bib_candidates:
        if bp.is_file():
            btxt = bp.read_text(encoding='utf-8', errors='replace')
            for bm in re.finditer(r'@\w+\s*\{\s*([^,\s]+)\s*,', btxt):
                bib_keys.add(bm.group(1).strip())
    missing_bib_keys = sorted(cite_keys - bib_keys) if cite_keys else []

    leaks = sorted(set(_ANONYMITY_LEAK_RE.findall(body)))[:12]
    has_ai_disclosure = bool(re.search(r'(?:AI[- ]use|AI\s+usage|LLM\s+usage|disclosure|人工智能使用)', body, re.I))
    todo_markers = len(re.findall(r'\b(?:TODO|TBD|FIXME|XXX)\b', body))
    return {
        'manuscript': mpath.relative_to(rpath).as_posix(),
        'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
        'bytes': len(body.encode('utf-8')),
        'cited_ledger_runs': sorted(cited),
        'invalid_cited_runs': sorted(invalid),
        'negative_cited_runs': sorted(negative),
        'unknown_cited_runs': sorted(unknown),
        'ambiguous_cited_runs': sorted(ambiguous),
        'unmatched_observations': sorted(mismatches),
        # Deprecated union for older clients, never used as the pass/fail signal.
        'invalid_or_discarded_cited_runs': sorted(invalid | negative),
        'cite_keys_count': len(cite_keys),
        'bib_keys_count': len(bib_keys),
        'missing_bib_keys': missing_bib_keys,
        'anonymity_leaks': leaks,
        'has_ai_disclosure': has_ai_disclosure,
        'todo_markers': todo_markers,
        'ok': not (invalid or unknown or ambiguous or mismatches or missing_bib_keys or leaks),
    }


def compile_latex(tex_path, root='.', page_limit=None):
    """Compile local anonymous TeX safely with -no-shell-escape; never auto-submit."""
    rpath = Path(root).resolve()
    tpath = _safe_local(tex_path, rpath)
    if not tpath.is_file():
        raise ValueError('TeX file not found: %s' % tex_path)
    pdflatex = shutil.which('pdflatex')
    if not pdflatex:
        return {
            'status': 'tex_unavailable',
            'tex_file': tpath.relative_to(rpath).as_posix(),
            'note': 'pdflatex not installed on PATH; continue drafting Markdown/TeX normally.',
        }
    workdir = tpath.parent
    stem = tpath.stem
    cmd = [pdflatex, '-interaction=nonstopmode', '-halt-on-error', '-no-shell-escape', tpath.name]
    env = dict(os.environ, openout_any='p')
    proc = subprocess.run(cmd, cwd=str(workdir), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    bibtex = shutil.which('bibtex')
    aux_file = workdir / (stem + '.aux')
    bibtex_rc = None
    bib_failed = False
    if proc.returncode == 0 and bibtex and aux_file.is_file():
        aux_txt = aux_file.read_text(encoding='utf-8', errors='replace')
        if '\\citation{' in aux_txt and '\\bibdata{' in aux_txt:
            bib_proc = subprocess.run([bibtex, stem], cwd=str(workdir), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            bibtex_rc = bib_proc.returncode
            if bibtex_rc != 0:
                bib_failed = True
            else:
                proc2 = subprocess.run(cmd, cwd=str(workdir), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
                if proc2.returncode == 0:
                    proc = subprocess.run(cmd, cwd=str(workdir), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
                else:
                    proc = proc2
    log_path = workdir / (stem + '.log')
    log_txt = log_path.read_text(encoding='utf-8', errors='replace') if log_path.is_file() else ''
    undef_cites = sorted(set(re.findall(r"Citation `([^']+)' on page \d+ undefined", log_txt)))
    undef_refs = sorted(set(re.findall(r"Reference `([^']+)' on page \d+ undefined", log_txt)))
    overfull = len(re.findall(r'Overfull \\hbox', log_txt))
    pages = None
    m_pages = re.search(r'Output written on .*?\((\d+)\s+pages?', log_txt)
    if m_pages:
        pages = int(m_pages.group(1))
    pdf_path = workdir / (stem + '.pdf')
    compiled_ok = bool(proc.returncode == 0 and not bib_failed and pdf_path.is_file())
    over_limit = bool(compiled_ok and page_limit and pages is not None and pages > int(page_limit))
    status = 'compiled' if compiled_ok else ('bibtex_error' if bib_failed else 'compile_error')
    return {
        'status': status,
        'returncode': bibtex_rc if bib_failed else proc.returncode,
        'bibtex_returncode': bibtex_rc,
        'tex_file': tpath.relative_to(rpath).as_posix(),
        'pdf_file': pdf_path.relative_to(rpath).as_posix() if compiled_ok else None,
        'pages': pages if compiled_ok else None,
        'page_limit': int(page_limit) if page_limit else None,
        'over_page_limit': over_limit,
        'undefined_citations': undef_cites[:20],
        'undefined_references': undef_refs[:20],
        'overfull_hbox_count': overfull,
        'shell_escape_disabled': True,
    }


_REVIEW_BUCKETS = ('factual_reply', 'method_change', 'experiment_gap', 'writing_fix')


def _review_bucket(label, finding):
    explicit = str(label or '').strip().strip(chr(96)).lower()
    return explicit if explicit in _REVIEW_BUCKETS else _classify_critique_bucket(finding)


def _classify_critique_bucket(text):
    low = str(text or '').lower()
    if re.search(r'\b(?:already\s+(?:in|reported|measured|shown)|misread|factual\s+error|typo\s+in\s+review|reviewer\s+missed)\b', low):
        return 'factual_reply'
    if re.search(r'\b(?:overclaim|wording|reframe|scope|narrow\s+claim|terminology|matched\s+compute|matched\s+steps|clarif|prose|table\s+caption|presentation|writing)\b|表述|措辞|收窄|算力|步数', low):
        return 'writing_fix'
    if re.search(r'\b(?:ablation|control|baseline|comparator|seed|confidence\s+interval|statistical|paired|significance|eval|benchmark|ood|transfer|sample\s+size|missing\s+experiment|recomput|cost\s+budget)\b|对照|基线|消融|统计|重算|实验缺口|域外', low):
        return 'experiment_gap'
    return 'method_change'


def _critique_fingerprint(item):
    """A repeated request about a different claim or comparator is a different question."""
    parts = [' '.join(str(item.get(k) or '').casefold().split())
             for k in ('summary', 'claim', 'needed_evidence', 'closest_peer')]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]


def _review_table(raw):
    """Read the local reviewer skill's table. Preserve pipes in code or escaped cells."""
    columns = {}
    for line in raw.splitlines():
        if '|' not in line:
            columns = {}
            continue
        row = re.sub(r'\x60[^\x60]*\x60', lambda m: m.group().replace('|', r'\|'), line.strip().strip('|'))
        cells = [c.strip().strip('* ').replace(r'\|', '|') for c in re.split(r'(?<!\\)\|', row)]
        header = {c.casefold(): i for i, c in enumerate(cells)}
        if {'finding', 'severity'} <= set(header):
            columns = header
            continue
        if not columns:
            continue
        def cell(k):
            i = columns.get(k, len(cells))
            return cells[i] if i < len(cells) else ''
        issue, level, fix = cell('finding'), cell('severity').upper(), cell('suggested fix')
        if issue and level in ('FATAL','CRITICAL','MAJOR','MINOR'):
            yield dict(id=cell('#') or 'review', severity=level, summary=issue,
                       claim=cell('claim'), closest_peer=cell('closest peer'),
                       needed_evidence=fix, bucket=_review_bucket(cell('bucket'), issue + ' ' + fix))


def _measurements(root):
    # Do not accept a made-up run, an ambiguous alias, or a withdrawn measurement.
    values = {}
    for aliases, obs in _ledger_observations(root):
        key = obs['observation_key']
        for alias in set(aliases) | {key}:
            values.setdefault(alias, set()).add(None if obs.get('reason') else key)
    return {alias: next(iter(v)) for alias,v in values.items() if len(v)==1 and None not in v}


def _history(path):
    # Never replace a damaged history with a new, empty document.
    hist = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    if not isinstance(hist, dict):
        raise ValueError('Unrecognized review history')
    for row in hist.get('open_critiques') or []:
        if not row.get('sources') and hist.get('open_critiques_source'):
            row['sources'] = [{'source': hist['open_critiques_source'],
                               'blind_review_valid': hist.get('blind_review_valid')}]
        row['fingerprint'] = _critique_fingerprint(row)
    # Recompute only when linked evidence exists. Never revive an old measurement
    # solely because a corrected row reuses its experiment ID.
    done = hist.get('resolved_critiques') or []
    linked = [c for c in done if c.get('observation_key')]
    if linked:
        index = _measurements(path.parent)
        for c in linked:
            if c['observation_key'] not in index:
                done.remove(c)
                hist.setdefault('open_critiques', []).append(c)
                c.pop('observation_key', None)
                c.pop('presented_turn', None)
                c['revision'] = c.get('revision', 1) + 1
                c['response_state'] = 'responded'
                c['needs_review'] = 'evidence_changed'
    return hist


def _priority(c):
    return {'FATAL': -1, 'CRITICAL': 0, 'MAJOR': 1, 'MINOR': 2}.get(str(c.get('severity')).upper(), 1)


def review_queue(root='.'):
    """Durable history is complete. Each dispatch sees a compact, rotating projection."""
    rpath = Path(root).resolve()
    rows = _history(rpath / REVIEW_HISTORY).get('open_critiques') or []
    queue = []
    revisions = {}
    for row in sorted(rows, key=lambda c: (bool(c.get('presented_turn')), _priority(c))):
        source = (row.get('sources') or [{}])[-1]
        stale = False
        path = source.get('manuscript')
        if path and source.get('manuscript_sha256'):
            if path not in revisions:
                try:
                    revisions[path] = hashlib.sha256(_safe_local(path, rpath).read_bytes()).hexdigest()[:16]
                except (OSError, ValueError):
                    revisions[path] = None
            stale = revisions[path] != source['manuscript_sha256']
        item = {k: row[k] for k in ('id', 'fingerprint', 'severity', 'bucket', 'presented_turn') if row.get(k)}
        item.update({k: str(row[k])[:240] for k in ('summary', 'claim', 'needed_evidence', 'closest_peer') if row.get(k)})
        item.update(response_state=row.get('response_state') or ('presented' if row.get('presented_turn') else 'unread'),
                    needs_review=row.get('needs_review'),
                    source=source.get('source'), blind_review_valid=source.get('blind_review_valid'),
                    stale=stale, revision=row.get('revision', 1))
        queue.append(item)
    return queue


def update_review(root='.', responses=(), shown=(), turn_id='', dispatched=None):
    """Record author replies, not automatic approval or proof. Merge under the ingest lock."""
    path = Path(root).resolve() / REVIEW_HISTORY
    outcome = {'applied': [], 'unmatched': [], 'pending': [], 'invalid_evidence': []}
    measurements = None
    with lc.locked_file(path.with_suffix('.lock')):
        hist = _history(path)
        current = hist.get('open_critiques') or []
        resolved = hist.get('resolved_critiques') or []
        versions = {item['fingerprint']: item.get('revision', 1) for item in shown if item.get('fingerprint')}
        for row in current:
            if turn_id and versions.get(row['fingerprint']) == row.get('revision', 1):
                row['presented_turn'] = turn_id
        if dispatched is not None:
            versions = {item['fingerprint']: item.get('revision', 1) for item in dispatched if item.get('fingerprint')}
        for response in responses:
            if not isinstance(response, dict):
                continue
            ref = str(response.get('fingerprint') or response.get('id') or '').strip()
            reason = str(response.get('note') or '').strip()
            reopen = response.get('reopen') is True
            src, dst = (resolved, current) if reopen else (current, resolved)
            matches = [c for c in current + resolved if ref and ref in (c.get('fingerprint'), c.get('id'))]
            if len(matches) != 1 or not reason:
                outcome['unmatched'].append(ref)
                continue
            c = matches[0]
            if c not in src:
                continue  # repeat after interrupted settlement
            if turn_id and versions.get(c['fingerprint']) != c.get('revision', 1):
                outcome['unmatched'].append(ref)
                continue
            fp = c['fingerprint']
            evidence = str(response.get('evidence_id') or '').strip()
            action = str(response.get('disposition') or 'reply').lower()
            key = None
            if evidence and not reopen:
                if measurements is None:
                    measurements = _measurements(path.parent)
                key = measurements.get(evidence)
                if not key:
                    outcome['invalid_evidence'].append(fp)
            # A reply or a plan is not an experimental result. A justified
            # rejection or a text correction never needs a fabricated run.
            closed = bool(key or (not evidence and (action == 'declined' or
                          (action == 'addressed' and c.get('bucket') in ('writing_fix','factual_reply')))))
            details = dict(note=reason, turn_id=turn_id, reopen=reopen, evidence_id=evidence,
                           observation_key=key, disposition=action, revision=c.get('revision', 1))
            history = c.setdefault('responses', [])
            if history and all(history[-1].get(k) == v for k,v in details.items()):
                continue
            history.append(dict(details, utc=_now_utc()))
            c['response_state'] = 'evidenced' if key else 'responded'
            c.pop('needs_review', None)
            if key:
                c['observation_key'] = key
            else:
                c.pop('observation_key', None)
            if reopen or closed:
                c.pop('presented_turn', None)
                c['revision'] = c.get('revision', 1) + 1
                src.remove(c)
                dst.append(c)
            else:
                outcome['pending'].append(fp)
            outcome['applied'].append(c['fingerprint'])
        if outcome['applied'] or (turn_id and shown):
            hist.update(open_critiques=current, resolved_critiques=resolved)
            lc.atomic_write(path, hist)
    return outcome


def ingest_review(review_path, root='.', manuscript_path=None, evidence_id='', save_history=True):
    """Consume P-Accept JSON or structured Markdown review and route concrete critiques.

    Never uses predicted acceptance probability as a gate or optimization target.
    Checks protocol validity and peer-pool relevance first, deduplicates repeated
    critiques across revisions, and routes items to factual_reply / method_change /
    experiment_gap / writing_fix inside the existing orchestrator loop.
    """
    rpath = Path(root).resolve()
    rev_file = _safe_local(review_path, rpath)
    if not rev_file.is_file():
        raise ValueError('Review file not found: %s' % review_path)
    raw_txt = rev_file.read_text(encoding='utf-8', errors='replace')
    parsed = None
    try:
        obj = json.loads(raw_txt)
        if isinstance(obj, dict):
            parsed = obj
    except ValueError:
        parsed = None

    protocol_notes = []
    blind_valid = None  # Unreported visibility is unknown.
    peer_pool = []
    critiques = []
    source_kind = 'local_markdown'

    if parsed is not None:
        source_kind = 'p_accept_json' if any(
            k in parsed for k in ('reference_pool', 'protocol_audit', 'ranking', 'dossier', 'pairwise')
        ) else 'structured_json'
        pa = parsed.get('protocol_audit')
        if isinstance(pa, dict):
            if pa.get('blind_symmetric') is True or pa.get('blinding_audit_passed') is True:
                blind_valid = True
            if pa.get('blind_symmetric') is False or pa.get('asymmetric_visibility') is True:
                blind_valid = False
                protocol_notes.append('asymmetric_visibility_not_blind_review')
            if pa.get('blinding_audit_passed') is False:
                blind_valid = False
                protocol_notes.append('blinding_audit_failed')
            if pa.get('compliant') is False:
                blind_valid = False
                protocol_notes.append('protocol_non_compliant')
            if pa.get('title_abstract_only') is True:
                blind_valid = False
                protocol_notes.append('screening_only_title_abstract')
            for w in (pa.get('warnings') or ()):
                if w:
                    protocol_notes.append(str(w)[:160])
        pool = parsed.get('reference_pool')
        if isinstance(pool, list):
            for entry in pool[:20]:
                if isinstance(entry, dict):
                    peer_pool.append({
                        'title': str(entry.get('title') or '')[:160],
                        'venue': str(entry.get('venue') or ''),
                        'year': entry.get('year'),
                        'relevant': entry.get('relevant', True),
                    })
                elif isinstance(entry, str) and entry.strip():
                    peer_pool.append({'title': entry.strip()[:160]})
            if peer_pool and all(e.get('relevant') is False for e in peer_pool if isinstance(e, dict)):
                blind_valid = False
                protocol_notes.append('reference_pool_mismatched_irrelevant')
            elif any(e.get('relevant') is False for e in peer_pool if isinstance(e, dict)):
                protocol_notes.append('reference_pool_contains_irrelevant_peers')
        # Extract concrete weaknesses from dossier, pairwise duels, or explicit critiques list.
        # Deliberately IGNORE acceptance probability / p_accept numeric scores as an optimization target.
        dossier = parsed.get('dossier') if isinstance(parsed.get('dossier'), dict) else {}
        raw_items = []
        for src_list in (parsed.get('critiques'), parsed.get('weaknesses'),
                         dossier.get('weaknesses'), dossier.get('key_weaknesses_and_gaps'),
                         dossier.get('evidence_gaps'), dossier.get('actionable_items')):
            if isinstance(src_list, list):
                raw_items.extend(src_list)
        fatal_reason = str(dossier.get('fatal_flaw_reason') or '').strip()
        fatal_sev = str(dossier.get('fatal_flaw_severity') or '').strip().lower()
        if fatal_reason and fatal_sev not in ('', 'none', 'null'):
            raw_items.append({
                'id': 'FATAL_FLAW',
                'severity': fatal_sev.upper(),
                'summary': fatal_reason,
            })

        def _collect_pairwise(pw_obj, prefix='pairwise'):
            duels = []
            if isinstance(pw_obj, list):
                duels = pw_obj
            elif isinstance(pw_obj, dict):
                if isinstance(pw_obj.get('anchor_details'), list):
                    duels = pw_obj['anchor_details']
                elif isinstance(pw_obj.get('duels'), list):
                    duels = pw_obj['duels']
            for idx_p, pw in enumerate(duels, 1):
                if not isinstance(pw, dict):
                    continue
                outcome_low = str(pw.get('outcome') or pw.get('winner') or '').strip().lower()
                lost_or_tied = bool(outcome_low in ('peer', 'opponent', 'loss', 'lost', 'tie') or pw.get('cand_won') is False)
                peer_ref = str(pw.get('ref_key') or pw.get('opponent_title') or pw.get('peer_title') or '')[:140]
                pair_id = str(pw.get('pair_id') or pw.get('opponent_id') or pw.get('ref_key') or ('%s_%d' % (prefix, idx_p)))
                verdict_txt = str(pw.get('verdict_reason') or pw.get('reason') or pw.get('decisive_gap') or pw.get('summary') or '').strip()
                skeptic_txt = str(pw.get('skeptic_cand') or '').strip()
                if lost_or_tied:
                    body = verdict_txt or skeptic_txt
                    if body:
                        raw_items.append({
                            'id': pair_id,
                            'severity': 'MAJOR',
                            'summary': body,
                            'closest_peer': peer_ref,
                            'claim': str(pw.get('claim') or '')[:140],
                        })
                    if skeptic_txt and verdict_txt and skeptic_txt != verdict_txt and len(skeptic_txt) >= 24:
                        raw_items.append({
                            'id': pair_id + '_skeptic',
                            'severity': 'MAJOR',
                            'summary': skeptic_txt,
                            'closest_peer': peer_ref,
                            'claim': str(pw.get('claim') or '')[:140],
                        })
                elif skeptic_txt and len(skeptic_txt) >= 24:
                    raw_items.append({
                        'id': pair_id + '_skeptic',
                        'severity': 'MINOR',
                        'summary': skeptic_txt,
                        'closest_peer': peer_ref,
                        'claim': str(pw.get('claim') or '')[:140],
                    })

        _collect_pairwise(parsed.get('pairwise'), prefix='pairwise')
        oral_cmp = parsed.get('oral_comparison')
        if isinstance(oral_cmp, dict):
            _collect_pairwise(oral_cmp.get('pairwise'), prefix='oral')
        for idx, it in enumerate(raw_items, 1):
            if isinstance(it, str) and it.strip():
                txt = it.strip()
                critiques.append({
                    'id': 'C%d' % idx,
                    'severity': 'MAJOR',
                    'summary': txt,
                    'bucket': _classify_critique_bucket(txt),
                })
            elif isinstance(it, dict):
                txt = str(it.get('summary') or it.get('description') or it.get('text') or it.get('gap') or '').strip()
                if not txt:
                    continue
                critiques.append({
                    'id': str(it.get('id') or ('C%d' % idx)),
                    'severity': str(it.get('severity') or 'MAJOR').upper(),
                    'summary': txt,
                    'claim': str(it.get('claim') or '').strip(),
                    'closest_peer': str(it.get('closest_peer') or '').strip(),
                    'needed_evidence': str(it.get('needed_evidence') or '').strip(),
                    'bucket': _review_bucket(it.get('bucket'), txt),
                })
    else:
        critiques.extend(_review_table(raw_txt))
        # Structured Markdown review parser (e.g. - **[W1] MAJOR: ...** or - W1: ... bullets; skip ### headers)
        for m in re.finditer(
            r'(?m)^\s*(?:[-*]|\d+\.)\s+\*{0,2}\[?((?:W\d+|C\d+|FATAL|CRITICAL|MAJOR|MINOR)\]?(?:[:\s.-][^\n]{4,}))',
            raw_txt,
        ):
            line = re.sub(r'\*+', '', m.group(1)).strip()
            line = re.sub(r'^([A-Za-z]+\d+|FATAL|CRITICAL|MAJOR|MINOR)\]\s*', r'\1: ', line)
            m_id = re.match(r'^([A-Za-z]+\d+|FATAL|CRITICAL|MAJOR|MINOR)\b', line)
            cid = m_id.group(1) if m_id else line.split(':', 1)[0].split(' ', 1)[0].strip('[]')
            if re.fullmatch(r'(?:FATAL|CRITICAL|MAJOR|MINOR)\s*:\s*\d+', line):
                continue
            level = re.search(r'\b(FATAL|CRITICAL|MAJOR|MINOR)\b', line, re.I)
            sev = level.group(1).upper() if level else 'MAJOR'
            # Severity is not part of the issue's identity.
            line = re.sub(r'^(?:(?:W|C)\d+[:.\s-]*)?(?:(?:FATAL|CRITICAL|MAJOR|MINOR)\b[:.\s-]*)?', '', line).strip()
            if not line:
                continue
            critiques.append({
                'id': cid[:24],
                'severity': sev,
                'summary': line,
                'bucket': _classify_critique_bucket(line),
            })

    ms_sha = ''
    if manuscript_path:
        mp = _safe_local(manuscript_path, rpath)
        if mp.is_file():
            ms_sha = hashlib.sha256(mp.read_bytes()).hexdigest()[:16]
    pool_sha = hashlib.sha256(json.dumps(peer_pool, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16] if peer_pool else ''

    hist_path = rpath / REVIEW_HISTORY
    source = rev_file.relative_to(rpath).as_posix()
    provenance = {'source': source, 'report_sha256': hashlib.sha256(raw_txt.encode()).hexdigest(),
                  'manuscript': mp.relative_to(rpath).as_posix() if manuscript_path else '',
                  'manuscript_sha256': ms_sha, 'evidence_id': evidence_id, 'peer_pool_sha256': pool_sha,
                  'blind_review_valid': blind_valid, 'protocol_notes': protocol_notes}
    distinct = {}
    for c in critiques:
        fp = _critique_fingerprint(c)
        if fp not in distinct or _priority(c) < _priority(distinct[fp]):
            distinct[fp] = dict(c, fingerprint=fp)

    # No parsed rows may mean prose or an unsupported report shape, never a clean bill of health.
    parse_status = 'parsed' if distinct else 'needs_interpretation'
    if parsed == {'critiques': []}:
        parse_status = 'explicitly_empty'

    def merge(hist):
        pending = hist.get('open_critiques') or []
        resolved = hist.get('resolved_critiques') or []
        known = {c['fingerprint']: c for c in pending + resolved}
        routed = {k: [] for k in _REVIEW_BUCKETS}
        new_count = 0
        for fp, item in distinct.items():
            row = known.get(fp)
            bucket = item['bucket']
            routed[bucket].append(dict(item, is_repeat=row is not None))
            if row is None:
                row = dict(item, sources=[], revision=1)
                pending.append(row)
                new_count += 1
            existing = row.setdefault('sources', [])
            if not any(s.get('report_sha256') == provenance['report_sha256'] and s.get('source') == source
                       for s in existing):
                # Retain where a report was read without reissuing a copied review.
                new_report = not any(s.get('report_sha256') == provenance['report_sha256'] for s in existing)
                existing.append(dict(provenance, id=item['id']))
                if new_report and len(existing) > 1:
                    row['revision'] = row.get('revision', 1) + 1
                    row.pop('presented_turn', None)
                if _priority(item) < _priority(row):
                    row['severity'] = item['severity']
                    if row in resolved:
                        resolved.remove(row)
                        pending.append(row)
                        new_count += 1
                    row.pop('presented_turn', None)
                    row.pop('observation_key', None)
                    row['needs_review'] = 'severity_escalated'
                    if row.get('responses'):
                        row['response_state'] = 'responded'
        last = hist.get('last_review') or {}
        inputs_changed = bool((ms_sha and last.get('manuscript_sha256') and last['manuscript_sha256'] != ms_sha)
                              or (evidence_id and last.get('evidence_id') and last['evidence_id'] != evidence_id))
        summary = dict(provenance, source_kind=source_kind, parse_status=parse_status, peer_pool_size=len(peer_pool),
                       total_critiques=len(distinct), new_actionable_critiques=new_count,
                       no_new_actionable_critiques=not new_count, should_re_review=bool(new_count and inputs_changed),
                       routed=routed, ingested_utc=_now_utc(), pending_count=len(pending),
                       note='Review findings are advisory. A response is an author record, not an acceptance prediction.')
        if parse_status == 'needs_interpretation':
            summary['note'] = 'No structured findings recognized. Read the source report before drawing conclusions.'
            summary['no_new_actionable_critiques'] = None
        if save_history and distinct:
            hist.update(open_critiques=pending, resolved_critiques=resolved,
                        seen_fingerprints=sorted(set(hist.get('seen_fingerprints') or ()) | set(known) | set(distinct)),
                        open_critiques_source=source, blind_review_valid=blind_valid, protocol_notes=protocol_notes,
                        last_review={k: v for k, v in summary.items() if k != 'routed'})
            lc.atomic_write(hist_path, hist)
        return summary

    if save_history and distinct:
        with lc.locked_file(hist_path.with_suffix('.lock')):
            return merge(_history(hist_path))
    return merge(_history(hist_path))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', default='.')
    sub = p.add_subparsers(dest='cmd')

    pv = sub.add_parser('venues', help='Query/cache official conference CFP dates and template metadata')
    pv.add_argument('--domain', default='ml')
    pv.add_argument('--contribution-type', default='')
    pv.add_argument('--year', type=int)
    pv.add_argument('--refresh', action='store_true')
    pv.add_argument('--include-closed', action='store_true')
    pv.add_argument('--lock', dest='lock_venue')

    pf = sub.add_parser('fetch-template', help='Fetch/verify official venue TeX template zip safely')
    pf.add_argument('--venue', default='')
    pf.add_argument('--year', type=int)
    pf.add_argument('--url', default='')
    pf.add_argument('--archive', default='')
    pf.add_argument('--out', default='paper/template')

    pt = sub.add_parser('build-tables', help='Generate deterministic Markdown/LaTeX tables from logs/experiments.jsonl')
    pt.add_argument('--include-all', action='store_true')
    pt.add_argument('--format', choices=('markdown', 'latex', 'both'), default='both')

    pa = sub.add_parser('audit-manuscript', help='Zero-LLM audit of cited runs, BibTeX keys, anonymity, and AI disclosure')
    pa.add_argument('manuscript')
    pa.add_argument('--bib')

    pc = sub.add_parser('compile', help='Compile local anonymous TeX safely with -no-shell-escape')
    pc.add_argument('tex')
    pc.add_argument('--page-limit', type=int)

    pr = sub.add_parser('ingest-review', help='Ingest P-Accept JSON or Markdown review into 4 orchestrator routing buckets')
    pr.add_argument('review')
    pr.add_argument('--manuscript')
    pr.add_argument('--evidence-id', default='')
    pr.add_argument('--no-save', action='store_true')

    reply = sub.add_parser('respond-review', help='Record an author response, or reopen a question with a reason')
    reply.add_argument('fingerprint')
    reply.add_argument('--note', required=True)
    reply.add_argument('--evidence-id', default='')
    reply.add_argument('--reopen', action='store_true')
    reply.add_argument('--disposition', choices=['reply','planned','addressed','declined'], default='reply')

    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    try:
        if args.cmd == 'venues':
            res = query_venues(args.root, domain=args.domain, contribution_type=args.contribution_type,
                               year=args.year, refresh=args.refresh, include_closed=args.include_closed,
                               lock_venue=args.lock_venue)
        elif args.cmd == 'fetch-template':
            res = fetch_template(args.root, venue=args.venue, year=args.year, out_dir=args.out,
                                 url=args.url, archive=args.archive)
        elif args.cmd == 'build-tables':
            res = build_tables(args.root, include_all=args.include_all, format_out=args.format)
        elif args.cmd == 'audit-manuscript':
            res = audit_manuscript(args.manuscript, root=args.root, bib_path=args.bib)
        elif args.cmd == 'compile':
            res = compile_latex(args.tex, root=args.root, page_limit=args.page_limit)
        elif args.cmd == 'respond-review':
            res = update_review(args.root, responses=[vars(args)])
            if res['unmatched']:
                raise ValueError('Provide a unique critique fingerprint and a nonempty response note.')
        elif args.cmd == 'ingest-review':
            res = ingest_review(args.review, root=args.root, manuscript_path=args.manuscript,
                                evidence_id=args.evidence_id, save_history=not args.no_save)
        else:
            p.error('unknown command')
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if args.cmd == 'compile' and res.get('status') not in ('compiled', 'tex_unavailable'):
            return 1
        return 0
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
