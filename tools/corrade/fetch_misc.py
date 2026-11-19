#!/usr/bin/env python3
"""Polite mirror of the non-API Corrade pages on grimore.org (rendered HTML only).

Companion to fetch_api.py (which handles api/). Enumerates the links under
/secondlife/scripted_agents/corrade/ that are NOT under api/ from the cached
Corrade index page (sources/corrade-api-2026-11-18/index.html), i.e. the
single pages (faq, status_codes, nucleus, *_considerations, ...), tutorials/
and projects/. Saves raw HTML under sources/corrade-misc-2026-11-18/<path>.html
and writes manifest.tsv there.

Selection: all single pages and tutorials; for projects/, only the namespace
index pages plus the project pages listed in PROJECT_PAGES (chosen by title as
relevant to an LLM-driven test harness). Pass --all-projects to take them all.
`?idx=` links are indexmenu namespace toggles, not pages, and are skipped.

Politeness rules (robots.txt, Crawl-delay: 1):
  * serial fetches, at least DELAY (1.5) seconds apart;
  * generic User-Agent, no personal information;
  * every page is cached on disk and never re-fetched;
  * exponential back-off on 429/5xx, honoring Retry-After.

The raw-source export (?do=export_raw) needs a login and is NOT used.
robots.txt declares `Content-Signal: ai-train=no, use=reference`: this mirror
is for reference only and must not be used for model training.

Usage: python3 tools/corrade/fetch_misc.py [--limit N] [--dry-run] [--all-projects]
"""
import argparse
import csv
import datetime as dt
import os
import re
import sys
import time
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://grimore.org"
ROOT_PATH = "/secondlife/scripted_agents/corrade"
UA = "SLdocs-docs-mirror/1.0"
DELAY = 1.5
MAX_RETRIES = 5

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX = os.path.join(REPO, "sources", "corrade-api-2026-11-18", "index.html")
OUT = os.path.join(REPO, "sources", "corrade-misc-2026-11-18")
MANIFEST = os.path.join(OUT, "manifest.tsv")
FIELDS = ["url", "local_path", "status", "fetched", "date_modified", "title"]

# Skipped single pages (branding only).
SKIP = {"logos"}

# Project pages fetched besides the namespace indexes (relative to projects/).
PROJECT_PAGES = {
    "in_world/accept_animation_requests",
    "in_world/fetch",
    "in_world/hearteat_monitoring_with_elasticsearch_and_kibana",
    "in_world/look_at_or_point_at_typing_avatar",
    "in_world/movmement_heads-up_display",
    "in_world/movmement_heads-up_display/dialog_passthrough",
    "in_world/movmement_heads-up_display/sit_on_primitive",
    "in_world/movmement_heads-up_display/stand",
    "in_world/movmement_heads-up_display/touch",
    "in_world/movmement_heads-up_display/teleport",
    "in_world/phantom_or_movelock",
    "in_world/punish_bad_words",
    "in_world/region_restart_evader",
    "in_world/restart_corrade_with_powershell",
    "in_world/select_dialog_options",
    "in_world/select_dialog_options/press_dialog_buttons",
    "in_world/select_dialog_options/send_dialog_menu",
    "in_world/sit_and_animate",
    "in_world/sit_and_animate/animate",
    "in_world/sit_and_animate/interface",
    "in_world/sit_and_animate/sit_target",
    "in_world/texture_change",
    "in_world/version_check",
    "in_world/eggdrop",
    "in_world/eggdrop/control",
    "in_world/eggdrop/eval",
    "external_services/inventory_browser",
    "external_services/instant_message",
    "external_services/measuring_simulator_lag",
    "external_services/monitoring_top_scripts",
}
PROJECT_INDEXES = {"", "in_world", "external_services", "rental_system"}

session = requests.Session()
session.headers["User-Agent"] = UA
_last_request = 0.0


def rel(url):
    return urlparse(url).path[len(ROOT_PATH):].strip("/")


def local_path(url):
    return rel(url) + ".html"


def polite_get(url):
    global _last_request
    delay = DELAY
    for _ in range(MAX_RETRIES):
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


