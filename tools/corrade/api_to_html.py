#!/usr/bin/env python3
"""Convert the mirrored Corrade API command pages into SLdocs HTML fragments.

Input:  sources/corrade-api-2026-11-18/ (written by fetch_api.py)
Output: corrade/html/<command>.html, one per Corrade command.

Only pages under api/commands/ are command pages. Every other api/ page
(notifications, configuration, permissions, RLV, sifts, body types and the
sub-index pages) is not a command and is reported, not converted.

The conversion is faithful: text is copied, never corrected. Site chrome
(header, breadcrumbs, TOC, edit buttons, docInfo, footers) lies outside the
DokuWiki <article class="page"> element or is removed explicitly.

Usage: python3 tools/corrade/api_to_html.py [--report report.json]
"""
import argparse
import collections
import csv
import datetime as dt
import html as htmlmod
import json
import os
import re
import sys
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "style"))
from american import americanize_page  # noqa: E402

BASE = "https://grimore.org"
ROOT_PATH = "/secondlife/scripted_agents/corrade"
CMD_PREFIX = ROOT_PATH + "/api/commands/"

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(REPO, "sources", "corrade-api-2026-11-18")
OUT = os.path.join(REPO, "corrade", "html")
GENERATED = dt.date.today().isoformat()

ALLOWED = set("p h2 h3 h4 ul ol li dl dt dd table thead tbody tr th td pre code a strong em b "
              "i sup sub br hr blockquote kbd var span".split())
# DokuWiki "wrap" plugin boxes that carry a warning/notice: keep as blockquote.
NOTICE_WRAPS = {"wrap_important", "wrap_alert", "wrap_info", "wrap_tip", "wrap_help",
                "wrap_todo", "wrap_download", "wrap_caution", "wrap_danger", "wrap_warning",
                "wrap_notice", "wrap_safety", "wrap_box", "wrap_round"}
LSL_LANGS = {"lsl", "lsl2"}

log = collections.defaultdict(list)  # report: kind -> [items]


# ---------------------------------------------------------------- helpers

def text(el):
    """Plain text of an element with whitespace collapsed."""
    return re.sub(r"\s+", " ", el.get_text(" ") if isinstance(el, Tag) else str(el)).strip()


def tight_text(el):
    """Plain text without spaces injected between inline elements."""
    s = el.get_text("") if isinstance(el, Tag) else str(el)
    return re.sub(r"\s+", " ", s).strip()


def load_manifest():
    rows = {}
    path = os.path.join(SRC, "manifest.tsv")
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            rows[row["url"]] = row
    return rows


def article_of(soup):
    art = soup.find("article", class_="page")
    if art is None:
        raise ValueError("no <article class=page>")
    return art


def expand_table(table):
    """Return (header, rows) with rowspan/colspan expanded into a full grid.
    Cells are Tag objects (shared between the cells a span covers)."""
    grid = []
    pending = {}  # col -> (cell, remaining rows)
    header = None
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        row, col, it = [], 0, iter(cells)
        while True:
            if col in pending:
                cell, left = pending[col]
                row.append(cell)
                if left <= 1:
                    del pending[col]
                else:
                    pending[col] = (cell, left - 1)
                col += 1
                continue
            cell = next(it, None)
            if cell is None:
                break
            rs = int(cell.get("rowspan", 1) or 1)
            cs = int(cell.get("colspan", 1) or 1)
            for k in range(cs):
                row.append(cell)
                if rs > 1:
                    pending[col] = (cell, rs - 1)
                col += 1
        while col in pending:  # spans continuing past the last real cell
            cell, left = pending[col]
            row.append(cell)
            pending[col] = (cell, left - 1) if left > 1 else None
            if pending[col] is None:
                del pending[col]
            col += 1
        # A header row is an all-<th> row, or any row DokuWiki put in <thead>
        # (MQTT and setviewereffect have a trailing empty <td> in theirs).
        in_thead = tr.parent is not None and tr.parent.name == "thead"
        if header is None and cells and (in_thead or all(c.name == "th" for c in cells)):
            header = [text(c) for c in row]
        else:
            grid.append(row)
    return header or [], grid


