# Corrade: the documentation we haven't converted yet

Written 2026-11-19 for the SLdocs project. It covers everything on the Corrade wiki (grimore.org) that is not in `corrade/html/` (the 319 command pages), judged from one perspective: **an LLM agent (Claude) that drives a Second Life avatar through Corrade to test LSL scripts and RLV/RLVa behavior**, within Linden Lab's Scripted Agent Policy (no security work, no strangers).

Ratings:

- **essential**: the harness or the agent can't work correctly without this.
- **useful**: worth converting; the agent will want it sooner or later.
- **marginal**: convert only for completeness; little practical value for us.
- **out of scope**: off-purpose for this project (group management, chatbots, land business, and so on).

## Sources

- `sources/corrade-api-2026-11-18/`: the cached API pages (fetched 2026-11-18). Unconverted: `notifications/` (71 pages + index), `configuration/` (67 + index), `rlv/` (28 + index), `permissions/` (16 + index), `sifts/` (14 + index), `body_types/` (12 + index).
- `sources/corrade-misc-2026-11-18/`: **new**. The non-API pages, fetched with `tools/corrade/fetch_misc.py` (new; `fetch_api.py` is unchanged). 68 pages, all HTTP 200: 8 single pages (`logos` was skipped as branding), the tutorials index plus 27 tutorials, and 32 project pages (4 namespace indexes plus 28 projects chosen by title). The remaining 67 project pages were listed by title but not fetched. Politeness: robots.txt checked (`Crawl-delay: 1`), serial requests at least 1.5 s apart, UA `SLdocs-docs-mirror/1.0`, back-off on 429/5xx, cache-only reruns. `manifest.tsv` records the URL, path, status, fetch time, `dateModified` and title. As with the API mirror, robots.txt declares `ai-train=no, use=reference`: reference use only.
- Cross-checks: `sources/corrade_qmin_model.json` (497 tools: 317 commands, 70 notifications, 67 configuration keys, 16 permissions, 14 sifts, 12 body types, and **no RLV entries**), and the RLV/RLVa source trees for the blacklist comparison below.
- **Gap:** the `notifications` and `configuration` index pages are paginated, 25 rows per page, and only the first page of each is cached. Those index tables carry columns that the per-item pages lack: for notifications, the libomv `EventArgs` structure and the related commands (e.g. `dialog` → `getscriptdialogs`, `replytoscriptdialog`). Extend `fetch_api.py`'s pager logic (it already does this for `api/commands?ofs=`) before converting those groups.

## Summary

