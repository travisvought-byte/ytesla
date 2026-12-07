# YTESLA

An independent, sourced owner's guide to Tesla vehicles: buying new and used, real running costs, charging,
the safety and recall record, plain-language how-tos, older drivers, home batteries, jobs and side income.
Not affiliated with Tesla, Inc.

Static site on GitHub Pages. Every page is plain HTML at the repo root with relative links, served
on its own domain, https://whytesla.org/.

## How it's built

- `src/pages/<slug>.html`: page bodies. Each starts with `<!--meta {"title": ..., "description": ...}-->`.
- `data/sources.json`: every citation, as `key: [publisher, title, url, date published or ""]`, with `_read`
  for the date the sources were read.
- `data/nhtsa.json`: Tesla recalls, complaint counts and investigations, written by `scripts/refresh_nhtsa.py`
  from NHTSA's public flat files.
- `data/site.json`: `{"preview": false, "domain": "whytesla.org"}`. With `preview` true every page is `noindex`.
- `scripts/build.py` writes the `*.html` files at the root, `robots.txt`, and (after launch) `CNAME` and
  `sitemap.xml`. `scripts/check.py` checks headings, links and anchors, labels, contrast, GoatCounter and that no
  ad code slipped in.

Tokens inside page bodies:

| Token | Becomes |
|---|---|
| `[[src:key1,key2]]` | numbered citations plus a "Sources for this page" list |
| `[[icon:name]]` | an inline SVG icon from `assets/icons.svg` (decorative, hidden from screen readers) |
| `[[recalls]]` | the recall, complaint and investigation tables |
| `[[nhtsa-date]]` | the date the NHTSA data was pulled |
| `[[all-sources]]` | the full source list |

```
python3 scripts/build.py          # rebuild
python3 scripts/build.py --check  # fail if the built pages are out of date
python3 scripts/check.py          # accessibility, links, data checks
```

## Updating facts

1. Read the primary source. Add or update its entry in `data/sources.json` and bump `_read` to the day you read it.
2. Edit the page in `src/pages/`, citing it with `[[src:key]]`.
3. Run the build and the checks, then commit.

Rules: cite a primary source where one exists (federal data, Tesla's manuals and support pages, crash-test bodies,
courts); use press only when the primary page can't be read, and name it. Show good and bad results side by side.
No advertising code. Label any referral or affiliate link where it appears.

## NHTSA refresh

`.github/workflows/refresh-nhtsa.yml` runs on the 3rd of each month, pulls the data, rebuilds, checks and commits.
It can also be run by hand from the Actions tab.

## Launch on a domain

The site is set for **whytesla.org** (`data/site.json`: `{"preview": false, "domain": "whytesla.org"}`). The
build writes `CNAME`, canonical links, `sitemap.xml` and an open `robots.txt`. To change the domain, edit that
file and rebuild.

Going live, in GitHub's recommended order (docs.github.com, "Managing a custom domain for your GitHub Pages site"):

1. Buy the domain.
2. Repo Settings › Pages: Deploy from a branch, `main`, `/ (root)`. Under Custom domain, confirm `whytesla.org`
   (type it and Save if blank).
3. At the domain's DNS: four `A` records for `@` to `185.199.108.153`, `185.199.109.153`, `185.199.110.153`,
   `185.199.111.153`, and a `CNAME` for `www` to `travisvought-byte.github.io`.
4. Back in Settings › Pages, tick Enforce HTTPS once it's offered (can take up to 24 hours).
