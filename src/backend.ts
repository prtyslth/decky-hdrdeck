import { callable } from "@decky/api";

export interface Settings {
  manage_launch_options: boolean;
  use_rhi_manifest: boolean;
  show_all_games: boolean;
  /** GamepadNavigation=1 in ReShade.ini: L1 + R1 + Start opens the ReShade menu. */
  reshade_gamepad: boolean;
  /** A toast for new mods, mod updates and installs a game update broke. */
  notify_news: boolean;
  /** Luma mods and non-Steam games. */
  experimental: boolean;
}

/** Backed-up files of other installs and files removed by "Reset game". */
export interface BackupInfo {
  files: number;
  bytes: number;
}

export interface PluginUpdate {
  current: string;
  latest: string | null;
  update_available: boolean;
  /** Decky's "Install Plugin from URL" address; always points to the newest release. */
  install_url: string;
  /** The latest release's zip and its hash, for Decky's own installer; null if GitHub gave no hash. */
  package: { url: string; sha256: string } | null;
  checked_at: number;
  error: string;
}

export interface CatalogInfo {
  mods: number;
  source: string;
  fetched_at: number;
  manifest_fetched_at: number;
  /** Mods on the Luma Framework wiki. */
  luma_mods: number;
  luma_fetched_at: number;
  error: string;
}

/** Due when HDRDeck opens: the welcome on first use, or what changed since version `since`. */
export interface Splash {
  kind: "welcome" | "update";
  since: string;
}

export interface Overview {
  version: string;
  settings: Settings;
  catalog: CatalogInfo;
  reshade: { cached: string[]; latest: string | null };
  downloads_dir: string;
  installed_count: number;
  backups: BackupInfo;
  plugin_update: PluginUpdate;
  splash: Splash | null;
  /** Message of an install/update that is running in the backend right now. */
  busy: string | null;
}

export interface GameSummary {
  appid: number;
  name: string;
  has_exe: boolean;
  /** "luma": a Luma Framework mod instead of a RenoDX one. */
  mod_kind: "named" | "generic" | "luma" | "none";
  mod_downloadable: boolean;
  installed: boolean;
  addon_installed: boolean;
  /** The installed mod: "named" / "generic" (RenoDX), "luma", or "local" (picked from a file). */
  addon_kind: string | null;
  /** The installed ReShade. */
  reshade_version: string | null;
  /** The matched Luma mod needs dgVoodoo, which HDRDeck does not install. */
  needs_dgvoodoo: boolean;
  /** Not installed yet: why the mod should be looked at first, or null. */
  caution: string | null;
  /** Mod tools found in the game that HDRDeck did not install (e.g. "OptiScaler", "RenoDX", "Luma"). */
  other_mods: string[];
  /** The matched mod's title, when there is one. */
  mod_title: string | null;
  /** Anti-cheat found in the game folder, e.g. "Easy Anti-Cheat". */
  anticheat: string[];
  /** ReShade can be installed (its API is supported and nothing blocks the mod). */
  can_install: boolean;
  /** Not installed yet: the OptiScaler / HelixSR Scaler that loads ReShade (it stays). */
  loader: string | null;
  /** Not installed yet: files of other installs an install moves to the backups. */
  will_move: string[];
  /** Not installed yet: what the game page notes (mod notes, RHI's warnings, the HDR setting). */
  notes: string[];
  /** The mod's page when it has to be downloaded by hand. */
  mod_page: string | null;
}

/** A file or folder of a mod tool in the game, relative to the game folder. */
export interface ModFile {
  rel: string;
  tool: string;
  is_dir: boolean;
  /** Why the file was attributed to the tool, e.g. `contains "crosire"` or "file name". */
  reason?: string;
}

export interface Match {
  kind: "named" | "generic" | "luma" | "none";
  mod_name: string | null;
  generic_id: string | null;
  title: string;
  maintainer: string;
  status: string;
  notes: string;
  url64: string | null;
  url32: string | null;
  nexus: string | null;
  discord: string | null;
  page: string | null;
  reason: string;
  manual: boolean;
  downloadable: boolean;
}

