import { ButtonItem, ConfirmModal, DropdownOption, Navigation, ProgressBar, showModal } from "@decky/ui";
import { Dropdown } from "./Dropdown";
import { openFilePicker, toaster } from "@decky/api";
import { ReactNode, useEffect, useRef, useState } from "react";
import {
  ActionResult,
  Compat,
  checkLog,
  deleteBackups,
  GameDetail as Detail,
  Settings,
  getCompat,
  getGame,
  getModChoices,
  hdrAnswered,
  install,
  installAddonOnly,
  launchOptionsOk,
  LogCheck,
  Match,
  removeAddon,
  setGamePrefs,
  uninstall,
  update,
} from "./backend";
import { applyLaunchOptions, clearLaunchOptions, readLaunchOptions, startProtonLog, stopProtonLog } from "./launchOptions";
import { Collapsible } from "./Collapsible";
import { Info, PRIMARY_CLASS, Row, Section, useSurface } from "./layout";
import { NeedsProton } from "./NeedsProton";
import { Progress } from "./Progress";
import { ResetOptions, resetWithOptions } from "./reset";
import { ResetGameModal } from "./ResetGameModal";
import { activeActionSignal, buttonStatus, isSamePress, isShortcut, lastPlayed, onButton, progressSignal, setButtonStatus, useButtonStatus, useSignal } from "./store";

/** The mod list for the "HDR mod" dropdown, one group per kind of mod. */
function modGroups(choices: { data: string; label: string }[]): DropdownOption[] {
  const isLuma = (c: { data: string }) => c.data.startsWith("luma:") || c.data.startsWith("luma-generic:");
  const groups: DropdownOption[] = [];
  const renodx = choices.filter((c) => !isLuma(c));
  const luma = choices.filter(isLuma).map((c) => ({ data: c.data, label: c.label.replace(/^Luma: /, "") }));
  if (renodx.length) groups.push({ label: `RenoDX mods (${renodx.length})`, options: renodx });
  if (luma.length) groups.push({ label: `Luma mods (${luma.length})`, options: luma });
  return groups;
}

let cachedModChoices: { data: string; label: string }[] | null = null;
// Steam re-creates the Quick Access panel when a dropdown menu opens or the
// menu is reopened; keep what the user sees outside the component.
const cachedDetails = new Map<number, Detail>();
/** Other plugins' launchers in each game's launch options (MAKO, lsfg-vk, Decky Framegen). */
const cachedCompat = new Map<number, Compat>();
/** What went wrong in a game's last action, or what else to know; toasts only have room for a short line. */
interface GameNote {
  label: string;
  text: string;
}
const gameNotes = new Map<number, GameNote>();

/** When a game is left: its note was read, or is still true and comes back with the next try. */
export function forgetNotes() {
  gameNotes.clear();
}

// The last "Check last launch" result per game (the panel re-mounts often).
const logChecks = new Map<number, LogCheck>();

/** Games whose "Did HDR work?" was answered with No, until something is installed or changed. */
const saidNo = new Set<number>();

/** Forgets the remembered game details, e.g. after every game was reset. */
export function invalidateDetails() {
  cachedDetails.clear();
  cachedCompat.clear();
}

/** Called when the mod lists were refreshed, so the "HDR mod" dropdown is rebuilt. */
export function invalidateModChoices() {
  cachedModChoices = null;
}

/** Mod files listed one per row under Details; the rest are summed up. */
const MAX_FILE_ROWS = 12;

function truncate(text: string, max = 280): string {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}

const RECORDING = "On. Start the game once, then check again.";

const HDR_CHOICE_HELP =
  "Check that the game's own HDR setting matches In-game HDR above. If it does, try the other option there and restart the game.";
const NO_HDR_HELP =
  "Some mods need the game's own HDR turned on, others need it off. The mod's page says which; try the other setting and restart the game.";

/** The match reasons the backend reports, as sentences. */
const MATCH_REASONS: Record<string, string> = {
  "exact name": "Found by the game's name",
  "name variant": "Found by the game's name",
  "edition variant": "Found by the game's name (other edition)",
  "listed on the wiki": "Listed for this game on the RenoDX wiki",
  "engine detected": "Generic mod for the game's engine",
  "RHI name mapping": "Found through RHI's game list",
  "chosen by you": "Chosen by you",
  "disabled by you": "Turned off by you",
  "keeping your own": "You keep the RenoDX mod you installed yourself",
  installed: "Installed, so Automatic keeps it",
};

function reasonText(match: Match): string {
  if (match.kind === "luma" && match.reason === "listed on the wiki") return "Listed for this game on the Luma wiki";
  return MATCH_REASONS[match.reason] ?? "";
}

/** Reasons that change what to expect of the mod; how a listed mod was found is a detail. */
const TELLING_REASONS = ["engine detected", "disabled by you", "keeping your own"];

/** "Luma" or "RenoDX", for labels and messages. */
function modWord(kind: string | null | undefined): string {
  return kind === "luma" ? "Luma" : "RenoDX";
}

