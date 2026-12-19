import {
  ButtonItem,
  ConfirmModal,
  DropdownItem,
  Field,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Spinner,
  ToggleField,
  showModal,
} from "@decky/ui";
import { openFilePicker, toaster } from "@decky/api";
import { useEffect, useRef, useState } from "react";
import {
  ActionResult,
  GameDetail as Detail,
  Settings,
  getGame,
  getModChoices,
  install,
  installAddonOnly,
  removeAddon,
  setGamePrefs,
  uninstall,
  update,
} from "./backend";
import { applyLaunchOptions, clearLaunchOptions, launchOptionsUpToDate } from "./launchOptions";

const TITLE = "HDRDeck";
let cachedModChoices: { data: string; label: string }[] | null = null;

/** Called when the mod list was refreshed, so the "RenoDX mod" dropdown is rebuilt. */
export function invalidateModChoices() {
  cachedModChoices = null;
}

const small: React.CSSProperties = { fontSize: "12px", lineHeight: "16px", whiteSpace: "pre-wrap", wordBreak: "break-word" };
const warnStyle: React.CSSProperties = { ...small, color: "#ffc82c" };

function truncate(text: string, max = 280): string {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}

function notify(body: string) {
  toaster.toast({ title: TITLE, body });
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
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [modChoices, setModChoices] = useState(cachedModChoices);
  const [launchOk, setLaunchOk] = useState<boolean | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = async (rescan = false) => {
    try {
      const d = await getGame(appid, rescan);
      const ok = d.status.installed ? await launchOptionsUpToDate(appid) : null;
      if (!alive.current) return;
      setError(null);
      setDetail(d);
      setLaunchOk(ok);
    } catch (e) {
      if (alive.current) setError(String(e));
    }
  };

  useEffect(() => {
    load();
  }, [appid, refresh]);

  useEffect(() => {
    if (!advanced) return;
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
  }, [advanced, refresh]);

  if (error) {
    return (
      <PanelSection title="Game">
        <PanelSectionRow>
          <div style={warnStyle}>{error}</div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => load()}>
            Retry
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  }
  if (!detail) {
    return (
      <PanelSection title="Game">
        <PanelSectionRow>
          <Spinner style={{ height: "32px" }} />
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const { match, scan, status } = detail;

  /** Runs a backend action, then fixes up launch options and reports the outcome. */
  const run = async (verb: string, action: () => Promise<ActionResult>) => {
    setBusy(true);
    try {
      const res = await action();
      if (!res.ok) {
        notify(res.error ?? `${verb} failed`);
        return;
      }
      let body = res.message ?? `${verb} complete`;
      if (res.status?.installed) {
        if (!settings.manage_launch_options) {
          if (res.launch_dll) body += ". Launch options were not changed (turned off in settings).";
        } else if (!(await applyLaunchOptions(appid, res.previous_launch_dll)).ok) {
          body += ". Could not set the launch options, see the game's entry for what to add.";
        }
      }
      (res.warnings ?? []).forEach(notify);
      notify(body);
    } catch (e) {
      notify(`${verb} failed: ${e}`);
    } finally {
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const doInstall = async (renodx: boolean) => {
    const target = (detail.dll_name ?? "").toLowerCase();
    const clash = Object.entries(detail.foreign_proxies).find(([file]) => file.toLowerCase() === target);
    if (clash) {
      const owner = clash[1] === "unknown" ? "another tool or the game itself" : clash[1];
      const ok = await confirm(
        "Existing DLL found",
        `${clash[0]} (${owner}) is already in the game folder. It will be moved to a backup and restored when you uninstall.`,
        "Continue",
      );
      if (!ok) return;
    }
    if (scan.anticheat.length) {
      const ok = await confirm(
        "Anti-cheat detected",
        `${detail.name} uses ${scan.anticheat.join(", ")}. ReShade with add-on support can be blocked or lead to bans in online modes. Only use it offline / single-player.`,
        "Install anyway",
      );
      if (!ok) return;
    }
    await run("Install", () => install(appid, renodx, null));
  };

  const doLocalAddon = async () => {
    let path: string | undefined;
    try {
      path = (await openFilePicker(0 as any, downloadsDir, true, true, undefined, ["addon64", "addon32", "addon"]))?.path;
    } catch (e) {
      return; // picker closed
    }
    if (!path) return;
    const picked = path;
    await run("Install", () => (status.installed ? installAddonOnly(appid, picked) : install(appid, true, picked)));
  };

  const doUninstall = async () => {
    const ok = await confirm(
      "Uninstall",
      `Remove ReShade${status.addon_file ? " and the RenoDX mod" : ""} from ${detail.name}? Backed up files are restored.`,
      "Uninstall",
    );
    if (!ok) return;
    setBusy(true);
    try {
      const res = await uninstall(appid);
      if (!res.ok) {
        notify(res.error ?? "Uninstall failed");
        return;
      }
      let body = `Removed ${res.removed?.join(", ") || "files"}`;
      if (res.restored?.length) body += `, restored ${res.restored.join(", ")}`;
      if (settings.manage_launch_options && (res.launch_dll || res.launch_env?.length)) {
        const cleared = await clearLaunchOptions(appid, res.launch_dll ?? "", res.launch_env ?? []);
        if (!cleared.ok) body += ". Could not clean up the launch options.";
      }
      notify(body);
    } catch (e) {
      notify(`Uninstall failed: ${e}`);
    } finally {
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const changePref = async (prefs: Record<string, string | null>) => {
    setBusy(true);
    try {
      const next = await setGamePrefs(appid, prefs);
      if (alive.current) setDetail(next);
    } catch (e) {
      notify(`Could not save: ${e}`);
    } finally {
      setBusy(false);
      onChanged();
    }
  };

  const fixLaunchOptions = async () => {
    const change = await applyLaunchOptions(appid);
    notify(change.ok ? `Launch options: ${change.after}` : "Could not read or set the launch options");
    load();
  };

  const modLine = match.kind === "none" ? "No RenoDX mod found" : `${match.title}${match.status === "wip" ? " 🚧" : " ✅"}`;
  const bits = scan.is64 === null ? "?" : scan.is64 ? "64" : "32";
  const modDescription = [
    match.maintainer ? `by ${match.maintainer}` : "",
    match.reason ? `matched: ${match.reason}` : "",
    match.status === "wip" ? "work in progress" : "",
    match.notes ? truncate(match.notes) : "",
  ]
    .filter(Boolean)
    .join("\n");
  const externalPage = match.nexus ?? match.page ?? match.discord;
  const installedLines = [
    `RenoDX: ${status.addon_file ?? "not installed"}`,
    detail.reshade_update ? "A newer ReShade is available" : "",
    launchOk === false ? `⚠ Launch options need:\n${detail.launch_hint}` : "",
    status.missing_files?.length ? `⚠ Missing: ${status.missing_files.join(", ")} (game update?). Use Update to restore.` : "",
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <>
      <PanelSection title={truncate(detail.name, 40)}>
        <PanelSectionRow>
          <Field label="RenoDX" description={<span style={small}>{modDescription}</span>} bottomSeparator="none">
            <span style={small}>{modLine}</span>
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field
            label="Detected"
            description={
              <span style={small}>
                {`Folder: ${scan.target_rel}\nReShade as: ${detail.dll_name ?? "not supported"}${
                  detail.loader ? `, loaded by ${detail.loader.label}` : ""
                }${detail.pinned_reshade ? `\nReShade pinned to ${detail.pinned_reshade}` : ""}`}
              </span>
            }
            bottomSeparator="none"
          >
            <span style={small}>{[scan.engine === "unknown" ? "" : scan.engine_label, scan.api_label, `${bits}-bit`].filter(Boolean).join(" · ")}</span>
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field
            label="Installed"
            bottomSeparator="none"
            description={status.installed ? <span style={small}>{installedLines}</span> : undefined}
          >
            <span style={small}>{status.installed ? `ReShade ${status.reshade_version} (${status.dll_name})` : "No"}</span>
          </Field>
        </PanelSectionRow>
        {detail.loader && (
          <PanelSectionRow>
            <div style={small}>
              {`${detail.loader.label} is installed in this game (${detail.loader.dll}). ReShade is loaded by it, so both work together. ` +
                `Open ${detail.loader.label}'s menu with Insert and ReShade's with Home.`}
            </div>
          </PanelSectionRow>
        )}
        {detail.warnings.concat(detail.notes).map((w, i) => (
          <PanelSectionRow key={`w${i}`}>
            <div style={warnStyle}>⚠ {truncate(w, 400)}</div>
          </PanelSectionRow>
        ))}

        {!status.installed && (
          <>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={locked || !detail.dll_name || !match.downloadable} onClick={() => doInstall(true)}>
                Install ReShade + RenoDX
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={locked || !detail.dll_name} onClick={() => doInstall(false)}>
                Install ReShade only
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
        {status.installed && (
          <>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={locked} onClick={() => run("Update", () => update(appid))}>
                Update ReShade{status.addon_file && status.addon_kind !== "local" ? " + RenoDX" : ""}
              </ButtonItem>
            </PanelSectionRow>
            {!status.addon_file && match.downloadable && (
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={locked} onClick={() => run("Install", () => installAddonOnly(appid, null))}>
                  Add RenoDX mod
                </ButtonItem>
              </PanelSectionRow>
            )}
            {status.addon_file && (
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={locked} onClick={() => run("Remove", () => removeAddon(appid))}>
                  Remove RenoDX mod
                </ButtonItem>
              </PanelSectionRow>
            )}
            {launchOk === false && (
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={locked} onClick={fixLaunchOptions}>
                  Fix launch options
                </ButtonItem>
              </PanelSectionRow>
            )}
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={locked} onClick={doUninstall}>
                Uninstall
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
        {match.kind !== "none" && !match.downloadable && (
          <PanelSectionRow>
            <div style={small}>
              This mod has no direct download. Download the .addon64/.addon32 from its page, then use "Install addon from file" under
              Advanced options.
            </div>
          </PanelSectionRow>
        )}
        {externalPage && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => {
                Navigation.CloseSideMenus();
                Navigation.NavigateToExternalWeb(externalPage);
              }}
            >
              Open mod page
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ToggleField label="Advanced options" checked={advanced} onChange={setAdvanced} />
        </PanelSectionRow>
      </PanelSection>

      {advanced && (
        <PanelSection title="Advanced">
          <PanelSectionRow>
            <DropdownItem
              label="RenoDX mod"
              menuLabel="RenoDX mod"
              disabled={locked}
              rgOptions={[
                { data: "auto", label: "Automatic" },
                { data: "none", label: "None (ReShade only)" },
                ...(modChoices ?? []),
              ]}
              selectedOption={detail.prefs.mod_choice ?? "auto"}
              onChange={(o) => changePref({ mod_choice: o.data })}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem
              label="ReShade DLL name"
              menuLabel="ReShade DLL name"
              description={
                detail.loader ? `Not used: ${detail.loader.label} loads ReShade as ReShade64.dll` : "Applies on the next install/update"
              }
              disabled={locked || !!detail.loader}
              rgOptions={[
                { data: "auto", label: `Automatic (${scan.dll_name ?? "none"})` },
                ...detail.dll_choices.map((d) => ({ data: d, label: d })),
              ]}
              selectedOption={detail.prefs.dll_name ?? "auto"}
              onChange={(o) => changePref({ dll_name: o.data })}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem
              label="Install folder"
              menuLabel="Install folder"
              description="Must be the folder of the game's main .exe"
              disabled={locked}
              rgOptions={[
                { data: "auto", label: "Automatic" },
                ...detail.dir_choices.map((d) => ({ data: d, label: d === "." ? "(game root)" : d })),
              ]}
              selectedOption={detail.prefs.subpath ?? "auto"}
              onChange={(o) => changePref({ subpath: o.data })}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked || !detail.dll_name} onClick={doLocalAddon}>
              Install addon from file…
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked} onClick={() => load(true)}>
              Rescan game files
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <div style={small}>{`Game: ${detail.install_path}\nExe: ${scan.exe ?? "?"}`}</div>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
