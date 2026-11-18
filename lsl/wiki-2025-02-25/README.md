# LSL wiki snapshot (2025-02-25)

Raw wikitext of the LSL-related pages on wiki.secondlife.com, extracted from the WikiTeam dump in `sources/wiki.secondlife.com_w-20250225-current.xml.zst` by `tools/wiki/extract_lsl.py`. **This is source material, not our documentation.** Don't edit it by hand; regenerate it with:

```bash
python3 tools/wiki/extract_lsl.py sources/wiki.secondlife.com_w-20250225-current.xml.zst lsl/wiki-2025-02-25
```

- **Selection:** a page is included if it has an `LSL*` category, whether from an explicit tag or assigned by a template such as `{{LSL Function}}`. `Template:LSL*` and `Category:LSL*` pages are included too, as are the talk pages of selected pages.
- **Excluded:** translations, the haiku bookkeeping pages, and pages with no category. Some uncategorised stubs for functions that don't exist (`llForeach`, `llRaiseToPower`, `llTreeSystem`, …) are therefore missing.
- **Haikus** are stripped from the page source.
- **Layout:** `<Namespace>/<Title>.wiki`. Subpages become subdirectories. Spaces become `_`, and filesystem-unsafe characters are `%`-escaped.
- `manifest.tsv` maps each file to its wiki title, page id, last-revision timestamp and the reason it was selected.
- `redirects.tsv` lists the redirects among selected titles.
- The snapshot is from February 2025. Anything added to LSL after that (an estimated 5–10% of the material) is missing.
