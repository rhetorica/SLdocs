# RLV vs RLVa comparisons

`cross-rlv/html/` holds one page per command whose RLV (Marine Kelley's viewer, with CoolVL notes) and RLVa (Firestorm) versions differ significantly, plus general pages for differences that cut across commands. These pages are the only place the differences are described.

- `comparison.tsv` is the source of truth for verdicts: one row per comparison (`rlv`, `rlva`, `verdict`, `cross`).
- `tools/rlv/add_comparison.py` writes the short "Comparison with RLV/RLVa" section at the bottom of every `rlv/html` and `rlva/html` page from the TSV. If either codebase changes, update the affected cross page and TSV row, then re-run the script. Never edit those sections by hand.

## Verdicts (213 rows)

| Verdict | Meaning | Rows |
|---|---|---|
| same | no scripter-visible difference | 17 |
| minor | only edge cases unlikely to matter | 53 |
| different | a difference a scripter could trip over; has a cross page | 94 |
| rlv-only | RLVa lacks the command | 18 |
| rlva-only | RLV lacks the command | 31 |

## General pages

- [reply-channels](html/reply-channels.html): negative reply channels work in RLV but are refused by RLVa. This affects every query command and `@notify`.

## Command pages (72)

[acceptpermission](html/acceptpermission.html), [addoutfit](html/addoutfit.html), [allowidle](html/allowidle.html), [attach](html/attach.html), [attachthis](html/attachthis.html), [camavdist](html/camavdist.html), [camdistmax](html/camdistmax.html), [camdrawmin](html/camdrawmin.html), [camtextures](html/camtextures.html), [camzoommax](html/camzoommax.html), [camzoommin](html/camzoommin.html), [detach](html/detach.html), [detachall](html/detachall.html), [detachallthis](html/detachallthis.html), [detachallthis_except](html/detachallthis_except.html), [detachthis](html/detachthis.html), [detachthis_except](html/detachthis_except.html), [edit](html/edit.html), [emote](html/emote.html), [fartouch](html/fartouch.html), [findfolder](html/findfolder.html), [findfolders](html/findfolders.html), [fly](html/fly.html), [getcam_avdistmax](html/getcam_avdistmax.html), [getcam_avdistmin](html/getcam_avdistmin.html), [getcam_fovmax](html/getcam_fovmax.html), [getcam_fovmin](html/getcam_fovmin.html), [getcam_textures](html/getcam_textures.html), [getcam_zoom](html/getcam_zoom.html), [getcam_zoommax](html/getcam_zoommax.html), [getcam_zoommin](html/getcam_zoommin.html), [getcommand](html/getcommand.html), [getdebug_](html/getdebug_.html), [getenv_](html/getenv_.html), [notify](html/notify.html), [permissive](html/permissive.html), [recvchat](html/recvchat.html), [recvchatfrom](html/recvchatfrom.html), [recvemotefrom](html/recvemotefrom.html), [recvim](html/recvim.html), [recvimfrom](html/recvimfrom.html), [redirchat](html/redirchat.html), [rediremote](html/rediremote.html), [rez](html/rez.html), [sendchannel_except](html/sendchannel_except.html), [sendim](html/sendim.html), [sendimto](html/sendimto.html), [setcam_avdistmax](html/setcam_avdistmax.html), [setcam_textures](html/setcam_textures.html), [setenv](html/setenv.html), [setenv_](html/setenv_.html), [setgroup](html/setgroup.html), [setsphere](html/setsphere.html), [setsphere_valuemin](html/setsphere_valuemin.html), [showloc](html/showloc.html), [shownames](html/shownames.html), [shownametags](html/shownametags.html), [sit](html/sit.html), [sittp](html/sittp.html), [standtp](html/standtp.html), [startim](html/startim.html), [touchattach](html/touchattach.html), [touchfar](html/touchfar.html), [touchme](html/touchme.html), [tplm](html/tplm.html), [tploc](html/tploc.html), [tplocal](html/tplocal.html), [tpto](html/tpto.html), [unsit](html/unsit.html), [version](html/version.html), [versionnew](html/versionnew.html), [versionnum](html/versionnum.html)

Several cross pages cover a family: `attach` (path-based attach commands and their `addoutfit` aliases), `attachthis` (worn-item attach commands), `camdrawmin` (all `camdraw*`, mapped to RLVa's `setsphere_*`), `setsphere` (the whole sphere family) and the `getcam_zoom*` pages (mapped to RLVa's `getcam_fov*`).
