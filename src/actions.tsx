// Plugin-wide actions, started from the full-screen page (and the panel's update notice).
import { ConfirmModal, showModal } from "@decky/ui";
import { BulkInstallModal, bulkCandidates, bulkManual } from "./BulkInstallModal";
import {
  GameSummary,
  PluginUpdate,
  checkPluginUpdate,
  deleteBackups,
  install,
  refreshCatalog,
  resetCandidates,
  uninstall,
  updateAll,
  updateReshade,
} from "./backend";
import { copyText } from "./clipboard";
import { formatSize, invalidateDetails, invalidateModChoices } from "./GameDetail";
import { applyLaunchOptions, clearLaunchOptions, readLaunchOptions, stopProtonLog } from "./launchOptions";
import { loadNews } from "./news";
import { resetWithOptions } from "./reset";
import { ResetAllModal, ResetChoice } from "./ResetAllModal";
import { canSelfUpdate, requestSelfUpdate } from "./selfUpdate";
import { UninstallSeveralModal } from "./UninstallSeveralModal";
import { bumpData, forEachInBatch, inBatch, notify, onButton, plural, progressSignal, setOutcome } from "./store";
import { checkReshadeVersion, guarded, loadGames, loadOverview, reloadAll } from "./useDeck";

export function confirm(title: string, description: string, ok: string): Promise<boolean> {
  return new Promise((resolve) => {
    showModal(
      <ConfirmModal
        strTitle={title}
        strDescription={description}
        strOKButtonText={ok}
        onOK={() => resolve(true)}
        onCancel={() => resolve(false)}
      />,
    );
  });
}

/** Buttons that show their outcome below them (see onButton) instead of in a toast. */
export const BUTTON = {
  copyUrl: "copy-url",
  downloadReshade: "download-reshade",
  updateAll: "update-all",
  updateNews: "update-news",
  repair: "repair",
  refresh: "refresh-mods",
  checkUpdates: "check-updates",
  updatePlugin: "update-plugin",
  deleteAllBackups: "delete-all-backups",
};

/** A short failure for below the button; the details get their own row. */
function failed(text: string, full: string): string {
  setOutcome(text, full);
  return text;
}

export function copyInstallUrl(url: string) {
  return onButton(BUTTON.copyUrl, "Copying…", async () =>
    (await copyText(url)) ? "Copied" : failed("Could not copy", `Could not copy. The install URL is ${url}`),
  );
}

/** Hands the new HDRDeck version to Decky, which asks for confirmation and installs it. */
export function updatePlugin(update: PluginUpdate) {
  return onButton(BUTTON.updatePlugin, "Asking Decky…", async () => {
    if (canSelfUpdate(update) && (await requestSelfUpdate(update))) return "Confirm in Decky's window";
    return failed("Could not start", "Decky did not take the update. Copy the install URL and paste it into Decky's settings: Developer, Install Plugin from URL.");
  });
}

export const downloadReshade = () =>
  guarded(() =>
    onButton(BUTTON.downloadReshade, "Downloading…", async () => {
      const res = await updateReshade();
      await loadOverview();
      return res.ok ? `ReShade ${res.version} ready` : failed("Download failed", res.error ?? "The ReShade download failed.");
    }),
    "updates",
  );

/** Updates every installed game, or only the given ones; `button` shows the outcome. */
export const updateGames = (only: number[] | null = null, button = BUTTON.updateAll) =>
  guarded(() =>
    onButton(button, button === BUTTON.repair ? "Repairing…" : "Updating…", async () => {
      const res = await updateAll(only);
      invalidateDetails();
      reloadAll();
      await loadNews();
      const bad = res.results.filter((r) => !r.ok);
      if (!bad.length) {
        const changed = res.results.filter((r) => !r.up_to_date).length;
        if (!changed) return "All up to date";
        return `${button === BUTTON.repair ? "Repaired" : "Updated"} ${plural(changed, "game")}`;
      }
      return failed(`${bad.length} of ${res.results.length} failed`, bad.map((f) => `${f.name}: ${f.error}`).join(" "));
    }),
    "updates",
  );

