#!/usr/bin/env python3
"""Cross-check corrade/html/*.html against sources/corrade_qmin_model.json.

The qmin model (crawled 2026-07-27, published on the Corrade wiki "for LLM
usage") is a lossy table crawl of the same DokuWiki pages we mirrored on
2026-11-18. For each page it keeps:

- ``description``: a run of the page's non-table text (title, notice boxes,
  changelog entries without their dates, first prose paragraphs);
- ``parameters._logic_matrix``: one single-key object per table row, keyed by
  the table's header cells concatenated without separators, whose value is the
  row's *first cell only*. Empty objects are rowspan continuation rows (for
  some tables the crawler instead repeats the rowspan value);
- ``parameters.properties``: a copy of the first matrix row.

So qmin can tell us: which pages exist; the command name written in each
command table; the first-column entries (parameter names) of every parameter
table; table headers (which columns exist, e.g. "Required Group Abilities");
row counts; and changelog versions. It cannot tell us required parameters,
permissions or allowed values (those are in later columns, which it drops).

This script compares those comparable facts three ways: qmin vs our page
metadata, qmin vs the cached 2026-11-18 HTML (to separate staleness from crawl
loss), and our metadata vs the cached HTML.

Usage: python3 tools/corrade/crosscheck_qmin.py [--json OUT] [--verbose]
"""
import argparse
import collections
import csv
import glob
import json
import os
import re
import sys

from bs4 import BeautifulSoup

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
QMIN = os.path.join(REPO, "sources", "corrade_qmin_model.json")
SRC = os.path.join(REPO, "sources", "corrade-api-2026-11-18")
OUT = os.path.join(REPO, "corrade", "html")
NS_PREFIX = "secondlife:scripted_agents:corrade:api"
QMIN_TIME = None  # set from metadata.timestamp

VERSION_RE = re.compile(r"\b(?:Release\s+(\d+(?:\.\d+)+)|(C\d{2}))\b")
# Our converter's parameter-table test (api_to_html.parse_tables), on the first header cell.
OUR_PARAM_TABLE = re.compile(r"^(optional |required )?parameters?$")


# ---------------------------------------------------------------- loading

def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def load_qmin():
    global QMIN_TIME
    d = json.load(open(QMIN, encoding="utf-8"))
    QMIN_TIME = d["metadata"]["timestamp"]
    by_ns = collections.defaultdict(list)
    for e in d["api_tools"]:
        ns = e["context"]["namespace"]
        ns = ns[len(NS_PREFIX):].lstrip(":") or "(api)"
        by_ns[ns].append(e)
    return d, by_ns


def qmin_tables(entry):
    """Group the logic matrix into tables: [(header, [first cell or None])]."""
    tables = []
    for row in entry["parameters"]["_logic_matrix"]:
        if not row:
            if tables:
                tables[-1][1].append(None)
            continue
        (h, v), = row.items()
        if tables and tables[-1][0] == h:
            tables[-1][1].append(v)
        else:
            tables.append((h, [v]))
    return tables


