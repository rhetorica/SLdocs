# Client evaluation: driving an avatar for testing

*2026-11-19. Decision record for the avatar client behind the SLdocs test harness.*

## What the client is for

The harness needs an avatar in Second Life that two kinds of driver can control:

1. **An LLM agent** (Claude Opus) exploring, setting up and judging tests interactively;
2. **static scripts** running repeatable test cases with no model in the loop.

It has to:

- support LSL testing (rez objects, save scripts, touch, sit, chat on channels, answer dialogs, observe chat and events);
- eventually test RLV and RLVa, which needs a viewer that runs the real RLV/RLVa code;
- stay within Linden Lab's Scripted Agent Policy (`meta/scripted-agent-policy.txt`): a flagged account, message limits and no interactions with strangers.

## Corrade: kept for utilities, not the harness

The user already runs Corrade for simple NPCs and group-invite automation, and that continues. For the harness, `corrade/remaining-pages-overview.md` found these problems:

- **Request format:** percent-encoded key=value requests.
- **Events:** push-only notifications with no history.
- **Ordering:** no guaranteed order between commands.
- **Avatar limits:** inherited from its client library, such as one attachment per point and no temporary attachments.
- **RLV:** a partial dialect that tracks restrictions without enforcing them, with empty documentation pages, and the maintainer plans to remove it.

It would need an adapter even for LSL work, and it can never test RLV/RLVa. The 319 converted command pages stay useful for the existing Corrade uses.

## Survey (GitHub, 2026-11-19)

Searched by repository name and description; candidates were shallow-cloned and their READMEs and code skimmed, not run.