export interface InstallStatus {
  installed: boolean;
  target_rel?: string;
  reshade_version?: string;
  /** Where the ReShade DLL came from: reshade.me, or the build that came with a Luma mod. */
  reshade_source?: "reshade.me" | "luma";
  dll_name?: string;
  bits?: number;
  addon_file?: string | null;
  addon_title?: string | null;
  addon_kind?: string | null;
  /** "Did HDR work?" is asked after a launch later than this (epoch seconds); null: already answered. */
  ask_hdr?: number | null;
  /** Game files a Luma mod replaced, e.g. nvngx_dlss.dll (backed up, put back on uninstall). */
  replaced?: string[];
  /** Folders of the Luma mod, e.g. "Luma". */
  luma_dirs?: string[];
  launch_dll?: string | null;
  launch_env?: string[];
  missing_files?: string[];
  /** "proxy": ReShade is the game's dxgi.dll/d3d9.dll/...; "optiscaler": OptiScaler / HelixSR Scaler loads it. */
  mode?: "proxy" | "optiscaler";
  loader?: string | null;
  /** Things that changed since the install; "Update" fixes them. */
  problems?: string[];
}

export interface Loader {
  label: string;
  dll: string;
  ini: string;
}

export interface GameDetail {
  appid: number;
  name: string;
  install_path: string;
  scan: {
    engine: string;
    engine_label: string;
    target_rel: string;
    exe: string | null;
    is64: boolean | null;
    api_label: string;
    dll_name: string | null;
    anticheat: string[];
    existing_addons: string[];
    has_windows_exe: boolean;
  };
  dll_name: string | null;
  dll_choices: string[];
  /** OptiScaler / HelixSR Scaler in the game folder that will load ReShade. */
  loader: Loader | null;
  match: Match;
  /** The other kind of mod for this game (Luma for a RenoDX game, or the other way round). */
  alternative: Match | null;
  /** Its value in the mod dropdown. */
  alternative_id: string | null;
  /** Why the matched mod cannot be installed, e.g. a Luma mod that needs dgVoodoo. */
  blocked: string | null;
  /** A DirectX wrapper (dgVoodoo, DXVK) the mod's instructions ask for. */
  wrapper: { tool: string; title: string; text: string } | null;
  /** The game's only mod is this Luma one, and experimental features are off. */
  hidden_luma: string | null;
  status: InstallStatus;
  prefs: { mod_choice?: string | null; dll_name?: string; subpath?: string };
  pinned_reshade: string | null;
  reshade_update: boolean;
  notes: string[];
  warnings: string[];
  foreign_proxies: Record<string, string>;
  /** Files of other installs an install/update would move to the backups (restored on uninstall). */
  will_move: { reshade: string[]; addons: string[] };
  dir_choices: string[];
  /** Unreal Engine Extended only: which HDR setting the game needs. */
  hdr: {
    path: "game" | "sdr";
    planned: "game" | "sdr";
    source: string;
    comment: string;
    choice: "auto" | "game" | "sdr";
    /** What "Automatic" means for this game. */
    auto: { path: "game" | "sdr"; source: string };
    /** RHI's advice for Windows, if the game is in its list. */
    rhi: "game" | "sdr" | null;
  } | null;
  /** Files of mod tools HDRDeck did not install. */
  other_mods: ModFile[];
  /** Everything "Reset game" removes (besides HDRDeck's own install). */
  reset_files: ModFile[];
  backups: BackupInfo;
  /** Launch options a fresh game would need (shown when they cannot be set automatically). */
  launch_hint: string;
}

export interface ActionResult {
  ok: boolean;
  error?: string;
  message?: string;
  /** Update found nothing newer and left the game alone. */
  up_to_date?: boolean;
  warnings?: string[];
  status?: InstallStatus;
  launch_dll?: string | null;
  previous_launch_dll?: string | null;
  launch_env?: string[];
  removed?: string[];
  restored?: string[];
  /** Game files a Luma mod replaced in this install. */
  replaced?: string[];
  /** HDRDeck had turned Proton's log on; PROTON_LOG=1 has to leave the launch options. */
  proton_log?: boolean;
}

export interface ResetResult {
  ok: boolean;
  proton_log?: boolean;
  error?: string | null;
  removed?: string[];
  restored?: string[];
  launch_dlls?: string[];
  launch_env?: string[];
  quarantine?: string | null;
}

/** What another plugin's launcher (MAKO, lsfg-vk, Decky Framegen) or a launch option means for this game. */
export interface CompatNote {
  id: string;
  level: "warning" | "info";
  title: string;
  text: string;
}

export interface Compat {
  /** Launchers in front of %command%, e.g. "MAKO". */
  launchers: string[];
  notes: CompatNote[];
}

