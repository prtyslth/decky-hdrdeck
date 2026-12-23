// One-press update of HDRDeck through Decky's own installer: the call behind "Install Plugin
// from URL". Decky shows its confirmation, then replaces the plugin; settings and installs stay.
import { PluginUpdate } from "./backend";
import { TITLE, signal, useSignal } from "./store";

/** Decky's PluginInstallType.UPDATE. */
const UPDATE = 2;

/** Set when Decky refused, so the install URL is offered instead. */
const refused = signal(false);

/**
 * Set when Decky shuts this version down to load another. It keeps showing the old panel until the
 * user leaves it, and that must not go on offering the update that was just installed.
 */
const replaced = signal(false);
export const markReplaced = () => replaced.set(true);

/** What the views show about a new version: nothing to update once it is in. */
export function usePluginUpdate(update: PluginUpdate | undefined): PluginUpdate | undefined {
  const done = useSignal(replaced);
  return update && done ? { ...update, update_available: false } : update;
}

type Backend = { callable?: (route: string) => (...args: unknown[]) => Promise<unknown> };
const deckyBackend = () => (window as unknown as { DeckyBackend?: Backend }).DeckyBackend;

export function canSelfUpdate(update: PluginUpdate): boolean {
  return !!update.package && !refused.get() && typeof deckyBackend()?.callable === "function";
}

/** The same for components: they switch to the install URL when Decky refuses. */
export function useCanSelfUpdate(update: PluginUpdate | undefined): boolean {
  useSignal(refused);
  return !!update?.update_available && canSelfUpdate(update);
}

/** Opens Decky's confirmation; true once it is open. What the user picks there is Decky's business. */
export async function requestSelfUpdate(update: PluginUpdate): Promise<boolean> {
  try {
    const install = deckyBackend()!.callable!("utilities/install_plugin");
    // The name must be the one in plugin.json: Decky removes that one before it unpacks the new version.
    await install(update.package!.url, TITLE, update.latest, update.package!.sha256, UPDATE);
    return true;
  } catch (e) {
    console.warn("[HDRDeck] Decky did not take the update", e);
    refused.set(true);
    return false;
  }
}
