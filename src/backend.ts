import { callable } from "@decky/api";

export interface Settings {
  manage_launch_options: boolean;
  dxvk_hdr: boolean;
  use_rhi_manifest: boolean;
  show_all_games: boolean;
}

export interface Overview {
  version: string;
  settings: Settings;
  catalog: { mods: number; source: string; fetched_at: number; manifest_fetched_at: number; error: string };
  reshade: { cached: string[]; latest: string | null };
  downloads_dir: string;
  installed_count: number;
  busy: string | null;
}

export interface GameSummary {
  appid: number;
  name: string;
  engine: string;
  api: string;
  has_exe: boolean;
  mod_kind: "named" | "generic" | "none";
  mod_title: string;
  mod_status: string;
  mod_downloadable: boolean;
  installed: boolean;
  addon_installed: boolean;
  warnings: number;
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
  missing_files?: string[];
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
  match: Match;
  status: InstallStatus;
  prefs: { mod_choice?: string; dll_name?: string; subpath?: string };
  pinned_reshade: string | null;
  notes: string[];
  warnings: string[];
  foreign_proxies: Record<string, string>;
  dir_choices: string[];
}

export interface ActionResult {
  ok: boolean;
  error?: string;
  message?: string;
  warnings?: string[];
  status?: InstallStatus;
  launch_dll?: string | null;
  previous_launch_dll?: string | null;
  removed?: string[];
  restored?: string[];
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
export const updateAll = callable<[], { ok: boolean; results: { appid: number; ok: boolean; error?: string }[] }>("update_all");
export const removeAddon = callable<[appid: number], ActionResult>("remove_addon");
export const uninstall = callable<[appid: number], ActionResult>("uninstall");
export const refreshCatalog = callable<[], Overview["catalog"]>("refresh_catalog");
export const checkReshade = callable<[], { latest: string | null; cached: string[]; error: string }>("check_reshade");
export const updateReshade = callable<[], { ok: boolean; version?: string; error?: string }>("update_reshade");
export const launchOptionsAdd = callable<[current: string, dll: string], string>("launch_options_add");
export const launchOptionsRemove = callable<[current: string, dll: string], string>("launch_options_remove");
export const launchOptionsCheck = callable<[current: string, dll: string], boolean>("launch_options_check");
