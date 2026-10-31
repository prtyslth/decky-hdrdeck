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
import { useEffect, useState } from "react";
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
import { applyLaunchOptions, clearLaunchOptions, hasLaunchOverride, manualLaunchOptions } from "./launchOptions";

const TITLE = "ReShade + RenoDX";
let cachedModChoices: { data: string; label: string }[] | null = null;

const small: React.CSSProperties = { fontSize: "12px", lineHeight: "16px", whiteSpace: "pre-wrap", wordBreak: "break-word" };
const warnStyle: React.CSSProperties = { ...small, color: "#ffc82c" };

function truncate(text: string, max = 280): string {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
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
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onChanged: () => void;
}

export function GameDetail({ appid, settings, downloadsDir, busy, setBusy, onChanged }: Props) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [modChoices, setModChoices] = useState(cachedModChoices);
  const [launchOk, setLaunchOk] = useState<boolean | null>(null);

  const load = async (rescan = false) => {
    try {
      setError(null);
      const d = await getGame(appid, rescan);
      setDetail(d);
      if (d.status.installed && d.status.launch_dll) {
        setLaunchOk(await hasLaunchOverride(appid, d.status.launch_dll));
      } else {
        setLaunchOk(null);
      }
    } catch (e) {
      setError(String(e));
    }
  };

  useEffect(() => {
    setDetail(null);
    load();
  }, [appid]);

  useEffect(() => {
    if (advanced && !modChoices) {
      getModChoices().then((choices) => {
        cachedModChoices = choices.map((c) => ({ data: c.id, label: c.label }));
        setModChoices(cachedModChoices);
      });
    }
  }, [advanced]);

  if (error) {
    return (
      <PanelSection title="Game">
        <PanelSectionRow>
          <div style={warnStyle}>{error}</div>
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

  const afterAction = async (res: ActionResult, verb: string) => {
    if (!res.ok) {
      toaster.toast({ title: TITLE, body: res.error ?? `${verb} failed` });
      return;
    }
    let body = res.message ?? `${verb} complete`;
    if (settings.manage_launch_options && res.launch_dll) {
      const change = await applyLaunchOptions(appid, res.launch_dll, res.previous_launch_dll);
      if (!change.ok) body += `. Could not read launch options, set them to: ${manualLaunchOptions(res.launch_dll)}`;
    }
    (res.warnings ?? []).forEach((w) => toaster.toast({ title: TITLE, body: w }));
    toaster.toast({ title: TITLE, body });
  };

  const run = async (verb: string, action: () => Promise<ActionResult>) => {
    setBusy(true);
    try {
      await afterAction(await action(), verb);
    } catch (e) {
      toaster.toast({ title: TITLE, body: `${verb} failed: ${e}` });
    } finally {
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const doInstall = async (renodx: boolean) => {
    const foreign = Object.entries(detail.foreign_proxies);
    if (foreign.length) {
      const list = foreign.map(([file, kind]) => `${file} (${kind === "unknown" ? "unknown tool" : kind})`).join(", ");
      const target = detail.dll_name ?? "";
      if (foreign.some(([file]) => file.toLowerCase() === target.toLowerCase())) {
        const ok = await confirm(
          "Existing DLL found",
          `${list} is already in the game folder. It will be moved to a backup and restored when you uninstall.`,
          "Continue",
        );
        if (!ok) return;
      }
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
    try {
      const picked = await openFilePicker(0 as any, downloadsDir, true, true, undefined, ["addon64", "addon32", "addon"]);
      if (!picked?.path) return;
      await run("Install", () => (status.installed ? installAddonOnly(appid, picked.path) : install(appid, true, picked.path)));
    } catch (e) {
      // Picker closed.
    }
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
        toaster.toast({ title: TITLE, body: res.error ?? "Uninstall failed" });
      } else {
        if (settings.manage_launch_options && res.launch_dll) await clearLaunchOptions(appid, res.launch_dll);
        const restored = res.restored?.length ? `, restored ${res.restored.join(", ")}` : "";
        toaster.toast({ title: TITLE, body: `Removed ${res.removed?.join(", ") || "files"}${restored}` });
      }
    } finally {
      setBusy(false);
      await load();
      onChanged();
    }
  };

  const changePref = async (prefs: Record<string, string | null>) => {
    setBusy(true);
    try {
      setDetail(await setGamePrefs(appid, prefs));
    } finally {
      setBusy(false);
    }
  };

  const modLine = match.kind === "none" ? "No RenoDX mod found" : `${match.title}${match.status === "wip" ? " 🚧" : " ✅"}`;
  const bits = scan.is64 === null ? "?" : scan.is64 ? "64" : "32";
  const modDescription = [
    match.maintainer ? `by ${match.maintainer}` : "",
    match.reason ? `matched: ${match.reason}` : "",
    match.notes ? truncate(match.notes) : "",
  ]
    .filter(Boolean)
    .join("\n");
  const externalPage = match.nexus ?? match.page ?? match.discord;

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
                {`Folder: ${scan.target_rel}\nReShade as: ${detail.dll_name ?? "unsupported"}${detail.pinned_reshade ? `\nReShade pinned to ${detail.pinned_reshade}` : ""}`}
              </span>
            }
            bottomSeparator="none"
          >
            <span style={small}>{`${scan.engine_label} · ${scan.api_label} · ${bits}-bit`}</span>
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field
            label="Installed"
            bottomSeparator="none"
            description={
              status.installed ? (
                <span style={small}>
                  {`RenoDX: ${status.addon_file ?? "not installed"}`}
                  {launchOk === false ? "\n⚠ Launch options are missing the DLL override" : ""}
                  {status.missing_files?.length ? `\n⚠ Missing: ${status.missing_files.join(", ")} (game update?)` : ""}
                </span>
              ) : undefined
            }
          >
            <span style={small}>{status.installed ? `ReShade ${status.reshade_version} (${status.dll_name})` : "No"}</span>
          </Field>
        </PanelSectionRow>
        {detail.warnings.concat(detail.notes).map((w, i) => (
          <PanelSectionRow key={`w${i}`}>
            <div style={warnStyle}>⚠ {truncate(w, 400)}</div>
          </PanelSectionRow>
        ))}

        {!status.installed && (
          <>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy || !detail.dll_name || !match.downloadable} onClick={() => doInstall(true)}>
                Install ReShade + RenoDX
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy || !detail.dll_name} onClick={() => doInstall(false)}>
                Install ReShade only
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
        {status.installed && (
          <>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy} onClick={() => run("Update", () => update(appid))}>
                Update ReShade{status.addon_file && status.addon_kind !== "local" ? " + RenoDX" : ""}
              </ButtonItem>
            </PanelSectionRow>
            {!status.addon_file && match.downloadable && (
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={busy} onClick={() => run("Install", () => installAddonOnly(appid, null))}>
                  Add RenoDX mod
                </ButtonItem>
              </PanelSectionRow>
            )}
            {status.addon_file && (
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={busy} onClick={() => run("Remove", () => removeAddon(appid))}>
                  Remove RenoDX mod
                </ButtonItem>
              </PanelSectionRow>
            )}
            {launchOk === false && status.launch_dll && (
              <PanelSectionRow>
                <ButtonItem
                  layout="below"
                  disabled={busy}
                  onClick={async () => {
                    const change = await applyLaunchOptions(appid, status.launch_dll!);
                    toaster.toast({ title: TITLE, body: change.ok ? `Launch options: ${change.after}` : "Could not read launch options" });
                    load();
                  }}
                >
                  Fix launch options
                </ButtonItem>
              </PanelSectionRow>
            )}
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy} onClick={doUninstall}>
                Uninstall
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
        {match.kind !== "none" && !match.downloadable && (
          <PanelSectionRow>
            <div style={small}>
              This mod has no direct download. Download the .addon64/.addon32 from its page, then use "Install addon from file".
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
              disabled={busy}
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
              description="Applies on the next install/update"
              disabled={busy}
              rgOptions={[
                { data: "auto", label: `Automatic (${scan.dll_name ?? "unsupported"})` },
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
              disabled={busy}
              rgOptions={[
                { data: "auto", label: "Automatic" },
                ...detail.dir_choices.map((d) => ({ data: d, label: d })),
              ]}
              selectedOption={detail.prefs.subpath ?? "auto"}
              onChange={(o) => changePref({ subpath: o.data })}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy || !detail.dll_name} onClick={doLocalAddon}>
              Install addon from file…
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => load(true)}>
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
