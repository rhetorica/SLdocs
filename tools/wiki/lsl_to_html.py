#!/usr/bin/env python3
"""Convert the LSL wiki snapshot (raw MediaWiki wikitext) into SLdocs HTML fragments.

Usage:
    python3 tools/wiki/lsl_to_html.py [--src lsl/wiki-2025-02-25] [--out lsl/html] [--only llSay,touch_start]

How it works
------------
1. *Selection* (mwparserfromhell): every Main-namespace page whose top-level
   template is {{LSL Function}}, {{LSL Function/Headless}}, {{LSL Event}} or
   {{LSL Constant}}, plus a fixed list of type / keyword / flow-control pages.
2. *Expansion*: a small MediaWiki preprocessor (brace matching, template
   arguments, parser functions, the Variables extension) expands each page using
   the wiki's own templates from Template/.  Presentational leaf templates
   (LSLP, HoverText, LSL DefineRow, LSL Hex, Footnote, ...) are overridden in
   Python so they produce clean markup.  The page-level templates (LSL Function,
   LSL Function/Headless + /Head, LSL Event, LSL Constant, LSL Generic) are
   emulated in Python: their parameter/variable logic is reproduced (including
   the inject-N hooks), and their sections are captured instead of rendered.
3. *Rendering*: the expanded wikitext of every section is converted to HTML
   (tables, headings, links, bold/italic, lists, paragraphs, pre) and then
   sanitised with BeautifulSoup to the element whitelist in
   meta/html-conventions.md.

Unknown templates (no source in the snapshot and no override) are rendered by
emitting their positional arguments, and counted; see the generated README.
"""

import argparse
import collections
import datetime
import html
import json
import math
import os
import re
import sys
import urllib.parse

import mwparserfromhell
from bs4 import BeautifulSoup, NavigableString, Comment, Tag

WIKI_URL = "https://wiki.secondlife.com/wiki/"
GENERATED = datetime.date.today().isoformat()

# --------------------------------------------------------------------------
# Titles
# --------------------------------------------------------------------------

NAMESPACES = {"main": "", "template": "Template", "category": "Category", "user": "User",
              "talk": "Talk", "user talk": "User talk", "template talk": "Template talk",
              "category talk": "Category talk", "image": "File", "file": "File",
              "help": "Help", "project": "Project", "second life wiki": "Project",
              "mediawiki": "MediaWiki", "special": "Special"}


def ucfirst(s):
    return s[:1].upper() + s[1:]


def norm_title(t):
    """Normalise a wiki title: underscores -> spaces, collapse, first letter caps."""
    t = html.unescape(t).replace("_", " ").strip()
    t = re.sub(r"\s+", " ", t)
    if t.startswith(":"):
        t = t[1:].strip()
    if ":" in t:
        ns, rest = t.split(":", 1)
        key = ns.strip().lower()
        if key in NAMESPACES and NAMESPACES[key]:
            return NAMESPACES[key] + ":" + ucfirst(rest.strip())
    return ucfirst(t)


def wiki_url(title, anchor=""):
    t = title.replace(" ", "_")
    u = WIKI_URL + urllib.parse.quote(t, safe="/:()!,'*;@$-._~")
    if anchor:
        u += "#" + urllib.parse.quote(anchor.replace(" ", "_"), safe="/:()!,'*;@$-._~")
    return u


# --------------------------------------------------------------------------
# Source snapshot
# --------------------------------------------------------------------------

class Snapshot:
    def __init__(self, root):
        self.root = root
        self.pages = {}       # norm title -> dict(path,title,page_id,rev)
        with open(os.path.join(root, "manifest.tsv"), encoding="utf-8") as f:
            next(f)
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 5:
                    continue
                path, title, pid, rev, reason = parts[:5]
                self.pages[norm_title(title)] = dict(path=path, title=title, page_id=pid, rev=rev, reason=reason)
        self.redirects = {}
        rp = os.path.join(root, "redirects.tsv")
        if os.path.exists(rp):
            with open(rp, encoding="utf-8") as f:
                next(f)
                for line in f:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) >= 2:
                        self.redirects[norm_title(parts[0])] = norm_title(parts[1])
        self._cache = {}

    def resolve(self, title):
        t = norm_title(title)
        seen = set()
        while t in self.redirects and t not in seen and t not in self.pages:
            seen.add(t)
            t = self.redirects[t]
        return t

    def exists(self, title):
        return self.resolve(title) in self.pages

    def text(self, title):
        t = self.resolve(title)
        if t not in self.pages:
            return None
        if t not in self._cache:
            with open(os.path.join(self.root, self.pages[t]["path"]), encoding="utf-8") as f:
                self._cache[t] = f.read()
        return self._cache[t]


# --------------------------------------------------------------------------
# Strip markers (opaque extension tags)
# --------------------------------------------------------------------------

MARKERS = {}
_marker_n = [0]
MARKER_RE = re.compile(r"\x7fUNIQ-(block|inline)-(\d+)\x7f")


def make_marker(tag, attrs, content):
    _marker_n[0] += 1
    n = _marker_n[0]
    kind = "block" if tag in ("pre", "syntaxhighlight", "source") else "inline"
    MARKERS[n] = (tag, attrs or "", content)
    return "\x7fUNIQ-%s-%d\x7f" % (kind, n)


RAW_TAG_RE = re.compile(
    r"<(nowiki|pre|syntaxhighlight|source|math)(\s[^>]*?)?(?:/>|>(.*?)</\1\s*>)",
    re.I | re.S)


def strip_raw(text):
    def rep(m):
        tag = m.group(1).lower()
        if m.group(3) is None:          # self-closing
            return ""
        return make_marker(tag, m.group(2), m.group(3))
    text = RAW_TAG_RE.sub(rep, text)
    text = re.sub(r"<!--.*?(?:-->|$)", "", text, flags=re.S)
    return text


def for_transclusion(text):
    if re.search(r"<onlyinclude>", text, re.I):
        text = "".join(re.findall(r"<onlyinclude>(.*?)(?:</onlyinclude>|$)", text, re.S | re.I))
    text = re.sub(r"<noinclude>.*?(?:</noinclude>|$)", "", text, flags=re.S | re.I)
    text = re.sub(r"</?includeonly\s*>", "", text, flags=re.I)
    return text


def for_view(text):
    text = re.sub(r"<includeonly>.*?(?:</includeonly>|$)", "", text, flags=re.S | re.I)
    text = re.sub(r"</?(?:noinclude|onlyinclude)\s*>", "", text, flags=re.I)
    return text


# --------------------------------------------------------------------------
# Preprocessor tree
# --------------------------------------------------------------------------

class Tpl:
    __slots__ = ("parts",)

    def __init__(self, parts):
        self.parts = parts


class Arg:
    __slots__ = ("parts",)

    def __init__(self, parts):
        self.parts = parts


class _Piece:
    __slots__ = ("ch", "count", "parts")

    def __init__(self, ch, count):
        self.ch = ch
        self.count = count
        self.parts = [[]]


def _add(lst, x):
    if isinstance(x, str):
        if not x:
            return
        if lst and isinstance(lst[-1], str):
            lst[-1] += x
            return
    lst.append(x)


def _flatten_piece(p, into):
    _add(into, p.ch * p.count)
    for i, part in enumerate(p.parts):
        if i:
            _add(into, "|")
        for x in part:
            _add(into, x)


TOKEN_RE = re.compile(r"\{\{+|\}\}+|\[\[+|\]\]+|\|")


def parse_tree(text):
    root = []
    stack = []

    def cur():
        return stack[-1].parts[-1] if stack else root

    pos = 0
    for m in TOKEN_RE.finditer(text):
        _add(cur(), text[pos:m.start()])
        pos = m.end()
        tok = m.group(0)
        c = tok[0]
        L = len(tok)
        if c == "{":
            stack.append(_Piece("{", L))
        elif c == "[":
            stack.append(_Piece("[", L))
        elif c == "|":
            if stack and stack[-1].ch == "{":
                stack[-1].parts.append([])
            else:
                _add(cur(), "|")
        elif c == "}":
            while L >= 2 and stack and stack[-1].ch == "{":
                top = stack[-1]
                matched = min(L, top.count)
                k = 3 if matched >= 3 else (2 if matched == 2 else 0)
                if not k:
                    break
                node = Arg(top.parts) if k == 3 else Tpl(top.parts)
                top.count -= k
                L -= k
                if top.count >= 2:
                    top.parts = [[node]]
                else:
                    stack.pop()
                    tgt = cur()
                    if top.count == 1:
                        _add(tgt, "{")
                    _add(tgt, node)
            _add(cur(), "}" * L)
        elif c == "]":
            if stack and stack[-1].ch == "[" and L >= 2:
                top = stack.pop()
                matched = min(L, top.count)
                tgt = cur()
                if top.count > matched:
                    _add(tgt, "[" * (top.count - matched))
                _add(tgt, "[" * matched)
                for i, part in enumerate(top.parts):
                    if i:
                        _add(tgt, "|")
                    for x in part:
                        _add(tgt, x)
                _add(tgt, "]" * matched)
                L -= matched
            _add(cur(), "]" * L)
    _add(cur(), text[pos:])
    while stack:
        p = stack.pop()
        _flatten_piece(p, cur())
    return root


