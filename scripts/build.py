#!/usr/bin/env python3
"""Build the YTESLA site from src/pages/*.html, data/sources.json and data/nhtsa.json.

Page fragments start with a meta comment:
    <!--meta {"title": "...", "description": "...", "checked": "2026-12-07"}-->
Tokens inside fragments:
    [[src:key,key2]]  numbered source links; the page gets a "Sources for this page" list
    [[icon:name]]     inline icon from assets/icons.svg (decorative, hidden from screen readers)
    [[recalls]]       recall, complaint and investigation tables built from data/nhtsa.json
    [[all-sources]]   every source in data/sources.json
    [[nhtsa-date]]    the date data/nhtsa.json was pulled

Writes <slug>.html at the repo root (index.html for the home page).
    python3 scripts/build.py          build
    python3 scripts/build.py --check  fail if the built pages differ from what is committed
"""
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "pages"
DATA = ROOT / "data"
GOOGLE_VERIFY = "googleae90b5079bda9bbc.html"
INDEXNOW_KEY = "bf74b128b69954c457a39669cb6e5e04"

NAV = [
    ("buy", "Buy new"), ("used", "Buy used"), ("costs", "Costs"), ("charging", "Charging"),
    ("safety", "Safety record"), ("recalls", "Recalls"), ("how-to", "How-to"),
    ("jobs", "Jobs"), ("club", "Club"), ("help", "Get help"),
]
FOOTER = [
    ("Buying", [("buy", "Buy a new Tesla"), ("used", "Buy a used Tesla"), ("costs", "What it really costs"),
                ("charging", "Charging and battery")]),
    ("The record", [("safety", "Safety and reliability"), ("autopilot-fsd", "Autopilot and FSD"),
                    ("recalls", "Recalls and complaints"), ("sources", "All sources")]),
    ("Living with it", [("how-to", "Plain-language how-to"), ("older-drivers", "Older drivers and families"),
                        ("home-energy", "Backup batteries and quotes"), ("help", "Get help")]),
    ("Work and money", [("jobs", "Jobs and training"), ("money", "Make it pay"),
                        ("club", "Owners' club"), ("about", "About YTESLA")]),
]

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


def nice_date(iso):
    if not iso:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}", iso):
        return f"{MONTHS[int(iso[5:]) - 1][:3]} {iso[:4]}"
    try:
        d = dt.date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    return f"{MONTHS[d.month - 1][:3]} {d.day}, {d.year}" if len(iso) >= 10 else iso


def esc(s):
    return html.escape(str(s), quote=True)


def icon(name):
    return (f'<svg class="icon" aria-hidden="true" focusable="false">'
            f'<use href="assets/icons.svg#{esc(name)}"></use></svg>')


def load_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def source_line(key, src, read):
    pub, title, url, date = src
    bits = f'{esc(pub)}, <a href="{esc(url)}">{esc(title)}</a>'
    if date:
        bits += f", published {esc(nice_date(date))}"
    bits += f". Read {esc(nice_date(read))}."
    return bits


# ---------------------------------------------------------------- NHTSA tables

def model_slug(m):
    return re.sub(r"[^a-z0-9]+", "-", m.lower()).strip("-")


def model_label(m):
    return m.title().replace("Model ", "Model ").replace("Cybertruck", "Cybertruck")


