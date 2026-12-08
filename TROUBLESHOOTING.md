# Troubleshooting Guide

## 1. Download & Package Preparation Failures

- **archive.org: use the file link, not the item page**
  - `https://archive.org/details/<item>` is a web page and is rejected up front with that explanation. The file's own link is `https://archive.org/download/<item>/<file name>` - copy it from the item's **Download Options** list (right-click the file → Copy Link), which also percent-encodes spaces.
  - archive.org is a good durable host for `game_url` / the `Game_URL` secret: no quota page, no expiring token. An item that is restricted, still deriving, or removed answers with a 403 or an HTML page, and the step now says which one it got.
  - **A game inside a `.rar`/`.zip` on archive.org can be fetched as a member**, skipping the archive itself: open `https://archive.org/download/<item>/<archive file>/` (trailing slash) - it lists the members - and copy the member's own link, e.g. `…/<archive>.rar/Some%20Game%20%5B0100…000%5D%5Bv0%5D.nsp`. Use the base package (Title ID ending `000`) in `game_url` and the update (ending `800`) in `update_url`; pointing at the whole archive also works, since it is extracted.
  - **Access-restricted items cannot be built from directly.** If the item's metadata says `"access-restricted-item": "true"` (its files are `"private": "true"`, often `collection: ["loggedin"]`), archive.org serves them only to a signed-in browser; an anonymous download gets a 403 or the login page, and the step now says *"an archive.org login page: that item is access-restricted - its files are not public"*. Download it in your browser once, then upload the file to a public host (Google Drive, GoFile, Pixeldrain, or a new public archive.org item of your own) and use that URL.
- **`Direct download failed` (and a `curl: (22) … 403` / `404` in the brackets)**
  - The link is dead for the runner. Links of the form `…/dl.php?f=…&ts=…&sg=…`, `?expires=`, `?token=` are **signed and time-limited**: they are minted when you copy them and are often single-use or tied to your browser session, while the job starts minutes later from a different IP. Copying a fresh one is not enough - the runner waits for a machine before it downloads.
  - Fix: open the link in a browser once, upload the file you get to Google Drive (Anyone with the link → Viewer), GoFile, or Pixeldrain, and use **that** URL. Stable links are also the only ones worth putting in the `Game_URL` secret.
- **`Google Drive download failed` / `file directory is empty`**
  - Verify the Google Drive file or folder is shared as **"Anyone with the link -> Viewer"**.
  - If Google Drive throttles large public links (`Too many users have viewed or downloaded this file`), upload the file to a direct HTTPS host (such as Pixeldrain or GoFile direct link) or make a copy in your own Google Drive and share the copy.
- **`prod.keys is required for NSP/XCI/NSZ/XCZ packages`**
  - Confirm `Keys_URL` is configured under **Settings -> Secrets and variables -> Actions** (exact capitalization: `Keys_URL`) and points to a valid text `prod.keys` file containing `header_key` and current `key_area_key_application_*` entries.
- **`No .nsp/.xci/.nsz/.xcz/.nup package inside the game archive`** (the step now says what the archive actually held)
  - **One archive deeper**: the step extracts nested archives too, so a `zip` that contains a `rar` that contains the `.nsp` works. If it still fails, the message lists what it found.
  - **Multi-part download**: the step now prints every downloaded file with its size, so a name like `LuckyTower.part1.rar`, `.z01` or `.r00` shows up in the log and means the download was **part 1 of several**. Put every part in `game_url`, comma-separated (`https://.../part1.rar,https://.../part2.rar`), so they are extracted together.
  - **An HTML page instead of the file**: the message names the `.html` file when the link returned a web page (quota, expiry, or sign-in). Use a link that downloads the file directly.
  - **An extracted dump instead of a package**: the message names the `base/`, `romfs/` or `exefs/` folders it saw. This workflow takes `.nsp`/`.xci`/`.nsz`/`.xcz`/`.nup` packages, not dump folders.
- **`Could not uniquely identify the base game's 16-hex Title ID`**
  - Ensure `game_url` / `Game_URL` contains **one** base game package (Title ID ending in `000`). Put updates (`800`) in `update_url` and DLC in `dlc_url`.
  - For ticketless (standard-crypto) NSP/XCI dumps without `[0100...]` in the filename, ensure `header_key` is present in `prod.keys` so `tools/prepare_packages.py` can read the NCA header automatically.

---

## 2. Runner Disk Space on Huge Games (>20 GB)

- Choose **`separate (IPA without bundled RomFS; size varies)`** in `romfs_mode` when building multi-tens-of-gigabytes titles. Separate mode extracts `RomFS.img`, uploads it early, and avoids duplicating a second multi-GB copy inside the `.ipa` archive.
- Leave `shader_cache` set to `false` on very large games if disk space is tight so the intermediate CAS shader database is not duplicated at the end of the build.

---

## 3. Choosing Between NX2Apple, Standard, and Compat Workflows

