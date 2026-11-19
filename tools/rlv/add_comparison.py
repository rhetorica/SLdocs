#!/usr/bin/env python3
"""Write the comparison section at the bottom of every RLV and RLVa page.

Source of truth: cross-rlv/comparison.tsv, one row per comparison, tab-separated:

    rlv     rlva    verdict     cross

  rlv      RLV page name (rlv/html/<rlv>.html), or empty if RLV has no counterpart
  rlva     RLVa page name (rlva/html/<rlva>.html), or empty if RLVa has no counterpart
  verdict  same | minor | different | rlv-only | rlva-only
  cross    cross-rlv page name (cross-rlv/html/<cross>.html); required for
           "different", optional for rlv-only/rlva-only (e.g. when the other
           viewer covers the feature with a differently named command)

A page can appear in several rows. The section is deliberately terse so that
it never needs editing by hand: all detail lives on the cross-rlv page. Re-run
this script after editing the TSV; it replaces any existing section.

Usage: python3 tools/rlv/add_comparison.py [--check]
"""
import csv
import html
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
TSV = ROOT / 'cross-rlv' / 'comparison.tsv'
VERDICTS = {'same', 'minor', 'different', 'rlv-only', 'rlva-only'}
SECTION_RE = re.compile(r'\n*<h2>Comparison with RLVa?</h2>.*\Z', re.S)


def link(project, name, here):
    href = f'{name}.html' if project == here else f'../../{project}/html/{name}.html'
    label = 'the comparison' if project == 'cross-rlv' else '@' + name
    return f'<a href="{html.escape(href)}">{html.escape(label)}</a>'


def sentence(row, here):
    other = 'rlva' if here == 'rlv' else 'rlv'
    other_label = 'RLVa' if other == 'rlva' else 'RLV'
    v, oname, cross = row['verdict'], row[other], row['cross']
    see = f'; see {link("cross-rlv", cross, here)}' if cross else ''
    if v in ('same', 'minor'):
        return f'No significant differences from {other_label}\'s {link(other, oname, here)}.'
    if v == 'different':
        return f'This command works differently from {other_label}\'s {link(other, oname, here)}{see}.'
    # one side lacks it
    lacking = 'rlva' if v == 'rlv-only' else 'rlv'
    if here == lacking:
        # This page's command exists on both sides (it has its own row); this
        # row just points at a differently named command on the other side.
        return f'Related: {other_label}\'s {link(other, oname, here)}{see}.'
    if oname:
        return f'{other_label} has no exact equivalent; the closest is {link(other, oname, here)}{see}.'
    if cross:
        return f'{other_label} has no equivalent of this command{see}.'
    return f'{other_label} has no equivalent of this command.'


def load_rows():
    rows = []
    with open(TSV, encoding='utf-8', newline='') as f:
        for i, r in enumerate(csv.DictReader(f, delimiter='\t'), start=2):
            r = {k: (r.get(k) or '').strip() for k in ('rlv', 'rlva', 'verdict', 'cross')}
            errs = []
            if r['verdict'] not in VERDICTS:
                errs.append(f'bad verdict {r["verdict"]!r}')
            if r['verdict'] == 'different' and not r['cross']:
                errs.append('"different" needs a cross page')
            if r['verdict'] in ('same', 'minor', 'different') and not (r['rlv'] and r['rlva']):
                errs.append('same/minor/different need both names')
            for proj in ('rlv', 'rlva', 'cross-rlv'):
                name = r['cross' if proj == 'cross-rlv' else proj]
                if name and not (ROOT / proj / 'html' / f'{name}.html').exists():
                    errs.append(f'missing {proj}/html/{name}.html')
            if errs:
                sys.exit(f'{TSV}:{i}: ' + '; '.join(errs))
            rows.append(r)
    return rows


def main(check=False):
    rows = load_rows()
    problems = 0
    for here, heading in (('rlv', 'Comparison with RLVa'), ('rlva', 'Comparison with RLV')):
        for page in sorted((ROOT / here / 'html').glob('*.html')):
            mine = [r for r in rows if r[here] == page.stem]
            if not mine:
                print(f'no comparison row for {here}/html/{page.name}', file=sys.stderr)
                problems += 1
                continue
            body = '\n'.join(f'<p>{sentence(r, here)}</p>' for r in mine)
            old = page.read_text(encoding='utf-8')
            new = SECTION_RE.sub('', old.rstrip('\n')) + f'\n\n<h2>{heading}</h2>\n{body}\n'
            if new != old and not check:
                page.write_text(new, encoding='utf-8')
    if problems:
        sys.exit(f'{problems} pages have no comparison row')


if __name__ == '__main__':
    main(check='--check' in sys.argv)