def code_names(cell):
    """Names written as <code> in a cell; fall back to comma-split text."""
    codes = [tight_text(c) for c in cell.find_all("code")]
    codes = [c for c in codes if c]
    if codes:
        return codes
    return [t.strip() for t in re.split(r"[,\n]", tight_text(cell)) if t.strip()]


def split_conditions(cell):
    """Split a permissions/abilities cell into [{name, condition?}].
    Names are the <code> items outside parentheses; text inside
    parentheses after a name is kept verbatim as its condition."""
    out, depth, cond, cond_codes = [], 0, [], []
    for node in cell.descendants:
        if isinstance(node, NavigableString):
            if node.find_parent("code") is not None and node.find_parent("code") in cell.find_all("code"):
                if depth == 0:
                    if out and cond:
                        out[-1]["condition"] = strip_ws("".join(cond))
                        out[-1]["condition_codes"] = cond_codes
                    cond, cond_codes = [], []
                    out.append({"name": strip_ws(str(node))})
                else:
                    cond.append(str(node))
                    cond_codes.append(strip_ws(str(node)))
                continue
            for ch in str(node):
                if ch == "(":
                    depth += 1
                    if depth == 1:
                        continue
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        continue
                if depth > 0:
                    cond.append(ch)
    if out and cond:
        out[-1]["condition"] = strip_ws("".join(cond))
        out[-1]["condition_codes"] = cond_codes
    if not out:
        out = [{"name": t.strip()} for t in re.split(r",", tight_text(cell)) if t.strip()]
    return [o for o in out if o["name"]]


def strip_ws(s):
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- struct table

def load_struct_rows():
    """Rows of the struct aggregation table on api/commands (all pages).
    Returns {page_slug: {name, parameters, description, permissions, changes}}."""
    out = {}
    files = [f for f in os.listdir(os.path.join(SRC, "api"))
             if f == "commands.html" or f.startswith("commands@ofs=")]
    for fn in sorted(files):
        soup = BeautifulSoup(open(os.path.join(SRC, "api", fn), encoding="utf-8"), "html.parser")
        agg = soup.find("div", class_="structaggregation")
        if not agg:
            continue
        table = agg.find("table")
        fields = [th.get("data-field", "").split(".")[-1] for th in table.find_all("th")]
        for tr in table.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if not tds:
                continue
            rec = {f: tds[i] for i, f in enumerate(fields) if i < len(tds)}
            a = rec["name"].find("a", href=True)
            slug = urlparse(a["href"]).path.rstrip("/").split("/")[-1] if a else text(rec["name"]).lower()
            out[slug] = {"name": tight_text(rec["name"]),
                         "parameters": tight_text(rec.get("parameters", "")) if "parameters" in rec else "",
                         "description": tight_text(rec["description"]) if "description" in rec else "",
                         "permissions": tight_text(rec["permissions"]) if "permissions" in rec else "",
                         "changes": tight_text(rec["changes"]) if "changes" in rec else "",
                         "pid": tr.get("data-pid", "")}
    return out


# ---------------------------------------------------------------- metadata

def parse_changelog(art):
    """[{date, entries: [text]}] from DokuWiki wrap_changelog boxes."""
    out = []
    for box in art.find_all("div", class_="wrap_changelog"):
        cur = None
        for el in box.find_all(["p", "ul", "ol"], recursive=False):
            if el.name == "p":
                cur = {"date": tight_text(el), "entries": []}
                out.append(cur)
            else:
                if cur is None:
                    cur = {"date": "", "entries": []}
                    out.append(cur)
                cur["entries"] += [tight_text(li) for li in el.find_all("li", recursive=False)]
    return out


ADDED_RE = re.compile(r"^(?:Release\s+)?(?P<v>[A-Za-z]?[\d.]+[\w.]*)\s*-\s*(?:the command (?:was|has been) )?"
                      r"(?:added|introduced)\.?$", re.I)


def since_version(changelog, struct_changes):
    """Version the command was introduced in, only when explicitly stated as
    '<version> - added.' (the wording the docs use)."""
    cands = [e for c in changelog for e in c["entries"]]
    if struct_changes:
        cands += [struct_changes]
    for e in cands:
        m = ADDED_RE.match(e.strip())
        if m:
            return m.group("v")
    return None


