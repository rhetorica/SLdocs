#!/usr/bin/env python3
"""Extract LSL-related pages from a MediaWiki XML dump of wiki.secondlife.com.

Usage:
    python3 tools/wiki/extract_lsl.py sources/wiki.secondlife.com_w-20250225-current.xml.zst lsl/wiki-2025-02-25

Requires the `zstandard` package (pip install zstandard) for .zst input;
plain .xml input also works.

A page is selected if any of the following is true:
  * it carries an explicit [[Category:LSL...]] tag;
  * it transcludes a template that (directly or through other templates)
    assigns an LSL* category to the pages that use it. Most function,
    constant and event pages on this wiki are categorised this way, via
    {{LSL Function}}, {{LSL Constant}}, {{LSLC}} and similar;
  * it is a Template: or Category: page whose name starts with "LSL".
The talk pages of selected pages are extracted too, because they often
record bugs and quirks that never made it onto the main page.

Translations are skipped: pages with a /xx language suffix, titles in
non-Latin scripts, and "Needs Translation" bookkeeping categories. The
translations will be redone later from the corrected English. Haikus, a
decorative feature of some old pages, are stripped from the wikitext: both
{{Haiku|...}} templates and the whole |haiku= parameter, plus the
haiku bookkeeping category pages.

Output layout (under OUTDIR):
    <Namespace>/<Title>.wiki
For example, Main/LlSay.wiki, Template/LSL_Function.wiki and Talk/LlSay.wiki.
Subpages become subdirectories. Spaces become underscores, and characters that
are unsafe on Windows or macOS are %-escaped. Redirects are not written as
files; they are listed in redirects.tsv. manifest.tsv maps every written file
back to its wiki title.
"""
import io
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter

NS = '{http://www.mediawiki.org/xml/export-0.11/}'
LANGS = ('ja fr de es it pt pt-br ru ko zh zh-Hans zh-Hant pl nl tr uk da sv hu he '
         'cs fi no el ar id th vi').split()
LANG_RE = re.compile(r'^(.*)/(' + '|'.join(map(re.escape, LANGS)) + r')$')
CAT_RE = re.compile(r'\[\[\s*Category\s*:\s*([^\]|]+)', re.I)
TPL_RE = re.compile(r'\{\{\s*([^{}|<\n#:]+?)\s*[|}]')


def open_dump(path):
    raw = open(path, 'rb')
    if path.endswith('.zst'):
        import zstandard
        # The WikiTeam dump uses a long-distance window; raise the limit.
        return zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(raw)
    return raw


REDIRECT_RE = re.compile(r'^\s*#REDIRECT\s*\[\[([^\]|#]+)', re.I)


def _redirect_target(rev):
    """History dumps omit <redirect>; fall back to the #REDIRECT line in the text."""
    if rev is None:
        return None
    m = REDIRECT_RE.match(rev.findtext(NS + 'text') or '')
    return m.group(1).strip() if m else None


_NEWEST = {}


def newest_revisions(path):
    """Map each page id to the id of its newest revision.

    A history dump can split one page's revisions over several <page>
    elements (the WikiTeam dump does, in revision-API batches), so the newest
    revision isn't known until the whole dump has been read. "Newest" is the
    highest revision id, not the latest timestamp: they disagree on a few
    pages (MASK OWNER: the 2008 correction to 1 has the higher id but the
    earlier timestamp, and the live wiki shows it).
    """
    if path not in _NEWEST:
        best = {}
        with open_dump(path) as f:
            page_id = None
            for ev, el in ET.iterparse(f, events=('start', 'end')):
                if ev == 'start':
                    if el.tag == NS + 'page':
                        page_id = None
                    continue
                if el.tag == NS + 'id' and page_id is None:
                    page_id = el.text   # the page's own id comes before any revision's
                elif el.tag == NS + 'revision':
                    rid = int(el.findtext(NS + 'id') or 0)
                    if rid > best.get(page_id, -1):
                        best[page_id] = rid
                    el.clear()
                elif el.tag == NS + 'page':
                    el.clear()
        _NEWEST[path] = best
    return _NEWEST[path]


