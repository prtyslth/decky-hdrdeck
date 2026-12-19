import { callable } from "@decky/api";

export interface Settings {
  manage_launch_options: boolean;
  use_rhi_manifest: boolean;
  show_all_games: boolean;
}

export interface CatalogInfo {
  mods: number;
  source: string;
  fetched_at: number;
  manifest_fetched_at: number;
  error: string;
}

export interface Overview {
  version: string;
  settings: Settings;
  catalog: CatalogInfo;
  reshade: { cached: string[]; latest: string | null };
  downloads_dir: string;
  installed_count: number;
  /** Message of an install/update that is running in the backend right now. */
  busy: string | null;
}

export interface GameSummary {
  appid: number;
  name: string;
  has_exe: boolean;
  mod_kind: "named" | "generic" | "none";
  mod_downloadable: boolean;
  installed: boolean;
  addon_installed: boolean;
}

export interface Match {
  kind: "named" | "generic" | "none";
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
  dll_name?: string;
  bits?: number;
  addon_file?: string | null;
  addon_title?: string | null;
  addon_kind?: string | null;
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
  status: InstallStatus;
  prefs: { mod_choice?: string; dll_name?: string; subpath?: string };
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
  } | null;
  /** Launch options a fresh game would need (shown when they cannot be set automatically). */
  launch_hint: string;
}

export interface ActionResult {
  ok: boolean;
  error?: string;
  message?: string;
  warnings?: string[];
  status?: InstallStatus;
  launch_dll?: string | null;
  previous_launch_dll?: string | null;
  launch_env?: string[];
  removed?: string[];
  restored?: string[];
}

export interface UpdateAllResult {
  ok: boolean;
  results: { appid: number; name: string; ok: boolean; error?: string }[];
}

export const getOverview = callable<[], Overview>("get_overview");
export const setSettings = callable<[values: Partial<Settings>], Overview>("set_settings");
export const listGames = callable<[force: boolean], GameSummary[]>("list_games");
export const getGame = callable<[appid: number, rescan: boolean], GameDetail>("get_game");
export const setGamePrefs = callable<[appid: number, prefs: Record<string, string | null>], GameDetail>("set_game_prefs");
export const getModChoices = callable<[], { id: string; label: string }[]>("get_mod_choices");
export const install = callable<[appid: number, renodx: boolean, localAddon: string | null], ActionResult>("install");
export const installAddonOnly = callable<[appid: number, localAddon: string | null], ActionResult>("install_addon_only");
export const update = callable<[appid: number], ActionResult>("update");
export const updateAll = callable<[], UpdateAllResult>("update_all");
export const removeAddon = callable<[appid: number], ActionResult>("remove_addon");
export const uninstall = callable<[appid: number], ActionResult>("uninstall");
export const refreshCatalog = callable<[], CatalogInfo>("refresh_catalog");
export const checkReshade = callable<[force: boolean], { latest: string | null; cached: string[]; error: string }>("check_reshade");
export const updateReshade = callable<[], { ok: boolean; version?: string; error?: string }>("update_reshade");
export const launchOptionsApply = callable<
  [appid: number, current: string, previousDll: string | null],
  { options: string; changed: boolean }
>("launch_options_apply");
export const launchOptionsOk = callable<[appid: number, current: string], boolean>("launch_options_ok");
export const launchOptionsClear = callable<[current: string, dll: string, env: string[]], string>("launch_options_clear");
