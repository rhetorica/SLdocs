# LSL wiki snapshot (2026-04-07)

Raw wikitext of the LSL-related pages on wiki.secondlife.com, extracted from the WikiTeam dump in `sources/wiki.secondlife.com_w-20260407-history.xml.zst` by `tools/wiki/extract_lsl.py`. **This is source material, not our documentation.** Don't edit it by hand; regenerate it with:

```bash
python3 tools/wiki/extract_lsl.py sources/wiki.secondlife.com_w-20260407-history.xml.zst lsl/wiki-2026-04-07
```

- **Selection:** a page is included if it has an `LSL*` category, whether from an explicit tag or assigned by a template such as `{{LSL Function}}`. `Template:LSL*` and `Category:LSL*` pages are included too, as are the talk pages of selected pages.
- **Excluded:** translations, the haiku bookkeeping pages, and pages with no category. Some uncategorised stubs for functions that don't exist (`llForeach`, `llRaiseToPower`, `llTreeSystem`, …) are therefore missing.
- **Haikus** are stripped from the page source.
- **Layout:** `<Namespace>/<Title>.wiki`. Subpages become subdirectories. Spaces become `_`, and filesystem-unsafe characters are `%`-escaped.
- `manifest.tsv` maps each file to its wiki title, page id, last-revision timestamp and the reason it was selected.
- `redirects.tsv` lists the redirects among selected titles.
- The snapshot is from April 2026 and comes from a full-history dump; the newest revision of each page is used. Redirects are detected from `#REDIRECT` lines, since history dumps omit the `<redirect>` element.
- **Newest revision:** the dump splits a page's history over several `<page>` elements, so the extractor first reads the whole dump to find each page id's highest revision id, then uses that revision. Until 2026-12-10 it picked the latest timestamp within each element, which left 364 files holding an older revision and 105 pages that had since become redirects or left the LSL categories (e.g. *VEHICLE BANKING COEF*, *LlGetText*, *LlRaiseToPower*). Revision ids win over timestamps because they disagree on a few pages: on *MASK OWNER* the correction to 1 has the higher id but the earlier timestamp, and the live wiki shows 1.