def parse_tables(art, cmd_slug, page_url):
    """Extract command-table facts and parameter tables."""
    info = {"command_names": [], "required": [], "permissions": [], "group_abilities": [],
            "required_notes": {}, "alternatives": {}, "required_text": [],
            "permissions_conditions": {}, "group_abilities_conditions": {},
            "permissions_text": [], "group_abilities_text": [],
            "params": collections.OrderedDict(), "other_tables": 0}
    for table in art.find_all("table"):
        header, grid = expand_table(table)
        h = [x.lower() for x in header]
        if not h and grid and len(grid[0]) == 4 and grid[0][3].find("pre") is not None \
                and tight_text(grid[0][0]).lower() == cmd_slug.lower():
            # Command table written without its header row (seen on a few
            # pages); assume the standard four columns.
            h = ["command", "required parameters", "required corrade permissions", "example"]
            log["headerless_command_table"].append(cmd_slug)
        if h and h[0] == "command" and any("required parameters" in x for x in h):
            for row in grid:
                cells = dict(zip(h, row))
                info["command_names"] += code_names(cells["command"])
                for k, cell in cells.items():
                    if "required parameters" in k:
                        items = split_conditions(cell)
                        for i, item in enumerate(items):
                            if item["name"] not in info["required"]:
                                info["required"].append(item["name"])
                            if "condition" in item:
                                # e.g. "firstname, lastname (or agent by UUID)"
                                prev = [item["name"]]
                                if item["name"] == "lastname" and i and items[i - 1]["name"] == "firstname":
                                    prev = ["firstname", "lastname"]
                                info["required_notes"][item["name"]] = item["condition"]
                                for alt in item.get("condition_codes", []):
                                    info["alternatives"].setdefault(alt, [])
                                    info["alternatives"][alt] += [x for x in prev
                                                                  if x not in info["alternatives"][alt]]
                        t = tight_text(cell)
                        if "(" in t and t not in info["required_text"]:
                            info["required_text"].append(t)
                    elif "permission" in k or "abilit" in k or "group power" in k:
                        # "Required Group Abilities", or "Required Abilities" (12 estate/parcel pages)
                        key = "permissions" if "permission" in k else "group_abilities"
                        items = split_conditions(cell)
                        if key == "group_abilities":
                            # Ability names are written "Section→Ability"; the
                            # cell's other <code> items are prose (parameter
                            # names, values) and stay in group_abilities_text.
                            items = [{"name": re.sub(r"\s*→\s*", "→", i["name"])}
                                     for i in items if "→" in i["name"]]
                        for item in items:
                            if item["name"] not in info[key]:
                                info[key].append(item["name"])
                            if "condition" in item:
                                info[key + "_conditions"][item["name"]] = item["condition"]
                        t = tight_text(cell)
                        if t != ", ".join(info[key]) and t not in info[key + "_text"]:
                            info[key + "_text"].append(t)
            continue
        if h and re.match(r"^(optional |required )?parameters?$", h[0]):
            optional = h[0].startswith("optional")
            for row in grid:
                cells = list(zip(h, row))
                pcell = cells[0][1]
                pname_list = code_names(pcell)
                pname = pname_list[0] if pname_list else text(pcell)
                if not pname:
                    continue
                p = info["params"].setdefault(pname, {"name": pname, "table": h[0],
                                                     "optional_table": optional, "values": []})
                val = {}
                seen_cells = [pcell]
                for k, cell in cells[1:]:
                    if any(cell is c for c in seen_cells):
                        continue  # colspan repeat
                    seen_cells.append(cell)
                    if k == "example" or k.startswith("example"):
                        continue  # example code stays in the body only
                    t = tight_text(cell)
                    if not t:
                        continue
                    if k.startswith("possible value"):
                        key = "value"
                    elif k == "description":
                        key = "description"
                    else:
                        key = re.sub(r"\W+", "_", k).strip("_")
                    base, n = key, 2
                    while key in val:
                        key = f"{base}_{n}"
                        n += 1
                    val[key] = t
                if val and val not in p["values"]:
                    p["values"].append(val)
            continue
        if h and h[0] == "action" and "description" in h and len(h) > 2:
            # inventory: "Action | Required Parameter | Optional Parameter |
            # Description". The first column holds values of the `action`
            # parameter, not parameter names.
            p = info["params"].setdefault("action", {"name": "action", "table": h[0],
                                                     "optional_table": False, "values": []})
            for row in grid:
                val, seen_cells = {}, []
                for k, cell in zip(h, row):
                    if any(cell is c for c in seen_cells):
                        continue  # colspan repeat
                    seen_cells.append(cell)
                    t = tight_text(cell)
                    if t:
                        val["value" if k == "action" else re.sub(r"\W+", "_", k).strip("_")] = t
                if val and val not in p["values"]:
                    p["values"].append(val)
            log["action_tables"].append(cmd_slug)
            continue
        info["other_tables"] += 1
    return info


