# HDRDeck

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin for per-game HDR and graphics mods on the Steam Deck and other SteamOS handhelds, run from the Quick Access Menu.

It installs **ReShade with full add-on support** and the matching HDR mod per game: a **[RenoDX](https://github.com/clshortfuse/renodx)** mod, or a **[Luma](https://github.com/Filoppi/Luma-Framework)** mod for games RenoDX has none for ([experimental](#experimental-features)). Games are detected automatically, and each game is matched to its mod automatically.

It's modelled on [RHI (ReShade HDR Installer)](https://github.com/RankFTW/RHI) for Windows, adapted for Proton.

> **Single-player only.** ReShade with add-on support can be blocked by anti-cheat or get you banned in online games. The plugin warns you when it finds Easy Anti-Cheat, BattlEye or EA Javelin in a game folder, and for games that [AreWeAntiCheatYet](https://areweanticheatyet.com) lists with anti-cheat (its list is downloaded once a week; VAC and server-side checks are left out). Forza Horizon 6 is flagged as well.

## What it does

| Step | How |
|---|---|
| Finds your games | Reads every Steam library (internal storage and SD card) from `libraryfolders.vdf` and `appmanifest_*.acf`. Proton, Steam runtimes and redistributables are skipped. Native Linux builds (no `.exe`) are listed under *Needs Proton* when a mod was made for the game, and hidden otherwise. **Switch to Proton** on the game's page sets the newest stable Proton, after a confirmation; Steam then downloads the Windows version. |
| Finds non-Steam games | Reads the Windows games you added to Steam yourself (`shortcuts.vdf`). See [Non-Steam games](#non-steam-games). |
| Finds the right folder | Looks for the real game `.exe`: Unreal `…/Binaries/Win64/*-Shipping.exe`, Unity's `UnityPlayer.dll` folder, and otherwise the best-scoring executable (launchers, crash handlers and redistributables are ignored). |
| Detects bitness and graphics API | Reads the PE header and import table (including delay-loaded DLLs) and picks ReShade's DLL name: `dxgi.dll` for DX10/11/12, `d3d9.dll` for DX9, or `opengl32.dll`. |
| Matches the RenoDX mod | Parses the official [RenoDX wiki mod list](https://github.com/clshortfuse/renodx/wiki/Mods). Matching is by exact name, by name variants (`Resident Evil 2 (Remake)` matches `Resident Evil 2`), and by edition suffixes (`… GOTY Edition`). Sequels never match (`Hades II` ≠ `Hades`). Without a dedicated mod it falls back to the generic **Unreal Engine Extended**, **Unity** or **Source** mod. |
| Matches Luma mods | Parses the finished mods on the [Luma Framework wiki](https://github.com/Filoppi/Luma-Framework/wiki). A Luma mod is used where RenoDX has no mod made for the game (see [Luma mods](#luma-mods)). |
| Uses RHI's fixes (optional) | Reads RHI's public `manifest.json` for name mappings, install-folder, API, bitness and DLL-name overrides, snapshot URLs, `[renodx]` ini settings and pinned ReShade versions. |
| Installs ReShade | Downloads `ReShade_Setup_<latest>_Addon.exe` from reshade.me (version from the download page, or GitHub tags as a fallback). The installer is just an EXE with a ZIP appended, so `ReShade64.dll` / `ReShade32.dll` are extracted directly and cached. It copies the DLL under the right name and writes a minimal `ReShade.ini` with RHI's defaults (no tutorial; Generic Depth and Effect Runtime Sync turned off). It never overwrites ini values you already set. |
| Installs RenoDX | Downloads the `.addon64` / `.addon32` that matches the game's bitness and places it next to ReShade. |
| Installs Luma | Downloads the mod's zip from Luma's GitHub releases, checks it (layout, bitness, that its `dxgi.dll` is ReShade) before touching the game, and installs the add-on, its `Luma` folder and the ReShade build it was made for. |
| Opens ReShade with the controller | Adds ReShade's hidden `GamepadNavigation=1` to `ReShade.ini`: hold **L1 + R1** and press **☰** to open the ReShade menu, then move around in it with the controller. A value you set yourself is kept, and turning the setting off takes back only the plugin's own entry. |
| Checks other launchers | Spots MAKO, lsfg-vk and Decky Framegen in the game's launch options and says when they hide HDR from the game or would replace ReShade (see below). |
| Sets launch options only when needed | Proton loads a `dxgi.dll`, `d3d9.dll`, `d3d11.dll` or `d3d12.dll` from the game folder by itself (they are native DLLs there, from DXVK and VKD3D-Proton), so most games need no launch option. For names Wine provides itself (`dinput8.dll`, `opengl32.dll`, `winmm.dll`, …), or with `PROTON_USE_WINED3D=1`, it adds e.g. `WINEDLLOVERRIDES="dinput8=n,b" %command%`. Your existing options are kept, and only the plugin's own entry is removed on uninstall. |
| Installs safely | Downloads and checks finish before the game folder is touched, so a failed download leaves the game as it was. Every file is tracked. Files of an existing install that would clash are moved to a backup or deleted, as you choose (see below). |
| Resets games | **Reset game…** lets you pick: remove mods, clear launch options, reset the Proton version. Removing mods takes out ReShade, RenoDX, Luma and other add-ons, OptiScaler / HelixSR Scaler, DXVK, VKD3D-Proton, dgVoodoo, Special K, ENBSeries and ASI loaders, then has Steam verify the game files. |

## Install

1. Install [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) and turn on **Developer mode** in Decky's settings.
2. Decky → Settings → Developer → **Install Plugin from URL**, and enter:

   ```
   https://github.com/prtyslth/decky-hdrdeck/releases/latest/download/decky-hdrdeck.zip
   ```

To update, press **Update HDRDeck** when HDRDeck says that an update is available (in the panel and on the **Updates** page). Decky then asks for confirmation and installs it; your settings and per-game installs are kept. If that doesn't work, do the same as for the first install: the URL always points to the newest build, and the **Updates** page has a button that copies it.

Every push to `main` builds, tests and publishes a new release automatically (`.github/workflows/build.yml`). The URL only works while the repository is public; Decky cannot sign in to GitHub. Without that, download `decky-hdrdeck.zip` from a release (or build it, see below) and use **Install Plugin from ZIP** instead.

## Use

New to HDRDeck? **Welcome** on the **Settings** page explains it in short. **What's new** next to it lists the changes of the last versions.

1. Open the Quick Access Menu (`…` button) → **HDRDeck**.
2. Press **Select a game** and pick one. A game that's running is selected automatically. The list is grouped into *Installed by HDRDeck*, *Other mods installed*, *HDR mod available* (RenoDX or Luma) and *Other games*.
3. Press **Install ReShade and RenoDX** (or **Install ReShade and Luma**), then start the game.
4. Open the overlay: hold **L1 + R1** and press **☰** (the Menu button right of the screen), or press the **Home** key. The mod's settings are in the *Add-ons* tab. ReShade doesn't hide the controller from the game, so the game still reacts to the buttons while the menu is open: pause it first. If that gets in the way, turn **Open ReShade with the controller** off on the **Settings** page and bind Home to a back button in the game's Steam Input layout (Keyboard → Home).

The Quick Access panel only holds the selected game: its icon and name as a header, one main button (Install or Update), and the rarer actions (Install ReShade only, add or remove the mod, Uninstall) under **Advanced options**. *Details* are on the full page. Games with anti-cheat say so in every list. Problems that need fixing come first.

After the first launch with a new mod, HDRDeck asks once: **Did HDR work?** *No* checks the log of that launch, says what went wrong and what to try next.

The gear next to the panel's title opens HDRDeck as a full screen, with these pages:

- **Games**: every game in groups, with the running game on top. Select a game for the same controls as in the panel; **B** goes back to the list. **Install on several games** opens a checklist of the games that have a mod but no HDRDeck install yet. Only the safe ones are ticked. Games where an install would move files of another ReShade or mod to a backup, and games with a generic engine mod, are listed under *Check first*. Games with anti-cheat are listed under *Anti-cheat: ban risk* and need a second confirmation. HDRDeck installs next to HelixSR and OptiScaler (they load ReShade), so those games stay ticked. Each game shows the notes from its page, and games whose mod has to be downloaded by hand are listed apart. Batch actions show their step, e.g. (2/7), and the overall progress.
- **Updates**: ReShade, the RenoDX and Luma mod lists and HDRDeck itself, and **Update all** for every installed game. It also lists installs that a game update or Steam's file check broke (with **Repair**), installed mods with a newer download, and games that got an HDR mod since the last look. HDRDeck checks a minute after Steam starts and every six hours, asks the mods' servers at most twice a day without downloading anything, and tells you once about each item. Turn the notification off in Settings. A mod counts as updated when its download has a different size, because some hosts give every file a new date whenever one changes.
- **Settings**: launch options, RHI's game fixes, the controller shortcut, notifications and which games are listed.
- **Other plugins**: which of your HDRDeck games MAKO, lsfg-vk or Decky Framegen get in the way of, and what HDRDeck checks for.
- **Reset and backups**: **Reset all games…**, **Uninstall from several games** (removes only what HDRDeck installed and puts back what it moved aside; other mods stay) and **Delete all backups**.
- **Help**: the controls in the game, HDR, and a link to this manual.

With HDR turned on in Steam's display settings (Steam Deck OLED or an HDR monitor), games get HDR output without any extra launch option.

### When automation isn't enough

On the full page, **Details** shows how the mod was found, which files were installed under which name, the graphics API, mod notes, other mods' files and file locations. **Advanced options** lets you:

- pick a different mod under **HDR mod** (any RenoDX wiki mod, a generic engine mod, a Luma mod, none, or **Keep my own RenoDX mod** when you installed one yourself),
- force the ReShade DLL name (`dxgi.dll`, `d3d11.dll`, `d3d12.dll`, `d3d9.dll`, `opengl32.dll`, `dinput8.dll`, …),
- choose a different install folder from the executables that were found,
- install an `.addon64`/`.addon32` you downloaded yourself. This is for mods that are only on Nexus or Discord: download the file to `~/Downloads` and use **Install addon from file** (it is right below **Open mod page** for these games),
- reset the game, and delete its backups.

If reshade.me can't be reached, put `ReShade_Setup_X.Y.Z_Addon.exe` into `~/Downloads`. The plugin uses it automatically.

### Unreal Engine games (generic RenoDX mod)

Unreal games without their own RenoDX mod get **Unreal Engine Extended**. It works one of two ways, and the game's own HDR setting has to match:

- **Game's HDR** (`Set_Path=0`): the game outputs HDR itself and RenoDX fixes it up. HDR must be **on** in the game.
- **SDR to HDR** (`Set_Path=1`, the mod's default): RenoDX turns the game's SDR picture into HDR. HDR must be **off** in the game.

The game's entry has an **In-game HDR** setting that says which one to use:

- **Automatic (Off)**: SDR to HDR. On the Steam Deck the game's own HDR output goes through Proton and gamescope and can look washed out (Hogwarts Legacy does), so this is the default even where RHI recommends the game's HDR on Windows. The entry mentions RHI's recommendation when there is one.
- **On: RenoDX improves the game's HDR**: try this if a game looks wrong with its HDR off.
- **Off: RenoDX makes the HDR**: the same as Automatic, but fixed.

HDRDeck writes the choice into `ReShade.ini` right away (with RHI's per-game render-target upgrades for that path); it applies the next time the game starts. Restart the game after changing its HDR setting: switching it while playing can crash the game with RenoDX loaded. Installs that HDRDeck never configured keep whatever they are set to now.

### Experimental features

Luma mods and non-Steam games are less tested, so they are off until you turn on **Experimental features** in HDRDeck's settings. Turning it off again hides them, but whatever HDRDeck installed stays and can still be updated and uninstalled.

### Luma mods

[Luma](https://github.com/Filoppi/Luma-Framework), by Filoppi (Pumbo) and other modders, is another HDR mod framework built on ReShade add-ons. Its mods cover games RenoDX has no mod for, for example Mafia II and III, Metal Gear Solid V, Dishonored 2, Nioh, Quantum Break and Watch Dogs 2. HDRDeck reads the finished mods from the [Luma wiki](https://github.com/Filoppi/Luma-Framework/wiki), with RHI's Luma name mappings and notes when RHI's fixes are on.

**When Automatic picks Luma.** RenoDX comes first: a mod made for the game, or a generic mod the RenoDX wiki lists for it, always wins. Otherwise a Luma mod is picked when it

- is finished (not marked work in progress),
- has a download on Luma's GitHub releases for the game's bitness,
- is for a DirectX 10, 11 or 12 game,
- doesn't need dgVoodoo and has no install warning in RHI's manifest,
- and the game has no OptiScaler or HelixSR Scaler (Luma zips can bring their own `nvngx_dlss.dll`, so that combination is untested).

A game with no RenoDX mod at all gets its Luma mod offered in any case, unless the game uses a DirectX version the mod can't work with. HDRDeck then notes what to look out for (a generic or unfinished mod, OptiScaler or HelixSR Scaler in the game), and **Install on several games** doesn't tick it.

Luma's generic Unreal Engine mod isn't picked over RenoDX's Unreal Engine Extended, but you can pick it, and any other Luma mod, under Advanced options, **HDR mod**, where RenoDX and Luma mods each have their own group. When a game has both kinds of mod, the other one is shown as **Also available** right below the mod, with a button to switch to it. Once a mod is installed, Automatic keeps that kind of mod, so an update never swaps RenoDX for Luma or back.

**What gets installed.** A Luma release zip holds the add-on (`Luma-<game>.addon`), a `Luma` folder with its shaders, and a build of ReShade the add-on was made for. ReShade refuses add-ons made for a newer ReShade, and Luma pins its own, so HDRDeck installs that build instead of the one from reshade.me and doesn't offer ReShade updates for the game while the mod is installed. **Update** installs the mod's current release, ReShade build included. Some zips also bring DLLs for the game folder, like a newer `nvngx_dlss.dll`. If the game has its own copy, that copy is always kept as a backup (even when you choose **Delete them** or delete the backups), and uninstalling or removing the mod puts it back, unless a game update replaced the file in the meantime.

**Not installed:** Luma mods that are only on Nexus Mods, mods that need dgVoodoo (RHI lists Borderlands 2, Borderlands: The Pre-Sequel, Medal of Honor: Airborne, The Witcher 2 and Vanquish), and wiki links to files the current release doesn't have. The game's entry says why and links to the mod page.

### Existing ReShade, RenoDX or OptiScaler installs

Mods HDRDeck didn't install are listed in the game's entry (**Other mods in this game**, with the files under Details), and those games get their own group in the game list.

- **ReShade you installed yourself:** a ReShade DLL under any name (`dxgi.dll`, `d3d11.dll`, `dinput8.dll`, …) would otherwise load a second time, so it is moved to a backup after you confirm. Your `ReShade.ini` stays: only missing keys are added, and since HDRDeck didn't create it, uninstall leaves it. Presets and `reshade-shaders` are not touched.
- **Luma you installed yourself:** other Luma add-ons are moved to a backup when HDRDeck installs a RenoDX or Luma mod (two HDR mods would load at once), and your `Luma` folder goes with them when HDRDeck installs a Luma mod.
- **RenoDX mods you installed yourself:** other `renodx-*.addon64/32` game mods, including a file with the same name as the one HDRDeck downloads, are moved to a backup when HDRDeck installs a RenoDX mod. To keep using yours, pick **Keep my own RenoDX mod** under Advanced options: HDRDeck then only installs ReShade. RenoDX tools (`renodx-devkit`, `renodx-dlssfix`, `renodx-fpslimiter`) and other ReShade add-ons stay.
- **Launch options:** if a game already had `WINEDLLOVERRIDES="dxgi=n,b"` (or the override HDRDeck needs) before the install, uninstall leaves it in place.
- **OptiScaler / HelixSR Scaler:** see below.

When an install finds such files, it asks: **Move to backup** (uninstall puts them back) or **Delete them**. Backups live in `~/homebrew/data/decky-hdrdeck/backups/`. **Delete backups** (per game, under Advanced options) and **Delete all backups** (on the **Reset and backups** page) remove them; uninstall can then no longer restore those files.

### Non-Steam games

> Not tested on a real Steam Deck yet. If something is off with one of these games, please open an issue.

Windows games you added to Steam with **Add a Non-Steam Game** are listed like Steam games, with the same actions, when

- the Steam entry starts the game's `.exe` directly. Entries that go through Heroic, Lutris, a Flatpak or a store launcher don't say where the game is, so they are not listed;
- the game has a folder of its own. A game whose `.exe` is right in `Downloads`, `Games`, `Program Files` or a similar shared folder is not listed, because HDRDeck would scan and reset everything in there. The same goes for a folder with another game's folder in it.

The game also needs Proton forced in Steam (Properties, Compatibility) to run at all; HDRDeck doesn't check that. **Install on several games** lists non-Steam games under *Check first*.

The mod is matched by the entry's name or the folder's name. If it isn't found, pick it under Advanced options, **HDR mod**, or rename the entry in Steam. Anti-cheat is looked up by name, too, so an odd name can hide it: check for yourself before you play online.

**Reset game…** can't have Steam verify the files of a non-Steam game. It therefore only removes ReShade, its add-ons, RenoDX, Luma, OptiScaler and HelixSR, and leaves tools that some copies of a game come with (dgVoodoo, DXVK, ASI loaders, …). It doesn't touch the forced Proton version, and **Reset all games** leaves non-Steam games out.

### Reset a game to its original state

**Reset game…** (under Advanced options in the game's entry) asks what to put back to default:

- **Remove mods** (preselected when mods were found): HDRDeck's install and every mod tool it recognises in the game folder and next to the game's executables, listed below.
- **Clear launch options**: empties the game's launch options (the dialog shows what they are now).
- **Reset Proton version**: removes a forced compatibility tool, so the game runs with Steam's default. A game with a Linux version switches back to it.

Removing mods covers:

- ReShade under any DLL name, `ReShade.ini`, presets, logs and `reshade-shaders`,
- ReShade add-ons: RenoDX, Luma (with its `Luma` folder), Display Commander and others,
- OptiScaler and HelixSR Scaler (files HelixSR replaced are put back from its backup), fakenvapi,
- DXVK, VKD3D-Proton and dgVoodoo DLLs and configs, Special K, ENBSeries, Ultimate ASI Loader and its `.asi` plugins.

A DLL only counts when its contents name the tool, so the game's own DLLs are never touched. Details lists every file found and why (for example `contains "crosire"` or `file name`). Removed files are moved to `~/homebrew/data/decky-hdrdeck/reset/`, not deleted. HDRDeck then removes the launch-option overrides for those DLLs and has Steam verify the game files, which restores anything a mod replaced. **Reset all games** (on the **Reset and backups** page) opens a list of your games to pick from; games with mods are preselected. It has the same three choices; with **Clear launch options** or **Reset Proton versions** on, the list shows every installed game.

### Works with HelixSR and OptiScaler

[HelixSR](https://github.com/lonewolf0622/HelixSR) (DLSS / FSR 4 upscaling on the Steam Deck) installs HelixSR Scaler, its build of [OptiScaler](https://github.com/optiscaler/OptiScaler), as the game's `dxgi.dll`. ReShade normally wants that file name too. HDRDeck detects HelixSR Scaler (or a plain OptiScaler) in the game folder and uses OptiScaler's own ReShade support instead:

- ReShade is installed next to it as `ReShade64.dll`, and `LoadReshade=true` is set in the game's `OptiScaler.ini`. HelixSR's files are not touched, and on uninstall `LoadReshade` goes back to its old value.
- It doesn't matter which you install first. If HDRDeck was there first, HelixSR goes in under another name (e.g. `winmm.dll`) and HDRDeck then asks you to press **Update**, which moves ReShade over to `ReShade64.dll` and keeps your RenoDX settings.
- If a HelixSR update replaces `OptiScaler.ini`, or HelixSR is removed again, the game's entry says so, and **Update** fixes it.
- Launch options: HelixSR Scaler as `dxgi.dll` needs none. Under another name it needs e.g. `WINEDLLOVERRIDES="winmm=n,b"`; HDRDeck adds it if it's missing, but never removes it.
- In the game, **Insert** opens HelixSR Scaler's menu, and **L1 + R1 + ☰** or **Home** opens ReShade/RenoDX.

HelixSR's FSR drop-in mode (it only replaces the game's FSR 3.1 file) doesn't overlap with ReShade at all. Only 64-bit games can use this; HelixSR is 64-bit only anyway.

### MAKO, lsfg-vk and Decky Framegen

These plugins start games through their own launcher (`mako-run %command%`, `~/.lsfg %command%`, `~/fgmod/fgmod %command%`). HDRDeck reads the game's launch options and the plugins' settings files (it never changes them) and shows what matters on the game's page:

- **[MAKO](https://github.com/eugeniosegala/MAKO)** hides HDR from games unless **Enable HDR (Restart)** is on for the game's profile. HDRDeck reads `~/.config/mako-render/` and warns when it's off, because RenoDX then has no HDR output to work with.
- **[Decky LSFG-VK](https://github.com/xXJSONDeruloXx/decky-lsfg-vk)** can turn HDR off per game (**Disable HDR**, **Disable Gamescope WSI**, both on by default for games added to its workarounds). HDRDeck reads `~/.config/lsfg-vk/workarounds.json` and warns when either is on.
- **[Decky Framegen](https://github.com/xXJSONDeruloXx/Decky-Framegen)** copies OptiScaler into the game as `dxgi.dll` at every start and moves other proxy DLLs aside, ReShade included. HDRDeck installs ReShade only through that OptiScaler (as `ReShade64.dll` with `LoadReshade=true`, which Decky Framegen keeps): start the game once so OptiScaler is there, then install. If ReShade was installed first, the page asks you to start the game once and press **Update**.
- `DXVK_HDR=0`, `ENABLE_GAMESCOPE_WSI=0` or `DISABLE_GAMESCOPE_WSI=1` in the launch options also turn HDR off; the page says so.

The **Other plugins** page lists every game HDRDeck installed to where one of these gets in the way. **Reset game… → Clear launch options** also removes these launchers from the game, which turns the plugins off for it.

### If something doesn't work

Start the game once, then press **Check last launch** in the game's entry. HDRDeck reads `ReShade.log` from that launch and explains what it finds: ReShade not starting (with Steam's last-played time it can tell that apart from "not started yet"), the RenoDX or Luma mod not loading and why (missing file, wrong bitness, a missing DLL, turned off in ReShade's Add-ons tab, or a mod that failed to start, often because it doesn't support this game version), a second ReShade from another tool, a ReShade build without add-on support, and other errors in the log. It also shows which ReShade ran and with which graphics API; the DLL and the log file are under Details on the full page. The patterns come from ReShade's own source code. When ReShade's log doesn't explain it, **Record a detailed log** turns on Proton's log for the next launch (`PROTON_LOG=1`). The next check then also says whether Proton loaded ReShade's DLL or its own, which library was missing and whether the game crashed, and turns the log off again. The log stays in your home folder as `steam-<appid>.log`. Problems that leave no trace in the log (the picture just looks wrong) can't be found this way.

- **No ReShade banner when the game starts:** if the game's entry says launch options are missing, press **Fix launch options**. Otherwise the DLL is probably in the wrong folder: pick the folder of the real game `.exe` under Advanced options.
- **ReShade loads but the RenoDX or Luma mod doesn't show up:** **Check last launch** says why. The full `ReShade.log` is next to ReShade in the game's folder.
- **The plugin itself misbehaves:** its log is in `~/homebrew/logs/decky-hdrdeck/`.
- **The game no longer starts:** press **Uninstall**. That removes the plugin's files, restores anything it moved, and cleans up the launch options. If other mods are involved too, use **Reset game…**.

## Limitations

- **Vulkan-only games:** ReShade hooks Vulkan through a Windows layer that Proton doesn't load, so these games are flagged as unsupported. For games with both a DirectX and a Vulkan renderer, start the DirectX one.
- **DirectX 8 and older:** ReShade has no entry point for these, so such games are flagged as unsupported.
- **DXVK:** some RenoDX mods ask for it in their instructions. That is for Windows; Proton already uses DXVK, and the game page says so.
- **Unreal Engine 3:** the generic Unreal RenoDX mod needs UE4/5, so UE3 games only get ReShade.
- **Engine.ini tweaks** that the wiki suggests for some Unreal games aren't applied automatically. The wiki notes are shown in the plugin.
- **Luma mods** that are only on Nexus Mods, or that need dgVoodoo, aren't installed (see [Luma mods](#luma-mods)).
- **Heroic and Lutris** aren't supported. Windows games you added to Steam yourself are, as an [experimental feature](#experimental-features).
- A game update can delete or replace the installed files. The plugin shows when files are missing, and **Update** puts them back.

## UI

The plugin only uses the Steam components that Decky exposes, with no custom styles, colours or symbols. The Quick Access panel is built from `PanelSection`, `Field`, `ButtonItem`, `ToggleField`, `DropdownItem`, `ProgressBarWithInfo` and `ConfirmModal`, so it looks and behaves like the rest of the Quick Access Menu. The panel picks its game from a list in a Steam dialog (`ModalRoot`). The full screen is a Decky route (`/hdrdeck`) with Steam's `SidebarNavigation` and `DialogControlsSection`, laid out like Steam's own settings and Decky's settings page. Sections that open and close are focusable `Field` rows with a chevron icon. Quick actions (copy the install URL, check for updates, refresh the mod lists, download ReShade, update all, fix launch options, rescan, delete backups) answer in the line below their button for a few seconds ("Copied", "Already up to date", "Updated 3 games"); the button keeps its label. Install, uninstall and reset, which can finish after the menu is closed, report with a short toast. When something fails, or there is something else to know, a row below the main button explains it. Every row with text takes the focus, so the D-pad can scroll to it.

## Develop

```bash
pnpm install
pnpm build          # frontend → dist/index.js
pnpm test           # backend tests (no network needed)
pnpm ui:test        # drives the real UI + backend in a headless browser (needs Playwright)
pnpm ui:serve       # the same harness to click through yourself: http://127.0.0.1:8765
scripts/package.sh  # build + test + out/decky-hdrdeck.zip
```

Layout:

- `main.py`: Decky backend entry point (the `Plugin` class called from the frontend)
- `py_modules/hdrdeck/`: `steam` (libraries), `gameinfo` + `pe` (exe, engine, API, bitness), `reshade` (download/extract), `renodx` (wiki parser, matching, RHI overrides), `luma` (Luma wiki, matching, release zips), `installer`, `cleanup` (other mods, reset), `compat` (MAKO, lsfg-vk, Decky Framegen), `launchopts`, `selfupdate`, `ini`, `net`
- `src/`: React UI (`QuickAccess.tsx` for the QAM panel, `page/` for the full-screen pages, `GameDetail.tsx` for the per-game controls both use, `store.ts` + `useDeck.ts` for state shared between them, `launchOptions.ts` for Steam launch options via `SteamClient`)
- `tests/`: unit and end-to-end tests with synthetic PE files, a fake Steam library and a fake HTTP layer. `tests/fixtures/wiki-Mods.md` and `tests/fixtures/luma-Home.md` are trimmed copies of the real wiki pages. To check the parser against the live page, set `RDX_FULL_WIKI=/path/to/Mods.md`.
- `dev/`: browser harness. It runs the unmodified UI code with plain-HTML stand-ins for Decky's components and a fake Steam client, against the real backend and a fake Steam library (see `dev/README.md`).

Files on the Deck:

- `~/homebrew/settings/decky-hdrdeck/settings.json`: settings and per-game choices
- `~/homebrew/settings/decky-hdrdeck/installs.json`: what was installed where
- `~/homebrew/data/decky-hdrdeck/`: ReShade cache, mod list caches, backups

## Credits

- [ReShade](https://reshade.me) by crosire
- [RenoDX](https://github.com/clshortfuse/renodx) by clshortfuse and the mod authors listed on the wiki
- [Luma Framework](https://github.com/Filoppi/Luma-Framework) by Filoppi and the mod authors listed on its wiki
- [RHI](https://github.com/RankFTW/RHI) by RankFTW. This plugin borrows its approach and can use its public game manifest.
- [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader)

Licensed under the GPL-3.0 (see `LICENSE`). ReShade, RenoDX and Luma are downloaded from their official sources at runtime and aren't redistributed.