def pages(path):
    newest = newest_revisions(path)
    with open_dump(path) as f:
        for _, el in ET.iterparse(f):
            if el.tag == NS + 'page':
                page_id = el.findtext(NS + 'id')
                want = str(newest.get(page_id))
                rev = next((r for r in el.findall(NS + 'revision') if r.findtext(NS + 'id') == want), None)
                if rev is None:   # this element holds older revisions only; the page is yielded where its newest is
                    el.clear()
                    continue
                redir = el.find(NS + 'redirect')
                yield dict(
                    id=page_id,
                    title=el.findtext(NS + 'title'),
                    ns=int(el.findtext(NS + 'ns')),
                    redirect=redir.get('title') if redir is not None else _redirect_target(rev),
                    ts=rev.findtext(NS + 'timestamp') or '',
                    text=rev.findtext(NS + 'text') or '',
                )
                el.clear()


def norm(name):
    name = name.strip().replace('_', ' ')
    return name[:1].upper() + name[1:]


NONLATIN_RE = re.compile(r'[\u0370-\u03ff\u0400-\u052f\u0590-\u06ff\u0e00-\u0e7f'
                         r'\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]')


def is_translation(title):
    return bool(LANG_RE.match(title) or NONLATIN_RE.search(title)
                or re.search(r'Needs[ _]Translation', title, re.I))


HAIKU_RE = re.compile(r'\{\{\s*[Hh]aiku\s*[|}]')


def strip_haiku(text):
    out, i = [], 0
    while True:
        m = HAIKU_RE.search(text, i)
        if not m:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        depth, j = 0, m.start()
        while j < len(text):
            if text.startswith('{{', j):
                depth += 1; j += 2
            elif text.startswith('}}', j):
                depth -= 1; j += 2
                if depth == 0:
                    break
            else:
                j += 1
        i = j
    text = ''.join(out)
    # Drop the whole |haiku= parameter, including any free-form value, up to
    # the next parameter or the end of the enclosing template.
    out, i = [], 0
    for m in HAIKU_PARAM_RE.finditer(text):
        if m.start() < i:
            continue
        out.append(text[i:m.start()])
        j, depth = m.end(), 0
        while j < len(text):
            two = text[j:j + 2]
            if two in ('{{', '[['):
                depth += 1; j += 2
            elif two in ('}}', ']]'):
                if depth == 0:
                    break
                depth -= 1; j += 2
            elif text[j] == '|' and depth == 0:
                break
            else:
                j += 1
        i = j
    out.append(text[i:])
    return ''.join(out)


HAIKU_PARAM_RE = re.compile(r'\|[ \t]*haiku[ \t]*=')
HAIKU_PAGES = re.compile(r'(Articles[ _](in[ _]need[ _]of|with)[ _]haiku|Portal[ _]Poetry[ _]Project)', re.I)


def is_lsl_cat(cat):
    return re.match(r'\s*LSL', cat, re.I) is not None


def transcluded_part(text):
    """What a template contributes when transcluded."""
    text = re.sub(r'<noinclude>.*?(</noinclude>|$)', '', text, flags=re.S)
    only = re.findall(r'<onlyinclude>(.*?)</onlyinclude>', text, flags=re.S)
    return ''.join(only) if only else text


def lsl_category_templates(dump):
    inc = {}
    for p in pages(dump):
        if p['ns'] == 10:
            inc[norm(p['title'].split(':', 1)[1])] = transcluded_part(p['text'])
    found = {k for k, v in inc.items() if any(is_lsl_cat(c) for c in CAT_RE.findall(v))}
    calls = {k: {norm(x) for x in TPL_RE.findall(v)} for k, v in inc.items()}
    while True:
        new = {k for k, c in calls.items() if k not in found and c & found}
        if not new:
            return found
        found |= new