def build_parameters(info):
    params = []
    seen = set()
    for name in info["required"]:
        p = info["params"].get(name)
        entry = {"name": name, "required": True}
        if name in info["required_notes"]:
            entry["note"] = info["required_notes"][name]
        if p and p["optional_table"]:
            # The page contradicts itself: the name is in the command table's
            # Required Parameters cell *and* in an Optional Parameter(s) table
            # (addclassified type, batchdeletefromrole role,
            # getremoteparcelinfodata global). Keep "required" and say so.
            entry["also_listed_optional"] = True
            log["required_and_optional"].append(name)
        if p:
            entry.update(_param_detail(p))
        params.append(entry)
        seen.add(name)
    # Names given as alternatives in the required-parameters cell, e.g.
    # "lastname (or agent by UUID)": required unless the alternative is used.
    for name, alt_to in info["alternatives"].items():
        if name in seen:
            continue
        entry = {"name": name, "required": True, "alternative_to": alt_to}
        p = info["params"].get(name)
        if p:
            entry.update(_param_detail(p))
        params.append(entry)
        seen.add(name)
    for name, p in info["params"].items():
        if name in seen:
            continue
        # Listed in an "Optional Parameter" table -> optional. Listed only in a
        # plain "Parameter" table but not in the command's required list ->
        # the page does not say (often conditionally required): null.
        entry = {"name": name, "required": False if p["optional_table"] else None,
                 "table": p["table"]}
        entry.update(_param_detail(p))
        params.append(entry)
    return params


def _param_detail(p):
    vals = p["values"]
    d = {}
    if len(vals) == 1 and set(vals[0]) <= {"description"}:
        d["description"] = vals[0]["description"]
    elif vals:
        d["values"] = vals
    return d


# ---------------------------------------------------------------- body

def rewrite_href(href, cmd_slugs, slug_to_name, self_slug, related):
    if href.startswith("#"):
        return href
    u = urlparse(urljoin(BASE + "/", href))
    if u.netloc == "grimore.org" and u.path.startswith(CMD_PREFIX) and not u.query:
        slug = u.path[len(CMD_PREFIX):].rstrip("/")
        if slug in cmd_slugs:
            name = slug_to_name[slug]
            if slug != self_slug:
                related.append(name)
            return fname(name) + (("#" + u.fragment) if u.fragment else "")
    if u.netloc == "grimore.org" or not u.netloc:
        return urljoin(BASE + "/", href)
    return href


def fname(name):
    return re.sub(r'[/\\:*?"<>|%]', lambda m: "%%%02X" % ord(m.group()), name) + ".html"


