import { launchOptionsAdd, launchOptionsCheck, launchOptionsRemove } from "./backend";

/**
 * Reads a game's current Steam launch options. Resolves to null if Steam does
 * not answer, so we never overwrite options we could not read.
 */
export function readLaunchOptions(appid: number, timeoutMs = 4000): Promise<string | null> {
  return new Promise((resolve) => {
    let done = false;
    let registration: { unregister(): void } | undefined;
    const finish = (value: string | null) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      // Unregister asynchronously: the callback can fire before the
      // registration object has been returned to us.
      setTimeout(() => registration?.unregister(), 0);
      resolve(value);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    try {
      registration = SteamClient.Apps.RegisterForAppDetails(appid, (details) => {
        finish(typeof details?.strLaunchOptions === "string" ? details.strLaunchOptions : "");
      });
    } catch (e) {
      console.error("[ReShade+RenoDX] RegisterForAppDetails failed", e);
      finish(null);
    }
  });
}

export interface LaunchOptionChange {
  ok: boolean;
  before: string | null;
  after: string | null;
}

/** Adds `<dll>=n,b` to WINEDLLOVERRIDES (and removes a previous DLL's entry). */
export async function applyLaunchOptions(appid: number, dll: string, previousDll?: string | null): Promise<LaunchOptionChange> {
  const before = await readLaunchOptions(appid);
  if (before === null) return { ok: false, before, after: null };
  let next = before;
  if (previousDll && previousDll !== dll) next = await launchOptionsRemove(next, previousDll);
  next = await launchOptionsAdd(next, dll);
  if (next !== before) SteamClient.Apps.SetAppLaunchOptions(appid, next);
  return { ok: true, before, after: next };
}

export async function clearLaunchOptions(appid: number, dll: string): Promise<LaunchOptionChange> {
  const before = await readLaunchOptions(appid);
  if (before === null) return { ok: false, before, after: null };
  const next = await launchOptionsRemove(before, dll);
  if (next !== before) SteamClient.Apps.SetAppLaunchOptions(appid, next);
  return { ok: true, before, after: next };
}

export async function hasLaunchOverride(appid: number, dll: string): Promise<boolean | null> {
  const current = await readLaunchOptions(appid);
  if (current === null) return null;
  return launchOptionsCheck(current, dll);
}

export function manualLaunchOptions(dll: string): string {
  return `WINEDLLOVERRIDES="${dll}=n,b" %command%`;
}
