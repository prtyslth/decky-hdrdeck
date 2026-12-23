// State shared by the Quick Access panel and the full-screen page. Both can be
// mounted at once, and Steam re-creates the panel whenever it opens or a dialog
// or dropdown shows, so nothing here lives inside a component.
import { Router } from "@decky/ui";
import { toaster } from "@decky/api";
import { useEffect, useState } from "react";
import { GameSummary, NewsItems, Overview } from "./backend";

export const TITLE = "HDRDeck";
export const PAGE_ROUTE = "/hdrdeck";

export interface Signal<T> {
  get(): T;
  set(value: T): void;
  subscribe(listener: () => void): () => void;
}

export function signal<T>(initial: T): Signal<T> {
  let value = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next: T) {
      value = next;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** The current value of a signal; the component re-renders when it changes. */
export function useSignal<T>(s: Signal<T>): T {
  const [value, setValue] = useState(s.get());
  useEffect(() => {
    setValue(s.get()); // it may have changed between the render and now
    return s.subscribe(() => setValue(s.get()));
  }, [s]);
  return value;
}

export interface ProgressEvent {
  appid: number;
  message: string;
  fraction: number | null;
}

/** An action started from the panel or the page is running; every button is locked meanwhile. */
export const running = signal(false);
/** The page that started the running action ("games", "updates", "reset"), so only it shows the progress. */
export const progressOrigin = signal<string | null>(null);
/** New mods, mod updates and broken installs (see news.ts); null until the first check. */
export const newsSignal = signal<NewsItems | null>(null);
export const overviewSignal = signal<Overview | null>(null);
export const gamesSignal = signal<GameSummary[] | null>(null);
/** The game list is being (re)scanned. */
export const scanning = signal(false);
export const progressSignal = signal<ProgressEvent | null>(null);

/** The step of a batch action (install on several games, reset all), or null outside one. */
export const batchSignal = signal<{ index: number; total: number } | null>(null);

/** A progress event as part of the running batch: "(2/7) …" and the overall fraction. */
export function inBatch(event: ProgressEvent): ProgressEvent {
  const batch = batchSignal.get();
  if (!batch || batch.total < 2) return event;
  const step = Math.min(1, Math.max(0, typeof event.fraction === "number" ? event.fraction : 0));
  return {
    ...event,
    message: `(${batch.index + 1}/${batch.total}) ${event.message}`,
    fraction: (batch.index + step) / batch.total,
  };
}

/** Runs `step` for each item with the batch counter set, so every progress row shows it. */
export async function forEachInBatch<T>(items: T[], step: (item: T, index: number) => Promise<void>): Promise<void> {
  try {
    for (const [index, item] of items.entries()) {
      batchSignal.set({ index, total: items.length });
      await step(item, index);
    }
  } finally {
    batchSignal.set(null);
  }
}
/** The game action running now and the button that started it, so that button can show the progress. */
export const activeActionSignal = signal<{ appid: number; button: string } | null>(null);
export const latestReshadeSignal = signal<string | null>(null);
/** How a plugin-wide action ended, when there is more to say than fits a toast or a button's status. */
export interface Outcome {
  title: string;
  text: string;
  /** Something failed; the panel only shows these. */
  problem: boolean;
  /** The page whose action it was, or null for any. */
  page: string | null;
}
export const outcomeSignal = signal<Outcome | null>(null);
/** Bumped after anything changed, so every open view re-reads its game. */
export const dataVersion = signal(0);

export function bumpData() {
  dataVersion.set(dataVersion.get() + 1);
}

/** Steam shows one line of a toast's body: keep `body` short and pass the details as `full`. */
export function notify(body: string, full?: string, problem = true) {
  toaster.toast({ title: TITLE, body });
  if (full) setOutcome(body, full, problem);
}

export function setOutcome(title: string, text: string, problem = true) {
  outcomeSignal.set({ title, text, problem, page: progressOrigin.get() });
}

// Feedback shown below the button that was pressed ("Copied", "Up to date", ...) instead of a
// toast. The button keeps its label. Kept outside components: the panel is re-created meanwhile.
export interface ButtonStatus {
  text: string;
  /** The action is still running. */
  pending: boolean;
}
const buttonStatuses = signal<Record<string, ButtonStatus>>({});
/** Long enough to read a line below the button. */
const STATUS_MS = 6000;
const buttonTimers = new Map<string, ReturnType<typeof setTimeout>>();

/** Shows `text` below button `id` for `ms` (0: until replaced); null takes it away. */
export function setButtonStatus(id: string, text: string | null, ms = STATUS_MS, pending = false) {
  clearTimeout(buttonTimers.get(id));
  buttonTimers.delete(id);
  const next = { ...buttonStatuses.get() };
  if (text === null) Reflect.deleteProperty(next, id);
  else next[id] = { text, pending };
  buttonStatuses.set(next);
  if (text !== null && ms > 0) buttonTimers.set(id, setTimeout(() => setButtonStatus(id, null), ms));
}

export const buttonStatus = (id: string): ButtonStatus | null => buttonStatuses.get()[id] ?? null;

/** What to say below button `id` right now, or null. */
export function useButtonStatus(id: string): ButtonStatus | null {
  return useSignal(buttonStatuses)[id] ?? null;
}

/**
 * Runs an action whose outcome shows below its button: `pending` while it runs, then the returned
 * text for a while (null: nothing, the outcome shows elsewhere).
 */
export async function onButton(id: string, pending: string, action: () => Promise<string | null>) {
  outcomeSignal.set(null);
  setButtonStatus(id, pending, 0, true);
  let result: string | null = "Failed";
  try {
    result = await action();
  } catch (e) {
    setOutcome("Failed", String(e));
  } finally {
    setButtonStatus(id, result);
  }
}

export function ago(ts: number): string {
  if (!ts) return "never";
  const minutes = Math.round((Date.now() / 1000 - ts) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** App id of the game that is running right now, if any. */
export function runningAppId(): number | null {
  try {
    return Number(Router?.MainRunningApp?.appid ?? 0) || null;
  } catch (e) {
    return null;
  }
}

/** A game the user added to Steam themselves; Steam gives those ids with the top bit set. */
export function isShortcut(appid: number): boolean {
  return appid >= 0x80000000;
}

/** When Steam last started a game (epoch seconds), 0 if unknown. */
export function lastPlayed(appid: number): number {
  try {
    return Number((window as any).appStore?.GetAppOverviewByAppID?.(appid)?.rt_last_time_played ?? 0) || 0;
  } catch (e) {
    return 0;
  }
}

/** Whether a game passes the "Only games with an HDR mod" filter (games with mods always do). */
export function hasMod(g: GameSummary): boolean {
  return g.mod_kind !== "none" || g.installed || g.other_mods.length > 0;
}

/**
 * The A press that closes a dialog can also press the button that gets the focus back. Dialog
 * buttons call `closedByPress`; buttons that open a dialog ignore a press right after it.
 */
const REOPEN_GUARD_MS = 600;
let lastClose = 0;

export function closedByPress() {
  lastClose = Date.now();
}

export function isSamePress(): boolean {
  return Date.now() - lastClose < REOPEN_GUARD_MS;
}

/** The Linux version is installed, and the Windows one has a mod. */
export function needsProton(g: GameSummary): boolean {
  return !g.has_exe && !g.installed && g.mod_kind !== "none";
}

/** The game list in groups: HDRDeck installs, other mods, games with a RenoDX or Luma mod, the rest. */
export function groupGames(games: GameSummary[]): [string, GameSummary[]][] {
  const linux = games.filter(needsProton);
  const rest = games.filter((g) => !g.installed && !g.other_mods.length && !needsProton(g));
  const groups: [string, GameSummary[]][] = [
    ["Installed by HDRDeck", games.filter((g) => g.installed)],
    ["Other mods installed", games.filter((g) => !g.installed && g.other_mods.length && !needsProton(g))],
    ["HDR mod available", rest.filter((g) => g.mod_kind !== "none")],
    ["Needs Proton", linux],
    ["Other games", rest.filter((g) => g.mod_kind === "none")],
  ];
  return groups.filter(([, list]) => list.length);
}

/** One line about a game's mods, for lists. */
export function gameStatus(g: GameSummary): string {
  const status = modStatus(g);
  // In every list, so nobody installs into such a game without seeing it.
  return g.anticheat?.length ? `Anti-cheat, ban risk online. ${status}` : status;
}

/** What is installed or available, without the anti-cheat warning. */
export function modStatus(g: GameSummary): string {
  if (needsProton(g)) return `${g.mod_kind === "luma" ? "Luma" : g.mod_kind === "generic" ? "Generic RenoDX" : "RenoDX"} mod for the Windows version`;
  if (!g.has_exe && !g.installed) return "Linux version, no HDR mod";
  if (g.installed) {
    const mod = !g.addon_installed ? [] : [g.addon_kind === "luma" ? "Luma" : "RenoDX"];
    const others = g.other_mods.filter((t) => !t.startsWith("ReShade") && !mod.includes(t));
    const all = [`ReShade ${g.reshade_version ?? ""}`.trim(), ...mod, ...others].join(", ");
    // The user's own RenoDX or Luma mod counts too ("Keep my own RenoDX mod").
    return mod.length || others.some((t) => t === "RenoDX" || t === "Luma") ? all : `${all}. No HDR mod`;
  }
  if (g.other_mods.length) return `Other mods: ${g.other_mods.join(", ")}`;
  if (g.needs_dgvoodoo) return "Luma mod, needs dgVoodoo";
  if (g.mod_kind === "luma") return g.mod_downloadable ? "Luma mod available" : "Luma mod, manual download";
  if (g.mod_kind === "named") return g.mod_downloadable ? "RenoDX mod available" : "RenoDX mod, manual download";
  if (g.mod_kind === "generic") return "Generic RenoDX mod for its engine";
  return "No HDR mod found";
}

/** Where a game is on its way to the Windows version. Kept here: Steam re-creates the panel when a dialog opens. */
export type ProtonStep = { step: "needed"; problem?: string } | { step: "switching"; label: string } | { step: "waiting"; label: string };

export const protonSteps = signal<Record<number, ProtonStep>>({});

export function setProtonStep(appid: number, step: ProtonStep) {
  protonSteps.set({ ...protonSteps.get(), [appid]: step });
}
