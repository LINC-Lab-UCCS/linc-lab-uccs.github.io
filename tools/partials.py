#!/usr/bin/env python3
"""Fill shared sections ("partials") into every page of the site.

A page marks where a partial goes with a pair of comments:

    <!-- BEGIN partial:header nav="projects.html" -->
    ...anything here is replaced...
    <!-- END partial:header -->

Running this script replaces whatever is between the comments with partials/<name>.html.
The comments stay, so the script can run again after the partial changes.

Inside a partial file, {{ name }} is a variable:
    {{ root }}        relative path from the page to the site root: "" or "../"
    {{ page_title }}  "<title> | LINC Lab", or "LINC Lab" when the page has no title argument
    {{ <arg> }}       any argument written in the BEGIN comment, e.g. title="Projects"

Special argument: nav="<file>.html" on the header partial marks that menu link as the current page.

    python3 tools/partials.py          # update all pages
    python3 tools/partials.py --check  # only report pages that are out of date (exit 1 if any)
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTIALS = ROOT / 'partials'
PAGE_GLOBS = ('*.html', 'people/*.html')

BLOCK = re.compile(r'(?P<begin><!-- BEGIN partial:(?P<name>[\w-]+)(?P<args>[^>]*?)-->)\n?'
                   r'.*?'
                   r'(?P<end>[ \t]*<!-- END partial:(?P=name) -->)', re.S)
ARG = re.compile(r'([\w-]+)="([^"]*)"')
VAR = re.compile(r'\{\{\s*([\w-]+)\s*\}\}')


def render(name, args, root, page):
    path = PARTIALS / f'{name}.html'
    if not path.exists():
        sys.exit(f'{page}: no partial named "{name}" (expected {path.relative_to(ROOT)})')
    values = {'root': root, **args}
    values['page_title'] = f'{args["title"]} | LINC Lab' if args.get('title') else 'LINC Lab'

    def var(m):
        if m.group(1) not in values:
            sys.exit(f'{page}: partial "{name}" uses {{{{ {m.group(1)} }}}}, but no value was given')
        return values[m.group(1)]

    out = VAR.sub(var, path.read_text())
    if args.get('nav'):
        link = f'<li><a href="{root}{args["nav"]}">'
        if link not in out:
            sys.exit(f'{page}: nav="{args["nav"]}" matches no menu link in partials/{name}.html')
        out = out.replace(link, link[:-1] + ' aria-current="page">', 1)
    return out if out.endswith('\n') else out + '\n'


def expand(text, root, page='page'):
    """Return text with every partial block filled in."""
    begins = re.findall(r'<!-- BEGIN partial:([\w-]+)', text)
    ends = re.findall(r'<!-- END partial:([\w-]+) -->', text)
    if sorted(begins) != sorted(ends):
        sys.exit(f'{page}: unbalanced partial markers (BEGIN {sorted(begins)} vs END {sorted(ends)})')

    def fill(m):
        args = dict(ARG.findall(m.group('args')))
        return m.group('begin') + '\n' + render(m.group('name'), args, root, page) + m.group('end')
    return BLOCK.sub(fill, text)


def pages():
    for pattern in PAGE_GLOBS:
        yield from sorted(ROOT.glob(pattern))


def expand_all(check=False):
    stale = []
    for path in pages():
        rel = path.relative_to(ROOT)
        root = '../' * (len(rel.parts) - 1)
        text = path.read_text()
        new = expand(text, root, str(rel))
        if new != text:
            stale.append(str(rel))
            if not check:
                path.write_text(new)
    return stale


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='report out-of-date pages without changing them')
    a = ap.parse_args()
    stale = expand_all(check=a.check)
    if a.check:
        print('\n'.join(f'out of date: {p}' for p in stale) or 'All pages are up to date.')
        sys.exit(1 if stale else 0)
    print(f'Updated {len(stale)} page(s).' + (f' {", ".join(stale)}' if stale else ''))
