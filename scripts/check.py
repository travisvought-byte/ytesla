#!/usr/bin/env python3
"""Checks the built site before it ships. Standard library only.

  python3 scripts/check.py

Fails (exit 1) on: a page without exactly one <h1>, a missing lang, title or description, an internal link or
anchor that goes nowhere, an <img> without alt, a form field without a label, a missing GoatCounter tag,
any advertising code, a page that is indexable while data/site.json says preview, or a color pair in
assets/site.css below WCAG AA contrast.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
problems = []


def fail(msg):
    problems.append(msg)


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids, self.links, self.h1, self.lang, self.title = set(), [], 0, None, ""
        self.desc, self.robots, self.imgs_no_alt, self.inputs, self.labels = None, None, 0, [], set()
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            if a["id"] in self.ids:
                fail(f"{self.name}: duplicate id {a['id']}")
            self.ids.add(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta" and a.get("name") == "description":
            self.desc = a.get("content", "")
        elif tag == "meta" and a.get("name") == "robots":
            self.robots = a.get("content", "")
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag in ("link", "script", "use") and (a.get("href") or a.get("src")):
            self.links.append(a.get("href") or a.get("src"))
        elif tag == "img" and "alt" not in a:
            self.imgs_no_alt += 1
        elif tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit", "button"):
            self.inputs.append(a.get("id"))
        elif tag == "label" and a.get("for"):
            self.labels.add(a["for"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def parse(path):
    p = Page()
    p.name = path.name
    p.feed(path.read_text(encoding="utf-8"))
    return p


def luminance(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def check_colors():
    css = (ROOT / "assets" / "site.css").read_text(encoding="utf-8")
    v = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{3,6})", css))
    v["white"], v["green-soft"], v["header-muted"] = "#ffffff", "#e9f5ee", "#d6dbe2"
    # (text, background, minimum ratio, where it's used)
    pairs = [
        ("ink", "bg", 4.5, "body text"), ("ink", "soft", 4.5, "table heads, notes"),
        ("ink", "warnsoft", 4.5, "warning boxes"), ("ink", "badsoft", 4.5, "alert boxes"),
        ("ink", "green-soft", 4.5, "good boxes"), ("muted", "bg", 4.5, "secondary text"),
        ("muted", "panel", 4.5, "card text"), ("muted", "soft", 4.5, "secondary text on tint"),
        ("muted", "warnsoft", 4.5, "highlighted source"), ("brand", "bg", 4.5, "links"),
        ("brand", "panel", 4.5, "links in cards"), ("brand", "soft", 4.5, "links in notes"),
        ("brand", "warnsoft", 4.5, "links in warnings"), ("brand", "badsoft", 4.5, "links in alerts"),
        ("good", "panel", 4.5, "Software fix tag"), ("warn", "panel", 4.5, "Service visit tag"),
        ("bad", "panel", 4.5, "Open tag"), ("white", "head", 4.5, "header and footer"),
        ("header-muted", "head", 4.5, "footer text"), ("amber", "head", 3.0, "logo accent (large text)"),
        ("head", "amber", 4.5, "pressed Larger text button"), ("brand", "white", 3.0, "focus outline"),
    ]
    for fg, bg, need, where in pairs:
        if fg not in v or bg not in v:
            fail(f"colors: {fg} or {bg} is missing from site.css")
            continue
        r = contrast(v[fg], v[bg])
        if r < need:
            fail(f"colors: {fg} on {bg} ({where}) is {r:.2f}:1, needs {need}:1")


def check_search(site, pages):
    """Every page is in the sitemap with a unique title, a canonical and valid JSON-LD (404 aside)."""
    base = f"https://{site['domain']}/"
    sm = ROOT / "sitemap.xml"
    listed = set(re.findall(r"<loc>([^<]+)</loc>", sm.read_text(encoding="utf-8"))) if sm.exists() else set()
    titles = {}
    for p in pages:
        if p.name == "404.html":
            continue
        text = p.read_text(encoding="utf-8")
        url = base + ("" if p.name == "index.html" else p.name)
        if url not in listed:
            fail(f"{p.name}: not in sitemap.xml")
        if f'<link rel="canonical" href="{url}">' not in text:
            fail(f"{p.name}: canonical missing or wrong")
        t = re.search(r"<title>(.*?)</title>", text, re.S)
        if t:
            titles.setdefault(t.group(1).strip(), []).append(p.name)
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
        if not blocks:
            fail(f"{p.name}: no JSON-LD")
        for b in blocks:
            try:
                json.loads(b)
            except ValueError as e:
                fail(f"{p.name}: JSON-LD does not parse ({e})")
    for t, names in titles.items():
        if len(names) > 1:
            fail(f"title {t!r} used on {', '.join(names)}")
    for u in listed - {base + ("" if p.name == "index.html" else p.name) for p in pages}:
        fail(f"sitemap lists {u}, no such page")


def main():
    site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
    # google*.html is the Search Console verification file, not a page.
    pages = sorted(p for p in ROOT.glob("*.html") if not p.name.startswith("google"))
    if not pages:
        fail("no pages built")
    parsed = {p.name: parse(p) for p in pages}
    for name, p in parsed.items():
        text = (ROOT / name).read_text(encoding="utf-8")
        if p.h1 != 1:
            fail(f"{name}: {p.h1} <h1> elements, want 1")
        if not p.lang:
            fail(f"{name}: <html> has no lang")
        if not p.title.strip():
            fail(f"{name}: empty <title>")
        if not p.desc:
            fail(f"{name}: no meta description")
        if p.imgs_no_alt:
            fail(f"{name}: {p.imgs_no_alt} images without alt")
        for i in p.inputs:
            if not i or i not in p.labels:
                fail(f"{name}: form field {i!r} has no <label for>")
        if "gc.zgo.at/count.js" not in text:
            fail(f"{name}: GoatCounter tag missing")
        if re.search(r"adsbygoogle|pagead2|googlesyndication|doubleclick", text):
            fail(f"{name}: advertising code found")
        if "[[" in text:
            fail(f"{name}: unreplaced token")
        if site.get("preview") and "noindex" not in (p.robots or ""):
            fail(f"{name}: indexable during preview")
        if not site.get("preview") and "noindex" in (p.robots or "") and name != "404.html":
            fail(f"{name}: still noindex after launch")
        for href in p.links:
            if re.match(r"^(https?:|mailto:|tel:|data:)", href) or href.startswith("//"):
                continue
            target, _, frag = href.partition("#")
            if not target:
                if frag and frag not in p.ids:
                    fail(f"{name}: link to #{frag}, no such id")
                continue
            path = (ROOT / target).resolve()
            if not path.exists():
                fail(f"{name}: link to {target}, no such file")
                continue
            if frag:
                if path.suffix == ".svg":
                    if f'id="{frag}"' not in path.read_text(encoding="utf-8"):
                        fail(f"{name}: icon {frag} is not in {target}")
                elif path.name in parsed and frag not in parsed[path.name].ids:
                    fail(f"{name}: link to {target}#{frag}, no such id")
    if not site.get("preview"):
        check_search(site, pages)
    robots = (ROOT / "robots.txt")
    if not robots.exists():
        fail("robots.txt missing")
    check_colors()
    if problems:
        print(f"{len(problems)} problems:")
        for m in problems:
            print("  " + m)
        sys.exit(1)
    print(f"OK: {len(pages)} pages checked.")


if __name__ == "__main__":
    main()
