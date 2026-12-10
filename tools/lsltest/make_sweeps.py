#!/usr/bin/env python3
"""Generate the sweep case files in lsl/tests/ from page metadata and the viewer's keywords file.

    python tools/lsltest/make_sweeps.py

Writes, for Bunseki's `bunseki lsltest`:
- lsl/tests/sweep-constants.toml: every constant's value, as its page states it (`value`), and as
  sources/keywords_lsl_default.xml states it where that differs or there is no page;
- lsl/tests/sweep-functions.toml: every function's signature compiles: a call with the page's parameter types,
  assigned to its return type (and the keywords file's, where it differs);
- lsl/tests/sweep-events.toml: every event handler compiles with the page's parameter types (and the keywords
  file's, where they differ);
- lsl/tests/sweep-offline.md: where the pages and the keywords file disagree, and what couldn't be swept.

Pages marked unimplemented or removed are left out of the compile sweeps. Regenerate rather than edit.
"""

from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "wiki"))
import llsd  # noqa: E402

HTML = ROOT / "lsl" / "html"
OUT = ROOT / "lsl" / "tests"
TYPES = ("integer", "float", "string", "key", "vector", "rotation", "list")
DUMMY = {"integer": "0", "float": "0.0", "string": '""', "key": "NULL_KEY", "vector": "ZERO_VECTOR",
         "rotation": "ZERO_ROTATION", "list": "[]"}
SKIP_STATUS = {"unimplemented", "removed"}


def pages() -> dict[str, dict]:
    out = {}
    for f in sorted(HTML.glob("*.html")):
        m = re.match(r"<!--sldocs\s*(.*?)-->", f.read_text(encoding="utf-8"), re.S)
        if m:
            md = json.loads(m.group(1))
            out[md["name"]] = md
    return out


# ---------- values ----------

def lsl_unescape(s: str) -> str:
    """An LSL string literal's body: \\n, \\t, \\" and \\\\, plus the \\uXXXX and \\xXX the keywords file writes."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n == "u" and re.match(r"[0-9a-fA-F]{4}", s[i + 2:i + 6]):
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            if n == "x" and re.match(r"[0-9a-fA-F]{2}", s[i + 2:i + 4]):
                out.append(chr(int(s[i + 2:i + 4], 16)))
                i += 4
                continue
            out.append({"n": "\n", "t": "    ", '"': '"', "\\": "\\"}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def parse_value(t: str, raw: str, quoted: bool):
    """(expect table, tol) for a value as written on a page (quoted strings) or in the keywords file (bare,
    escapes doubled), or None if it can't be read."""
    v = raw.strip()
    if t in ("string", "key"):
        if quoted:
            if not (len(v) >= 2 and v[0] == '"' and v[-1] == '"') or re.search(r'(?<!\\)"', v[1:-1]) \
                    or "\ufffd" in v:   # an expression ("a"+llChar(21)), or a character lost in conversion
                return None
            v = v[1:-1]
        else:
            v = v.replace("\\\\", "\\")
        return {t: lsl_unescape(v)}, 0.0
    if t == "integer":
        try:
            n = int(v, 16) if re.fullmatch(r"-?0[xX][0-9a-fA-F]+", v) else int(v)
        except ValueError:
            return None
        if n >= 2 ** 31:
            n -= 2 ** 32   # hex literals over 0x7FFFFFFF wrap, as in LSL
        return ({t: n}, 0.0) if -2 ** 31 <= n < 2 ** 31 else None
    if t == "float":
        x = _float(v)
        return ({t: x[0]}, x[1]) if x else None
    if t in ("vector", "rotation"):
        m = re.fullmatch(r"<(.*)>", v)
        parts = [_float(p) for p in m.group(1).split(",")] if m else []
        if len(parts) != (3 if t == "vector" else 4) or not all(parts):
            return None
        return {t: [p[0] for p in parts]}, max(p[1] for p in parts)
    return None


def _float(s: str):
    s = s.strip().rstrip("fF")
    m = re.fullmatch(r"-?(\d*)\.?(\d*)(?:[eE][-+]?\d+)?", s)
    if not m or not (m.group(1) or m.group(2)):
        return None
    decimals = len(m.group(2))
    tol = 0.5 * 10 ** -decimals if decimals and "e" not in s.lower() and decimals < 8 else 0.0
    return float(s), tol