def recalls_html(nh):
    if not nh or not nh.get("models"):
        return ('<div class="note"><p>The first pull of NHTSA data has not landed yet. '
                'Until it does, search your car on <a href="https://www.nhtsa.gov/recalls">NHTSA\'s recall '
                'lookup</a>.</p></div>')
    out = []
    models = nh["models"]
    recalls = nh.get("recalls", [])
    invs = nh.get("investigations", [])
    retrieved = nice_date(nh.get("retrieved", ""))

    # Summary by model
    out.append('<h2 id="by-model">Totals by model</h2>')
    out.append(f'<p>Counted from NHTSA\'s public records, pulled {esc(retrieved)}. A complaint is an owner\'s '
               'report to NHTSA; NHTSA does not check each one, and a high count can also mean more cars on '
               'the road. Use them to spot patterns, not to rank cars.</p>')
    out.append('<div class="table-wrap"><table><caption>Recalls and owner complaints by model</caption>'
               '<thead><tr><th scope="col">Model</th><th scope="col">Model years</th>'
               '<th scope="col" class="num">Recalls</th><th scope="col" class="num">Fixed by software</th>'
               '<th scope="col" class="num">Owner complaints</th><th scope="col" class="num">Complaints with a crash</th>'
               '<th scope="col" class="num">Complaints with a fire</th></tr></thead><tbody>')
    rec_by_id = {r["id"]: r for r in recalls}
    for m, row in models.items():
        years = sorted(row["years"], key=int)
        ids = set()
        comp = crash = fire = 0
        for y in years:
            yr = row["years"][y]
            ids.update(yr["recalls"])
            comp += yr["complaints"]
            crash += yr["crash"]
            fire += yr["fire"]
        ota = sum(1 for i in ids if rec_by_id.get(i, {}).get("ota"))
        span = f"{years[0]}–{years[-1]}" if len(years) > 1 else years[0]
        out.append(f'<tr><th scope="row"><a href="#{model_slug(m)}">{esc(model_label(m))}</a></th>'
                   f'<td>{esc(span)}</td><td class="num">{len(ids)}</td><td class="num">{ota}</td>'
                   f'<td class="num">{comp:,}</td><td class="num">{crash:,}</td><td class="num">{fire:,}</td></tr>')
    out.append('</tbody></table></div>')

    # Per model, per year
    for m, row in models.items():
        out.append(f'<h3 id="{model_slug(m)}">{esc(model_label(m))} by model year</h3>')
        out.append(f'<div class="table-wrap"><table><caption>{esc(model_label(m))}: recalls and complaints '
                   'by model year</caption><thead><tr><th scope="col">Year</th><th scope="col" class="num">Recalls</th>'
                   '<th scope="col" class="num">Complaints</th><th scope="col" class="num">With a crash</th>'
                   '<th scope="col" class="num">Injuries reported</th><th scope="col">Most-reported areas</th>'
                   '</tr></thead><tbody>')
        for y in sorted(row["years"], key=int, reverse=True):
            yr = row["years"][y]
            areas = ", ".join(f"{k.lower()} ({v})" for k, v in list(yr["components"].items())[:4]) or "none"
            out.append(f'<tr><th scope="row">{esc(y)}</th><td class="num">{len(yr["recalls"])}</td>'
                       f'<td class="num">{yr["complaints"]:,}</td><td class="num">{yr["crash"]:,}</td>'
                       f'<td class="num">{yr["injuries"]:,}</td><td>{esc(areas)}</td></tr>')
        out.append('</tbody></table></div>')

    # Recall list
    out.append('<h2 id="recall-list">Every recall, newest first</h2>')
    out.append('<p><span class="tag ota">Software fix</span> means the remedy came as a free over-the-air update. '
               '<span class="tag shop">Service visit</span> means a part or inspection, free at a Tesla service '
               'center or by mobile service. Look up your own car by VIN on '
               '<a href="https://www.nhtsa.gov/recalls">NHTSA\'s recall lookup</a>: open recalls follow the car, '
               'not the owner.</p>')
    opts = "".join(f'<option value="{model_slug(m)}">{esc(model_label(m))}</option>' for m in models)
    out.append(f'<div class="filter no-print" hidden><label for="recallmodel">Show recalls for</label>'
               f'<select id="recallmodel"><option value="">All models</option>{opts}</select>'
               f'<span id="recallcount" aria-live="polite"></span></div>')
    out.append('<div class="table-wrap"><table id="recalltable"><caption>Tesla recalls filed with NHTSA</caption>'
               '<thead><tr><th scope="col">Date</th><th scope="col">Campaign</th><th scope="col">Cars covered</th>'
               '<th scope="col">What was wrong</th><th scope="col">Fix</th></tr></thead><tbody>')
    for r in recalls:
        cars = "; ".join(f"{model_label(m)} {span_years(ys)}" for m, ys in r["vehicles"].items())
        if r.get("affected"):
            cars += f' (about {r["affected"]:,} vehicles)'
        mods = " ".join(model_slug(m) for m in r["vehicles"])
        fix = '<span class="tag ota">Software fix</span>' if r.get("ota") else '<span class="tag shop">Service visit</span>'
        if r.get("park_it"):
            fix += ' <span class="tag open">Do not drive</span>'
        if r.get("park_outside"):
            fix += ' <span class="tag open">Park outside</span>'
        what = shorten(tidy(r.get("summary", "")), 320)
        out.append(f'<tr data-models="{esc(mods)}"><td class="num">{esc(nice_date(r.get("date", "")))}</td>'
                   f'<td>{esc(r["id"])}</td><td>{esc(cars)}</td>'
                   f'<td><strong>{esc(r.get("component", "").capitalize())}</strong>. {esc(what)}</td><td>{fix}</td></tr>')
    out.append('</tbody></table></div>')

    # Investigations
    out.append('<h2 id="investigations">NHTSA defect investigations</h2>')
    out.append('<p>An investigation is NHTSA looking into whether a defect exists. Most close without a recall; '
               'some end in one. Types: <strong>DP</strong> defect petition, <strong>PE</strong> preliminary '
               'evaluation, <strong>EA</strong> engineering analysis (the step before NHTSA can push for a recall), '
               '<strong>RQ</strong> recall query (is a recall fix working?), <strong>AQ</strong> audit query.</p>')
    out.append('<div class="table-wrap"><table><caption>Investigations of Tesla vehicles</caption><thead><tr>'
               '<th scope="col">Opened</th><th scope="col">Number</th><th scope="col">Subject</th>'
               '<th scope="col">Cars</th><th scope="col">Status</th></tr></thead><tbody>')
    for i in invs:
        status = (f'<span class="tag closed">Closed {esc(nice_date(i["closed"]))}</span>' if i.get("closed")
                  else '<span class="tag open">Open</span>')
        if i.get("campaign"):
            status += f' <span class="tag shop">Led to recall {esc(i["campaign"])}</span>'
        cars = "; ".join(f"{model_label(m)} {span_years(ys)}".strip() for m, ys in i.get("models", {}).items())
        out.append(f'<tr><td class="num">{esc(nice_date(i.get("opened", "")))}</td><td>{esc(inv_id(i["id"]))}</td>'
                   f'<td>{esc(tidy(i.get("subject", "")))}</td><td>{esc(cars)}</td><td>{status}</td></tr>')
    out.append('</tbody></table></div>')
    if nh.get("errors"):
        out.append(f'<p class="updated">The last pull had {len(nh["errors"])} gaps where NHTSA did not answer; '
                   'those model years may be missing a few records until the next monthly pull.</p>')
    return "\n".join(out)


