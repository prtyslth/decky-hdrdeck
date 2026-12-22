// Loading and locking shared by the Quick Access panel and the full-screen page.
import { addEventListener, removeEventListener } from "@decky/api";
import { useEffect, useRef, useState } from "react";
import { GameSummary, Overview, Settings, checkPluginUpdate, checkReshade, getOverview, listGames, setSettings } from "./backend";
import { invalidateDetails, invalidateModChoices } from "./GameDetail";
import {
  ProgressEvent,
  bumpData,
  dataVersion,
  inBatch,
  gamesSignal,
  lastActionSignal,
  latestReshadeSignal,
  notify,
  overviewSignal,
  progressOrigin,
  progressSignal,
  running,
  scanning,
  useSignal,
} from "./store";

export async function loadOverview(): Promise<Overview | null> {
  try {
    const next = await getOverview();
    overviewSignal.set(next);
    return next;
  } catch (e) {
    console.error("[HDRDeck] get_overview failed", e);
    return null;
  }
}

/** Re-reads the game list. `force` rescans every game folder. */
export async function loadGames(force = false): Promise<void> {
  if (force || gamesSignal.get() === null) scanning.set(true);
  try {
    gamesSignal.set(await listGames(force));
  } catch (e) {
    notify("Could not list games", `Could not list games: ${e}`);
  } finally {
    scanning.set(false);
    progressSignal.set(null);
  }
}

export function reloadAll() {
  loadOverview();
  loadGames();
  bumpData();
}

export function checkReshadeVersion(force: boolean) {
  checkReshade(force)
    .then((r) => latestReshadeSignal.set(r.latest))
    .catch(() => undefined);
}

/** Runs an action with every button locked, in the panel and the page alike. */
export async function guarded(action: () => Promise<void>, origin: string | null = null) {
  progressOrigin.set(origin);
  running.set(true);
  try {
    await action();
  } catch (e) {
    notify("Action failed", `Failed: ${e}`);
  } finally {
    // Always: the view may have been closed or re-created meanwhile (e.g. while a dialog was open).
    running.set(false);
    progressOrigin.set(null);
  }
}

export async function changeSetting(values: Partial<Settings>) {
  try {
    overviewSignal.set(await setSettings(values));
    if ("experimental" in values) {
      invalidateModChoices();
      invalidateDetails();
    }
    if ("experimental" in values || "show_all_games" in values || "use_rhi_manifest" in values) loadGames();
    bumpData();
  } catch (e) {
    notify("Could not save the setting", `Could not save the setting: ${e}`);
  }
}

export interface Deck {
  overview: Overview | null;
  games: GameSummary[] | null;
  /** An action is running (here, in the other view, or in the backend); actions are disabled. */
  locked: boolean;
  scanning: boolean;
  /** What a progress row should say right now, or null for no progress row. */
  progressLabel: string | null;
  /** Which page started the running action (see progressOrigin). */
  progressOrigin: string | null;
  progressFraction: number | null;
  latestReshade: string | null;
  lastAction: string | null;
  /** Changes whenever views should re-read their game. */
  version: number;
  setBusy: (busy: boolean) => void;
}

let mounted = 0;
let listeners: { progress: unknown; catalog: unknown } | null = null;

function subscribeEvents() {
  if (mounted++ > 0) return;
  listeners = {
    // A bar never shows more than 100%, whatever the backend sends.
    progress: addEventListener<[ProgressEvent]>("hdrdeck_progress", (event) =>
      progressSignal.set(
        inBatch(typeof event.fraction === "number" ? { ...event, fraction: Math.min(1, Math.max(0, event.fraction)) } : event),
      ),
    ),
    // The backend refreshed the mod list in the background.
    catalog: addEventListener<[unknown]>("hdrdeck_catalog", () => {
      invalidateModChoices();
      reloadAll();
    }),
  };
}

function unsubscribeEvents() {
  if (--mounted > 0 || !listeners) return;
  removeEventListener("hdrdeck_progress", listeners.progress as any);
  removeEventListener("hdrdeck_catalog", listeners.catalog as any);
  listeners = null;
}

export function useDeck(): Deck {
  const origin = useSignal(progressOrigin);
  const overview = useSignal(overviewSignal);
  const games = useSignal(gamesSignal);
  const busy = useSignal(running);
  const isScanning = useSignal(scanning);
  const progress = useSignal(progressSignal);
  const latestReshade = useSignal(latestReshadeSignal) ?? overview?.reshade.latest ?? null;
  const lastAction = useSignal(lastActionSignal);
  const version = useSignal(dataVersion);
  /** The backend is still busy with an action started before this view opened. */
  const [remoteBusy, setRemoteBusy] = useState(false);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    subscribeEvents();
    loadOverview().then((o) => {
      // Busy without an action of ours: started before the frontend was (re)loaded.
      if (o?.busy && !running.get() && alive.current) setRemoteBusy(true);
    });
    loadGames();
    checkReshadeVersion(false);
    checkPluginUpdate(false)
      .then(() => loadOverview())
      .catch(() => undefined);
    return () => {
      alive.current = false;
      unsubscribeEvents();
    };
  }, []);

  // An install started before the view was closed keeps running in the
  // backend; wait for it instead of offering the buttons again.
  useEffect(() => {
    if (!remoteBusy) return;
    const timer = setInterval(async () => {
      const o = await loadOverview();
      if (o && !o.busy && !running.get() && alive.current) {
        setRemoteBusy(false);
        reloadAll();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [remoteBusy]);

  const locked = busy || remoteBusy;
  useEffect(() => {
    if (!locked && !isScanning) progressSignal.set(null);
  }, [locked, isScanning]);

  const showProgress = (locked || isScanning) && (progress !== null || remoteBusy);
  return {
    overview,
    games,
    locked,
    scanning: isScanning,
    progressLabel: showProgress
      ? progress?.message ?? overview?.busy ?? (isScanning && !locked ? "Scanning games…" : "Working…")
      : null,
    progressFraction: showProgress ? progress?.fraction ?? null : null,
    latestReshade,
    lastAction,
    version,
    progressOrigin: origin,
    setBusy: (value: boolean) => {
      progressOrigin.set(value ? "games" : null);
      running.set(value);
    },
  };
}