export const refreshModList = () =>
  guarded(() =>
    onButton(BUTTON.refresh, "Refreshing…", async () => {
      await refreshCatalog();
      invalidateModChoices();
      const overview = await loadOverview();
      await loadGames(true);
      bumpData();
      checkReshadeVersion(true);
      await loadNews(true);
      return overview?.catalog.error ? failed("Refresh failed", overview.catalog.error) : "Updated";
    }),
    "updates",
  );

export const checkForUpdates = () =>
  guarded(() =>
    onButton(BUTTON.checkUpdates, "Checking…", async () => {
      const res = await checkPluginUpdate(true);
      await loadOverview();
      if (res.update_available) return `${res.latest} available`;
      if (res.latest) return "Up to date";
      return failed("Check failed", `Could not check for updates: ${res.error}`);
    }),
    "updates",
  );

/** "Reset all games": the user picks the games and what to reset; nothing is locked until they confirm. */
export async function resetAllGames(manageLaunchOptions: boolean) {
  let games;
  try {
    games = await resetCandidates();
  } catch (e) {
    notify("Could not list the games", String(e));
    return;
  }
  const choice = await new Promise<ResetChoice | null>((resolve) => {
    showModal(<ResetAllModal games={games} onDone={resolve} />);
  });
  if (!choice) return;
  const picked = games.filter((g) => choice.appids.includes(g.appid));
  await guarded(async () => {
    let failed = 0;
    let modded = 0;
    let cleared = 0;
    let proton = 0;
    await forEachInBatch(picked, async (game) => {
      progressSignal.set(inBatch({ appid: game.appid, message: `Resetting ${game.name}`, fraction: 0 }));
      const mods = choice.mods && game.modded;
      if (!mods && !choice.launchOptions && !choice.proton) return;
      const outcome = await resetWithOptions(
        game.appid,
        { mods, launchOptions: choice.launchOptions, proton: choice.proton },
        manageLaunchOptions,
      ).catch(() => null);
      if (!outcome?.ok) failed += 1;
      if (mods) modded += 1;
      if (outcome?.launchCleared) cleared += 1;
      if (outcome?.protonReset) proton += 1;
    });
    notify(
      failed ? `Reset ${plural(picked.length, "game")}, ${failed} failed` : `Reset ${plural(picked.length, "game")}`,
      [
        modded && `removed mods from ${plural(modded, "game")}`,
        choice.launchOptions && `cleared the launch options of ${plural(cleared, "game")}`,
        choice.proton && `reset the compatibility tool of ${plural(proton, "game")}`,
      ]
        .filter(Boolean)
        .join(", ")
        .replace(/^./, (c) => c.toUpperCase()) + ".",
      failed > 0,
    );
    invalidateDetails();
    reloadAll();
  }, "reset");
}

/** "Uninstall from several games": what HDRDeck installed goes, the files it moved aside come back. */
export async function uninstallSeveral(games: GameSummary[], manageLaunchOptions: boolean) {
  const installed = games.filter((g) => g.installed);
  const appids = await new Promise<number[] | null>((resolve) => {
    showModal(<UninstallSeveralModal games={installed} onDone={resolve} />);
  });
  if (!appids?.length) return;
  const picked = installed.filter((g) => appids.includes(g.appid));
  await guarded(async () => {
    const done: string[] = [];
    const failures: string[] = [];
    await forEachInBatch(picked, async (game) => {
      progressSignal.set(inBatch({ appid: game.appid, message: `Uninstalling ${game.name}`, fraction: 0 }));
      try {
        const res = await uninstall(game.appid);
        if (!res.ok) {
          failures.push(`${game.name}: ${res.error ?? "failed"}`);
          return;
        }
        // Same as Uninstall on the game's page: the launch options HDRDeck added go too.
        if (manageLaunchOptions && (res.launch_dll || res.launch_env?.length)) {
          const cleared = await clearLaunchOptions(game.appid, res.launch_dll ?? "", res.launch_env ?? []);
          if (!cleared.ok) failures.push(`${game.name}: uninstalled, but the launch options could not be cleaned up`);
        }
        if (res.proton_log) await stopProtonLog(game.appid);
        done.push(game.name);
      } catch (e) {
        failures.push(`${game.name}: ${e}`);
      }
    });
    const title = failures.length ? `Uninstalled from ${done.length} of ${picked.length}` : `Uninstalled from ${plural(done.length, "game")}`;
    notify(title, [done.length && `Uninstalled: ${done.join(", ")}.`, failures.length && `Problems: ${failures.join("; ")}.`].filter(Boolean).join(" "), failures.length > 0);
    invalidateDetails();
    reloadAll();
  }, "reset");
}