def span_years(ys):
    ys = sorted(int(y) for y in ys)
    if not ys:
        return ""
    runs, start, prev = [], ys[0], ys[0]
    for y in ys[1:]:
        if y == prev + 1:
            prev = y
            continue
        runs.append((start, prev))
        start = prev = y
    runs.append((start, prev))
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


INV_RE = re.compile(r"^([A-Z]{2})(\d{2})(\d{3})$")


def inv_id(s):
    """NHTSA files write PE25012; its pages write PE25-012."""
    m = INV_RE.match(s or "")
    return f"{m.group(1)}{m.group(2)}-{m.group(3)}" if m else (s or "")


NAMES = {"tesla": "Tesla", "model s": "Model S", "model 3": "Model 3", "model x": "Model X", "model y": "Model Y",
         "cybertruck": "Cybertruck", "nhtsa": "NHTSA", "ota": "OTA", "fsd": "FSD", "vin": "VIN"}


def tidy(s):
    """Older NHTSA records are in capitals; turn them into ordinary sentences."""
    s = (s or "").strip()
    letters = [c for c in s if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) < 0.7:
        return s
    s = s.lower()
    s = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    for k, v in NAMES.items():
        s = re.sub(r"\b" + re.escape(k) + r"\b", v, s, flags=re.I)
    return s