1. **Convert next:** `status_codes`, the notifications (all 71, as data schemas), `scripting_considerations`, `security_considerations`, the `command_tutorial`'s JSON section, the server tutorials (HTTP, WebSockets, TCP, MQTT), `notifications` and `answering_dialogs`, then the configuration keys as a few section pages, and permissions as one page. Details under [Recommendation](#recommendation-what-to-convert-next-and-how).
2. **Corrade's RLV:** a small, mostly *force-and-query* subset (28 behaviors), fed only by `llOwnerSay` from objects the bot owns. It tracks restrictions but does not enforce them, its wiki pages are empty stubs, the maintainer calls it legacy and plans to remove it, and the FAQ admits outfit-related breakage. It is neither RLV nor RLVa; it's a third dialect. **Not usable for validating our RLV or RLVa docs.** It is mildly useful for the harness in one way: the `rlv` notification (and probably `ownersay`) lets the harness *capture* exactly which `@` commands a script under test emits. Details under [RLV](#corrades-rlv-implementation).
3. **Suitability:** Corrade is workable as the transport layer for an LSL test harness, but only behind a purpose-built adapter (MCP server or similar). Driving it raw would make an LLM client fail in predictable ways: URL-encoded key=value with RFC 4180 CSV inside, double-escaping traps, unordered concurrent execution, push-only notifications that are lost on restart, radar-limited perception, and libomv appearance bugs. Details under [Suitability](#setup-operations-and-security-for-a-harness-author-and-is-corrade-suitable).

---

## Notifications (`api/notifications/`, 71 pages)

Notifications are Corrade's event stream: what the avatar perceives, delivered as key=value (or JSON) to a bound URL or over a TCP/UDP/WebSockets/MQTT connection. For an LSL harness they're *the* observation channel: chat, owner-say, script errors, dialogs, permission requests and so on. Each page is short: a changelog, then a field table (`type` plus data keys). A few have notes (radar-bound, estate-manager-only, sampling rate).

| Page | Rating | Reason |
|---|---|---|
| `local` | essential | Local chat with `owner`, `item`, `position`, `entity` (System/Agent/Object), `audible`, `volume`: the main way to observe `llSay`/`llShout`/`llWhisper` output. Note: a `Barely` message can arrive with no `message` key. |
| `ownersay` | essential | `llOwnerSay` from the bot's own objects: the cleanest channel for test-object results. |
| `regionsayto` | essential | `llRegionSayTo` aimed at the bot. |
| `objectim` | essential | `llInstantMessage` from objects. |
| `debug` | essential | Script errors on `DEBUG_CHANNEL` (split out of `local` in 7.94). It's how the harness sees runtime errors. |
| `dialog` | essential | `llDialog` and `llTextBox` popups (buttons, channel, dialog UUID); the request half of the reply handshake. |
| `permission` | essential | `llRequestPermissions` to the bot (item, task, permission list, request ID), to answer with `replytoscriptpermissionrequest`. |
| `control` | essential | `llTakeControls` on the bot (controls, pass, take). |
| `sit` | essential | Sit and unsit events; `old`/`new` are best-effort and range-bound, so they may be missing. |
| `animation` | essential | Animations started on the bot (by scripts or from inventory). |
| `avataraction` | useful | Polled internal animation set, position, rotation, velocity: the bot's actual state, regardless of AO. |
| `teleport` | essential | Teleport status, flags, destination: needed for `llTeleportAgent` and `llMapDestination` tests and for sequencing. |
| `crossing` | useful | Region crossings and region changes. |
| `outfit` | useful | Attach, detach, wear and unwear events with slot and item: observing `llAttachToAvatar`, `llDetachFromAvatar` and RLV force commands. |
| `inventory` | essential | Inventory offers and replies (`llGiveInventory` tests); objects send only the message, not the item UUID. |
| `store` | useful | Inventory added, removed or updated (for example after accepting an offer). |
| `url` | useful | `llLoadURL` to the bot. |
| `rlv` | useful | RLV commands received via `llOwnerSay`, split into behavior, option and param. A capture tool; see the RLV section. |
| `collision` | useful | Collisions with the bot (aggressor, magnitude). Doubles as a test oracle for `collision_start` scripts. |
| `effect` | useful | Viewer effects (look-at, point-at); radar-bound. |
| `sound`, `preload` | useful | `llPlaySound`, `llTriggerSound`, gain changes and `llPreloadSound`, with asset UUIDs: a direct oracle for sound functions. |
| `particle` | useful | Particle systems seen, with the parameters in `llParticleSystem` list form: an oracle for particle tests. |
| `primitives`, `avatars` | useful | Appear and vanish events within `Range`; radar-bound. |
| `terse` | marginal | Fires many times per second; the page itself advises disabling it. Use only for targeted motion tests. |
| `message` | useful | IMs to the bot. In our setup that means the operator's own alts. Personal data; keep logging off. |
| `alert` | useful | Simulator and grid alerts (region restarts and similar). |
| `region` | marginal | Region-wide messages from estate managers. |
| `login`, `logindata` | essential | Login and logout status and failure reasons. The adapter needs these to know whether the bot is usable. |
| `simconnect`, `caps` | essential | Simulator connected or disconnected, and the event queue (CAPS) up or down. The page advises waiting for CAPS after a teleport. |
| `heartbeat` | useful | CPU, RAM and thread metrics, including `ManifestingRLVBehaviours` and `ProcessedRLVBehaviours`. |
| `command` | useful | Command start and stop: lets the adapter correlate when commands actually run. |
| `configuration` | marginal | A configuration key changed. |
| `logs` | marginal | Relays Corrade's own log lines. The page warns they may contain passwords and credentials, so bind only over a secure channel, or not at all. |
| `camera` | marginal | Camera events; data format undocumented ("the data pertaining to the action"). |
| `typing` | marginal | Typing start and stop for IM and local chat. |
| `balance`, `economy` | useful | L$ balance and transactions: oracles for `llGiveMoney`, `money` and `llTransferLindenDollars` tests (with small amounts between our own accounts). |
| `lure`, `summon` | useful | Teleport offers and summons to the bot. `summon` was added on 2026-10-06 (very recent). |
| `friendship` | marginal | Friend requests and online status; only the operator's alts are relevant. |
| `coarse`, `tracker`, `colliders`, `scripts`, `statistics`, `wind`, `map`, `parcel`, `parcelmap` | marginal | Region and avatar telemetry. `colliders` and `scripts` need estate-manager rights. `parcelmap` helps when commands need a parcel point-vector. |
| `agentdata`, `appearance`, `avatargroup`, `displayname`, `directory`, `estatelist`, `cache`, `ao`, `chatterbox`, `conference` | marginal | Profile, appearance and directory results, cache events, AO state, chat-session membership, conference messages. |
| `group`, `notice`, `invite`, `membership`, `groupoperation`, `softban` | out of scope | Group chat, notices and membership management. Group chat is personal data of strangers, and `membership` costs a 60 s member scan. |
| `mqtt` | marginal | Messages on MQTT topics the bot subscribed to with the `MQTT` command; only relevant to a bridge design. |

Documentation-quality notes for whoever converts these: `colliders` is described in the index as "Get the current position of a friend" (copied from `tracker`), and `scripts` names its data key `colliders`. `collision` lists `magnitde` in the index. `balance` has an `agent` key described as "the person sending the region message". `cache`'s heading says "Alert". `permission` lists `'' firstname''` (stray wiki markup). Convert faithfully; flag these later.

## Configuration (`api/configuration/`, 67 pages)

One page per configuration key, hierarchical (`Servers → HTTPServer → Prefixes → Prefix`). Each page is a 4-row table: key, value type, description, default. **The wiki's configuration docs look stale and incomplete:** they name `Corrade.ini`, while newer pages and the Docker image use `Configuration.xml` / `CorradeConfiguration.xml`. The `getconfigurationdata` example reads keys named `EnableRLV` and `EnableSIML` that don't appear in this tree. Several sections that exist in practice (SIML/AIML, limits/throttles, output filters such as the AES filter mentioned by the TCP tutorial, Nucleus) are absent. Treat these pages as a partial reference and check them against a real `Configuration.xml` (or `getconfigurationdata`) once we have an install.

| Key(s) | Rating | Reason |
|---|---|---|
| `FirstName`, `LastName`, `Password` | essential | Login. The password is an **unsalted MD5 with `$1$` prefix**; the FAQ adds that passwords over 16 characters fail. |
| `LoginURI` | essential | Defaults to Agni. Pointing it at the Aditi beta grid is an option for risk-free testing, but verify that Aditi supports this. |
| `AutoConnect` | useful | Stay logged in and reconnect. |
| `StartLocations → StartLocation → Region/Position` | useful | Where the bot logs in; the harness wants a fixed test parcel. |
| `Groups → Group → Name/Password/Permissions/Notifications/CacheMembers` | essential | **The access-control model.** Every command authenticates as a configured group plus password; that group's permissions and allowed notifications gate everything. `CacheMembers` must stay off (costly; we don't need `membership`). |
| `Servers → HTTPServer → Enable/Prefixes/Prefix` | essential | The synchronous command endpoint for an external client (default prefix `http://+:8080/`, i.e. all interfaces: rebind to localhost). |
| `Servers → WebSocketsServer → *` (Enable, IPAddress, Port, Compression, certificate Path/Password/URL) | essential | The best push channel for notifications to an external adapter (default `0.0.0.0:8088`). |
| `Servers → TCPServer → *`, `Servers → UDPServer → *`, `Servers → MQTTServer → *` | useful | Alternative command and notification transports. Their certificates are optional; without one, traffic (including group passwords) is plaintext. Note: the TCP `IPAddress` page says "for the MQTT server" (copy error). |
| `ScriptLanguage` | essential | `WAS` (key=value + CSV, default) or `JSON`. Global: once switched, Corrade stops understanding key=value. An external adapter should use JSON. |
| `Range` | essential | The bot's "draw distance" (default 64 m). It bounds every radar-bound command and notification. |
| `MultipleSimulatorConnections` | useful | Needed for walking across region borders; costs resources; the page says crossings "do not work reliably". |
| `NotificationSettings → {Colliders, Location, Scripts, Statistics, Terse, Wind} → Update` | marginal | Polling intervals (default 1000 ms). |
| `RLV → Enable`, `RLV → Enable → Blacklist → Behaviour` | useful | RLV on or off (default **off**) and the ignored-behavior list (default `sendim`, `tplm`). See the RLV section. |
| `MessageLogging` | essential (to turn **off**, or keep logs local and short-lived) | Logs IMs to disk: personal data under the Scripted Agent Policy's privacy section. |
| `Language`, `PublishLanguage` (the URL slug is misspelled `publishlanguge`) | useful | The language advertised to objects. Relevant to testing `llGetAgentLanguage`. |
| `CenterCamera` | marginal | Re-centers the camera after moves; may affect camera-related LSL tests. |

## RLV (`api/rlv/`, 28 pages)

Every per-behavior page is an **empty stub**: a `corrade_behaviours` struct with `name` and `changes: None`. The index page holds the whole of the documentation (three sentences). Converting these 28 pages faithfully would produce 28 empty pages.

| Page(s) | Rating | Reason |
|---|---|---|
| `rlv` (index) | useful | The only text: "based on RestrainedLife protocol version 1.23", list of 28 behaviors, "restrictions … tracked … not enforced". |
| `acceptpermission` … `versionnum` (28 stubs) | marginal | No content beyond the name. Replace them with one synthesized page; see the next section. |

## Corrade's RLV implementation

### What the documentation says, in full

- **Source of commands:** Corrade processes RLV commands "when it receives a message through `llOwnerSay` just like a viewer". So only scripts in objects *owned by the bot account* can drive it. That means attachments it wears, or objects it rezzed or was given. RLV relays (which use chat channel −1812221819) are **not** handled natively.
- **Protocol version claimed:** "RestrainedLife protocol version 1.23" (index page), contradicted by the FAQ: "The RLV API up to 2.9 is mostly supported in what concerns actions such as sitting, standing or teleporting". The list itself contains behaviors that postdate 1.23: `versionnew` arrived with the 2010 rename to RestrainedLove, and `getpathnew`, `attachover` and `attachoverorreplace` exist because of multiple attachments per point (viewer 2.1 / 1.40.4, per `rlv/RestrainedLoveAPI.txt`). So the "1.23" statement is out of date. It's also ironic: Corrade doesn't support multiple attachments per point (see below).
- **Supported behaviors (28):** `acceptpermission`, `accepttp`, `attach`, `attachover`, `attachoverorreplace`, `clear`, `detach`, `detachme`, `findfolder`, `getattach`, `getgroup`, `getinv`, `getinvworn`, `getoutfit`, `getpathnew`, `getsitid`, `getstatus`, `getstatusall`, `remattach`, `remoutfit`, `setgroup`, `setrot`, `sit`, `tpto`, `unsit`, `version`, `versionnew`, `versionnum`.
  - By the kinds in our RLV pages: force-only: `attach`, `attachover`, `attachoverorreplace`, `detachme`, `setrot`, `tpto`, `clear`. Query-only: `findfolder`, `getattach`, `getgroup`, `getinv`, `getinvworn`, `getoutfit`, `getpathnew`, `getsitid`, `getstatus`, `getstatusall`, `version`, `versionnew`, `versionnum`. Mixed (restriction and force): `detach`, `remattach`, `remoutfit`, `setgroup`, `sit`, `unsit`. Restriction form only (`=add/rem`, `=n/y`): `acceptpermission`, `accepttp`.
  - Missing, among many others: every chat, IM, touch, edit, rez, camera, show* and environment behavior, `@notify`, `@getcommand`, `@getpath`, `@findfolders`, the `*all`/`*this` folder variants, `@sittp`, `@standtp`, `@tplure`/`@tploc`/`@tplm`, `@fly`, `@setsphere`/`@setoverlay`, `@setenv_*`/`@setdebug_*`, `@sendchannel`, `@redirchat`.
- **Enforcement:** "Corrade does track restrictions from RLV commands but … RLV commands do not take precedence over Corrade's commands such that many of the restrictions of RLV, although tracked, are not enforced." So `@detach=n`, `@unsit=n` and similar are recorded (and presumably show up in `@getstatus`), but a Corrade `detach`, `stand` or `teleport` command will override them. The heartbeat's `ManifestingRLVBehaviours` counts tracked restrictions.
- **Configuration:** `RLV → Enable` (default `0`), and `RLV → Enable → Blacklist → Behaviour` entries for behaviors to ignore (default `sendim`, `tplm`). Odd detail: both defaults name behaviors that the supported list doesn't include, so the blacklist is presumably checked against the raw behavior name before dispatch. Not verified.
- **Observability:** the `rlv` notification fires with `name`, `item`, `position` and `rlv` (a CSV of behaviors, options, parameters) for each `llOwnerSay` RLV message. Whether the `ownersay` notification also fires for `@` lines is undocumented.
- **Known breakage (FAQ):** outfit behaviors partly fail because of libomv: no multiple attachments per slot ("undefined behavior", likely a cloud avatar on the next login), skirts mishandled, temporary attachments unsupported. These are exactly the cases `@attachover` and `@attachoverorreplace` exist for.
- **Status:** the FAQ says applying RLV to a scripted agent "does not make sense" and that "it is planned … for RLV support to be entirely removed from Corrade and then provided as a separate program". The qmin LLM spec omits RLV entirely. N°9 Peanut collars are explicitly unsupported.
- **Undocumented:** query reply format and channel use (does `@versionnum=<ch>` reply with `llSay`-equivalent chat on that channel, and what number does it report?), whether `@version` returns "RestrainedLife viewer v1.23" or something else, how the `#RLV` shared folder is located in the bot's inventory, whether `@sit:<uuid>=force` honors `@unsit`, option syntax accepted, and `@clear` filtering. All of this needs in-world testing.

### Closer to RLV or RLVa?

Neither, and the evidence is thin, because Corrade is closed source and its pages are empty. What little there is:

- The vocabulary is the common RLV core shared by both. Nothing in the list is RLVa-only, and nothing is Marine-only.
- The configurable behavior **blacklist** echoes Marine's `RestrainedLoveBlacklist` debug setting (in `marinekelley/rlv` `settings.xml`, marked "Deactivated for now"; Marine's viewer has `@getblacklist` and `@versionnumbl`). Firestorm's RLVa has no equivalent generic blocklist; it has only `RLVaBlockedExperiences`. So the idea is Marine-flavored.
- Non-enforcement of restrictions is unlike *both* viewers; Corrade is its own dialect.

