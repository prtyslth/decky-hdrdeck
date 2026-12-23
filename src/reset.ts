import { resetGame } from "./backend";
import { clearLaunchOptions, readLaunchOptions, stopProtonLog, writeLaunchOptions } from "./launchOptions";
import { isShortcut } from "./store";

/** What a reset touches; each part can be picked on its own. */
export interface ResetOptions {
  /** Remove HDRDeck's install and every other mod tool, then let Steam verify the files. */
  mods: boolean;
  /** Empty the game's launch options. */
  launchOptions: boolean;
  /** Drop a forced compatibility tool, so Steam's default (Proton) version is used. */
  proton: boolean;
}

export interface ResetOutcome {
  ok: boolean;
  /** What was done, and what was not. */
  message: string;
  /** The message has something the user should know or do. */
  note: boolean;
  /** Something was removed, so Steam was asked to verify the game files. */
  verified: boolean;
  /** Files moved out of the game. */
  removed: number;
  /** The launch options were not empty and are now. */
  launchCleared: boolean;
  /** The compatibility tool was reset. */
  protonReset: boolean;
}

/** Empties a game's launch options. null if Steam could not be read or written. */
export async function clearAllLaunchOptions(appid: number): Promise<boolean | null> {
  const options = await readLaunchOptions(appid);
  if (options === null) return null;
  if (!options.trim()) return false;
  return (await writeLaunchOptions(appid, "")) ? true : null;
}

/** Removes a forced compatibility tool; the game then runs with Steam's default. */
export function resetCompatTool(appid: number): boolean {
  try {
    SteamClient.Apps.SpecifyCompatTool(appid, "");
    return true;
  } catch (e) {
    console.error("[HDRDeck] SpecifyCompatTool failed", e);
    return false;
  }
}

/**
 * Resets one game. With `mods`, the backend removes HDRDeck's install and other
 * mod tools, the DLL overrides they needed are taken out of the launch options
 * and Steam verifies the game files, which puts back anything a tool replaced.
 * `launchOptions` and `proton` put the game's Steam settings back to default.
 */
export async function resetWithOptions(
  appid: number,
  opts: ResetOptions,
  manageLaunchOptions: boolean,
): Promise<ResetOutcome> {
  const parts: string[] = [];
  let ok = true;
  let note = false;
  let removed: string[] = [];
  let restored: string[] = [];
  if (opts.mods) {
    const res = await resetGame(appid);
    removed = res.removed ?? [];
    restored = res.restored ?? [];
    if (!res.ok) {
      ok = false;
      parts.push(res.error ?? "Removing the mods failed");
    }
    parts.push(removed.length ? `Removed ${removed.length} file${removed.length === 1 ? "" : "s"}` : "No mod files to remove");
    if (restored.length) parts.push(`restored ${restored.join(", ")}`);
    // Clearing all launch options below covers the overrides as well.
    if (!opts.launchOptions && manageLaunchOptions && (res.launch_dlls?.length || res.launch_env?.length)) {
      const cleared = await clearLaunchOptions(appid, res.launch_dlls ?? [], res.launch_env ?? []);
      if (!cleared.ok) {
        note = true;
        parts.push("could not clean up the launch options");
      }
    }
    if (!opts.launchOptions && res.proton_log && !(await stopProtonLog(appid))) {
      note = true;
      parts.push("could not take PROTON_LOG=1 out of the launch options");
    }
  }
  let launchCleared = false;
  if (opts.launchOptions) {
    const cleared = await clearAllLaunchOptions(appid);
    if (cleared === null) {
      ok = false;
      parts.push("could not clear the launch options");
    } else {
      launchCleared = cleared;
      parts.push(cleared ? "cleared the launch options" : "launch options were already empty");
    }
  }
  let protonReset = false;
  if (opts.proton) {
    protonReset = resetCompatTool(appid);
    if (protonReset) parts.push("compatibility tool set to Steam's default");
    else {
      ok = false;
      parts.push("could not reset the compatibility tool");
    }
  }
  let verified = false;
  // Steam has no files to compare a non-Steam game with.
  if ((removed.length || restored.length) && !isShortcut(appid)) {
    try {
      await SteamClient.Apps.VerifyApp(appid);
      verified = true;
      parts.push("Steam is verifying the game files");
    } catch (e) {
      note = true;
      parts.push("verify the game files in its Steam properties");
    }
  }
  const message = parts.join(", ");
  return {
    ok,
    message: message.charAt(0).toUpperCase() + message.slice(1),
    note: note || !ok,
    verified,
    removed: removed.length,
    launchCleared,
    protonReset,
  };
}
