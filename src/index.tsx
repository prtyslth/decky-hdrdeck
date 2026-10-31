import {
  ButtonItem,
  DropdownItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
  Router,
  Spinner,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useMemo, useState } from "react";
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
import { GameDetail } from "./GameDetail";

const TITLE = "ReShade + RenoDX";
const small: React.CSSProperties = { fontSize: "12px", lineHeight: "16px", whiteSpace: "pre-wrap" };

// The QAM panel is re-mounted every time it opens; keep a little state around.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
let onlyWithMods = false;
let cachedGames: GameSummary[] | null = null;

interface ProgressEvent {
  appid: number;
  message: string;
  fraction: number | null;
}

function ago(ts: number): string {
  if (!ts) return "never";
  const minutes = Math.round((Date.now() / 1000 - ts) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

function gameLabel(g: GameSummary): string {
  const mark = g.installed ? (g.addon_installed ? "● " : "◐ ") : "";
  const mod = g.mod_kind === "named" ? " ★" : g.mod_kind === "generic" ? " ☆" : "";
  return `${mark}${g.name}${mod}`;
}

function Content() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [games, setGames] = useState<GameSummary[] | null>(cachedGames);
  const [selected, setSelected] = useState<number | null>(lastSelected);
  const [filterMods, setFilterMods] = useState(onlyWithMods);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<ProgressEvent | null>(null);
  const [latestReshade, setLatestReshade] = useState<string | null>(null);

  const reloadGames = async (force = false) => {
    setBusy(true);
    try {
      const list = await listGames(force);
      cachedGames = list;
      setGames(list);
      // Jump to the game that is running right now (once per launched game).
      const runningId = Number(Router.MainRunningApp?.appid ?? 0) || null;
      if (runningId && runningId !== lastAutoSelected && list.some((g) => g.appid === runningId)) {
        lastAutoSelected = runningId;
        lastSelected = runningId;
        setSelected(runningId);
      } else if (lastSelected !== null && !list.some((g) => g.appid === lastSelected)) {
        lastSelected = null;
        setSelected(null);
      }
    } catch (e) {
      toaster.toast({ title: TITLE, body: `Could not list games: ${e}` });
    } finally {
      setBusy(false);
      setProgress(null);
    }
  };

  useEffect(() => {
    const listener = addEventListener<[ProgressEvent]>("rdx_progress", (event) => setProgress(event));
    getOverview().then(setOverview);
    reloadGames(false);
    checkReshade().then((r) => setLatestReshade(r.latest));
    return () => removeEventListener("rdx_progress", listener);
  }, []);

  useEffect(() => {
    if (!busy) setProgress(null);
  }, [busy]);

  const visible = useMemo(
    () => (games ?? []).filter((g) => !filterMods || g.mod_kind !== "none" || g.installed),
    [games, filterMods],
  );

  const changeSetting = async (values: Partial<Settings>) => {
    const next = await setSettings(values);
    setOverview(next);
    if ("show_all_games" in values || "use_rhi_manifest" in values) reloadGames(false);
  };

  const settings = overview?.settings;
  const cachedReshade = overview?.reshade.cached[0];

  return (
    <>
      <PanelSection title="Game">
        {games === null ? (
          <PanelSectionRow>
            <Spinner style={{ height: "32px" }} />
          </PanelSectionRow>
        ) : (
          <>
            <PanelSectionRow>
              <DropdownItem
                label={`${visible.length} game${visible.length === 1 ? "" : "s"}`}
                menuLabel="Select a game"
                strDefaultLabel="Select a game"
                disabled={busy && !selected}
                rgOptions={visible.map((g) => ({ data: g.appid, label: gameLabel(g) }))}
                selectedOption={selected}
                onChange={(o) => {
                  lastSelected = o.data;
                  setSelected(o.data);
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Only games with a RenoDX mod"
                description="★ dedicated mod · ☆ generic engine mod · ● installed"
                checked={filterMods}
                onChange={(v) => {
                  onlyWithMods = v;
                  setFilterMods(v);
                }}
              />
            </PanelSectionRow>
          </>
        )}
        {progress && busy && (
          <PanelSectionRow>
            <ProgressBarWithInfo
              nProgress={progress.fraction !== null ? progress.fraction * 100 : undefined}
              indeterminate={progress.fraction === null}
              sOperationText={progress.message}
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
          busy={busy}
          setBusy={setBusy}
          onChanged={() => {
            getOverview().then(setOverview);
            listGames(false).then((list) => {
              cachedGames = list;
              setGames(list);
            });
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
                description="For Steam Deck OLED / HDR displays with HDR enabled in Steam. Applied on the next install or update."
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
          <Field
            label="ReShade"
            bottomSeparator="none"
            description={<span style={small}>{latestReshade ? `Latest: ${latestReshade}` : "Latest: unknown"}</span>}
          >
            <span style={small}>{cachedReshade ? `Cached ${cachedReshade}` : "Not downloaded yet"}</span>
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await updateReshade();
                toaster.toast({ title: TITLE, body: res.ok ? `ReShade ${res.version} ready` : res.error ?? "Failed" });
                setOverview(await getOverview());
              } finally {
                setBusy(false);
              }
            }}
          >
            Download latest ReShade
          </ButtonItem>
        </PanelSectionRow>
        {(overview?.installed_count ?? 0) > 0 && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const res = await updateAll();
                  const failed = res.results.filter((r) => !r.ok);
                  toaster.toast({
                    title: TITLE,
                    body: failed.length ? `${failed.length} update(s) failed: ${failed[0].error}` : `Updated ${res.results.length} game(s)`,
                  });
                } finally {
                  setBusy(false);
                  reloadGames(false);
                }
              }}
            >
              Update all installed games
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <Field
            label="RenoDX mod list"
            bottomSeparator="none"
            description={
              <span style={small}>
                {overview ? `Updated ${ago(overview.catalog.fetched_at)} (${overview.catalog.source})` : ""}
                {overview?.catalog.error ? `\n⚠ ${overview.catalog.error}` : ""}
              </span>
            }
          >
            <span style={small}>{overview ? `${overview.catalog.mods} mods` : "…"}</span>
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await refreshCatalog();
                setOverview(await getOverview());
              } finally {
                setBusy(false);
              }
              await reloadGames(true);
            }}
          >
            Refresh mod list and rescan games
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={small}>
            Open the ReShade/RenoDX menu in-game with the Home key (bind it to a back button in Steam Input). Single-player only.
          </div>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: "ReShade RenoDX",
  titleView: <div className={staticClasses.Title}>{TITLE}</div>,
  content: <Content />,
  icon: <FaMagic />,
  onDismount() {},
}));
