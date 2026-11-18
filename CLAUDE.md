# CLAUDE.md

Notes for Claude working on SLdocs. Read `README.md` and each module's `README.md` for project goals; this file records working setup, tooling, and hard-won facts.

## Repository layout

- `lsl/` — LSL documentation. Source material: `lsl/wiki-2025-02-25/` (see below).
- `corrade/` — Corrade documentation/evaluation (not started).
- `rlv/` — RestrainedLove (Marine Kelley's RLV). `RestrainedLoveAPI.txt` is a copy of the wiki spec.
- `rlva/` — RLVa (Kitty Barnett's reimplementation). `RLVa Protocol.txt` is the user's command table: accurate, but bare.
- `meta/` — project policy material (`scripted-agent-policy.txt`).
- `sources/` — raw imported source material (the wiki dump).
- `tools/` — scripts for processing source material.

## Ground rules

- **Keep RLV and RLVa separate.** Document each from its own source before comparing. Never let RLVa behaviour leak into RLV docs or vice versa. See the caveat under "RLV source" below.
- Scripted-agent work must stay within Linden Lab's Scripted Agent Policy (`meta/scripted-agent-policy.txt`). No security work, no interactions with strangers.
- Develop on the session's assigned `claude/...` branch; don't push elsewhere without permission.

## External source checkouts

These are not part of this repo. In a cloud session they live outside the working directory and must be re-cloned in each new session (containers are ephemeral). Shallow clones are fine; `git fetch --depth=N` if history is needed.

### RLVa source: Firestorm fork

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 https://github.com/rhetorica/phoenix-firestorm /home/user/rhetorica/phoenix-firestorm
```

- Public GitHub repo, read-only for us. Default branch `master`. No LFS-tracked files.
- RLVa lives in `indra/newview/rlv*.{cpp,h}`: `rlvdefines.h`, `rlvhelper`, `rlvhandler`, `rlvactions`, `rlvcommon`, `rlveffects`, `rlvenvironment`, `rlvextensions`, `rlvfloaters`, `rlvinventory`, `rlvlocks`, `rlvmodifiers.h`, `rlvui`.
- `keywords_lsl_default.xml` is **not** in this tree (apparently delivered as a separate package in newer viewers). The tree has an older-format `indra/newview/app_settings/keywords.ini`; check whether it's complete before relying on it.

### RLV source: Marine Kelley's viewer (Bitbucket)

```bash
git clone --depth 1 https://bitbucket.org/marinekelley/rlv.git /home/user/marinekelley/rlv
```

- Public Bitbucket repo. Default branch `master`. Other branches: `Merge_26_4`, `Merge_26_5`, `RLV-hg`, `RLV_2_9_34_Shared_Folders`, `ca_viewer_26_3`, `root_av_center`.
- Core RLV implementation: `indra/newview/RRInterface.cpp`, `RRInterface.h`, `RRInterfaceHelper.h`, `RRInterfaceVersion.h`.
- **Contamination caveat:** this tree also contains RLVa-derived code. `rlveffects.{cpp,h}` is copyright Kitty Barnett (2021, LGPL), and `kokuarlvfloaters.{cpp,h}` came from the Kokua viewer. There are also `floater_rlv_*.xml` skins and an `inv_folder_RLVa.tga` texture. Treat anything not in `RRInterface*` with suspicion: confirm where it came from before attributing its behaviour to "RLV".
- RLV version per `RRInterfaceVersion.h`: **2.09.35.00**. `RRInterface.cpp` includes `kokuarlvfloaters.h`, and `@setsphere` is implemented (presumably via the RLVa-derived `rlveffects`).

### RLV source: CoolVL (Henri Beauchamp)

```bash
mkdir -p /home/user/coolvl/src && cd /home/user/coolvl && curl -sSO https://sldev.pages-perso.free.fr/sources/CoolVLViewer-src-132526.tar.bz2 && tar -xjf CoolVLViewer-src-132526.tar.bz2 -C src
```

- Plain `curl` works. As of 2026-11-18 the directory lists two tarballs, `-132456` and `-132526`; check the listing for newer ones.
- Tree root is `src/linden/`. The RLV implementation is `indra/newview/mkrlinterface.{cpp,h}` (renamed from Marine's `RRInterface`), plus `hbfloaterrlv.{cpp,h}` (Henri's UI). User-facing readme: `doc/RestrainedLoveReadme.txt` (Marine's readme, edited by Henri).
- RLV version per `mkrlinterface.h`: **2.09.29.30**, so it's behind Marine's 2.09.35.00.
- **Diverged from Marine's tree:** no `rlveffects`, no Kokua floaters, no "Kitty Barnett" copyright headers, and no `@setsphere`. It does have strings that Marine's `RRInterface.cpp` lacks (`sendchannel_except`, `tprequest`). This is based on crude string counts, so verify it properly.

## Tooling notes

- **GitHub:** use the GitHub MCP tools; `gh` only for `gh api -X GET search/...`.
- **Bitbucket:** the `lite-bb` plugin provides `bb` (a `gh`-style CLI). Install it with `pip install lite-bb` if missing. It currently has **no credentials** configured, and every `bb` command, including `bb repo clone` of a public repo, fails with "no credentials configured". Plain `git clone` over HTTPS works for public Bitbucket repos. Ask the user to set up a token (`bb auth login` or `BB_TOKEN`) before relying on `bb` for API work.

## LSL wiki source material

- `sources/wiki.secondlife.com_w-20250225-current.xml.zst` is a WikiTeam dump of the whole SL wiki: current revisions, 46,428 pages, MediaWiki 1.36. Decompressing it needs `zstandard.ZstdDecompressor(max_window_size=2**31)`, because the default window limit fails. There is no `zstd` binary here; `pip install zstandard`.
- `lsl/wiki-2025-02-25/` holds the extracted English LSL pages; see its README. It is generated by `tools/wiki/extract_lsl.py`, so regenerate it rather than editing it.
- On this wiki most LSL pages are categorised by templates (`{{LSL Function}}`, `{{LSL Constant}}`, `{{LSLC}}`, …), not by explicit `[[Category:]]` tags. Any category-based query has to account for that.
- The user's decisions: drop translations (they'll be redone later), and drop haikus.

## Known access problems

- **wiki.secondlife.com is blocked** by an Akamai edge rule (HTTP 403 "Access Denied") for automated/cloud requests; the policy also trips on the user's normal logged-in browsing. Do **not** try alternate endpoints (`action=raw`, `api.php`, etc.) to get around it. Wiki content comes from the 2025-02-25 dump (see above) or from files the user provides.
- **Environment allowlist:** wildcards like `*.grimore.org` do **not** match the bare domain. `grimore.org` had to be added explicitly. If a host's apex is refused with `CONNECT tunnel failed, response 403`, that's our proxy refusing it, not the site.
- **Corrade docs (grimore.org)** are a DokuWiki. Rendered pages fetch fine (HTTP 200). Raw source (`?do=export_raw`, `/_export/raw/...`) redirects to the login page, so the owner restricts it; don't try to get around that. Work from the rendered HTML. The index page `/secondlife/scripted_agents/corrade` links about 685 Corrade subpages: about 547 under `api/`, 101 under `projects/` and 28 under `tutorials/`, plus single pages such as `faq`, `status_codes`, `nucleus` and the various `*_considerations` pages.
- **grimore.org robots.txt:** the `User-agent: *` entry carries `Content-Signal: search=yes,ai-train=no,use=reference`. The named-bot disallows (`ClaudeBot`, `anthropic-ai`, …) sit in a Cloudflare-managed "Training crawlers" block. **The user's decision (2026-11-18):** this project's use is reference, not training, so fetching for documentation is fine. Keep it polite: `Crawl-delay: 1`, serial requests, cache everything, never re-fetch. Never use any of this material for training.
- `sources/corrade_qmin_model.json` is a machine-readable Corrade API spec published on the Corrade wiki for LLM use (keys: `preamble`, `api_tools`, `metadata`). The user uploaded it; prefer it as a structured cross-check for the Corrade pages.