- **Modern devices (iPhone 15 Pro / 16 / 17, M1/M2/M3/M4 iPads on iOS/iPadOS 26+)**:
  - Start with **`NxNative - NX2Apple IPA Builder`**.
  - If a newly updated upstream game regresses under a fork patch, test **`NxNative - Standard IPA Builder`** (`seedds/nxnative`) to isolate fork vs. upstream behavior.
- **Older devices or iOS/iPadOS 16.1 / 17.0 (2020 iPad Pro A12Z, iPhone 15 non-Pro or older, M1/M2 iPads on iPadOS 16/17)**:
  - Use **`NxNative - Compat (iOS 16/17 & Metal 3) IPA Builder`**.
  - Pick `minimum_ios = 16.1` (or `17.0`) and `legacy_target = m2` for A12Z / M1 / M2 / A15 / A16 devices, or `legacy_target = a10x` for older GPUs requiring conservative resource checks.
  - If the legacy GPU resource audit fails (`legacy GPU resource audit failed`), the game uses GPU features (such as unsupported texture atomics) that cannot run safely on the Classic Metal 3 renderer; download the `NxNative-Build-Logs` artifact (`*-audit.json`) for exact shader details.

---

## 4. Separate RomFS Installation Steps

When `romfs_mode` is set to `separate`:
1. Download both the `.ipa` and the `NxNative-RomFS-<TitleID>` artifact (or temporary GoFile `RomFS.img` link) from **the same workflow run**.
2. Sign and install the `.ipa` on your iPhone/iPad.
3. Rename `RomFS.img` to lowercase **`romfs.img`** and copy it into the installed app's `Documents` folder (via Finder / Apple Devices File Sharing or the iOS Files app under **On My iPhone / iPad -> \<Game Name\>**).

---

## 5. Built with `skip_launcher` and I Cannot Reach the Settings

- The app goes straight into the game on purpose: the build carries `DM_LAUNCHER=0`. Nothing is lost.
- Tap the in-game gear (`...`): Console mode (Docked / Handheld), Rotation, Rumble, Frame-rate counter, Touch feedback and the custom viewport are all there and apply live.
- Anything else (frame rate, render scale, TV resolution, language, upscaling, HDR, LAN play) is read when the game boots. Put the switch in `Documents/env.txt` in the app's folder (Files app), e.g. `DM_FPS_TARGET=30`, then fully close and reopen the app.
- Want the launcher back? Put `DM_LAUNCHER=1` in `Documents/env.txt` - no rebuild needed.
- If the build was dispatched with `launcher_toggle`, the gear menu has **Skip the start screen next time**: tap it to switch the start screen on or off, then restart the app. It also works the other way round - a build without `skip_launcher` can be made to go straight in from that row.
- If the build was dispatched with `pad_swap`, the gear menu has **Swap A/B and X/Y**: turn it on when the pad's own letters should win over the Switch positions (an Xbox pad's A is the bottom button, the Switch's B). It takes effect on the next button press and is saved to `Documents/env.txt` for the next launch.

---

## 5b. Mods Do Not Show Up

- **Only RomFS mods work on iOS.** A `romfs` folder of files (textures, models, music, text) is fine; an `exefs/subsdk<N>` code plugin, or an IPS patch of the game's code, is refused by the host - `mod code plugins are not supported on iOS (signed code pages)`. Most "60 fps" and "no dynamic resolution" mods are of that second kind.
- **Baked in with `mods_url`:** check the build summary - it lists each mod folder that was installed under `dm/mods`, and any code plugin it had to leave out. If the zip had no folder with a `romfs` beside it, the step says so and the IPA goes out without mods.
- **Dropped in by hand:** the folder must be `Documents/mods/<Mod>/romfs/...` and `Documents/env.txt` must say `DM_ROMFS_OVERLAY=mods/<Mod>/romfs`. Close the app fully (swipe it away) and reopen - the overlay is read at launch.
- **Both routes at once:** a `DM_ROMFS_OVERLAY` line in `Documents/env.txt` replaces the baked-in list, so the baked `dm/mods` folders stop being read. List them in the same line if you need both, colon-separated, first one wins.
- **A mod that changes the game's title screen or menus only** can look like it did nothing - check something visible first, such as a texture or a music track.

## 5c. The Run Stops at "Verify toolchain and shader tools" (Compat)

- **Symptom:** the Compat run goes red on **Verify toolchain and shader tools**, a couple of minutes in, before the game is downloaded. The failed job's annotation reads `Shader tool check failed: Traceback (most recent call last):`, and nothing about the game appears anywhere in the run.
- **Cause (fixed):** the Compat track builds against the fork's exported *Classic* engine commit, and that tree's `dm/gfx/tools/tool_lock.py` defines `tools_now()` with no parameters, while the newer trees take `tools_now(check_metal=True)`. The check passed `check_metal=True` regardless, so the probe died with `TypeError: tools_now() got an unexpected keyword argument 'check_metal'` before it compared a single digest. `tools/ci_helpers.py` now asks the tree which signature it has (`shader_tool_lock`) and compares only the keys the tree and `dmsh_chain.lock` share, so the same check runs on all three tracks.
- **What to do:** re-dispatch on a workflow revision that includes this fix - no input needs changing.
- **If it still fails:** the new message names the tool and both digests, for example `shader tool 'dmsh_xlate.dll' mismatch: lock=…, actual=…`. That is a real mismatch between the pinned engine tree and its lock, not a runner problem - report it with that line.
- **A translator that cannot run is advisory too** (`the translator does not run (...)`): upstream's own `check_tools` skips its lock entry in that case, and the meaningful check - the digest the translator embeds against the in-repo C# source - still applies whenever it does run.
- **`spirv-cross` differences are advisory now.** It is installed from Homebrew, so any Homebrew bump changes its digest; a mismatch is printed in the summary as an advisory instead of failing the run. The translator and its source digest stay fatal.