def split_named(part):
    """Return (name_nodes, value_nodes) if the part is name=value at top level."""
    for i, x in enumerate(part):
        if isinstance(x, str) and "=" in x:
            a, b = x.split("=", 1)
            return part[:i] + ([a] if a else []), ([b] if b else []) + part[i + 1:]
    return None


# --------------------------------------------------------------------------
# Expression evaluator for #expr / #ifexpr
# --------------------------------------------------------------------------

class ExprError(Exception):
    pass


_EXPR_TOK = re.compile(r"\s*(\d+\.?\d*(?:e[+-]?\d+)?|\.\d+|<=|>=|<>|!=|[-+*/^()=<>]|mod|and|or|not|round|div|e|pi|trunc|floor|ceil|abs|ln|sqrt)", re.I)


def eval_expr(s):
    s = html.unescape(s).replace("−", "-").strip()
    if not s:
        return ""
    toks = []
    pos = 0
    while pos < len(s):
        m = _EXPR_TOK.match(s, pos)
        if not m:
            if s[pos:].strip() == "":
                break
            raise ExprError(s)
        toks.append(m.group(1).lower())
        pos = m.end()
    i = [0]

    def peek():
        return toks[i[0]] if i[0] < len(toks) else None

    def nxt():
        t = peek()
        i[0] += 1
        return t

    def primary():
        t = nxt()
        if t is None:
            raise ExprError("eof")
        if t == "(":
            v = p_or()
            if nxt() != ")":
                raise ExprError(")")
            return v
        if t == "-":
            return -primary()
        if t == "+":
            return primary()
        if t == "not":
            return 0.0 if primary() else 1.0
        if t in ("trunc", "floor", "ceil", "abs", "ln", "sqrt"):
            v = primary()
            return {"trunc": math.trunc, "floor": math.floor, "ceil": math.ceil, "abs": abs,
                    "ln": math.log, "sqrt": math.sqrt}[t](v)
        if t == "e":
            return math.e
        if t == "pi":
            return math.pi
        try:
            return float(t)
        except ValueError:
            raise ExprError(t)

    def power():
        v = primary()
        while peek() == "^":
            nxt()
            v = v ** primary()
        return v

    def mul():
        v = power()
        while peek() in ("*", "/", "mod", "div"):
            op = nxt()
            r = power()
            if op == "*":
                v = v * r
            elif op in ("/", "div"):
                if r == 0:
                    raise ExprError("div0")
                v = v / r
            else:
                r = int(r)
                if r == 0:
                    raise ExprError("div0")
                v = float(int(math.fmod(int(v), r)))
        return v

    def add():
        v = mul()
        while peek() in ("+", "-"):
            op = nxt()
            r = mul()
            v = v + r if op == "+" else v - r
        return v

    def rnd():
        v = add()
        while peek() == "round":
            nxt()
            r = int(add())
            v = round(v, r)
        return v

    def cmp():
        v = rnd()
        while peek() in ("=", "<>", "!=", "<", ">", "<=", ">="):
            op = nxt()
            r = rnd()
            v = float({"=": v == r, "<>": v != r, "!=": v != r, "<": v < r, ">": v > r,
                       "<=": v <= r, ">=": v >= r}[op])
        return v

    def p_and():
        v = cmp()
        while peek() == "and":
            nxt()
            r = cmp()
            v = float(bool(v) and bool(r))
        return v

    def p_or():
        v = p_and()
        while peek() == "or":
            nxt()
            r = p_and()
            v = float(bool(v) or bool(r))
        return v

    v = p_or()
    if peek() is not None:
        raise ExprError("trailing")
    return v


def fmt_num(v):
    if isinstance(v, str):
        return v
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(v)


def _num(s):
    try:
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Expander
# --------------------------------------------------------------------------

class Frame:
    def __init__(self, title, args=None, parent=None):
        self.title = title
        self.args = args or {}     # key -> (nodes, frame, named)
        self.cache = {}
        self.parent = parent


class Call:
    """Lazy access to a template call's arguments, for Python overrides."""

    def __init__(self, ex, args, frame):
        self.ex = ex
        self.args = args
        self.frame = frame
        self.cache = {}

    def has(self, key):
        return str(key) in self.args

    def get(self, key, default=""):
        key = str(key)
        if key not in self.args:
            return default
        if key not in self.cache:
            nodes, fr, named = self.args[key]
            v = self.ex.expand(nodes, fr)
            self.cache[key] = v.strip() if named else v
        return self.cache[key]

    def __call__(self, key, default=""):
        return self.get(key, default)

    def s(self, key, default=""):
        return self.get(key, default).strip()

    def positional(self):
        out = []
        i = 1
        while str(i) in self.args:
            out.append(self.get(i))
            i += 1
        return out


MAGIC_VARS = {"PAGENAME", "PAGENAMEE", "FULLPAGENAME", "FULLPAGENAMEE", "NAMESPACE", "NAMESPACEE",
              "BASEPAGENAME", "SUBPAGENAME", "SITENAME", "CURRENTYEAR", "!", "!!", "=", "LANGUAGE"}


