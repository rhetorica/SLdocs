#!/usr/bin/env python3
"""Check <project>/html/*.html pages against meta/html-conventions.md basics."""
import json, re, sys, pathlib
BAD_TAGS = re.compile(r'<\s*(html|head|body|nav|style|script)\b', re.I)
LEAK = re.compile(r"\{\{|\[\[|'''")
ok = bad = 0
for proj in sys.argv[1:] or ['lsl', 'corrade', 'rlv', 'rlva', 'cross-rlv']:
    for f in sorted(pathlib.Path(proj, 'html').glob('*.html')):
        t = f.read_text(encoding='utf-8')
        errs = []
        if not t.startswith('<!--sldocs'):
            errs.append('no metadata comment at start')
        else:
            try:
                meta = json.loads(t[len('<!--sldocs'):t.index('-->')])
                for k in ('project', 'name', 'kind', 'title', 'summary', 'sources'):
                    if k not in meta: errs.append('missing key ' + k)
                if meta.get('project') != proj: errs.append('project mismatch')
            except Exception as e:
                errs.append('bad JSON: %s' % e)
        body = t[t.find('-->') + 3:]
        if BAD_TAGS.search(body): errs.append('forbidden wrapper tag')
        if '<h1' in body: errs.append('h1 in body')
        if proj in ('lsl',) and LEAK.search(re.sub(r'<pre>.*?</pre>', '', body, flags=re.S)):
            errs.append('wiki markup leak')
        if errs:
            bad += 1; print(f'{f}: ' + '; '.join(errs))
        else:
            ok += 1
print(f'{ok} ok, {bad} with problems', file=sys.stderr)
sys.exit(1 if bad else 0)
