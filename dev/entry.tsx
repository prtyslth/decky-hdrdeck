// Mounts the real plugin UI in a browser with a fake Steam client around it.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Focusable, Navigation } from "@decky/ui";
import definePlugin from "../src/index";
import { isShortcut } from "../src/store";

const w = window as any;
const launchOptions: Record<number, string> = (w.__launchOptions = {});
const showLaunchOptions = () => {
  const el = document.getElementById("launch-options");
  if (el) el.textContent = JSON.stringify(launchOptions, null, 1);
};
w.SteamClient = {
  Apps: {
    RegisterForAppDetails(appid: number, callback: (details: any) => void) {
      const timer = setTimeout(() => callback(
          // A non-Steam game's options are in a field of their own.
          isShortcut(appid) ? { strShortcutLaunchOptions: launchOptions[appid] ?? "" } : { strLaunchOptions: launchOptions[appid] ?? "", strCompatToolName: w.__compatTools?.[appid] ?? "" },
        ), 5);
      return { unregister: () => clearTimeout(timer) };
    },
    SetAppLaunchOptions(appid: number, options: string) {
      if (isShortcut(appid)) return; // the worst case: only the shortcut's own call works
      launchOptions[appid] = options;
      showLaunchOptions();
    },
    SetShortcutLaunchOptions(appid: number, options: string) {
      if (w.__launchRefuses) return;
      launchOptions[appid] = options;
      showLaunchOptions();
    },
    // Newer Steam clients do not have this one.
    get GetAvailableCompatTools() { return w.__noToolList ? undefined : async () => [
      ...(w.__protonStable ? [{ strToolName: "proton-stable", strDisplayName: "Proton Stable" }] : []),
      { strToolName: "GE-Proton10-25", strDisplayName: "GE-Proton10-25" },
      { strToolName: "proton_experimental", strDisplayName: "Proton Experimental" },
      { strToolName: "proton_11", strDisplayName: "Proton 11.0 (Beta)" },
      { strToolName: "proton_9", strDisplayName: "Proton 9.0-4" },
      { strToolName: "proton_10", strDisplayName: "Proton 10.0-3" },
    ]; },
    SpecifyCompatTool(appid: number, tool: string) {
      if (w.__steamRefuses) return;
      if (tool && !["proton_9", "proton_10", "proton_experimental", "proton-stable"].includes(tool)) tool = ""; // a name Steam does not know
      if (tool === "proton-stable") tool = "proton_10"; // reported as the version behind it
      (w.__compatTools = w.__compatTools ?? {})[appid] = tool;
    },
    VerifyApp(appid: number) {
      (w.__verified = w.__verified ?? []).push(appid);
      return Promise.resolve({});
    },
  },
};

// Decky's own router, which plugins can reach: "Update HDRDeck" asks it to install a zip.
w.DeckyBackend = {
  callable: (route: string) => async (...args: unknown[]) => {
    if (w.__deckyRefuses) throw new Error(`no route ${route}`);
    (w.__deckyCalls = w.__deckyCalls ?? []).push([route, ...args]);
  },
};

// Steam's app store: every game has an icon (a tiny SVG here).
w.appStore = {
  GetAppOverviewByAppID: (appid: number) => ({ appid, rt_last_time_played: w.__lastPlayed?.[appid] ?? 0 }),
  GetIconURLForApp: (o: { appid: number }) =>
    `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1" fill="hsl(${o.appid % 360},60%,50%)"/></svg>`)}`,
};

const plugin = (w.__plugin = definePlugin());

function matchRoute(route: string): { component: any; params: Record<string, string> } | null {
  for (const [pattern, component] of Object.entries<any>(w.__routes ?? {})) {
    const names: string[] = [];
    const re = new RegExp(
      "^" + pattern.replace(/:([A-Za-z]+)/g, (_m: string, n: string) => (names.push(n), "([^/]+)")) + "(?:/.*)?$",
    );
    const m = route.match(re);
    if (m) return { component, params: Object.fromEntries(names.map((n, i) => [n, m[i + 1]])) };
  }
  return null;
}

function Shell() {
  const [open, setOpen] = useState(true);
  const [route, setRoute] = useState<string | null>(null);
  useEffect(() => {
    // Navigation.Navigate / CloseSideMenus in the @decky/ui stub.
    const onNavigate = () => setRoute(w.__route ?? null);
    const onClose = () => setOpen(false);
    window.addEventListener("hdrdeck-navigate", onNavigate);
    window.addEventListener("hdrdeck-close-qam", onClose);
    return () => {
      window.removeEventListener("hdrdeck-navigate", onNavigate);
      window.removeEventListener("hdrdeck-close-qam", onClose);
    };
  }, []);
  // Like react-router without exact: a pattern matches the route or a route below it.
  const match = route ? matchRoute(route) : null;
  w.__params = match?.params ?? {};
  const Page = match?.component ?? null;
  return (
    <div className="shell">
      <div>
        <button id="toggle-qam" onClick={() => setOpen(!open)}>
          {open ? "Close" : "Open"} Quick Access Menu
        </button>
        {Page && (
          <button
            id="close-page"
            onClick={() => {
              w.__history = [];
              w.__route = null;
              setRoute(null);
            }}
          >
            Close page
          </button>
        )}
        {open && (
          // Like Decky's plugin view: a B that nothing inside stopped leaves the plugin.
          <Focusable onCancelButton={() => setOpen(false)}>
            <div id="qam">
              <div className="titlebar">
                {plugin.icon} {plugin.titleView}
              </div>
              {plugin.content}
            </div>
          </Focusable>
        )}
      </div>
      {Page && (
        <div
          id="page"
          data-route={route}
          // A B that nothing on the page stopped goes back one route, as in Steam.
          onKeyDown={(e) => {
            if (e.key === "Escape") Navigation.NavigateBack();
          }}
        >
          <Page />
        </div>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<Shell />);
showLaunchOptions();
