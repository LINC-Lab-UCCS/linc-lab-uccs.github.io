# linc-lab-uccs.github.io

Website for the **LINC Lab** (Language Information and Computation) at the University of Colorado Colorado Springs.

Plain HTML and CSS: no build step, no JavaScript. GitHub Pages serves the files as they are.

## Structure

| File | Page |
| --- | --- |
| `index.html` | Home |
| `projects.html` | Projects list |
| `lexical-resources.html` | Project: Lexical Resources |
| `ppi-network-alignment.html` | Project: PPI Network Alignment |
| `ibnal.html` | IBNAL software documentation |
| `publications.html` | Publications |
| `people.html` | People |
| `css/style.css` | Shared stylesheet |
| `papers/` | PDFs linked from Publications |

Each page has its own copy of the header (nav) and footer. If you add a page, copy an existing one,
change the `<title>` and main content, and put `aria-current="page"` on the nav link that matches the page.

## Preview locally

```sh
python3 -m http.server 8000
# open http://localhost:8000
```

Content was migrated from the legacy site at <https://labs.uccs.edu/linclab/>.
