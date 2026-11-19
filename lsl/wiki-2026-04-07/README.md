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