class Expander:
    def __init__(self, snap, page_title):
        self.snap = snap
        self.page_title = norm_title(page_title)
        self.vars = {}
        self.depth = 0
        self.footnotes = []          # list of [text]
        self.footnote_handles = {}
        self.issues = []             # (id, text)
        self.heads = []
        self.doc = None
        self.unknown = collections.Counter()
        self.categories = []
        self.tree_cache = {}

    # -- helpers ------------------------------------------------------------
    def V(self, k, d=""):
        return self.vars.get(k, d)

    def expand_text(self, text, frame=None):
        return self.expand(parse_tree(text), frame or Frame(self.page_title))

    def expand(self, nodes, frame):
        out = []
        for x in nodes:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, Tpl):
                out.append(self.call(x, frame))
            else:
                out.append(self.arg(x, frame))
        return "".join(out)

    def arg(self, node, frame):
        name = self.expand(node.parts[0], frame).strip()
        if name in frame.args:
            if name not in frame.cache:
                nodes, fr, named = frame.args[name]
                v = self.expand(nodes, fr)
                frame.cache[name] = v.strip() if named else v
            return frame.cache[name]
        if len(node.parts) > 1:
            return self.expand(node.parts[1], frame)
        return "{{{" + name + "}}}"

    def build_args(self, parts, frame):
        args = {}
        n = 0
        for part in parts:
            sp = split_named(part)
            if sp is not None:
                key = self.expand(sp[0], frame).strip()
                args[key] = (sp[1], frame, True)
            else:
                n += 1
                args[str(n)] = (part, frame, False)
        return args

    def invoke(self, title, kv):
        """Invoke a template from Python with already-expanded string arguments."""
        args = {str(k): ([v], None, False) for k, v in kv.items()}
        return self.call_named(title, args, Frame(self.page_title))

    # -- template call --------------------------------------------------------
    def call(self, node, frame):
        self.depth += 1
        try:
            if self.depth > 80:
                return ""
            name = self.expand(node.parts[0], frame).strip()
            if not name:
                return "{{}}"
            if ":" in name:
                fn, first = name.split(":", 1)
                key = fn.strip().lower()
                if key.startswith("#") or key in PF_MAGIC:
                    return self.parser_function(key, first, node.parts[1:], frame)
            if name in MAGIC_VARS:
                return self.magic_var(name)
            args = self.build_args(node.parts[1:], frame)
            return self.call_named(name, args, frame)
        finally:
            self.depth -= 1

    def call_named(self, name, args, frame):
        if name.startswith(":"):
            title = norm_title(name[1:])
            if ":" not in title:
                title = ucfirst(title)
        else:
            t = norm_title(name)
            if ":" in name and t.split(":")[0] in NAMESPACES.values():
                title = t
            else:
                title = "Template:" + t
        title = self.snap.resolve(title)
        short = title[9:] if title.startswith("Template:") else title
        ov = OVERRIDES.get(short)
        if ov is not None:
            return ov(self, Call(self, args, frame))
        if title.startswith("Template:Issues/") or title.startswith("Template:Issue/"):
            return tpl_issue(self, Call(self, args, frame), title.split("/", 1)[1])
        src = self.snap.text(title)
        if src is None:
            return self.unknown_template(short, Call(self, args, frame))
        if title not in self.tree_cache:
            self.tree_cache[title] = parse_tree(strip_raw(for_transclusion(src)))
        return self.expand(self.tree_cache[title], Frame(title, args, frame))

    def unknown_template(self, name, call):
        self.unknown[name] += 1
        pos = [p.strip() for p in call.positional() if p.strip()]
        if not pos:
            for k in ("text", "content", "title", "desc", "description"):
                if call.has(k) and call.s(k):
                    pos.append(call.s(k))
        return " ".join(pos)

    def magic_var(self, name):
        t = self.page_title
        ns = t.split(":", 1)[0] if ":" in t and t.split(":", 1)[0] in NAMESPACES.values() else ""
        page = t[len(ns) + 1:] if ns else t
        return {"PAGENAME": page, "PAGENAMEE": page.replace(" ", "_"),
                "FULLPAGENAME": t, "FULLPAGENAMEE": t.replace(" ", "_"),
                "NAMESPACE": ns, "NAMESPACEE": ns, "BASEPAGENAME": page.split("/")[0],
                "SUBPAGENAME": page.split("/")[-1], "SITENAME": "Second Life Wiki",
                "CURRENTYEAR": "2025", "!": "|", "!!": "||", "=": "=", "LANGUAGE": "en"}[name]

    # -- parser functions -------------------------------------------------------
    def parser_function(self, key, first, rest, frame):
        ex = lambda part: self.expand(part, frame)
        exs = lambda part: self.expand(part, frame).strip()

        def argn(i, d=""):
            return exs(rest[i]) if i < len(rest) else d

        first_s = first.strip()
        if key == "#if":
            return argn(0) if first_s else argn(1)
        if key == "#ifeq":
            a, b = first_s, argn(0)
            na, nb = _num(a), _num(b)
            eq = (na == nb) if (na is not None and nb is not None) else (a == b)
            return argn(1) if eq else argn(2)
        if key == "#expr":
            try:
                return fmt_num(eval_expr(first_s))
            except Exception:
                return '<strong class="error">Expression error</strong>'
        if key == "#ifexpr":
            try:
                v = eval_expr(first_s)
            except Exception:
                return '<strong class="error">Expression error</strong>'
            return argn(0) if (v != "" and v) else argn(1)
        if key == "#switch":
            val = first_s
            found = False
            default = None
            last_pos = None
            for part in rest:
                sp = split_named(part)
                if sp is None:
                    v = exs(part)
                    last_pos = v
                    if v == val or (_num(v) is not None and _num(val) is not None and _num(v) == _num(val)):
                        found = True
                    continue
                k = exs(sp[0])
                last_pos = None
                if found or k == val or (_num(k) is not None and _num(val) is not None and _num(k) == _num(val)):
                    return exs(sp[1])
                if k == "#default":
                    default = sp[1]
            if last_pos is not None and not found:
                return last_pos
            return exs(default) if default is not None else ""
        if key == "#ifexist":
            t = first_s
            exists = self.snap.exists(t) or bool(self.snap.text(t))
            return argn(0) if exists else argn(1)
        if key == "#var":
            v = self.vars.get(first_s, "")
            if v == "" and rest:
                return argn(0)
            return v
        if key in ("#vardefine", "#vardefineecho"):
            v = argn(0)
            self.vars[first_s] = v
            return v if key == "#vardefineecho" else ""
        if key == "#varexists":
            return argn(0, "1") if first_s in self.vars else argn(1)
        if key == "#pos":
            hay = first
            needle = ex(rest[0]) if rest else " "
            off = int(_num(argn(1, "0")) or 0)
            p = hay.find(needle, off) if needle else -1
            return str(p) if p >= 0 else ""
        if key == "#rpos":
            needle = ex(rest[0]) if rest else " "
            p = first.rfind(needle)
            return str(p) if p >= 0 else "-1"
        if key == "#sub":
            s = first
            start = int(_num(argn(0, "0")) or 0)
            ln = argn(1, "")
            ln = int(_num(ln)) if _num(ln) is not None else None
            if start < 0:
                start = max(0, len(s) + start)
            if ln is None or ln == 0:
                return s[start:]
            if ln < 0:
                return s[start:len(s) + ln]
            return s[start:start + ln]
        if key == "#len":
            return str(len(first_s))
        if key == "#replace":
            return first_s.replace(ex(rest[0]) if rest else " ", ex(rest[1]) if len(rest) > 1 else "")
        if key == "#explode":
            d = ex(rest[0]) if rest else " "
            idx = int(_num(argn(1, "0")) or 0)
            ps = first_s.split(d)
            try:
                return ps[idx]
            except IndexError:
                return ""
        if key in ("#urlencode", "urlencode"):
            return urllib.parse.quote_plus(first_s)
        if key == "anchorencode":
            return first_s.replace(" ", "_")
        if key == "#tag":
            tag = first_s.lower()
            content = argn(0)
            if tag in ("pre", "syntaxhighlight", "source", "nowiki"):
                return make_marker(tag, "", content)
            return "<%s>%s</%s>" % (tag, content, tag)
        if key == "#titleparts":
            ps = first_s.split("/")
            n = int(_num(argn(0, "0")) or 0)
            return "/".join(ps[:n] if n else ps)
        if key == "lc":
            return first.lower()
        if key == "uc":
            return first.upper()
        if key == "lcfirst":
            return first_s[:1].lower() + first_s[1:]
        if key == "ucfirst":
            return ucfirst(first_s)
        if key in ("padleft", "padright"):
            n = int(_num(argn(0, "0")) or 0)
            pad = argn(1, "0") or "0"
            s = first_s
            if len(s) >= n:
                return s
            fill = (pad * n)[: n - len(s)]
            return fill + s if key == "padleft" else s + fill
        if key in ("displaytitle", "defaultsort", "defaultsortkey", "#language", "int", "ns"):
            return ""
        if key in ("fullurl", "localurl", "canonicalurl"):
            return wiki_url(first_s)
        if key == "formatnum":
            return first_s
        if key == "plural":
            return argn(0) if _num(first_s) == 1 else argn(1, argn(0))
        self.unknown["#" + key.lstrip("#")] += 1
        return first_s


PF_MAGIC = {"lc", "uc", "lcfirst", "ucfirst", "padleft", "padright", "anchorencode", "urlencode",
            "fullurl", "localurl", "canonicalurl", "displaytitle", "defaultsort", "defaultsortkey",
            "int", "ns", "formatnum", "plural"}


# #iferror is implemented as a wrapper.
_orig_pf = Expander.parser_function


def _parser_function(self, key, first, rest, frame):
    if key == "#iferror":
        first_s = first.strip()
        err = 'class="error"' in first_s
        if err:
            return self.expand(rest[0], frame).strip() if rest else ""
        if len(rest) > 1:
            return self.expand(rest[1], frame).strip()
        return first_s
    return _orig_pf(self, key, first, rest, frame)


Expander.parser_function = _parser_function

# --------------------------------------------------------------------------
# Leaf template overrides
# --------------------------------------------------------------------------

OVERRIDES = {}


def override(*names):
    def deco(fn):
        for n in names:
            OVERRIDES[norm_title(n)] = fn
        return fn
    return deco


@override("LSL Header", "Multi-lang", "RightToc", "LSL Injection Test", "LSL Unhelpful", "LSL Sort",
          "Anchor", "Prettytable", "Hl2", "Hl3", "Footnotes", "NavNextPrev", "Help", "LSL Wikibook Index",
          "LSL Bug Icon", "JiraSearch", "JiraSearch/1", "JiraSearch/2", "JiraSearch/LSL Issues", "Lowercase",
          "Needs Translation", "Needs translation", "Languages", "LSL Other Languages", "Clear", "-",
          "Documentation", "Wikibook Index", "TOCright", "Toc", "LSL Haiku", "Haiku", "HoverTextStyle",
          "LSL Function/docs", "Collapsible Table", "LSL L10n Lookup", "Void", "Red Box", "LSL Needs Example")