## 6. LAN Play: the Other Player Never Shows Up

- Check both devices run the **NX2Apple** or **Standard** build: the **Compat** track has no networking at all.
- Turn **LAN play** on in both apps and allow the local network prompt (Settings -> Privacy -> Local Network).
- Same Wi-Fi, and no client isolation / guest network on the router. Discovery is Wi-Fi only.
- Still missing? Type the other device's IPv4 address under **Players on this network** (`DM_LAN_PEERS`), or pass `lan_peers` when dispatching. Each address must be on a subnet the device is directly connected to.
- Over the internet: both devices in the same mesh VPN, with addresses in the same range.
- If the build summary says *LAN play: requested but not baked in*, that engine pin has no `--env-file` switch and the setting has to be turned on inside the app.

---

## 7. Upstream Tracking Candidate PR Failures

If a daily `upstream/<track>-<slot>` PR fails **Preflight (L0)**:
- Inspect the `Validate candidate with L0 preflight` step log.
- If `LNPANDY/NX2Apple` refactored `DmGamepad.m` or `GameMenu.swift` around a Touch Controls Editor hunk, run locally:
  ```bash
  python3 tools/apply_touch_editor.py --engine-dir /path/to/synced/engine --variant nx2apple --check
  ```
  refresh `patches/nx2apple-touch-editor/touch-controls-editor.patch`, and re-run `python3 tools/preflight.py`.

If the **Compat** track reports that a compat host patch no longer applies (`compat-modern.patch`, `compat-classic.patch` or `compat-legacy-inc.patch`), the upstream fork changed `DmGamepad.m`, `DmGamepad_legacy.inc`, `DmGameMenu.h` or `GameMenu.swift` around an editor anchor:
  ```bash
  python3 tools/apply_touch_editor.py --engine-dir /path/to/compat-repo --variant auto --check
  ```
  apply it to a scratch copy of the tree, refresh the matching patch under `patches/compat-touch-editor/`, then re-run `python3 tools/preflight.py`. `--variant auto` prints which variant it picked (`compat` or `compat-classic`), so check the log before editing patches.

If the **`Open or update candidate pull request`** step fails instead, the annotation says which part failed, and there are two distinct causes:

- **`refusing to allow a GitHub App to create or update workflow ... without workflows permission`** — a candidate pin also rewrites the engine `ref:` inside `.github/workflows/*.yml`, and GitHub never lets the built-in `GITHUB_TOKEN` push that, no matter what `permissions:` grants. Create a classic personal access token with the `repo` and `workflow` scopes (or a fine-grained token with *Contents*, *Pull requests* and *Workflows* set to read+write) and save it as the repository secret **`UPSTREAM_TRACK_TOKEN`**. The tracking job then checks out, pushes and opens the PR with it; without the secret it now stops before the push and says so, instead of failing with GitHub's rejection.
- **`GitHub Actions is not permitted to create or approve pull requests`** — the pin is pushed but the PR is not opened. Either enable *Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests*, or use `UPSTREAM_TRACK_TOKEN` as above (a token that belongs to a person is not subject to that switch). The step prints a `compare/main...<branch>?expand=1` link either way.

---

## 8. The Job Never Starts (`not acquired by Runner of type hosted`)

- **Symptom:** the run goes red in about 15 minutes with **no steps at all** in the job, and the annotation reads `The job was not acquired by Runner of type hosted even after multiple attempts`. Every earlier step list is empty because the job never reached a machine.
- **What it means:** GitHub could not hand out a hosted runner that matches the workflow's label - here `runs-on: xcode-27` - within its acquisition window. It is infrastructure, not the build: nothing in this workflow ran, so no input, engine pin or game file is involved.
- **What to do:** press **Re-run jobs** on the run page. A fresh request usually lands on a runner in seconds; when it does, the job starts with the "Select Xcode 27.2 toolchain" step.
- **If it keeps happening:** check [githubstatus.com](https://www.githubstatus.com) for Actions or macOS availability, and try again later - the Xcode image pool is the narrowest of GitHub's hosted images. Changing `runs-on` is not a free swap: the build's shader tool lock was made with that image's Metal compiler (see 5c), so a different image can change what the build produces.
- **A real step failure looks different:** the job starts, steps run, one step goes red and its annotation names the cause (for example 5c or section 1). If the step list is empty, it was acquisition.