GENERIC_H1 = {"", "About", "TL;DR", "Shortnote", "Video", "Code"}


def page_title(html):
    """The page's first <h1>, unless it is a generic section heading such as
    "About"; then the <title> without the site suffix."""
    soup = BeautifulSoup(html, "html.parser")
    h = soup.select_one("article.page h1") or soup.find("h1")
    text = h.get_text(" ", strip=True) if h else ""
    if text in GENERIC_H1 and soup.title:
        text = re.sub(r"\s*\[Wizardry and Steamworks\]\s*$", "", soup.title.get_text(strip=True))
    return text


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
    """Cached or freshly fetched HTML for url (never re-fetches)."""
    path = local_path(url)
    dest = os.path.join(OUT, path)
    if os.path.exists(dest):
        html = open(dest, encoding="utf-8").read()
        if url in rows:
            rows[url]["title"] = page_title(html)  # cheap; keeps titles current
        else:
            mtime = dt.datetime.fromtimestamp(os.path.getmtime(dest), dt.timezone.utc)
            rows[url] = {"url": url, "local_path": path, "status": "200",
                         "fetched": mtime.isoformat(timespec="seconds"),
                         "date_modified": date_modified(html), "title": page_title(html)}
        return html
    if dry_run:
        print("would fetch", url)
        return None
    print("fetch", url, file=sys.stderr)
    r = polite_get(url)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if r is None or r.status_code != 200:
        rows[url] = {"url": url, "local_path": "",
                     "status": "failed" if r is None else str(r.status_code), "fetched": now}
        return None
    html = r.text
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    rows[url] = {"url": url, "local_path": path, "status": "200", "fetched": now,
                 "date_modified": date_modified(html), "title": page_title(html)}
    return html


def misc_links(html):
    """{url: link text} for non-API Corrade pages linked from the index."""
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for a in soup.find_all("a", href=True):
        u = urlparse(urljoin(BASE, a["href"]))
        if u.netloc != "grimore.org" or u.query or u.fragment:
            continue  # ?idx= toggles are not pages
        p = u.path.rstrip("/")
        if not p.startswith(ROOT_PATH + "/") or p.startswith(ROOT_PATH + "/api"):
            continue
        out.setdefault(BASE + p, a.get_text(strip=True))
    return out


def wanted(url, all_projects):
    r = rel(url)
    top = r.split("/")[0]
    if top in SKIP:
        return False
    if top != "projects":
        return True
    sub = r[len("projects"):].strip("/")
    return all_projects or sub in PROJECT_INDEXES or sub in PROJECT_PAGES


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="fetch at most N new pages")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--all-projects", action="store_true")
    args = ap.parse_args()

    rp = urllib.robotparser.RobotFileParser(BASE + "/robots.txt")
    rp.read()
    cd = rp.crawl_delay(UA)
    global DELAY
    if cd and float(cd) > DELAY:
        DELAY = float(cd)

    os.makedirs(OUT, exist_ok=True)
    rows = load_manifest()
    links = misc_links(open(INDEX, encoding="utf-8").read())
    urls = sorted(u for u in links if wanted(u, args.all_projects))
    skipped = sorted(set(links) - set(urls))
    new = 0
    try:
        for url in urls:
            if not rp.can_fetch(UA, url):
                print("robots.txt disallows", url, file=sys.stderr)
                continue
            cached = os.path.exists(os.path.join(OUT, local_path(url)))
            if not cached and args.limit and new >= args.limit:
                continue
            fetch_page(url, rows, args.dry_run)
            if not cached:
                new += 1
                if new % 20 == 0:
                    save_manifest(rows)
    finally:
        if not args.dry_run:
            save_manifest(rows)
    bad = [r for r in rows.values() if r["status"] != "200"]
    print(f"{len(urls)} selected, {len(skipped)} not selected, {new} newly fetched, "
          f"{len(bad)} failures", file=sys.stderr)
    for r in bad:
        print("  FAILED", r["status"], r["url"], file=sys.stderr)


if __name__ == "__main__":
    main()
