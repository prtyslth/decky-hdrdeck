import { launchOptionsApply, launchOptionsClear, launchOptionsOk, recordProtonLog } from "./backend";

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
      setTimeout(() => registration?.unregister?.(), 0);
      resolve(value);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    try {
      registration = SteamClient.Apps.RegisterForAppDetails(appid, (details) => {
        finish(typeof details?.strLaunchOptions === "string" ? details.strLaunchOptions : "");
      });
    } catch (e) {
      console.error("[HDRDeck] RegisterForAppDetails failed", e);
      finish(null);
    }
  });
}

function writeLaunchOptions(appid: number, options: string): boolean {
  try {
    SteamClient.Apps.SetAppLaunchOptions(appid, options);
    return true;
  } catch (e) {
    console.error("[HDRDeck] SetAppLaunchOptions failed", e);
    return false;
  }
}

export interface LaunchOptionChange {
  ok: boolean;
  after: string | null;
}

/**
 * Makes the launch options of an installed game load ReShade: adds
 * `<dll>=n,b` to WINEDLLOVERRIDES (dropping a previous DLL name) and keeps
 * everything else the user configured. The backend decides the exact string.
 */
export async function applyLaunchOptions(appid: number, previousDll?: string | null): Promise<LaunchOptionChange> {
  const before = await readLaunchOptions(appid);
  if (before === null) return { ok: false, after: null };
  const result = await launchOptionsApply(appid, before, previousDll ?? null);
  if (result.changed && !writeLaunchOptions(appid, result.options)) return { ok: false, after: null };
  return { ok: true, after: result.options };
}

/** Removes DLL overrides (and environment variables) again, e.g. after an uninstall. */
export async function clearLaunchOptions(appid: number, dlls: string | string[], env: string[]): Promise<LaunchOptionChange> {
  const before = await readLaunchOptions(appid);
  if (before === null) return { ok: false, after: null };
  const next = await launchOptionsClear(before, dlls, env);
  if (next !== before && !writeLaunchOptions(appid, next)) return { ok: false, after: null };
  return { ok: true, after: next };
}

/** Makes Proton write its log at the next launch. */
export async function startProtonLog(appid: number): Promise<boolean> {
  const before = await readLaunchOptions(appid);
  if (before === null) return false;
  const next = await recordProtonLog(appid, before);
  return !next.changed || writeLaunchOptions(appid, next.options);
}

/** Turns the log off again; false if Steam did not take it. */
export async function stopProtonLog(appid: number): Promise<boolean> {
  return (await clearLaunchOptions(appid, [], ["PROTON_LOG"])).ok;
}

/** true = launch options are as they should be, false = need fixing, null = could not read them. */
export async function launchOptionsUpToDate(appid: number): Promise<boolean | null> {
  const current = await readLaunchOptions(appid);
  if (current === null) return null;
  return launchOptionsOk(appid, current);
}
