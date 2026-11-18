#!/usr/bin/env python3
"""Polite mirror of the Corrade API pages on grimore.org (rendered HTML only).

Enumerates every page under /secondlife/scripted_agents/corrade/api/ from the
Corrade index page (a fully expanded DokuWiki indexmenu tree) and cross-checks
the site's sitemap. Saves raw HTML under
sources/corrade-api-2026-11-18/<path>.html and writes manifest.tsv.

Politeness rules (see robots.txt, Crawl-delay: 1):
  * serial fetches, at least DELAY seconds between requests;
  * generic User-Agent, no personal information;
  * every page is cached on disk and never re-fetched;
  * exponential back-off on 429/5xx, honouring Retry-After;
  * only API pages plus the index pages needed to enumerate them.

The raw-source export (?do=export_raw) needs a login and is NOT used.

Usage: python3 tools/corrade/fetch_api.py [--limit N] [--dry-run]
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import urllib.robotparser
from urllib.parse import parse_qs, urljoin, urlparse

import warnings

import requests
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

BASE = "https://grimore.org"
ROOT_PATH = "/secondlife/scripted_agents/corrade"
API_PREFIX = ROOT_PATH + "/api"
UA = "SLdocs-docs-mirror/1.0"
DELAY = 1.5  # seconds; robots.txt asks for Crawl-delay: 1
MAX_RETRIES = 5

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(REPO, "sources", "corrade-api-2026-11-18")
MANIFEST = os.path.join(OUT, "manifest.tsv")
FIELDS = ["url", "local_path", "status", "fetched", "date_modified", "sitemap_lastmod"]

session = requests.Session()
session.headers["User-Agent"] = UA
_last_request = 0.0


def local_path(url):
    """.../corrade/api/commands/tell -> api/commands/tell.html;
    .../corrade/api/commands?ofs=25 -> api/commands@ofs=25.html"""
    u = urlparse(url)
    rel = u.path[len(ROOT_PATH):].strip("/") or "index"
    if u.query:
        rel += "@" + u.query.replace("/", "%2F")
    return rel + ".html"


def polite_get(url):
    global _last_request
    delay = DELAY
    for attempt in range(MAX_RETRIES):
        wait = _last_request + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        try:
            r = session.get(url, timeout=60)
        except requests.RequestException as e:
            print(f"  network error {e!r}; backing off", file=sys.stderr)
            delay = max(delay * 2, 10)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            ra = r.headers.get("Retry-After")
            delay = max(delay * 2, 10, int(ra) if ra and ra.isdigit() else 0)
            print(f"  HTTP {r.status_code}; backing off {delay}s", file=sys.stderr)
            continue
        return r
    return None


def date_modified(html):
    m = re.search(r'"dateModified"\s*:\s*"([^"]+)"', html)
    return m.group(1) if m else ""


def load_manifest():
    rows = {}
    if os.path.exists(MANIFEST):
        with open(MANIFEST, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                rows[row["url"]] = row
    return rows


def save_manifest(rows):
    tmp = MANIFEST + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for url in sorted(rows):
            w.writerow({k: rows[url].get(k, "") for k in FIELDS})
    os.replace(tmp, MANIFEST)


def fetch_page(url, rows, dry_run=False):
    """Return cached or freshly fetched HTML for url (never re-fetches)."""
    path = local_path(url)
    dest = os.path.join(OUT, path)
    if os.path.exists(dest):
        html = open(dest, encoding="utf-8").read()
        if url not in rows:  # cached before the manifest existed
            mtime = dt.datetime.fromtimestamp(os.path.getmtime(dest), dt.timezone.utc)
            rows[url] = {"url": url, "local_path": path, "status": "200",
                         "fetched": mtime.isoformat(timespec="seconds"),
                         "date_modified": date_modified(html)}
        return html
    if dry_run:
        print("would fetch", url)
        return None
    print("fetch", url, file=sys.stderr)
    r = polite_get(url)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if r is None:
        rows[url] = {"url": url, "local_path": "", "status": "failed", "fetched": now}
        return None
    if r.status_code != 200:
        rows[url] = {"url": url, "local_path": "", "status": str(r.status_code), "fetched": now}
        return None
    html = r.text
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    rows[url] = {"url": url, "local_path": path, "status": "200", "fetched": now,
                 "date_modified": date_modified(html)}
    return html


def api_links(html):
    """Page links under api/ from an indexmenu tree. ?idx= links are namespace
    toggles (namespaces without a page of their own), not pages."""
    soup = BeautifulSoup(html, "html.parser")
    out = set()
    for a in soup.find_all("a", href=True):
        u = urlparse(urljoin(BASE, a["href"]))
        if u.netloc != "grimore.org" or u.query or u.fragment:
            continue
        p = u.path.rstrip("/")
        if p == API_PREFIX or p.startswith(API_PREFIX + "/"):
            out.add(BASE + p)
    return out


def sitemap_api_urls():
    """{url: lastmod} for API pages listed in the sitemap (cached on disk)."""
    dest = os.path.join(OUT, "_sitemap.xml.gz")
    if not os.path.exists(dest):
        r = polite_get(BASE + "/sitemap.xml.gz")
        if r is None or r.status_code != 200:
            return {}
        with open(dest, "wb") as f:
            f.write(r.content)
    data = open(dest, "rb").read()
    try:
        data = gzip.decompress(data)
    except OSError:
        pass  # served already decompressed
    soup = BeautifulSoup(data, "html.parser")  # tolerant enough for <url><loc>
    out = {}
    for u in soup.find_all("url"):
        loc = u.find("loc").get_text(strip=True)
        lm = u.find("lastmod")
        p = urlparse(loc).path.rstrip("/")
        if p == API_PREFIX or p.startswith(API_PREFIX + "/"):
            out[BASE + p] = lm.get_text(strip=True) if lm else ""
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="fetch at most N new pages")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rp = urllib.robotparser.RobotFileParser(BASE + "/robots.txt")
    rp.read()
    cd = rp.crawl_delay(UA)
    global DELAY
    if cd and float(cd) > DELAY:
        DELAY = float(cd)

    os.makedirs(OUT, exist_ok=True)
    rows = load_manifest()
    index = fetch_page(BASE + ROOT_PATH, rows, args.dry_run)
    urls = api_links(index)
    smap = sitemap_api_urls()
    only_sitemap = sorted(set(smap) - urls)
    if only_sitemap:
        print(f"{len(only_sitemap)} API pages only in sitemap:", *only_sitemap, sep="\n  ", file=sys.stderr)
    urls |= set(smap)

    # The api/commands page is a struct-plugin aggregation table paginated
    # 25 rows at a time (?ofs=25, ?ofs=50, ...). Its rows hold each command's
    # canonical name, parameters, description, permissions and changes, so the
    # extra pages are fetched too (index pages, needed for enumeration).
    pager = []
    ofs_url = BASE + API_PREFIX + "/commands"
    html = fetch_page(ofs_url, rows, args.dry_run)
    while html:
        nxt = [int(x) for x in re.findall(r'/api/commands\?ofs=(\d+)"', html)]
        cur = int(parse_qs(urlparse(ofs_url).query).get("ofs", ["0"])[0])
        later = sorted(n for n in nxt if n > cur)
        if not later:
            break
        ofs_url = f"{BASE}{API_PREFIX}/commands?ofs={later[0]}"
        pager.append(ofs_url)
        html = fetch_page(ofs_url, rows, args.dry_run)

    new = 0
    try:
        for url in sorted(urls):
            if not rp.can_fetch(UA, url):
                print("robots.txt disallows", url, file=sys.stderr)
                continue
            cached = os.path.exists(os.path.join(OUT, local_path(url)))
            if not cached and args.limit and new >= args.limit:
                continue
            fetch_page(url, rows, args.dry_run)
            if url in rows:
                rows[url]["sitemap_lastmod"] = smap.get(url, "")
            if not cached:
                new += 1
                if new % 25 == 0:
                    save_manifest(rows)
    finally:
        save_manifest(rows)
    bad = [r for r in rows.values() if r["status"] != "200"]
    print(f"{len(urls)} API URLs, {new} newly fetched, {len(bad)} failures", file=sys.stderr)
    for r in bad:
        print("  FAILED", r["status"], r["url"], file=sys.stderr)


if __name__ == "__main__":
    main()