def same(a, b) -> bool:
    """Two expect tables alike once floats are 32-bit, as LSL holds them."""
    if a is None or b is None:
        return False
    (ta, va), = a[0].items()
    (tb, vb), = b[0].items()
    if ta != tb:
        return False
    if ta == "float":
        va, vb = [va], [vb]
    if ta in ("float", "vector", "rotation"):
        f = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]  # noqa: E731
        return [f(x) for x in va] == [f(x) for x in vb]
    return va == vb


# ---------- TOML ----------

def q(s: str) -> str:
    """A TOML basic string."""
    return json.dumps(s, ensure_ascii=False)


def lit(s: str) -> str:
    """LSL code as a TOML literal string (or a basic one if it holds a quote mark)."""
    return f"'{s}'" if "'" not in s and "\n" not in s else q(s)


def expect_toml(e: dict) -> str:
    (t, v), = e.items()
    if t in ("vector", "rotation"):
        v = "[" + ", ".join(repr(float(x)) for x in v) + "]"
    elif t == "float":
        v = repr(float(v))
    elif t == "integer":
        v = str(v)
    else:
        v = q(v)
    return f"{{ {t} = {v} }}"


def header(what: str) -> list[str]:
    return [f"# {what}", "# Generated by tools/lsltest/make_sweeps.py from lsl/html/ metadata and",
            "# sources/keywords_lsl_default.xml: regenerate rather than edit.", 'page = "(sweep)"', ""]


def claim(lines: list[str], cid: str, page: str, text: str, case: list[str]):
    lines += ["[[claim]]", f"id = {q(cid)}", f"page = {q(page)}", f"text = {q(text)}", "", "[[claim.case]]",
              *case, ""]


# ---------- sweeps ----------

def constants(kw: dict, pg: dict, notes: dict) -> list[str]:
    lines = header("Every constant's value: as its page states it, and as the keywords file does where it differs.")
    for name in sorted(set(kw["constants"]) | {n for n, m in pg.items() if m["kind"] == "constant"}):
        k = kw["constants"].get(name)
        page = pg.get(name) if pg.get(name, {}).get("kind") == "constant" else None
        got_page = got_kw = None
        if page and SKIP_STATUS & set(page.get("status", [])):
            # A feature request or a removed constant: nothing to compile against (the keywords file is still
            # checked if it lists the name)
            notes["skipped"].append(f"{name} ({', '.join(sorted(SKIP_STATUS & set(page['status'])))})")
        elif page and page.get("type") in TYPES and page.get("value") is not None:
            got_page = parse_value(page["type"], str(page["value"]), quoted=True)
            if not got_page:
                notes["unreadable"].append(f"{name}: page value {page['value']!r} ({page['type']})")
        if k and k.get("type") in TYPES:
            got_kw = parse_value(k["type"], str(k["value"]), quoted=False)
            if not got_kw:
                notes["unreadable"].append(f"{name}: keywords value {k['value']!r} ({k['type']})")
        if not page:
            notes["no_page"].append(name)
        if not k:
            notes["not_in_keywords"].append(name)
        if got_page:
            claim(lines, f"{name}.page", name, f"The page gives {name} = {page['value']} ({page['type']}).",
                  [f"expr = {lit(name)}", f"expect = {expect_toml(got_page[0])}"]
                  + ([f"tol = {got_page[1]!r}"] if got_page[1] else []))
        if got_kw and not same(got_kw, got_page):
            if got_page:
                notes["differ"].append(f"{name}: page {page['value']} ({page['type']}), keywords {k['value']} "
                                       f"({k['type']})")
            claim(lines, f"{name}.keywords", name,
                  f"keywords_lsl_default.xml gives {name} = {k['value']} ({k['type']}).",
                  [f"expr = {lit(name)}", f"expect = {expect_toml(got_kw[0])}"]
                  + ([f"tol = {got_kw[1]!r}"] if got_kw[1] else []))
    return lines


def call(name: str, ret: str, types: list[str]) -> str:
    c = f"{name}({', '.join(DUMMY[t] for t in types)});"
    return c if ret in ("void", "", None) else f"{ret} r = {c}"