| Project | Approach | Notes |
|---|---|---|
| [studio-quire/ibasho](https://github.com/studio-quire/ibasho) | Linden Lab viewer plus 39 patches adding LEAP APIs; Python daemon with CLI, MCP server and HTTP API | Built for an AI agent (grew out of "Tessel", a Claude living in SL). MIT tooling, LGPL viewer. Strong policy and safety design. Windows, plus Linux in a container without GPU. v0.2.2, started 2026-10. |
| [opensim-stack/opensim-metaverse2mcp](https://github.com/opensim-stack/opensim-metaverse2mcp) | LibreMetaverse bot exposing about 280 MCP tools over HTTP | Truly headless; OpenSim-first, claims SL compatibility. MIT. RLV via LibreMetaverse's new `LibreMetaverse.RLV` package (off by default). Same client-library limits as Corrade. |
| [cattencarter/lumen](https://github.com/cattencarter/lumen), [DDynamic-Evolution/MikoStorm](https://github.com/DDynamic-Evolution/MikoStorm) | Viewers with a built-in assistant or MCP server | Aimed at humans assisted by AI, not at driving an avatar unattended. |
| [AochiToxx/firestorm-mcp](https://github.com/AochiToxx/firestorm-mcp) | MCP tools around a desktop Firestorm | Desktop automation; Windows-tested. |
| [hrabanazviking/Heimdall-SL-Hermes-Agent](https://github.com/hrabanazviking/Heimdall-SL-Hermes-Agent) | LibreMetaverse agent plugin | Heavily themed; not a general tool. |
| [Madpeterz/SecondBot](https://github.com/Madpeterz/SecondBot), [GwynethLlewelyn/restbot](https://github.com/GwynethLlewelyn/restbot) | LibreMetaverse command-line and REST bots | Mature, not built for LLMs. |
| [kythyria/headlessmetaverseclient](https://github.com/kythyria/headlessmetaverseclient), [gwigz/homunculus-archive](https://github.com/gwigz/homunculus-archive) | Headless experiments | Abandoned (2016) or archived. |

**Side discovery:** [`LibreMetaverse.RLV`](https://github.com/cinderblocks/libremetaverse/tree/master/LibreMetaverse.RLV) has about 95 source files. It is a fourth RLV implementation, after Marine's, Henri's (CoolVL) and RLVa, and worth documenting eventually, since several LibreMetaverse bots use it.

## Decision: Ibasho, forked as Bunseki

**Fork:** [rhetorica/bunseki](https://github.com/rhetorica/bunseki), from Ibasho `e23bb44` (2026-11-15). *Bunseki* (分析) means analysis.

**Why Ibasho:** it's the closest to the standard viewer codebase. Its avatar runs Linden Lab's own viewer code, so what we observe is what residents' viewers do, not what a reimplemented client library does. Its daemon already provides:

- an event log;
- a token-protected localhost HTTP API, which suits static scripts;
- an MCP server, which suits the LLM driver;
- the scripted-agent gate and message caps that the policy requires.

### The RLV gap

Ibasho's base viewer (Linden Lab `secondlife/viewer` at `81bc977`, 2026-10-10) contains **no RLV or RLVa code**. A proposal to add RLVa to the official viewer stalled when Kitty Barnett retired ([secondlife/viewer#3700](https://github.com/secondlife/viewer/issues/3700), [discussion 3715](https://github.com/secondlife/viewer/discussions/3715)), so none is expected upstream. As shipped, Bunseki can test LSL but not RLV/RLVa. The fix is to carry Bunseki's viewer patches onto viewers that do have it:

- **Marine Kelley's RLV viewer** tracks Linden releases closely (its `Merge_26_5` branch merges LL `release/26.5`), so the patches should port with modest effort.
- **Firestorm (RLVa)** diverges much further from Linden's tree; expect real porting work.

The daemon and tooling don't care which viewer is underneath, as long as the LEAP APIs match. A build matrix of Linden (no RLV), Marine (RLV) and Firestorm (RLVa) is the long-term shape.

### What to keep, switch off or strip

First pass, from the README, `docs/` and the module list. Nothing has been changed yet.

| Feature | Where | Verdict | Why |
|---|---|---|---|
| LEAP API patches (`IbashoAgent`, `IbashoObjects`, `IbashoBuild`) | `viewer/patches/` | **Keep** | The core of the client |
| Daemon, event log, policy | `src/ibasho/daemon.py`, `eventlog.py`, `policy.py` | **Keep** | Safety and observation |
| CLI, HTTP API, MCP server | `src/ibasho/cli/`, `mcp_server.py` | **Keep** | The two drivers |
| Scripted-agent gate, message caps | policy, viewer patch 0014 | **Keep** | Required by Linden Lab policy |
| Spending caps, no land or L$ buying, debit refusal | policy, viewer | **Keep**; lower the caps for testing | Money events (`money`, `llSetPayPrice`) still need small payments |
| Untrusted-text handling, local-page and file guards | policy, viewer patch 0021 | **Keep** | Cheap protection |
| Linux container with noVNC first login | `docker/`, `docs/linux.md` | **Keep** | Our likely deployment |
| Spectator mode, never take focus | viewer patches 0007, 0024 | Keep, switchable at runtime | Harmless; useful when watching tests |
| `hideAvatars`, `streamUI` | viewer patches 0006, 0008 | Keep, off by default | Privacy-positive |
| Keeper (Claude Code session runner) | `src/ibasho/keeper/` | **Strip** | We drive from our own harness |
| Recall, `life-template/` | `recall.py`, `life-template/` | **Strip** | Agent-persona memory, not testing |
| Hearing (Whisper, voice) | `src/ibasho/hearing/`, `audio/` | **Strip**, or leave optional and off | Not needed for LSL or RLV |
| Tools sandbox | `src/ibasho/tools/` | **Strip** | Windows-only; off by default anyway |
| MCPL push and Connectome | `mcpl.py`, `docs/connectome.md` | Switch off at runtime | Niche client protocol; plain MCP plus `wait_events` suffices |
| Place search, Destination Guide | `places.py`, viewer patch 0039 | Switch off at runtime | Sends searches to Linden Lab as the account; irrelevant to tests |
| `set_profile` / display name, `friend` | CLI and MCP | Switch off at runtime | Social features; tests don't need them |
| Ibasho branding | viewer patches 0012, 0013, 0016 and others | **Replace** with Bunseki branding | Keep LGPL change notices (0017) |

**Missing for our use:**

- **RLV/RLVa-capable viewer builds** (see above).
- **A test-runner layer for static scripts**, built on the HTTP API, with deterministic waits on events.
- **Structured, timestamped capture of script chat and dialogs** for comparison against expected output.
- **A way to reset avatar state between tests:** detach, remove restrictions, return to a known spot.