def convert_body(art, slug, cmd_slugs, slug_to_name, related, unknown):
    art = BeautifulSoup(str(art), "html.parser").find("article")
    # Chrome inside the article.
    for c in art.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for sel in ["div.dw__toc", "div#dw__toc", "div.secedit", "form", "div.editbutton_section",
                "div.docInfo", "div.tags", "script", "style"]:
        for el in art.select(sel):
            el.decompose()
    # Page title (first h1) is supplied by the CMS from metadata.
    first = art.find(re.compile(r"^h[1-6]$"))
    page_title = None
    if first is not None and first.name == "h1":
        page_title = text(first)
        first.decompose()

    # Code blocks.
    for pre in art.find_all("pre"):
        cls = pre.get("class") or []
        lang = "lsl" if any(c in LSL_LANGS for c in cls) else "text"
        if "code" in cls or "file" in cls:
            other = [c for c in cls if c not in ("code", "file")]
            if other and not set(other) & LSL_LANGS:
                log["code_langs"].append(f"{slug}: {' '.join(other)} -> text")
        body = pre.get_text()
        new = art.new_tag("pre") if False else BeautifulSoup("", "html.parser").new_tag("pre")
        code = BeautifulSoup("", "html.parser").new_tag("code", attrs={"class": f"language-{lang}"})
        code.string = body
        new.append(code)
        # DokuWiki <file> blocks have a download header dl.code; drop that header only.
        pre.replace_with(new)
    # DokuWiki <code>/<file> blocks with a filename: dl > dt (download link
    # named after the file) + dd > pre. Keep the filename as a paragraph.
    for dl in art.find_all("dl", class_=["code", "file"]):
        dt_ = dl.find("dt")
        if dt_:
            dt_.name = "p"
            dt_.attrs = {}
        for dd in dl.find_all("dd", recursive=False):
            dd.unwrap()
        dl.unwrap()
    # Footnotes: markers and back-links become plain "1)" text; the footnote
    # block (div.footnotes > div.fn) is kept after a rule, one <p> per note.
    for a in art.find_all("a", class_=["fn_top", "fn_bot"]):
        a.unwrap()
    for fns in art.find_all("div", class_="footnotes"):
        for fn in fns.find_all("div", class_="fn"):
            fn.name = "p"
            fn.attrs = {}
        fns.insert_before(BeautifulSoup("<hr/>", "html.parser").hr)

    # Images: LaTeX -> its source text; other images -> link to the media.
    for img in art.find_all("img"):
        cls = img.get("class") or []
        if "latex_inline" in cls or "latex_displayed" in cls:
            img.replace_with(NavigableString(img.get("alt", "")))
            continue
        src = urljoin(BASE + "/", img.get("src", ""))
        label = img.get("alt") or img.get("title") or src.rsplit("/", 1)[-1]
        parent_a = img.find_parent("a")
        if parent_a is not None and parent_a.find("img") is img and len(parent_a.contents) == 1:
            img.replace_with(NavigableString(f"[image: {label}]"))
            parent_a["href"] = urljoin(BASE + "/", parent_a.get("href", src))
        else:
            a = BeautifulSoup("", "html.parser").new_tag("a", href=src)
            a.string = f"[image: {label}]"
            img.replace_with(a)
        log["images"].append(f"{slug}: {label}")
    # Video/audio -> link to the media file.
    for media in art.find_all(["video", "audio"]):
        a = media.find("a", href=True)
        src = a["href"] if a else (media.find("source") or {}).get("src", "")
        label = text(a) if a else src.rsplit("/", 1)[-1]
        new = BeautifulSoup("", "html.parser").new_tag("a", href=urljoin(BASE + "/", src))
        new.string = f"[{media.name}: {label}]"
        media.replace_with(new)
        log["media"].append(f"{slug}: {label}")

    # Notice boxes -> blockquote; other wrap boxes -> unwrap.
    for div in art.find_all("div"):
        cls = set(div.get("class") or [])
        if cls & NOTICE_WRAPS:
            div.name = "blockquote"
            div.attrs = {}
            log["notices"].append(f"{slug}: {' '.join(sorted(cls & NOTICE_WRAPS))}")

    # Headings: page h1 sections become h2, and so on; clamp at h4.
    for h in art.find_all(re.compile(r"^h[1-6]$")):
        lvl = min(int(h.name[1]) + 1, 4)
        hid = h.get("id")
        h.name = f"h{lvl}"
        h.attrs = {"id": hid} if hid else {}

    # Tables: thead/tbody structure.
    for table in art.find_all("table"):
        thead = table.find("thead", recursive=False)
        loose = [tr for tr in table.find_all("tr", recursive=False)]
        if loose:
            tbody = table.find("tbody", recursive=False)
            if tbody is None:
                tbody = BeautifulSoup("", "html.parser").new_tag("tbody")
                table.append(tbody)
            for tr in loose:
                tbody.append(tr.extract())
        if thead is None:
            # DokuWiki without thead: promote an all-<th> first row.
            pass

    # Links.
    for a in art.find_all("a"):
        href = a.get("href")
        if not href:
            a.unwrap()
            continue
        a.attrs = {"href": rewrite_href(href, cmd_slugs, slug_to_name, slug, related)}

    # Footnotes: DokuWiki puts them in div.footnotes inside the article.
    if art.find("div", class_="footnotes"):
        log["footnotes"].append(slug)

    # Generic cleanup: unwrap layout containers, drop attributes and classes.
    for el in list(art.find_all(True)):
        if el.parent is None:
            continue
        name = el.name
        if name == "code" and el.parent.name == "pre":
            continue
        if name in ("div", "span", "bdi", "label", "section", "u", "font", "abbr", "acronym", "small", "big"):
            el.unwrap()
            continue
        if name == "del" or name == "s" or name == "strike":
            log["strikethrough"].append(f"{slug}: {text(el)[:60]}")
            el.unwrap()
            continue
        if name not in ALLOWED:
            unknown[name] += 1
            log["unknown_tags"].append(f"{slug}: <{name}>")
            el.unwrap()
            continue
        keep = {}
        if name == "a":
            keep["href"] = el.get("href")
        elif name in ("th", "td"):
            for k in ("rowspan", "colspan"):
                if el.get(k) and el.get(k) != "1":
                    keep[k] = el.get(k)
        elif name in ("h2", "h3", "h4") and el.get("id"):
            keep["id"] = el.get("id")
        el.attrs = keep

    # Tidy whitespace: text right inside block containers.
    art.smooth()
    for el in art.find_all(["td", "th", "li", "p", "dd", "dt", "h2", "h3", "h4"]):
        _trim(el)
    for p in art.find_all("p"):
        if not p.get_text(strip=True) and not p.find(["a", "code", "br"]):
            p.decompose()

    html = art.decode_contents()
    html = re.sub(r"\n\s*\n+", "\n", html).strip() + "\n"
    return page_title, html


