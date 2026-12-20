// Mounts the real plugin UI in a browser with a fake Steam client around it.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Focusable } from "@decky/ui";
import definePlugin from "../src/index";

const w = window as any;
const launchOptions: Record<number, string> = (w.__launchOptions = {});
const showLaunchOptions = () => {
  const el = document.getElementById("launch-options");
  if (el) el.textContent = JSON.stringify(launchOptions, null, 1);
};
w.SteamClient = {
  Apps: {
    RegisterForAppDetails(appid: number, callback: (details: any) => void) {
      const timer = setTimeout(() => callback({ strLaunchOptions: launchOptions[appid] ?? "" }), 5);
      return { unregister: () => clearTimeout(timer) };
    },
    SetAppLaunchOptions(appid: number, options: string) {
      launchOptions[appid] = options;
      showLaunchOptions();
    },
    SpecifyCompatTool(appid: number, tool: string) {
      (w.__compatTools = w.__compatTools ?? {})[appid] = tool;
    },
    VerifyApp(appid: number) {
      (w.__verified = w.__verified ?? []).push(appid);
      return Promise.resolve({});
    },
  },
};

// Steam's app store: every game has an icon (a tiny SVG here).
w.appStore = {
  GetAppOverviewByAppID: (appid: number) => ({ appid }),
  GetIconURLForApp: (o: { appid: number }) =>
    `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1" fill="hsl(${o.appid % 360},60%,50%)"/></svg>`)}`,
};

const plugin = definePlugin();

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
  const Page = route ? w.__routes?.[route] : null;
  return (
    <div className="shell">
      <div>
        <button id="toggle-qam" onClick={() => setOpen(!open)}>
          {open ? "Close" : "Open"} Quick Access Menu
        </button>
        {Page && (
          <button id="close-page" onClick={() => setRoute(null)}>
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
        <div id="page" data-route={route}>
          <Page />
        </div>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<Shell />);
showLaunchOptions();
