import {
  ButtonItem,
  ConfirmModal,
  DropdownItem,
  Field,
  Navigation,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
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
// Steam re-creates the Quick Access panel when a dropdown menu opens or the
// menu is reopened; keep what the user sees outside the component.
let advancedOpen = false;
const cachedDetails = new Map<number, Detail>();

/** Called when the mod list was refreshed, so the "RenoDX mod" dropdown is rebuilt. */
export function invalidateModChoices() {
  cachedModChoices = null;
}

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
  const [detail, setDetailState] = useState<Detail | null>(cachedDetails.get(appid) ?? null);
  const [error, setError] = useState<string | null>(null);
  const [advanced, setAdvancedState] = useState(advancedOpen);
  const setAdvanced = (open: boolean) => {
    advancedOpen = open;
    setAdvancedState(open);
  };
  const setDetail = (d: Detail) => {
    cachedDetails.set(appid, d);
    setDetailState(d);
  };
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
          <Field label="Could not read this game" description={error} />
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
          <ProgressBarWithInfo indeterminate sOperationText="Reading game files…" />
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

  /** Asks before files of another install are moved aside. false = the user cancelled. */
  const confirmMoves = async (includeAddons: boolean): Promise<boolean> => {
    const files = [...detail.will_move.reshade, ...(includeAddons ? detail.will_move.addons : [])];
    if (!files.length) return true;
    const owners = files.map((f) => {
      const kind = detail.foreign_proxies[f];
      if (detail.will_move.addons.includes(f)) return `${f} (another RenoDX mod)`;
      return kind && kind !== "unknown" ? `${f} (${kind})` : f;
    });
    return confirm(
      "Existing files found",
      `${owners.join(", ")} ${files.length === 1 ? "is" : "are"} already in the game folder and would load next to HDRDeck's install. ` +
        "They will be moved to a backup and put back when you uninstall.",
      "Continue",
    );
  };

  const doInstall = async (renodx: boolean) => {
    if (!(await confirmMoves(renodx))) return;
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

  const doUpdate = async () => {
    if (!(await confirmMoves(!!status.addon_file && status.addon_kind !== "local"))) return;
    await run("Update", () => update(appid));
  };

  const doLocalAddon = async () => {
    let path: string | undefined;
    try {
      path = (await openFilePicker(0 as any, downloadsDir, true, true, undefined, ["addon64", "addon32", "addon"]))?.path;
    } catch (e) {
      return; // picker closed
    }
    if (!path) return;
    if (!(await confirmMoves(true))) return;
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

  const bits = scan.is64 === null ? "unknown bitness" : scan.is64 ? "64-bit" : "32-bit";
  const modByline = [match.maintainer && `By ${match.maintainer}`, match.status === "wip" && "Work in progress", match.reason && `Matched by ${match.reason}`]
    .filter(Boolean)
    .join(". ");
  const externalPage = match.nexus ?? match.page ?? match.discord;
  const reshadeAs = detail.dll_name
    ? `${status.installed ? "Installed" : "Will be installed"} as ${status.installed ? status.dll_name : detail.dll_name}` +
      (detail.loader ? `, loaded by ${detail.loader.label}` : "")
    : "Not supported for this game";

  return (
    <>
      <PanelSection title={truncate(detail.name, 40)}>
        <PanelSectionRow>
          <Field label="RenoDX mod" description={modByline || undefined}>
            {match.kind === "none" ? "None found" : match.title}
          </Field>
        </PanelSectionRow>
        {match.notes && (
          <PanelSectionRow>
            <Field label="Mod notes" description={truncate(match.notes)} />
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <Field label="Graphics" description={scan.engine === "unknown" ? undefined : scan.engine_label}>
            {`${scan.api_label}, ${bits}`}
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field label="ReShade" description={reshadeAs}>
            {status.installed ? status.reshade_version : "Not installed"}
          </Field>
        </PanelSectionRow>
        {status.installed && (
          <PanelSectionRow>
            <Field label="RenoDX addon" description={detail.reshade_update ? "A newer ReShade is available. Use Update." : undefined}>
              {status.addon_file ? "Installed" : "Not installed"}
            </Field>
          </PanelSectionRow>
        )}
        {detail.hdr && (
          <PanelSectionRow>
            <Field
              label="In-game HDR"
              description={
                (detail.hdr.path === "game"
                  ? "RenoDX uses the game's own HDR output, so HDR must be on in the game's settings."
                  : "RenoDX turns the game's SDR picture into HDR, so HDR must be off in the game's settings.") +
                " Restart the game after changing it; switching while playing can crash the game." +
                (detail.hdr.comment ? ` ${detail.hdr.comment}` : "")
              }
            >
              {detail.hdr.path === "game" ? "On" : "Off"}
            </Field>
          </PanelSectionRow>
        )}
        {detail.loader && (
          <PanelSectionRow>
            <Field
              label={detail.loader.label}
              description={`Installed in this game and loads ReShade, so both work together. Insert opens its menu, Home opens ReShade.`}
            />
          </PanelSectionRow>
        )}
        {launchOk === false && (
          <PanelSectionRow>
            <Field label="Launch options missing" description={detail.launch_hint} />
          </PanelSectionRow>
        )}
        {status.missing_files?.length ? (
          <PanelSectionRow>
            <Field
              label="Files missing"
              description={`${status.missing_files.join(", ")} (removed by a game update?). Use Update to restore them.`}
            />
          </PanelSectionRow>
        ) : null}
        {detail.warnings.concat(detail.notes).map((w, i) => (
          <PanelSectionRow key={`w${i}`}>
            <Field label="Note" description={truncate(w, 400)} />
          </PanelSectionRow>
        ))}
        {match.kind !== "none" && !match.downloadable && (
          <PanelSectionRow>
            <Field
              label="Manual download"
              description='This mod has no direct download. Get the .addon64 or .addon32 file from its page, then use "Install addon from file" under Advanced options.'
            />
          </PanelSectionRow>
        )}

        {!status.installed && (
          <>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={locked || !detail.dll_name || !match.downloadable} onClick={() => doInstall(true)}>
                Install ReShade and RenoDX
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
              <ButtonItem layout="below" disabled={locked} onClick={doUpdate}>
                Update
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
              layout="below"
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
          {detail.hdr && (
            <PanelSectionRow>
              <DropdownItem
                layout="below"
                label="HDR path"
                menuLabel="HDR path"
                description="Unreal Engine Extended's Upgrade Path. Applies the next time the game starts."
                disabled={locked}
                rgOptions={[
                  {
                    data: "auto",
                    label: `Automatic: ${detail.hdr.auto.path === "game" ? "game's HDR" : "SDR to HDR"} (${detail.hdr.auto.source})`,
                  },
                  { data: "game", label: "Game's HDR (in-game HDR on)" },
                  { data: "sdr", label: "SDR to HDR (in-game HDR off)" },
                ]}
                selectedOption={detail.hdr.choice}
                onChange={(o) => changePref({ hdr_path: o.data })}
              />
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <DropdownItem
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
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem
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
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked || !detail.dll_name} onClick={doLocalAddon}>
              Install addon from file
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked} onClick={() => load(true)}>
              Rescan game files
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <Field label="Game folder" description={detail.install_path} />
          </PanelSectionRow>
          <PanelSectionRow>
            <Field label="Executable" description={scan.exe ?? "Not found"} />
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
