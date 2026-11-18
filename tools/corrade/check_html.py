#!/usr/bin/env python3
"""Validate corrade/html/*.html against meta/html-conventions.md and compare
each page's text with the source article (content-loss check).

Usage: python3 tools/corrade/check_html.py
"""
import glob
import json
import os
import re
import sys

from bs4 import BeautifulSoup, Comment

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(REPO, "corrade", "html")
SRC = os.path.join(REPO, "sources", "corrade-api-2026-11-18")
ALLOWED = set("p h2 h3 h4 ul ol li dl dt dd table thead tbody tr th td pre code a strong em b "
              "i sup sub br hr blockquote kbd var span".split())
ATTRS = {"a": {"href"}, "td": {"rowspan", "colspan"}, "th": {"rowspan", "colspan"},
         "h2": {"id"}, "h3": {"id"}, "h4": {"id"}, "code": {"class"}}
CHROME = ["Table of Contents", "Last modified", "Log In", "Recent Changes", "Back to top",
          "Media Manager", "Sitemap", "secondlife/scripted_agents/corrade/api/commands/"
          ".txt", "Edit this page", "Donate"]
REQUIRED = ["project", "name", "kind", "title", "summary", "aliases", "categories", "related",
            "status", "sources", "generated"]


def words(s):
    return re.findall(r"[A-Za-z0-9]+", s)


def main():
    problems = 0
    files = sorted(glob.glob(os.path.join(OUT, "*.html")))
    names = {os.path.basename(f) for f in files}
    for f in files:
        raw = open(f, encoding="utf-8").read()
        errs = []
        if not raw.startswith("<!--sldocs"):
            errs.append("does not start with metadata comment")
        end = raw.index("-->")
        try:
            meta = json.loads(raw[len("<!--sldocs"):end])
        except json.JSONDecodeError as e:
            errs.append(f"metadata JSON: {e}")
            meta = {}
        for k in REQUIRED:
            if k not in meta:
                errs.append(f"missing key {k}")
        if meta and os.path.basename(f) != meta["name"] + ".html":
            errs.append("filename does not match name")
        if "\r" in raw or not raw.endswith("\n"):
            errs.append("line endings")
        body = raw[end + 3:]
        soup = BeautifulSoup(body, "html.parser")
        for el in soup.find_all(True):
            if el.name not in ALLOWED:
                errs.append(f"tag <{el.name}>")
            bad = set(el.attrs) - ATTRS.get(el.name, set())
            if bad:
                errs.append(f"<{el.name}> attrs {bad}")
            if el.name == "code" and el.get("class") and el.parent.name != "pre":
                errs.append("class on inline code")
            if el.name == "a":
                h = el.get("href", "")
                if not (h.startswith(("https://", "http://", "#", "mailto:", "secondlife:")) or
                        h.split("#")[0] in names):
                    errs.append(f"link {h}")
        if soup.find_all(string=lambda s: isinstance(s, Comment)):
            errs.append("comment in body")
        if soup.find(["h1"]):
            errs.append("h1 in body")
        txt = soup.get_text(" ")
        for c in CHROME:
            if c in txt:
                errs.append(f"chrome text {c!r}")
        # Content check: every word of the source article (minus TOC and page
        # title) appears in the output, in order-insensitive multiset terms.
        url = meta.get("url", "")
        slug = url.rsplit("/", 1)[-1]
        src = BeautifulSoup(open(os.path.join(SRC, "api", "commands", slug + ".html"),
                                 encoding="utf-8"), "html.parser").find("article", class_="page")
        for t in src.select("div.dw__toc"):
            t.decompose()
        h1 = src.find("h1")
        if h1:
            h1.decompose()
        for media in src.find_all(["video", "audio", "img"]):
            media.decompose()
        sw, ow = words(src.get_text(" ")), words(txt)
        from collections import Counter
        missing = Counter(sw) - Counter(ow)
        if missing:
            errs.append(f"words lost: {dict(list(missing.items())[:10])}")
        if errs:
            problems += 1
            print(os.path.basename(f), *errs, sep="\n  ")
    print(f"{len(files)} files checked, {problems} with problems", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