Verdict: **treat it as "Corrade-RLV", a third, partial dialect modeled loosely on Marine's spec**. Never cite Corrade behavior as evidence for either our `rlv/` or `rlva/` pages, which is in line with the "keep RLV and RLVa separate" rule.

### Does it matter for the harness?

- **For validating `rlv/html` and `rlva/html`: no.** Those pages describe viewer behavior: UI blocking, restriction enforcement and exact reply formats. Corrade enforces almost nothing and replies in an unknown format. Testing them needs a real RLV viewer (Marine's or CoolVL) and a real RLVa viewer (Firestorm) on one of the operator's own accounts.
- **For testing RLV-aware *scripts* (collars, relays, furniture): partially.**
  - *Capture:* with `RLV → Enable` and the `rlv` notification bound, the harness gets a structured log of every `@` command a script (worn by or owned by the bot) emits. That's a genuine test oracle for "does this script send the right commands", independent of any viewer.
  - *Handshake:* scripts that probe for RLV with `@versionnum=<channel>` and wait for a reply will find a "viewer" and proceed, if Corrade's reply is well formed (verify).
  - *Force effects:* `@sit:<uuid>=force`, `@unsit=force`, `@tpto`, `@setrot` and `#RLV` folder `attach`/`detach` will act on the bot, which can be observed with `sit`, `teleport` and `outfit` notifications.
  - *Restrictions:* lock and restriction logic can only be checked through `@getstatus`/`@getstatusall` bookkeeping, never through actual enforcement.
  - *Relays:* a relay-using object (chat on −1812221819 to the bot) would need the adapter to implement the relay protocol itself on top of `local` notifications and `tell`. That's doable, but then we would be testing our own relay, not Corrade's.
- **Policy and safety:** because only bot-owned objects can issue commands, enabling RLV exposes the bot only to objects the operator controls. Keep `RLV → Enable = 0` except in RLV-specific test runs, and keep `tplm` and `sendim` (and anything else not under test) blacklisted.
- **Longevity:** the maintainer intends to remove the feature, so don't build anything load-bearing on it.

**Recommended page form:** one synthesized page (see the conventions below), `corrade/html/rlv~guide.html`. It lists the 28 behaviors, each linked to `../../rlv/html/<name>.html` and `../../rlva/html/<name>.html`, with the configuration, notification and enforcement facts above, the contradictions between the "1.23" and "2.9" claims, and the unknowns marked `class="unverified"` until tested. Skip the 28 stubs, or keep them only as metadata rows in that page.

## Permissions (`api/permissions/`, 16 pages)

Corrade's ACL, granted per configured group. Each page is a single sentence and duplicates the index table.

| Permission | Rating | Reason |
|---|---|---|
| index (`permissions`) | essential | The one-page explanation of the ACL model; convert as a single reference page. |
| `movement`, `interact`, `talk`, `inventory`, `grooming`, `notifications` | essential | The core harness grants: move and teleport, touch and sit and prim operations, chat, inventory, attach and wear, event binding. |
| `economy`, `friendship`, `land`, `mute`, `directory`, `database` | useful | Needed for specific tests (money events, parcel functions, name lookups, and so on). |
| `group` | marginal | Group management; out of our scope beyond the bot's own test group. |
| `bridge` | marginal | Outbound HTTP and MQTT from Corrade; not needed if the adapter talks to Corrade directly. |
| `system` | essential (to know **not** to grant) | Reads and rewrites the whole configuration, including credentials. The security page calls it "very dangerous". |
| `execute` | essential (to know **not** to grant) | Runs arbitrary shell commands on the host under Corrade's account. Never grant it to a group whose password an LLM handles. |

## Sifts (`api/sifts/`, 14 pages)

Map-reduce style filters applied to command output: `count`, `distinct`, `each`, `jsonpath`, `match`, `MD5`, `permute`, `random`, `reverse`, `select`, `sha1`, `skip`, `take`, `xpath`. They exist to squeeze results under LSL's 2 KiB `http_request` body limit.

| Page(s) | Rating | Reason |
|---|---|---|
| index + `jsonpath`, `match`, `take`, `skip`, `count` | marginal | An external adapter can filter results itself. Useful only for in-world LSL test controllers that call Corrade. |
| `distinct`, `each`, `permute`, `random`, `reverse`, `select`, `xpath`, `MD5`, `sha1` | marginal | Same; rarely needed. |

Convert as one table page (`sifts~guide.html`) rather than 14 pages.

## Body types (`api/body_types/`, 12 pages)

Preset prim shapes (`cone`, `cube`, `cylinder`, `hemicone`, `hemicylinder`, `hemisphere`, `prism`, `pyramid`, `ring`, `sphere`, `tetrahedron`, `torus`) for `createprimitive` and the shape-changing commands. Each page is a table of libomv `Primitive.ConstructionData` fields.

| Page(s) | Rating | Reason |
|---|---|---|
| all 12 + index | marginal | Only matters if the harness rezzes test fixtures through Corrade rather than by hand or from inventory. If so, they help. One combined table page suffices. |

## Tutorials (`tutorials/`, 27 pages + index; all fetched)

| Page | Rating | Reason |
|---|---|---|
| `command_tutorial` | essential | Encoding rules by example, and the **JSON scripting-language section** (JSON mode is global; results come back as strings such as `"success":"True"`; `data` is a flat `[k, v, k, v]` array; LSL's JSON functions mangle `<`). |
| `integrated_web-server` | essential | POST `command=…&group=…&password=…` to the HTTP server; the result is the response body. Also: Corrade expects `%20`, not `+`, so build bodies with percent-encoding; compression via `Accept-Encoding`; HTTPS is an OS-level HttpListener exercise. |
| `websockets_server` | essential | `ws://host:8088/<group>/<password>/<notification,list>` (credentials **in the URL path**); commands and notifications on one socket. The example sends `group=mypassword` (a typo) where `password=` is meant. |
| `tcp_server` | useful | Persistent-connection protocol: send group, password and type, get `success`, then a stream. TLS only if a certificate is configured. |
| `mqtt_server` | useful | Topic `<group>/<password>/<notifications>` (credentials in the topic); publish commands on the group topic. |
| `udp_server` | marginal | Session keyed by client IP and port; notifications keep flowing after the client "disconnects", with no re-authentication. A footgun. |
| `notifications` | essential | The "three-way handshake" for anything answerable (bind, receive, reply). **Notifications are not persistent across Corrade restarts**, so re-bind on every reconnect. |
| `answering_dialogs` | essential | The dialog workflow end to end, including the notification payload format. It calls the reply command `replytodialog`; the real command is `replytoscriptdialog`. |
| `feedback_and_afterburn` | useful | `callback` plus "afterburn" (unknown keys are echoed back in the callback). Handy for correlating requests with results. |
| `making_sense_of_data` | essential | The data invariants: keys unique, order undefined, CSV second level. |
| `sifting` | marginal | See Sifts. |
| `sitting_and_standing` | useful | `sit` by name picks the nearest same-named prim. Use UUIDs. |
| `teleporting` | useful | Subject to teleport routing; a landing point may override `position`. |
| `talking` | useful | `tell` entities (local, group, IM) and types; with negative channels only `Normal` volume works (from the `tell` page). |
| `manipulating_attachments` | useful | `attach` takes point/item pairs and **always replaces** what's on the point. The point list is libomv's pre-Bento list (no tail, wings or hind-limb points). That limits attachment tests. |
| `querying_primitives` | useful | `getprimitivedata` with libomv property paths (`Properties.TextureIDs`, `Position`, …): an oracle for prim-property tests. |
| `getting_simulator_metrics` | marginal | `getregiondata` with `Stats.*`. |
| `name2key` | marginal | `directorysearch` for name-to-UUID lookups. |
| `paying_avatars_or_objects` | useful | `pay`; needed for `money` event tests between our own accounts and objects. |
| `group_powers` | marginal | libomv group-power names. |
| `group_messsages_and_notices`, `sending_notices` | out of scope | Group messaging (and the 5,000-messages-per-day policy cap). |
| `enabling_and_disabling_vista_animation_overriders` | marginal | A ZHAO-II link-message trick; only relevant if the bot wears an AO. |
| `artificial_intelligence`, `…/third_party`, `…/external_services/pandora_bots` | out of scope | Chatbot integrations (talking to strangers in local chat). |

## Projects (`projects/`, 101 pages: 32 fetched, 69 listed by title)

These are all example LSL or PHP templates (the WAS key-value boilerplate plus a few lines of real logic), many pointing at Marketplace items. They're more useful as *working examples of Corrade's command and notification idioms* than as documentation. None is essential.

Fetched:

| Page | Rating | Reason |
|---|---|---|
| `in_world/select_dialog_options` (+ `press_dialog_buttons`, `send_dialog_menu`) | useful | A complete dialog-answering harness: one prim sends `llDialog`, the other binds to `dialog` and presses buttons. Very close to our test pattern. |
| `in_world/sit_and_animate` (+ `animate`, `interface`, `sit_target`) | useful | Teleport → bind `permission` → sit → accept animate permission: the full permission-request flow. |
| `in_world/accept_animation_requests` | useful | Auto-accept of `PERMISSION_TRIGGER_ANIMATION` via the `permission` notification. |
| `in_world/version_check` | useful | The minimal "is Corrade alive" script. |
| `in_world/phantom_or_movelock` | marginal | Firestorm's bridge movelock (`llMoveToTarget` + vehicle sled) reused as a worn script. |
| `in_world/movmement_heads-up_display` (+ `touch`, `dialog_passthrough`, `sit_on_primitive`, `stand`, `teleport`) | marginal | A drone HUD. `touch` and `dialog_passthrough` show prim scanning and dialog proxying. |
| `in_world/fetch` | marginal | Fetch game: pick up a prim, attach it, return it. Shows the needed grants (friend rights to move objects). |
| `in_world/look_at_or_point_at_typing_avatar` | marginal | `typing` → look-at effects. |
| `in_world/texture_change` | marginal | Texture setting via Corrade. |
| `in_world/region_restart_evader` | useful | Watch `alert` for restart notices, teleport away, come back. The harness needs the same resilience. |
| `in_world/hearteat_monitoring_with_elasticsearch_and_kibana` | marginal | MQTT heartbeat ferrying; a pattern for monitoring. |
| `in_world/restart_corrade_with_powershell` | out of scope | Uses the `execute` permission, which we won't grant. |
| `in_world/eggdrop` (+ `control`, `eval`) | out of scope | Group-chat bot (needs `system` and `bridge`; talks to group members). |
| `in_world/punish_bad_words` | out of scope | Group moderation (mute or eject strangers). |
| `external_services/inventory_browser` | marginal | PHP inventory UI via the `inventory` command. Shows the external HTTP pattern. |
| `external_services/instant_message` | marginal | IM relay via the HTTP server and the `message` notification. |
| `external_services/measuring_simulator_lag`, `external_services/monitoring_top_scripts` | marginal | Polling `getregiondata` and `getregiontop` (top scripts needs estate-manager rights). |
| `projects`, `projects/in_world`, `projects/external_services`, `projects/rental_system` | marginal / out of scope | Indexes. `external_services` has a useful table of templates and their permission needs; `rental_system` is land business. |

Not fetched (listed by title; all **marginal** or **out of scope** for a test harness):

- **External services:** `add_remove_groups`, `collecting_avatar_shape_gender`, `downloading_textures`, `generate_height_map`, `group_chat`, `group_linguistics`, `iot`, `mass_invites`, `plotting_avatars_on_a_region`, `render_avatars_map`, `synchronize_group_chat_and_discord`, `track_membership`. Mostly group management, avatar surveillance and mapping (privacy-sensitive) and mass invites (policy-sensitive). `downloading_textures` is the only mildly useful one.
- **In-world, Eggdrop modules:** `ban`, `dice`, `fortune`, `heartbeat`, `help`, `im`, `invite`, `jenkins`, `joke` (`database`, `notecard_based`), `motd`, `notice`, `softban`, `softunban`, `spank`, `survey`, `unban`, `urbandictionary`, `version`, `wiki`.
- **In-world, group inviters:** `group_inviters` (`every_time`, `on_touch`, `once_per_agent`, `roaming_inviter`, `test`), `moderate_group` (`moderate`), `group_chat_check`. Inviting strangers: out of scope by policy.
- **In-world, movement HUD modules not fetched:** `fly`, `go_home`, `grid_follow`, `joystick`, `patrol`, `recall`, `relax`.
- **In-world, other:** `automated_hunt_system`, `database_visitor_tracker`, `detect_avatar_shape_gender`, `grid_avatar_tracker`, `grid_follower`, `notification_scheduler` (`scheduler`, `sender`), `patrol` (`circular`, `polygon`), `remote_region_scanning`, `tmi_wolf` (`animator`), `trivia` (`main`, `message_pump`), `virtual_fishing_automatic_fisher`. Visitor and avatar tracking is a privacy concern; patrol and follower are marginal movement examples.

## Single pages (8 fetched + `logos` skipped)

| Page | Rating | Reason |
|---|---|---|
| `status_codes` | essential | The numeric error-code → name table (e.g. `PrimitiveNotFound 22693`, `TimeoutDuringTeleport 43780`, `NoCorradePermissions 48467`). The adapter needs it to turn failures into meaningful errors. Note: it says descriptions come from a `getstatus` command, which no longer exists in the command index or the qmin model. |
| `scripting_considerations` | essential | The API's real ground rules: command transports (`llInstantMessage` with the 2 s delay, `llRegionSayTo`/`llOwnerSay` with none; HTTP, MQTT, WebSockets, TCP, UDP); **commands execute in no guaranteed order**, so wait for each callback; success can mean "no data"; radar-bound vs. map- or parcel-backed commands; `item` by name scans everything (use UUIDs); the `range` parameter; RFC 4180 CSV quoting; the permission-string notation (`c--mvt------------c--mvtc--mvt`); parcels addressed by point-vector; plural vs. named-plural commands. |
| `security_considerations` | essential | Threat model and mitigations: MD5 password in config; `system`/`execute` risks; group password exposure; IP disclosure via arbitrary `callback` URLs (and a firewall recipe that restricts outbound traffic to LL ranges); **Corrade accepts TLS certificates blindly**; prim impersonation by name. Also ToS compliance is the operator's job. |
| `faq` | essential | The operationally important caveats: per-group (not per-avatar) ACL; restarter required (Corrade never restarts itself); `login failed : presence` after an unclean shutdown and `: ban` (temporary throttle) after repeated logins; config reloads live; multiple attachments per point unsupported (cloud avatar risk); temporary attachments unsupported; skirts and some mesh baking broken; falls off vehicles on region crossings; autopilot-with-altitude bug (use `flyto`); `%2520` for SLURLs; hidden groups must be referenced by UUID; the RLV status statement. |
| `performance_considerations` | useful | Disable unused notifications (some spawn threads: `membership` scans every 60 s, `effect` keeps timers); use UUIDs; **always `llHTTPResponse` to callbacks** or Corrade waits for a timeout; small inventory for fast startup; low `Range` if not sensing. It also suggests disabling Specter/Meltdown mitigations for about 40% less CPU. **Don't do that.** |
| `running_with_docker` | essential | Official image `wizardrysteamworks/corrade` (the compose example spells it `wizardryandsteamworks/corrade`; check which exists); Alpine + .NET 9; config in `/etc/corrade` (`CorradeConfiguration.xml`, `NucleusConfiguration.xml`, `Log4Net.config`); ports 54377 Nucleus, 8080 HTTP, 1883 MQTT, 8085 TCP, 8086 UDP, 8088 WebSockets. The obvious way to run it in a sandbox. |
| `nucleus` | useful | The web admin UI on **`0.0.0.0:54377` by default**, also used for first-time setup and as the fallback when the XML config won't parse. "It is left up to the administrator to manage and secure access." Bind to localhost or firewall it. |
| `logos` | out of scope | Branding (not fetched). |

---

## Recommendation: what to convert next, and how

### Priority order

1. **Operational reference (single pages):** `status_codes` (as a page *and* a machine-readable TSV: code, name), `scripting_considerations`, `security_considerations`, `faq`, `running_with_docker`, `nucleus`, `performance_considerations`. These answer "how do I talk to it and keep it alive", which the 319 command pages don't.
2. **Notifications, all 71**, as structured pages whose metadata carries the field list, so an adapter can generate event schemas from them. First fetch the missing index pager pages (`notifications?ofs=25`, `?ofs=50`) for the structure and related-commands columns.
3. **Transport tutorials:** `command_tutorial`, `integrated_web-server`, `websockets_server`, `tcp_server`, `mqtt_server`, `notifications`, `answering_dialogs`, `making_sense_of_data`, `feedback_and_afterburn`. Then the remaining useful tutorials.
4. **Configuration**, as section pages (below), with a banner noting that the wiki tree is incomplete and partly stale. Fetch `configuration?ofs=…` first.
5. **Permissions** as one page; **sifts** as one page; **body types** as one page.
6. **Corrade RLV:** one synthesized page, after a short in-world probe (the version strings and the reply channel format).
7. **Projects:** don't convert. If wanted, keep a list page of the template names with their purpose and required permissions and notifications. The fetched HTML stays in `sources/` as an idiom reference.

### Page kinds and naming conventions

The collision problem is real. Against the 319 command filenames, these unconverted names collide: notifications `animation`, `conference`, `configuration`, `displayname`, `inventory`, `invite`, `login`, `logs`, `lure`, `notice`, `sit`, `softban`, `teleport`, `typing`; RLV `attach`, `detach`, `sit`, `version`; permissions `execute`, `inventory`, `mute`. Configuration keys also collide **among themselves** (`Enable`, `Port`, `Password`, `Path`, `Compression`, `IPAddress`, `Protocol`, `Update` each appear under several parents).

Proposal (it needs a matching edit to `meta/html-conventions.md` and `tools/validate_html.py`):

- **Commands stay as they are:** `corrade/html/<command>.html`, `kind: "command"`. They're the primary namespace and already published.
- **Every other kind always gets a `~kind` suffix**, even when there's no collision today. This is predictable, avoids renames when Corrade adds a command later, and reuses the existing `~kind` mechanism from the conventions:
  - `kind: "notification"` → `local~notification.html`, `animation~notification.html`. Metadata: `name` (`local`), `fields` (`[{name, desc}]`), `structure` (libomv EventArgs, from the index), `commands` (related commands, from the index), `radar_bound` (bool), `requires` (e.g. `"estate manager"`), `changelog`, `url`.
  - `kind: "configuration"`, one page per **top-level section**: `Servers~configuration.html`, `Groups~configuration.html`, `RLV~configuration.html`, `NotificationSettings~configuration.html`, `StartLocations~configuration.html`, plus `General~configuration.html` for the top-level scalars (`FirstName`, `Range`, `ScriptLanguage`, …). Each holds a table of full key paths (`Servers/HTTPServer/Prefixes/Prefix`), type, default and description. Metadata `keys: [{path, type, default, desc}]`. This avoids 67 near-empty pages and the internal collisions. If per-key pages are ever needed, name them by full path with `.` as separator: `Servers.HTTPServer.Enable~configuration.html`.
  - `kind: "permission"`: a single page, `permissions~guide.html`, with a table, rather than 16 one-sentence pages. If separate pages are wanted: `execute~permission.html`.
  - `kind: "sift"` and `kind: "body-type"`: one table page each (`sifts~guide.html`, `body_types~guide.html`), with per-item rows in metadata.
  - `kind: "rlv-behavior"`: avoid per-behavior pages; one `rlv~guide.html` (see above). If per-behavior pages are written later, use `attach~rlv.html` with `kind: "rlv-behavior"`, and never reuse the `rlv` or `rlva` project kinds, so Corrade's dialect can't be confused with ours.
  - `kind: "guide"` for tutorials and single pages: `<slug>~guide.html`, keeping the upstream slug (`scripting_considerations~guide.html`, `websockets_server~guide.html`, `status_codes~guide.html`). The suffix matters: the `notifications` tutorial would otherwise collide with a notification-index page, and a `configuration` guide with the command.
- Cross-links between kinds are plain relative links (`<a href="local~notification.html">`). Command pages already name related notifications in prose; a later pass can link them.
- Keep the American-spelling pass (via the converter) and the faithful-conversion rule. Don't fix upstream errors on conversion; collect them (the list in this file is a start) for a later errata pass.

## Setup, operations and security for a harness author (and: is Corrade suitable?)

### What the harness must get right

- **Run it locally and isolated.** Use the Docker image, with Nucleus, HTTP and WebSockets bound to localhost (all default to `0.0.0.0`). Nucleus can rewrite the whole configuration, so treat it as a root-equivalent control panel. Put Corrade's outbound traffic behind the firewall recipe from `security_considerations`, adapted to current LL address ranges (the page's list dates from 2007–2008; re-derive it).
- **Credentials:**
  - The SL account password sits in the config as an unsalted MD5. Use a dedicated bot account, flagged as a scripted agent on the Scripted Agent Status page.
  - Each request carries a *group password*, in the POST body, in the WebSockets URL path or in the MQTT topic. So the adapter, not the LLM, should hold it. The LLM should never see or echo the group password.
  - Configured groups are real SL groups; hidden groups need their UUID. Plan on a private test group that the bot belongs to (verify whether membership is required).
- **Permissions to grant the harness group:** `movement`, `interact`, `talk`, `inventory`, `grooming`, `notifications`, plus `economy`, `land` and `friendship` only when a test needs them. Never `system`, `execute` or `bridge`. Enable only the notifications the harness consumes, because each costs threads and CPU.
- **Privacy and policy:** set `MessageLogging` off; don't bind `logs`, `group`, `membership`, `coarse`, `tracker` or `avatars` unless a test needs them, since they collect other residents' data. Test only with our own accounts and objects, on a parcel we control. Keep chat and IM volume far below 5,000 per day.
- **Lifecycle:**
  - Corrade won't restart itself; use Docker's restart policy.
  - Fast restarts produce `presence` errors, and repeated logins earn a temporary `ban` throttle, so back off minutes, not seconds.
  - Re-bind every notification after each restart; watch `login`, `simconnect` and `caps` before issuing commands.
  - Startup with a big inventory is slow, so keep the bot's inventory small.
  - Config edits reload live.
- **Sequencing:** commands run concurrently with no ordering guarantee. The adapter must serialize: send, wait for the result, then send the next. Over HTTP the result is the response body, which makes this easy. The `command` notification and afterburn keys help with correlation.
- **Perception:** most object and avatar commands and notifications are radar-bound by `Range` (64 m by default). Object lookup by name scans everything and may pick the wrong prim, so the harness should address test objects by UUID, captured when they're rezzed or reported via `primitives`/`ownersay`.
- **Known gaps in what can be tested** (libomv): multiple attachments per point, temporary attachments (`llAttachToAvatarTemp`), Bento attachment points, skirts and some mesh baking, vehicle region crossings, and the autopilot-with-altitude bug. LSL tests in these areas need a real viewer.
- **TLS:** Corrade accepts certificates blindly, so don't rely on it for any HTTPS that matters.

### Candid take: what would trip me up as the LLM client

- **Encoding.** WAS format is `application/x-www-form-urlencoded`, but with `%20` not `+`, RFC 4180 CSV inside values, unordered keys, every value a string (`True`, `<0, 0, 0>`), and double-escaping traps (the FAQ's `%2520` advice). I would get this wrong intermittently if composing requests by hand. JSON mode helps (structured arrays), but it's global, still stringly-typed, and flattens maps into `[k, v, k, v]` lists. **Fix:** the adapter does all encoding and decoding; the LLM sees typed JSON.
- **Asynchrony.** Events arrive as pushes (HTTP POST to a URL I would have to host, or a socket stream), with no history and no replay, and they're lost on restart. An LLM works in request/response turns; it can't sit on a socket. **Fix:** the adapter keeps a persistent WebSockets connection, buffers events in a ring with sequence numbers, and exposes `poll_events(types, since)` and `wait_for(predicate, timeout)` tools. That's the single most important piece of harness engineering.
- **Ordering and "success".** No ordering guarantee; `success=True` with empty data is normal; failures come back as numeric codes. **Fix:** serialize in the adapter and map codes through `status_codes`.
- **Naming drift and doc errors.** Commands referenced in tutorials and single pages don't exist (`replytodialog` in `answering_dialogs`, `getstatus` in `status_codes`); config key names differ between pages (`EnableRLV` vs `RLV → Enable`); there are three config filenames; field descriptions are copy-pasted wrongly; the `notify` page contradicts itself about URL deduplication. **Fix:** generate the adapter's tool schemas from `corrade_qmin_model.json` and our converted metadata, then verify against the live bot. Don't trust prose alone.
- **Rate limits.** There's no documented Corrade-side request throttle on the HTTP server (the wiki config tree has no limits section, though one may exist in the real config). The real limits are SL's: IM and chat volume, the policy's 5,000 messages per day, login throttling and region resource limits. The adapter should impose its own pacing.
- **Permissions model.** Coarse, per group. Fine for a single-operator harness, and actually helpful: it gives a clean way to deny the LLM `system` and `execute` while allowing everything else it needs.
- **Opacity.** It's closed source, and RLV and other behaviors are underdocumented. Discrepancies can be probed in-world but not read from code. It's maintained (pages edited as recently as 2026-10), but the wiki's own JSON spec for LLMs (`qmin`) is the most structured artifact on offer.

### Verdict on suitability

Corrade is **suitable as the avatar back end for the LSL harness, conditional on a thin adapter** (MCP server) that owns credentials, encoding, sequencing and an event buffer. Raw Corrade is not something an LLM should drive directly. The adapter is a few hundred lines and mostly mechanical. The JSON scripting language, the localhost HTTP server for commands and the WebSockets stream for notifications fit together well. What Corrade *can't* do is stand in for a real viewer: the libomv appearance and attachment gaps, and its non-enforcing partial RLV, mean RLV and RLVa documentation testing, plus a slice of attachment-related LSL testing, will need a real viewer (or the stripped-down viewer alternative that `corrade/README.md` contemplates). A reasonable plan is Corrade for most LSL tests now, and the viewer-derived tool evaluated specifically for RLV/RLVa and attachment work.
