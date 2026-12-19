# HDRDeck

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin for per-game HDR and graphics mods on the Steam Deck and other SteamOS handhelds, run from the Quick Access Menu.

It currently does one thing: it installs **ReShade with full add-on support** and the matching **[RenoDX](https://github.com/clshortfuse/renodx)** HDR mod per game. Games are detected automatically, and each game is matched to its RenoDX mod automatically. More mod types can be added later.

It's modelled on [RHI (ReShade HDR Installer)](https://github.com/RankFTW/RHI) for Windows, adapted for Proton.

> **Single-player only.** ReShade with add-on support can be blocked by anti-cheat or get you banned in online games. The plugin warns you when it detects Easy Anti-Cheat or BattlEye.

## What it does

| Step | How |
|---|---|
| Finds your games | Reads every Steam library (internal storage and SD card) from `libraryfolders.vdf` and `appmanifest_*.acf`. Proton, Steam runtimes and redistributables are skipped. Native Linux builds (no `.exe`) are hidden by default. |
| Finds the right folder | Looks for the real game `.exe`: Unreal `…/Binaries/Win64/*-Shipping.exe`, Unity's `UnityPlayer.dll` folder, and otherwise the best-scoring executable (launchers, crash handlers and redistributables are ignored). |
| Detects bitness and graphics API | Reads the PE header and import table (including delay-loaded DLLs) and picks ReShade's DLL name the way RHI does: `dxgi.dll` for DX10/11/12, `d3d9.dll`, `d3d8.dll`, or `opengl32.dll`. |
| Matches the RenoDX mod | Parses the official [RenoDX wiki mod list](https://github.com/clshortfuse/renodx/wiki/Mods). Matching is by exact name, by name variants (`Resident Evil 2 (Remake)` matches `Resident Evil 2`), and by edition suffixes (`… GOTY Edition`). Sequels never match (`Hades II` ≠ `Hades`). Without a dedicated mod it falls back to the generic **Unreal Engine Extended**, **Unity** or **Source** mod. |
| Uses RHI's fixes (optional) | Reads RHI's public `manifest.json` for name mappings, install-folder, API, bitness and DLL-name overrides, snapshot URLs, `[renodx]` ini settings and pinned ReShade versions. |
| Installs ReShade | Downloads `ReShade_Setup_<latest>_Addon.exe` from reshade.me (version from the download page, or GitHub tags as a fallback). The installer is just an EXE with a ZIP appended, so `ReShade64.dll` / `ReShade32.dll` are extracted directly and cached. It copies the DLL under the right name and writes a minimal `ReShade.ini` with RHI's defaults (no tutorial; Generic Depth and Effect Runtime Sync turned off). It never overwrites ini values you already set. |
| Installs RenoDX | Downloads the `.addon64` / `.addon32` that matches the game's bitness and places it next to ReShade. |
| Sets launch options | Adds `WINEDLLOVERRIDES="dxgi=n,b" %command%` (or `d3d9`, …) to the game's Steam launch options so Proton loads ReShade. Your existing options are kept, and only the plugin's own entry is removed on uninstall. Optionally adds `DXVK_HDR=1`. |
| Uninstalls cleanly | Every file is tracked. If a file was already there (for example another mod's `dxgi.dll`), it is moved to a backup and restored on uninstall. |

## Install

1. Install [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) and turn on **Developer mode** in Decky's settings.
2. Decky → Settings → Developer → **Install Plugin from URL**, and enter:

   ```
   https://github.com/prtyslth/decky-hdrdeck/releases/latest/download/decky-hdrdeck.zip
   ```

To update, do the same again: the URL always points to the newest build. Decky remembers the last URL, and your settings and per-game installs are kept.

Every push to `main` builds, tests and publishes a new release automatically (`.github/workflows/build.yml`). The URL only works while the repository is public; Decky cannot sign in to GitHub. Without that, download `decky-hdrdeck.zip` from a release (or build it, see below) and use **Install Plugin from ZIP** instead.

## Use

1. Open the Quick Access Menu (`…` button) → **HDRDeck**.
2. Pick a game. A game that's running is selected automatically. ★ means a dedicated RenoDX mod, ☆ a generic engine mod, ● already installed.
3. Press **Install ReShade + RenoDX**, then start the game.
4. Open the overlay with the **Home** key. Bind Home to a back button in the game's Steam Input layout (Keyboard → Home). RenoDX's settings are in the *Add-ons* tab.

On a Steam Deck OLED, or an external HDR display with HDR turned on in Steam's display settings, enable **Enable HDR output (DXVK_HDR=1)** before installing. That lets the game and RenoDX output HDR.

### When automation isn't enough

The **Advanced options** toggle lets you:

- pick a different RenoDX mod (any wiki mod, a generic engine mod, or none),
- force the ReShade DLL name (`dxgi.dll`, `d3d11.dll`, `d3d12.dll`, `d3d9.dll`, …),
- choose a different install folder from the executables that were found,
- install an `.addon64`/`.addon32` you downloaded yourself. This is for mods that are only on Nexus or Discord: download the file to `~/Downloads` and use **Install addon from file…**.

If reshade.me can't be reached, put `ReShade_Setup_X.Y.Z_Addon.exe` into `~/Downloads`. The plugin uses it automatically.

## Limitations

- **Vulkan-only games:** ReShade hooks Vulkan through a Windows layer that Proton doesn't load, so these games are flagged as unsupported.
- **Unreal Engine 3:** the generic Unreal RenoDX mod needs UE4/5, so UE3 games only get ReShade.
- **Engine.ini tweaks** that the wiki suggests for some Unreal games aren't applied automatically. The wiki notes are shown in the plugin.
- Only **Steam** games are detected. Heroic and Lutris aren't supported yet.
- A game update can delete or replace the installed files. The plugin shows when files are missing, and **Update** puts them back.

## Develop

```bash
pnpm install
pnpm build                               # frontend → dist/index.js
python3 -m unittest discover -s tests    # backend tests (no network needed)
scripts/package.sh                       # build + test + out/decky-hdrdeck.zip
```

Layout:

- `main.py`: Decky backend entry point (the `Plugin` class called from the frontend)
- `py_modules/hdrdeck/`: `steam` (libraries), `gameinfo` + `pe` (exe, engine, API, bitness), `reshade` (download/extract), `renodx` (wiki parser, matching, RHI overrides), `installer`, `launchopts`, `ini`, `net`
- `src/`: React UI (`index.tsx` for the QAM panel, `GameDetail.tsx` for per-game actions, `launchOptions.ts` for Steam launch options via `SteamClient`)
- `tests/`: unit and end-to-end tests with synthetic PE files, a fake Steam library and a fake HTTP layer. `tests/fixtures/wiki-Mods.md` is a trimmed copy of the real wiki page. To check the parser against the live page, set `RDX_FULL_WIKI=/path/to/Mods.md`.

Files on the Deck:

- `~/homebrew/settings/decky-hdrdeck/settings.json`: settings and per-game choices
- `~/homebrew/settings/decky-hdrdeck/installs.json`: what was installed where
- `~/homebrew/data/decky-hdrdeck/`: ReShade cache, mod list cache, backups

## Credits

- [ReShade](https://reshade.me) by crosire
- [RenoDX](https://github.com/clshortfuse/renodx) by clshortfuse and the mod authors listed on the wiki
- [RHI](https://github.com/RankFTW/RHI) by RankFTW. This plugin borrows its approach and can use its public game manifest.
- [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader)

Licensed under the GPL-3.0 (see `LICENSE`). ReShade and RenoDX are downloaded from their official sources at runtime and aren't redistributed.
