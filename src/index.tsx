import { DialogButton, Focusable, staticClasses } from "@decky/ui";
import { definePlugin, routerHook } from "@decky/api";
import { FaCog, FaMagic } from "react-icons/fa";
import { GAME_ROUTE, GameRoutePage } from "./page/GameRoutePage";
import { HdrDeckPage } from "./page/HdrDeckPage";
import { QuickAccess, openPage } from "./QuickAccess";
import { PAGE_ROUTE, TITLE } from "./store";

export default definePlugin(() => {
  // Not exact: the sidebar pages live under it (/hdrdeck/games, …).
  routerHook.addRoute(PAGE_ROUTE, HdrDeckPage);
  routerHook.addRoute(GAME_ROUTE, GameRoutePage);
  return {
    name: TITLE,
    // Like Decky's own header: the name, then a button for the full-screen page. Decky already
    // wraps this in its title bar, so the title's own padding and shadow are turned off here.
    titleView: (
      <Focusable
        className={staticClasses.Title}
        style={{ display: "flex", alignItems: "center", width: "100%", padding: 0, boxShadow: "none" }}
      >
        <div style={{ marginRight: "auto", flex: 0.9 }}>{TITLE}</div>
        <DialogButton
          style={{ height: "28px", width: "40px", minWidth: 0, padding: "10px 12px" }}
          onClick={openPage}
          onOKActionDescription="All games and settings"
        >
          <FaCog style={{ marginTop: "-4px", display: "block" }} />
        </DialogButton>
      </Focusable>
    ),
    content: <QuickAccess />,
    icon: <FaMagic />,
    onDismount() {
      routerHook.removeRoute(PAGE_ROUTE);
      routerHook.removeRoute(GAME_ROUTE);
    },
  };
});
