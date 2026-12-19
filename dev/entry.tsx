// Mounts the real plugin UI in a browser with a fake Steam client around it.
import { useState } from "react";
import { createRoot } from "react-dom/client";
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

const plugin = definePlugin();

function Shell() {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button id="toggle-qam" onClick={() => setOpen(!open)}>
        {open ? "Close" : "Open"} Quick Access Menu
      </button>
      {open && (
        <div id="qam">
          <div className="titlebar">
            {plugin.icon} {plugin.titleView}
          </div>
          {plugin.content}
        </div>
      )}
    </>
  );
}

createRoot(document.getElementById("root")!).render(<Shell />);
showLaunchOptions();
