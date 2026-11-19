#!/usr/bin/env python3
"""Convert the LSL wiki snapshot (raw MediaWiki wikitext) into SLdocs HTML fragments.

Usage:
    python3 tools/wiki/lsl_to_html.py [--src lsl/wiki-2026-04-07] [--out lsl/html] [--only llSay,touch_start]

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
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "style"))
from american import americanize_page  # noqa: E402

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
            self.tree_cache[title] = parse_tree(strip_raw(for_transclusion(src.rstrip())))
        out = self.expand(self.tree_cache[title], Frame(title, args, frame))
        # MediaWiki prepends a newline when a template's output starts with block syntax
        if re.match(r"\{\||[:;#*]", out):
            out = "\n" + out
        return out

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
        return "%s(%s)" % (key.lstrip("#"), first_s)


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


@override("SpecialBox")
def tpl_specialbox(ex, a):
    head = a.s(1)
    body = a.s(3)
    out = "\n"
    if head:
        out += "<p><code>%s</code></p>\n" % head
    return out + body + "\n"


@override("GetSet")
def tpl_getset(ex, a):
    v = a.s(1)
    if v == "get":
        return a.s(2)
    if v == "set":
        return a.s(3)
    return a.s(2) + (a.s(4) or "/") + a.s(3)


@override("CL")
def tpl_cl(ex, a):
    t = a.s(1)
    return "[[:Category:%s|%s]]" % (t, a.s(2) or t)


@override("U")
def tpl_u(ex, a):
    n = a.s(1)
    return "[[User:%s|%s]]" % (n, a.s(2) or n) if n else ""


@override("Unicode")
def tpl_unicode(ex, a):
    return "U+" + a.s(1)


@override("String")
def tpl_string(ex, a):
    return '<code>"%s"</code>' % a.s(1)


@override("Maybe", "NoWrap", "Nowrap", "LL", "Date", "GreenText", "SLH", "BytesHover", "CopyAsComment", "Hint",
          "Abbr", "Red", "Green", "Blue", "Color")
def tpl_first(ex, a):
    return a.s(1) or a.s("content") or a.s("text")


@override("Em")
def tpl_em(ex, a):
    return "<em>%s</em>" % a.s(1)


@override("Samp")
def tpl_samp(ex, a):
    t = a.s(1)
    if "\n" in t:
        return make_marker("pre", "", t)
    return "<code>%s</code>" % t


@override("K", "Keypress", "KeyCombo", "Key press")
def tpl_keys(ex, a):
    keys = [k.strip() for k in a.positional() if k.strip()]
    return "+".join("<kbd>%s</kbd>" % k for k in keys)


@override("Issues")
def tpl_issues_bare(ex, a):
    i = a.s(1)
    if i and all(x != i for x, _ in ex.issues):
        ex.issues.append((i, a.s(2)))
    return ""


@override("LSL Const/ja")
def tpl_const_ja(ex, a):
    return ex.invoke("LSL Const", {k: a.get(k) for k in a.args})


@override("HistoryRow")
def tpl_historyrow(ex, a):
    return tpl_definerow(ex, _Static({"1": a.s(1), "2": a.s(2), "3": a.s(3), "4": a.s(4)}))


@override("Interval/Hover", "Interval/Text", "Interval/Text2")
def tpl_interval2(ex, a):
    return tpl_interval(ex, a)


@override("RFC")
def tpl_rfc(ex, a):
    n = a.s(1)
    t = a.s("target")
    return "[https://www.rfc-editor.org/rfc/rfc%s%s RFC %s]" % (n, ("#" + t) if t else "", n)


@override("Quote")
def tpl_quote(ex, a):
    return "\n<blockquote>%s</blockquote>\n" % (a.s(1) or a.s("text"))


@override("SourceLink/github", "SourceLink")
def tpl_sourcelink(ex, a):
    repo, path = a.s(1), a.s(2)
    line = a.s("line")
    if not path:
        return repo
    url = "https://github.com/secondlife/%s/blob/main/%s%s" % (repo, path, ("#L" + line) if line else "")
    return "[%s %s%s]" % (url, path, (":" + line) if line else "")


@override("Collapsible Table/Simple")
def tpl_colsimple(ex, a):
    title = a.s("title")
    content = re.sub(r"^\|\s*", "", a.s("content"))
    head = ("<p><b>%s</b></p>\n" % title) if title else ""
    return "\n" + head + content + "\n"


@override("CustomToggle", "CustomToggle/Collapsible", "Mrg", "Mrm", "Mra", "KBvideo")
def tpl_drop(ex, a):
    return ""


@override("Quaternion")
def tpl_quaternion(ex, a):
    # Template:Quaternion is not in the snapshot; on the Quaternion page it stands for the keyword itself.
    return "<b>quaternion</b>"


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
        ex.vars["_deprecated_by"] = a.s("deprecated")
        ex.vars["_deprecated_text"] = a.s("deprecated_text")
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
               hvalue=ex.V("hvalue"), cvalue=ex.V("cvalue"), comment=a.s("comment"),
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
            anc = t.split("#", 1)[1].strip() if "#" in t else ""
            if anc and norm_title(anc) in self.local:
                href = self.local[norm_title(anc)]
                self.links.append(href)
            else:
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
        # cell text glued to a row with "||" (e.g. {{LSL DefineRow|...}}{{!!}}[[x]]) belongs to that row
        for i in range(1, len(pieces), 2):
            nxt = pieces[i + 1] if i + 1 < len(pieces) else ""
            if nxt.startswith("||"):
                line, _, rest = nxt.partition("\n")
                pieces[i] += " " + line[2:].replace("||", " ")
                pieces[i + 1] = ("\n" + rest) if _ else ""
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
            c = [re.sub(r"^(?:\s|&nbsp;|&#160;|&#32;|\xa0)+|(?:\s|&nbsp;|&#160;|&#32;|\xa0)+$", "", x) for x in c]
            desc = " ".join(x for x in (c[2], c[3]) if x)
            if depth and not force_list:
                out.append("\n|-\n| %s\n| %s\n| %s\n" % (c[0], c[1], desc))
            else:
                item = " ".join(x for x in (c[0], c[1]) if x)
                if desc:
                    item = (item + " – " + desc) if item else desc
                item = item.replace("\n", " ").replace("||", " ")
                if item.strip():
                    out.append("\n* \x03" + item + "\n")
        res = "".join(out)
        res = re.sub(r"\n[ \t\n]*\n(?=\* \x03)", "\n", res)
        return res.replace("\x03", "")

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
        def raw(m):
            return MARKER_RE.sub(raw, MARKERS[int(m.group(2))][2])

        def rep(m):
            tag, attrs, content = MARKERS[int(m.group(2))]
            content = MARKER_RE.sub(raw, content)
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
        text = re.sub(r"(?m)^\|\s*(?=\{\|)", "", text)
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
    for tbl in soup.find_all("table"):
        if tbl.parent is not None and tbl.parent.name in ("tr", "table", "tbody", "thead"):
            td = soup.new_tag("td")
            tbl.wrap(td)
            if td.parent.name != "tr":
                tr = soup.new_tag("tr")
                td.wrap(tr)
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
    for p in soup.find_all(["dd", "dt", "li"]):
        if not p.get_text(strip=True) and not p.find(["code", "a", "pre", "table", "hr", "ul", "ol", "dl"]):
            p.decompose()
    for p in soup.find_all(["dl", "ul", "ol"]):
        if not p.find(["li", "dd", "dt"]):
            p.decompose()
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
    for h in soup.find_all(["h2", "h3", "h4"]):
        if not h.get_text(strip=True):
            h.decompose()
    for tr in soup.find_all("tr"):
        if not tr.find(["td", "th"]):
            tr.decompose()
    for tbl in soup.find_all("table"):
        if not tbl.find("tr"):
            tbl.decompose()
    for t in soup.find_all(["p", "li", "dt", "dd", "td", "th", "h2", "h3", "h4"]):
        if t.contents and isinstance(t.contents[0], NavigableString):
            t.contents[0].replace_with(t.contents[0].lstrip())
        if t.contents and isinstance(t.contents[-1], NavigableString):
            t.contents[-1].replace_with(t.contents[-1].rstrip())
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


def mask_literal_markup(body):
    """Encode literal '[[', '{{' and \'\'\' (present in the source as nowiki text) as entities
    outside <pre>, so they cannot be mistaken for unconverted wiki markup."""
    parts = re.split(r"(<pre>.*?</pre>)", body, flags=re.S)
    for i in range(0, len(parts), 2):
        p = parts[i]
        p = p.replace("[[", "&#91;&#91;").replace("{{", "&#123;&#123;").replace("\'\'\'", "&#39;&#39;&#39;")
        parts[i] = p
    return "".join(parts)


def plain(h):
    return re.sub(r"\s+", " ", BeautifulSoup(h, "html.parser").get_text("")).strip()


def first_sentence(text):
    text = text.strip()
    m = re.match(r"(.{15,}?[.!?])(\s|$)", text)
    s = m.group(1) if m else text
    if len(s) > 400:
        s = s[:397].rstrip() + "..."
    return s


# --------------------------------------------------------------------------
# Page assembly
# --------------------------------------------------------------------------

NOISE_CATS = re.compile(r"^(FixMe|Needs Example.*|Keywords/All|Keywords/Pre-release|Functions|Events|Constants|"
                        r"topics with.*|Functions/ID|Functions/Without IDs|Events/ID|Articles .*|Parameters/.*|"
                        r"Functions/Returns.*|Unhelpful.*|Templates.*|Injection.*|Needs.*)$", re.I)


def clean_cat(c):
    c = html.unescape(c).replace("_", " ").strip()
    c = re.sub(r"\s+", " ", c)
    if c.lower().startswith("lsl "):
        c = c[4:]
    elif c.lower() == "lsl":
        return ""
    return c


STATUS_LETTERS = {"g": "god-mode", "d": "deprecated", "f": "pre-release", "r": "unimplemented", "p": "pre-release"}


class Page:
    def __init__(self, conv, item):
        self.conv = conv
        self.item = item
        self.parts = []

    def h2(self, t):
        self.parts.append("<h2>%s</h2>" % t)

    def h3(self, t):
        self.parts.append("<h3>%s</h3>" % t)

    def add(self, html_):
        if html_ and html_.strip():
            self.parts.append(html_)

    def html(self):
        # drop headings that have no content after them
        out = []
        for i, p in enumerate(self.parts):
            m = re.fullmatch(r"<h([234])>.*</h\1>", p)
            if m:
                lv = int(m.group(1))
                nxt = self.parts[i + 1] if i + 1 < len(self.parts) else None
                nm = re.fullmatch(r"<h([234])>.*</h\1>", nxt) if nxt else None
                if nxt is None or (nm and int(nm.group(1)) <= lv):
                    continue
            out.append(p)
        # repeat once more for cascaded empties
        res = []
        for i, p in enumerate(out):
            m = re.fullmatch(r"<h([234])>.*</h\1>", p)
            if m:
                nxt = out[i + 1] if i + 1 < len(out) else None
                nm = re.fullmatch(r"<h([234])>.*</h\1>", nxt) if nxt else None
                if nxt is None or (nm and int(nm.group(1)) <= int(m.group(1))):
                    continue
            res.append(p)
        out = sanitize("\n".join(res), "none")
        for a_, b_ in (("See Also", "See also"), ("Deep Notes", "Deep notes"), ("Useful Snippets", "Useful snippets")):
            out = re.sub(r"<h([234])>\s*%s\s*</h\1>" % a_, r"<h\1>%s</h\1>" % b_, out)
        return out


def nonempty(*xs):
    return any(x and re.sub(r"\x01ROW\x02[\x02\s]*\x01", "", x).strip() for x in xs)


def unmark(text):
    """Replace strip markers by their raw content (for text placed in code blocks)."""
    for _ in range(5):
        n = MARKER_RE.sub(lambda m: MARKERS[int(m.group(2))][2], text)
        if n == text:
            break
        text = n
    return html.unescape(text)


def signature_for(head, kind):
    ps = ", ".join("%s %s" % (p["type"], p["name"]) for p in head["params"])
    if kind == "event":
        sig = "%s(%s)" % (head["func"], " " + ps + " " if ps else "")
    else:
        sig = "%s %s(%s);" % (head.get("return_type") or "void", head["func"], " " + ps + " " if ps else "")
    if head.get("signature_extra"):
        sig += "\n" + head["signature_extra"]
    return unmark(sig)


def params_dl(R, params):
    out = ["<dl>"]
    for p in params:
        sub = (" (%s)" % html.escape(p["subtype"])) if p.get("subtype") else ""
        ty = '<a href="%s">%s</a>' % (html.escape(R.resolve(p["type"]) or ""), html.escape(p["type"])) if p["type"] else ""
        out.append("<dt>%s <var>%s</var>%s</dt>" % (ty, html.escape(p["name"]), sub))
        d = R.render(p["desc"], "inline") if p["desc"].strip() else ""
        d = re.sub(r"^<p>(.*)</p>$", r"\1", d, flags=re.S)
        if d:
            out.append("<dd>%s</dd>" % d)
    out.append("</dl>")
    return "\n".join(out)


def has_toplevel_rows(txt):
    depth = 0
    for line in txt.split("\n"):
        t = line.strip()
        if re.match(r":*\s*\{\|", t):
            depth += 1
        elif t.startswith("|}"):
            depth -= 1
            if depth < 0:
                return True
        elif depth == 0 and t[:1] in ("|", "!"):
            return True
    return False


def see_also(pg, R, ex, groups, header="", footer=""):
    blocks = []
    if header.strip():
        blocks.append(R.render(header))
    for title, txt in groups:
        if nonempty(txt):
            if has_toplevel_rows(txt):
                opens = 1 + len(re.findall(r"(?m)^\s*:*\s*\{\|", txt))
                closes = len(re.findall(r"(?m)^\s*\|\}", txt))
                h = R.render("{|\n" + txt + "\n|}" * max(0, opens - closes))
            else:
                h = R.render(txt, force_list=True)
            if h:
                blocks.append("<h3>%s</h3>\n%s" % (title, h))
    if footer.strip():
        blocks.append(R.render(footer))
    if blocks:
        pg.h2("See also")
        for b in blocks:
            pg.add(b)


def deep_notes(pg, R, ex, deepnotes="", issues_var="", mono="", lso="", history="", tests="", location="",
               messaging="", bugs=""):
    blocks = []
    if deepnotes.strip():
        blocks.append(R.render(deepnotes))
    issue_items = ["* [https://jira.secondlife.com/browse/%s %s]%s" % (i, i, (" – " + t) if t else "") for i, t in ex.issues]
    if issue_items or nonempty(issues_var) or nonempty(bugs):
        h = R.render("\n".join(issue_items) + "\n" + (issues_var or "") + "\n" + (bugs or ""), force_list=True)
        if h:
            blocks.append("<h3>Issues</h3>\n" + h)
    for t, v in (("Mono VM notes", mono), ("LSO VM notes", lso), ("History", history)):
        if v.strip():
            blocks.append("<h3>%s</h3>\n%s" % (t, R.render(v, force_list=t == "History" and "\x01ROW" in v)))
    if nonempty(tests):
        blocks.append("<h3>Tests</h3>\n" + R.render(tests, force_list=True))
    for t, v in (("Source", location), ("Messaging", messaging)):
        if v.strip():
            blocks.append("<h3>%s</h3>\n%s" % (t, R.render(v)))
    if blocks:
        pg.h2("Deep notes")
        for b in blocks:
            pg.add(b)


def footnotes_section(pg, R, ex):
    if any(ex.footnotes):
        items = []
        for i, f in enumerate(ex.footnotes):
            items.append("<li>%s</li>" % re.sub(r"^<p>(.*)</p>$", r"\1", R.render(f, "inline"), flags=re.S))
        pg.h2("Footnotes")
        pg.add("<ol>\n%s\n</ol>" % "\n".join(items))


def notice_html(R, ex, kind_word):
    out = []
    moded = ex.V("moded")
    if ex.V("_notice").strip():
        out.append(R.render(ex.V("_notice")))
    if "g" in moded:
        out.append("<p><strong>Requires God Mode.</strong> This %s can only be executed in God Mode.</p>" % kind_word)
    if "r" in moded:
        out.append("<p><strong>LSL feature request.</strong> The described %s does not exist. This article is a feature request.</p>" % kind_word)
    if "d" in moded:
        by = ex.V("_deprecated_by")
        txt = "This %s has been deprecated" % kind_word
        if by and by != "none":
            txt += ", please use [[%s]] instead" % by
        txt += ". " + ex.V("gd_text") + ex.V("_deprecated_text")
        out.append(re.sub(r"^<p>", "<p><strong>Deprecated.</strong> ", R.render(txt), count=1))
    return "\n".join(out)


def statuses(ex):
    st = []
    for ch in ex.V("moded"):
        s = STATUS_LETTERS.get(ch)
        if s and s not in st:
            st.append(s)
    return st


def facts_html(head, kind):
    bits = []
    if kind == "function":
        if head.get("sleep"):
            bits.append("Forced delay: %s seconds" % html.escape(head["sleep"]))
        elif head.get("sleep_frame"):
            bits.append("Forced delay: %s frame(s)" % html.escape(head["sleep_frame"]))
        if head.get("complexity"):
            bits.append("Complexity: %s" % html.escape(head["complexity"]))
        if head.get("energy"):
            bits.append("Energy: %s" % html.escape(head["energy"]))
    else:
        if head.get("event_id"):
            bits.append("Event ID: %s" % html.escape(head["event_id"]))
        if head.get("delay"):
            bits.append("Delay: %s" % html.escape(head["delay"]))
    return ("<p>%s.</p>" % ". ".join(bits)) if bits else ""


def head_block(pg, R, head, kind, multi):
    """Syntax / Parameters / Return value for one head."""
    lvl = "h3" if not multi else "h4"
    if multi:
        pg.h3(html.escape(head["func"]))
        if head.get("desc", "").strip():
            pg.add(R.render(head["desc"]))
        pg.add('<pre><code class="language-lsl">%s</code></pre>' % html.escape(signature_for(head, kind)))
        pg.add(facts_html(head, kind))
        if head["params"]:
            pg.add("<h4>Parameters</h4>")
            pg.add(params_dl(R, head["params"]))
        if head.get("return_sentence"):
            pg.add("<h4>Return value</h4>")
            pg.add(R.render(head["return_sentence"]))
        if head.get("footnote", "").strip():
            pg.add(R.render(head["footnote"]))
        if head.get("caveats", "").strip():
            pg.add("<h4>Caveats</h4>")
            pg.add(R.render(head["caveats"]))
        return
    pg.h2("Syntax")
    pg.add('<pre><code class="language-lsl">%s</code></pre>' % html.escape(signature_for(head, kind)))
    pg.add(facts_html(head, kind))
    if head["params"]:
        pg.h2("Parameters")
        pg.add(params_dl(R, head["params"]))
    fn = head.get("footnote", "")
    if head["params"] and fn.strip():
        pg.add(R.render(fn))
    if head.get("return_sentence"):
        pg.h2("Return value")
        pg.add(R.render(head["return_sentence"]))
    if not head["params"] and fn.strip():
        pg.add(R.render(fn))


def assemble_function(conv, item, ex, R, leftover):
    doc = ex.doc
    pg = Page(conv, item)
    heads = doc["heads"]
    multi = len(heads) > 1
    kind_word = doc["kind"]
    pg.add(notice_html(R, ex, kind_word))
    if multi:
        desc_src = doc.get("summary_text", "")
        main = next((h for h in heads if h["func"] == item["name"]), heads[0])
    else:
        main = heads[0]
        desc_src = main.get("desc", "")
    pg.add(R.render(desc_src))
    if doc["kind"] == "function" and len(heads) == 1 and not multi and doc.get("summary_text", "").strip():
        pg.add(R.render(doc["summary_text"]))
    newbie = doc.get("newbie") or (item["title"] + "/Newbie Notes")
    if conv.snap.exists(newbie):
        src = conv.snap.text(newbie)
        nb = ex.expand_text(strip_raw(for_transclusion(src)))
        if nb.strip():
            pg.h2("Newbie notes")
            pg.add(R.render(nb))
    if multi:
        pg.h2("Syntax")
        for h in heads:
            head_block(pg, R, h, doc["kind"], True)
    else:
        head_block(pg, R, main, doc["kind"], False)
    if ex.V("spec").strip():
        pg.h2("Specification")
        pg.add(R.render(ex.V("spec")))
    cons = ex.V("constants_nb") + "\n" + ex.V("constants")
    if nonempty(cons):
        pg.h2("Constants")
        pg.add(R.render(cons))
    cav = ex.V("caveats")
    if doc["kind"] == "event" or True:
        pass
    if nonempty(cav, ex.V("bugs")):
        pg.h2("Caveats")
        pg.add(R.render(cav))
        if nonempty(ex.V("bugs")):
            pg.add("<h3>Important issues</h3>")
            pg.add(R.render(ex.V("bugs"), force_list=True))
    ex_ = ex.V("examples")
    if nonempty(ex_, ex.V("simple-examples"), ex.V("complex-examples"), ex.V("helpers")):
        pg.h2("Examples")
        pg.add(R.render(ex_))
        if nonempty(ex.V("simple-examples")):
            pg.h3("Simple examples")
            pg.add(R.render("{|\n" + ex.V("simple-examples") + "\n|}"))
        if nonempty(ex.V("complex-examples")):
            pg.h3("Complex examples")
            pg.add(R.render("{|\n" + ex.V("complex-examples") + "\n|}"))
        if nonempty(ex.V("helpers")):
            pg.h3("Useful snippets")
            pg.add(R.render(ex.V("helpers")))
    if nonempty(ex.V("notes"), doc.get("comments", "")):
        pg.h2("Notes")
        pg.add(R.render(ex.V("notes")))
        if nonempty(doc.get("comments", "")):
            pg.h3("Comments")
            pg.add(R.render(doc["comments"]))
    see_also(pg, R, ex, [("Constants", ex.V("also_constants")), ("Events", ex.V("also_events")),
                         ("Functions", ex.V("also_functions")), ("Articles", ex.V("also_articles")),
                         ("Libraries and examples", ex.V("also_library"))],
             ex.V("also_header"), ex.V("also_footer"))
    deep_notes(pg, R, ex, ex.V("deepnotes"), ex.V("issues"), ex.V("mono"), ex.V("lso"), ex.V("history"),
               ex.V("also_tests"), ex.V("location"), ex.V("messaging"))
    if leftover.strip():
        pg.add(R.render(leftover))
    footnotes_section(pg, R, ex)
    return pg


def assemble_constant(conv, item, ex, R, leftover):
    d = ex.doc
    pg = Page(conv, item)
    pg.add(notice_html(R, ex, "constant"))
    sub = ("[[:Category:LSL %s/%s|%s]] " % (ucfirst(d["type"]), d["subtype"], d["subtype"])) if d["subtype"] else ""
    pg.add(R.render("The %s%s constant %s has the value %s" % (sub, d["type"], d["name"], d["value"])))
    if d["desc"].strip():
        pg.add(R.render(d["desc"]))
    if d["float"].strip():
        pg.add(R.render(d["float"]))
    pg.h2("Syntax")
    val = plain(R.render(d["hvalue"] or d["value"], "inline")) if (d["hvalue"] or d["value"]).strip() else ""
    sig = "%s %s%s;" % (d["type"], d["name"], (" = " + val) if val else "")
    if d["comment"]:
        sig += "//" + plain(R.render(d["comment"], "inline"))
    if d["signature_extra"]:
        sig += "\n" + d["signature_extra"]
    pg.add('<pre><code class="language-lsl">%s</code></pre>' % html.escape(unmark(sig)))
    if d["blocks"]:
        pg.h2("Usage")
        for b in d["blocks"]:
            pg.add(R.render(b))
    if nonempty(d["caveats"], d["bugs"]):
        pg.h2("Caveats")
        pg.add(R.render(d["caveats"]))
        if nonempty(d["bugs"]):
            pg.add(R.render(d["bugs"], force_list=True))
    if nonempty(d["examples"], d["helpers"]):
        pg.h2("Examples")
        pg.add(R.render(d["examples"]))
        if nonempty(d["helpers"]):
            pg.h3("Useful snippets")
            pg.add(R.render(d["helpers"]))
    if nonempty(d["notes"]):
        pg.h2("Notes")
        pg.add(R.render(d["notes"]))
    see_also(pg, R, ex, [("Constants", d["also_constants"]), ("Functions", d["also_functions"]),
                         ("Events", d["also_events"]), ("Articles", d["also_articles"])])
    deep_notes(pg, R, ex, d["deepnotes"], ex.V("issues"), history=d["history"], tests=ex.V("also_tests"),
               location=d["location"])
    if leftover.strip():
        pg.add(R.render(leftover))
    footnotes_section(pg, R, ex)
    return pg


def assemble_generic(conv, item, ex, R, leftover):
    pg = Page(conv, item)
    pg.add(notice_html(R, ex, item["kind"]))
    if leftover.strip():
        lo = R.render(leftover, "freeform")
        lo = re.sub(r"^\s*<h2>\s*Description\s*</h2>\s*", "", lo)
        pg.add(lo)
    title = ex.V("alt_title") or ex.V("header_title")
    if title.strip():
        pg.h2("Syntax")
        pg.add('<pre><code class="language-lsl">%s</code></pre>' % html.escape(plain(R.render(title, "inline"))))
    if nonempty(ex.V("header_text")):
        pg.add(R.render(ex.V("header_text")))
    if nonempty(ex.V("constants_nb"), ex.V("constants")):
        pg.add(R.render(ex.V("constants_nb") + "\n" + ex.V("constants")))
    if nonempty(ex.V("spec")):
        pg.h2("Specification")
        pg.add(R.render(ex.V("spec")))
    if nonempty(ex.V("caveats"), ex.V("bugs")):
        pg.h2("Caveats")
        pg.add(R.render(ex.V("caveats")))
        if nonempty(ex.V("bugs")):
            pg.add(R.render(ex.V("bugs"), force_list=True))
    if nonempty(ex.V("examples"), ex.V("helpers")):
        pg.h2("Examples")
        pg.add(R.render(ex.V("examples")))
        if nonempty(ex.V("helpers")):
            pg.h3("Useful snippets")
            pg.add(R.render(ex.V("helpers")))
    if nonempty(ex.V("notes"), ex.V("comments")):
        pg.h2("Notes")
        pg.add(R.render(ex.V("notes")))
        if nonempty(ex.V("comments")):
            pg.h3("Comments")
            pg.add(R.render(ex.V("comments")))
    see_also(pg, R, ex, [("Events", ex.V("also_events")), ("Functions", ex.V("also_functions")),
                         ("Articles", ex.V("also_articles"))], ex.V("also_header"), ex.V("also_footer"))
    deep_notes(pg, R, ex, ex.V("deepnotes"), ex.V("issues"), ex.V("mono"), ex.V("lso"), ex.V("history"),
               ex.V("also_tests"), ex.V("location"), ex.V("messaging"))
    footnotes_section(pg, R, ex)
    return pg


STD_H2 = {"specification", "caveats", "examples", "notes", "see also", "deep notes", "useful snippets", "constants",
          "comments"}


def syntax_headings(h):
    """LSL Conditional pages put each syntax form in an <h2>; turn those into a Syntax section."""
    soup = BeautifulSoup(h, "html.parser")
    first = True
    for el in soup.find_all("h2", recursive=False):
        if el.get_text().strip().lower() in STD_H2:
            break
        pre = soup.new_tag("pre")
        code = soup.new_tag("code", attrs={"class": "language-lsl"})
        code.string = re.sub(r"\s+", " ", el.get_text()).strip()
        pre.append(code)
        if first:
            hh = soup.new_tag("h2")
            hh.string = "Syntax"
            el.insert_before(hh)
            first = False
        el.replace_with(pre)
    return str(soup)


def assemble_freeform(conv, item, ex, R, text):
    pg = Page(conv, item)
    h = R.render(text, "freeform")
    if item.get("tpl") is None and item["kind"] == "flow-control" and ex.doc is None:
        h = syntax_headings(h)
    pg.add(h)
    footnotes_section(pg, R, ex)
    return pg


# --------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------

EXPLICIT = [
    # name, kind, source title, title, aliases, extra link titles
    ("integer", "type", "Category:LSL Integer", "integer", [], ["Integer"]),
    ("float", "type", "Category:LSL Float", "float", [], ["Float"]),
    ("string", "type", "Category:LSL String", "string", [], ["String"]),
    ("key", "type", "Category:LSL Key", "key", [], ["Key", "UUID"]),
    ("list", "type", "Category:LSL List", "list", [], ["List"]),
    ("vector", "type", "Category:LSL Vector", "vector", [], ["Vector"]),
    ("rotation", "type", "Rotation", "rotation", [], ["Category:LSL Rotation"]),
    ("quaternion", "type", "Quaternion", "quaternion", [], []),
    ("state", "flow-control", "State", "state", ["default"], ["Default"]),
    ("jump", "flow-control", "Jump", "jump", [], []),
    ("return", "flow-control", "Return", "return", [], []),
    ("if", "flow-control", "If", "if", ["else"], ["Else"]),
    ("for", "flow-control", "For", "for", [], []),
    ("while", "flow-control", "While", "while", [], []),
    ("do", "flow-control", "Do while", "do-while", ["do-while"], []),
    ("print", "keyword", "Print", "print", [], []),
    ("PRIM_CAST_SHADOWS", "constant", "PRIM CAST SHADOWS", "PRIM_CAST_SHADOWS", [], []),
    ("operators", "operator", "LSL Operators", "Operators", [], ["Category:LSL Operators"]),
]

KIND_ORDER = {"type": 0, "flow-control": 1, "keyword": 1, "operator": 1, "function": 2, "event": 3, "constant": 4}


def tpl_name(t):
    return norm_title(str(t.name).strip())


DUPLICATES = []  # (name, kind, dropped title, kept title)


def select(snap):
    items = []
    seen_names = {}
    for nt, info in sorted(snap.pages.items()):
        path = info["path"]
        if not path.startswith("Main/") or path.count("/") != 1:
            continue
        text = snap.text(nt)
        try:
            code = mwparserfromhell.parse(text)
        except Exception:
            continue
        tops = [t for t in code.filter_templates(recursive=False)]
        names = [tpl_name(t) for t in tops]

        def param(t, k):
            return str(t.get(k).value).strip() if t.has(k) else ""

        it = None
        for t, n in zip(tops, names):
            if n in ("LSL Function", "LSL Function/Headless"):
                func = param(t, "func")
                mode = param(t, "mode")
                heads = []
                if n == "LSL Function/Headless":
                    hv = t.get("head").value if t.has("head") else mwparserfromhell.parse("")
                    for h in hv.filter_templates(recursive=False):
                        if tpl_name(h) == "LSL Function/Head":
                            hf = param(h, "func")
                            if hf:
                                heads.append(hf)
                    if not func or "{" in func:
                        lc = info["title"][:1].lower() + info["title"][1:]
                        func = lc if lc in heads else (heads[0] if heads else "")
                lc = info["title"][:1].lower() + info["title"][1:].replace(" ", "_")
                name_param = None
                if func != lc and lc.startswith("ll") and func and lc.endswith(func) and not heads:
                    # damaged func= (2026: "llJsonGetValue" became "\nlJsonGetValue"): trust the title
                    name_param, func = func, lc
                if mode == "user" or not func.startswith("ll") or "{" in func:
                    break
                it = dict(name=func, kind="function", title=info["title"], norm=nt, tpl=n, heads=heads)
                if name_param:
                    it["name_param"] = name_param
                break
            if n == "LSL Event":
                it = dict(name=param(t, "event"), kind="event", title=info["title"], norm=nt, tpl=n)
                break
            if n == "LSL Constant":
                nm = param(t, "name")
                it = dict(kind="constant", title=info["title"], norm=nt, tpl=n)
                tn = info["title"].replace(" ", "_")
                if tn.startswith("LSL_") and re.fullmatch(r"[A-Z0-9_]+", tn[4:]):
                    tn = tn[4:]  # e.g. the 2026 page "LSL SIM STAT ASSET UPLOADS"
                if "{" in nm or not nm:
                    nm = tn
                elif norm_title(nm) != nt and re.fullmatch(r"[A-Z0-9_]+", tn):
                    # e.g. the CLICK_ACTION_DISABLED page says name=CLICK_ACTION_TOUCH: trust the title
                    it["name_param"] = nm
                    nm = tn
                it["name"] = nm
                break
        if it and it["name"]:
            items.append(it)
    for name, kind, src, title, aliases, extra in EXPLICIT:
        nt = norm_title(src)
        if nt in snap.pages:
            items.append(dict(name=name, kind=kind, title=snap.pages[nt]["title"], norm=nt, tpl=None,
                              display=title, aliases=aliases, extra_links=extra))
    # secondary heads of headless function pages become their own pages
    have = {i["name"] for i in items}
    extra_items = []
    for it in items:
        for hf in it.get("heads", []):
            if hf != it["name"] and hf not in have:
                have.add(hf)
                extra_items.append(dict(name=hf, kind="function", title=it["title"], norm=it["norm"], tpl=it["tpl"],
                                        heads=it["heads"], secondary_of=it["name"]))
    items += extra_items
    # Exact duplicates (same name and kind from two wiki pages, e.g. the 2026
    # "LSL llEmail" copies of "LlEmail"): keep the page whose title is the
    # canonical one, drop the rest.
    def canonical(it):
        t, n = it["title"].replace("_", " "), it["name"].replace("_", " ")
        return t == n or t[:1].lower() + t[1:] == n
    by_key = collections.defaultdict(list)
    for it in items:
        by_key[(it["name"], it["kind"])].append(it)
    for g in by_key.values():
        if len(g) > 1:
            g.sort(key=lambda i: (not canonical(i), i.get("secondary_of") is not None, i["title"]))
            for dup in g[1:]:
                DUPLICATES.append((dup["name"], dup["kind"], dup["title"], g[0]["title"]))
                items.remove(dup)
    # filenames, case-insensitive collisions
    groups = collections.defaultdict(list)
    for it in items:
        groups[it["name"].lower()].append(it)
    collisions = []
    for k, g in groups.items():
        g.sort(key=lambda i: (KIND_ORDER.get(i["kind"], 9), i["name"]))
        for j, it in enumerate(g):
            fn = it["name"]
            if j > 0:
                fn = "%s~%s" % (it["name"], it["kind"])
                if any(x.get("file") == fn + ".html" for x in g[:j]):
                    fn = "%s~%s%d" % (it["name"], it["kind"], j)
            it["file"] = re.sub(r'[/\\:*?"<>|%]', lambda m: "%%%02X" % ord(m.group(0)), fn) + ".html"
        if len(g) > 1:
            collisions.append([(i["name"], i["kind"], i["file"]) for i in g])
    return items, collisions


# --------------------------------------------------------------------------
# Converter
# --------------------------------------------------------------------------

class Converter:
    def __init__(self, src, out):
        self.snap = Snapshot(src)
        self.out = out
        self.unknown = collections.Counter()
        self.items, self.collisions = select(self.snap)
        self.local = {}
        for it in self.items:
            if it.get("secondary_of"):
                self.local.setdefault(norm_title(it["name"]), it["file"])
                continue
            self.local[it["norm"]] = it["file"]
            self.local.setdefault(norm_title(it["name"]), it["file"])
            for x in it.get("extra_links", []):
                self.local[norm_title(x)] = it["file"]
        self.problems = []

    def convert(self, it):
        snap = self.snap
        ex = Expander(snap, it["title"])
        R = Renderer(self.local, it["file"], ex)
        src = snap.text(it["norm"])
        text = strip_raw(for_view(src))
        tree = parse_tree(text)
        leftover = ex.expand(tree, Frame(ex.page_title))
        # drop stray whitespace / category-only leftovers
        lo = re.sub(r"\[\[\s*Category\s*:[^\]]*\]\]", lambda m: R.ilink(re.match(r"\[\[([^\[\]|]*)(?:\|([^\]]*))?\]\]()", m.group(0))), leftover)
        lo = re.sub(r"__[A-Z]+__", "", lo)
        doc = ex.doc
        kind = it["kind"]
        if doc and doc["kind"] in ("function", "event"):
            if it.get("secondary_of") or len(doc["heads"]) > 1:
                pass
            pg = assemble_function(self, it, ex, R, lo)
        elif doc and doc["kind"] == "constant":
            pg = assemble_constant(self, it, ex, R, lo)
        elif doc and doc["kind"] == "generic":
            pg = assemble_generic(self, it, ex, R, lo)
        else:
            pg = assemble_freeform(self, it, ex, R, lo)
        body = pg.html()
        hidden = ex.V("hidden-text")
        if hidden:
            R.render(hidden)
        self.unknown.update(ex.unknown)
        meta = self.metadata(it, ex, R, body)
        return meta, body

    def metadata(self, it, ex, R, body):
        doc = ex.doc or {}
        cats = []
        for c in list(doc.get("cats", [])) + R.categories:
            c = clean_cat(c)
            if c and not NOISE_CATS.match(c) and c not in cats:
                cats.append(c)
        related = []
        for f in R.links:
            n = f[:-5]
            if f != it["file"] and n not in related:
                related.append(n)
        # summary
        summary = ""
        sb = BeautifulSoup(body, "html.parser")
        skip = ("Requires God Mode", "Deprecated.", "LSL feature request")
        section = None
        cands = {None: [], "Syntax": [], "Return value": [], "*": []}
        for el in sb.find_all(recursive=False):
            if el.name == "h2":
                section = el.get_text().strip()
                continue
            if el.name == "p" and section != "Examples":
                t = re.sub(r"\s+", " ", el.get_text("")).strip()
                if t and not t.startswith(skip):
                    cands["*"].append(t)
            if section in cands:
                if el.name == "p":
                    t = re.sub(r"\s+", " ", el.get_text("")).strip()
                    if t and not t.startswith(skip):
                        cands[section].append(t)
                elif el.name == "table" and section == "Syntax":
                    tds = el.find("tr").find_all("td") if el.find("tr") else []
                    if tds:
                        cands[section].append(re.sub(r"\s+", " ", tds[-1].get_text("")).strip())
        if doc.get("kind") == "constant" and doc.get("desc", "").strip():
            cands[None] = [plain(R.render(doc["desc"]))] + cands[None]
        if doc.get("kind") == "function" and len(doc.get("heads", [])) > 1:
            h = next((x for x in doc["heads"] if x["func"] == it["name"]), None)
            if h and h.get("desc", "").strip():
                cands[None] = [plain(R.render(h["desc"]))] + cands[None]
        for t in cands[None] + cands["Syntax"] + cands["Return value"] + cands["*"]:
            if t:
                summary = first_sentence(t)
                break
        st = statuses(ex)
        if any(c.lower() == "deprecated" for c in cats) and "deprecated" not in st:
            st.append("deprecated")
        info = self.snap.pages[it["norm"]]
        meta = collections.OrderedDict(
            project="lsl", name=it["name"], kind=it["kind"], title=it.get("display", it["name"]),
            summary=summary, aliases=list(it.get("aliases", [])), categories=cats, related=related, status=st,
            sources=[dict(type="wiki", ref=info["title"], revision=info["rev"])], generated=GENERATED)
        if doc.get("kind") in ("function", "event"):
            heads = doc["heads"]
            h = next((x for x in heads if x["func"] == it["name"]), heads[0] if heads else None)
            if h:
                ps = [dict(name=p["name"], type=p["type"], desc=plain(R.render(p["desc"], "inline")) if p["desc"].strip() else "")
                      for p in h["params"]]
                for p, q in zip(ps, h["params"]):
                    if q.get("subtype"):
                        p["subtype"] = q["subtype"]
                meta["signature"] = signature_for(h, doc["kind"]).split("\n")[0]
                meta["params"] = ps
                if doc["kind"] == "function":
                    meta["return_type"] = h.get("return_type") or "void"
                    if h.get("return_subtype"):
                        meta["return_subtype"] = h["return_subtype"]
                    fid = h.get("func_id") or ""
                    meta["func_id"] = int(fid) if fid.isdigit() else (fid or None)
                    meta["sleep"] = _num(h.get("sleep") or "") if h.get("sleep") else None
                    if h.get("sleep_frame"):
                        meta["sleep_frames"] = _num(h["sleep_frame"])
                    meta["energy"] = _num(h.get("energy") or "") if h.get("energy") else None
                    if len(heads) > 1:
                        meta["shared_page"] = [x["func"] for x in heads]
                else:
                    eid = h.get("event_id") or ""
                    meta["event_id"] = int(eid) if eid.lstrip("-").isdigit() else (eid or None)
                    if h.get("delay"):
                        meta["delay"] = _num(h["delay"]) if _num(h["delay"]) is not None else h["delay"]
            perms = sorted(set(re.findall(r"\bPERMISSION_[A-Z_]+", body)))
            if perms and doc["kind"] == "function":
                meta["permissions"] = perms
        elif doc.get("kind") == "constant":
            meta["type"] = doc["type"]
            if doc["subtype"]:
                meta["subtype"] = doc["subtype"]
            v = plain(R.render(doc["value"], "inline")) if doc["value"].strip() else ""
            meta["value"] = v
            if doc["hvalue"]:
                meta["value_hex"] = plain(R.render(doc["hvalue"], "inline"))
                if doc["cvalue"]:
                    meta["value_dec"] = doc["cvalue"]
            if doc["comment"]:
                meta["comment"] = plain(R.render(doc["comment"], "inline"))
        if it.get("secondary_of"):
            meta["shares_page_with"] = it["secondary_of"]
        if it.get("name_param"):
            meta["source_name_param"] = it["name_param"]
        return meta

    def write(self, it, meta, body):
        js = json.dumps(meta, indent=2, ensure_ascii=False).replace("--", "\\u002d\\u002d")
        body = mask_literal_markup(body)
        txt = "<!--sldocs\n" + js + "\n-->\n" + body.strip() + "\n"
        txt = americanize_page(txt)  # house style: American spelling (tools/style/american.py)
        with open(os.path.join(self.out, it["file"]), "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.dirname(os.path.dirname(here))
    ap.add_argument("--src", default=os.path.join(repo, "lsl", "wiki-2026-04-07"))
    ap.add_argument("--out", default=os.path.join(repo, "lsl", "html"))
    ap.add_argument("--only", default="", help="comma-separated names to convert")
    ap.add_argument("--report", default="", help="write a JSON report (counts, unknown templates, collisions)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    conv = Converter(args.src, args.out)
    only = set(x for x in args.only.split(",") if x)
    counts = collections.Counter()
    failures = []
    for it in conv.items:
        if only and it["name"] not in only:
            continue
        try:
            meta, body = conv.convert(it)
        except Exception as e:  # keep going; report at the end
            import traceback
            failures.append((it["name"], repr(e)))
            traceback.print_exc()
            continue
        conv.write(it, meta, body)
        counts[it["kind"]] += 1
    print("converted:", dict(counts), "total", sum(counts.values()))
    if failures:
        print("FAILURES:", failures)
    print("collisions:", conv.collisions)
    print("duplicates dropped:", DUPLICATES)
    print("unknown templates:")
    for k, v in conv.unknown.most_common():
        print("  %5d  %s" % (v, k))
    if args.report:
        with open(args.report, "w") as f:
            json.dump(dict(counts=counts, unknown=conv.unknown.most_common(), collisions=conv.collisions, duplicates=DUPLICATES,
                           failures=failures), f, indent=1)


if __name__ == "__main__":
    sys.setrecursionlimit(10000)
    main()