export async function deleteAllBackups(files: number, bytes: number) {
  const ok = await confirm(
    "Delete all backups",
    `Deletes ${plural(files, "backed-up file")} (${formatSize(bytes)}) of all games: ` +
      "files of other installs that HDRDeck moved aside, and files removed by Reset game. Uninstall can then no longer put them back.",
    "Delete",
  );
  if (!ok) return;
  await guarded(() =>
    onButton(BUTTON.deleteAllBackups, "Deleting…", async () => {
      const res = await deleteBackups(null);
      invalidateDetails();
      reloadAll();
      return res.ok ? `Deleted ${plural(res.files ?? 0, "file")}` : failed("Could not delete", res.error ?? "Could not delete the backups.");
    }),
    "reset",
  );
}

/**
 * "Install HDR mods": a checklist of the games that have a mod and no HDRDeck install yet. Only
 * the safe ones are ticked; anti-cheat games need a second, explicit yes.
 */
export async function installSeveral(games: GameSummary[], manageLaunchOptions: boolean) {
  const candidates = bulkCandidates(games);
  const appids = await new Promise<number[] | null>((resolve) => {
    showModal(<BulkInstallModal games={candidates} manual={bulkManual(games)} onDone={resolve} />);
  });
  if (!appids?.length) return;
  const picked = candidates.filter((g) => appids.includes(g.appid));
  const risky = picked.filter((g) => g.anticheat.length);
  if (risky.length) {
    const ok = await confirm(
      "Anti-cheat: ban risk",
      `${risky.map((g) => `${g.name} (${g.anticheat.join(", ")})`).join(", ")} ${risky.length === 1 ? "uses" : "use"} anti-cheat. ` +
        "ReShade with add-ons can be blocked or get your account banned in online modes. Only continue if you play these games offline or single-player.",
      "Install anyway",
    );
    if (!ok) return;
  }
  await guarded(async () => {
    const done: string[] = [];
    const failures: string[] = [];
    await forEachInBatch(picked, async (game) => {
      progressSignal.set(inBatch({ appid: game.appid, message: `Installing ${game.name}`, fraction: 0 }));
      try {
        const options = await readLaunchOptions(game.appid);
        // Other mods' files go to a backup (never deleted), as the dialog says.
        const res = await install(game.appid, true, null, false, options);
        if (!res.ok) {
          failures.push(`${game.name}: ${res.error ?? "failed"}`);
          return;
        }
        if (manageLaunchOptions && res.status?.installed && !(await applyLaunchOptions(game.appid, res.previous_launch_dll)).ok) {
          failures.push(`${game.name}: installed, but the launch options could not be set; its page says what to add`);
          return;
        }
        done.push(game.name);
      } catch (e) {
        failures.push(`${game.name}: ${e}`);
      }
    });
    const title = failures.length
      ? `Installed in ${done.length} of ${picked.length}`
      : `Installed in ${plural(done.length, "game")}`;
    notify(title, [done.length && `Installed: ${done.join(", ")}.`, failures.length && `Problems: ${failures.join("; ")}.`].filter(Boolean).join(" "), failures.length > 0);
    invalidateDetails();
    reloadAll();
  }, "games");
}