export function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(bytes < 100 * 1024 * 1024 ? 1 : 0)} MB`;
}

/** What to do with files of another install: keep a backup, delete them, or cancel (null). */
type Conflicts = "backup" | "delete" | null;

function askConflicts(description: string): Promise<Conflicts> {
  return new Promise((resolve) => {
    let answered = false;
    const answer = (value: Conflicts) => {
      if (answered) return;
      answered = true;
      resolve(value);
    };
    const modal = showModal(
      <ConfirmModal
        strTitle="Existing files found"
        strDescription={description}
        strOKButtonText="Move to backup"
        strMiddleButtonText="Delete them"
        onOK={() => answer("backup")}
        onMiddleButton={() => {
          answer("delete");
          setTimeout(() => modal?.Close?.(), 0);
        }}
        onCancel={() => answer(null)}
      />,
    );
  });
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

interface Props {
  appid: number;
  settings: Settings;
  downloadsDir: string;
  /** An install/update is running; actions are disabled meanwhile. */
  locked: boolean;
  setBusy: (busy: boolean) => void;
  /** Changes whenever the parent wants the details re-read (e.g. mod list updated). */
  refresh: number;
  onChanged: () => void;
}

export function GameDetail({ appid, settings, downloadsDir, locked, setBusy, refresh, onChanged }: Props) {
  // In the Quick Access panel: one main button, the rarer ones under Advanced options, no Details.
  const compact = useSurface() === "panel";
  const [detail, setDetailState] = useState<Detail | null>(cachedDetails.get(appid) ?? null);
  const [error, setError] = useState<string | null>(null);
  const setDetail = (d: Detail) => {
    cachedDetails.set(appid, d);
    setDetailState(d);
  };
  const [modChoices, setModChoices] = useState(cachedModChoices);
  const [gameNote, setGameNote] = useState(gameNotes.get(appid) ?? null);
  const [launchOk, setLaunchOk] = useState<boolean | null>(null);
  const [compat, setCompat] = useState<Compat | null>(cachedCompat.get(appid) ?? null);
  const alive = useRef(true);
  // Quick actions show their outcome below their button instead of in a toast.
  const buttonId = {
    fix: `fix-launch-${appid}`,
    rescan: `rescan-${appid}`,
    backups: `delete-backups-${appid}`,
    log: `check-log-${appid}`,
    record: `record-log-${appid}`,
    update: `update-${appid}`,
  };
  const fixStatus = useButtonStatus(buttonId.fix);
  const rescanStatus = useButtonStatus(buttonId.rescan);
  const backupsStatus = useButtonStatus(buttonId.backups);
  const logStatus = useButtonStatus(buttonId.log);
  const recordStatus = useButtonStatus(buttonId.record);
  const updateStatus = useButtonStatus(buttonId.update);
  const [logCheck, setLogCheck] = useState(logChecks.get(appid) ?? null);
  // Which answer to "Did HDR work?" was pressed: that button becomes "Check last launch" and keeps the focus.
  const [answer, setAnswer] = useState<"yes" | "no" | null>(null);
  // Findings from before an install, update or reset no longer apply.
  const clearLogCheck = () => {
    logChecks.delete(appid);
    saidNo.delete(appid);
    setButtonStatus(buttonId.record, null);
    if (!alive.current) return;
    setLogCheck(null);
    setAnswer(null);
  };
  // The button that started the running action shows its progress, so it is in view where the focus is.
  const active = useSignal(activeActionSignal);
  const progress = useSignal(progressSignal);
  const startAction = (button: string) => activeActionSignal.set({ appid, button });
  const endAction = () => activeActionSignal.set(null);
  const isActive = (button: string) => active?.appid === appid && active.button === button;
  const fraction = progress?.appid === appid && typeof progress.fraction === "number" ? progress.fraction : null;
  const progressText = (progress?.appid === appid ? progress.message : null) ?? "Working…";
  /** Below a button: the progress while its action runs, else `text`. The button keeps its label. */
  const below = (button: string, text?: string) =>
    isActive(button) ? (
      <>
        <div>{progressText.replace(/^.*?: /, "") + (fraction !== null ? ` ${Math.round(fraction * 100)}%` : "")}</div>
        <ProgressBar indeterminate={fraction === null} nProgress={fraction !== null ? Math.round(fraction * 100) : undefined} />
      </>
    ) : (
      text
    );

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = async (rescan = false) => {
    try {
      const d = await getGame(appid, rescan);
      const options = await readLaunchOptions(appid);
      const ok = d.status.installed && options !== null ? await launchOptionsOk(appid, options) : null;
      let c: Compat | null = null;
      try {
        c = await getCompat(appid, options);
      } catch (e) {
        console.error("[HDRDeck] get_compat failed", e);
      }
      if (!alive.current) return;
      setError(null);
      setDetail(d);
      // An action started from an earlier panel (closed meanwhile) reports here.
      setGameNote(gameNotes.get(appid) ?? null);
      setLaunchOk(ok);
      if (c) cachedCompat.set(appid, c);
      else cachedCompat.delete(appid);
      setCompat(c);
    } catch (e) {
      if (alive.current) setError(String(e));
    }
  };

  useEffect(() => {
    load();
  }, [appid, refresh]);

  useEffect(() => {
    if (cachedModChoices) {
      setModChoices(cachedModChoices);
      return;
    }
    getModChoices()
      .then((choices) => {
        cachedModChoices = choices.map((c) => ({ data: c.id, label: c.label }));
        if (alive.current) setModChoices(cachedModChoices);
      })
      .catch((e) => console.error("[HDRDeck] get_mod_choices failed", e));
  }, [refresh]);

  if (error) {
    return (
      <Section title="Game">
        <Info label="Could not read this game" description={error} />
        <Row>
          <ButtonItem layout="below" onClick={() => load()}>
            Retry
          </ButtonItem>
        </Row>
      </Section>
    );
  }
  if (!detail) {
    return (
      <Section title="Game">
        <Progress label="Reading game files…" />
      </Section>
    );
  }

  const { match, scan, status } = detail;

  /** The row below the main button: what went wrong, or what else to know. null takes it away. */
  const setNote = (note: GameNote | null) => {
    if (note) gameNotes.set(appid, note);
    else gameNotes.delete(appid);
    if (alive.current) setGameNote(note);
  };

  /** A short toast titled with the game. What went right shows on the page anyway; the rest gets a row. */
  const report = (short: string, note?: GameNote) => {
    setNote(note ?? null);
    toaster.toast({ title: truncate(detail.name, 32), body: short });
  };

  /** A quick action that failed: `short` below its button, the reason in the row. */
  const quickFail = (short: string, text: string) => {
    setNote({ label: short, text });
    return short;
  };

  /** Runs a backend action, then fixes up launch options and reports the outcome. */
  const run = async (verb: string, action: () => Promise<ActionResult>, button?: string) => {
    setBusy(true);
    clearLogCheck();
    setNote(null);
    if (button) startAction(button);
    try {
      const res = await action();
      if (!res.ok) {
        report(`${verb} failed`, { label: `${verb} failed`, text: res.error ?? "No reason was given." });
        return;
      }
      if (res.up_to_date) {
        // Nothing changed: say so below the button, no toast.
        setButtonStatus(buttonId.update, "Already up to date");
        return;
      }
      const notes: string[] = [];
      if (res.status?.installed) {
        if (!settings.manage_launch_options) {
          if (res.launch_dll) notes.push("Launch options were not changed (turned off in settings).");
        } else if (!(await applyLaunchOptions(appid, res.previous_launch_dll)).ok) {
          notes.push("Could not set the launch options; the top of this page says what to add.");
        }
      }
      notes.push(...(res.warnings ?? []));
      const st = res.status;
      const short =
        verb === "Remove"
          ? (res.message ?? "Mod removed")
          : st?.installed
            ? `${verb === "Update" ? "Updated" : "Installed"}: ReShade ${st.reshade_version ?? ""}${st.addon_file ? ` + ${modWord(st.addon_kind)}` : ""}`
            : `${verb} complete`;
      report(notes.length ? `${verb === "Update" ? "Updated" : verb === "Remove" ? "Removed" : "Installed"} (see note)` : short, notes.length ? { label: "Note", text: notes.join(" ") } : undefined);
    } catch (e) {
      report(`${verb} failed`, { label: `${verb} failed`, text: String(e) });
    } finally {
      endAction();
      setBusy(false);
      await load();
      onChanged();
    }
  };

  /** Asks what happens to files of another install. null = the user cancelled. */
  const confirmMoves = async (includeAddons: boolean): Promise<Conflicts> => {
    const files = [...detail.will_move.reshade, ...(includeAddons ? detail.will_move.addons : [])];
    if (!files.length) return "backup";
    const owners = files.map((f) => {
      const kind = detail.foreign_proxies[f];
      if (detail.will_move.addons.includes(f)) return `${f} (${/^luma/i.test(f) ? "another Luma install" : "another RenoDX mod"})`;
      return kind && kind !== "unknown" ? `${f} (${kind})` : f;
    });
    return askConflicts(
      `${owners.join(", ")} ${files.length === 1 ? "is" : "are"} already in the game folder and would load next to HDRDeck's install. ` +
        "Move them to a backup that is put back when you uninstall, or delete them.",
    );
  };

  const doInstall = async (renodx: boolean) => {
    const button = renodx ? "install" : "install-only";
    const conflicts = await confirmMoves(renodx);
    if (!conflicts) return;
    if (scan.anticheat.length) {
      const ok = await confirm(
        "Anti-cheat detected",
        `${detail.name} uses ${scan.anticheat.join(", ")}. ReShade with add-on support can be blocked or lead to bans in online modes. Only use it offline / single-player.`,
        "Install anyway",
      );
      if (!ok) return;
    }
    const options = await readLaunchOptions(appid);
    await run("Install", () => install(appid, renodx, null, conflicts === "delete", options), button);
  };

  const doUpdate = async () => {
    const conflicts = await confirmMoves(!!status.addon_file && status.addon_kind !== "local");
    if (!conflicts) return;
    const options = await readLaunchOptions(appid);
    await run("Update", () => update(appid, conflicts === "delete", options), "update");
  };

  const doLocalAddon = async () => {
    let path: string | undefined;
    try {
      path = (await openFilePicker(0 as any, downloadsDir, true, true, undefined, ["addon64", "addon32", "addon"]))?.path;
    } catch (e) {
      return; // picker closed
    }
    if (!path) return;
    const conflicts = await confirmMoves(true);
    if (!conflicts) return;
    const picked = path;
    const discard = conflicts === "delete";
    const options = status.installed ? null : await readLaunchOptions(appid);
    await run("Install", () =>
      status.installed ? installAddonOnly(appid, picked, discard) : install(appid, true, picked, discard, options),
      "local-addon",
    );
  };

  const doUninstall = async () => {
    const ok = await confirm(
      "Uninstall",
      `Remove ReShade${status.addon_file ? ` and the ${modWord(status.addon_kind)} mod` : ""} from ${detail.name}? Backed up files are restored.`,
      "Uninstall",
    );
    if (!ok) return;
    setBusy(true);
    clearLogCheck();
    startAction("uninstall");
    try {
      const res = await uninstall(appid);
      if (!res.ok) {
        report("Uninstall failed", { label: "Uninstall failed", text: res.error ?? "No reason was given." });
        return;
      }
      let leftover = false;
      if (settings.manage_launch_options && (res.launch_dll || res.launch_env?.length)) {
        const cleared = await clearLaunchOptions(appid, res.launch_dll ?? "", res.launch_env ?? []);
        leftover = !cleared.ok;
      }
      if (res.proton_log) await stopProtonLog(appid);
      if (leftover) report("Uninstalled (see note)", { label: "Note", text: "Could not clean up the launch options." });
      else report(res.restored?.length ? "Uninstalled, earlier files are back" : "Uninstalled");
    } catch (e) {
      report("Uninstall failed", { label: "Uninstall failed", text: String(e) });
    } finally {
      endAction();
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const doReset = async () => {
    const ours = status.installed ? ["HDRDeck's ReShade install"] : [];
    const mods = [...ours, ...new Set(detail.reset_files.map((f) => f.tool))].join(", ");
    const launchOptions = await readLaunchOptions(appid);
    let launchers: string[] = [];
    try {
      launchers = (await getCompat(appid, launchOptions)).launchers;
    } catch (e) {
      console.error("[HDRDeck] get_compat failed", e);
    }
    // Ask first; the panel is only locked once the user confirmed.
    const choice = await new Promise<ResetOptions | null>((resolve) => {
      showModal(
        <ResetGameModal name={detail.name} mods={mods} launchOptions={launchOptions} launchers={launchers} shortcut={isShortcut(appid)} onDone={resolve} />,
      );
    });
    if (!choice) return;
    setBusy(true);
    clearLogCheck();
    startAction("reset");
    try {
      const outcome = await resetWithOptions(appid, choice, settings.manage_launch_options);
      const short = !outcome.ok ? "Reset incomplete" : outcome.verified ? "Reset, Steam verifies the files" : "Reset done";
      report(outcome.note ? `${short} (see note)` : short, outcome.note ? { label: short, text: outcome.message + "." } : undefined);
    } catch (e) {
      report("Reset failed", { label: "Reset failed", text: String(e) });
    } finally {
      endAction();
      setBusy(false);
      await load(true);
      onChanged();
    }
  };

  const doDeleteBackups = async () => {
    const ok = await confirm(
      "Delete backups",
      `Deletes ${detail.backups.files} backed-up file${detail.backups.files === 1 ? "" : "s"} (${formatSize(detail.backups.bytes)}) of ${detail.name}: ` +
        "files of other installs that HDRDeck moved aside, and files removed by Reset game. Uninstall can then no longer put them back. " +
        "The game's own files a Luma mod replaced are kept until the mod is removed.",
      "Delete",
    );
    if (!ok) return;
    setBusy(true);
    setNote(null);
    try {
      await onButton(buttonId.backups, "Deleting…", async () => {
        const res = await deleteBackups(appid);
        if (!res.ok) return quickFail("Could not delete the backups", res.error ?? "No reason was given.");
        return `Deleted ${res.files} file${res.files === 1 ? "" : "s"}`;
      });
    } finally {
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const changePref = async (prefs: Record<string, string | null>) => {
    setBusy(true);
    setNote(null);
    try {
      const next = await setGamePrefs(appid, prefs);
      if (alive.current) setDetail(next);
    } catch (e) {
      report("Could not save the setting", { label: "Could not save the setting", text: String(e) });
    } finally {
      setBusy(false);
      onChanged();
    }
  };

  /** `first`: finished before the game is read again. */
  const doCheckLog = (first?: Promise<unknown>) =>
    onButton(buttonId.log, "Checking…", async () => {
      setButtonStatus(buttonId.record, null);
      // Steam's last-played time tells "not started since the install" from "ReShade did not load".
      const result = await checkLog(appid, lastPlayed(appid));
      if (result.proton?.stop && !(await stopProtonLog(appid))) {
        result.findings.push({
          level: "info",
          title: "The detailed log is still on",
          text: "Steam did not take the change. Remove PROTON_LOG=1 from the game's launch options.",
        });
      }
      logChecks.set(appid, result);
      if (alive.current) setLogCheck(result);
      await first;
      return result.findings.length ? null : "No problems found"; // the findings are the answer
    });

  const answerHdr = async (worked: boolean) => {
    setAnswer(worked ? "yes" : "no");
    setDetail({ ...detail, status: { ...status, ask_hdr: null } });
    if (worked) {
      // An earlier check's findings are answered by "it works".
      saidNo.delete(appid);
      logChecks.delete(appid);
      setLogCheck(null);
    } else saidNo.add(appid);
    const saved = hdrAnswered(appid).catch((e) => console.error("[HDRDeck] hdr_answered failed", e));
    if (!worked) await doCheckLog(saved);
    await saved;
    load();
  };

  const doRecordLog = async () => {
    await onButton(buttonId.record, "Turning on…", async () =>
      (await startProtonLog(appid)) ? RECORDING : "Could not turn it on",
    );
    // Stays until the next check: it is what to do next.
    if (buttonStatus(buttonId.record)?.text === RECORDING) setButtonStatus(buttonId.record, RECORDING, 0);
  };

  const fixLaunchOptions = async () => {
    setNote(null);
    await onButton(buttonId.fix, "Fixing…", async () => {
      const change = await applyLaunchOptions(appid);
      if (!change.ok) return quickFail("Could not fix them", "Could not read or set the launch options.");
      return "Fixed";
    });
    load();
  };

  const rescan = () =>
    onButton(buttonId.rescan, "Rescanning…", async () => {
      await load(true);
      return "Rescanned";
    });

  const bits = scan.is64 === null ? "unknown bitness" : scan.is64 ? "64-bit" : "32-bit";
  const keepOwn = detail.prefs.mod_choice === "keep";
  const isLuma = match.kind === "luma";
  const mod = modWord(match.kind);
  const wip = match.status === "wip";
  const telling = TELLING_REASONS.includes(match.reason);
  const byline = (reason: string | false) =>
    [match.maintainer && `By ${match.maintainer}`, wip && "Work in progress", reason].filter(Boolean).join(". ");
  const modTitle = keepOwn ? "Your own" : match.kind === "none" ? "None found" : match.title;
  // The header already names what is installed: the row is for a mod to install, or one with a catch.
  const showMod = !status.addon_file || match.kind !== status.addon_kind || keepOwn || wip || telling;
  // Luma's wiki section has the mod's instructions; RenoDX mods are best described on Nexus.
  // A Luma mod that is only on Nexus has its download and its instructions there.
  const externalPage = isLuma ? ((match.downloadable ? null : match.nexus) ?? match.page ?? match.nexus) : (match.nexus ?? match.page ?? match.discord);
  const lumaBuild = status.installed ? status.reshade_source === "luma" : isLuma && match.downloadable && !detail.blocked;
  const reshadeAs = detail.dll_name
    ? (lumaBuild ? "The build that comes with the Luma mod. " : "") +
      `${status.installed ? "Installed" : "Will be installed"} as ${status.installed ? status.dll_name : detail.dll_name}` +
      (detail.loader ? `, loaded by ${detail.loader.label}` : "") +
      (status.installed ? (status.addon_file ? ` with ${status.addon_file}` : `, without a ${mod} mod`) : "")
    : "Not supported for this game";
  const alternative = detail.alternative;
  // The other kind of mod for this game (Luma next to RenoDX, or the other way round), one press away.
  const alternativeRow = alternative && detail.alternative_id && !keepOwn && detail.prefs.mod_choice !== "none" && (
    <Row>
      <ButtonItem
        layout="below"
        label="Also available"
        description={`${modWord(alternative.kind)} mod: ${alternative.title}${alternative.downloadable ? "" : " (manual download)"}`}
        disabled={locked}
        onClick={() => changePref({ mod_choice: detail.alternative_id })}
      >
        {`Use the ${modWord(alternative.kind)} mod instead`}
      </ButtonItem>
    </Row>
  );
  // The header has the version and Details the rest; the row is for what stands in the way or is newer.
  const reshadeNote = !detail.dll_name && !status.installed
    ? "Not supported for this game"
    : detail.reshade_update
      ? "A newer ReShade is available, use Update."
      : null;
  const otherTools = [...new Set(detail.other_mods.map((f) => f.tool))];
  // In a non-Steam game, tools that some copies come with stay (nothing could put them back).
  const keptTools = otherTools.filter((tool) => !detail.reset_files.some((f) => f.tool === tool));
  const compatWarnings = compat?.notes.filter((n) => n.level === "warning") ?? [];
  const compatInfo = compat?.notes.filter((n) => n.level === "info") ?? [];
  const otherRenodx = detail.other_mods.filter((f) => f.tool === "RenoDX").map((f) => f.rel.split("/").pop());
  const hdr = detail.hdr;
  const hdrWord = (path: "game" | "sdr") => (path === "game" ? "On" : "Off");
  const hdrHelp = hdr
    ? [
        hdr.path === "game"
          ? "Turn HDR on in the game's display settings. RenoDX improves the game's own HDR."
          : "Turn HDR off in the game's display settings. RenoDX turns the picture into HDR.",
        hdr.rhi === "game" &&
          "RHI recommends On for this game on Windows. On the Deck the game's own HDR can look washed out, so Automatic uses Off.",
        hdr.source === "ReShade.ini" && "Your ReShade.ini says otherwise right now; pick an option to change it.",
        hdr.comment,
        "Restart the game after switching.",
      ]
        .filter(Boolean)
        .join(" ")
    : "";
  const resetButton = (
    <Row>
      <ButtonItem
        layout="below"
        disabled={locked}
        onClick={doReset}
        description={below("reset", "Removes every mod in this game, not only what HDRDeck installed. Can also reset its launch options and Proton version.")}
      >
        Reset game…
      </ButtonItem>
    </Row>
  );

  // Once per mod, after the first launch since its install.
  const askHdr = !!status.addon_file && !!status.ask_hdr && lastPlayed(appid) > status.ask_hdr;

  const installMod = match.downloadable && !detail.blocked;
  // The mod is only offered on its own page.
  const manual = !keepOwn && match.kind !== "none" && !match.downloadable;
  // Then its file is picked right there; otherwise that is an advanced option.
  const showModPage = !!externalPage && !(manual && !status.addon_file);
  const showFileButton = manual && !isLuma && !status.addon_file;
  const openModPage = () => {
    Navigation.CloseSideMenus();
    Navigation.NavigateToExternalWeb(externalPage!);
  };
  const fileButton = (
    <Row>
      <ButtonItem layout="below" disabled={locked || !detail.dll_name} onClick={doLocalAddon} description={below("local-addon")}>
        Install addon from file
      </ButtonItem>
    </Row>
  );
  const addMod = async () => {
    const conflicts = await confirmMoves(true);
    if (conflicts) await run("Install", () => installAddonOnly(appid, null, conflicts === "delete"), "add-mod");
  };
  const removeModButton = status.addon_file && (
    <Row>
      <ButtonItem
        layout="below"
        disabled={locked}
        onClick={() => run("Remove", () => removeAddon(appid), "remove-mod")}
        description={below("remove-mod", "ReShade stays installed")}
      >
        {`Remove ${modWord(status.addon_kind)} mod`}
      </ButtonItem>
    </Row>
  );
  const uninstallButton = (
    <Row>
      <ButtonItem
        layout="below"
        disabled={locked}
        onClick={doUninstall}
        description={below("uninstall", "Removes what HDRDeck installed. Other mods stay.")}
      >
        Uninstall
      </ButtonItem>
    </Row>
  );

  const antiCheatRow = scan.anticheat.length > 0 && (
    // First thing in the game, before any button: mods here can get the account banned.
    <Info
      label={`Anti-cheat: ${scan.anticheat.join(", ")}`}
      description="ReShade with add-ons can be blocked or get you banned in online modes. Only use it offline or in single-player."
    >
      Ban risk online
    </Info>
  );

  // What went wrong last, or what else to know about it, right below the main button.
  const noteRow = gameNote && <Info label={gameNote.label} description={truncate(gameNote.text, 600)} />;

  if (!scan.has_windows_exe && !status.installed) {
    return (
      <Section>
        {antiCheatRow}
        <NeedsProton
          appid={appid}
          name={detail.name}
          locked={locked}
          confirm={confirm}
          onCheck={async () => {
            await load(true);
            onChanged();
          }}
        />
        <Info label={match.kind === "none" ? "HDR mod" : `${mod} mod`} description={byline(telling && reasonText(match)) || undefined}>
          {match.kind === "none" ? "None found" : match.title}
        </Info>
        {noteRow}
        {detail.reset_files.length > 0 && resetButton}
      </Section>
    );
  }

  // The one thing to do next: get the mod in, then keep it up to date. It is always the same
  // element, so the focus stays on it when an install turns "Install" into "Update".
  const updateMod = { id: "update", text: "Update", onClick: doUpdate, disabled: false };
  const installOnly = { id: "install-only", text: "Install ReShade only", onClick: () => doInstall(false), disabled: !detail.dll_name };
  const main = status.addon_file
    ? updateMod
    : manual && externalPage
      ? { id: "mod-page", text: "Open mod page", onClick: openModPage, disabled: false }
      : status.installed
        ? installMod && !keepOwn
          ? { id: "add-mod", text: `Add ${mod} mod`, onClick: addMod, disabled: false }
          : updateMod
        : installMod
          ? { id: "install", text: `Install ReShade and ${mod}`, onClick: () => doInstall(true), disabled: !detail.dll_name }
          : installOnly;
  const actionButton = (action: typeof main, onClick = action.onClick) => (
    <ButtonItem layout="below" disabled={locked || action.disabled} onClick={onClick} description={below(action.id, action.id === "update" ? updateStatus?.text : undefined)}>
      {action.text}
    </ButtonItem>
  );
  // On the page it has the focus right after a game was opened with A; that press must not reach it.
  const primary = actionButton(main, () => (!compact && isSamePress() ? undefined : main.onClick()));
  // What the main button is not doing right now. In the panel these are under Advanced options.
  const otherActions = (
    <>
      {!status.installed && main !== installOnly && <Row>{actionButton(installOnly)}</Row>}
      {status.installed && main !== updateMod && <Row>{actionButton(updateMod)}</Row>}
    </>
  );

  return (
    <>
      {/* First what to do, then what it is about, then everything else. */}
      <Section>
        {antiCheatRow}
        {/* What needs fixing comes before what is installed. */}
        {launchOk === false && (
          <Info label="Launch options missing" description={detail.launch_hint} />
        )}
        {status.installed && (launchOk === false || fixStatus) && (
          <Row>
            <ButtonItem layout="below" disabled={locked || launchOk !== false} onClick={fixLaunchOptions} description={fixStatus?.text}>
              Fix launch options
            </ButtonItem>
          </Row>
        )}
        {compatWarnings.map((n) => (
          <Info key={`c${n.id}`} label={n.title} description={n.text} />
        ))}
        {status.missing_files?.length ? (
          <Info
            label="Files missing"
            description={`${status.missing_files.join(", ")} (removed by a game update?). Use Update to restore them.`}
          />
        ) : null}
        {detail.wrapper && !status.addon_file && (
          <Info label={detail.wrapper.title} description={detail.wrapper.text} />
        )}
        <Row key="primary">
          <div className={PRIMARY_CLASS}>{primary}</div>
        </Row>
        {noteRow}
        {showFileButton && fileButton}
        {manual && !status.addon_file && (
          <Info
            label="Manual download"
            description={
              isLuma
                ? "HDRDeck installs Luma mods from Luma's GitHub releases only. Get this one from its mod page and follow its instructions."
                : "This mod has no direct download. Get the .addon64 or .addon32 file from its page, then pick it with Install addon from file."
            }
          />
        )}
        {detail.warnings.filter((w) => !(scan.anticheat.length && w.startsWith("Anti-cheat detected"))).map((w, i) => (
          <Info key={`w${i}`} label="Note" description={truncate(w, 400)} />
        ))}
      </Section>
      <Part title="Last launch" show={status.installed || otherTools.length > 0}>
        {(status.installed || otherTools.length > 0) && (
          <>
            {askHdr ? (
              <>
                <Info key="hdr-question" label="Did HDR work?" description="You played this game since the install. HDRDeck asks this once." />
                <Row key="check-yes">
                  <ButtonItem layout="below" disabled={locked} onClick={() => answerHdr(true)}>
                    Yes
                  </ButtonItem>
                </Row>
                <Row key="check-no">
                  <ButtonItem layout="below" disabled={locked} onClick={() => answerHdr(false)}>
                    No, find out why
                  </ButtonItem>
                </Row>
              </>
            ) : (
              <>
                <Row key={`check-${answer ?? "no"}`}>
                  <ButtonItem
                    layout="below"
                    label="Mod not working?"
                    description={logStatus?.text ?? "Reads ReShade's log of the last launch and explains what went wrong"}
                    disabled={locked || logStatus?.pending}
                    onClick={() => doCheckLog()}
                  >
                    Check last launch
                  </ButtonItem>
                </Row>
              </>
            )}
            {!askHdr && logCheck?.reshade && (
              <Info
                label="Last launch"
                description={
                  `ReShade ${logCheck.reshade.version}` +
                  (logCheck.apis.length ? `, ${logCheck.apis.join(" and ")}` : "") +
                  `. Log from ${logCheck.when}.`
                }
              />
            )}
            {!askHdr && logCheck?.findings.map((f, i) => (
              <Info key={`log-${i}`} label={f.title} description={f.text} />
            ))}
            {!askHdr && logCheck && saidNo.has(appid) && (
              // The log can be fine and the picture still not HDR: the game's own setting is the usual reason.
              <Info label="The game's HDR setting" description={hdr ? HDR_CHOICE_HELP : NO_HDR_HELP} />
            )}
            {!askHdr && status.installed && logCheck && !logCheck.proton && (saidNo.has(appid) || logCheck.findings.some((f) => f.level !== "ok")) && (
              <Row>
                <ButtonItem
                  layout="below"
                  description={
                    recordStatus?.text ??
                    "Turns on Proton's own log for the next launch. Start the game, then check again; the log is turned off afterwards. The game may load slower."
                  }
                  disabled={locked || recordStatus?.pending}
                  onClick={doRecordLog}
                >
                  Record a detailed log
                </ButtonItem>
              </Row>
            )}
          </>
        )}
      </Part>
      <Part title="HDR mod" show={showMod || !!detail.hidden_luma || !!alternativeRow || !!hdr || !!reshadeNote || otherTools.length > 0 || showModPage}>
        {showMod && (
          <Info label={`${mod} mod`} description={byline(telling && reasonText(match)) || undefined}>
            {modTitle}
          </Info>
        )}
        {detail.hidden_luma && (
          <Info
            label="Luma mod available"
            description="HDRDeck shows Luma mods when Experimental features is on in its settings."
          />
        )}
        {alternativeRow}
        {hdr && (
          <Row>
            <Dropdown
              layout="below"
              label="In-game HDR"
              menuLabel="In-game HDR setting"
              description={hdrHelp}
              disabled={locked}
              rgOptions={[
                { data: "auto", label: `Automatic (${hdrWord(hdr.auto.path)})` },
                { data: "game", label: "On: RenoDX improves the game's HDR" },
                { data: "sdr", label: "Off: RenoDX makes the HDR" },
              ]}
              selectedOption={hdr.choice}
              onChange={(o) => changePref({ hdr_path: o.data })}
            />
          </Row>
        )}
        {reshadeNote && <Info label="ReShade" description={reshadeNote} />}
        {otherTools.length > 0 && (
          <Info
            label="Other mods in this game"
            description={
              // Which tools; Details lists every file and why it was recognised.
              `${otherTools.join(", ")}. ` +
              (otherRenodx.length && !keepOwn
                ? "Installing a RenoDX mod moves the other one to a backup. To keep using yours, pick \"Keep my own RenoDX mod\" under Advanced options. "
                : "") +
              (keptTools.length ? `Reset game leaves ${keptTools.join(" and ")}: it may belong to the game. ` : "Reset game, under Advanced options, removes them. ") +
              (compact ? "The full page lists the files under Details." : "Details lists the files.")
            }
          >
            {`${detail.other_mods.length} file${detail.other_mods.length === 1 ? "" : "s"}`}
          </Info>
        )}
        {showModPage && (
          <Row>
            <ButtonItem layout="below" onClick={openModPage}>
              Open mod page
            </ButtonItem>
          </Row>
        )}
      </Part>
      <Part title="More">
        {!compact && otherActions}
        {!compact && status.installed && uninstallButton}
        {!compact && (
          <Collapsible id="game-details" label="Details">
            <Info label={`${mod} mod`} description={byline(reasonText(match)) || undefined}>
              {modTitle}
            </Info>
            <Info label="ReShade" description={reshadeAs}>
              {status.installed ? status.reshade_version : "Not installed"}
            </Info>
            {logCheck?.reshade && (
              <Info label="Log of the last launch" description={<BreakAnywhere text={logCheck.log ?? ""} />}>
                {`${logCheck.reshade.dll}, ${logCheck.reshade.bits}-bit`}
              </Info>
            )}
            <Info label="Graphics" description={scan.engine === "unknown" ? undefined : scan.engine_label}>
              {`${scan.api_label}, ${bits}`}
            </Info>
            {match.notes && (
              <Info label="Mod notes" description={truncate(match.notes)} />
            )}
            {status.replaced?.length ? (
              <Info
                label="Replaced game files"
                description={
                  `${status.replaced.join(", ")}: replaced by the Luma mod's ${status.replaced.length === 1 ? "version" : "versions"}. ` +
                  "The game's own files are kept as a backup and come back when you uninstall or remove the mod."
                }
              />
            ) : null}
            {detail.loader && (
              <Info
                label={detail.loader.label}
                description={
                  "Installed in this game and loads ReShade, so both work together. Insert opens its menu, " +
                  (settings.reshade_gamepad ? "L1 + R1 + ☰ (or Home) opens ReShade." : "Home opens ReShade.")
                }
              />
            )}
            {compatInfo.map((n) => (
              <Info key={`c${n.id}`} label={n.title} description={n.text} />
            ))}
            {detail.other_mods.slice(0, MAX_FILE_ROWS).map((f) => (
              <Info
                key={`m${f.rel}`}
                label={<BreakAnywhere text={truncate(`${f.rel}${f.is_dir ? "/" : ""}`, 60)} />}
                description={[f.tool, f.reason && (/^(listed|named)\b/.test(f.reason) ? f.reason : `found by ${f.reason}`)].filter(Boolean).join(", ")}
              />
            ))}
            {detail.other_mods.length > MAX_FILE_ROWS && (
              <Info
                label={`${detail.other_mods.length - MAX_FILE_ROWS} more mod files`}
                description={truncate(detail.other_mods.slice(MAX_FILE_ROWS).map((f) => `${f.rel} (${f.tool})`).join(", "), 400)}
              />
            )}
            {detail.notes.map((n, i) => (
              <Info key={`n${i}`} label="Note" description={truncate(n, 400)} />
            ))}
            {isShortcut(appid) && (
              <Info label="Non-Steam game" description="You added it to Steam. HDRDeck works in the folder of its .exe." />
            )}
            <Info label="Game folder" description={<BreakAnywhere text={detail.install_path} />} />
            <Info label="Executable" description={scan.exe ? <BreakAnywhere text={scan.exe} /> : "Not found"} />
          </Collapsible>
        )}
        <Collapsible id="game-advanced" label="Advanced options">
          {compact && otherActions}
          <Row>
            <Dropdown
              layout="below"
              label="HDR mod"
              menuLabel="HDR mod"
              disabled={locked}
              rgOptions={[
                { data: "auto", label: "Automatic" },
                { data: "none", label: "None (ReShade only)" },
                ...(otherRenodx.length || keepOwn ? [{ data: "keep", label: "Keep my own RenoDX mod" }] : []),
                // Every mod is in a group of its kind, so Luma is not at the end of a long list.
                ...modGroups(modChoices ?? []),
                // An installed Luma mod stays selected when experimental features are off.
                ...(detail.prefs.mod_choice?.startsWith("luma") && modChoices && !modChoices.some((c) => c.data === detail.prefs.mod_choice)
                  ? [{ data: detail.prefs.mod_choice, label: match.title }]
                  : []),
              ]}
              selectedOption={detail.prefs.mod_choice ?? "auto"}
              onChange={(o) => changePref({ mod_choice: o.data })}
            />
          </Row>
          <Row>
            <Dropdown
              layout="below"
              label="ReShade DLL name"
              menuLabel="ReShade DLL name"
              description={detail.loader ? `${detail.loader.label} loads ReShade as ReShade64.dll` : "Applies on the next install or update"}
              disabled={locked || !!detail.loader}
              rgOptions={[
                { data: "auto", label: `Automatic (${scan.dll_name ?? "none"})` },
                ...detail.dll_choices.map((d) => ({ data: d, label: d })),
              ]}
              selectedOption={detail.prefs.dll_name ?? "auto"}
              onChange={(o) => changePref({ dll_name: o.data })}
            />
          </Row>
          <Row>
            <Dropdown
              layout="below"
              label="Install folder"
              menuLabel="Install folder"
              description="Must be the folder of the game's main executable"
              disabled={locked}
              rgOptions={[
                { data: "auto", label: `Automatic (${scan.target_rel === "." ? "game folder" : scan.target_rel})` },
                ...detail.dir_choices.map((d) => ({ data: d, label: d === "." ? "Game folder" : d })),
              ]}
              selectedOption={detail.prefs.subpath ?? "auto"}
              onChange={(o) => changePref({ subpath: o.data })}
            />
          </Row>
          {!showFileButton && fileButton}
          <Row>
            <ButtonItem layout="below" disabled={locked || rescanStatus?.pending} onClick={rescan} description={rescanStatus?.text}>
              Rescan game files
            </ButtonItem>
          </Row>
          {removeModButton}
          {compact && status.installed && uninstallButton}
          {resetButton}
          {(detail.backups.files > 0 || backupsStatus) && (
            <Row>
              <ButtonItem
                layout="below"
                disabled={locked || !detail.backups.files}
                description={backupsStatus?.text ?? `${detail.backups.files} file${detail.backups.files === 1 ? "" : "s"}, ${formatSize(detail.backups.bytes)}`}
                onClick={doDeleteBackups}
              >
                Delete backups
              </ButtonItem>
            </Row>
          )}
        </Collapsible>
      </Part>
    </>
  );
}

/** A part of the page: a section with a title there, just the rows in the panel, which stays short. */
function Part({ title, show = true, children }: { title: string; show?: boolean; children: ReactNode }) {
  const compact = useSurface() === "panel";
  if (!show) return null;
  return <Section title={compact ? undefined : title}>{children}</Section>;
}

/** Paths have long parts without spaces; they wrap anywhere instead of running off the panel. */
function BreakAnywhere({ text }: { text: string }) {
  return <span style={{ overflowWrap: "anywhere", wordBreak: "break-all" }}>{text}</span>;
}
