# HTML page conventions

These rules apply to every page under `lsl/html/`, `corrade/html/`, `rlv/html/`, `rlva/html/` and `cross-rlv/html/`. The pages will be imported into a CMS later, so they must be consistent and machine-parseable.

## Files

- One page per command, function, event, constant, type or keyword: `<project>/html/<name>.html`.
- `<name>` is the canonical name exactly as a scripter would type it, keeping its case: `llGetPos.html`, `touch_start.html`, `PRIM_POSITION.html`, `integer.html`, `detach.html`, `setsphere.html`.
  - RLV/RLVa: the behavior name without the `@` or any `:option=param` part (`@detach:spine=n` → `detach.html`).
    - **Family pages:** exactly four families get one page each, named after the prefix with its trailing underscore: `setenv_.html`, `getenv_.html`, `setdebug_.html` and `getdebug_.html`. Each lists every variant in `aliases` and in a table in the body.
    - Everything else gets its own page, including `setcam_*`, `getcam_*`, `setsphere_*`, `setoverlay_*` and every `*_except` behavior.
    - `_sec` variants (`sendim_sec`, `recvchat_sec`, …) are documented on their base behavior's page (`sendim.html`) and listed in its `aliases`. They don't get their own page.
  - Characters unsafe in filenames (`/ \ : * ? " < > |`) are `%`-escaped. Names that differ only in case need one of them disambiguated: append `~kind`, e.g. `STATUS~constant.html`.
- UTF-8, LF line endings, trailing newline.

## Metadata comment (required, first thing in the file)

The very first bytes of each file are an HTML comment holding one JSON object:

```html
<!--sldocs
{
  "project": "lsl",
  "name": "llGetPos",
  "kind": "function",
  "title": "llGetPos",
  "summary": "Returns the region position of the prim.",
  "aliases": [],
  "categories": ["Movement", "Prim"],
  "related": ["llGetRootPosition", "llSetPos"],
  "status": [],
  "sources": [{"type": "wiki", "ref": "LlGetPos", "revision": "2024-05-01T12:00:00Z"}],
  "generated": "2026-11-18"
}
-->
```

- It must be valid JSON. HTML comments can't contain `--`, so inside JSON strings write each hyphen of a double hyphen as the JSON escape `\u002d` (backslash, u, 0, 0, 2, d), giving `\u002d\u002d`. A parser can take everything between `<!--sldocs` and the first `-->` and run `json.loads` on it.
- **Common keys** (all pages): `project` (`lsl`|`corrade`|`rlv`|`rlva`|`cross-rlv`), `name`, `kind`, `title`, `summary` (one plain-text sentence), `aliases`, `categories`, `related` (names of other pages in the same project), `status` (any of `deprecated`, `unimplemented`, `god-mode`, `experimental`, `broken`, `removed`, `pre-release`), `sources`, `generated` (ISO date).
- `kind` values:
  - LSL: `function`, `event`, `constant`, `type`, `operator`, `keyword`, `flow-control`
  - Corrade: `command`
  - RLV/RLVa: `behavior` (restriction, `=n`/`=y`), `force` (`=force`), `query` (`=<channel>` replies), `mixed` (more than one of these)
  - cross-rlv: `comparison`
- Add per-project keys as needed. Don't drop information. Examples:
  - LSL functions: `signature`, `return_type`, `params` ([{`name`,`type`,`desc`}]), `func_id`, `sleep`, `energy`, `permissions`.
  - LSL constants: `type`, `value`.
  - Corrade: `permissions`, `parameters`, `url`.
  - RLV: `supported_by` (e.g. `["marine-2.09.35.00", "coolvl-2.09.29.30"]`), `forms` (e.g. `["=n/y", "=force", "=<channel>"]`), `options`.
  - RLVa: `forms`, `options`, `since` (version, if known).
- For synthesized pages (RLV/RLVa), add `confidence` (`high`|`medium`|`low`) and put code locations in `sources`, e.g. `{"type": "code", "repo": "marinekelley/rlv", "ref": "indra/newview/RRInterface.cpp", "lines": "1830-1870"}`.

## Body

The comment is followed by a bare HTML fragment: **no** `<html>`, `<head>`, `<body>`, `<nav>`, `<style>` or `<script>`, no inline styles, and no classes except those listed here.

- Headings start at `<h2>` (the CMS supplies the title as `<h1>`). Use the standard section order where it applies: Summary/description paragraph(s) (no heading), `<h2>Syntax</h2>` or `<h2>Specification</h2>`, `<h2>Parameters</h2>`, `<h2>Return value</h2>`, `<h2>Caveats</h2>`, `<h2>Examples</h2>`, `<h2>Notes</h2>`, `<h2>See also</h2>`. For RLV/RLVa, also `<h2>Implementation notes</h2>`, and for RLV `<h2>Client differences</h2>`. RLV and RLVa pages end with a comparison section (see below).
- Allowed elements: `p h2 h3 h4 ul ol li dl dt dd table thead tbody tr th td pre code a strong em b i sup sub br hr blockquote kbd var span`.
- Code blocks: `<pre><code class="language-lsl">…</code></pre>`. Use `language-lsl`, `language-json`, `language-cpp` or `language-text`.
- Links:
  - to another page in the same project: a relative link, `<a href="llSetPos.html">llSetPos</a>`;
  - to another project: `<a href="../../rlva/html/detach.html">`;
  - to anything we haven't converted: an absolute URL to the original (e.g. `https://wiki.secondlife.com/wiki/…`).
- Escape `<`, `>` and `&` in text and code.
- Marking uncertainty (RLV/RLVa): `<span class="unverified">…</span>` for claims inferred from code but not confirmed in-world.

## Fidelity

- **LSL and Corrade:** convert the source material faithfully, without correcting or adding to it yet. That comes later, after in-world testing. Drop wiki chrome, navigation boxes, translation links and haikus.
- **RLV and RLVa:** synthesize from source code first, using the existing spec text as a guide. Where the code and the spec disagree, describe what the code does and note the discrepancy. Keep RLV and RLVa strictly separate: RLV pages describe Marine's/Henri's code, RLVa pages describe Firestorm's code. Cross-links are fine; borrowed behavior is not.

## RLV/RLVa comparison

- `cross-rlv/html/<name>.html` exists only for commands whose RLV and RLVa versions differ significantly. It is the **only** place the differences are described. Metadata: `project` `cross-rlv`, `kind` `comparison`, `rlv` and `rlva` (the compared page names, or `null` if one side lacks the command), `verdict`, `confidence`, `sources` (the two pages compared, plus any code checked).
- Every RLV and RLVa page ends with `<h2>Comparison with RLVa</h2>` (on RLV pages) or `<h2>Comparison with RLV</h2>` (on RLVa pages): one short sentence and links, nothing else. This section is generated from `cross-rlv/comparison.tsv` by `tools/rlv/add_comparison.py`; edit the TSV and re-run the script rather than editing the section by hand.

## House style

- **American spelling** (behavior, color, center, meter, recognize, canceled, gray, dialog…), for searchability. The converters and `tools/style/american.py` enforce this on prose; code, `<code>`/`<pre>`/`<kbd>`/`<var>` content and identifiers are never changed.
- The informal command table in `rlva/RLVa Protocol.txt` is not a reference for readers: don't cite it or call out deviations from it on pages. The RestrainedLove API page (`rlv/RestrainedLoveAPI.txt`) *is* a well-known reference, and discrepancies with it should be noted.