def tpl_empty(ex, a):
    return ""


@override("PBR")
def tpl_pbr(ex, a):
    return "\n\n"


@override("LSLP", "LSLPT", "LSL Param")
def tpl_lslp(ex, a):
    disp = a.s(2) or a.s(1)
    return "<var>%s</var>" % disp if disp else ""


@override("LSL DefineRow")
def tpl_definerow(ex, a):
    cells = [a.s(1), a.s(2), a.s(3), a.s(4)]
    return "\x01ROW\x02" + "\x02".join(c.replace("\x01", "") for c in cells) + "\x01"


@override("LSL Parameter Link")
def tpl_paramlink(ex, a):
    return a.s(2) or a.s(1)


@override("HoverText", "Hovertext", "Hover")
def tpl_hovertext(ex, a):
    return a.s(1)


@override("HoverLink")
def tpl_hoverlink(ex, a):
    target = a.s(1)
    text = a.s(3) or target
    if not target or target.startswith("#"):
        return text
    return "[[%s|%s]]" % (target, text)


@override("CAL")
def tpl_cal(ex, a):
    t = a.s(1)
    return "[[:Category:%s|%s]]" % (t, a.s(2) or t)


def a_an(word):
    w = re.sub(r"<[^>]+>|\[\[(?:[^|\]]*\|)?|\]\]|'''?", "", word).strip().lower()
    return "an" if w[:1] in "aeiou" and w else "a"


@override("AAn")
def tpl_aan(ex, a):
    w = a.s(1)
    return "%s %s" % (a_an(w), w)


@override("It", "ItBlind")
def tpl_it(ex, a):
    w = a.s(1)
    return "%s %s" % (a_an(w), w)


@override("ItLink")
def tpl_itlink(ex, a):
    w = a.s(1)
    return "%s [[%s]]" % (a_an(w), w)


@override("Footnote")
def tpl_footnote(ex, a):
    text = a.s(1)
    handle = a.s("handle")
    if handle and handle in ex.footnote_handles:
        n = ex.footnote_handles[handle]
        if text and not ex.footnotes[n - 1]:
            ex.footnotes[n - 1] = text
    else:
        ex.footnotes.append(text)
        n = len(ex.footnotes)
        if handle:
            ex.footnote_handles[handle] = n
    return "<sup>[%d]</sup>" % n


@override("LSL Hex")
def tpl_hex(ex, a):
    h = a.s(1)
    dec = a.s(2)
    if not dec and h:
        try:
            v = int(h, 16)
            if v > 0x7FFFFFFF and len(h.lower().replace("0x", "")) <= 8:
                v -= 1 << 32
            dec = str(v)
        except ValueError:
            dec = ""
    if not h and dec:
        try:
            v = int(float(dec))
            if v < 0:
                v += 1 << 32
            h = "0x%X" % v
        except ValueError:
            h = dec
    ex.vars["c"] = dec
    if not ex.V("cvalue"):
        ex.vars["cvalue"] = dec
    ex.vars["h"] = h
    if not ex.V("hvalue"):
        ex.vars["hvalue"] = h
    return h


@override("Wikipedia", "wikipedia", "WikiPedia")
def tpl_wikipedia(ex, a):
    art = a.s(1) or a.s("article")
    text = a.s(2) or art
    return "[[wikipedia:%s|%s]]" % (art, text)


@override("Jira", "jira", "JIRA")
def tpl_jira(ex, a):
    i = a.s(1)
    t = a.s(2)
    if not i:
        return t
    return "[https://jira.secondlife.com/browse/%s %s]%s" % (i, i, (" " + t) if t else "")


@override("SVN")
def tpl_svn(ex, a):
    return " ".join(p.strip() for p in a.positional() if p.strip())


@override("KBwarning", "KBcaution", "KBtip", "KBnote", "KBhint", "LSL Tip", "Warning", "Note", "KBimportant")
def tpl_kb(ex, a):
    label = a.s("custom") or a.s("title")
    body = a.s(1) or a.s("text") or a.s("content")
    if label:
        return "\n<blockquote>'''%s''' %s</blockquote>\n" % (label, body)
    return "\n<blockquote>%s</blockquote>\n" % body


@override("void-box", "box", "Box")
def tpl_box(ex, a):
    title = a.s("title") or a.s(1)
    content = a.s("content") or a.s(2)
    out = "\n"
    if title:
        out += "<h3>%s</h3>\n" % title
    return out + content + "\n"


@override("User")
def tpl_user(ex, a):
    n = a.s(1)
    return "[[User:%s|%s]]" % (n, a.s(2) or n) if n else ""


@override("Interval")
def tpl_interval(ex, a):
    # {{Interval|gte=..|lte=..|...}} renders a range expression; render bounds as text
    parts = []
    for k, sym in (("gte", "≥"), ("gt", ">"), ("lte", "≤"), ("lt", "<")):
        if a.s(k):
            parts.append("%s %s" % (sym, a.s(k)))
    center = a.s("center") or a.s(1)
    txt = ", ".join(parts)
    if center and txt:
        return "%s (%s)" % (center, txt)
    return center or txt


@override("Interval/Footnote")
def tpl_interval_fn(ex, a):
    return ""


@override("Yes")
def tpl_yes(ex, a):
    return a.s(1) or "Yes"


@override("No")
def tpl_no(ex, a):
    return a.s(1) or "No"


@override("mono", "Mono")
def tpl_mono(ex, a):
    return "<code>%s</code>" % a.s(1) if a.s(1) else ""


@override("code", "Code")
def tpl_code(ex, a):
    return "<code>%s</code>" % a.s(1)


def tpl_issue(ex, a, ident):
    ident = ident.strip()
    if ident.lower() in ("v1", "bug check"):
        ident = a.s(1)
        text = a.s(2)
    else:
        text = a.s(1) or a.s("title")
    if ident and all(i != ident for i, _ in ex.issues):
        ex.issues.append((ident, text))
    return ""


@override("LSL Function/Head")
def tpl_head(ex, a):
    capture_head(ex, a)
    return ""


# --------------------------------------------------------------------------
# Page-level template emulation
# --------------------------------------------------------------------------

def run_mode(ex, a):
    mode = ex.V("mode") + a.s("mode")
    ex.vars["mode"] = mode
    ex.vars["self"] = ex.V("self") + a.s("self")
    a("inject-1")
    tm = {"god": "LSL Generic/god", "request": "LSL Generic/request", "pre-release": "LSL Generic/pre-release",
          "rc": "LSL Generic/RC", "preview": "LSL Generic/preview"}
    if mode in tm:
        ex.vars["_notice"] = ex.V("_notice") + ex.invoke(tm[mode], {"text": a.s("mode_text")})
    elif mode == "user":
        ex.vars["moded"] = "u" + ex.V("moded")
    if a.s("deprecated"):
        ex.invoke("LSL Generic/deprecated", {"1": a.s("deprecated"), "text": a.s("deprecated_text")})
    a("inject-2")


def p_vardefines(ex, a, hover_first=True):
    for i in range(1, 13):
        n = a.s("p%d_name" % i)
        for kind in ("hover", "desc"):
            k = "p_%s_%s" % (n, kind)
            ex.vars[k] = ex.V(k) + a("p%d_%s" % (i, kind))


def collect_params(ex, a):
    params = []
    for i in range(1, 13):
        n, t = a.s("p%d_name" % i), a.s("p%d_type" % i)
        if not (n or t):
            continue
        params.append(dict(name=n, type=t, subtype=a.s("p%d_subtype" % i),
                           desc=ex.V("p_%s_desc" % n)))
    return params


def accum(ex, var, val, sep="\n\n"):
    cur = ex.V(var)
    if cur.strip() or val.strip():
        ex.vars[var] = (cur + sep if cur.strip() else "") + val
    return ex.V(var)


def sleep_caveat(a):
    out = ""
    fs, ff, note = a.s("func_sleep"), a.s("func_sleep_frame"), a.s("func_sleep_note")
    try:
        fsv = float(fs) if fs else 0.0
    except ValueError:
        fsv = 0.0
    try:
        ffv = float(ff) if ff else 0.0
    except ValueError:
        ffv = 0.0
    if fsv > 0:
        out = "* This function causes the script to sleep for %s seconds. %s" % (fs, note)
    elif ffv > 0:
        out = "* This function causes the script to sleep for %s %s. %s" % (ff, "frames" if ffv > 1 else "frame", note)
    elif note:
        out = "* " + note
    return out


