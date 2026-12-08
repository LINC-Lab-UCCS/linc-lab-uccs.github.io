#!/usr/bin/env python3
"""Rebuild the site: people pages from data/, then the shared partials on every page.

    python3 tools/build.py            # rebuild from data/*.json and partials/ (no network)
    python3 tools/build.py --fetch    # refresh data/publications.json first, then rebuild

What it does:
  1. writes people.html and people/<slug>.html from data/members.json + data/publications.json
  2. fills the generated:team and generated:recent-publications blocks in index.html, the
     generated:publications block in publications.html (corrections from data/publication_overrides.json),
     and any generated:papers titles="…" block on a hand-written page
  3. runs tools/partials.py: fills every partial:head / partial:header / partial:footer block

Data sources (only used with --fetch):
  * OpenAlex (https://openalex.org, open API): every work by the faculty listed in
    data/members.json -> "faculty_openalex_ids". A student's papers are the faculty works on which
    the student is a co-author (matched by OpenAlex author id or by an alias in members.json).
  * Google Scholar: only public profile pages (/citations?user=...) of members with a "scholar_id",
    which robots.txt allows (Scholar has no API, and robots.txt forbids search and paging).
    A student's papers also include entries on Dr. Kalita's profile whose author list contains
    one of the student's "scholar_names" (e.g. "S Khapre").

Needs only the Python standard library and curl.
"""
import argparse
import datetime
import html
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import partials  # tools/partials.py

ROOT = Path(__file__).resolve().parent.parent
MEMBERS = ROOT / 'data' / 'members.json'
PUBS = ROOT / 'data' / 'publications.json'
OVERRIDES = ROOT / 'data' / 'publication_overrides.json'
PEOPLE_DIR = ROOT / 'people'

esc = lambda x: html.escape(x, quote=False)   # element text
attr = html.escape                              # attribute values
SCHOLAR_NAMES = {}                              # 'S Khapre' -> member slug, filled in build()


# --------------------------------------------------------------------------- fetching

def curl(url, ua=None):
    cmd = ['curl', '-sSL', '-g', '--max-time', '60', url]
    if ua:
        cmd[1:1] = ['-A', ua]
    for _ in range(3):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and r.stdout:
            return r.stdout
        time.sleep(3)
    sys.exit(f'request failed: {url}\n{r.stderr}')


def fetch_openalex(author_ids):
    select = 'id,doi,title,publication_year,publication_date,type,authorships,primary_location,cited_by_count'
    works = {}
    for aid in author_ids:
        page = 1
        while True:
            raw = curl(f'https://api.openalex.org/works?filter=author.id:{aid}&per-page=200&page={page}&select={select}')
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                sys.exit(f'OpenAlex returned something other than JSON for {aid} (rate limit?): {raw[:200]}')
            if 'results' not in d:
                sys.exit(f'OpenAlex error for {aid}: {str(d)[:300]}')
            for w in d['results']:
                works[w['id']] = simplify(w)
            if len(d['results']) < 200:
                break
            page += 1
        print(f'  OpenAlex {aid}: {len(works)} works so far')
    return list(works.values())


def simplify(w):
    loc = w.get('primary_location') or {}
    src = loc.get('source') or {}
    venue = src.get('display_name') or ''
    if venue.lower().startswith('arxiv'):
        venue = 'arXiv'
    return {
        'id': w['id'].rsplit('/', 1)[-1],
        'title': w.get('title') or '',
        'year': w.get('publication_year'),
        'date': w.get('publication_date'),
        'type': w.get('type'),
        'venue': venue,
        'venue_type': src.get('type'),
        'url': w.get('doi') or loc.get('landing_page_url') or w['id'],
        'cites': w.get('cited_by_count') or 0,
        'authors': [{'name': a['author'].get('display_name') or '',
                     'id': (a['author'].get('id') or '').rsplit('/', 1)[-1]}
                    for a in w.get('authorships', [])],
    }


SCHOLAR_UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'


def fetch_scholar(user, with_top):
    out = {}
    lists = (('recent', '&sortby=pubdate'), ('top', '')) if with_top else (('recent', '&sortby=pubdate'),)
    for key, extra in lists:
        page = curl(f'https://scholar.google.com/citations?user={user}&hl=en&pagesize=100{extra}', SCHOLAR_UA)
        parsed = parse_scholar(page)
        if not parsed['articles']:
            sys.exit('Google Scholar returned no articles (probably a CAPTCHA); keep the old data and try later.')
        out['metrics'] = parsed['metrics']
        out[key] = parsed['articles']
        time.sleep(5)
    out['fetched'] = datetime.date.today().isoformat()
    print(f'  Scholar {user}: {out["metrics"]}')
    return out