def _trim(el):
    if el.contents and isinstance(el.contents[0], NavigableString):
        s = el.contents[0].lstrip()
        el.contents[0].replace_with(s) if s else el.contents[0].extract()
    if el.contents and isinstance(el.contents[-1], NavigableString):
        s = el.contents[-1].rstrip()
        el.contents[-1].replace_with(s) if s else el.contents[-1].extract()


EXAMPLE_CMD_RE = re.compile(r'"command"\s*,\s*"([^"]+)"')


def choose_name(slug, art, info, struct_name):
    """The command name as sent to Corrade. Evidence, in order of trust:
    the example's "command", "<name>" pair, the command table's Command
    column, the struct index's name field, and prose 'The <code>x</code>
    command'. A candidate spelled like the URL slug (ignoring case) wins;
    if none matches (misspelled URL), the example's name is used. Every other
    spelling the page uses is returned as a variant, not corrected."""
    examples = []
    for pre in art.find_all("pre"):
        for m in EXAMPLE_CMD_RE.findall(pre.get_text()):
            if m not in examples:
                examples.append(m)
    prose = []
    for c in art.find_all("code"):
        if c.find_parent("pre") or c.find_parent("table"):
            continue
        nxt = c.next_sibling
        if isinstance(nxt, NavigableString) and re.match(r"\s*command\b", str(nxt)):
            t = tight_text(c)
            if t not in prose:
                prose.append(t)
    tables = list(dict.fromkeys(info["command_names"]))
    struct_l = [struct_name] if struct_name else []
    ordered = examples + tables + struct_l + prose
    match = [n for n in ordered if n.lower() == slug.lower()]
    if match:
        name = match[0]
    elif examples:
        name = examples[0]
    elif tables:
        name = tables[0]
    else:
        name = slug
    # Variants: spellings near the command's own name that differ from it.
    variants = []
    for n in examples + tables + struct_l:
        if n != name and n not in variants:
            variants.append(n)
    return name, variants


def first_sentence(s):
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    return m.group(1) if m else s