def return_sentence(rt, rst, rst_disp, rtext):
    if not rt:
        return ""
    if rst:
        disp = rst_disp or rst
        s = "Returns %s [[:Category:LSL %s/%s|%s]] (%s [[%s]])" % (a_an(disp), ucfirst(rt), rst, disp, a_an(rt), rt)
    else:
        s = "Returns %s [[%s]]" % (a_an(rt), rt)
    if rtext.strip():
        s += " " + rtext.strip()
    return s


def common_tail(ex, a):
    """The part shared by LSL Function and LSL Function/Headless after the header."""
    if a.s("spec"):
        accum(ex, "spec", a("spec"))
    if a.s("constants"):
        accum(ex, "constants_nb", a("constants"))
    ex.vars["bugs"] = ex.V("bugs") + "\n" + a("bugs")
    cav = sleep_caveat(a)
    if ex.V("caveats").strip():
        cav += "\n" + ex.V("caveats")
    if a.s("caveats") and a.s("caveats") != "none":
        cav += "\n" + a("caveats")
    ex.vars["caveats"] = cav
    for v, p in (("examples", "examples"), ("helpers", "helpers"), ("also_header", "also_header"),
                 ("also_footer", "also_footer"), ("notes", "notes"), ("history", "history"),
                 ("deepnotes", "deepnotes"), ("mono", "mono"), ("lso", "lso"), ("location", "location"),
                 ("messaging", "messaging")):
        if a.s(p):
            accum(ex, v, a(p))
    for v, p in (("simple-examples", "simple_examples"), ("complex-examples", "complex_examples"),
                 ("also_constants", "also_constants"), ("also_events", "also_events"),
                 ("also_functions", "also_functions"), ("also_articles", "also_articles"),
                 ("also_library", "also_library"), ("also_tests", "also_tests")):
        ex.vars[v] = ex.V(v) + "\n" + a(p)
    ex.vars["issues"] = ex.V("issues") + "\n" + a("issues")


def page_meta_from_params(ex, a):
    cats = []
    for i in range(1, 9):
        c = a.s("cat%d" % i)
        if c:
            cats.append(c)
    return cats


def build_function(ex, a):
    ex.vars["article_type"] = "function"
    func = a.s("func")
    ex.vars["name"] = func
    ex.vars["func_id"] = a.s("func_id") or ex.V("func_id")
    run_mode(ex, a)
    p_vardefines(ex, a)
    a("inject-3")
    if a.s("func_desc"):
        accum(ex, "header_desc", a("func_desc"))
    rtext = ex.V("return_text") + a("return_text") + a("Return_text") + a("Returns_text") + a("returns_text")
    ex.vars["return_text"] = rtext
    fn = "\n\n".join(x for x in (a("func_footnote").strip(), a("func_footer").strip(), ex.V("header_footnote_last").strip()) if x)
    if fn:
        accum(ex, "header_footnote", fn)
    common_tail(ex, a)
    head = dict(func=func, func_id=a.s("func_id"), sleep=a.s("func_sleep"), sleep_frame=a.s("func_sleep_frame"),
                energy=a.s("func_energy"), complexity=a.s("func_complexity"),
                return_type=a.s("return_type"), return_subtype=a.s("return_subtype"),
                return_sentence=return_sentence(a.s("return_type"), a.s("return_subtype"), a.s("return_subtype_disp"),
                                                rtext if not (a.s("returns_text") or a.s("Returns_text")) else rtext),
                params=collect_params(ex, a), desc=ex.V("header_desc"), footnote=ex.V("header_footnote"),
                caveats="", signature_extra=a.s("signature"))
    ex.doc = dict(kind="function", heads=[head], cats=page_meta_from_params(ex, a), summary_text="",
                  comments=a("comments"), newbie=a.s("newbie"))


def capture_head(ex, a):
    for k in ("header_desc", "header_footnote", "other_languages", "func_id"):
        ex.vars[k] = ""
    func = a.s("func")
    ex.vars["name"] = func
    ex.vars["func_id"] = a.s("func_id") or "?"
    if ex.V("headless") and not ex.V("active-head"):
        ex.vars["active-head"] = func
    a("inject-1")
    a("inject-2")
    p_vardefines(ex, a)
    a("inject-3")
    desc = a("func_desc") if a.s("func_desc") else ""
    rtext = a("return_text") + a("Return_text") + a("returns_text") + a("Returns_text")
    fn = "\n\n".join(x for x in (a("func_footnote").strip(), a("func_footer").strip()) if x)
    cav = sleep_caveat(a)
    if ex.V("caveats").strip():
        cav += "\n" + ex.V("caveats")
    if a.s("caveats") and a.s("caveats") != "none":
        cav += "\n" + a("caveats")
    if a.s("caveats") == "none":
        cav = ""
    ex.vars["caveats"] = ""
    ex.heads.append(dict(func=func, func_id=a.s("func_id"), sleep=a.s("func_sleep"), sleep_frame=a.s("func_sleep_frame"),
                         energy=a.s("func_energy"), complexity=a.s("func_complexity"),
                         return_type=a.s("return_type"), return_subtype=a.s("return_subtype"),
                         return_sentence=return_sentence(a.s("return_type"), a.s("return_subtype"),
                                                         a.s("return_subtype_disp"), rtext),
                         params=collect_params(ex, a), desc=desc, footnote=fn, caveats=cav,
                         signature_extra=a.s("signature"), mode=a.s("mode"), deprecated=a.s("deprecated")))


def build_headless(ex, a):
    ex.vars["article_type"] = "function"
    ex.vars["headless"] = "*"
    ex.vars["active-head"] = a.s("default")
    run_mode(ex, a)
    p_vardefines(ex, a)
    a("inject-3")
    summary = a("summary")
    a("head")
    a("inject-4")
    common_tail(ex, a)
    ex.doc = dict(kind="function", heads=list(ex.heads), cats=page_meta_from_params(ex, a),
                  summary_text=summary, comments=a("comments"), func=a.s("func"), newbie=a.s("newbie"))


def build_event(ex, a):
    ex.vars["article_type"] = "event"
    ev = a.s("event")
    ex.vars["name"] = ev
    if a.s("event_id"):
        ex.vars["event_id"] = a.s("event_id")
    run_mode(ex, a)
    p_vardefines(ex, a)
    a("inject-3")
    ex.vars["constants_nb"] = ex.V("constants_nb") + a("constants")
    if a.s("spec"):
        accum(ex, "spec", a("spec"))
    for v in ("examples", "helpers", "also_header", "notes", "location", "also_footer"):
        ex.vars[v] = ex.V(v) + a(v)
    for v in ("also_tests", "also_events", "also_functions", "also_articles", "also_library", "issues"):
        ex.vars[v] = ex.V(v) + "\n" + a(v)
    ex.vars["caveats"] = ex.V("caveats") + "\n" + a("caveats")
    for v in ("deepnotes", "mono", "lso", "history"):
        if a.s(v):
            ex.vars[v] = a(v) + ex.V(v)
    head = dict(func=ev, event_id=a.s("event_id"), delay=a.s("event_delay"), params=collect_params(ex, a),
                desc=a("event_desc"), footnote=(a("event_footnote") + a("event_footer")).strip(),
                signature_extra=a.s("signature"))
    ex.doc = dict(kind="event", heads=[head], cats=page_meta_from_params(ex, a), comments=a("comments"))