def parse_scholar(s):
    clean = lambda x: html.unescape(re.sub('<[^>]+>', '', x)).strip()
    nums = [int(x) for x in re.findall(r'gsc_rsb_std">(\d+)', s)]
    metrics = dict(zip(['citations', 'citations_recent', 'h_index', 'h_index_recent', 'i10', 'i10_recent'], nums))
    rows = []
    for r in re.findall(r'<tr class="gsc_a_tr">(.*?)</tr>', s, re.S):
        t = re.search(r'class="gsc_a_at"[^>]*>(.*?)</a>', r, re.S)
        grays = re.findall(r'<div class="gs_gray">(.*?)</div>', r, re.S)
        cites = re.search(r'class="gsc_a_ac[^"]*"[^>]*>(\d*)<', r)
        yr = re.search(r'class="gsc_a_h gsc_a_hc gs_ibl">(\d*)<', r)
        cid = re.search(r'citation_for_view=([^&"]+)', html.unescape(r))
        rows.append({
            'title': clean(t.group(1)) if t else '',
            'authors': clean(grays[0]) if grays else '',
            'venue': clean(grays[1]) if len(grays) > 1 else '',
            'cites': int(cites.group(1)) if cites and cites.group(1) else 0,
            'year': int(yr.group(1)) if yr and yr.group(1) else None,
            'url': (f'https://scholar.google.com/citations?view_op=view_citation&hl=en'
                    f'&user={cid.group(1).split(":")[0]}&citation_for_view={cid.group(1)}') if cid else None,
        })
    return {'metrics': metrics, 'articles': rows}


def fetch(cfg):
    print('Fetching OpenAlex works ...')
    data = {'generated': datetime.date.today().isoformat(),
            'openalex_works': fetch_openalex(cfg['faculty_openalex_ids']),
            'scholar': {}}
    for m in cfg['members']:
        if uses_own_profile(m):
            print(f'Fetching Google Scholar profile for {m["name"]} ...')
            data['scholar'][m['slug']] = fetch_scholar(m['scholar_id'], 'faculty' in m['groups'])
    PUBS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n')
    print(f'Wrote {PUBS.relative_to(ROOT)}')


# --------------------------------------------------------------------------- matching

def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z ]', ' ', s).split()


SKIP_TYPES = {'erratum', 'retraction', 'peer-review', 'dataset', 'software'}
# Whole titles that are front/back matter, plus 'Message from the chairs'-style items.
JUNK_TITLE = re.compile(r'^\s*((front|back) matter|(table of )?contents|index|preface|title page|cover|'
                        r'editorial board|list of reviewers)\s*$|^\s*message from\b', re.I)
CJK = re.compile(r'[぀-ヿ㐀-鿿가-힯]')


def dedupe(works):
    """One record per title; prefer a journal/conference record over a repository/preprint one."""
    best = {}
    for w in works:
        if not w['title'] or w['type'] in SKIP_TYPES or CJK.search(w['title']) or JUNK_TITLE.match(w['title']):
            continue
        key = ''.join(norm(w['title']))[:150]
        score = (w['venue_type'] not in (None, 'repository'), w['cites'], w['year'] or 0)
        if key not in best or score > best[key][0]:
            best[key] = (score, w)
    return [w for _, w in best.values()]


def build_matcher(members):
    by_id, by_name = {}, {}
    for m in members:
        for i in m.get('openalex_ids', []):
            by_id[i] = m['slug']
        for a in m.get('aliases', []) + [m['name']]:
            by_name[' '.join(norm(a))] = m['slug']

    def match(author):
        return by_id.get(author['id']) or by_name.get(' '.join(norm(author['name'])))
    return match


# --------------------------------------------------------------------------- rendering

def header(title, current):
    """Page start. The head and site header come from partials/ (filled in by tools/partials.py)."""
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<!-- BEGIN partial:head title="{attr(title)}" -->
<!-- END partial:head -->
</head>
<body>
<!-- BEGIN partial:header nav="{current}" -->
<!-- END partial:header -->

  <main>
    <div class="wrap">
<!-- Generated by tools/build.py from data/members.json. Do not edit by hand. -->
'''


FOOTER = '''    </div>
  </main>

