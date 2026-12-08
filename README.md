# NxNative Pocket Builder v2

Build unsigned iOS/iPadOS `.ipa` files for Nintendo Switch games directly from your phone or browser using GitHub Actions (`xcode-27`, Xcode 27.2) — no Mac required.

Pocket Builder v2 separates the 3 upstream NxNative engine tracks into clean, modular, automatically syncable workflows, with zero whole-file SHA-256 source locks blocking daily upstream updates.

---

## Which Workflow Should I Run?

Open the **Actions** tab and pick the workflow matching your device and goal:

| Workflow | Upstream Track | Target Devices & OS | Key Highlights |
| --- | --- | --- | --- |
| **NxNative - NX2Apple IPA Builder** (`nx2apple-ipa-builder.yml`) | `LNPANDY/NX2Apple@main` | iPhone 15 Pro / Pro Max, iPhone 16 / 17 series, M-series iPads (iOS/iPadOS 26+, Metal 4) | **Recommended default** for modern devices. Includes fork patch queue + optional **Touch Controls Layout Editor** (`controls_editor: true` by default). |
| **NxNative - Standard IPA Builder** (`nxnative-standard-ipa-builder.yml`) | `seedds/nxnative@main` | iPhone 15 Pro+ / M-series iPads (iOS/iPadOS 26+, Metal 4) | Pure upstream `seedds/nxnative` reference engine without fork patch queue, for A/B testing against upstream behavior. |
| **NxNative - Compat (iOS 16/17 & Metal 3) IPA Builder** (`nxnative-compat-ipa-builder.yml`) | `widmonstertony/nxnative@ios16-ios17-compat` | 2020 iPad Pro (A12Z), M1/M2 iPads on iPadOS 16.1 / 17.0, iPhone 15 or older (Classic Metal 3 + BC fallback), plus iOS 26 Metal 4 | Coherent classic engine/shader-translator export (`minimum_ios`: `16.1` or `17.0`; `legacy_target`: `m2` or `a10x`) with 100% English host UI, plus the same optional **Touch Controls Layout Editor** (`controls_editor: true` by default) on *both* renderer modes. |

---

## One-Time Secret Setup

Go to **Settings -> Secrets and variables -> Actions -> New repository secret**:

| Secret Name | Required? | Description |
| --- | --- | --- |
| `Keys_URL` | Required for `.nsp`/`.xci`/`.nsz`/`.xcz` | Google Drive file link, Drive file ID, or direct HTTPS URL to your `prod.keys` file. *(Not needed for Switch 2 `.nup` packages.)* |
| `Game_URL` | Optional default | Default base game link (`.nsp`, `.xci`, `.nsz`, `.xcz`, `.nup`, or `.rar`/`.zip`/`.7z` archive) when `game_url` is left blank in the dispatch popup. |
| `Update_URL` | Optional | Default update package link when `update_url` is left blank. |
| `DLC_URL` | Optional | Default DLC link (supports comma/newline-separated links or a Google Drive folder link). |
| `UPSTREAM_TRACK_TOKEN` | Optional | Only for **Track Upstream Engines**. A classic personal access token with the `repo` and `workflow` scopes (or a fine-grained one with *Contents*, *Pull requests* and *Workflows* read+write). The tracking job's candidate pin edits the engine `ref:` in `.github/workflows/`, which GitHub refuses to accept from the built-in `GITHUB_TOKEN`; with this secret the candidate branch is pushed and its PR opened with the token instead. See TROUBLESHOOTING §7. |

Optional repository variable (**Settings -> Secrets and variables -> Actions -> Variables**):
- Set `GOFILE_UPLOAD` = `false` to skip the temporary (~5 hour) GoFile download mirror and publish only the 1-day GitHub Actions artifact.
- Set `PYTHON_DOWNLOAD_CACHE` = `false` to disable caching public pip HTTP downloads across runs.

> **Privacy Warning:** In a public repository, GitHub Actions build logs, opted-in caches, and artifacts can be accessed by others, and GoFile links are public until their ~5-hour folder expiry. Keep your repository **Private** (or use private secrets and `GOFILE_UPLOAD=false`) when building personal game dumps. Never commit `prod.keys`, certificates, or game packages to Git.

---

## Running a Build from Your Phone