def build_constant(ex, a):
    ex.vars["article_type"] = "constant"
    name, typ = a.s("name"), a.s("type")
    ex.vars["type"] = typ
    ex.vars["name"] = name
    hv = a.s("hvalue")
    if hv:
        ex.vars["hvalue"] = hv
        ex.vars["rvalue"] = tpl_hex(ex, _Static({"1": hv, "2": a.s("value")}))
    else:
        ex.vars["hvalue"] = ""
        if a.s("value"):
            ex.vars["rvalue"] = a("value").strip()
    if a.s("dvalue"):
        ex.vars["rvalue"] = a.s("dvalue")
    a("inject-1")
    a("inject-2")
    a("inject-3")
    ex.vars["issues"] = ex.V("issues") + "\n" + a("issues")
    ex.vars["also_tests"] = ex.V("also_tests") + "\n" + a("also_tests")
    doc = dict(kind="constant", name=name, type=typ, subtype=a.s("subtype"), value=ex.V("rvalue"),
               hvalue=ex.V("hvalue"), cvalue=ex.V("cvalue"), comment=a.s("comment") or ex.V("comment"),
               desc="\n".join(x for x in (a("desc").strip(), ex.V("desc").strip()) if x),
               float=a("float") + ex.V("float"),
               blocks=[x for x in (a("pa") + ex.V("pa"), a("pb") + ex.V("pb"), a("pc") + ex.V("pc"), a("pd") + ex.V("pd")) if x.strip()],
               caveats="\n".join(x for x in (a("caveats").strip(), ex.V("caveats").strip()) if x),
               bugs=ex.V("bugs"),
               also_constants=a("constants") + "\n" + ex.V("constants") + "\n" + ex.V("also_constants"),
               also_functions=a("functions") + "\n" + ex.V("functions") + "\n" + ex.V("also_functions"),
               also_events=a("events") + "\n" + ex.V("events") + "\n" + ex.V("also_events"),
               also_articles=a("articles") + "\n" + ex.V("articles") + "\n" + ex.V("also_articles"),
               examples=a("examples") + ex.V("examples"), helpers=a("helpers") + ex.V("helpers"),
               notes="\n\n".join(x for x in (ex.V("notes").strip(), a("notes").strip()) if x),
               deepnotes=a("deepnotes") + ex.V("deepnotes"), history=a("history") + ex.V("history"),
               location=a("location") + ex.V("location"), signature_extra=a.s("signature"),
               cats=page_meta_from_params(ex, a))
    ex.doc = doc


class _Static:
    """Call-like object over fixed string args."""

    def __init__(self, d):
        self.d = d

    def s(self, k, d=""):
        return self.d.get(str(k), d).strip()

    def __call__(self, k, d=""):
        return self.d.get(str(k), d)

    get = __call__

    def has(self, k):
        return str(k) in self.d

    def positional(self):
        out = []
        i = 1
        while str(i) in self.d:
            out.append(self.d[str(i)])
            i += 1
        return out


def build_generic(ex, a):
    # LSL Generic reads everything from variables set by the page.
    ex.doc = dict(kind="generic")


PAGE_BUILDERS = {"LSL Function": build_function, "LSL Function/Headless": build_headless,
                 "LSL Event": build_event, "LSL Constant": build_constant, "LSL Generic": build_generic}


def make_page_override(tname, builder):
    def fn(ex, a):
        if a.frame.title != ex.page_title or ex.doc is not None:
            # nested use (e.g. a constant page transcluded into another page): ignore
            return ""
        builder(ex, a)
        return ""
    return fn


for _n, _b in PAGE_BUILDERS.items():
    OVERRIDES[norm_title(_n)] = make_page_override(_n, _b)


# --------------------------------------------------------------------------
# Wikitext -> HTML
# --------------------------------------------------------------------------

SRC_TAGS = set("b i u s strike del ins code tt var kbd samp sup sub small big span div p br hr table tr td th "
               "caption thead tbody tfoot ul ol li dl dt dd h1 h2 h3 h4 h5 h6 blockquote center font cite abbr "
               "em strong q dfn wbr bdi".split())
ALLOWED = set("p h2 h3 h4 ul ol li dl dt dd table thead tbody tr th td pre code a strong em b i sup sub br hr "
              "blockquote kbd var span".split())
BLOCK = {"p", "h2", "h3", "h4", "ul", "ol", "dl", "table", "pre", "blockquote", "hr", "div", "li", "dt", "dd"}
ROW_RE = re.compile(r"\x01ROW\x02(.*?)\x01", re.S)
CODE_LANGS = {"lsl": "lsl", "lsl2": "lsl", "lsl3": "lsl", "json": "json", "cpp": "cpp", "c++": "cpp", "c": "cpp"}


def do_quotes(line):
    arr = re.split(r"(''+)", line)
    if len(arr) == 1:
        return line
    nb = ni = 0
    for i in range(1, len(arr), 2):
        ln = len(arr[i])
        if ln == 4:
            arr[i - 1] += "'"
            arr[i] = "'''"
        elif ln > 5:
            arr[i - 1] += "'" * (ln - 5)
            arr[i] = "'''''"
        ln = len(arr[i])
        if ln == 2:
            ni += 1
        elif ln == 3:
            nb += 1
        elif ln == 5:
            ni += 1
            nb += 1
    if nb % 2 == 1 and ni % 2 == 1:
        fs = fm = fsp = None
        for i in range(1, len(arr), 2):
            if len(arr[i]) == 3:
                x1, x2 = arr[i - 1][-1:], arr[i - 1][-2:-1]
                if x1 == " ":
                    fsp = fsp or i
                elif x2 == " ":
                    fs = fs or i
                else:
                    fm = fm or i
        k = fs or fm or fsp
        if k:
            arr[k] = "''"
            arr[k - 1] += "'"
    state, buf, out = "", "", []
    for i, r in enumerate(arr):
        if i % 2 == 0:
            if state == "both":
                buf += r
            else:
                out.append(r)
            continue
        ln = len(r)
        if ln == 2:
            if state == "i":
                out.append("</i>"); state = ""
            elif state == "bi":
                out.append("</i>"); state = "b"
            elif state == "ib":
                out.append("</b></i><b>"); state = "b"
            elif state == "both":
                out.append("<b><i>" + buf + "</i>"); state = "b"
            else:
                out.append("<i>"); state += "i"
        elif ln == 3:
            if state == "b":
                out.append("</b>"); state = ""
            elif state == "bi":
                out.append("</i></b><i>"); state = "i"
            elif state == "ib":
                out.append("</b>"); state = "i"
            elif state == "both":
                out.append("<i><b>" + buf + "</b>"); state = "i"
            else:
                out.append("<b>"); state += "b"
        elif ln == 5:
            if state == "b":
                out.append("</b><i>"); state = "i"
            elif state == "i":
                out.append("</i><b>"); state = "b"
            elif state == "bi":
                out.append("</i></b>"); state = ""
            elif state == "ib":
                out.append("</b></i>"); state = ""
            elif state == "both":
                out.append("<i><b>" + buf + "</b></i>"); state = ""
            else:
                buf = ""; state = "both"
    if state in ("b", "ib"):
        out.append("</b>")
    if state in ("i", "bi", "ib"):
        out.append("</i>")
    if state == "bi":
        out.append("</b>")
    if state == "both" and buf:
        out.append("<b><i>" + buf + "</i></b>")
    return "".join(out)


def escape_text(t):
    def rep(m):
        if m.group(1):
            tag = re.match(r"</?([a-zA-Z0-9]+)", m.group(1)).group(1).lower()
            if tag in SRC_TAGS:
                return m.group(1)
            return html.escape(m.group(1), quote=False)
        return "&lt;" if m.group(0) == "<" else "&gt;"
    t = re.sub(r"(</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>]*)?/?>)|[<>]", rep, t)
    t = re.sub(r"&(?!#\d+;|#x[0-9a-fA-F]+;|[a-zA-Z][a-zA-Z0-9]*;)", "&amp;", t)
    return t