def shorten(s, n):
    s = " ".join(s.split())
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


# ---------------------------------------------------------------- pages

def render(slug, body, meta, sources, read, site):
    used = []

    def src_sub(m):
        refs = []
        for key in [k.strip() for k in m.group(1).split(",") if k.strip()]:
            if key not in sources:
                raise SystemExit(f"{slug}: unknown source key {key!r}")
            if key not in used:
                used.append(key)
            n = used.index(key) + 1
            refs.append(f'<a href="#src-{n}" aria-label="Source {n}">{n}</a>')
        return '<sup class="ref">[' + ", ".join(refs) + "]</sup>"

    body = re.sub(r"\[\[src:([^\]]+)\]\]", src_sub, body)
    body = re.sub(r"\[\[icon:([a-z-]+)\]\]", lambda m: icon(m.group(1)), body)
    if "[[" in body:
        raise SystemExit(f"{slug}: unknown token near {body[body.index('[['):body.index('[[') + 40]!r}")

    srcs = ""
    if used:
        items = "".join(f'<li id="src-{i + 1}">{source_line(k, sources[k], read)}</li>' for i, k in enumerate(used))
        srcs = f'<section class="sources" aria-labelledby="srchead"><h2 id="srchead">Sources for this page</h2><ol>{items}</ol></section>'

    title = meta["title"]
    full_title = title if slug == "index" else f"{title} | YTESLA"
    checked = meta.get("checked", read)
    cur = ' aria-current="page"'
    nav = "".join(f'<li><a href="{s}.html"{cur if s == slug else ""}>{esc(t)}</a></li>' for s, t in NAV)
    foot = "".join(
        f'<div><h2>{esc(h)}</h2><ul>' + "".join(f'<li><a href="{s}.html">{esc(t)}</a></li>' for s, t in links)
        + "</ul></div>" for h, links in FOOTER)
    robots = '<meta name="robots" content="noindex">\n' if site.get("preview", True) else ""
    canon = ""
    if site.get("domain") and not site.get("preview", True):
        path = "" if slug == "index" else f"{slug}.html"
        canon = f'<link rel="canonical" href="https://{esc(site["domain"])}/{path}">\n'
    ld = ""
    if site.get("domain") and not site.get("preview", True) and slug != "404":
        base = f"https://{site['domain']}/"
        url = base + ("" if slug == "index" else f"{slug}.html")
        desc = meta.get("description", "")
        if slug == "index":
            graph = [{"@type": "WebSite", "@id": base + "#site", "name": "YTESLA", "url": base,
                      "description": desc, "inLanguage": "en"}]
        else:
            graph = [{"@type": "WebPage", "@id": url + "#page", "name": full_title, "url": url, "description": desc,
                      "inLanguage": "en", "isPartOf": {"@type": "WebSite", "@id": base + "#site", "name": "YTESLA",
                                                       "url": base},
                      "breadcrumb": {"@type": "BreadcrumbList", "itemListElement": [
                          {"@type": "ListItem", "position": 1, "name": "YTESLA", "item": base},
                          {"@type": "ListItem", "position": 2, "name": title, "item": url}]}}]
        ld = ('<script type="application/ld+json">'
              + json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("</", "<\\/")
              + "</script>\n")
    stamp = "" if meta.get("no_stamp") else (
        f'<p class="updated">Facts checked {esc(nice_date(checked))}. '
        'Prices and programs change often: confirm with the source before you spend money.</p>')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(meta.get('description', ''))}">
{robots}{canon}<meta property="og:title" content="{esc(full_title)}">
<meta property="og:description" content="{esc(meta.get('description', ''))}">
<link rel="stylesheet" href="assets/site.css">
<link rel="icon" href="assets/favicon.svg" type="image/svg+xml">
<script src="assets/site.js" defer></script>
{ld}</head>
<body>
<a class="skip" href="#main">Skip to main content</a>
<header class="site">
<div class="wrap">
<a class="logo" href="index.html"><span>Y</span>TESLA<small>The owner's guide, not the fan page</small></a>
<nav class="main" aria-label="Main"><ul>{nav}</ul></nav>
<div class="tools"><button type="button" id="bigtext" aria-pressed="false" hidden>Larger text</button></div>
</div>
</header>
<main id="main">
<div class="wrap">
{body.strip()}
{stamp}
{srcs}
</div>
</main>
<footer class="site">
<div class="wrap">
<div class="cols">{foot}</div>
<p>YTESLA is an independent guide written by Tesla owners from public records. It is not affiliated with, endorsed or sponsored by Tesla, Inc. Tesla, Model S, Model 3, Model X, Model Y, Cybertruck and Supercharger are trademarks of Tesla, Inc. Nothing here is legal, tax or financial advice.</p>
</div>
</footer>
<script>window.goatcounter={{path:function(){{var p=location.pathname;return p.indexOf("/ytesla/")===0?p:"/ytesla"+p}},referrer:function(){{try{{var u=new URL(document.referrer);return u.origin+u.pathname}}catch(e){{return ""}}}}}};</script>
<script data-goatcounter="https://vhg-guide.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>
</body>
</html>
"""


def all_sources_html(sources, read):
    items = sorted(((k, v) for k, v in sources.items()), key=lambda kv: (kv[1][0].lower(), kv[1][1].lower()))
    rows = "".join(f"<li>{source_line(k, v, read)}</li>" for k, v in items)
    return f'<ul class="all-sources">{rows}</ul>'


def build():
    sources = load_json(DATA / "sources.json")
    read = sources.pop("_read")
    site = load_json(DATA / "site.json", {"preview": True, "domain": ""})
    nh = load_json(DATA / "nhtsa.json", {})
    pages = {}
    for f in sorted(SRC.glob("*.html")):
        text = f.read_text(encoding="utf-8")
        m = re.match(r"\s*<!--meta (\{.*?\})-->", text, re.S)
        if not m:
            raise SystemExit(f"{f.name}: missing meta comment")
        meta = json.loads(m.group(1))
        body = text[m.end():]
        body = body.replace("[[recalls]]", recalls_html(nh))
        body = body.replace("[[nhtsa-date]]", esc(nice_date(nh.get("retrieved", ""))) or "not yet")
        body = body.replace("[[all-sources]]", all_sources_html(sources, read))
        pages[f.stem + ".html"] = render(f.stem, body, meta, sources, read, site)
    if site.get("domain") and not site.get("preview", True):
        pages["CNAME"] = site["domain"] + "\n"
        urls = "".join(f"<url><loc>https://{site['domain']}/{'' if p == 'index.html' else p}</loc></url>"
                       for p in sorted(pages) if p.endswith(".html") and p != "404.html")
        pages["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/'
                                f'schemas/sitemap/0.9">{urls}</urlset>\n')
        pages["robots.txt"] = f"User-agent: *\nAllow: /\nSitemap: https://{site['domain']}/sitemap.xml\n"
        # Search Console verification (same Google account as travisvought.com) and the IndexNow key file;
        # .github/workflows/indexnow.yml uses the same key. Neither is a page, so neither is in the sitemap.
        pages[GOOGLE_VERIFY] = "google-site-verification: " + GOOGLE_VERIFY
        pages[INDEXNOW_KEY + ".txt"] = INDEXNOW_KEY
    else:
        pages["robots.txt"] = "User-agent: *\nAllow: /\n"
    return pages


def main():
    pages = build()
    if "--check" in sys.argv:
        bad = [p for p, t in pages.items() if not (ROOT / p).exists() or (ROOT / p).read_text(encoding="utf-8") != t]
        if bad:
            print("Out of date (run python3 scripts/build.py): " + ", ".join(bad))
            sys.exit(1)
        print(f"{len(pages)} files up to date.")
        return
    for p, t in pages.items():
        (ROOT / p).write_text(t, encoding="utf-8")
    print(f"Wrote {len(pages)} files.")


if __name__ == "__main__":
    main()