def functions(kw: dict, pg: dict, notes: dict) -> list[str]:
    lines = header("Every function's signature compiles: called with its parameter types, assigned to its return type.")
    for name in sorted(set(kw["functions"]) | {n for n, m in pg.items() if m["kind"] == "function"}):
        k = kw["functions"].get(name)
        page = pg.get(name) if pg.get(name, {}).get("kind") == "function" else None
        if page and SKIP_STATUS & set(page.get("status", [])):
            notes["skipped"].append(f"{name} ({', '.join(sorted(SKIP_STATUS & set(page['status'])))})")
            page = None
            if not k:
                continue
        sig_page = sig_kw = None
        if page:
            types = [str(p.get("type")).lower() for p in page.get("params", [])]
            ret = (page.get("return_type") or "void").lower()
            if all(t in TYPES for t in types) and ret in TYPES + ("void",):
                sig_page = (ret, types)
            else:
                notes["unreadable"].append(f"{name}: page signature {page.get('signature')!r}")
        if k:
            sig_kw = (k["return"], [a[next(iter(a))]["type"] for a in k["arguments"]])
        if not page and name in pg:
            pass
        elif not page:
            notes["no_page"].append(name)
        if not k:
            notes["not_in_keywords"].append(name)
        if sig_page:
            claim(lines, f"{name}.page", name, f"The page gives the signature {page['signature']}",
                  [f"compile = {lit(call(name, *sig_page))}"])
        if sig_kw and sig_kw != sig_page:
            if sig_page:
                notes["differ"].append(f"{name}: page {sig_page[0]} ({', '.join(sig_page[1])}), keywords "
                                       f"{sig_kw[0]} ({', '.join(sig_kw[1])})")
            claim(lines, f"{name}.keywords", name, f"keywords_lsl_default.xml gives {sig_kw[0]} {name}"
                  f"({', '.join(sig_kw[1])}).", [f"compile = {lit(call(name, *sig_kw))}"])
    return lines


def handler(name: str, types: list[str]) -> str:
    return f"{name}({', '.join(f'{t} a{i}' for i, t in enumerate(types))})\n{{\n}}"


def events(kw: dict, pg: dict, notes: dict) -> list[str]:
    lines = header("Every event handler compiles with its parameter types.")
    for name in sorted(set(kw["events"]) | {n for n, m in pg.items() if m["kind"] == "event"}):
        k = kw["events"].get(name)
        page = pg.get(name) if pg.get(name, {}).get("kind") == "event" else None
        if page and SKIP_STATUS & set(page.get("status", [])):
            notes["skipped"].append(f"{name} ({', '.join(sorted(SKIP_STATUS & set(page['status'])))})")
            page = None
            if not k:
                continue
        t_page = [str(p.get("type")).lower() for p in page.get("params", [])] if page else None
        if t_page is not None and not all(t in TYPES for t in t_page):
            notes["unreadable"].append(f"{name}: page signature {page.get('signature')!r}")
            t_page = None
        t_kw = [a[next(iter(a))]["type"] for a in k["arguments"]] if k else None
        if not page:
            notes["no_page"].append(name)
        if not k:
            notes["not_in_keywords"].append(name)
        if t_page is not None:
            claim(lines, f"{name}.page", name, f"The page gives the signature {page['signature']}",
                  [f"compile = {q(handler(name, t_page))}", 'wrap = "event"'])
        if t_kw is not None and t_kw != t_page:
            if t_page is not None:
                notes["differ"].append(f"{name}: page ({', '.join(t_page)}), keywords ({', '.join(t_kw)})")
            claim(lines, f"{name}.keywords", name, f"keywords_lsl_default.xml gives {name}({', '.join(t_kw)}).",
                  [f"compile = {q(handler(name, t_kw))}", 'wrap = "event"'])
    return lines


def main():
    kw = llsd.load(str(ROOT / "sources" / "keywords_lsl_default.xml"))
    pg = pages()
    report = ["# Sweeps: pages against the keywords file", "",
              "Generated by `tools/lsltest/make_sweeps.py`, with the sweep case files beside it. No grid involved:",
              "this is what the page metadata and `sources/keywords_lsl_default.xml` say differently.", ""]
    for what, fn in (("constants", constants), ("functions", functions), ("events", events)):
        notes = {"differ": [], "unreadable": [], "no_page": [], "not_in_keywords": [], "skipped": []}
        lines = fn(kw, pg, notes)
        (OUT / f"sweep-{what}.toml").write_text("\n".join(lines), encoding="utf-8", newline="\n")
        n = sum(1 for line in lines if line == "[[claim]]")
        report += [f"## {what.capitalize()}", "", f"{n} claims in `sweep-{what}.toml`.", ""]
        for key, title in (("differ", "Page and keywords file disagree"), ("unreadable", "Couldn't read"),
                           ("no_page", "In the keywords file, no page"), ("not_in_keywords", "A page, not in the keywords file"),
                           ("skipped", "Left out (page status)")):
            if notes[key]:
                report += [f"### {title} ({len(notes[key])})", ""] + [f"- {x}" for x in notes[key]] + [""]
    (OUT / "sweep-offline.md").write_text("\n".join(report), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