export interface UpdateAllResult {
  ok: boolean;
  results: { appid: number; name: string; ok: boolean; error?: string; up_to_date?: boolean }[];
}

export const getOverview = callable<[], Overview>("get_overview");
export const splashSeen = callable<[], { ok: boolean }>("splash_seen");
export const setSettings = callable<[values: Partial<Settings>], Overview>("set_settings");
export const listGames = callable<[force: boolean], GameSummary[]>("list_games");
export const getGame = callable<[appid: number, rescan: boolean], GameDetail>("get_game");
export const setGamePrefs = callable<[appid: number, prefs: Record<string, string | null>], GameDetail>("set_game_prefs");
export const getModChoices = callable<[], { id: string; label: string }[]>("get_mod_choices");
// discard: delete files of conflicting installs instead of keeping them as backups.
// launchOptions: the game's launch options, to spot launchers such as Decky Framegen.
export const install = callable<
  [appid: number, renodx: boolean, localAddon: string | null, discard: boolean, launchOptions: string | null],
  ActionResult
>("install");
export const installAddonOnly = callable<[appid: number, localAddon: string | null, discard: boolean], ActionResult>(
  "install_addon_only",
);
export const update = callable<[appid: number, discard: boolean, launchOptions: string | null], ActionResult>("update");
export const getCompat = callable<[appid: number, launchOptions: string | null], Compat>("get_compat");
export const deleteBackups = callable<[appid: number | null], { ok: boolean; error?: string; files?: number; bytes?: number }>(
  "delete_backups",
);
/** Every installed game, or only the given ones. */
export const updateAll = callable<[only: number[] | null], UpdateAllResult>("update_all");

export interface NewsItems {
  /** Games that had no mod before. */
  new_mods: { appid: number; name: string; mod: string | null }[];
  /** Installed mods with a newer download. */
  mod_updates: { appid: number; name: string; mod: string | null }[];
  /** Installs with missing or replaced files. */
  broken: { appid: number; name: string; issues: string[] }[];
}
export interface News extends NewsItems {
  /** What was not announced before. */
  announce: NewsItems;
  /** An action is running, so nothing was checked. */
  busy?: boolean;
}
export const checkNews = callable<[announce: boolean, force: boolean], News>("check_news");
export const clearNewMods = callable<[], { ok: boolean }>("clear_new_mods");
export const removeAddon = callable<[appid: number], ActionResult>("remove_addon");
export const uninstall = callable<[appid: number], ActionResult>("uninstall");
export const resetGame = callable<[appid: number], ResetResult>("reset_game");
export interface LogFinding {
  level: "ok" | "info" | "warning" | "error";
  title: string;
  text: string;
}
export interface LogCheck {
  /** The log that was read, relative to the game folder; null if there is none. */
  log: string | null;
  log_time: number | null;
  /** How long ago the log was written, e.g. "5 minutes ago". */
  when: string | null;
  /** What the log's start line says about the ReShade that ran. */
  reshade: { version: string; bits: number; dll: string; exe: string } | null;
  apis: string[];
  findings: LogFinding[];
  /** Proton's log of that launch, when there is one. `stop`: HDRDeck turned it on, so turn it off again. */
  proton: { log: string; version: string | null; stop: boolean } | null;
}
export const recordProtonLog = callable<[appid: number, current: string], { options: string; changed: boolean }>("record_proton_log");
/** "Did HDR work?" was answered, so it is not asked again for this mod. */
export const hdrAnswered = callable<[appid: number], { ok: boolean }>("hdr_answered");
export const checkLog = callable<[appid: number, lastPlayed: number], LogCheck>("check_log");

export const resetCandidates = callable<[], { appid: number; name: string; files: number; modded: boolean }[]>(
  "reset_candidates",
);
export const checkPluginUpdate = callable<[force: boolean], PluginUpdate>("check_plugin_update");
export const refreshCatalog = callable<[], CatalogInfo>("refresh_catalog");
export const checkReshade = callable<[force: boolean], { latest: string | null; cached: string[]; error: string }>("check_reshade");
export const updateReshade = callable<[], { ok: boolean; version?: string; error?: string }>("update_reshade");
export const launchOptionsApply = callable<
  [appid: number, current: string, previousDll: string | null],
  { options: string; changed: boolean }
>("launch_options_apply");
export const launchOptionsOk = callable<[appid: number, current: string], boolean>("launch_options_ok");
export const launchOptionsClear = callable<[current: string, dlls: string | string[], env: string[]], string>("launch_options_clear");
