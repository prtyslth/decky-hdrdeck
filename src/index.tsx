import {
  ButtonItem,
  ConfirmModal,
  DropdownItem,
  DropdownOption,
  Field,
  PanelSection,
  PanelSectionRow,
  Router,
  ToggleField,
  showModal,
  staticClasses,
} from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useMemo, useRef, useState } from "react";
import { FaMagic } from "react-icons/fa";
import {
  GameSummary,
  Overview,
  Settings,
  checkPluginUpdate,
  checkReshade,
  getOverview,
  listGames,
  deleteBackups,
  refreshCatalog,
  resetCandidates,
  setSettings,
  updateAll,
  updateReshade,
} from "./backend";
import { GameDetail, formatSize, invalidateDetails, invalidateModChoices } from "./GameDetail";
import { Collapsible } from "./Collapsible";
import { Progress } from "./Progress";
import { resetAndVerify } from "./reset";
import { copyText } from "./clipboard";
import { readLaunchOptions } from "./launchOptions";

const TITLE = "HDRDeck";

// The QAM panel is re-mounted every time it opens; keep a little state around
// so it does not start from scratch each time.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
let onlyWithMods = false;
let cachedGames: GameSummary[] | null = null;
let cachedOverview: Overview | null = null;
let actionRunning = false;

interface ProgressEvent {
  appid: number;
  message: string;
  fraction: number | null;
}

function notify(body: string) {
  toaster.toast({ title: TITLE, body });
}

/** A dialog with two actions; resolves to "ok", "middle" or null (cancelled). */
function choose(title: string, description: string, ok: string, middle: string): Promise<"ok" | "middle" | null> {
  return new Promise((resolve) => {
    let answered = false;
    const answer = (value: "ok" | "middle" | null) => {
      if (answered) return;
      answered = true;
      resolve(value);
    };
    const modal = showModal(
      <ConfirmModal
        strTitle={title}
        strDescription={description}
        strOKButtonText={ok}
        strMiddleButtonText={middle}
        onOK={() => answer("ok")}
        onMiddleButton={() => {
          answer("middle");
          setTimeout(() => modal?.Close?.(), 0);
        }}
        onCancel={() => answer(null)}
      />,
    );
  });
}

/** Back to Steam's defaults: no launch options, no forced compatibility tool. */
async function resetSteamSettings(appid: number): Promise<boolean> {
  let changed = false;
  const options = await readLaunchOptions(appid);
  if (options) {
    SteamClient.Apps.SetAppLaunchOptions(appid, "");
    changed = true;
  }
  try {
    SteamClient.Apps.SpecifyCompatTool(appid, "");
  } catch (e) {
    console.error("[HDRDeck] SpecifyCompatTool failed", e);
  }
  return changed;
}

async function copyInstallUrl(url: string) {
  notify((await copyText(url)) ? "Install URL copied" : `Could not copy. The URL is ${url}`);
}