def load_manifest():
    m = {}
    with open(os.path.join(SRC, "manifest.tsv"), encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            m[r["local_path"]] = r
    return m


def cached_article(path):
    soup = BeautifulSoup(open(path, encoding="utf-8"), "html.parser")
    return soup.find("article") or soup


def cached_tables(art):
    """Tables in the cached page, reduced the way qmin reduces them.

    Returns [(header_concat, [first_cell_text or None for continuation rows],
    headers_list)]. Consecutive tables with the same header are merged, as
    they are indistinguishable in qmin.
    """
    out = []
    for table in art.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        first = rows[0].find_all(["th", "td"], recursive=False)
        has_head = bool(first) and (rows[0].parent.name == "thead" or all(c.name == "th" for c in first))
        headers = [norm(c.get_text(" ")) for c in first] if has_head else []
        hconcat = "".join(norm(c.get_text("")) for c in first) if has_head else ""
        body = rows[1:] if has_head else rows
        cells, span = [], 0
        for r in body:
            if span > 0:
                cells.append(None)
                span -= 1
                continue
            c = r.find(["th", "td"])
            if c is None:
                continue
            cells.append(norm(c.get_text(" ")))
            span = int(c.get("rowspan") or 1) - 1
        if out and out[-1][0] == hconcat and hconcat:
            out[-1][1].extend(cells)
        else:
            out.append((hconcat, cells, headers))
    return out


def load_pages():
    pages = {}
    for f in sorted(glob.glob(os.path.join(OUT, "*.html"))):
        s = open(f, encoding="utf-8").read()
        m = re.match(r"<!--sldocs\s*(\{.*?\})\s*-->", s, re.S)
        meta = json.loads(m.group(1))
        slug = meta["url"].rstrip("/").rsplit("/", 1)[1]
        meta["_file"] = os.path.basename(f)
        meta["_body"] = s[m.end():]
        pages[slug] = meta
    return pages


def versions(text):
    return {a or b for a, b in VERSION_RE.findall(text or "")}


def hkey(h):
    """Comparable form of a concatenated header (qmin sometimes inserts ':')."""
    return re.sub(r"[^a-z]", "", h.lower())


# ---------------------------------------------------------------- commands

def is_command_table(h):
    return hkey(h).startswith("commandrequiredparameters")


def is_optional_table(h):
    return hkey(h).startswith("optionalparameter")


def is_param_table(h):
    k = hkey(h)
    return k.startswith(("parameter", "optionalparameter", "requiredparameter", "action"))


def check_command(slug, q, page, art, manifest_row):
    """Return a list of (class, detail) findings for one command."""
    f = []
    qt = qmin_tables(q)
    ct = cached_tables(art)
    modified = manifest_row.get("date_modified", "") if manifest_row else ""
    newer = modified > QMIN_TIME[:19]

    # 1. Table shape: qmin vs cached HTML (staleness / crawl loss).
    qh = [hkey(h) for h, _ in qt]
    ch = [hkey(h) for h, _, _ in ct if h]
    if qh != ch:
        f.append(("table_headers_differ", {"qmin": [h for h, _ in qt],
                                            "cache": [h for h, _, _ in ct if h],
                                            "page_modified_after_crawl": newer}))
    else:
        cmap = [x for x in ct if x[0]]
        for (h, qv), (_, cv, _) in zip(qt, cmap):
            if len(qv) != len(cv):
                f.append(("table_rowcount_differs", {"table": h, "qmin": len(qv), "cache": len(cv),
                                                     "page_modified_after_crawl": newer}))
                continue
            for a, b in zip(qv, cv):
                if a is None or b is None:
                    continue
                if norm(a) != norm(b) and norm(a).replace(" ", "") != norm(b).replace(" ", ""):
                    f.append(("table_cell_differs", {"table": h, "qmin": a, "cache": b,
                                                     "page_modified_after_crawl": newer}))
    # Repeated-rowspan style vs empty-row style (crawler artifact, informational).
    for h, qv in qt:
        if len(qv) > 1 and None not in qv and len(set(qv)) < len(qv) and is_param_table(h):
            f.append(("qmin_rowspan_repeated", {"table": h}))
            break

    # 2. Command-table name vs our name / other_names_on_page.
    qnames = [v for h, vs in qt if is_command_table(h) for v in vs if v]
    ours = {page["name"], slug} | set(page.get("other_names_on_page", []))
    for n in qnames:
        if n not in ours:
            f.append(("command_cell_unexplained", {"qmin": n, "ours": page["name"]}))
        elif n not in (page["name"], slug) and n.lower() != slug.lower():
            f.append(("command_cell_copy_paste", {"qmin": n, "ours": page["name"]}))
    if not qnames:
        f.append(("qmin_no_command_table", {}))

    # 3. Group-abilities column.
    q_ga = any(is_command_table(h) and "abilities" in hkey(h) for h, _ in qt)
    c_ga = any(is_command_table(h) and "abilities" in hkey(h) for h, _, _ in ct)
    o_ga = bool(page.get("group_abilities") or page.get("group_abilities_text"))
    if q_ga != c_ga:
        f.append(("group_abilities_column_changed", {"qmin": q_ga, "cache": c_ga}))
    ga_cells = []
    for t in art.find_all("table"):
        rows = t.find_all("tr")
        hd = [hkey(c.get_text("")) for c in rows[0].find_all(["th", "td"], recursive=False)] if rows else []
        if hd[:2] == ["command", "requiredparameters"]:
            idx = [i for i, x in enumerate(hd) if "abilities" in x]
            for r in rows[1:]:
                cells = r.find_all(["th", "td"], recursive=False)
                ga_cells += [norm(cells[i].get_text(" ")) for i in idx if i < len(cells)]
    if any(ga_cells) and not o_ga:
        f.append(("group_abilities_dropped_by_us", {"cell": [c for c in ga_cells if c]}))

    # 4. Parameter names.
    our_all = {p["name"] for p in page["parameters"]}
    # Values of `action` read from an "Action | Required Parameter | ..." table.
    our_values = {v.get("value") for p in page["parameters"] for v in p.get("values", [])}
    for p in page["parameters"]:
        if p.get("also_listed_optional"):
            f.append(("required_and_optional_on_page", {"param": p["name"]}))
    our_opt = {p["name"] for p in page["parameters"] if p["required"] is False}
    q_opt = {norm(v) for h, vs in qt if is_optional_table(h) for v in vs if v}
    q_par = {norm(v) for h, vs in qt if is_param_table(h) for v in vs if v}
    c_par = {}
    for h, vs, headers in ct:
        if h and is_param_table(h):
            for v in vs:
                if v:
                    c_par.setdefault(v, headers)
    # Optional parameters qmin knows that we don't mark optional.
    for n in sorted(q_opt - our_opt):
        base = n.split(" ")[0].split(",")[0]
        if base in our_opt:
            continue
        if base in our_all:
            if not any(p["name"] == base and p.get("also_listed_optional") for p in page["parameters"]):
                f.append(("optional_in_qmin_but_required_or_null_here", {"param": n}))
        else:
            f.append(("optional_param_missing_here", {"param": n, "in_cache": n in c_par}))
    for n in sorted(our_opt - q_opt):
        f.append(("optional_param_not_in_qmin", {"param": n, "in_cache_optional_table":
                                                  any(is_optional_table(h) and n in [norm(x) for x in vs if x]
                                                      for h, vs, _ in ct)}))
    # First-column entries of other parameter-like tables that we have no parameter for.
    for n, headers in sorted(c_par.items()):
        if n in our_all or n in our_values:
            continue
        first = headers[0].lower() if headers else ""
        recognized = bool(OUR_PARAM_TABLE.match(first))
        f.append(("param_table_entry_missing_here", {"entry": n, "table_first_header": headers[0] if headers else "",
                                                     "converter_reads_table": recognized,
                                                     "in_qmin": n in q_par}))

    # 5. Changelog versions.
    ourv = set()
    for c in page.get("changelog", []):
        for e in c["entries"]:
            ourv |= versions(e)
    if page.get("since"):
        ourv.add(page["since"])
    qv = versions(q["description"])
    if qv - ourv:
        f.append(("versions_only_in_qmin", {"versions": sorted(qv - ourv)}))
    # qmin descriptions are truncated runs of text, so "only ours" is expected;
    # record only changelogs whose *newest* entry is missing from qmin.
    if page.get("changelog") and qv:
        newest = versions(" ".join(page["changelog"][0]["entries"]))
        if newest and not (newest & qv):
            f.append(("newest_changelog_not_in_qmin", {"versions": sorted(newest),
                                                       "date": page["changelog"][0]["date"],
                                                       "page_modified_after_crawl": newer}))

    # 6. Summary sentence present in qmin description.
    summ = norm(page.get("summary", ""))
    if summ and q["description"] and summ[:40].lower() not in norm(q["description"]).lower():
        f.append(("summary_not_in_qmin_description", {"summary": summ[:80]}))
    if not q["description"]:
        f.append(("qmin_empty_description", {}))
    return f


# ------------------------------------------------- page vs struct index

def _index_names(cell):
    """Names in a struct-index cell, minus parenthesized conditions."""
    cell = re.sub(r"\([^)]*\)", "", cell or "")
    return {t for t in re.split(r"[,\s]+|\bor\b", cell) if re.fullmatch(r"[A-Za-z]+", t)} - {"or", "none", "None"}


def check_index(slug, page):
    """qmin has no permissions or required parameters, so the only second
    opinion on those is the wiki's own struct index (api/commands), which is
    maintained separately from each page's command table."""
    f = []
    ie = page.get("index_entry")
    if not ie:
        return [("not_in_struct_index", {})]
    ip = _index_names(ie.get("permissions"))
    pp = set(page["permissions"]) - {"None"}
    if ip != pp:
        f.append(("permissions_page_vs_index", {"page": sorted(pp), "index": ie.get("permissions")}))
    ir = _index_names(ie.get("parameters"))
    pr = {p["name"] for p in page["parameters"] if p["required"] and not p.get("alternative_to")}
    if ir != pr:
        f.append(("required_params_page_vs_index", {"only_page": sorted(pr - ir), "only_index": sorted(ir - pr),
                                                    "index": ie.get("parameters")}))
    return f


# ------------------------------------------------ non-command namespaces

def check_namespace_tables(ns, entries, manifest):
    """Compare qmin tables with the cached page for uniquely named entries."""
    out = collections.Counter()
    detail = []
    base = os.path.join(SRC, "api", ns)
    files = collections.defaultdict(list)
    for pth in glob.glob(os.path.join(base, "**", "*.html"), recursive=True):
        files[os.path.basename(pth)[:-5]].append(pth)
    names = collections.Counter(e["name"] for e in entries)
    for e in entries:
        if names[e["name"]] > 1 or len(files.get(e["name"], [])) != 1:
            out["ambiguous_name"] += 1
            continue
        pth = files[e["name"]][0]
        rel = os.path.relpath(pth, SRC)
        newer = manifest.get(rel, {}).get("date_modified", "") > QMIN_TIME[:19]
        qt = qmin_tables(e)
        ct = [x for x in cached_tables(cached_article(pth)) if x[0]]
        if not qt and not ct:
            out["no_tables_either"] += 1
        elif not qt:
            out["tables_lost_in_qmin"] += 1
            detail.append((e["name"], "tables_lost_in_qmin", len(ct)))
        elif [hkey(h) for h, _ in qt] != [hkey(h) for h, _, _ in ct]:
            out["headers_differ" + ("_page_newer" if newer else "")] += 1
            detail.append((e["name"], "headers_differ", newer))
        elif any(len(a[1]) != len(b[1]) for a, b in zip(qt, ct)):
            out["rowcount_differs" + ("_page_newer" if newer else "")] += 1
            detail.append((e["name"], "rowcount_differs", newer))
        else:
            out["tables_match"] += 1
    return out, detail


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write full findings as JSON to this path")
    ap.add_argument("--verbose", "-v", action="store_true", help="print every finding")
    args = ap.parse_args()

    qmin, by_ns = load_qmin()
    pages = load_pages()
    manifest = load_manifest()
    report = {"qmin_timestamp": QMIN_TIME, "namespaces": {}, "commands": {}, "coverage": {}}

    # Namespaces.
    print(f"qmin: {len(qmin['api_tools'])} entries, crawled {QMIN_TIME}")
    for ns, entries in sorted(by_ns.items()):
        names = [e["name"] for e in entries]
        dirn = os.path.join(SRC, "api", ns) if ns != "(api)" else None
        cached = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(dirn, "**", "*.html"),
                                                                     recursive=True)) if dirn else []
        dup = sorted(n for n, c in collections.Counter(names).items() if c > 1)
        only_q = sorted(set(names) - set(cached)) if dirn else names
        only_c = sorted(set(cached) - set(names)) if dirn else []
        empty = sum(1 for e in entries if not e["parameters"]["_logic_matrix"] and not e["description"])
        tcmp, tdet = check_namespace_tables(ns, entries, manifest) if dirn and ns != "commands" else ({}, [])
        report["namespaces"][ns] = {"table_comparison": dict(tcmp), "table_details": tdet,"qmin": len(entries), "qmin_distinct": len(set(names)),
                                    "cached": len(cached), "duplicate_names": dup,
                                    "only_qmin": only_q, "only_cached": only_c, "empty_entries": empty}
        print(f"  {ns:15} qmin={len(entries):3} distinct={len(set(names)):3} cached={len(cached):3} "
              f"empty={empty:3} only_qmin={only_q} only_cached={only_c}")
        if tcmp:
            print(f"  {'':15} tables vs cache: {dict(tcmp)} {tdet[:6]}")
        for n in only_c:
            row = manifest.get(f"api/{ns}/{n}.html", {})
            print(f"  {'':15} {n}: page dateModified {row.get('date_modified')}")

    # rlv: present in our mirror, absent from qmin.
    rlv = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(SRC, "api", "rlv", "*.html")))
    report["namespaces"]["rlv"] = {"qmin": 0, "cached": len(rlv)}
    print(f"  {'rlv':15} qmin=  0 cached={len(rlv)}")

    # Command coverage.
    qcmd = {e["name"]: e for e in by_ns.get("commands", [])}
    only_q = sorted(set(qcmd) - set(pages))
    only_o = sorted(set(pages) - set(qcmd))
    report["coverage"] = {"qmin_commands": len(qcmd), "our_pages": len(pages),
                          "only_qmin": only_q, "only_ours": only_o}
    for s in only_o:
        row = manifest.get(f"api/commands/{s}.html", {})
        report["coverage"].setdefault("only_ours_modified", {})[s] = row.get("date_modified")
    print(f"\ncommands: qmin={len(qcmd)} ours={len(pages)} only_qmin={only_q} only_ours={only_o}")
    for s in only_o:
        print(f"    {s}: page dateModified {report['coverage']['only_ours_modified'][s]}")

    # Per-command checks.
    counts = collections.Counter()
    pages_by_class = collections.defaultdict(list)
    for slug in sorted(set(qcmd) & set(pages)):
        path = os.path.join(SRC, "api", "commands", slug + ".html")
        art = cached_article(path)
        fs = check_command(slug, qcmd[slug], pages[slug], art, manifest.get(f"api/commands/{slug}.html"))
        fs += check_index(slug, pages[slug])
        if fs:
            report["commands"][slug] = [{"class": c, **d} for c, d in fs]
        for c, d in fs:
            counts[c] += 1
            if slug not in pages_by_class[c]:
                pages_by_class[c].append(slug)
    report["class_counts"] = dict(counts)
    report["class_pages"] = {k: v for k, v in pages_by_class.items()}

    print("\nfinding classes (findings / pages):")
    for c, n in counts.most_common():
        print(f"  {c:48} {n:4} / {len(pages_by_class[c]):3}")
    if args.verbose:
        for slug, fs in sorted(report["commands"].items()):
            for x in fs:
                print(f"  {slug}: {json.dumps(x, ensure_ascii=False)}")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, ensure_ascii=False)
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    sys.exit(main())