def reason(p, cat_tpls):
    text = p['text']
    if any(is_lsl_cat(c) for c in CAT_RE.findall(text)):
        return 'explicit-category'
    if {norm(x) for x in TPL_RE.findall(text)} & cat_tpls:
        return 'template-category'
    if p['ns'] in (10, 14) and re.match(r'(Template|Category):\s*LSL', p['title'], re.I):
        return 'name'
    return None


UNSAFE = re.compile(r'[<>:"\\|?*%\x00-\x1f]')


def safe(component):
    component = component.replace(' ', '_')
    component = UNSAFE.sub(lambda m: '%%%02X' % ord(m.group()), component)
    if component in ('.', '..') or component.endswith('.'):
        component = component[:-1] + '%2E' if component else component
    return component


def out_path(p, nsnames):
    title = p['title']
    nsname = nsnames.get(p['ns'], '')
    if nsname and title.startswith(nsname + ':'):
        title = title[len(nsname) + 1:]
    parts = [safe(x) for x in title.split('/')]
    parts[-1] += '.wiki'
    # Always '/' so manifests are identical on Windows and Unix.
    return '/'.join([safe(nsname or 'Main'), *parts])


def main(dump, outdir):
    with open_dump(dump) as f:
        head = f.read(200000).decode('utf-8', 'replace')
    nsnames = {int(k): v for k, v in re.findall(r'<namespace key="(-?\d+)"[^>]*>([^<]*)</namespace>', head)}

    cat_tpls = lsl_category_templates(dump)
    print(f'{len(cat_tpls)} templates assign LSL categories', file=sys.stderr)

    # Pass 2: select pages; remember subject titles so talk pages can follow.
    selected, talk_wanted, stats = {}, set(), Counter()
    for p in pages(dump):
        r = reason(p, cat_tpls)
        if r and is_translation(p['title']):
            stats['skipped-translation'] += 1
        elif r and HAIKU_PAGES.search(p['title']):
            stats['skipped-haiku-page'] += 1
        elif r and p['ns'] % 2 == 0:
            p['why'] = r
            selected[p['title']] = p
            ns = nsnames.get(p['ns'] + 1)
            if ns:
                bare = p['title'].split(':', 1)[1] if p['ns'] else p['title']
                talk_wanted.add(f'{ns}:{bare}')
        elif r:
            p['why'] = r
            selected[p['title']] = p

    # Pass 3: talk pages.
    for p in pages(dump):
        if p['title'] in talk_wanted and p['title'] not in selected:
            p['why'] = 'talk-of-selected'
            selected[p['title']] = p

    os.makedirs(outdir, exist_ok=True)
    seen_ci = {}
    with open(os.path.join(outdir, 'manifest.tsv'), 'w', encoding='utf-8') as man, \
         open(os.path.join(outdir, 'redirects.tsv'), 'w', encoding='utf-8') as red:
        man.write('path\ttitle\tpage_id\tlast_revision\treason\n')
        red.write('title\ttarget\treason\n')
        for title in sorted(selected):
            p = selected[title]
            if p['redirect']:
                red.write(f"{title}\t{p['redirect']}\t{p['why']}\n")
                stats['redirect'] += 1
                continue
            path = out_path(p, nsnames)
            text = strip_haiku(p['text'])
            if text != p['text']:
                stats['haiku-stripped'] += 1
            key = path.lower()
            if key in seen_ci:  # case-insensitive filesystem collision
                base, ext = os.path.splitext(path)
                path = f"{base}~{p['id']}{ext}"
            seen_ci[path.lower()] = title
            full = os.path.join(outdir, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8', newline='\n') as o:
                o.write(text)
                if not text.endswith('\n'):
                    o.write('\n')
            man.write(f"{path}\t{title}\t{p['id']}\t{p['ts']}\t{p['why']}\n")
            stats[p['why']] += 1
    for k, v in sorted(stats.items()):
        print(f'{k}\t{v}', file=sys.stderr)


if __name__ == '__main__':
    main(*sys.argv[1:3])