<!-- BEGIN partial:footer -->
<!-- END partial:footer -->
</body>
</html>
'''


CURRENT = {'faculty', 'phd', 'ms'}


def uses_own_profile(m):
    """Faculty and current students show their own Scholar profile; graduates show lab papers only."""
    return bool(m.get('scholar_id')) and bool(CURRENT & set(m['groups']))


SURNAME_PREFIXES = {'al', 'el', 'de', 'del', 'della', 'di', 'da', 'van', 'von', 'der', 'le', 'la', 'bin', 'abu'}


def sort_name(m):
    """Surname first, for alphabetical lists. 'sort_name' in members.json overrides the guess."""
    if m.get('sort_name'):
        return m['sort_name'].lower()
    parts = m['name'].split()
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in SURNAME_PREFIXES:
        i -= 1
    return ' '.join(parts[i:] + parts[:i]).lower()


def alphabetical(members):
    return sorted(members, key=sort_name)


DEGREE_FIELDS = ('year', 'thesis', 'institution', 'co_advisor')


def in_group(m, gid):
    """The member as listed in one group: "by_group" in members.json holds the year, thesis etc. of a second
    degree, e.g. {"ms-grad": {"year": "2018"}} for a PhD graduate who also did an MS in the lab."""
    extra = m.get('by_group', {}).get(gid)
    if extra is None:
        return m
    return {**{k: v for k, v in m.items() if k not in DEGREE_FIELDS}, **extra}


def display_name(m):
    return f'{m["honorific"]}&nbsp;{esc(m["name"])}' if m.get('honorific') else esc(m['name'])


# One record format for papers from every source:
#   {title, year, date, venue, year_in_venue, url, cites, type, pdf, src, authors: [(name, member slug or None)]}

TYPE_LABELS = {'journal': 'Journal', 'conference': 'Conference', 'chapter': 'Book chapter', 'book': 'Book',
               'preprint': 'Preprint', 'thesis': 'Thesis', 'patent': 'Patent', 'editorial': 'Editorial'}
OA_TYPES = {'conference-paper': 'conference', 'conference-abstract': 'conference', 'book-chapter': 'chapter',
            'reference-entry': 'chapter', 'book': 'book', 'preprint': 'preprint', 'review': 'journal',
            'dissertation': 'thesis', 'editorial': 'editorial'}


def oa_type(w):
    if w['type'] in OA_TYPES:
        return OA_TYPES[w['type']]
    if w['venue_type'] == 'repository':
        return 'preprint'
    if w['venue_type'] in ('conference', 'book series'):
        return 'conference'
    if w['type'] in ('article', 'paratext') and w['venue_type'] in ('journal', None):
        return 'journal'
    return ''


def gs_type(venue):
    v = venue.lower()
    if any(k in v for k in ('arxiv', 'ssrn', 'biorxiv', 'medrxiv', 'preprint')):
        return 'preprint'
    if 'patent' in v:
        return 'patent'
    if any(k in v for k in ('proceedings', 'conference', 'workshop', 'symposium', 'meeting', 'findings of')):
        return 'conference'
    if any(k in v for k in ('journal', 'transactions', 'letters', 'review')) or re.search(r'\d+ \(\d+\)', v):
        return 'journal'
    if any(k in v for k in ('press', 'taylor & francis', 'routledge')):
        return 'book'
    return ''


# Hosts that no longer exist (the old UCCS CS web server). Papers linked there are shown without a link.
DEAD_URL_PREFIXES = ('http://www.cs.uccs.edu/~', 'https://www.cs.uccs.edu/~', 'http://cs.uccs.edu/~', 'https://cs.uccs.edu/~')


def live_url(url):
    return None if not url or url.startswith(DEAD_URL_PREFIXES) else url


def as_year(y):
    """Years from the data files may be numbers or strings; anything else becomes None."""
    try:
        return int(y) if y not in (None, '') else None
    except (TypeError, ValueError):
        return None


def from_openalex(w, match):
    return {'title': w['title'], 'year': w['year'], 'date': w.get('date'), 'venue': w['venue'], 'year_in_venue': False,
            'url': live_url(w['url']),
            'cites': w['cites'], 'type': oa_type(w), 'pdf': None, 'src': 'openalex',
            'authors': [(a['name'], match(a)) for a in w['authors']]}


def from_scholar(a):
    names = [n.strip() for n in a['authors'].split(',') if n.strip()]
    return {'title': a['title'], 'year': a['year'], 'venue': a['venue'], 'year_in_venue': bool(a['year']),
            'url': a['url'], 'cites': a['cites'], 'type': gs_type(a['venue']), 'pdf': None, 'src': 'scholar',
            'authors': [(n, SCHOLAR_NAMES.get(n)) for n in names]}


def from_manual(x, match):
    year = as_year(x.get('year')) or as_year(str(x.get('date', ''))[:4])
    return {'title': x['title'], 'year': year, 'date': x.get('date'), 'venue': x.get('venue', ''), 'year_in_venue': False,
            'url': x.get('url'), 'cites': 0, 'type': x.get('type', ''), 'pdf': x.get('pdf'), 'src': 'manual',
            'authors': [(n, match({'name': n, 'id': ''})) for n in x.get('authors', [])]}


def title_key(t):
    return ''.join(norm(t))[:150]


def same_paper(k1, k2):
    """Equal titles, or one is a truncated form of the other (Scholar truncates long titles)."""
    if k1 == k2:
        return True
    short, long_ = sorted((k1, k2), key=len)
    return len(short) >= 30 and long_.startswith(short)


def merge(records):
    """Drop duplicates. Earlier records win (pass the best source first), except that a longer
    title from the same source replaces a truncated one. Citation counts keep the maximum."""
    kept = []
    for r in records:
        k = title_key(r['title'])
        for i, e in enumerate(kept):
            if same_paper(k, title_key(e['title'])):
                if e['src'] == r['src'] and len(k) > len(title_key(e['title'])):
                    r = dict(r, cites=max(r['cites'], e['cites']))
                    kept[i] = r
                else:
                    e['cites'] = max(e['cites'], r['cites'])
                break
        else:
            kept.append(dict(r))
    return kept


def apply_overrides(records, ov, match, include_added=lambda rec: True):
    out = []
    hidden = [title_key(t) for t in ov.get('hide', [])]
    for r in records:
        k = title_key(r['title'])
        if any(same_paper(k, h) or k.startswith(h) for h in hidden):
            continue
        for u in ov.get('update', []):
            if k.startswith(title_key(u['title'])):
                r.update({f: v for f, v in u.items() if f not in ('title', 'rename', 'authors')})
                if 'rename' in u:
                    r['title'] = u['rename']
                if 'authors' in u:
                    r['authors'] = [(n, match({'name': n, 'id': ''})) for n in u['authors']]
                if 'year' in u:
                    r['year'] = as_year(u['year'])
                    r['date'] = u.get('date')          # the old date belongs to the old year
                elif 'date' in u:
                    r['year'] = as_year(str(u['date'])[:4])
                if 'year' in u or 'venue' in u:
                    r['year_in_venue'] = False
        out.append(r)
    added = [from_manual(x, match) for x in ov.get('add', [])]
    return merge(out + [a for a in added if include_added(a)])


def sort_date(r):
    """'YYYY-MM-DD' when the full date is known; otherwise 'YYYY-00-00', which sorts after the dated
    papers of that year (Scholar gives only a year)."""
    if r.get('date') and r['year'] and str(r['date']).startswith(str(r['year'])):
        return str(r['date'])
    return f'{r["year"]:04d}-00-00' if r['year'] else '0000-00-00'


def by_date(records):
    """Newest first. Ties keep their order, so Scholar's own date order survives within a year."""
    return sorted(records, key=sort_date, reverse=True)


def render_pub(r, self_slug=None, prefix=''):
    names = []
    for n, slug in r['authors']:
        if slug and slug == self_slug:
            names.append(f'<strong>{esc(n)}</strong>')
        elif slug:
            names.append(f'<a href="{prefix}people/{slug}.html">{esc(n)}</a>')
        else:
            names.append(esc(n))
    authors = ', '.join(names)
    if authors and not authors.endswith('.'):
        authors += '.'
    title = (f'<a class="pub-title" href="{attr(r["url"])}">{esc(r["title"])}</a>' if r.get('url')
             else f'<span class="pub-title">{esc(r["title"])}</span>')
    venue = f' <span class="pub-venue">{esc(r["venue"])}</span>' if r['venue'] else ''
    year = f' {r["year"]}.' if r['year'] and not r['year_in_venue'] else ''
    tag = f' <span class="pub-type">{TYPE_LABELS[r["type"]]}</span>' if r['type'] in TYPE_LABELS else ''
    pdf = f' <a class="pub-pdf" href="{prefix}{attr(r["pdf"])}">PDF</a>' if r.get('pdf') else ''
    return f'<li>{title}<br><span class="pub-authors">{authors}</span>{venue}{year}{tag}{pdf}</li>'


def render_scholar(a, self_slug=None, prefix=''):
    return render_pub(from_scholar(a), self_slug, prefix)


def pub_list(items):
    """Every paper list on the site uses this markup."""
    return '      <ul class="pubs">\n' + '\n'.join(f'        {i}' for i in items) + '\n      </ul>\n'


def links_html(m):
    # The Google Scholar link is shown at the end of every member page instead (see member_page).
    parts = [f'<a href="{attr(u)}">{esc(k)}</a>' for k, u in m.get('links', {}).items() if k != 'Google Scholar']
    if m.get('email'):
        parts.insert(0, f'<a href="mailto:{attr(m["email"])}">{esc(m["email"])}</a>')
    return ' &middot; '.join(parts)


def scholar_matches(m, scholar):
    """Entries on any member's Scholar profile whose author list names this member."""
    names = set(m.get('scholar_names', []))
    seen, out = set(), []
    own = scholar.get(m['slug'], {}) if uses_own_profile(m) else {}
    pools = [own.get('recent', [])] + [v.get(k, []) for slug, v in scholar.items() if slug != m['slug'] for k in ('recent', 'top')]
    for i, pool in enumerate(pools):
        for a in pool:
            authors = {x.strip() for x in a['authors'].split(',')}
            if i == 0 or names & authors:
                key = title_key(a['title'])
                if key not in seen:
                    seen.add(key)
                    out.append(a)
    return out


def member_pubs(m, works, match, scholar, ov):
    """All papers naming this member: OpenAlex first (full author lists), then Scholar, then manual additions."""
    recs = [from_openalex(w, match) for w in works if any(match(a) == m['slug'] for a in w['authors'])]
    recs += [from_scholar(a) for a in scholar_matches(m, scholar)]
    recs = apply_overrides(merge(recs), ov, match,
                           include_added=lambda r: any(slug == m['slug'] for _, slug in r['authors']))
    return by_date(recs)


def stats_block(mt):
    out = '      <div class="stats">\n'
    for v, label in ((mt.get('citations'), 'citations'), (mt.get('h_index'), 'h-index'), (mt.get('i10'), 'i10-index')):
        if v is not None:
            out += f'        <div class="stat"><span class="stat-num">{v:,}</span><span class="stat-label">{label}</span></div>\n'
    return out + '      </div>\n'


def member_page(m, cfg, groups, works, match, scholar, ov):
    p = '../'
    out = [header(m['name'], 'people.html')]
    out.append(f'      <p class="breadcrumb"><a href="{p}people.html">People</a> &rsaquo; {esc(m["name"])}</p>\n')
    out.append('      <header class="member-head">\n')
    out.append(f'        <h1>{display_name(m)}</h1>\n')
    roles = list(dict.fromkeys(groups[g].get('role', groups[g]['label']) for g in m['groups']))
    out.append(f'        <p class="member-role">{m.get("title") or " &middot; ".join(roles)}</p>\n')
    if m.get('affiliation'):
        out.append(f'        <p class="member-meta">{m["affiliation"]}</p>\n')
    if m.get('office') or m.get('phone'):
        bits = [x for x in (m.get('office') and f'Office: {m["office"]}', m.get('phone') and f'Phone: {m["phone"]}') if x]
        out.append(f'        <p class="member-meta">{" &middot; ".join(bits)}</p>\n')
    if links_html(m):
        out.append(f'        <p class="member-links">{links_html(m)}</p>\n')
    out.append('      </header>\n')

    facts = []
    degrees = [g for g in m['groups'] if groups[g].get('degree')]
    if len(degrees) > 1:    # e.g. an MS and a PhD in the lab: one line per degree
        done = [(groups[g]['degree'], in_group(m, g)) for g in degrees]
        facts.append('<dt>Graduated</dt><dd>' + '; '.join(f'{d} {esc(x["year"])}' for d, x in done if x.get('year')) + '</dd>')
        facts += [f'<dt>{d} thesis</dt><dd><em>{esc(x["thesis"])}</em></dd>' for d, x in done if x.get('thesis')]
    else:
        if m.get('year'):
            facts.append(f'<dt>Graduated</dt><dd>{esc(m["year"])}</dd>')
        if m.get('thesis'):
            facts.append(f'<dt>Thesis</dt><dd><em>{esc(m["thesis"])}</em></dd>')
    if m.get('institution'):
        facts.append(f'<dt>Institution</dt><dd>{esc(m["institution"])}</dd>')
    if m.get('co_advisor'):
        facts.append(f'<dt>Co-advisor</dt><dd>{esc(m["co_advisor"])}</dd>')
    if facts:
        out.append('      <dl class="facts">\n        ' + '\n        '.join(facts) + '\n      </dl>\n')
    if m.get('note'):
        out.append(f'      <p>{m["note"]}</p>\n')
    out.append('      <h2>About</h2>\n')
    paras = [x for x in m.get('bio', []) if x.strip()]
    if paras:
        out += [f'      <p>{para}</p>\n' for para in paras]
    else:
        out.append('      <!-- Placeholder: add paragraphs to "bio" for this member in data/members.json -->\n'
                   '      <p class="bio-placeholder"></p>\n')
    if m.get('interests'):
        out.append('      <h2>Research Interests</h2>\n      <dl class="interests">\n')
        out += [f'        <dt>{esc(k)}</dt><dd>{esc(v)}</dd>\n' for k, v in m['interests']]
        out.append('      </dl>\n')
    for key, label in (('positions', 'Positions'), ('books', 'Books'), ('awards', 'Selected Awards')):
        if m.get(key):
            out.append(f'      <h2>{label}</h2>\n      <ul>\n')
            out += [f'        <li>{x}</li>\n' for x in m[key]]
            out.append('      </ul>\n')

    gs = scholar.get(m['slug']) if uses_own_profile(m) else None
    profile = m.get('links', {}).get('Google Scholar')
    out.append('      <h2>Publications</h2>\n')
    if 'faculty' in m['groups'] and gs:
        out.append(stats_block(gs['metrics']))
        out.append('      <h3>Recent</h3>\n' + pub_list([render_scholar(a, m['slug'], p) for a in gs['recent'][:15]]))
        out.append('      <h3>Most cited</h3>\n' + pub_list([render_scholar(a, m['slug'], p) for a in gs['top'][:10]]))
        students = {s['slug'] for s in cfg['members'] if 'faculty' not in s['groups']}
        both = lambda r: (any(s == m['slug'] for _, s in r['authors']) and any(s in students for _, s in r['authors']))
        lab = [from_openalex(w, match) for w in works]
        lab = by_date([r for r in apply_overrides(merge(lab), ov, match, include_added=both) if both(r)])
        if lab:
            out.append(f'      <h3>With LINC Lab students ({len(lab)})</h3>\n')
            out.append(pub_list([render_pub(r, m['slug'], p) for r in lab]))
    else:
        items = member_pubs(m, works, match, scholar, ov)
        if items:
            out.append(pub_list([render_pub(r, m['slug'], p) for r in items]))
        else:
            out.append('      <p class="note">No publications listed yet.</p>\n')
    # Link to the member's Google Scholar profile, or an author search when no profile is known.
    if profile:
        out.append(f'      <p class="scholar-link"><a href="{attr(profile)}">Google Scholar profile</a></p>\n')
    else:
        q = m['name'].replace(' ', '+')
        out.append(f'      <p class="scholar-link"><a href="https://scholar.google.com/citations?view_op=search_authors&amp;mauthors={attr(q)}">'
                   f'Search Google Scholar for {esc(m["name"])}</a></p>\n')
    out.append(FOOTER)
    return ''.join(out)


def roster(ms, show_year=True):
    """A People page list: name, then thesis, year (unless listed under a year heading), institution, co-advisor."""
    out = ['      <ul class="roster">\n']
    for m in ms:
        detail = ''
        if m.get('thesis'):
            detail += f' &mdash; <em>{esc(m["thesis"])}</em>'
        if show_year and m.get('year'):
            detail += f'{"," if m.get("thesis") else " &mdash;"} {esc(m["year"])}'
        extra = '; '.join(x for x in (m.get('institution'), m.get('co_advisor') and f'co-advised with {m["co_advisor"]}') if x)
        if extra:
            detail += f' <span class="note">({esc(extra)})</span>'
        out.append(f'        <li><a href="people/{m["slug"]}.html">{esc(m["name"])}</a>{detail}</li>\n')
    out.append('      </ul>\n')
    return ''.join(out)


def people_page(cfg, groups):
    out = [header('People', 'people.html')]
    out.append('      <h1>People</h1>\n')
    for g in cfg['groups']:
        ms = alphabetical(m for m in cfg['members'] if g['id'] in m['groups'])
        if not ms:
            continue
        out.append(f'\n      <h2>{esc(g["label"])}</h2>\n')
        if g.get('note'):
            out.append(f'      <p class="note">{g["note"]}</p>\n')
        if g['id'] == 'faculty':
            out.append('      <div class="cards">\n')
            for m in ms:
                out.append(f'        <a class="card" href="people/{m["slug"]}.html">\n'
                           f'          <h3>{display_name(m)}</h3>\n'
                           f'          <p>{m.get("title", "")}</p>\n'
                           f'        </a>\n')
            out.append('      </div>\n')
            continue
        ms = [in_group(m, g['id']) for m in ms]
        if not g.get('degree'):           # current students: one list
            out.append(roster(ms))
            continue
        # graduates: one list per year, newest first, with a row of links to each year
        years = {}
        for m in ms:
            years.setdefault(str(m.get('year') or 'Year unknown'), []).append(m)
        order = sorted((y for y in years if y.isdigit()), reverse=True) + [y for y in years if not y.isdigit()]
        anchor = lambda y: f'{g["id"]}-{y if y.isdigit() else "unknown"}'
        out.append('      <nav class="year-nav" aria-label="Jump to year">\n'
                   + ''.join(f'        <a href="#{anchor(y)}">{esc(y)}</a>\n' for y in order) + '      </nav>\n')
        for y in order:
            out.append(f'      <h3 id="{anchor(y)}">{esc(y)} <span class="count">({len(years[y])})</span></h3>\n')
            out.append(roster(years[y], show_year=False))
    if cfg.get('hidden_legacy_roster'):
        safe = [x.replace('--', '- -') for x in cfg['hidden_legacy_roster']]   # '--' would end the comment early
        out.append('\n      <!-- Former roster from the legacy site, hidden:\n        '
                   + '\n        '.join(safe) + '\n      -->\n')
    out.append(FOOTER)
    return ''.join(out)


def replace_block(s, name, block):
    begin, end = f'<!-- BEGIN generated:{name} -->', f'<!-- END generated:{name} -->'
    if begin not in s:
        return s
    return re.sub(re.escape(begin) + '.*?' + re.escape(end), lambda _: begin + '\n' + block + '      ' + end, s, flags=re.S)


def principal(cfg):
    """The lab PI: the first faculty member."""
    return next((m for m in cfg['members'] if 'faculty' in m['groups']), None)


def inject_home(cfg, scholar):
    idx = ROOT / 'index.html'
    s = idx.read_text()
    team = ''
    for g in cfg['groups']:
        ms = alphabetical(m for m in cfg['members'] if g['id'] in m['groups'])
        if g['id'] == 'faculty':
            team += '      <div class="cards">\n' + ''.join(
                f'        <a class="card" href="people/{m["slug"]}.html"><h3>{display_name(m)}</h3><p>{m.get("title", "")}</p></a>\n'
                for m in ms) + '      </div>\n'
        elif g['id'] in ('phd', 'ms') and ms:
            team += (f'      <h3>{esc(g["label"])}</h3>\n      <ul class="chips">\n'
                     + ''.join(f'        <li><a href="people/{m["slug"]}.html">{esc(m["name"])}</a></li>\n' for m in ms)
                     + '      </ul>\n')
    team += '      <p><a href="people.html">Everyone, including graduates &rarr;</a></p>\n'
    s = replace_block(s, 'team', team)
    pi = principal(cfg)
    gs = scholar.get(pi['slug']) if pi else None
    if gs:
        lab = [a for a in gs['recent']
               if any(SCHOLAR_NAMES.get(n.strip()) not in (None, pi['slug']) for n in a['authors'].split(','))]
        block = pub_list([render_scholar(a) for a in lab[:6]])
        block += (f'      <p class="note">Recent papers with current or former lab members, from '
                  f'<a href="people/{pi["slug"]}.html">{display_name(pi)}&rsquo;s</a> Google Scholar profile, '
                  f'retrieved {gs["fetched"]}.</p>\n')
        s = replace_block(s, 'recent-publications', block)
    idx.write_text(s)


def publications_block(cfg, works, match, scholar, ov, generated):
    """Every lab paper: all faculty papers (OpenAlex + Scholar) plus current students' own Scholar profiles."""
    faculty = [m['slug'] for m in cfg['members'] if 'faculty' in m['groups']]
    current = [m['slug'] for m in cfg['members'] if set(m['groups']) & {'phd', 'ms'}]
    recs = [from_openalex(w, match) for w in works]
    for slug in faculty:
        gs = scholar.get(slug, {})
        recs += [from_scholar(a) for a in gs.get('recent', []) + gs.get('top', [])]
    for slug in current:
        recs += [from_scholar(a) for a in scholar.get(slug, {}).get('recent', [])]
    recs = by_date(apply_overrides(merge(recs), ov, match))

    groups = {}
    for r in recs:
        y = r['year']
        key = (str(y), f'y{y}') if y and y >= 2000 else (('Before 2000', 'y-before-2000') if y else ('Year unknown', 'y-unknown'))
        groups.setdefault(key, []).append(r)
    counts = {}
    for r in recs:
        counts[r['type']] = counts.get(r['type'], 0) + 1
    noun = {'Journal': ('journal article', 'journal articles'), 'Conference': ('conference paper', 'conference papers'),
            'Book chapter': ('book chapter', 'book chapters'), 'Book': ('book', 'books'), 'Preprint': ('preprint', 'preprints'),
            'Thesis': ('thesis', 'theses'), 'Patent': ('patent', 'patents'), 'Editorial': ('editorial', 'editorials')}
    parts = [f'{counts[t]} {noun[TYPE_LABELS[t]][counts[t] != 1]}' for t in TYPE_LABELS if counts.get(t)]
    years = [r['year'] for r in recs if r['year']]
    if not recs:
        return '      <p class="note">No publications yet.</p>\n', 0, recs
    span = f', {min(years)}&ndash;{max(years)}' if years else ''

    out = [f'      <p class="pub-summary"><strong>{len(recs)} publications</strong>{span}: '
           f'{", ".join(parts)}{", and " + str(counts[""]) + " other" + ("s" if counts[""] != 1 else "") if counts.get("") else ""}.</p>\n']
    out.append('      <nav class="year-nav" aria-label="Jump to year">\n'
               + ''.join(f'        <a href="#{gid}">{label}</a>\n' for label, gid in groups)
               + '      </nav>\n')
    for (label, gid), rs in groups.items():
        out.append(f'\n      <h2 id="{gid}">{label} <span class="count">({len(rs)})</span></h2>\n')
        out.append(pub_list([render_pub(r) for r in rs]))
    pi = principal(cfg)
    pi_scholar = pi and pi.get('links', {}).get('Google Scholar')
    see_also = (f' See also <a href="{attr(pi_scholar)}">{display_name(pi)}&rsquo;s Google Scholar profile</a>.'
                if pi_scholar else '')
    out.append(f'\n      <p class="note">Compiled from <a href="https://openalex.org/">OpenAlex</a> and Google Scholar profiles '
               f'(the PI&rsquo;s and current students&rsquo;), retrieved {generated}. '
               f'Names of lab members link to their pages.{see_also}</p>\n')
    return ''.join(out), len(recs), recs


def check_data(cfg, works, scholar, ov, match):
    """Stop on errors in members.json; warn about corrections that match no paper or several."""
    errors, warnings = [], []
    group_ids = {g['id'] for g in cfg['groups']}
    seen, names, ids = {}, {}, {}
    for m in cfg['members']:
        for field in ('slug', 'name', 'groups'):
            if not m.get(field):
                errors.append(f'member {m.get("slug") or m.get("name")!r} has no "{field}"')
        if m.get('slug') in seen:
            errors.append(f'duplicate slug {m["slug"]!r}')
        seen[m.get('slug')] = m
        errors += [f'{m.get("slug")}: unknown group {g!r}' for g in m.get('groups', []) if g not in group_ids]
        for n in m.get('scholar_names', []):
            if names.setdefault(n, m['slug']) != m['slug']:
                errors.append(f'scholar name {n!r} is used by both {names[n]} and {m["slug"]}')
        for i in m.get('openalex_ids', []):
            if ids.setdefault(i, m['slug']) != m['slug']:
                errors.append(f'OpenAlex id {i} is used by both {ids[i]} and {m["slug"]}')
    if errors:
        sys.exit('data/members.json has errors:\n  ' + '\n  '.join(errors))

    recs = [from_openalex(w, match) for w in works]
    for v in scholar.values():
        recs += [from_scholar(a) for a in v.get('recent', []) + v.get('top', [])]
    keys = [title_key(r['title']) for r in merge(recs)]
    for u in ov.get('update', []):
        n = sum(k.startswith(title_key(u['title'])) for k in keys)
        if n != 1:
            warnings.append(f'"update" for {u["title"]!r} matches {n} papers (expected 1)')
    for h in ov.get('hide', []):
        if not any(k.startswith(title_key(h)) for k in keys):
            warnings.append(f'"hide" for {h!r} matches no paper')
    for w in warnings:
        print(f'warning: data/publication_overrides.json: {w}')


PAPERS_BLOCK = re.compile(r'(<!-- BEGIN generated:papers titles="([^"]*)" -->).*?(<!-- END generated:papers -->)', re.S)


def inject_paper_lists(records):
    """Fill <!-- BEGIN generated:papers titles="Title one|Title two" --> blocks on hand-written pages.
    Each title is the start of a paper's title (case and punctuation ignored); papers are listed newest first."""
    for path in sorted(ROOT.glob('*.html')):
        text = path.read_text()
        if 'generated:papers' not in text:
            continue

        def fill(m):
            chosen = []
            for t in filter(None, (x.strip() for x in m.group(2).split('|'))):
                hits = [r for r in records if title_key(r['title']).startswith(title_key(t))]
                if len(hits) != 1:
                    sys.exit(f'{path.name}: generated:papers title {t!r} matches {len(hits)} papers (expected 1)')
                chosen.append(hits[0])
            return m.group(1) + '\n' + pub_list([render_pub(r) for r in by_date(chosen)]) + '      ' + m.group(3)
        path.write_text(PAPERS_BLOCK.sub(fill, text))


def build():
    cfg = json.loads(MEMBERS.read_text())
    pubs = json.loads(PUBS.read_text())
    ov = json.loads(OVERRIDES.read_text()) if OVERRIDES.exists() else {}
    groups = {g['id']: g for g in cfg['groups']}
    works = dedupe(pubs['openalex_works'])
    match = build_matcher(cfg['members'])
    SCHOLAR_NAMES.clear()
    SCHOLAR_NAMES.update({n: m['slug'] for m in cfg['members'] for n in m.get('scholar_names', [])})
    check_data(cfg, works, pubs['scholar'], ov, match)
    PEOPLE_DIR.mkdir(exist_ok=True)
    for f in PEOPLE_DIR.glob('*.html'):
        f.unlink()
    for m in cfg['members']:
        page = member_page(m, cfg, groups, works, match, pubs['scholar'], ov)
        (PEOPLE_DIR / f'{m["slug"]}.html').write_text(page)
    (ROOT / 'people.html').write_text(people_page(cfg, groups))
    inject_home(cfg, pubs['scholar'])
    block, n, all_records = publications_block(cfg, works, match, pubs['scholar'], ov, pubs['generated'])
    inject_paper_lists(all_records)
    pub_page = ROOT / 'publications.html'
    pub_page.write_text(replace_block(pub_page.read_text(), 'publications', block))
    print(f'Built the publications list ({n} papers).')
    print(f'Built people.html and {len(cfg["members"])} member pages from {len(works)} unique works.')
    partials.expand_all()
    print('Filled shared partials on all pages.')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fetch', action='store_true', help='refresh data/publications.json from OpenAlex and Google Scholar')
    args = ap.parse_args()
    if args.fetch:
        fetch(json.loads(MEMBERS.read_text()))
    build()
