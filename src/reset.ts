import { resetGame } from "./backend";
import { clearLaunchOptions } from "./launchOptions";

export interface ResetOutcome {
  ok: boolean;
  /** One-line summary for a toast. */
  message: string;
  /** Something was removed, so Steam was asked to verify the game files. */
  verified: boolean;
}

/**
 * Resets one game: the backend removes HDRDeck's install and other mod tools,
 * then the DLL overrides they needed are taken out of the launch options and
 * Steam verifies the game files, which puts back anything a tool replaced.
 */
export async function resetAndVerify(appid: number, manageLaunchOptions: boolean): Promise<ResetOutcome> {
  const res = await resetGame(appid);
  const removed = res.removed ?? [];
  const parts: string[] = [];
  if (!res.ok) parts.push(res.error ?? "Reset failed");
  parts.push(removed.length ? `Removed ${removed.length} file${removed.length === 1 ? "" : "s"}` : "Nothing to remove");
  if (res.restored?.length) parts.push(`restored ${res.restored.join(", ")}`);
  if (manageLaunchOptions && (res.launch_dlls?.length || res.launch_env?.length)) {
    const cleared = await clearLaunchOptions(appid, res.launch_dlls ?? [], res.launch_env ?? []);
    if (!cleared.ok) parts.push("could not clean up the launch options");
  }
  let verified = false;
  if (removed.length || res.restored?.length) {
    try {
      await SteamClient.Apps.VerifyApp(appid);
      verified = true;
      parts.push("Steam is verifying the game files");
    } catch (e) {
      parts.push("verify the game files in its Steam properties");
    }
  }
  return { ok: res.ok, message: parts.join(", "), verified };
}