class Renderer:
    def __init__(self, local_map, self_file, ex):
        self.local = local_map        # norm title -> filename
        self.self_file = self_file
        self.ex = ex
        self.tokens = []
        self.categories = []
        self.links = []               # local filenames linked

    # ---- links -------------------------------------------------------------
    def tok(self, h):
        self.tokens.append(h)
        return "\x7fL%d\x7f" % (len(self.tokens) - 1)

    def resolve(self, target):
        t = target.strip().lstrip(":").strip()
        anchor = ""
        if "#" in t:
            t, anchor = t.split("#", 1)
        t = t.strip()
        if not t:
            return None
        if ":" in t:
            pre, rest = t.split(":", 1)
            pl = pre.strip().lower()
            if pl in ("wikipedia", "wp", "w"):
                return "https://en.wikipedia.org/wiki/" + urllib.parse.quote(rest.strip().replace(" ", "_"), safe="/:()!,'*;@$-._~")
            if pl in ("jira",):
                return "https://jira.secondlife.com/browse/" + rest.strip()
        nt = norm_title(t)
        if nt in self.local:
            f = self.local[nt]
            self.links.append(f)
            return f + ("#" + anchor.replace(" ", "_") if anchor else "")
        return wiki_url(nt, anchor)

    def ilink(self, m):
        target, label, trail = m.group(1), m.group(2), m.group(3) or ""
        raw = target.strip()
        if not raw:
            return m.group(0)
        colon = raw.startswith(":")
        t = raw.lstrip(":").strip()
        pl = t.split(":", 1)[0].strip().lower() if ":" in t else ""
        if pl in ("image", "file", "media") and not colon:
            return ""
        if pl == "category" and not colon:
            self.categories.append(t.split(":", 1)[1].strip())
            return ""
        if label is None:
            text = t
        elif label.strip() == "":
            text = re.sub(r"^[^:]*:|\s*\(.*\)$", "", t)
        else:
            text = label
        text = do_quotes(text) + trail
        href = self.resolve(t)
        if href is None:
            return text
        return self.tok('<a href="%s">%s</a>' % (html.escape(href), text))

    def elink(self, m):
        url, label = m.group(1), m.group(2)
        text = do_quotes(label.strip()) if label and label.strip() else url
        return self.tok('<a href="%s">%s</a>' % (html.escape(html.unescape(url)), text))

    def blink(self, m):
        url = m.group(1)
        trail = ""
        while url and url[-1] in ".,;:!?)'":
            trail = url[-1] + trail
            url = url[:-1]
        return self.tok('<a href="%s">%s</a>' % (html.escape(html.unescape(url)), url)) + trail

    # ---- tables -------------------------------------------------------------
    def tables(self, text):
        out = []
        stack = []   # per table: dict(cell=None|'td'|'th', tr=False, indent=n)
        for line in text.split("\n"):
            s = line.strip()
            m = re.match(r"^(:*)\s*\{\|(.*)$", s)
            if m:
                stack.append(dict(cell=None, tr=False, indent=len(m.group(1))))
                out.append("<dl><dd>" * len(m.group(1)) + "<table>")
                continue
            if not stack:
                out.append(line)
                continue
            st = stack[-1]
            if s.startswith("|}"):
                o = ""
                if st["cell"]:
                    o += "</%s>" % st["cell"]
                if st["tr"]:
                    o += "</tr>"
                o += "</table>" + "</dd></dl>" * st["indent"]
                stack.pop()
                out.append(o + s[2:])
                continue
            if s.startswith("|-"):
                o = ""
                if st["cell"]:
                    o += "</%s>" % st["cell"]
                if st["tr"]:
                    o += "</tr>"
                st["cell"] = None
                st["tr"] = True
                out.append(o + "<tr>")
                continue
            if s.startswith("|+"):
                o = ""
                if st["cell"]:
                    o += "</%s>" % st["cell"]
                    st["cell"] = None
                out.append(o + "<caption>" + self.cell_content(s[2:]) + "</caption>")
                continue
            if s[:1] in ("|", "!"):
                first = s[0]
                body = s[1:]
                cells = re.split(r"\|\||!!", body) if first == "!" else body.split("||")
                o = ""
                for c in cells:
                    if st["cell"]:
                        o += "</%s>" % st["cell"]
                    if not st["tr"]:
                        o += "<tr>"
                        st["tr"] = True
                    tag = "th" if first == "!" else "td"
                    st["cell"] = tag
                    attrs = ""
                    content = c
                    if "|" in c:
                        a, b = c.split("|", 1)
                        if "[[" not in a and "\x7f" not in a and "{{" not in a:
                            content = b
                            span = re.findall(r"(colspan|rowspan)\s*=\s*[\"']?(\d+)", a, re.I)
                            attrs = "".join(' %s="%s"' % (k.lower(), v) for k, v in span)
                    o += "<%s%s>%s" % (tag, attrs, content)
                out.append(o)
                continue
            out.append(line)
        while stack:
            st = stack.pop()
            o = ""
            if st["cell"]:
                o += "</%s>" % st["cell"]
            if st["tr"]:
                o += "</tr>"
            out.append(o + "</table>" + "</dd></dl>" * st["indent"])
        return "\n".join(out)

    def cell_content(self, c):
        if "|" in c:
            a, b = c.split("|", 1)
            if "[[" not in a:
                return b
        return c

    # ---- rows ---------------------------------------------------------------
    def rows(self, text, force_list=False):
        pieces = ROW_RE.split(text)
        out = []
        depth = 0
        for i, p in enumerate(pieces):
            if i % 2 == 0:
                for m in re.finditer(r"(?m)^\s*(\{\||\|\})", p):
                    depth += 1 if m.group(1) == "{|" else -1
                    depth = max(depth, 0)
                out.append(p)
                continue
            c = (p.split("\x02") + ["", "", "", ""])[:4]
            c = [x.strip() for x in c]
            desc = " ".join(x for x in (c[2], c[3]) if x)
            if depth and not force_list:
                out.append("\n|-\n| %s\n| %s\n| %s\n" % (c[0], c[1], desc))
            else:
                item = " ".join(x for x in (c[0], c[1]) if x)
                if desc:
                    item = (item + " – " + desc) if item else desc
                item = item.replace("\n", " ")
                if item.strip():
                    out.append("\n* " + item + "\n")
        return "".join(out)

    # ---- block levels -------------------------------------------------------
    OPEN_RE = re.compile(r"<(?:table|h[1-6]|tr|p|ul|ol|dl|li|caption)\b|</(?:tr|td|th)>", re.I)
    CLOSE_RE = re.compile(r"</(?:table|h[1-6]|p|ul|ol|dl|li|caption)>|<(?:td|th)\b|</?(?:blockquote|div|center)\b|<hr|\x7fUNIQ-block-", re.I)

    def blocks(self, text):
        out = []
        stack = []        # list of [char, itemtag]
        section = ""      # '', 'p', 'pre'
        in_block = False

        def close_para():
            nonlocal section
            if section == "p":
                out.append("</p>")
            elif section == "pre":
                out.append("</code></pre>")
            section = ""

        def open_list(c):
            if c == "*":
                stack.append(["*", "li"]); return "<ul><li>"
            if c == "#":
                stack.append(["#", "li"]); return "<ol><li>"
            if c == ";":
                stack.append([";", "dt"]); return "<dl><dt>"
            stack.append([":", "dd"]); return "<dl><dd>"

        def close_list():
            c, it = stack.pop()
            return "</%s></%s>" % (it, {"*": "ul", "#": "ol"}.get(c, "dl"))

        def next_item(c):
            top = stack[-1]
            if c in "*#":
                return "</li><li>"
            new = "dt" if c == ";" else "dd"
            o = "</%s><%s>" % (top[1], new)
            top[1] = new
            return o

        def same(a, b):
            return a == b or (a in ";:" and b in ";:")

        for line in text.split("\n"):
            m = re.match(r"^([*#:;]+)", line)
            if m and not line.startswith(":\x7f") or (m and True):
                pass
            if m:
                prefix = m.group(1)
                rest = line[len(prefix):]
                close_para()
                k = 0
                while k < len(stack) and k < len(prefix) and same(stack[k][0], prefix[k]):
                    k += 1
                o = ""
                if k == len(prefix) == len(stack):
                    o += next_item(prefix[-1])
                else:
                    while len(stack) > k:
                        o += close_list()
                    if len(prefix) <= k and k > 0:
                        o += next_item(prefix[k - 1])
                    for c in prefix[k:]:
                        o += open_list(c)
                if prefix[-1] == ";":
                    mm = self.find_colon(rest)
                    if mm is not None:
                        term, defn = rest[:mm], rest[mm + 1:]
                        stack[-1][1] = "dd"
                        rest = term + "</dt><dd>" + defn
                out.append(o + rest.strip())
                continue
            o = ""
            while stack:
                o += close_list()
            if o:
                out.append(o)
            t = line
            om, cm = self.OPEN_RE.search(t), self.CLOSE_RE.search(t)
            if om or cm:
                close_para()
                in_block = not cm
                out.append(t)
                continue
            if in_block:
                out.append(t)
                continue
            if t.startswith(" ") and (section == "pre" or t.strip()):
                if section != "pre":
                    close_para()
                    out.append('<pre><code class="language-text">')
                    section = "pre"
                out.append(t[1:])
                continue
            if not t.strip():
                close_para()
                continue
            if section != "p":
                close_para()
                out.append("<p>")
                section = "p"
            out.append(t)
        close_para()
        o = ""
        while stack:
            o += close_list()
        out.append(o)
        # join: inside pre keep newlines, elsewhere newline is fine too
        return "\n".join(out)

    @staticmethod
    def find_colon(s):
        depth = 0
        i = 0
        while i < len(s):
            if s.startswith("\x7fL", i):
                j = s.index("\x7f", i + 1)
                i = j + 1
                continue
            if s[i] == "<":
                depth += 1
            elif s[i] == ">":
                depth -= 1
            elif s[i] == ":" and depth <= 0:
                return i
            i += 1
        return None

    # ---- markers ------------------------------------------------------------
    @staticmethod
    def restore_markers(h):
        def rep(m):
            tag, attrs, content = MARKERS[int(m.group(2))]
            if tag in ("syntaxhighlight", "source"):
                lm = re.search(r"lang\s*=\s*[\"']?([\w+#-]+)", attrs or "")
                lang = CODE_LANGS.get(lm.group(1).lower(), "text") if lm else "lsl"
                code = content.strip("\n")
                if re.search(r"\binline\b", attrs or ""):
                    return "<code>%s</code>" % html.escape(code, quote=False)
                return '<pre><code class="language-%s">%s</code></pre>' % (lang, html.escape(code, quote=False))
            if tag == "pre":
                code = html.unescape(content).strip("\n")
                return '<pre><code class="language-text">%s</code></pre>' % html.escape(code, quote=False)
            if tag == "math":
                return "<code>%s</code>" % html.escape(content, quote=False)
            return html.escape(html.unescape(content), quote=False)
        for _ in range(5):
            n = MARKER_RE.sub(rep, h)
            if n == h:
                break
            h = n
        return h

    # ---- main ----------------------------------------------------------------
    def render(self, text, mode="section", force_list=False):
        if not text or not text.strip():
            return ""
        text = text.replace("\r\n", "\n")
        # <ref> footnotes
        def ref(m):
            body = m.group(2)
            nm = re.search(r'name\s*=\s*"?([^"/>]+)', m.group(1) or "")
            handle = ("ref:" + nm.group(1).strip()) if nm else ""
            return tpl_footnote(self.ex, _Static({"1": body or "", "handle": handle}))
        text = re.sub(r"<ref(\s[^>]*)?>(.*?)</ref>", ref, text, flags=re.S | re.I)
        def ref_reuse(m):
            nm = re.search(r'name\s*=\s*"?([^"/>]+)', m.group(1) or "")
            return tpl_footnote(self.ex, _Static({"handle": ("ref:" + nm.group(1).strip()) if nm else ""}))
        text = re.sub(r"<ref(\s[^>]*)/>", ref_reuse, text, flags=re.I)
        text = re.sub(r"</?references\s*/?>", "", text, flags=re.I)
        text = self.rows(text, force_list)
        text = re.sub(r"__[A-Z]+__", "", text)
        text = escape_text(text)
        text = self.tables(text)
        # headings
        def head(m):
            a, body, b = m.group(1), m.group(2), m.group(3)
            n = min(len(a), len(b), 6)
            body = a[n:] + body + b[:len(b) - n]
            return "<h%d>%s</h%d>" % (n, body.strip(), n)
        text = re.sub(r"(?m)^(=+)(.+?)(=+)[ \t]*$", head, text)
        text = re.sub(r"(?m)^-{4,}", "<hr>", text)
        link_re = re.compile(r"\[\[([^\[\]|]*)(?:\|((?:[^\[\]]|\[(?!\[)|\](?!\]))*))?\]\]([a-z]*)")
        for _ in range(4):
            n = link_re.sub(self.ilink, text)
            if n == text:
                break
            text = n
        text = "\n".join(do_quotes(l) for l in text.split("\n"))
        text = re.sub(r"\[((?:https?|ftp)://[^\s\]<>\"\x7f]+|mailto:[^\s\]\x7f]+)(?:[ \t]+([^\]\n]*))?\]", self.elink, text)
        text = re.sub(r"(?<![\w/\"=\x7f;])((?:https?|ftp)://[^\s<>\[\]\"\x7f]+)", self.blink, text)
        text = self.blocks(text)
        for _ in range(5):
            n = re.sub(r"\x7fL(\d+)\x7f", lambda m: self.tokens[int(m.group(1))], text)
            if n == text:
                break
            text = n
        text = self.restore_markers(text)
        return sanitize(text, mode)


