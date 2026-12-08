# linc-lab-uccs.github.io

Website for the **LINC Lab** (Language Information and Computation) at the University of Colorado Colorado Springs.

Plain HTML and CSS, with no JavaScript. GitHub Pages serves the committed files as they are. Shared sections and the
People pages are filled in by a small Python script (standard library only), which you run before committing.

## Structure

| Path | What it is |
| --- | --- |
| `index.html`, `projects.html`, `lexical-resources.html`, `ppi-network-alignment.html`, `ibnal.html`, `publications.html` | Hand-written pages (the paper list on `publications.html` is generated) |
| `people.html`, `people/*.html` | **Generated** from `data/members.json`; don't edit by hand |
| `partials/` | Shared sections used by every page: `head.html`, `header.html` (logo + menu), `footer.html` |
| `templates/page.html` | Starter file for a new page |
| `data/members.json` | Lab members: name, group, links, bio, and the IDs used to find their papers |
| `data/publications.json` | Cached paper data from OpenAlex and Google Scholar (written by the script) |
| `data/publication_overrides.json` | Hand corrections: fix, add or hide papers |
| `tools/build.py` | Rebuilds everything: people pages, home-page blocks, partials |
| `tools/partials.py` | Fills the partials only (`build.py` runs it too) |
| `css/style.css` | Shared stylesheet |
| `papers/` | PDFs linked from Publications |

## Shared sections (partials)

Pages mark where a shared section goes with a pair of comments:

```html
<!-- BEGIN partial:header nav="projects.html" -->
...filled in automatically...
<!-- END partial:header -->
```

To change the menu, footer or `<head>` on every page, edit the file in `partials/` and run:

```sh
python3 tools/build.py
```

Anything between `BEGIN` and `END` is overwritten, so edit the partial, not the copy inside a page.

- **Arguments:** `title="…"` on `partial:head` sets the browser-tab title (`Title | LINC Lab`; leave it out for
  just `LINC Lab`). `nav="…"` on `partial:header` marks that menu link as the current page.
- **Variables:** a partial can use `{{ root }}` (the path back to the site root, `""` or `"../"`), `{{ page_title }}`,
  and any argument from its `BEGIN` comment.
- **New shared section:** create `partials/<name>.html` and put `<!-- BEGIN partial:<name> -->` / `<!-- END partial:<name> -->`
  wherever it should appear.
- **New page:** copy `templates/page.html` to the site root, set `title` and `nav`, write the content, and run the build.
  To add it to the menu, add a link in `partials/header.html`.
- **Is everything up to date?** Run `python3 tools/partials.py --check`. It lists stale pages and exits with status 1,
  so it can also run in CI.

`index.html` (`team`, `recent-publications`) and `publications.html` (`publications`) also have `generated:` blocks.
The build fills them from the data files.

## Updating people

1. Edit `data/members.json`. Add, remove or move a person between groups (`phd`, `ms`, `phd-grad`, `ms-grad`).
   Useful fields:
   - `openalex_ids`: the person's OpenAlex author ID(s) (`A…`), used to find papers co-authored with Dr. Kalita.
   - `aliases`: other spellings of the name as they appear in papers.
   - `scholar_names`: the abbreviated name used in Google Scholar author lists, e.g. `"S Khapre"`.
   - `scholar_id`: the person's own Google Scholar profile ID (the `user=` part of the profile URL). For Dr. Kalita and
     current students, their page lists the papers on that profile. Graduates show only papers written with the lab;
     give them a `links` entry `"Google Scholar": "<profile URL>"` instead.
   - `year`, `thesis`, `institution`, `co_advisor`, `bio`, `links`: shown on the person's page.
   - `by_group`: for someone in two graduate groups, e.g. a PhD graduate who also did an MS in the lab. Keep the PhD
     details in `year`/`thesis` and put the other degree here: `"by_group": {"ms-grad": {"year": "2018"}}`.
   - `sort_name`: only if the alphabetical position is wrong. Lists are sorted by surname, and prefixes such as
     "Al" stay with the surname, so "Ali Al Shami" files under A.

   Each entry in `groups` has a `label` (the People page heading), a `role` (shown on member pages), and optionally a
   `degree` (`PhD`, `MS`) and a `note` shown under the heading. Empty groups (for example no current Master's
   students) are left off the People page.
2. Rebuild:

   ```sh
   python3 tools/build.py            # from cached data (no network)
   python3 tools/build.py --fetch    # refresh papers from OpenAlex and Google Scholar first
   ```

How papers are found: OpenAlex (open API) supplies every work by Dr. Kalita with full author lists. A member's papers are
the ones that list them as co-author. Google Scholar has no API and its robots.txt allows only individual profile pages,
so the script reads just the profile pages of members with a `scholar_id`. It never searches Scholar.
If Scholar returns a CAPTCHA, the script stops without changing the cached data.

## Publications

`publications.html` lists every paper, grouped by year: all of Dr. Kalita's papers (OpenAlex, plus the 200 entries
Google Scholar shows on his profile) and current students' own Scholar profiles. Duplicates are merged.
Member pages use the same data.

The automatic sources are sometimes wrong or incomplete. Fix them in `data/publication_overrides.json`, then run
`python3 tools/build.py`:

- **`update`:** fix a paper found automatically. `title` is the start of the paper's title, with case and punctuation
  ignored. You can set `rename`, `authors`, `venue`, `year`, `date`, `url`, `pdf` (e.g. `papers/foo.pdf`) or `type`
  (`journal`, `conference`, `chapter`, `book`, `preprint`, `thesis`, `patent`, `editorial`).
- **`add`:** a paper the sources miss, with `title`, `authors`, `venue`, `year` and optionally `date`, `url`, `pdf`, `type`.
- **`hide`:** titles to leave out.

Papers are listed newest first by publication date (from OpenAlex). Papers known only from Google Scholar have just a
year, so they come after the dated papers of that year. Set `date` (`YYYY-MM` or `YYYY-MM-DD`) in an `update` or `add`
entry to place one exactly. The exception is "Most cited" on the PI's page, which is ordered by citations.

To list chosen papers on a hand-written page (as the project pages do), add an empty block naming the start of each
title, separated by `|`, and run `python3 tools/build.py`:

```html
<!-- BEGIN generated:papers titles="Automatically constructing Wordnet Synsets|Creating Reverse Bilingual Dictionaries" -->
<!-- END generated:papers -->
```

The build fills it in the same format as the Publications page, newest first, and stops if a title matches no paper
or several.

## Preview locally

```sh
python3 tools/build.py
python3 -m http.server 8000
# open http://localhost:8000
```

Content was originally migrated from the legacy site at <https://labs.uccs.edu/linclab/>.