def meta_comment(meta):
    js = json.dumps(meta, ensure_ascii=False, indent=2)
    js = js.replace("--", "\\u002d\\u002d")
    return "<!--sldocs\n" + js + "\n-->\n"


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="write a JSON conversion report here")
    args = ap.parse_args()

    manifest = load_manifest()
    struct = load_struct_rows()
    cmd_dir = os.path.join(SRC, "api", "commands")
    slugs = sorted(f[:-5] for f in os.listdir(cmd_dir) if f.endswith(".html"))

    # Pass 1: command names (as sent to Corrade).
    names = {}
    souped = {}
    variant_map = {}
    for slug in slugs:
        soup = BeautifulSoup(open(os.path.join(cmd_dir, slug + ".html"), encoding="utf-8"), "html.parser")
        art = article_of(soup)
        info = parse_tables(art, slug, None)
        souped[slug] = (soup, art, info)
        name, variants = choose_name(slug, art, info, struct.get(slug, {}).get("name", ""))
        if variants:
            log["name_variants"].append(f"{slug}: -> {name!r}; page also uses {variants}")
        if name.lower() != slug.lower():
            log["name_differs_from_url"].append(f"{slug} -> {name}")
        variant_map[slug] = variants
        names[slug] = name

    lower = collections.Counter(n.lower() for n in names.values())
    if any(v > 1 for v in lower.values()):
        log["case_collisions"] = [k for k, v in lower.items() if v > 1]

    os.makedirs(OUT, exist_ok=True)
    unknown = collections.Counter()
    written = []
    for slug in slugs:
        soup, art, info = souped[slug]
        name = names[slug]
        url = f"{BASE}{CMD_PREFIX}{slug}"
        mrow = manifest.get(url, {})
        revision = mrow.get("date_modified") or mrow.get("sitemap_lastmod") or None
        s = struct.get(slug, {})
        changelog = parse_changelog(art)
        related = []
        page_title, body = convert_body(art, slug, set(slugs), names, related, unknown)

        summary = s.get("description", "")
        if not summary:
            # First prose paragraph outside changelog/notice boxes and tables.
            p = next((p for p in art.find_all("p")
                      if not p.find_parent("div", class_=["wrap_changelog", "wrap_important"])
                      and not p.find_parent("table") and tight_text(p)), None)
            summary = first_sentence(tight_text(p)) if p else ""
            log["summary_from_body"].append(slug)
        status = []
        for bq in art.find_all("div", class_="wrap_important"):
            if re.search(r"\bdeprecated\b", text(bq), re.I):
                status.append("deprecated")
                break
        meta = {
            "project": "corrade",
            "name": name,
            "kind": "command",
            "title": name,
            "page_title": page_title,
            "summary": summary,
            "aliases": [],
            "other_names_on_page": variant_map[slug],
            "categories": [],
            "related": sorted(set(related) - {name}),
            "status": status,
            "permissions": info["permissions"],
            "group_abilities": info["group_abilities"],
            "parameters": build_parameters(info),
            "since": since_version(changelog, s.get("changes", "")),
            "changelog": changelog,
            "url": url,
            "sources": [{"type": "web", "ref": url, "revision": revision}],
            "generated": GENERATED,
        }
        if info["required_text"]:
            meta["required_parameters_text"] = " / ".join(info["required_text"])
        for key in ("permissions", "group_abilities"):
            if info[key + "_conditions"]:
                meta[key + "_conditions"] = info[key + "_conditions"]
            if info[key + "_text"]:
                meta[key + "_text"] = " / ".join(info[key + "_text"])
        if s:
            meta["index_entry"] = {k: s[k] for k in ("parameters", "permissions", "changes") if s.get(k)}
        if not info["permissions"]:
            log["no_permissions"].append(slug)
        if not info["command_names"]:
            log["no_command_table"].append(slug)
        out = os.path.join(OUT, fname(name))
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            # house style: American spelling (tools/style/american.py)
            f.write(americanize_page(meta_comment(meta) + body))
        written.append(name)

    not_converted = sorted(r["url"] for r in manifest.values()
                           if not r["url"].startswith(BASE + CMD_PREFIX))
    report = {"converted": len(written), "unknown_tags": dict(unknown),
              "not_converted": not_converted, **{k: v for k, v in log.items()}}
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    print(f"converted {len(written)} command pages; {len(not_converted)} non-command pages skipped",
          file=sys.stderr)
    for k, v in log.items():
        print(f"  {k}: {len(v)}", file=sys.stderr)


if __name__ == "__main__":
    main()