def _split_parent(block):
    p = block.parent
    if p is None or p.name != "p":
        return False
    soup_new = BeautifulSoup("", "html.parser")
    before = soup_new.new_tag("p")
    after = soup_new.new_tag("p")
    seen = False
    for c in list(p.contents):
        if c is block:
            seen = True
            continue
        (after if seen else before).append(c.extract())
    block.extract()
    p.insert_before(before)
    p.insert_before(block)
    p.insert_before(after)
    p.decompose()
    return True


def sanitize(h, mode="section"):
    soup = BeautifulSoup(h, "html.parser")
    for c in soup.find_all(string=lambda x: isinstance(x, Comment)):
        c.extract()
    for t in soup.find_all(True):
        if t.decomposed:
            continue
        st = (t.get("style") or "").replace(" ", "").lower()
        cls = t.get("class") or []
        if "display:none" in st or "hidden-text" in cls:
            t.decompose()
    for t in soup.find_all(True):
        if t.decomposed:
            continue
        name = t.name
        if re.fullmatch(r"h[1-6]", name):
            lv = int(name[1])
            if mode == "section":
                lv = min(4, max(3, lv + 1))
            elif mode == "freeform":
                lv = min(4, max(2, lv))
            else:
                lv = min(4, max(2, lv))
            t.name = "h%d" % lv
        elif name in ("tt", "samp"):
            t.name = "code"
        elif name in ("cite", "dfn"):
            t.name = "i"
        elif name == "strong" and "error" in (t.get("class") or []):
            pass
        elif name == "img":
            t.decompose()
            continue
        elif name == "caption":
            t.name = "p"
            strong = soup.new_tag("strong")
            for c in list(t.contents):
                strong.append(c.extract())
            t.append(strong)
            tbl = t.find_parent("table")
            if tbl is not None:
                t.extract()
                tbl.insert_before(t)
        elif name == "tfoot":
            t.name = "tbody"
        if t.name not in ALLOWED or t.name == "span":
            t.unwrap()
            continue
        keep = {}
        if t.name == "a" and t.get("href"):
            keep["href"] = t["href"]
        if t.name == "code" and t.get("class"):
            c = [x for x in t["class"] if x.startswith("language-")]
            if c:
                keep["class"] = c[0]
        if t.name in ("td", "th"):
            for k in ("colspan", "rowspan"):
                if t.get(k):
                    keep[k] = t[k]
        t.attrs = keep
    # blocks inside <p>
    changed = True
    while changed:
        changed = False
        for b in soup.find_all(["pre", "table", "ul", "ol", "dl", "blockquote", "h2", "h3", "h4", "p", "hr"]):
            if b.parent is not None and b.parent.name == "p":
                if _split_parent(b):
                    changed = True
                    break
    # empty paragraphs / list items
    for p in soup.find_all(["p", "blockquote"]):
        if not p.get_text(strip=True) and not p.find(["code", "a", "pre", "table", "hr"]):
            p.decompose()
    for br in soup.find_all("br"):
        par = br.parent
        # trailing <br> at the end of a block
        nxt = br.next_sibling
        while nxt is not None and isinstance(nxt, NavigableString) and not nxt.strip():
            nxt = nxt.next_sibling
        if nxt is None and par is not None and par.name in ("p", "li", "dd", "td", "th", "[document]"):
            br.decompose()
    # wrap loose top-level inline content
    top = list(soup.contents)
    run = []
    def flush():
        if any((isinstance(x, NavigableString) and x.strip()) or isinstance(x, Tag) for x in run):
            p = soup.new_tag("p")
            run[0].insert_before(p)
            for x in run:
                p.append(x.extract())
            # strip leading/trailing whitespace
            if p.contents and isinstance(p.contents[0], NavigableString):
                p.contents[0].replace_with(p.contents[0].lstrip())
            if p.contents and isinstance(p.contents[-1], NavigableString):
                p.contents[-1].replace_with(p.contents[-1].rstrip())
            if not p.get_text(strip=True) and not p.find(["a", "code"]):
                p.decompose()
        run.clear()
    for x in top:
        if isinstance(x, Tag) and x.name in BLOCK:
            flush()
        else:
            run.append(x)
    flush()
    out = str(soup)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def plain(h):
    return re.sub(r"\s+", " ", BeautifulSoup(h, "html.parser").get_text(" ")).strip()


def first_sentence(text):
    text = text.strip()
    m = re.match(r"(.{15,}?[.!?])(\s|$)", text)
    s = m.group(1) if m else text
    if len(s) > 400:
        s = s[:397].rstrip() + "..."
    return s