1. Open **Actions** and select one of the 3 builder workflows above.
2. Tap **Run workflow**:
   - **build_mode**:
     - `Build IPA (Default)` — Compiles shaders and builds the unsigned `.ipa`.
     - `Survey Only (Fast 2-min compatibility check)` — Runs a fast ~2-minute compatibility survey and prints the report in the workflow summary before spending time on shader compilation.
   - **romfs_mode**:
     - `bundle (Full all-in-one IPA - Default)` — Packs `RomFS` directly inside the `.ipa`.
     - `separate (IPA without bundled RomFS; size varies)` — Uploads `RomFS.img` early (artifact + optional GoFile mirror) and builds a small `.ipa` without embedded game assets. After sideloading the `.ipa`, rename `RomFS.img` to `romfs.img` inside the app's `Documents` folder.
   - **game_url / update_url / dlc_url**: Paste Google Drive file/folder links or direct HTTPS URLs (or leave blank to use `Game_URL` / `Update_URL` / `DLC_URL` secrets).
   - **lan_play / lan_peers** (NX2Apple & Standard only): bake local-wireless multiplayer into the app, optionally with the other players' IPv4 addresses. See [docs/MULTIPLAYER.md](docs/MULTIPLAYER.md).
   - **skip_launcher** (NX2Apple & Standard only): start straight into the game, with no settings screen first (see below).
   - **launcher_toggle** (NX2Apple & Standard only): add **Skip the start screen next time** to the in-game gear menu, so the choice needs no computer at all.
   - **pad_swap** (NX2Apple & Standard only): add **Swap A/B and X/Y** to the in-game gear menu, for pads whose face buttons are named the Xbox way (see below).
   - **mods_url** (NX2Apple & Standard only, optional): HTTPS link to a mod `.zip`. Its RomFS folders are baked into the IPA and switched on at launch - see [Mods](#mods).
3. When the run finishes, open the run summary to download your `.ipa` (via the ~5-hour GoFile link or 1-day GitHub Actions artifact) and sign/install it with Feather, SideStore, AltStore, or Sideloadly.

---

## Using the Touch Controls Layout Editor (NX2Apple & Compat Workflows)

Available in **NX2Apple IPA Builder** (`controls_editor`, on by default) and **Compat (iOS 16/17 & Metal 3) IPA Builder** (`controls_editor`, on by default — the Metal 3 `16.1`/`17.0` and Metal 4 `26.0` modes both carry it).

1. Launch your installed game on iPhone or iPad.
2. Tap the **Menu (`...`)** button and choose **Edit Touch Layout**.
3. Drag any control to reposition it, set **Size** from `40%` to `400%` (per control or for everything), fade controls down to `15%` opacity, toggle **Split ABXY**, or add up to **12** custom macro buttons (each with its own 16-button picker, `Hold` / `Toggle` / `Turbo` mode, label and size).
4. Your layout is saved as soon as you leave the editor and is restored on the next launch. Tap a value to reset it to `100%`, or use **Reset** / **Cancel** / **Done** in the compact bar.

---

## Starting straight into the game

Tick **`skip_launcher`** when dispatching and the app goes into the game at once: the build bakes `DM_LAUNCHER=0` into its bundled `dm/env.txt`, which the host reads before anything else. Saved settings still apply, and nothing is lost — the settings simply live in two other places:

| Where | What it holds |
| --- | --- |
| **In-game gear menu** (`...` button) | Everything the engine can change while a game runs: **Console mode (Docked / Handheld)**, Rotation, Rumble, Frame-rate counter, Touch feedback, and the custom viewport (size, position) |
| **`Documents/env.txt`** | Any other switch, e.g. `DM_FPS_TARGET=30`, `DM_RENDER_SCALE=0.8`, `DM_NETWORK=off` - see [the full table](https://github.com/seedds/nxnative/blob/main/docs/settings.md#settings-in-a-file) |

Settings that are read once when the game boots (frame rate, render scale, TV resolution, language, upscaling, HDR, LAN play) are the launcher's, so with the launcher skipped they come from the saved choices or from `env.txt`. To get the launcher back, untick `skip_launcher` and rebuild, or put `DM_LAUNCHER=1` in `Documents/env.txt`.

### Switching per launch, without rebuilding

`Documents/env.txt` wins over the file baked into the app, so **one build covers both habits**:

| Want | Put this line in `Documents/env.txt` |
| --- | --- |
| Straight into the game | `DM_LAUNCHER=0` |
| Settings screen first | `DM_LAUNCHER=1` |

Then fully close the app (swipe it away in the app switcher) and open it again - the choice is read at launch. The app's folder is visible in the Files app (**On My iPhone/iPad -> the app's name -> `env.txt`**, create it if it is not there), so switching costs a few taps and no rebuild. The baked `skip_launcher` value only decides what happens when that file says nothing.

Dispatch with **`launcher_toggle`** and that file becomes unnecessary: the in-game gear menu gets a **Skip the start screen next time** row that writes the same line for you, and it is reachable whether or not the start screen appeared. The row shows `On` or `Off` and says when the change takes effect (the next launch).

### A/B and X/Y on a physical controller

The Switch's face buttons are right **A**, bottom **B**, top **X**, left **Y**, and a physical pad is read by those positions: on an Xbox pad the bottom button sends **B**, the right one **A**. That is the Switch layout under your thumb, but a player reading the letters on the pad expects the other way round.

Dispatch with **`pad_swap`** and the gear menu gets **Swap A/B and X/Y**:

| Row | What the pad sends |
| --- | --- |
| `Off` (default) | Switch positions - the bottom button is **B**, the right one **A** |
| `On` | The letters on the pad - **A** sends **A**, **B** sends **B** |

It applies to the very next button press, no restart, and it is written to `Documents/env.txt` as `DM_PAD_SWAP_ABXY=1` so the next launch starts the same way (put `DM_PAD_SWAP_ABXY=0` there to switch it back without the app). Switch Pro Controllers and Joy-Cons are read by their printed labels already and are never swapped. The NX2Apple build also honours the Mac host's full `DM_PAD_MAP` (e.g. `A=B,B=A,X=Y,Y=X`) if you want to move other buttons too.

---

## Mods

Two kinds of mod exist for Switch games, and only one of them can work on iOS:

| Kind | What it is | On iOS |
| --- | --- | --- |
| **RomFS mod** | files that replace or add content under the game's `romfs` - textures, models, music, text, data files, patch files | **Works.** The engine reads these folders before the game's own RomFS (`DM_ROMFS_OVERLAY`) |
| **Code mod** | an Atmosphère `exefs/subsdk<N>` plugin, or an IPS patch of the game's code - most "60 fps", "no dynamic resolution" and cheat-style mods | **Not possible on iOS.** The host refuses them (`mod code plugins are not supported on iOS (signed code pages)`); they load on the Mac host only |

Cheats are a separate feature from mods, and are not what this builder's mod support covers.

### Baked in at build time (`mods_url`)

Put a link to the mod's `.zip` in **`mods_url`** and dispatch. The workflow downloads it, finds every folder that has a `romfs` beside it, and appends it to the app inside the IPA as `dm/mods/<mod name>/romfs/...`; the engine then reads those folders at launch (a path you set yourself in `Documents/env.txt` still wins). Comma-separate several links to install several mods - they are read in the order the folders are named, so rename them (`01 - …`, `02 - …`) when order matters.

The zip layout that works out of the box is either:

```
MyMod/romfs/...            one mod per zip (the folder name becomes the mod's name)
romfs/...                  a zip whose top level is the romfs itself (the zip's file name is used)
```

Anything else in the zip is ignored - including `exefs/`, which cannot work on iOS. The build summary says what went in, and if nothing usable was found the step fails loudly while the mod-less IPA is still published.

### Or drop a mod into the app yourself (no rebuild)

The same thing by hand, on the already-installed app:

1. In the Files app, open **On My iPhone/iPad -> the app's name** and create `mods/<Mod name>/romfs/...`, copying the mod's `romfs` contents into it.
2. Add this line to `Documents/env.txt` (create the file if needed):

```
DM_ROMFS_OVERLAY=mods/<Mod name>/romfs
```

3. Fully close the app and open it again. Several mods: colon-separate the folders, first one wins. DLC-side mods use `DM_AOC_OVERLAY_<n>` instead.

Paths there are relative to the app's `Documents` folder, because that is where the app starts. A `DM_ROMFS_OVERLAY` you set yourself overrides the baked-in one, so keep the `dm/mods` folders in mind if you mix both routes.

## Multiplayer

- **Same device**: several controllers at once (local co-op, split screen) in every workflow.
- **LAN play / local wireless**: games' local-wireless modes over your Wi-Fi, up to 8 players, in the **NX2Apple** and **Standard** builds. Turn on **LAN play** in the app, or pass `lan_play: true` (plus optional `lan_peers`) when dispatching. Peers are found over Wi-Fi or by IPv4 address, and the protocol interoperates with Switches running `ldn_mitm`.
- **Over the internet**: put the devices on the same mesh VPN (Tailscale, ZeroTier) and they behave like one network - no code changes needed.
- **Not available**: Nintendo's own online service, and any networking in the **Compat** track, whose engine fork has no `ldn` or socket service.

Full details, step by step: [docs/MULTIPLAYER.md](docs/MULTIPLAYER.md).

---

## Upstream Engine Tracking & Governance

All pinned upstream commits live in [`manifests/engines.json`](manifests/engines.json) and are enforced by [`tools/preflight.py`](tools/preflight.py):

- **Linux L0 Preflight (`preflight.yml`)**: Runs in seconds on every push and PR — zero macOS runner cost — validating manifest/workflow SHA parity, pinned action SHAs, secret hygiene, English-only host/workflow strings, and Python syntax.
- **Daily Upstream Tracker (`track-upstreams.yml`)**: Checks `LNPANDY/NX2Apple@main`, `seedds/nxnative@main`, and `widmonstertony/nxnative@ios16-ios17-compat` daily (or on manual dispatch), verifies clean patch application (`tools/apply_touch_editor.py --check` + `tools/apply_pocket_upgrades.py`), and opens a **candidate pull request** (`upstream/<track>-<slot>`) for human review. Candidate PRs are never auto-merged.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/MIGRATION.md`](docs/MIGRATION.md), and [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) for deeper technical details.
