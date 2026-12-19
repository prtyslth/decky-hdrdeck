import {
  ButtonItem,
  DropdownItem,
  DropdownOption,
  Field,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
  Router,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useMemo, useRef, useState } from "react";
import { FaMagic } from "react-icons/fa";
import {
  GameSummary,
  Overview,
  Settings,
  checkReshade,
  getOverview,
  listGames,
  refreshCatalog,
  setSettings,
  updateAll,
  updateReshade,
} from "./backend";
import { GameDetail, invalidateModChoices } from "./GameDetail";

const TITLE = "HDRDeck";

// The QAM panel is re-mounted every time it opens; keep a little state around
// so it does not start from scratch each time.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
let onlyWithMods = false;
let cachedGames: GameSummary[] | null = null;
let cachedOverview: Overview | null = null;

interface ProgressEvent {
  appid: number;
  message: string;
  fraction: number | null;
}

function notify(body: string) {
  toaster.toast({ title: TITLE, body });
}

function ago(ts: number): string {
  if (!ts) return "never";
  const minutes = Math.round((Date.now() / 1000 - ts) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

/** Steam-style grouped game list: installed first, then games with a mod, then the rest. */
function gameOptions(games: GameSummary[]): DropdownOption[] {
  const option = (g: GameSummary) => ({ data: g.appid, label: g.name });
  const groups: [string, GameSummary[]][] = [
    ["Installed", games.filter((g) => g.installed)],
    ["RenoDX mod available", games.filter((g) => !g.installed && g.mod_kind !== "none")],
    ["Other games", games.filter((g) => !g.installed && g.mod_kind === "none")],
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
  const [busy, setBusy] = useState(false);
  /** The backend is still busy with an action started before the panel was (re)opened. */
  const [remoteBusy, setRemoteBusy] = useState(false);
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
      if (o && !o.busy && alive.current) {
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
    () => (games ?? []).filter((g) => !filterMods || g.mod_kind !== "none" || g.installed),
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

  const settings = overview?.settings;
  const cachedReshade = overview?.reshade.cached[0];
  const showProgress = (locked || scanning) && (progress || remoteBusy);

  return (
    <>
      <PanelSection title="Game">
        {games === null ? (
          <PanelSectionRow>
            <ProgressBarWithInfo indeterminate sOperationText="Looking for games…" />
          </PanelSectionRow>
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
          <PanelSectionRow>
            <ProgressBarWithInfo
              nProgress={progress && progress.fraction !== null ? progress.fraction * 100 : undefined}
              indeterminate={!progress || progress.fraction === null}
              sOperationText={progress?.message ?? overview?.busy ?? "Working…"}
            />
          </PanelSectionRow>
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

      <PanelSection title="Settings">
        {settings && (
          <>
            <PanelSectionRow>
              <ToggleField
                label="Set Steam launch options"
                description={'Adds WINEDLLOVERRIDES="dxgi=n,b" (or d3d9, …) so Proton loads ReShade'}
                checked={settings.manage_launch_options}
                onChange={(v) => changeSetting({ manage_launch_options: v })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Enable HDR output (DXVK_HDR=1)"
                description="For Steam Deck OLED / HDR displays with HDR enabled in Steam. Installed games show a button to fix their launch options."
                checked={settings.dxvk_hdr}
                onChange={(v) => changeSetting({ dxvk_hdr: v })}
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
      </PanelSection>

      <PanelSection title="Help">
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