function confirm(title: string, description: string, ok: string): Promise<boolean> {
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

function ago(ts: number): string {
  if (!ts) return "never";
  const minutes = Math.round((Date.now() / 1000 - ts) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

/** Steam-style grouped game list: HDRDeck installs, other mods, games with a RenoDX mod, the rest. */
function gameOptions(games: GameSummary[]): DropdownOption[] {
  const option = (g: GameSummary) => ({ data: g.appid, label: g.name });
  const rest = games.filter((g) => !g.installed && !g.other_mods.length);
  const groups: [string, GameSummary[]][] = [
    ["Installed by HDRDeck", games.filter((g) => g.installed)],
    ["Other mods installed", games.filter((g) => !g.installed && g.other_mods.length)],
    ["RenoDX mod available", rest.filter((g) => g.mod_kind !== "none")],
    ["Other games", rest.filter((g) => g.mod_kind === "none")],
  ];
  const used = groups.filter(([, list]) => list.length);
  if (used.length === 1) return used[0][1].map(option);
  return used.map(([label, list]) => ({ label, options: list.map(option) }));
}

/** App id of the game that is running right now, if any. */
function runningAppId(): number | null {
  try {
    return Number(Router?.MainRunningApp?.appid ?? 0) || null;
  } catch (e) {
    return null;
  }
}

function Content() {
  const [overview, setOverview] = useState<Overview | null>(cachedOverview);
  const [games, setGames] = useState<GameSummary[] | null>(cachedGames);
  const [selected, setSelected] = useState<number | null>(lastSelected);
  const [filterMods, setFilterMods] = useState(onlyWithMods);
  /** An action started from this panel is running. */
  const [busy, setBusyState] = useState(false);
  // Remembered outside the component: an action keeps running when the panel is
  // closed or re-created, and the new panel must not offer the buttons meanwhile.
  const setBusy = (value: boolean) => {
    actionRunning = value;
    if (alive.current) setBusyState(value);
  };
  /** The backend is still busy with an action started before the panel was (re)opened. */
  const [remoteBusy, setRemoteBusy] = useState(actionRunning);
  const [scanning, setScanning] = useState(false);
  const [progress, setProgress] = useState<ProgressEvent | null>(null);
  const [latestReshade, setLatestReshade] = useState<string | null>(cachedOverview?.reshade.latest ?? null);
  const [refresh, setRefresh] = useState(0);
  const alive = useRef(true);

  const select = (appid: number | null) => {
    lastSelected = appid;
    setSelected(appid);
  };

  const loadOverview = async (): Promise<Overview | null> => {
    try {
      const next = await getOverview();
      cachedOverview = next;
      if (alive.current) setOverview(next);
      return next;
    } catch (e) {
      console.error("[HDRDeck] get_overview failed", e);
      return null;
    }
  };

  /** Re-reads the game list. `force` rescans every game folder. */
  const loadGames = async (force = false) => {
    if (force || cachedGames === null) setScanning(true);
    try {
      const list = await listGames(force);
      cachedGames = list;
      if (!alive.current) return;
      setGames(list);
      // Jump to the game that is running right now (once per launched game).
      const running = runningAppId();
      if (running && running !== lastAutoSelected && list.some((g) => g.appid === running)) {
        lastAutoSelected = running;
        select(running);
      } else if (lastSelected !== null && !list.some((g) => g.appid === lastSelected)) {
        select(null);
      }
    } catch (e) {
      notify(`Could not list games: ${e}`);
    } finally {
      if (alive.current) {
        setScanning(false);
        setProgress(null);
      }
    }
  };

  const reloadAll = () => {
    loadOverview();
    loadGames();
    setRefresh((n) => n + 1);
  };

  useEffect(() => {
    alive.current = true;
    const onProgress = addEventListener<[ProgressEvent]>("hdrdeck_progress", (event) => setProgress(event));
    // The backend refreshed the mod list in the background.
    const onCatalog = addEventListener<[unknown]>("hdrdeck_catalog", () => {
      invalidateModChoices();
      reloadAll();
    });
    loadOverview().then((o) => {
      if (o?.busy && alive.current) setRemoteBusy(true);
    });
    loadGames();
    checkReshade(false)
      .then((r) => alive.current && setLatestReshade(r.latest))
      .catch(() => undefined);
    checkPluginUpdate(false)
      .then(() => loadOverview())
      .catch(() => undefined);
    return () => {
      alive.current = false;
      removeEventListener("hdrdeck_progress", onProgress);
      removeEventListener("hdrdeck_catalog", onCatalog);
    };
  }, []);

  // An install that was started before the panel was closed keeps running in
  // the backend; wait for it instead of offering the buttons again.
  useEffect(() => {
    if (!remoteBusy) return;
    const timer = setInterval(async () => {
      const o = await loadOverview();
      if (o && !o.busy && !actionRunning && alive.current) {
        setRemoteBusy(false);
        reloadAll();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [remoteBusy]);

  const locked = busy || remoteBusy;

  useEffect(() => {
    if (!locked && !scanning) setProgress(null);
  }, [locked, scanning]);

  const visible = useMemo(
    () => (games ?? []).filter((g) => !filterMods || g.mod_kind !== "none" || g.installed || g.other_mods.length > 0),
    [games, filterMods],
  );

  /** Runs a settings-level action with the buttons locked. */
  const guarded = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (e) {
      notify(`Failed: ${e}`);
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  const changeSetting = async (values: Partial<Settings>) => {
    try {
      const next = await setSettings(values);
      cachedOverview = next;
      setOverview(next);
      if ("show_all_games" in values || "use_rhi_manifest" in values) loadGames();
      setRefresh((n) => n + 1);
    } catch (e) {
      notify(`Could not save the setting: ${e}`);
    }
  };

  const resetAll = () =>
    guarded(async () => {
      const games = await resetCandidates();
      const modded = games.filter((g) => g.modded);
      const plural = (n: number) => `${n} game${n === 1 ? "" : "s"}`;
      const names = modded.map((g) => g.name);
      const choice = await choose(
        "Reset all games",
        (modded.length
          ? `Removes ReShade, RenoDX and every other mod (OptiScaler, HelixSR, Luma, DXVK, dgVoodoo, Special K, ENB, ASI loaders) ` +
            `from ${plural(modded.length)}: ${names.slice(0, 8).join(", ")}${names.length > 8 ? ", …" : ""}. ` +
            "Settings made in those mods are lost; removed files are moved to HDRDeck's data folder, and Steam verifies those games. "
          : "No game has mods installed. ") +
          `"Reset everything" also clears the launch options and the forced compatibility tool (Proton version) of all ${plural(games.length)} installed, ` +
          "so they run with Steam's defaults. This cannot be undone.",
        "Reset everything",
        "Mods only",
      );
      if (!choice) return;
      const everything = choice === "ok";
      let failed = 0;
      let cleared = 0;
      const todo = everything ? games : modded;
      for (const [i, game] of todo.entries()) {
        setProgress({ appid: game.appid, message: `Resetting ${game.name}`, fraction: i / Math.max(1, todo.length) });
        if (game.modded) {
          const outcome = await resetAndVerify(game.appid, !!settings?.manage_launch_options).catch(() => null);
          if (!outcome?.ok) failed += 1;
        }
        if (everything && (await resetSteamSettings(game.appid).catch(() => false))) cleared += 1;
      }
      notify(
        [
          failed ? `Removed mods from ${modded.length - failed} of ${plural(modded.length)}, ${failed} failed` : `Removed mods from ${plural(modded.length)}`,
          everything && `cleared the launch options of ${plural(cleared)} and reset all compatibility tools`,
        ]
          .filter(Boolean)
          .join(", "),
      );
      invalidateDetails();
      reloadAll();
    });

  const settings = overview?.settings;
  const pluginUpdate = overview?.plugin_update;
  const cachedReshade = overview?.reshade.cached[0];
  const showProgress = (locked || scanning) && (progress || remoteBusy);

  return (
    <>
      <PanelSection title="Game">
        {games === null ? (
          <Progress label="Looking for games…" />
        ) : games.length === 0 ? (
          <PanelSectionRow>
            <Field
              label="No Windows games found"
              description="Games that run natively on Linux cannot use ReShade. Force Proton in their compatibility settings."
            />
          </PanelSectionRow>
        ) : (
          <>
            <PanelSectionRow>
              <DropdownItem
                layout="below"
                label={`${visible.length} game${visible.length === 1 ? "" : "s"}`}
                menuLabel="Select a game"
                strDefaultLabel="Select a game"
                rgOptions={gameOptions(visible)}
                selectedOption={selected}
                onChange={(o) => select(o.data)}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Only games with a RenoDX mod"
                description="Games with mods installed stay in the list"
                checked={filterMods}
                onChange={(v) => {
                  onlyWithMods = v;
                  setFilterMods(v);
                }}
              />
            </PanelSectionRow>
          </>
        )}
        {showProgress && (
          <Progress
            label={progress?.message ?? overview?.busy ?? (scanning && !locked ? "Scanning games…" : "Working…")}
            fraction={progress?.fraction}
          />
        )}
      </PanelSection>

      {selected !== null && settings && overview && (
        <GameDetail
          key={selected}
          appid={selected}
          settings={settings}
          downloadsDir={overview.downloads_dir}
          locked={locked}
          setBusy={setBusy}
          refresh={refresh}
          onChanged={() => {
            loadOverview();
            loadGames();
          }}
        />
      )}

      <PanelSection title="HDRDeck">
        {pluginUpdate?.update_available && (
          <>
            <PanelSectionRow>
              <Field
                label="HDRDeck update available"
                description={`Version ${pluginUpdate.latest} is out (you have ${pluginUpdate.current}). Install it in Decky's settings: Developer, Install Plugin from URL.`}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => copyInstallUrl(pluginUpdate.install_url)}>
                Copy install URL
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
        <Collapsible
          id="updates"
          label="Updates"
          description={[
            cachedReshade ? `ReShade ${cachedReshade}` : "ReShade not downloaded",
            latestReshade && latestReshade !== cachedReshade ? `${latestReshade} available` : "",
            overview ? `${overview.catalog.mods} RenoDX mods` : "",
          ]
            .filter(Boolean)
            .join(", ")}
        >
          <PanelSectionRow>
            <Field label="ReShade" description={latestReshade ? `Latest version: ${latestReshade}` : undefined}>
              {cachedReshade ?? "Not downloaded"}
            </Field>
          </PanelSectionRow>
          {(!cachedReshade || (latestReshade !== null && latestReshade !== cachedReshade)) && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={locked}
                onClick={() =>
                  guarded(async () => {
                    const res = await updateReshade();
                    notify(res.ok ? `ReShade ${res.version} is ready` : res.error ?? "Download failed");
                    await loadOverview();
                  })
                }
              >
                Download latest ReShade
              </ButtonItem>
            </PanelSectionRow>
          )}
          {(overview?.installed_count ?? 0) > 0 && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={locked}
                onClick={() =>
                  guarded(async () => {
                    const res = await updateAll();
                    const failed = res.results.filter((r) => !r.ok);
                    notify(
                      failed.length
                        ? `${failed.length} of ${res.results.length} updates failed. ${failed[0].name}: ${failed[0].error}`
                        : `Updated ${res.results.length} game${res.results.length === 1 ? "" : "s"}`,
                    );
                    reloadAll();
                  })
                }
              >
                Update all installed games
              </ButtonItem>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <Field label="RenoDX mod list" description={overview ? `Updated ${ago(overview.catalog.fetched_at)}` : undefined}>
              {overview ? `${overview.catalog.mods} mods` : ""}
            </Field>
          </PanelSectionRow>
          {overview?.catalog.error && (
            <PanelSectionRow>
              <Field label="Mod list update failed" description={overview.catalog.error} />
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={locked || scanning}
              onClick={() =>
                guarded(async () => {
                  await refreshCatalog();
                  invalidateModChoices();
                  await loadOverview();
                  await loadGames(true);
                  setRefresh((n) => n + 1);
                  checkReshade(true)
                    .then((r) => alive.current && setLatestReshade(r.latest))
                    .catch(() => undefined);
                })
              }
            >
              Refresh mod list and rescan games
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <Field
              label="HDRDeck"
              description={
                pluginUpdate?.latest
                  ? pluginUpdate.update_available
                    ? `Version ${pluginUpdate.latest} is available`
                    : "Up to date"
                  : pluginUpdate?.error
                    ? `Could not check for updates: ${pluginUpdate.error}`
                    : undefined
              }
            >
              {overview?.version ?? ""}
            </Field>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={locked}
              onClick={() =>
                guarded(async () => {
                  const res = await checkPluginUpdate(true);
                  notify(
                    res.update_available
                      ? `HDRDeck ${res.latest} is available`
                      : res.latest
                        ? "HDRDeck is up to date"
                        : `Could not check for updates: ${res.error}`,
                  );
                  await loadOverview();
                })
              }
            >
              Check for HDRDeck updates
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              description={pluginUpdate?.install_url}
              onClick={() => pluginUpdate && copyInstallUrl(pluginUpdate.install_url)}
            >
              Copy install URL
            </ButtonItem>
          </PanelSectionRow>
        </Collapsible>
        <Collapsible id="settings" label="Settings">
          {settings && (
            <>
              <PanelSectionRow>
                <ToggleField
                  label="Set Steam launch options"
                  description="Adds WINEDLLOVERRIDES when ReShade's DLL name needs it (dinput8, opengl32, …). dxgi, d3d9, d3d11 and d3d12 load without it."
                  checked={settings.manage_launch_options}
                  onChange={(v) => changeSetting({ manage_launch_options: v })}
                />
              </PanelSectionRow>
              <PanelSectionRow>
                <ToggleField
                  label="Use RHI game fixes"
                  description="Name mappings, install folders and API hints from RHI's public manifest"
                  checked={settings.use_rhi_manifest}
                  onChange={(v) => changeSetting({ use_rhi_manifest: v })}
                />
              </PanelSectionRow>
              <PanelSectionRow>
                <ToggleField
                  label="Show games without a Windows .exe"
                  checked={settings.show_all_games}
                  onChange={(v) => changeSetting({ show_all_games: v })}
                />
              </PanelSectionRow>
            </>
          )}
        </Collapsible>
        <Collapsible id="plugin-advanced" label="Advanced">
          <PanelSectionRow>
            <Field
              label="Reset all games"
              description="Removes ReShade, RenoDX and all other mods from every game and lets Steam verify their files. Can also clear every game's launch options and forced Proton version. Use it only to start over completely."
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked || scanning} onClick={resetAll}>
              Reset all games
            </ButtonItem>
          </PanelSectionRow>
          {(overview?.backups.files ?? 0) > 0 && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={locked}
                description={`${overview!.backups.files} files, ${formatSize(overview!.backups.bytes)}`}
                onClick={() =>
                  guarded(async () => {
                    const ok = await confirm(
                      "Delete all backups",
                      `Deletes ${overview!.backups.files} backed-up files (${formatSize(overview!.backups.bytes)}) of all games: ` +
                        "files of other installs that HDRDeck moved aside, and files removed by Reset game. Uninstall can then no longer put them back.",
                      "Delete",
                    );
                    if (!ok) return;
                    const res = await deleteBackups(null);
                    notify(res.ok ? `Deleted ${res.files} backed-up files` : res.error ?? "Could not delete the backups");
                    invalidateDetails();
                    reloadAll();
                  })
                }
              >
                Delete all backups
              </ButtonItem>
            </PanelSectionRow>
          )}
        </Collapsible>
        <Collapsible id="help" label="Help">
          <PanelSectionRow>
            <Field
              label="In-game menu"
              description="Press Home to open ReShade and RenoDX. Bind Home to a back button in the game's controller layout."
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <Field label="Online games" description="ReShade add-ons can trigger anti-cheat. Use them in single-player only." />
          </PanelSectionRow>
          {overview && (
            <PanelSectionRow>
              <Field label="Version">{overview.version}</Field>
            </PanelSectionRow>
          )}
        </Collapsible>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: TITLE,
  titleView: <div className={staticClasses.Title}>{TITLE}</div>,
  content: <Content />,
  icon: <FaMagic />,
  onDismount() {},
}));
